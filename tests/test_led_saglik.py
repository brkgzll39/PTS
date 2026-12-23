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
    monkeypatch.setattr(ls, "kart_ara", lambda hedefler: [])     # testler ağa yayın yapmasın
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
    (True, None, "00:1a:2b:3c:4d:5e", "port_acik", "bağlantı sorunu yok"),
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


# ------------------------------------------------------------------ kart ayarı bekçisi (2026-12)
LOJMAN = {"ad": "Lojman", "host": "172.17.1.242", "port": 6101}


def _kart(ip="172.17.1.242", maske="255.255.255.0", gw="172.17.1.1", kimlik="A4FFF27C146E2BA79B3427E022839641",
          mac="60:00:22:01:40:00"):
    return {"kimlik": kimlik, "ip": ip, "maske": maske, "ag_gecidi": gw, "mac": mac, "ad": "E62_1669422491 LOJMAN"}


@pytest.mark.parametrize("kart, beklenen, sorunlar", [
    (_kart(), "172.17.1.242", []),
    (_kart(gw="0.0.0.0"), "172.17.1.242", []),                         # ağ geçidi tanımsız: sorun değil
    (_kart(maske="255.255.0.0", gw="172.17.0.1"), "172.17.1.242", []),
    (_kart(maske="239.115.211.0", gw="164.17.0.0"), "172.17.1.242",    # sahadaki Lojman
     ["ağ maskesi geçersiz (239.115.211.0)", "ağ geçidi kartın ağında değil (164.17.0.0)"]),
    (_kart(gw="172.17.2.1"), "172.17.1.242", ["ağ geçidi kartın ağında değil (172.17.2.1)"]),
    (_kart(maske="0.0.0.0"), "172.17.1.242", ["ağ maskesi geçersiz (0.0.0.0)"]),
    (_kart(ip="169.254.10.20", maske="255.255.0.0", gw="0.0.0.0"), "172.17.1.242",
     ["kart IP'sini kaybetmiş (169.254.10.20)"]),
    (_kart(ip="172.17.1.99"), "172.17.1.242", ["IP değişmiş (172.17.1.242 yerine 172.17.1.99)"]),
    (_kart(ip="172.17.1.99"), "led-lojman.local", []),                 # ayarda IP değil ad varsa karşılaştırılmaz
])
def test_ag_ayari_sorunlari(kart, beklenen, sorunlar):
    assert ls.ag_ayari_sorunlari(kart, beklenen) == sorunlar


def test_bozuk_ayar_bir_kez_bildirilir_duzelince_haber(temiz):
    bozuk = _kart(maske="239.115.211.0", gw="164.17.0.0")
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [bozuk], simdi=1000)
    assert [(o, a) for o, a, _ in temiz] == [("ayar_sorun", "Lojman")]
    assert "239.115.211.0" in temiz[0][2] and "HD2018" in temiz[0][2]
    assert len("LED KART AYARI: " + temiz[0][2]) <= 255          # alarm mesajına sığar (kesilmez)
    d = ls.durumlar([LOJMAN])[0]
    assert d["ayar_sorunu"].startswith("ağ maskesi geçersiz") and d["kart_ayari"]["maske"] == "239.115.211.0"
    # Aramadan kimlik ve MAC öğrenilir; kimlik HD2018 biçiminde gösterilir.
    assert d["kart_id"] == "7CF2FFA4-6E14-A72B-9B34-27E022839641" and d["mac"] == "60:00:22:01:40:00"
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [bozuk], simdi=1600)            # 10 dk sonra: tekrar yok
    assert len(temiz) == 1
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [bozuk], simdi=1000 + ls.AYAR_TEKRAR_BILDIRIM_SN)
    assert len(temiz) == 2                                                   # sürüyorsa 6 saatte bir hatırlatır
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=30000)
    assert temiz[-1][0] == "ayar_duzeldi" and "255.255.255.0" in temiz[-1][2]
    assert ls.durumlar([LOJMAN])[0]["ayar_sorunu"] is None
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=31000)
    assert len(temiz) == 3


def test_ip_degisen_kart_kimliginden_bulunur(temiz):
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1000)          # kimlik öğrenildi
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart(ip="169.254.3.4", maske="255.255.0.0", gw="0.0.0.0"),
                                             _kart(ip="172.17.1.242", kimlik="BASKA", mac="00:11:22:33:44:55")],
                                  simdi=2000)
    d = ls.durumlar([LOJMAN])[0]
    assert d["kart_ayari"]["ip"] == "169.254.3.4" and "IP'sini kaybetmiş" in d["ayar_sorunu"]
    assert temiz[-1][0] == "ayar_sorun"


def test_aramaya_yanit_yoksa_alarm_yok_ama_gorunur(temiz):
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [], simdi=1000)
    d = ls.durumlar([LOJMAN])[0]
    assert temiz == [] and d["kart_ayari"] is None and d["kart_ayari_okunamadi"]


def test_teshis_mesajina_arama_sonucu_eklenir(monkeypatch, temiz):
    _ag(monkeypatch, port=False, mac=None)
    monkeypatch.setattr(ls, "kart_ara", lambda h: [_kart(ip="169.254.3.4", maske="255.255.0.0", gw="0.0.0.0")])
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)              # kimlik öğrenildi
    for i in range(ls.ARDISIK_HATA_ESIGI):
        ls.basarisiz(LOJMAN, OSError("timed out"), simdi=100 + i * ls.SURE_ESIGI_SN)
    mesaj = [m for o, _, m in temiz if o == "sorun"][0]
    assert "169.254.3.4 adresinde yanıt veriyor" in mesaj


def test_arama_hedefleri():
    assert ls._arama_hedefleri([PANEL, LOJMAN, {"host": "led.local", "port": 6101}]) == [
        "172.17.1.224", "172.17.1.255", "172.17.1.242", "255.255.255.255"]


def test_elle_kontrol_tek_arama_yapar(monkeypatch, temiz):
    _ag(monkeypatch, port=True)
    aramalar = []
    monkeypatch.setattr(ls, "kart_ara", lambda h: aramalar.append(h) or [_kart()])
    ls.elle_kontrol([PANEL, LOJMAN])
    assert len(aramalar) == 1
    d = {p["ad"]: p for p in ls.durumlar([PANEL, LOJMAN])}
    assert d["Lojman"]["kart_ayari"]["ip"] == "172.17.1.242" and d["Nizamiye"]["kart_ayari_okunamadi"]
    assert d["Lojman"]["son_teshis"]["durum"] == "port_acik"


# ------------------------------------------------------------------ ağ ayarını yazma (2026-12-23)
@pytest.fixture
def yazim(monkeypatch):
    """huidu.ag_ayari_yaz'ı kaydeder; kart yazılan ayarı sonraki aramada bildirir."""
    yazilan, durum = [], {"kart": _kart(maske="239.115.211.0", gw="164.17.0.0"), "hata": None, "uygula": True}

    def yaz(host, kimlik, ip, maske, gw, mac, **kw):
        if durum["hata"]:
            raise ls.huidu.HuiduHatasi(durum["hata"])
        assert kw.get("port") == 6101
        yazilan.append((host, kimlik, ip, maske, gw, mac))
        if durum["uygula"]:
            durum["kart"] = _kart(ip=ip, maske=maske, gw=gw)

    monkeypatch.setattr(ls.huidu, "ag_ayari_yaz", yaz)
    monkeypatch.setattr(ls, "kart_ara", lambda h: [dict(durum["kart"], yanit_ip=durum["kart"]["ip"])])
    monkeypatch.setattr(ls, "DOGRULAMA_BEKLEME_SN", 0)
    return yazilan, durum


def test_saglam_ayar_ogrenilir_ve_saklanir(temiz):
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)
    assert ls.durumlar([LOJMAN])[0]["saglam_ayar"] == {"maske": "255.255.255.0", "ag_gecidi": "172.17.1.1"}
    ls._sifirla_test_icin()                                     # PTS yeniden başladı
    assert ls.durumlar([LOJMAN])[0]["saglam_ayar"] == {"maske": "255.255.255.0", "ag_gecidi": "172.17.1.1"}
    # Bozuk ayar ve başka IP'deki sağlam ayar öğrenilmez.
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart(maske="239.115.211.0", gw="164.17.0.0")], simdi=2)
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart(ip="172.17.1.99", maske="255.255.0.0", gw="172.17.0.1")], simdi=3)
    assert ls.durumlar([LOJMAN])[0]["saglam_ayar"]["maske"] == "255.255.255.0"


def test_otomatik_duzeltme_kapaliyken_yazmaz(temiz, yazim):
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)
    ls.kart_ayarlarini_kontrol_et([LOJMAN], simdi=2, arka_planda=False)
    assert yazim[0] == [] and temiz[-1][0] == "ayar_sorun"


def test_otomatik_duzeltme_sahadaki_lojman(temiz, yazim):
    """Lojman: maske 239.115.211.0 / ağ geçidi 164.17.0.0 -> son sağlam ayar yazılır, doğrulanır."""
    yazilan, durum = yazim
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)                 # sağlamken öğrenildi
    ls.kart_ayarlarini_kontrol_et([LOJMAN], simdi=1000, otomatik_duzelt=True, arka_planda=False)
    assert yazilan == [("172.17.1.242", "A4FFF27C146E2BA79B3427E022839641", "172.17.1.242", "255.255.255.0",
                        "172.17.1.1", "60:00:22:01:40:00")]
    olaylar = [o for o, _, _ in temiz]
    assert olaylar == ["ayar_sorun", "ayar_duzeldi"] and "PTS kartın ayarını yeniden yazdı" in temiz[-1][2]
    assert "otomatik olarak yeniden yazıyor" in temiz[0][2] and len("LED KART AYARI: " + temiz[0][2]) <= 255
    d = ls.durumlar([LOJMAN])[0]
    assert d["ayar_sorunu"] is None and d["son_duzeltme"]["durum"] == "basarili" and d["son_duzeltme"]["neden"] == "otomatik"
    # Yeniden bozulursa 6 saat dolmadan tekrar yazılmaz.
    durum["kart"] = _kart(maske="239.115.211.0", gw="164.17.0.0")
    ls.kart_ayarlarini_kontrol_et([LOJMAN], simdi=2000, otomatik_duzelt=True, arka_planda=False)
    assert len(yazilan) == 1
    ls.kart_ayarlarini_kontrol_et([LOJMAN], simdi=1000 + ls.OTOMATIK_DUZELTME_ARALIK_SN, otomatik_duzelt=True,
                                  arka_planda=False)
    assert len(yazilan) == 2


def test_yazim_once_kartin_bildirdigi_ipye_sonra_yanit_adresine(temiz, yazim, monkeypatch):
    yazilan, durum = yazim
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)
    durum["kart"] = _kart(maske="239.115.211.0", gw="164.17.0.0")
    denenen = []
    eski = ls.huidu.ag_ayari_yaz

    def yaz(host, *a, **kw):
        denenen.append(host)
        if host == "172.17.1.242":
            raise ls.huidu.HuiduHatasi("Connection refused")
        return eski(host, *a, **kw)
    monkeypatch.setattr(ls.huidu, "ag_ayari_yaz", yaz)
    monkeypatch.setattr(ls, "kart_ara", lambda h: [dict(durum["kart"], yanit_ip="192.0.2.2")])
    assert ls.ag_ayarini_yaz(LOJMAN, "elle")["durum"] == "basarili"
    assert denenen == ["172.17.1.242", "192.0.2.2"]


def test_dusmus_karta_eski_adresinden_yazilir(temiz, yazim):
    """Kart 169.254'e düşmüş: komut kartın ŞU ANKİ adresine gider, yazılan IP panelin adresi."""
    yazilan, durum = yazim
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)
    durum["kart"] = _kart(ip="169.254.3.4", maske="255.255.0.0", gw="0.0.0.0")
    ls.kart_ayarlarini_kontrol_et([LOJMAN], simdi=1000, otomatik_duzelt=True, arka_planda=False)
    assert yazilan[0][0] == "169.254.3.4" and yazilan[0][2:5] == ("172.17.1.242", "255.255.255.0", "172.17.1.1")


def test_otomatik_duzeltme_basarisizsa_bildirilir(temiz, yazim):
    yazilan, durum = yazim
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)
    durum["hata"] = "timed out"
    ls.kart_ayarlarini_kontrol_et([LOJMAN], simdi=1000, otomatik_duzelt=True, arka_planda=False)
    assert [o for o, _, _ in temiz] == ["ayar_sorun", "ayar_sorun"]
    assert "otomatik düzeltilemedi" in temiz[-1][2] and temiz[-1][2].startswith("Lojman LED kartının")
    assert ls.durumlar([LOJMAN])[0]["son_duzeltme"]["durum"] == "basarisiz"


def test_kart_onaylayip_uygulamazsa_basarisiz(temiz, yazim):
    yazilan, durum = yazim
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)
    durum["uygula"] = False
    s = ls.ag_ayarini_yaz(LOJMAN, "elle")
    assert s["durum"] == "basarisiz" and "yeniden okunan ayar beklenen değil" in s["mesaj"] and len(yazilan) == 1
    assert not any("otomatik" in m for _, _, m in temiz)                      # elle: bildirim yok


@pytest.mark.parametrize("hazirlik, icerik", [
    (lambda: None, "kimliği henüz öğrenilmedi"),                          # kart hiç tanınmadı
    (lambda: ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart(maske="239.115.211.0", gw="164.17.0.0")], simdi=1),
     "sağlam maske/ağ geçidi henüz bilinmiyor"),                           # hiç sağlam okunmadı
    (lambda: ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart(kimlik="BASKA", mac="00:11:22:33:44:55",
                                                            maske="255.255.255.0")], simdi=1),
     "farklı bir kart"),                                                   # adreste başka kart vardı
])
def test_bilinmeyen_kart_yazilmaz(temiz, yazim, hazirlik, icerik):
    hazirlik()
    s = ls.ag_ayarini_yaz(LOJMAN, "elle")
    assert s["durum"] == "basarisiz" and icerik in s["mesaj"] and yazim[0] == []


def test_kart_aramada_yoksa_yazilmaz(temiz, yazim, monkeypatch):
    ls.kart_ayarlarini_kontrol_et([LOJMAN], [_kart()], simdi=1)
    monkeypatch.setattr(ls, "kart_ara", lambda h: [])
    s = ls.ag_ayarini_yaz(LOJMAN, "elle")
    assert s["durum"] == "basarisiz" and "yanıt vermedi" in s["mesaj"] and yazim[0] == []
