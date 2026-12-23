"""backend/huidu.py testleri. Beklenen baytlar, NİZAMİYE kartı (HD-E62,
172.17.1.224) ile eski Pts.exe arasındaki gerçek trafiğin pktmon
yakalamasından (2026-10-10) alındı."""
import os
import socket
import threading

import pytest

from backend import huidu, led_panel

CIHAZ_ID = bytes.fromhex("A7FF607C66A090C1F45F27020B869458")

# Bölge 0, "T.P.A.O." yazısı; sıra 0x35-0x37, sayaç 0xF6B8
YAKALANAN_BASLA_0 = bytes.fromhex(
    "4854001B004D1800000000000000000000000000000000000000352FF6B8000100070000000000000115"
    "0000000000000000000000000000000000000000000000000000000000000000034CAA"
)
YAKALANAN_BITMAP_0 = bytes.fromhex(
    "4854001B013819000000000000000000000000000000000000003605F6B8000048560015000000000000"
    "1E0000000000010000011500000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000000007C7808038000000"
    "000000000000000001044140440000000000000000000000010441408200000000000000000000000104"
    "414082000000000000000000000001078220820000000000000000000000010403E08200000000000000"
    "000000000104041044000000000000000000000001141412384000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000C60AA"
)
YAKALANAN_BITIR_0 = bytes.fromhex(
    "4854001B00211A000000000000000000000000000000000000003703F6B802DAAA"
)
# Bölge 1, boş; sıra 0x38-0x39, sayaç 0xF82F
YAKALANAN_BASLA_1 = bytes.fromhex(
    "4854001B004D1800000000000000000000000000000000000000382FF82F000100070001000000000115"
    "000000000000000000000000000000000000000000000000000000000000000002C9AA"
)
YAKALANAN_BITMAP_1_BASLIK = bytes.fromhex(
    "4854001B013819000000000000000000000000000000000000003905F82F0000485600150000000000001900"
    "000000000100000115"
)
YAKALANAN_BITMAP_1_SON = bytes.fromhex("0351AA")
YAKALANAN_ONAY = bytes.fromhex("4852A7FF607C66A090C1F45F27020B869458001C180000000000003508D5AA")


def _onay(komut, sira, durum=bytes(6)):
    ham = b"HR" + CIHAZ_ID + b"\x00\x1c" + bytes([komut]) + durum + bytes([sira])
    return ham + huidu.checksum(ham).to_bytes(2, "big") + b"\xaa"


# ------------------------------------------------------------------
# Çerçeveler -- yakalamayla birebir
# ------------------------------------------------------------------

def test_yakalanan_sabitler_tutarli():
    assert len(YAKALANAN_BASLA_0) == 77
    assert len(YAKALANAN_BITMAP_0) == 312
    assert len(YAKALANAN_BITIR_0) == 33
    assert len(YAKALANAN_BASLA_1) == 77
    assert len(YAKALANAN_BITMAP_1_BASLIK) + huidu.BITMAP_BOYUTU + len(YAKALANAN_BITMAP_1_SON) == 312


def test_basla_cercevesi_yakalamayla_ayni():
    assert huidu.cerceve(0x18, 0x35, 0xF6B8, huidu.basla_govdesi(0)) == YAKALANAN_BASLA_0
    assert huidu.cerceve(0x18, 0x38, 0xF82F, huidu.basla_govdesi(1)) == YAKALANAN_BASLA_1


def test_bitmap_cercevesi_yakalamayla_ayni():
    bitmap = YAKALANAN_BITMAP_0[53:309]
    assert huidu.cerceve(0x19, 0x36, 0xF6B8, huidu.bitmap_govdesi(0, bitmap)) == YAKALANAN_BITMAP_0

    bos = huidu.cerceve(0x19, 0x39, 0xF82F, huidu.bitmap_govdesi(1, bytes(huidu.BITMAP_BOYUTU)))
    assert bos == YAKALANAN_BITMAP_1_BASLIK + bytes(huidu.BITMAP_BOYUTU) + YAKALANAN_BITMAP_1_SON


def test_bitir_cercevesi_yakalamayla_ayni():
    assert huidu.cerceve(0x1A, 0x37, 0xF6B8) == YAKALANAN_BITIR_0


def test_sira_ve_sayac_tasar():
    c = huidu.cerceve(0x1A, 0x1FF, 0x1F6B8)
    assert c[26] == 0xFF and c[28:30] == b"\xf6\xb8"


def test_gecersiz_bolge_ve_bitmap_reddedilir():
    with pytest.raises(ValueError):
        huidu.basla_govdesi(2)
    with pytest.raises(ValueError):
        huidu.bitmap_govdesi(0, bytes(10))


# ------------------------------------------------------------------
# Onay
# ------------------------------------------------------------------

def test_onay_yardimcisi_yakalamayla_ayni():
    assert _onay(0x18, 0x35) == YAKALANAN_ONAY


def test_yakalanan_onay_gecerli():
    huidu.onay_dogrula(YAKALANAN_ONAY, 0x18, 0x35)


@pytest.mark.parametrize("onay, komut, sira", [
    (YAKALANAN_ONAY, 0x19, 0x35),                        # yanlış komut
    (YAKALANAN_ONAY, 0x18, 0x36),                        # yanlış sıra no
    (YAKALANAN_ONAY[:-3] + b"\x00\x00\xaa", 0x18, 0x35),  # bozuk checksum
    (YAKALANAN_ONAY[:20], 0x18, 0x35),                   # eksik
    (_onay(0x18, 0x35, durum=b"\x00\x00\x00\x00\x00\x01"), 0x18, 0x35),  # hata kodu
])
def test_gecersiz_onay_reddedilir(onay, komut, sira):
    with pytest.raises(huidu.HuiduHatasi):
        huidu.onay_dogrula(onay, komut, sira)


# ------------------------------------------------------------------
# Metin -> bitmap
# ------------------------------------------------------------------

def _yanik_satirlar(bitmap):
    return [y for y in range(huidu.YUKSEKLIK) if any(bitmap[y * 16:(y + 1) * 16])]


def test_kisa_metin_tek_satir_kalir():
    assert huidu.satirlari_duzenle(["34ABC123"]) == ["34ABC123"]


def test_uzun_metin_ikiye_bolunur():
    duzen = huidu.satirlari_duzenle(["KARA LİSTE: 34ABC123 GEÇİŞ ENGELLENDİ"])
    assert len(duzen) == 2
    assert " ".join(duzen) == "KARA LİSTE: 34ABC123 GEÇİŞ ENGELLENDİ"


def test_bos_satirlar_atilir():
    assert huidu.satirlari_duzenle(["", "  ", "34ABC123"]) == ["34ABC123"]
    assert huidu.metin_bitmap([]) == bytes(huidu.BITMAP_BOYUTU)


def test_iki_satir_ust_ve_alt_yariya_cizilir():
    bitmap = huidu.metin_bitmap(["HOŞ GELDİNİZ", "34ABC123"])
    assert len(bitmap) == huidu.BITMAP_BOYUTU
    satirlar = _yanik_satirlar(bitmap)
    assert any(y < 8 for y in satirlar) and any(y >= 8 for y in satirlar)


def test_tek_satir_bitmap_dolu():
    bitmap = huidu.metin_bitmap(["34ABC123"])
    assert len(bitmap) == huidu.BITMAP_BOYUTU
    assert len(_yanik_satirlar(bitmap)) >= 8, "tek satır büyük yazıyla çizilmeli"


# ------------------------------------------------------------------
# Gönderim -- sahte kart
# ------------------------------------------------------------------

class SahteKart:
    """Localhost'ta kartı taklit eder: çerçeveleri doğrular, onaylar, kaydeder."""

    def __init__(self, onayla=True):
        self.onayla = onayla
        self.cerceveler = []
        self.sunucu = socket.socket()
        self.sunucu.bind(("127.0.0.1", 0))
        self.sunucu.listen()
        self.port = self.sunucu.getsockname()[1]
        threading.Thread(target=self._dongu, daemon=True).start()

    def _oku(self, s, n):
        veri = b""
        while len(veri) < n:
            parca = s.recv(n - len(veri))
            if not parca:
                return None
            veri += parca
        return veri

    def _dongu(self):
        while True:
            try:
                baglanti, _ = self.sunucu.accept()
            except OSError:
                return
            with baglanti:
                acik_sayac = None
                while True:
                    bas = self._oku(baglanti, 6)
                    if bas is None:
                        break
                    kalan = self._oku(baglanti, int.from_bytes(bas[4:6], "big") - 6)
                    if kalan is None:
                        break
                    c = bas + kalan
                    assert huidu.checksum(c[:-3]) == int.from_bytes(c[-3:-1], "big")
                    self.cerceveler.append(c)
                    if self.onayla:
                        # Gerçek kart gibi: 0x19/0x1A, 0x18'in sayacını taşımıyorsa 05 ile reddedilir.
                        if c[6] == huidu.KOMUT_BASLA:
                            acik_sayac = c[28:30]
                        ret = c[6] in (huidu.KOMUT_BITMAP, huidu.KOMUT_BITIR) and c[28:30] != acik_sayac
                        durum = b"\x05" + bytes(5) if ret else bytes(6)
                        baglanti.sendall(_onay(c[6], c[26], durum))

    def kapat(self):
        self.sunucu.close()


@pytest.fixture
def kart():
    k = SahteKart()
    yield k
    k.kapat()


def test_gonder_iki_bolgeyi_sirayla_yazar(kart):
    huidu.gonder("127.0.0.1", kart.port, ["HOŞ GELDİNİZ", "34ABC123"], zaman_asimi=2)
    assert [c[6] for c in kart.cerceveler] == [0x18, 0x19, 0x1A] * 2
    assert [c[35] for c in kart.cerceveler if c[6] == 0x18] == [0, 1]  # bölge no
    bitmap0, bitmap1 = (c[53:309] for c in kart.cerceveler if c[6] == 0x19)
    assert any(bitmap0)
    assert bitmap1 == bytes(huidu.BITMAP_BOYUTU), "tek bölge modunda bölge 1 boşaltılır"


def test_bolgenin_uc_cercevesi_ayni_sayaci_tasir(kart, monkeypatch):
    """Yakalamada bir bölgenin 0x18/0x19/0x1A çerçeveleri aynı sayacı taşıyor;
    farklı sayaçla kart 0x19'u 05 ile reddediyordu (2026-10-12 saha)."""
    sayaclar = iter(range(0x1000, 0x2000, 7))
    monkeypatch.setattr(huidu, "_sayac", lambda: next(sayaclar))
    huidu.gonder("127.0.0.1", kart.port, ["34ABC123"], zaman_asimi=2)
    for bolge in range(2):
        uc = kart.cerceveler[bolge * 3:(bolge + 1) * 3]
        assert len({c[28:30] for c in uc}) == 1


def test_gonder_iki_bolge_modunda_satirlari_ayirir(kart):
    huidu.gonder("127.0.0.1", kart.port, ["HOŞ GELDİNİZ", "34ABC123"], iki_bolge=True, zaman_asimi=2)
    bitmap0, bitmap1 = (c[53:309] for c in kart.cerceveler if c[6] == 0x19)
    assert any(bitmap0) and any(bitmap1)


def test_onay_gelmezse_hata():
    k = SahteKart(onayla=False)
    try:
        with pytest.raises(huidu.HuiduHatasi):
            huidu.gonder("127.0.0.1", k.port, ["TEST"], zaman_asimi=0.5)
    finally:
        k.kapat()


def test_kart_ulasilamazsa_hata():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # dinleyen yok -> bağlantı reddedilir
    with pytest.raises(huidu.HuiduHatasi):
        huidu.gonder("127.0.0.1", port, ["TEST"], zaman_asimi=0.5)


# ------------------------------------------------------------------
# led_panel entegrasyonu
# ------------------------------------------------------------------

def _huidu_ayarlari(port, **ek):
    # mesaj süresi 0: test bittikten sonra tetiklenecek zamanlayıcı bırakılmasın;
    # yenileme 0: uygulamanın arka plan yenileyicisi sahte karta beklenmedik yazmasın
    return {**led_panel.VARSAYILAN_AYARLAR, "led_mod": "huidu", "huidu_host": "127.0.0.1",
            "huidu_port": port, "huidu_mesaj_suresi": 0, "huidu_yenileme_sn": 0, **ek}


def test_led_panel_huidu_modu_satirlari_iletir(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(kart.port))
    assert led_panel.led_mesaj_gonder("HOŞ GELDİNİZ 34ABC123", satirlar=("HOŞ GELDİNİZ", "34ABC123")) is True
    assert len(kart.cerceveler) == 6


def test_led_panel_huidu_hatasinda_false_doner(monkeypatch):
    k = SahteKart(onayla=False)
    k.kapat()
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(k.port))
    assert led_panel.led_mesaj_gonder("TEST") is False


def test_testler_canli_led_ayarlarina_dokunmaz():
    """conftest LED ayar dosyasını geçici dizine yönlendirir; testler gerçek
    backend/config.json'ı ezmemeli ve oradaki panele mesaj göndermemeli."""
    gercek = os.path.join(led_panel.BACKEND_DIR, "config.json")
    assert os.path.abspath(led_panel.CONFIG_YOLU) != os.path.abspath(gercek)


# ------------------------------------------------------------------
# Görünür genişlik (NİZAMİYE paneli 64x32, yalnızca soldaki 64 sütunu gösterir)
# ------------------------------------------------------------------

def _yanik_sutunlar(bitmap):
    return {x for y in range(huidu.YUKSEKLIK) for x in range(huidu.GENISLIK)
            if bitmap[y * 16 + x // 8] >> (7 - x % 8) & 1}


@pytest.mark.parametrize("metin", [
    ["YETKİSİZ ARAÇ"], ["HOŞ GELDİNİZ"], ["KARA LİSTE"], ["SÜRESİ DOLDU"],
    ["34ABC1234"], ["PTS SİSTEMİ TEST MESAJI"], ["HOŞ GELDİNİZ", "34ABC123"],
])
def test_yazi_gorunur_genislige_sigar(metin):
    sutunlar = _yanik_sutunlar(huidu.metin_bitmap(metin, genislik=64))
    assert sutunlar, "bir şey çizilmeli"
    assert max(sutunlar) < 64, "64 px panelde sağdaki sütunlar görünmez, yazı kesilirdi"


def test_pts_exe_gibi_64_pxin_ortasina_cizer():
    # Pts.exe "T.P.A.O."yu x=13..50'ye çizmişti: ortası 31.5
    sutunlar = _yanik_sutunlar(huidu.metin_bitmap(["T.P.A.O."], genislik=64))
    assert abs((min(sutunlar) + max(sutunlar)) / 2 - 31.5) <= 2


def test_128_genislikte_tum_bitmap_kullanilir():
    assert max(_yanik_sutunlar(huidu.metin_bitmap(["YETKİSİZ ARAÇ 34ABC123"], genislik=128))) >= 64


@pytest.mark.parametrize("genislik", [0, 7, 129])
def test_gecersiz_genislik_reddedilir(genislik):
    with pytest.raises(ValueError):
        huidu.metin_bitmap(["TEST"], genislik=genislik)


def test_led_panel_genislik_ayarini_iletir(kart, monkeypatch):
    ayarlar = dict(_huidu_ayarlari(kart.port), huidu_genislik=64, huidu_iki_bolge=True)
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: ayarlar)
    assert led_panel.led_mesaj_gonder("YETKİSİZ ARAÇ: 34TD1234", satirlar=("YETKİSİZ ARAÇ", "34TD1234"))
    for c in kart.cerceveler:
        if c[6] == huidu.KOMUT_BITMAP:
            assert max(_yanik_sutunlar(c[53:309])) < 64


# ------------------------------------------------------------------
# Bekleme yazısı (T.P.A.O.): araç mesajından sonra panele geri dönülür
# ------------------------------------------------------------------

def _bitmapler(kart):
    return [c[53:309] for c in kart.cerceveler if c[6] == huidu.KOMUT_BITMAP]


def _bekle(kosul, sure=3.0):
    import time
    bitis = time.monotonic() + sure
    while time.monotonic() < bitis:
        if kosul():
            return True
        time.sleep(0.02)
    return kosul()


# İki bölgeli panelde bekleme ekranı: T.P.A.O. üst, TRAKYA alt -- birlikte ortalı
BEKLEME_UST, BEKLEME_ALT = huidu.bekleme_bitmapleri("T.P.A.O.", "TRAKYA", 64)



def test_arac_mesajindan_sonra_bekleme_yazisina_doner(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku",
                        lambda: _huidu_ayarlari(kart.port, huidu_mesaj_suresi=0.2, huidu_iki_bolge=True))
    assert led_panel.led_mesaj_gonder("x", satirlar=("YETKİSİZ ARAÇ", "34TD1234"))
    assert _bekle(lambda: len(_bitmapler(kart)) == 4)
    assert _bitmapler(kart)[2:] == [BEKLEME_UST, BEKLEME_ALT]


def test_sure_dolmadan_yeni_mesaj_gelirse_eski_zamanlayici_yazmaz(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku",
                        lambda: _huidu_ayarlari(kart.port, huidu_mesaj_suresi=0.3, huidu_iki_bolge=True))
    led_panel.led_mesaj_gonder("x", satirlar=("HOŞ GELDİNİZ", "34ABC123"))
    led_panel.led_mesaj_gonder("y", satirlar=("KARA LİSTE", "06XYZ99"))
    assert _bekle(lambda: len(_bitmapler(kart)) >= 6)
    import time
    time.sleep(0.5)
    bitmapler = _bitmapler(kart)
    assert len(bitmapler) == 6, "iki mesaj + yalnızca BİR kez bekleme yazısı"
    assert bitmapler[4:] == [BEKLEME_UST, BEKLEME_ALT]


def test_sure_sifirsa_bekleme_yazisina_donulmez(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(kart.port))
    led_panel.led_mesaj_gonder("x", satirlar=("HOŞ GELDİNİZ", "34ABC123"))
    import time
    time.sleep(0.3)
    assert len(_bitmapler(kart)) == 2


def test_bekleme_yazisi_dogrudan_gosterilir(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(kart.port, huidu_iki_bolge=True))
    assert led_panel._bekleme_yazisina_don() is True
    assert _bitmapler(kart) == [BEKLEME_UST, BEKLEME_ALT]


def test_huidu_modunda_degilse_bekleme_yazisi_gonderilmez(monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: dict(led_panel.VARSAYILAN_AYARLAR))
    assert led_panel._bekleme_yazisina_don() is False


def _panel_satirlari(ust, alt):
    """İki bölgeyi alt alta birleştirip 32 satırın yanık olanlarını döner."""
    return [y for y in range(32) if any((ust + alt)[y * 16:(y + 1) * 16])]


def test_bekleme_ekrani_ortali_ve_kenar_bosluklu():
    satirlar = _panel_satirlari(BEKLEME_UST, BEKLEME_ALT)
    ust_bosluk, alt_bosluk = min(satirlar), 31 - max(satirlar)
    assert abs(ust_bosluk - alt_bosluk) <= 1, "iki satır 32 px'e göre dikey ortalı"
    assert ust_bosluk >= 4, "ekranın tamamını kaplamamalı"
    sutunlar = _yanik_sutunlar(BEKLEME_UST) | _yanik_sutunlar(BEKLEME_ALT)
    assert min(sutunlar) >= huidu.BEKLEME_KENAR_PX and max(sutunlar) < 64 - huidu.BEKLEME_KENAR_PX


def test_trakya_tpaodan_kucuk():
    tpao = huidu.bekleme_bitmapleri("T.P.A.O.", "", 64)
    trakya_harf = [y for y in _panel_satirlari(BEKLEME_UST, BEKLEME_ALT) if y >= 16]
    tpao_harf = _panel_satirlari(*tpao)
    assert len(trakya_harf) < len(tpao_harf)


def test_alt_satir_bossa_tek_satir_ortalanir(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(
        kart.port, huidu_iki_bolge=True, huidu_bekleme_yazisi_2=""))
    assert led_panel._bekleme_yazisina_don() is True
    assert _bitmapler(kart) == list(huidu.bekleme_bitmapleri("T.P.A.O.", "", 64)), "tek satır da ortalı"


def test_tek_bolgede_iki_satir_bekleme_yazisi_ust_bolgede(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(kart.port, huidu_iki_bolge=False))
    assert led_panel._bekleme_yazisina_don() is True
    ust, alt = _bitmapler(kart)
    assert ust == huidu.metin_bitmap(["T.P.A.O.", "TRAKYA"], genislik=64)
    assert alt == bytes(huidu.BITMAP_BOYUTU)


# ------------------------------------------------------------------
# Birden çok panel: her panel yalnızca kendi kameralarının araçlarını gösterir
# (NİZAMİYE paneli 224: nizamiye giriş/çıkış; LOJMAN paneli 242: lojman giriş/çıkış)
# ------------------------------------------------------------------

@pytest.fixture
def iki_kart():
    nizamiye, lojman = SahteKart(), SahteKart()
    yield nizamiye, lojman
    nizamiye.kapat()
    lojman.kapat()


def _iki_panel_ayarlari(nizamiye, lojman, **ek):
    return _huidu_ayarlari(0, huidu_paneller=[
        {"ad": "NİZAMİYE", "host": "127.0.0.1", "port": nizamiye.port, "kameralar": ["niz-giris", "niz-cikis"]},
        {"ad": "LOJMAN", "host": "127.0.0.1", "port": lojman.port, "kameralar": ["loj-giris", "loj-cikis"]},
    ], **ek)


@pytest.mark.parametrize("kamera, nizamiyeye, lojmana", [
    ("niz-giris", 6, 0), ("niz-cikis", 6, 0), ("loj-giris", 0, 6), ("loj-cikis", 0, 6),
])
def test_arac_yalnizca_kendi_kamerasinin_paneline_yazilir(iki_kart, monkeypatch, kamera, nizamiyeye, lojmana):
    nizamiye, lojman = iki_kart
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _iki_panel_ayarlari(nizamiye, lojman))
    assert led_panel.led_mesaj_gonder("x", satirlar=("PERSONEL", "34ABC123"), kamera_idleri=[kamera])
    assert (len(nizamiye.cerceveler), len(lojman.cerceveler)) == (nizamiyeye, lojmana)


def test_hicbir_panele_bagli_olmayan_kamera_yazilmaz(iki_kart, monkeypatch):
    nizamiye, lojman = iki_kart
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _iki_panel_ayarlari(nizamiye, lojman))
    assert led_panel.led_mesaj_gonder("x", satirlar=("PERSONEL", "34ABC123"), kamera_idleri=[]) is True
    assert not nizamiye.cerceveler and not lojman.cerceveler


def test_test_mesaji_ve_bekleme_yazisi_tum_panellere(iki_kart, monkeypatch):
    nizamiye, lojman = iki_kart
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _iki_panel_ayarlari(nizamiye, lojman))
    assert led_panel.led_mesaj_gonder("PTS TEST")  # kamera_idleri None: /led/test
    assert len(nizamiye.cerceveler) == len(lojman.cerceveler) == 6
    assert led_panel._bekleme_yazisina_don() is True
    assert len(nizamiye.cerceveler) == len(lojman.cerceveler) == 12


def test_ulasilamayan_panel_digerini_engellemez(iki_kart, monkeypatch):
    nizamiye, lojman = iki_kart
    nizamiye.kapat()  # NİZAMİYE kapalı/ulaşılamaz
    ayarlar = _iki_panel_ayarlari(nizamiye, lojman)
    for p in ayarlar["huidu_paneller"]:
        p["kameralar"] = []  # ikisi de tüm kameralar
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: ayarlar)
    assert led_panel.led_mesaj_gonder("x", satirlar=("PERSONEL", "34ABC123"), kamera_idleri=["niz-giris"]) is False
    assert len(lojman.cerceveler) == 6, "LOJMAN yine de yazılmalı"


def test_zamanlayici_yalnizca_kendi_panelini_geri_dondurur(iki_kart, monkeypatch):
    nizamiye, lojman = iki_kart
    monkeypatch.setattr(led_panel, "ayarlari_oku",
                        lambda: _iki_panel_ayarlari(nizamiye, lojman, huidu_mesaj_suresi=0.2, huidu_iki_bolge=True))
    led_panel.led_mesaj_gonder("x", satirlar=("PERSONEL", "34ABC123"), kamera_idleri=["loj-giris"])
    assert _bekle(lambda: len(_bitmapler(lojman)) == 4)
    assert _bitmapler(lojman)[2:] == [BEKLEME_UST, BEKLEME_ALT]
    assert not nizamiye.cerceveler


def test_panel_listesi_bossa_eski_tek_ip_ayari_kullanilir(kart, monkeypatch):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(kart.port))
    assert led_panel.huidu_panelleri(_huidu_ayarlari(kart.port)) == [
        {"ad": "127.0.0.1", "host": "127.0.0.1", "port": kart.port, "kameralar": []}]
    assert led_panel.led_mesaj_gonder("x", satirlar=("PERSONEL", "34ABC123"), kamera_idleri=["herhangi"])
    assert len(kart.cerceveler) == 6


# ------------------------------------------------------------------
# Bekleme yazısını düzenli yenileme (2026-10-12): kart yazıyı bir süre sonra
# bırakıp boş ekrana / kendi programına dönüyordu.
# ------------------------------------------------------------------

@pytest.fixture
def temiz_panel_durumu():
    led_panel._panel_durumlari.clear()
    yield
    led_panel._panel_durumlari.clear()


def test_bostaki_panel_duzenli_yeniden_yazilir(kart, monkeypatch, temiz_panel_durumu):
    monkeypatch.setattr(led_panel, "ayarlari_oku",
                        lambda: _huidu_ayarlari(kart.port, huidu_yenileme_sn=60, huidu_iki_bolge=True))
    t0 = 1000.0
    assert led_panel.bekleme_yazisini_yenile_tik(t0) == 1          # hiç yazılmamış: hemen
    assert _bitmapler(kart) == [BEKLEME_UST, BEKLEME_ALT]
    assert led_panel.bekleme_yazisini_yenile_tik(t0 + 30) == 0     # aralık dolmadı
    durum = led_panel._durum({"host": "127.0.0.1", "port": kart.port})
    durum.son_yazim = t0
    assert led_panel.bekleme_yazisini_yenile_tik(t0 + 61) == 1     # 60 sn sonra yeniden
    assert len(_bitmapler(kart)) == 4


def test_arac_mesaji_gosterilirken_yenileme_yapilmaz(kart, monkeypatch, temiz_panel_durumu):
    monkeypatch.setattr(led_panel, "ayarlari_oku",
                        lambda: _huidu_ayarlari(kart.port, huidu_yenileme_sn=60, huidu_mesaj_suresi=10))
    durum = led_panel._durum({"host": "127.0.0.1", "port": kart.port})
    durum.son_mesaj = durum.son_yazim = 1000.0
    assert led_panel.bekleme_yazisini_yenile_tik(1005.0) == 0      # mesaj hâlâ ekranda
    assert led_panel.bekleme_yazisini_yenile_tik(1061.0) == 1      # mesaj süresi ve aralık geçti


def test_mesaj_suresi_sifirsa_mesajin_uzerine_yazilmaz(kart, monkeypatch, temiz_panel_durumu):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(kart.port, huidu_yenileme_sn=60))
    durum = led_panel._durum({"host": "127.0.0.1", "port": kart.port})
    durum.son_mesaj = durum.son_yazim = 1000.0
    assert led_panel.bekleme_yazisini_yenile_tik(5000.0) == 0


def test_yenileme_kapaliyken_ve_huidu_disinda_yazilmaz(kart, monkeypatch, temiz_panel_durumu):
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(kart.port))  # yenileme 0
    assert led_panel.bekleme_yazisini_yenile_tik(1000.0) == 0
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: {**led_panel.VARSAYILAN_AYARLAR, "huidu_yenileme_sn": 60})
    assert led_panel.bekleme_yazisini_yenile_tik(1000.0) == 0
    assert not kart.cerceveler


def test_mesaj_gonderilemese_de_bekleme_yazisina_donus_kurulur(monkeypatch, temiz_panel_durumu):
    k = SahteKart(onayla=False)  # kart cevap vermiyor: mesaj yarıda kalır
    try:
        monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(k.port, huidu_mesaj_suresi=30))
        monkeypatch.setattr(huidu, "gonder", lambda *a, **kw: (_ for _ in ()).throw(huidu.HuiduHatasi("meşgul")))
        assert led_panel.led_mesaj_gonder("x", satirlar=("PERSONEL", "34ABC123")) is False
        durum = led_panel._durum({"host": "127.0.0.1", "port": k.port})
        assert durum.zamanlayici is not None, "önceden hata olunca geri dönüş hiç kurulmuyordu"
        durum.zamanlayici.cancel()
    finally:
        k.kapat()


def test_ulasilamayan_panel_her_turda_denenmez(monkeypatch, temiz_panel_durumu):
    k = SahteKart()
    k.kapat()
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: _huidu_ayarlari(k.port, huidu_yenileme_sn=60))
    assert led_panel.bekleme_yazisini_yenile_tik(1000.0) == 0
    durum = led_panel._durum({"host": "127.0.0.1", "port": k.port})
    assert durum.son_yazim == 1000.0  # bir sonraki deneme 60 sn sonra


@pytest.mark.parametrize("plaka", ["34 MRU 013", "34 MRU 0133", "06 A 1234", "34MRU013"])
def test_plaka_iki_satira_bolunmez(plaka):
    """2026-10-14 saha: 64 px'lik panelde "34 MRU 013", "34 MRU" / "013"
    diye ikiye bölünüyordu. Plaka tek satırda ve yazı kesilmeden çizilmeli."""
    assert huidu.satirlari_duzenle([plaka]) == [plaka]
    yanik = _yanik_satirlar(huidu.metin_bitmap([plaka]))
    # Tek satır: yanan piksel satırları kesintisiz tek bir blok olmalı.
    assert yanik == list(range(yanik[0], yanik[-1] + 1))
    assert huidu._sigan_boyut(plaka, huidu.YUKSEKLIK, 20, 64) >= 8


def test_tek_satira_hic_sigmayan_metin_yine_bolunur():
    assert len(huidu.satirlari_duzenle(["HOS GELDINIZ SAYIN MISAFIRIMIZ"])) == 2


# ------------------------------------------------------------------ kart arama (2026-12)
# Nizamiye kartının HD2018 aramasına UDP yanıtı (574 bayt), 172.17.1.239'daki pktmon
# kaydından (2026-12-23). Sondaki sıfırlar kısaltıldı.
YAKALANAN_ARAMA_YANITI = bytes.fromhex(
    "4852A7FF607C66A090C1F45F27020B869458001C1B00021F00000001000AFF2FFF89FF06430E00400020010100000100"
    "0100000100000000E00111AC00FFFFFF010111AC6000220001D1FFFF00000000A7FF607C66A090C1F45F27020B869458"
    "4500360032005F00310036003600390033003700310033003500370020004E0030015A0041004D003001590045000000"
    "000000000000000000000000000000000000000000000000000400000008000800000008001000080004001000080008"
    "7D742CC3AD958011005460013560000000313131000000000000000000000102060083000000FFFFFFFF500020001000"
    "000002000000000000000000000000010000000078482010340000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000028500060520805010153422E0061202461084004042C010C0823"
    "0E4249426801000072610225082162212560"
) + bytes(214) + bytes.fromhex("020000366EAA")
# HD2018'in 5 sn'de bir yayınladığı istek (aynı kayıt).
YAKALANAN_ARAMA_ISTEGI = bytes.fromhex(
    "4854001b00281b0000000000000000000000000000000000000001000aff2fff89ff06470e0515aa")


def _yanit_degistir(yanit: bytes, **alanlar) -> bytes:
    """Yakalanan yanıtta IP/maske/ağ geçidini değiştirip sağlama toplamını yeniler."""
    b = bytearray(yanit)
    for ofset, ad in ((56, "ip"), (60, "maske"), (64, "ag_gecidi")):
        if ad in alanlar:
            b[ofset:ofset + 4] = bytes(int(x) for x in reversed(alanlar[ad].split(".")))
    b[-3:-1] = huidu.checksum(bytes(b[:-3])).to_bytes(2, "big")
    return bytes(b)


def test_arama_istegi_hd2018_ile_ayni():
    assert huidu.ARAMA_ISTEGI == YAKALANAN_ARAMA_ISTEGI


def test_arama_yaniti_hd2018_ekranindaki_degerleri_verir():
    k = huidu.arama_yanitini_coz(YAKALANAN_ARAMA_YANITI)
    assert k == {"kimlik": CIHAZ_ID.hex().upper(), "ip": "172.17.1.224", "maske": "255.255.255.0",
                 "ag_gecidi": "172.17.1.1", "mac": "60:00:22:00:01:d1", "ad": "E62_1669371357 NİZAMİYE"}
    # HD2018'deki "Kart IDsi" ile aynı biçim.
    assert huidu.kimlik_guid(k["kimlik"]) == "7C60FFA7-A066-C190-F45F-27020B869458"
    assert huidu.kimlik_guid(None) is None and huidu.kimlik_guid("ABCD") is None


def test_lojmanin_bozuk_ayari_okunur():
    """Sahada (2026-12) HD2018'de görülen: maske 239.115.211.0, ağ geçidi 164.17.0.0."""
    bozuk = _yanit_degistir(YAKALANAN_ARAMA_YANITI, ip="172.17.1.242", maske="239.115.211.0", ag_gecidi="164.17.0.0")
    k = huidu.arama_yanitini_coz(bozuk)
    assert (k["ip"], k["maske"], k["ag_gecidi"]) == ("172.17.1.242", "239.115.211.0", "164.17.0.0")


@pytest.mark.parametrize("bozma", [
    lambda b: b[:-3] + bytes([b[-3] ^ 1]) + b[-2:],      # sağlama toplamı
    lambda b: b"HT" + b[2:],                              # yanıt değil
    lambda b: b[:20] + bytes([0x18]) + b[21:],            # başka komut
    lambda b: b[:200],                                    # kısa
    lambda b: b"",
])
def test_gecersiz_arama_yaniti_reddedilir(bozma):
    assert huidu.arama_yanitini_coz(bozma(YAKALANAN_ARAMA_YANITI)) is None


def test_kart_ara_udp_ile_yanit_toplar():
    """Sahte kart: UDP'de isteği bekler, HD2018 kaydındaki yanıtı (iki kez, kartlar gibi) yollar;
    araya bozuk bir paket karışır. Sonuç kimliğe göre tekilleşir."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(3)
    gelen = []

    def kart():
        try:
            veri, adres = s.recvfrom(2048)
        except socket.timeout:
            return
        gelen.append(veri)
        for paket in (b"cop", YAKALANAN_ARAMA_YANITI, YAKALANAN_ARAMA_YANITI):
            s.sendto(paket, adres)

    t = threading.Thread(target=kart)
    t.start()
    try:
        kartlar = huidu.kart_ara(["127.0.0.1"], port=s.getsockname()[1], sure=1.0, kaynak_port=0)
    finally:
        t.join()
        s.close()
    assert gelen == [YAKALANAN_ARAMA_ISTEGI]
    assert len(kartlar) == 1 and kartlar[0]["ip"] == "172.17.1.224" and kartlar[0]["yanit_ip"] == "127.0.0.1"


def test_kart_ara_yanit_yoksa_bos_doner():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))          # isteği alır ama yanıt vermez
    try:
        assert huidu.kart_ara(["127.0.0.1"], port=s.getsockname()[1], sure=0.3, kaynak_port=0) == []
    finally:
        s.close()


# ------------------------------------------------------------------ ağ ayarını yazma (2026-12-23)
# HD2018 > Ayarlar: Lojman kartına aynı değerler yeniden yazılırken (Nizamiye PC kaydı).
YAKALANAN_AG_AYARI = bytes.fromhex(
    "4854001f008d10a4fff27c146e2ba79b3427e02283964100000002003900511a"
    "00000002ac1101f2ffffff00ac11010160002201400000000100110001010000"
    "001100400011ffffffff323032362f31322f32332031363a34333a30362c2c68"
    "64323031382c43353638304331432d313841342d343334412d383133312d3644"
    "3932423244313746384421faaa")
YAKALANAN_AG_AYARI_ONAYI = bytes.fromhex("4852a4fff27c146e2ba79b3427e022839641001c1000000000000002087faa")


def test_ag_ayari_cercevesi_hd2018_ile_ayni():
    from datetime import datetime
    c = huidu.ag_ayari_cercevesi("A4FFF27C146E2BA79B3427E022839641", "172.17.1.242", "255.255.255.0",
                                 "172.17.1.1", "60:00:22:01:40:00", datetime(2026, 12, 23, 16, 43, 6))
    assert c == YAKALANAN_AG_AYARI
    # Kartın bu çerçeveye onayı, ekran komutlarının onayıyla aynı biçimde (komut 0x10, sıra 2).
    huidu.onay_dogrula(YAKALANAN_AG_AYARI_ONAYI, huidu.KOMUT_AG_AYARI, c[26])


def test_ag_ayari_cercevesi_alanlari():
    from datetime import datetime
    c = huidu.ag_ayari_cercevesi(CIHAZ_ID.hex(), "172.17.1.224", "255.255.255.0", "172.17.1.1",
                                 "60-00-22-00-01-D1", datetime(2027, 1, 2, 3, 4, 5))
    assert len(c) == len(YAKALANAN_AG_AYARI) and c[:7] == YAKALANAN_AG_AYARI[:7]
    assert c[7:23] == CIHAZ_ID and c[36:40] == bytes([172, 17, 1, 224]) and c[48:54] == bytes.fromhex("6000220001d1")
    assert c[74:93] == b"2027/01/02 03:04:05" and c[93:101] == b",,hd2018"
    assert huidu.checksum(c[:-3]) == int.from_bytes(c[-3:-1], "big") and c[-1] == 0xAA
    # Bilinmeyen alanlar HD2018'deki gibi kalır.
    assert c[23:36] == YAKALANAN_AG_AYARI[23:36] and c[54:74] == YAKALANAN_AG_AYARI[54:74]


@pytest.mark.parametrize("alanlar", [
    {"kimlik_hex": "ABCD"}, {"ip": "172.17.1"}, {"maske": "255.255.255.256"}, {"ag_gecidi": ""}, {"mac": "60:00:22"},
])
def test_gecersiz_ag_ayari_reddedilir(alanlar):
    v = {"kimlik_hex": CIHAZ_ID.hex(), "ip": "172.17.1.224", "maske": "255.255.255.0", "ag_gecidi": "172.17.1.1",
         "mac": "60:00:22:00:01:d1", **alanlar}
    with pytest.raises(ValueError):
        huidu.ag_ayari_cercevesi(**v)


def test_ag_ayari_yaz_karta_gonderir_onayi_dogrular(kart):
    huidu.ag_ayari_yaz("127.0.0.1", CIHAZ_ID.hex(), "172.17.1.224", "255.255.255.0", "172.17.1.1",
                       "60:00:22:00:01:d1", port=kart.port, zaman_asimi=2)
    assert len(kart.cerceveler) == 1 and kart.cerceveler[0][6] == huidu.KOMUT_AG_AYARI
    # Başka kartın kimliğiyle: kart (sahte) kendi kimliğiyle yanıt verir -> reddedilir.
    with pytest.raises(huidu.HuiduHatasi, match="başka bir kart"):
        huidu.ag_ayari_yaz("127.0.0.1", "A4FFF27C146E2BA79B3427E022839641", "172.17.1.242", "255.255.255.0",
                           "172.17.1.1", "60:00:22:01:40:00", port=kart.port, zaman_asimi=2)


def test_ag_ayari_yaz_kart_reddederse_hata():
    k = SahteKart(onayla=False)            # onay göndermez
    try:
        with pytest.raises(huidu.HuiduHatasi):
            huidu.ag_ayari_yaz("127.0.0.1", CIHAZ_ID.hex(), "172.17.1.224", "255.255.255.0", "172.17.1.1",
                               "60:00:22:00:01:d1", port=k.port, zaman_asimi=0.5)
    finally:
        k.kapat()
