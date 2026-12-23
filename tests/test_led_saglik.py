"""LED panel kontrolü (2026-12, backend/led_saglik.py): IP çakışması / adres kaybı."""
import pytest

from backend import led_saglik as ls

WIN_ARP = """
Interface: 172.17.1.254 --- 0x7
  Internet Address      Physical Address      Type
  172.17.1.224          00-1a-2b-3c-4d-5e     dynamic
  172.17.1.242          00-1a-2b-3c-4d-5f     dynamic
"""
LINUX_NEIGH = "172.17.1.224 dev eth0 lladdr 00:1a:2b:3c:4d:5e REACHABLE\n"
PANEL = {"ad": "Nizamiye", "host": "172.17.1.224", "port": 6101}


@pytest.fixture(autouse=True)
def temiz(tmp_path, monkeypatch):
    monkeypatch.setattr(ls, "_dosya", lambda: str(tmp_path / "led_panel_durumu.json"))
    ls._sifirla_test_icin()
    bildirimler = []
    monkeypatch.setattr(ls, "BILDIRIM", lambda olay, ad, mesaj: bildirimler.append((olay, ad, mesaj)))
    yield bildirimler
    ls._sifirla_test_icin()


def test_mac_ayikla_windows_ve_linux():
    assert ls.mac_ayikla(WIN_ARP, "172.17.1.224") == "00:1a:2b:3c:4d:5e"
    assert ls.mac_ayikla(WIN_ARP, "172.17.1.242") == "00:1a:2b:3c:4d:5f"
    assert ls.mac_ayikla(LINUX_NEIGH, "172.17.1.224") == "00:1a:2b:3c:4d:5e"
    assert ls.mac_ayikla("No ARP Entries Found.", "172.17.1.224") is None
    assert ls.mac_ayikla("172.17.1.2240  00-1a-2b-3c-4d-60 dynamic", "172.17.1.224") is None   # farklı IP


def _ag(monkeypatch, port=False, mac=None):
    monkeypatch.setattr(ls, "port_acik", lambda h, p, zaman_asimi=2.0: port)
    monkeypatch.setattr(ls, "ping", lambda h: bool(mac))
    monkeypatch.setattr(ls, "arp_mac", lambda h: mac)


@pytest.mark.parametrize("port, mac, bilinen, durum, icerik", [
    (True, None, "00:1a:2b:3c:4d:5e", "port_acik", "IP sorunu yok"),
    (False, "aa:bb:cc:dd:ee:ff", "00:1a:2b:3c:4d:5e", "cakisma", "IP çakışması"),
    (False, "00:1a:2b:3c:4d:5e", "00:1a:2b:3c:4d:5e", "port_kapali", "yeniden başlıyor"),
    (False, "aa:bb:cc:dd:ee:ff", None, "port_kapali", "henüz bilinmiyor"),
    (False, None, "00:1a:2b:3c:4d:5e", "adres_yok", "169.254"),
])
def test_teshis(monkeypatch, port, mac, bilinen, durum, icerik):
    _ag(monkeypatch, port, mac)
    s = ls.teshis("172.17.1.224", 6101, bilinen)
    assert s["durum"] == durum and icerik in s["mesaj"]


def test_esik_dolmadan_teshis_yok_sonra_bir_kez_bildirim_duzelince_haber(monkeypatch, temiz):
    """Sahadaki durum: kart 169.254'e düşmüş, adreste kimse yok."""
    monkeypatch.setattr(ls, "arp_mac", lambda h: "00:1a:2b:3c:4d:5e")
    ls.basarili(PANEL, "A7FF607C66A090C1F45F27020B869458", simdi=1000)
    assert ls.durumlar([PANEL])[0]["mac"] == "00:1a:2b:3c:4d:5e"
    _ag(monkeypatch, port=False, mac=None)
    hata = OSError("timed out")
    assert ls.basarisiz(PANEL, hata, simdi=2000) is None
    assert ls.basarisiz(PANEL, hata, simdi=2010) is None
    assert ls.basarisiz(PANEL, hata, simdi=2020) is None        # 3 hata ama 1 dk dolmadı
    s = ls.basarisiz(PANEL, hata, simdi=2070)
    assert s["durum"] == "adres_yok" and len(temiz) == 1 and temiz[0][0] == "sorun"
    assert "Nizamiye" in temiz[0][2] and "169.254" in temiz[0][2]
    # Süren sorun: 5 dk'da bir yeniden teşhis ama saatte bir bildirim.
    assert ls.basarisiz(PANEL, hata, simdi=2100) is None        # teşhis aralığı dolmadı
    ls.basarisiz(PANEL, hata, simdi=2400)
    assert len(temiz) == 1
    d = ls.durumlar([PANEL])[0]
    assert d["aktif_sorun"] == "adres_yok" and d["ardisik_hata"] == 6
    # Kart geri gelince "düzeldi".
    _ag(monkeypatch, port=True, mac="00:1a:2b:3c:4d:5e")
    ls.basarili(PANEL, "A7FF607C66A090C1F45F27020B869458", simdi=3000)
    assert temiz[-1][0] == "duzeldi" and ls.durumlar([PANEL])[0]["aktif_sorun"] is None


def test_gecici_hata_alarm_uretmez(monkeypatch, temiz):
    _ag(monkeypatch, port=True)
    for t in (0, 30, 61):
        s = ls.basarisiz(PANEL, OSError("kart hata kodu"), simdi=t)
    assert s["durum"] == "port_acik" and temiz == []


def test_kimlik_ve_mac_kalici_olarak_saklanir(monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "arp_mac", lambda h: "00:1a:2b:3c:4d:5e")
    ls.basarili(PANEL, "ABCD", simdi=1)
    ls._sifirla_test_icin()                                     # PTS yeniden başladı
    d = ls.durumlar([PANEL])[0]
    assert d["kimlik"] == "ABCD" and d["mac"] == "00:1a:2b:3c:4d:5e"


def test_huidu_gonderimi_kart_kimligini_doner_ve_led_panel_ogrenir(monkeypatch, tmp_path):
    """Gerçek gönderim yolu: sahte kart, led_panel bekleme yazısı -> led_saglik öğrenir."""
    from tests.test_huidu import CIHAZ_ID, SahteKart
    from backend import huidu, led_panel
    kart = SahteKart()
    try:
        assert huidu.gonder("127.0.0.1", kart.port, ["TEST"], zaman_asimi=2) == CIHAZ_ID.hex().upper()
        ayarlar = {**led_panel.ayarlari_oku(), "led_mod": "huidu", "huidu_host": "127.0.0.1", "huidu_port": kart.port,
                   "huidu_paneller": [], "huidu_bekleme_yazisi": "T.P.A.O."}
        monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: ayarlar)
        monkeypatch.setattr(ls, "arp_mac", lambda h: None)
        assert led_panel._bekleme_yazisina_don() is True
        panel = led_panel.huidu_panelleri(ayarlar)[0]
        assert ls.durumlar([panel])[0]["kimlik"] == CIHAZ_ID.hex().upper()
    finally:
        kart.kapat()
    # Kart kapandı: başarısız yazım sayılır (teşhis eşiği dolmadan).
    assert led_panel._bekleme_yazisina_don() is False
    assert ls.durumlar([panel])[0]["ardisik_hata"] == 1
