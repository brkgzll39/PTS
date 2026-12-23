"""FastAPI uç noktaları için entegrasyon testleri (TestClient + geçici SQLite).

NOT: Bu dosya fastapi + sqlalchemy gerektirir. Bu depo bu testleri yazan
oturumun kum havuzunda (dış paket erişimi organizasyon politikasıyla kapalı
olduğu için) çalıştırılamadı — kullanıcının kendi ortamında ya da CI'da
(bkz. .github/workflows/tests.yml) çalışır. Testler, `tests/conftest.py`
içinde ayarlanan geçici bir SQLite veritabanı ve sabit test secret'larıyla
tamamen izole çalışacak şekilde tasarlandı.
"""
import json
import os
import time
from datetime import datetime, timedelta

import re

import pytest
from fastapi.testclient import TestClient

from backend import lisans
from backend import main as pts_main
from backend.main import app


@pytest.fixture(autouse=True)
def _hiz_sinirlayicilari_sifirla():
    """Test paketi aynı IP'den ("testclient") yüzlerce giriş/kayıt isteği yapar;
    IP başına hız sınırı (dakikada 20 giriş / 120 otomatik kayıt) testler
    arasında birikip rastgele testlere 429 döndürüyordu (2026-10-05 ilk tam
    koşu). Her testten ÖNCE sayaçlar sıfırlanır; sınırın kendisini ölçen testler
    kendi içinde yine tam sınırı kullanabilir."""
    for sinirlayici in (pts_main._hiz_sinir_giris, pts_main._hiz_sinir_otomatik_kayit,
                        pts_main._hiz_sinir_arvento_webhook):
        sinirlayici.sifirla()
    yield


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def admin_token(client):
    """İlk yönetici hesabını bir kez oluşturur ve token döner (modül genelinde paylaşılır)."""
    r = client.post("/auth/ilk-yonetici", json={"kullanici_adi": "admin", "parola": "GucluParola123!"})
    assert r.status_code == 200, r.text
    r2 = client.post("/auth/giris", json={"kullanici_adi": "admin", "parola": "GucluParola123!"})
    assert r2.status_code == 200, r2.text
    return r2.json()["token"]


@pytest.fixture(scope="module")
def admin_header(admin_token):
    """`yetkili_header`in modül kapsamlı (module-scope) eşi: module-scope
    fixture'lar fonksiyon kapsamlı `yetkili_header`e bağımlı OLAMAZ (pytest
    "ScopeMismatch" verir -- 2026-10-05 ilk tam koşuda 56 test bu yüzden
    hata aldı)."""
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture
def yetkili_header(admin_header):
    return admin_header


def _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, kullanici_adi: str, rol: str, kisi_id: int = None) -> dict:
    """Verilen role sahip yeni bir kullanıcı oluşturur (yönetici gerektirir),
    onunla giriş yapar ve Authorization header'ını döner. RBAC testlerinde
    kullanılır. `kisi_id`, yalnızca rol="sakin" iken anlamlıdır (bkz.
    main.py::_sakin_kisi_id_dogrula)."""
    govde = {"kullanici_adi": kullanici_adi, "parola": "GucluParola123!", "rol": rol}
    if kisi_id is not None:
        govde["kisi_id"] = kisi_id
    r = client.post("/kullanicilar", json=govde, headers=yetkili_header)
    assert r.status_code == 200, r.text
    r2 = client.post("/auth/giris", json={"kullanici_adi": kullanici_adi, "parola": "GucluParola123!"})
    assert r2.status_code == 200, r2.text
    return {"Authorization": f"Bearer {r2.json()['token']}"}


@pytest.fixture(scope="module")
def sakin_kisi_id(client, admin_header):
    """'sakin' (site sakini öz-hizmet portalı) RBAC/işlevsellik testlerinde
    kullanılacak, sakin hesabına bağlanacak Kişi kaydı."""
    r = client.post("/kisiler", json={
        "ad_soyad": "Sakin Test Kişi", "plaka_no": "34 SKN 01", "tip": "abone",
        "daire_departman": "A Blok Daire 5",
    }, headers=admin_header)
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def sakin_header(client, admin_token, sakin_kisi_id):
    return _rol_ile_kullanici_olustur_ve_giris_yap(
        client, {"Authorization": f"Bearer {admin_token}"}, "rbac-sakin", "sakin", kisi_id=sakin_kisi_id
    )


@pytest.fixture(scope="module")
def izleyici_header(client, admin_token):
    # NOT: module-scope bir fixture, fonksiyon-scope'lu `yetkili_header`'a değil
    # doğrudan module-scope `admin_token`'a bağımlı olmalı (aksi halde pytest
    # "ScopeMismatch" hatası verir — daha dar scope'lu bir fixture'a bağımlı
    # olamaz).
    return _rol_ile_kullanici_olustur_ve_giris_yap(
        client, {"Authorization": f"Bearer {admin_token}"}, "rbac-izleyici", "izleyici"
    )


@pytest.fixture(scope="module")
def operator_header(client, admin_token):
    return _rol_ile_kullanici_olustur_ve_giris_yap(
        client, {"Authorization": f"Bearer {admin_token}"}, "rbac-operator", "operatör"
    )


# ------------------------------------------------------------------
# Sağlık / temel
# ------------------------------------------------------------------

def test_saglik_kontrolu(client):
    r = client.get("/saglik")
    assert r.status_code == 200


def test_saglik_izleme_alanlari(client, monkeypatch):
    monkeypatch.delenv("PTS_HTTPS", raising=False)
    j = client.get("/saglik").json()
    assert j["durum"] == "calisiyor" and j["veritabani"] == "tamam"
    for alan in ("saglikli", "uyarilar", "kameralar", "son_kayit_dk", "son_yedek_saat", "disk_yuzde", "sertifika_kalan_gun"):
        assert alan in j
    assert j["sertifika_kalan_gun"] is None   # HTTPS kapalı

    monkeypatch.setattr(pts_main, "_sertifika_kalan_gun", lambda: 12)
    j = client.get("/saglik").json()
    assert j["saglikli"] is False
    assert any("sertifika" in u for u in j["uyarilar"])


def test_sertifika_kalan_gun_gercek_sertifikadan(monkeypatch, tmp_path):
    pytest.importorskip("cryptography")
    from backend import sertifika_olustur
    sertifika_olustur.olustur(str(tmp_path), ["127.0.0.1"], ["localhost"])
    monkeypatch.setenv("PTS_HTTPS_SERTIFIKA", str(tmp_path / "sunucu.crt"))
    monkeypatch.delenv("PTS_HTTPS", raising=False)
    assert pts_main._sertifika_kalan_gun() is None
    monkeypatch.setenv("PTS_HTTPS", "1")
    assert 395 <= pts_main._sertifika_kalan_gun() <= 397


def test_sertifika_bitis_alarmi_gunde_bir_kez(client, monkeypatch):
    from backend import models
    monkeypatch.setattr(pts_main, "_sertifika_son_alarm_gunu", None)
    db = pts_main.SessionLocal()
    try:
        once = db.query(models.Alarm).filter(models.Alarm.alarm_tipi == "sertifika_bitiyor").count()
        monkeypatch.setattr(pts_main, "_sertifika_kalan_gun", lambda: 45)
        pts_main._sertifika_bitis_bir_kontrol()   # 30 günden fazla: uyarı yok
        monkeypatch.setattr(pts_main, "_sertifika_kalan_gun", lambda: 20)
        pts_main._sertifika_bitis_bir_kontrol()
        pts_main._sertifika_bitis_bir_kontrol()   # aynı gün tekrar: yeni alarm yok
        sonra = db.query(models.Alarm).filter(models.Alarm.alarm_tipi == "sertifika_bitiyor").count()
    finally:
        db.close()
    assert sonra - once == 1


def test_sertifika_yetkilisi_oturumsuz_indirilir(client, monkeypatch, tmp_path):
    monkeypatch.setenv("PTS_HTTPS_CA", str(tmp_path / "yok.crt"))
    assert client.get("/pts-ca.crt").status_code == 404
    (tmp_path / "pts-ca.crt").write_text("-----BEGIN CERTIFICATE-----\nx\n-----END CERTIFICATE-----\n")
    monkeypatch.setenv("PTS_HTTPS_CA", str(tmp_path / "pts-ca.crt"))
    r = client.get("/pts-ca.crt")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/x-x509-ca-cert"
    assert "BEGIN CERTIFICATE" in r.text


# ------------------------------------------------------------------
# Kimlik doğrulama
# ------------------------------------------------------------------

def test_ilk_yonetici_ve_giris_akisi(client, admin_token):
    assert admin_token  # fixture zaten başarılı giriş yaptı

    # İkinci kez ilk yönetici oluşturmaya çalışmak reddedilmeli
    r = client.post("/auth/ilk-yonetici", json={"kullanici_adi": "baska", "parola": "GucluParola123!"})
    assert r.status_code == 409


def test_yanlis_parola_ile_giris_reddedilir(client):
    r = client.post("/auth/giris", json={"kullanici_adi": "admin", "parola": "yanlis-parola"})
    assert r.status_code == 401


def test_tokensiz_korumali_uc_noktaya_erisim_reddedilir(client):
    r = client.get("/kisiler")
    assert r.status_code == 401


def test_giris_deneme_kilitlemesi(client):
    """Var olmayan bir kullanıcı adıyla 5 başarısız denemeden sonra kilitlenmeli (429)."""
    kullanici_adi = "hic-var-olmayan-kullanici"
    for _ in range(5):
        r = client.post("/auth/giris", json={"kullanici_adi": kullanici_adi, "parola": "yanlis"})
        assert r.status_code == 401
    r = client.post("/auth/giris", json={"kullanici_adi": kullanici_adi, "parola": "yanlis"})
    assert r.status_code == 429


# ------------------------------------------------------------------
# Plaka yetki kontrolü (yetkili / yetkisiz / kara liste / süresi dolmuş / saat kısıtlaması)
# ------------------------------------------------------------------

def test_taninmayan_plaka_yetkisiz_gelir(client, yetkili_header):
    r = client.post("/kayitlar", json={"plaka_no": "06 ZZZ 999", "kamera_id": "TEST", "yon": "giris"},
                     headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["yetki_durumu"] == "yetkisiz"


def test_kayitli_abone_yetkili_gelir(client, yetkili_header):
    r = client.post("/kisiler", json={
        "ad_soyad": "Test Abone",
        "plaka_no": "34 TEST 01",
        "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kayitlar", json={"plaka_no": "34 TEST 01", "kamera_id": "TEST", "yon": "giris"},
                      headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["yetki_durumu"] == "yetkili"


def test_kara_listedeki_plaka_engellenir(client, yetkili_header):
    r = client.post("/kara-listesi", json={"plaka_no": "34 KARA 02", "sebep": "test"}, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kayitlar", json={"plaka_no": "34 KARA 02", "kamera_id": "TEST", "yon": "giris"},
                      headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["yetki_durumu"] == "kara_liste"


def test_kara_liste_farkli_bosluklu_girişte_de_eslesir(client, yetkili_header):
    """GÜVENLİK KÖK NEDEN REGRESYON TESTİ (2026-09-17): main.py::_plaka_yetki_kontrol
    kara liste kontrolünü önceden boşluksuz normalize edilmiş bir değerle
    (`_plaka_normalize`), boşluklu SAKLANAN `KaraListesi.plaka_no` (bkz.
    schemas.py::plaka_normalize, boşlukları KORUR) arasında DOĞRUDAN SQL
    eşitliğiyle yapıyordu -- iki taraf da farklı biçimde olduğu için ASLA
    eşleşmiyordu, yani kara liste engeli FİİLEN HİÇ ÇALIŞMIYORDU (yalnızca
    yukarıdaki test gibi aynı boşluk biçimiyle tesadüfen "çalışıyormuş gibi"
    görünebilirdi -- oysa o test de aslında başarısız olurdu, çünkü sorgu
    hiçbir zaman boşluklu bir değerle eşleşmiyordu). Bu test, kara listeye
    BOŞLUKSUZ girilen bir plakanın, kamerada BOŞLUKLU okunan aynı plakayı da
    doğru şekilde engellediğini kanıtlar."""
    r = client.post("/kara-listesi", json={"plaka_no": "34KARA03", "sebep": "test"}, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kayitlar", json={"plaka_no": "34 KARA 03", "kamera_id": "TEST", "yon": "giris"},
                      headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["yetki_durumu"] == "kara_liste"


def test_ek_plaka_yetkili_gelir(client, yetkili_header):
    """GÜVENLİK KÖK NEDEN REGRESYON TESTİ (2026-09-17): bir kişinin ek/ikincil
    plakası (bkz. POST /kisiler/{id}/plakalar) da aynı boşluk-normalizasyonu
    hatasından etkileniyordu -- gerçek bir geçişte hiçbir zaman "yetkili"
    olarak tanınmıyordu (yalnızca Kisi.plaka_no ANA plaka üzerinden yapılan
    eşleştirme -- Python tarafında zaten doğru normalize ediliyordu --
    çalışıyordu)."""
    r = client.post("/kisiler", json={
        "ad_soyad": "Ek Plaka Testi", "plaka_no": "34 EKA 01", "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kisi_id = r.json()["id"]

    r2 = client.post(f"/kisiler/{kisi_id}/plakalar", json={"plaka_no": "34 EKA 02"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text

    r3 = client.post("/kayitlar", json={"plaka_no": "34 EKA 02", "kamera_id": "TEST", "yon": "giris"},
                      headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["yetki_durumu"] == "yetkili"
    assert r3.json()["kisi_id"] == kisi_id


def test_suresi_dolmus_ziyaretci_dogru_isaretlenir(client, yetkili_header):
    gecmis_tarih = (datetime.now() - timedelta(days=1)).isoformat()
    r = client.post("/kisiler", json={
        "ad_soyad": "Eski Ziyaretci",
        "plaka_no": "34 ESKI 03",
        "tip": "ziyaretci",
        "bitis_tarihi": gecmis_tarih,
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kayitlar", json={"plaka_no": "34 ESKI 03", "kamera_id": "TEST", "yon": "giris"},
                      headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["yetki_durumu"] == "suresi_dolmus"


@pytest.mark.parametrize("kisi_tip, plaka, beklenen", [
    ("personel", "34 LED 01", "PERSONEL"),
    ("ziyaretci", "34 LED 02", "ZİYARETÇİ"),   # tanımlı (süresi geçerli) ziyaretçi
    (None, "34 LED 03", "ZİYARETÇİ"),          # tanınmayan/yetkisiz araç
    ("vip", "34 LED 04", "BÖLGE MÜDÜRÜ"),      # 2026-10-15: VIP listesi
    ("alt_isveren", "34 LED 05", "PERSONEL"),   # 2026-11-06: TPIC / servis tabelada PERSONEL
])
def test_led_panel_ust_satiri_personel_ziyaretci(client, yetkili_header, monkeypatch, kisi_tip, plaka, beklenen):
    """2026-10-12 kullanıcı isteği: panelde "HOŞ GELDİNİZ" yerine yetkili araçta
    PERSONEL, yetkisiz araçta ZİYARETÇİ; alt satırda plaka."""
    if kisi_tip:
        veri = {"ad_soyad": f"LED {kisi_tip}", "plaka_no": plaka, "tip": kisi_tip}
        if kisi_tip == "ziyaretci":
            veri["bitis_tarihi"] = (datetime.now() + timedelta(days=1)).isoformat()
        assert client.post("/kisiler", json=veri, headers=yetkili_header).status_code == 200
    gonderilen = []
    monkeypatch.setattr(pts_main.led_panel, "led_mesaj_gonder",
                        lambda mesaj, satirlar=None, **_: gonderilen.append(satirlar) or True)
    r = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    pts_main._led_kuyrugunu_bekle()  # LED arka planda gönderiliyor
    assert gonderilen == [(beklenen, plaka.upper())]


def test_vip_kisi_yetkili_sayilir_ve_tipi_kayda_yazilir(client, yetkili_header):
    """2026-10-15: VIP (Bölge Müdürü) aracı tanımlı araç gibi geçer; panel
    "Bölge Müdürü" yazabilsin diye kaydın kisi_tip_anlik'i "vip" olur."""
    r = client.post("/kisiler", json={"ad_soyad": "Bölge Müdürü", "plaka_no": "06 VIP 01", "tip": "vip"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["tip"] == "vip"
    r = client.post("/kayitlar", json={"plaka_no": "06 VIP 01", "kamera_id": "TEST", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["yetki_durumu"] == "yetkili"
    assert r.json()["kisi_tip_anlik"] == "vip"
    pts_main._led_kuyrugunu_bekle()


def test_led_panele_kameranin_idsi_iletilir(client, yetkili_header, monkeypatch):
    """Kayıtta kamera ADI tutulur; LED paneli eşleşmesi (hangi panel hangi
    kameranın aracını gösterir) cameras.json id'siyle yapılır."""
    monkeypatch.setattr(pts_main, "_kameralari_oku", lambda: [
        {"id": "kam-niz-giris", "ad": "NİZAMİYE GİRİŞ"}, {"id": "kam-loj-giris", "ad": "LOJMAN GİRİŞ"},
    ])
    gelen = []
    monkeypatch.setattr(pts_main.led_panel, "led_mesaj_gonder",
                        lambda mesaj, satirlar=None, kamera_idleri=None: gelen.append(kamera_idleri) or True)
    r = client.post("/kayitlar", json={"plaka_no": "34 LED 09", "kamera_id": "LOJMAN GİRİŞ", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    pts_main._led_kuyrugunu_bekle()
    assert gelen == [["kam-loj-giris"]]


def test_saat_disi_erisim_yetkisiz_sayilir(client, yetkili_header):
    """Bu regresyon testi özellikle önemli: schemas.py'deki tekrar tanımlanmış
    (duplicate) sınıflar yüzünden bu alanlar API'den API'ye hiç ulaşmıyordu.
    Burada saat penceresinin GERÇEKTEN uygulandığını uçtan uca doğruluyoruz."""
    simdi = datetime.now()
    # Şu andan 2 saat önce başlayıp 1 saat önce biten bir pencere: garanti olarak "şu an" dışında.
    baslangic = (simdi - timedelta(hours=2)).strftime("%H:%M")
    bitis = (simdi - timedelta(hours=1)).strftime("%H:%M")

    r = client.post("/kisiler", json={
        "ad_soyad": "Saat Kisitli Personel",
        "plaka_no": "34 SAAT 04",
        "tip": "personel",
        "giris_saati_baslangic": baslangic,
        "giris_saati_bitis": bitis,
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    olusturulan = r.json()
    # Alan gerçekten kaydedilmiş mi? (Sadece istek kabul edildi diye yetmez, geri de dönmeli.)
    assert olusturulan["giris_saati_baslangic"] == baslangic
    assert olusturulan["giris_saati_bitis"] == bitis

    r2 = client.post("/kayitlar", json={"plaka_no": "34 SAAT 04", "kamera_id": "TEST", "yon": "giris"},
                      headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["yetki_durumu"] == "yetkisiz", (
        "Saat penceresi dışında olmasına rağmen 'yetkili' döndü — "
        "muhtemelen schemas.py'deki alanlar API'ye ulaşmıyor"
    )


# ------------------------------------------------------------------
# Kamera: giriş doğrulama + lisans/limit kontrolü
# ------------------------------------------------------------------

def test_kamera_gecersiz_adres_semasi_reddedilir(client, yetkili_header, monkeypatch):
    # Lisans kontrolü doğrulamadan ÖNCE yapıldığı için, lisans durumuna (ve test
    # sırasına) bağlı kalmamak üzere lisans "aktif" taklit edilir.
    monkeypatch.setattr(pts_main, "_lisans_aktif_mi", lambda: True)
    r = client.post("/kameralar", json={"ad": "Test Kamera", "rtsp_url": "file:///etc/passwd", "yon": "giris"},
                     headers=yetkili_header)
    assert r.status_code == 400


def test_kamera_gecersiz_yon_reddedilir(client, yetkili_header, monkeypatch):
    monkeypatch.setattr(pts_main, "_lisans_aktif_mi", lambda: True)
    r = client.post("/kameralar", json={"ad": "Test Kamera", "rtsp_url": "rtsp://127.0.0.1/test", "yon": "yukari"},
                     headers=yetkili_header)
    assert r.status_code == 400


def test_lisanssiz_kamera_eklenemez(client, yetkili_header):
    r = client.get("/lisans", headers=yetkili_header)
    assert r.status_code == 200
    if r.json().get("aktif"):
        pytest.skip("Bu test sırasında lisans zaten aktifleştirilmiş (test sırası bağımlılığı)")
    r2 = client.post("/kameralar", json={"ad": "Kamera 1", "rtsp_url": "rtsp://127.0.0.1/test", "yon": "giris"},
                      headers=yetkili_header)
    assert r2.status_code == 403


def test_lisans_aktivasyonu_ve_kamera_limiti(client, yetkili_header):
    # kamera_limiti=1 olan, cihaza kilitli olmayan bir lisans üret ve aktive et.
    anahtar = lisans.uret("Test Site", kamera_limiti=1, gun=30)
    r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["aktif"] is True
    assert r.json()["kamera_limiti"] == 1

    r2 = client.post("/kameralar", json={"ad": "Kamera 1", "rtsp_url": "rtsp://127.0.0.1/kanal1", "yon": "giris"},
                      headers=yetkili_header)
    assert r2.status_code == 200, r2.text

    # Limit 1: ikinci kamera reddedilmeli
    r3 = client.post("/kameralar", json={"ad": "Kamera 2", "rtsp_url": "rtsp://127.0.0.1/kanal2", "yon": "cikis"},
                      headers=yetkili_header)
    assert r3.status_code == 403


def test_kamera_silme_loglanir(client, caplog, yetkili_header):
    """2026-09-20: bir kameranın kaldırılması (kazayla ya da kötü niyetle)
    önceden hiçbir yere loglanmıyordu (bkz. main.py::kamera_sil)."""
    anahtar = lisans.uret("Kamera Silme Test Site", kamera_limiti=5, gun=30)
    client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)
    r = client.post("/kameralar", json={
        "ad": "Silinecek Denetim Kamerası", "rtsp_url": "rtsp://127.0.0.1/silinecek", "yon": "giris",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kamera_id = r.json()["id"]
    with caplog.at_level("INFO", logger="pts"):
        r2 = client.delete(f"/kameralar/{kamera_id}", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert kamera_id in caplog.text
    assert "Silinecek Denetim Kamerası" in caplog.text

    # 2026-09-20 (devam, kullanıcı talebi): log dosyasına EK olarak kalıcı
    # `denetim_kayitlari` tablosuna da yazılmalı (bkz. main.py::_denetim_kaydet).
    r3 = client.get("/denetim-kayitlari", params={"eylem": "kamera_sil"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    aciklamalar = " ".join(k["aciklama"] for k in r3.json())
    assert kamera_id in aciklamalar
    assert "Silinecek Denetim Kamerası" in aciklamalar


def test_lisans_aktivasyonu_loglanir(client, caplog, yetkili_header):
    """2026-09-20: bir lisansın aktive edilmesi (hangi müşteri, hangi lisans
    id'si, ne zamana kadar) önceden hiçbir yere loglanmıyordu."""
    anahtar = lisans.uret("Loglama Test Müşterisi", kamera_limiti=2, gun=30)
    with caplog.at_level("INFO", logger="pts"):
        r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert "Loglama Test Müşterisi" in caplog.text
    assert r.json()["lisans_id"] in caplog.text

    r2 = client.get("/denetim-kayitlari", params={"eylem": "lisans_aktivasyon"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert any("Loglama Test Müşterisi" in k["aciklama"] for k in r2.json())


def test_lisans_kalan_gun_ve_yakinda_doluyor_bayragi(client, yetkili_header):
    """2026-09-20: lisans süresi dolmadan ÖNCE panelin uyarı gösterebilmesi
    için /lisans yanıtına eklenen kalan_gun/yakinda_doluyor alanlarını
    doğrular (bkz. main.py::_lisans_kalan_gun_ekle). ÖNCEKİ davranış tamamen
    ikiliydi (aktif/pasif) -- süre dolmadan hiçbir erken uyarı yoktu."""
    anahtar = lisans.uret("Kısa Süreli Müşteri", kamera_limiti=5, gun=5)
    r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["kalan_gun"] == 5
    assert r.json()["yakinda_doluyor"] is True

    r2 = client.get("/lisans", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["kalan_gun"] == 5
    assert r2.json()["yakinda_doluyor"] is True


def test_lisans_uzun_surede_yakinda_doluyor_false_doner(client, yetkili_header):
    anahtar = lisans.uret("Uzun Süreli Müşteri", kamera_limiti=5, gun=365)
    r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["kalan_gun"] == 365
    assert r.json()["yakinda_doluyor"] is False


def test_gecersiz_imzali_lisans_reddedilir(client, yetkili_header):
    sahte = "PTS1.eW9rLWJvenVsbXVzLXZlcmk.eW9rLWltemE"
    r = client.post("/lisans/aktive-et", json={"anahtar": sahte}, headers=yetkili_header)
    assert r.status_code == 400


# ------------------------------------------------------------------
# Görüntü saklama / otomatik temizlik
# ------------------------------------------------------------------
# NOT: Bu testler `_goruntu_temizle_calistir` fonksiyonunu (hem manuel
# /sistem/goruntu-temizle uç noktası hem de arka planda periyodik çalışan
# otomatik saklama görevi tarafından paylaşılan mantık) uçtan uca doğrular.
# Amaç: disk sürekli dolup sistemi "donmuş" gibi göstermesin diye eklenen bu
# otomasyonun, YANLIŞLIKLA yeni/güncel kayıtların görüntülerini silmediğini
# ve gerçekten SADECE eski kayıtları temizlediğini garanti altına almak.

def _test_goruntu_dosyasi_olustur(client, dosya_adi: str) -> str:
    from backend.main import GORUNTU_KLASORU
    os.makedirs(GORUNTU_KLASORU, exist_ok=True)
    tam_yol = os.path.join(GORUNTU_KLASORU, dosya_adi)
    with open(tam_yol, "wb") as f:
        f.write(b"sahte-goruntu-verisi")
    return tam_yol


def test_eski_goruntulu_kayit_temizlenir_yeni_olan_korunur(client, yetkili_header):
    from backend.database import SessionLocal
    from backend import models

    eski_dosya_adi = "test-eski-goruntu.jpg"
    yeni_dosya_adi = "test-yeni-goruntu.jpg"
    eski_tam_yol = _test_goruntu_dosyasi_olustur(client, eski_dosya_adi)
    yeni_tam_yol = _test_goruntu_dosyasi_olustur(client, yeni_dosya_adi)

    db = SessionLocal()
    try:
        eski_kayit = models.Kayit(
            plaka_no="34 ESK 99", kamera_id="TEST",
            tarih_saat=datetime.now() - timedelta(days=45),
            goruntu_yolu=eski_tam_yol,
        )
        yeni_kayit = models.Kayit(
            plaka_no="34 YEN 99", kamera_id="TEST",
            tarih_saat=datetime.now() - timedelta(hours=1),
            goruntu_yolu=yeni_tam_yol,
        )
        db.add_all([eski_kayit, yeni_kayit])
        db.commit()
    finally:
        db.close()

    try:
        r = client.post("/sistem/goruntu-temizle", params={"gun": 30}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        assert r.json()["silinen_goruntu"] >= 1

        assert not os.path.exists(eski_tam_yol), "30 günden eski görüntü silinmeliydi"
        assert os.path.exists(yeni_tam_yol), (
            "1 saat önceki kayıt YANLIŞLIKLA silindi — tarih filtresinde bir "
            "regresyon olabilir (otomatik saklama görevi de aynı fonksiyonu kullanıyor)"
        )
    finally:
        for yol in (eski_tam_yol, yeni_tam_yol):
            if os.path.exists(yol):
                os.remove(yol)


# ------------------------------------------------------------------
# GET /sistem/yedek — veritabanı yedeği indirme (RBAC), 2026-09-20
# ------------------------------------------------------------------
# Geniş kapsamlı bir kod denetiminde bu uç noktanın hiç test kapsamında
# olmadığı tespit edildi -- tam da "sessiz yetki sızıntısı" riski taşıyan
# türden bir uç nokta (tüm veritabanının HAM bir kopyasını indirir).

def test_sistem_yedek_yonetici_indirebilir(client, yetkili_header):
    r = client.get("/sistem/yedek", headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/octet-stream"
    assert len(r.content) > 0


def test_sistem_yedek_operator_yetkisiz_403_doner(client, operator_header):
    r = client.get("/sistem/yedek", headers=operator_header)
    assert r.status_code == 403, r.text


def test_sistem_yedek_izleyici_yetkisiz_403_doner(client, izleyici_header):
    r = client.get("/sistem/yedek", headers=izleyici_header)
    assert r.status_code == 403, r.text


def test_sistem_yedek_girissiz_401_doner(client):
    r = client.get("/sistem/yedek")
    assert r.status_code == 401, r.text


# ------------------------------------------------------------------
# GET /sakin/goruntu/{kayit_id} — sakinin kendi kaydının fotoğrafı (IDOR), 2026-09-20
# ------------------------------------------------------------------
# Bu uç nokta da denetimde test kapsamı dışı bulundu -- tam da bir sakinin
# BAŞKA bir sakinin fotoğrafını görüp göremediğini (IDOR) doğrulaması gereken,
# güvenlik açısından hassas bir sınır.

def _test_goruntulu_kayit_olustur(kisi_id, plaka_no: str, dosya_adi: str):
    """`_test_goruntu_dosyasi_olustur`ın aksine, ORM'i atlamadan doğrudan
    `kisi_id`ye bağlı gerçek bir dosyalı Kayit satırı oluşturur (normal
    `/kayitlar` POST akışı `goruntu_yolu` alanını hiç doldurmaz -- bu yalnızca
    `/kayitlar/otomatik`nın kamera yüklemesiyle dolar)."""
    from backend.database import SessionLocal
    from backend import models
    from backend.main import GORUNTU_KLASORU

    os.makedirs(GORUNTU_KLASORU, exist_ok=True)
    tam_yol = os.path.join(GORUNTU_KLASORU, dosya_adi)
    with open(tam_yol, "wb") as f:
        f.write(b"sahte-sakin-goruntusu")

    db = SessionLocal()
    try:
        kayit = models.Kayit(
            plaka_no=plaka_no, kamera_id="TEST-SAKIN-GORUNTU", tarih_saat=datetime.now(),
            kisi_id=kisi_id, goruntu_yolu=tam_yol,
        )
        db.add(kayit)
        db.commit()
        db.refresh(kayit)
        return kayit.id, tam_yol
    finally:
        db.close()


def test_sakin_kendi_kaydinin_goruntusunu_gorebilir(client, sakin_header, sakin_kisi_id):
    kayit_id, tam_yol = _test_goruntulu_kayit_olustur(sakin_kisi_id, "34 SKG 01", "test-sakin-kendi-goruntusu.jpg")
    try:
        r = client.get(f"/sakin/goruntu/{kayit_id}", headers=sakin_header)
        assert r.status_code == 200, r.text
        assert r.content == b"sahte-sakin-goruntusu"
    finally:
        if os.path.exists(tam_yol):
            os.remove(tam_yol)


def test_sakin_baska_kisinin_goruntusunu_goremez_idor(client, sakin_header, yetkili_header):
    """IDOR regresyonu: bir sakin, kendi kisi_id'sine ait OLMAYAN bir kayıt
    id'sini tahmin ederek o kaydın fotoğrafını görememeli (404, dosyanın var
    olup olmadığından bağımsız olarak -- bkz. main.py::sakin_goruntu)."""
    rk = client.post("/kisiler", json={
        "ad_soyad": "Başka Sakin Görüntü", "plaka_no": "34 BSG 02", "tip": "abone",
    }, headers=yetkili_header)
    baska_kisi_id = rk.json()["id"]
    kayit_id, tam_yol = _test_goruntulu_kayit_olustur(baska_kisi_id, "34 BSG 02", "test-baska-sakinin-goruntusu.jpg")
    try:
        r = client.get(f"/sakin/goruntu/{kayit_id}", headers=sakin_header)
        assert r.status_code == 404, r.text
    finally:
        if os.path.exists(tam_yol):
            os.remove(tam_yol)


def test_sakin_goruntu_dosyasi_diskte_yoksa_404_doner(client, sakin_header, sakin_kisi_id):
    """Kayıt kendisine ait olsa bile, dosya diskten (örn. temizlik görevi
    tarafından) silinmişse hâlâ 404 dönmeli, 500 değil."""
    from backend.database import SessionLocal
    from backend import models

    db = SessionLocal()
    try:
        kayit = models.Kayit(
            plaka_no="34 SKG 03", kamera_id="TEST-SAKIN-GORUNTU", tarih_saat=datetime.now(),
            kisi_id=sakin_kisi_id, goruntu_yolu="/tmp/bu-dosya-hic-var-olmadi-pts-test.jpg",
        )
        db.add(kayit)
        db.commit()
        db.refresh(kayit)
        kayit_id = kayit.id
    finally:
        db.close()

    r = client.get(f"/sakin/goruntu/{kayit_id}", headers=sakin_header)
    assert r.status_code == 404, r.text


def test_sakin_goruntu_olmayan_kayit_id_404_doner(client, sakin_header):
    r = client.get("/sakin/goruntu/999999999", headers=sakin_header)
    assert r.status_code == 404, r.text


def test_sakin_goruntu_personel_rolune_kapali_403_doner(client, izleyici_header):
    """Bu uç nokta yalnızca 'sakin' rolüne açık -- personel (izleyici dahil)
    kendi ayrı uçlarını (`/goruntuler/{dosya_adi}`) kullanmalı."""
    r = client.get("/sakin/goruntu/1", headers=izleyici_header)
    assert r.status_code == 403, r.text


# ------------------------------------------------------------------
# Bilinen plakaya göre OCR düzeltmesi (veritabanı çapraz kontrolü)
# ------------------------------------------------------------------
# Bu, doğruluğu artırmak için eklenen bir tekniktir: OCR tek bir karakteri
# yanlış okusa bile (düşük güvenle), sahada kayıtlı bilinen bir plakayla tek
# karakter farkı varsa ve başka hiçbir aday bu kadar yakın değilse, o bilinen
# plakaya düzeltilir. GÜVENLİK AÇISINDAN KRİTİK: bu SADECE erişim vermek için
# çalışmalı, kara listeye asla uygulanmamalı (aksi halde alakasız bir araç
# yanlışlıkla engellenebilir).

def test_dusuk_guvenli_tek_karakter_hatasi_bilinen_plakaya_duzeltilir(client, yetkili_header):
    r = client.post("/kisiler", json={
        "ad_soyad": "Duzeltme Testi", "plaka_no": "34 DZT 123", "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    # OCR "3" yerine "8" okumuş (tek karakter hatası), düşük güvenle.
    r2 = client.post("/kayitlar", json={
        "plaka_no": "34 DZT 128", "kamera_id": "TEST", "yon": "giris", "guven_skoru": 0.55,
    }, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    sonuc = r2.json()
    assert sonuc["plaka_no"] == "34 DZT 123", "Bilinen plakaya düzeltilmedi"
    assert sonuc["ham_plaka_metni"] == "34 DZT 128", "Ham OCR okuması denetim için saklanmalıydı"
    assert sonuc["yetki_durumu"] == "yetkili", (
        "Düzeltme uygulandığı halde 'yetkisiz' döndü — düzeltme yetki kontrolünden ÖNCE uygulanmalı"
    )


def test_yuksek_guvenli_okuma_duzeltilmez(client, yetkili_header):
    """Zaten yüksek güvenli (>= eşik) bir okuma, bilinen bir plakaya yakın olsa
    bile OLDUĞU GİBİ bırakılmalı — aksi halde doğru bir okuma yanlışlıkla
    'düzeltilerek' bozulabilir."""
    r = client.post("/kisiler", json={
        "ad_soyad": "Yuksek Guven Testi", "plaka_no": "34 YKG 123", "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kayitlar", json={
        "plaka_no": "34 YKG 128", "kamera_id": "TEST", "yon": "giris", "guven_skoru": 0.97,
    }, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    sonuc = r2.json()
    assert sonuc["plaka_no"] == "34 YKG 128", "Yüksek güvenli okuma yanlışlıkla değiştirildi"
    assert sonuc["ham_plaka_metni"] is None
    assert sonuc["yetki_durumu"] == "yetkisiz"


def test_kara_listeye_yakinlik_duzeltmesi_uygulanmaz(client, yetkili_header):
    """Güvenlik regresyon testi: kara listedeki bir plakaya YAKIN ama farklı
    (ve bilinmeyen) bir plaka, düzeltme mekanizması yüzünden YANLIŞLIKLA
    engellenmemeli. Düzeltme sadece bilinen (abone/personel) plakalara karşı
    çalışır, kara listeye karşı hiç çalışmaz."""
    r = client.post("/kara-listesi", json={"plaka_no": "34 KRY 123", "sebep": "test"}, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kayitlar", json={
        "plaka_no": "34 KRY 128", "kamera_id": "TEST", "yon": "giris", "guven_skoru": 0.55,
    }, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    sonuc = r2.json()
    assert sonuc["yetki_durumu"] != "kara_liste", (
        "Kara listedeki bir plakaya yakın farklı bir araç yanlışlıkla kara listeye düzeltildi/engellendi"
    )


# ------------------------------------------------------------------
# Rol bazlı yetkilendirme (RBAC)
# ------------------------------------------------------------------
# Daha önce sadece kullanıcı yönetimi / sistem ayarları / DB yedeği / görüntü
# temizleme rol kontrolü yapıyordu; kamera/kişi/kara liste/bariyer açma/webhook
# gibi geri kalan HER YAZMA işlemi sadece giriş yapmış olmayı yeterli
# sayıyordu — yani "izleyici" (salt okunur) rolündeki bir kullanıcı bile
# bariyer açabiliyor, kamera silebiliyor, lisans aktive edebiliyordu. Bu
# testler _rol_dogrula() ile eklenen kısıtlamaları uçtan uca doğrular.

def test_izleyici_hicbir_yazma_islemi_yapamaz(client, izleyici_header):
    """İzleyici (salt okunur) rolü GERÇEKTEN salt okunur olmalı."""
    denemeler = [
        ("post", "/kisiler", {"ad_soyad": "X", "plaka_no": "34 RBC 001", "tip": "abone"}),
        ("post", "/kameralar", {"ad": "X", "rtsp_url": "rtsp://127.0.0.1/x", "yon": "giris"}),
        ("post", "/kara-listesi", {"plaka_no": "34 RBC 002", "sebep": "test"}),
        ("post", "/bariyer/ayarlar", {"ad": "X", "mod": "simulate"}),
        ("post", "/lisans/aktive-et", {"anahtar": "PTS1.x.y"}),
        ("post", "/bildirim/ayarlar", {"ad": "X", "hedef": "https://example.com"}),
        ("put", "/sistem/ayarlar", {"supheli_esik": 5}),
        ("post", "/kullanicilar", {"kullanici_adi": "baska", "parola": "GucluParola123!", "rol": "izleyici"}),
        ("post", "/siteler", {"ad": "X"}),
    ]
    for metot, yol, govde in denemeler:
        r = getattr(client, metot)(yol, json=govde, headers=izleyici_header)
        assert r.status_code == 403, f"{metot.upper()} {yol}: izleyici 403 almalıydı, {r.status_code} aldı ({r.text})"


def test_izleyici_okuma_uc_noktalarina_erisebilir(client, izleyici_header):
    """Kısıtlama SADECE yazma işlemlerinde olmalı; izleyici okuyabilmeli."""
    for yol in ("/kisiler", "/kameralar", "/kara-listesi", "/kayitlar", "/bariyer/ayarlar"):
        r = client.get(yol, headers=izleyici_header)
        assert r.status_code == 200, f"GET {yol}: izleyici erişemedi ({r.status_code})"


def test_sistem_loglarina_izleyici_erisemez_operator_erisebilir(client, izleyici_header, operator_header):
    """Güvenlik regresyonu: /sistem/loglar kamera bağlantı adresleri (RTSP
    kimlik bilgileri dahil, maskelenmiş olsa da) ve dahili hata detayları
    içerir — salt-okunur 'izleyici' rolüne açık kalmamalı. En az operatör
    olmalı."""
    r = client.get("/sistem/loglar", headers=izleyici_header)
    assert r.status_code == 403, f"izleyici loglara erişebildi ({r.status_code})"
    r2 = client.get("/sistem/loglar", headers=operator_header)
    assert r2.status_code == 200, f"operatör loglara erişemedi ({r2.text})"


# ------------------------------------------------------------------
# /goruntuler — araç/sürücü görselleri (KVKK kapsamında kişisel veri)
# ------------------------------------------------------------------
# Güvenlik regresyonu: bu yol önceden kimliksiz bir StaticFiles mount'uydu.
# Artık giriş yapmamış hiç kimse (rol farketmeksizin) bu görsellere
# erişememeli, ve dosya adı yalnızca DÜZ bir ad olmalı (yol geçişi/"../"
# denemeleri reddedilmeli).

def test_goruntu_girissiz_erisilemez(client):
    r = client.get("/goruntuler/herhangi_bir_dosya.jpg")
    assert r.status_code in (401, 403), f"Girişsiz istek engellenmedi ({r.status_code})"


def test_goruntu_yol_gecisi_denemesi_reddedilir(client, izleyici_header):
    """NOT: Starlette'in varsayılan `{dosya_adi}` yol dönüştürücüsü zaten TEK
    bir segment içinde eşleşir (ham bir '/' içeren istekler bu uç noktaya HİÇ
    ulaşmaz, 404 döner) — bu yüzden burada özellikle TEK segment içinde
    kalan ama yine de ".." içeren bir değeri test ediyoruz: gorsel_getir'in
    kendi ".." kontrolünün (yalnızca yönlendirme katmanına güvenmeden)
    gerçekten çalıştığını doğrudan doğrular."""
    r = client.get("/goruntuler/..gizli_dosya.jpg", headers=izleyici_header)
    assert r.status_code == 400, f"'..' içeren dosya adı reddedilmedi ({r.status_code})"


def test_goruntu_girisli_kullanici_gercek_dosyayi_alabilir(client, izleyici_header, tmp_path_factory):
    from backend.main import GORUNTU_KLASORU

    dosya_adi = "pytest_gecici_test_gorseli.jpg"
    tam_yol = os.path.join(GORUNTU_KLASORU, dosya_adi)
    with open(tam_yol, "wb") as f:
        f.write(b"\xff\xd8\xff\xe0sahte-jpeg-icerigi")
    try:
        r = client.get(f"/goruntuler/{dosya_adi}", headers=izleyici_header)
        assert r.status_code == 200, r.text
        assert r.content.startswith(b"\xff\xd8\xff")
    finally:
        os.remove(tam_yol)


def test_operator_gunluk_islemleri_yapabilir_ama_yonetim_islemlerini_yapamaz(client, operator_header):
    """Operatör günlük operasyonu (kişi/kamera/kara liste/bariyer açma) yapabilmeli,
    ama yönetici'ye özel işlemleri (kullanıcı yönetimi, sistem ayarları, webhook
    yapılandırması, lisans) YAPAMAMALI."""
    r = client.post("/kisiler", json={
        "ad_soyad": "Operator Testi", "plaka_no": "34 RBC 003", "tip": "abone",
    }, headers=operator_header)
    assert r.status_code == 200, f"Operatör kişi ekleyemedi: {r.text}"

    r2 = client.post("/kara-listesi", json={"plaka_no": "34 RBC 004", "sebep": "test"}, headers=operator_header)
    assert r2.status_code == 200, f"Operatör kara listeye ekleyemedi: {r2.text}"

    yonetim_denemeleri = [
        ("post", "/kullanicilar", {"kullanici_adi": "baska2", "parola": "GucluParola123!", "rol": "izleyici"}),
        ("put", "/sistem/ayarlar", {"supheli_esik": 5}),
        ("post", "/bildirim/ayarlar", {"ad": "X", "hedef": "https://example.com"}),
        ("post", "/lisans/aktive-et", {"anahtar": "PTS1.x.y"}),
        # Site/Nokta yönetimi de sadece yönetici'ye açık — operatör günlük
        # operasyon yapar ama yerleşke topolojisini değiştiremez.
        ("post", "/siteler", {"ad": "Operatör Sitesi"}),
        ("post", "/noktalar", {"site_id": 1, "ad": "X"}),
    ]
    for metot, yol, govde in yonetim_denemeleri:
        r3 = getattr(client, metot)(yol, json=govde, headers=operator_header)
        assert r3.status_code == 403, f"{metot.upper()} {yol}: operatör 403 almalıydı, {r3.status_code} aldı"


# ------------------------------------------------------------------
# Site / Erişim Noktası (kamera ↔ bariyer bağlantısı)
# ------------------------------------------------------------------
# Nokta, kameralar (cameras.json'da tutulan) ile bariyerler (SQL tablosu)
# arasındaki TEK bağlantıdır — bu yüzden her iki foreign key de (var
# olduklarında) gerçekten var olan kayıtları göstermeli, aksi halde panel
# sessizce geçersiz bir bağlantı gösterir (bkz. main.py::nokta_ekle).

def test_site_olusturulur_ve_listelenir(client, yetkili_header):
    r = client.post("/siteler", json={"ad": "Test Yerleşkesi", "aciklama": "RBAC testi için"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    site_id = r.json()["id"]

    r2 = client.get("/siteler", headers=yetkili_header)
    assert r2.status_code == 200
    assert any(s["id"] == site_id for s in r2.json())


def test_nokta_olmayan_bariyer_id_ile_reddedilir(client, yetkili_header):
    site = client.post("/siteler", json={"ad": "Nokta Test Sitesi 1"}, headers=yetkili_header).json()
    r = client.post("/noktalar", json={
        "site_id": site["id"], "ad": "Nizamiye", "bariyer_id": 999999,
    }, headers=yetkili_header)
    assert r.status_code == 404


def test_nokta_olmayan_kamera_id_ile_reddedilir(client, yetkili_header):
    site = client.post("/siteler", json={"ad": "Nokta Test Sitesi 2"}, headers=yetkili_header).json()
    r = client.post("/noktalar", json={
        "site_id": site["id"], "ad": "Nizamiye", "kamera_id": "olmayan-kamera-uuid",
    }, headers=yetkili_header)
    assert r.status_code == 404


def test_nokta_gecerli_bariyerle_olusturulur_ve_bariyer_acmaya_baglanir(client, yetkili_header):
    site = client.post("/siteler", json={"ad": "Nokta Test Sitesi 3"}, headers=yetkili_header).json()
    bariyer = client.post("/bariyer/ayarlar", json={"ad": "Nizamiye Bariyeri", "mod": "simulate"}, headers=yetkili_header).json()

    r = client.post("/noktalar", json={
        "site_id": site["id"], "ad": "Nizamiye Giriş", "yon": "giris", "bariyer_id": bariyer["id"],
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    nokta = r.json()
    assert nokta["bariyer_id"] == bariyer["id"]

    # Panelin "Bariyer Aç" akışının dayandığı gerçek zincir: nokta -> bariyer_id -> /bariyer/{id}/ac
    r2 = client.post(f"/bariyer/{nokta['bariyer_id']}/ac", headers=yetkili_header)
    assert r2.status_code == 200, r2.text


def test_bariyer_ekle_auto_ac_alani_artik_kaydediliyor(client, yetkili_header):
    """DÜZELTME (2026-09-25): POST /bariyer/ayarlar önceden isteğin "auto_ac"
    alanını tamamen göz ardı ediyordu -- panelde "Otomatik Aç" kutusu
    işaretlenip kaydedilse bile bariyer her zaman auto_ac=False ile
    oluşuyordu (bkz. bariyer_ekle'nin docstring'i)."""
    r = client.post("/bariyer/ayarlar", json={"ad": "Auto-Ac Test Bariyeri", "mod": "simulate", "auto_ac": True}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["auto_ac"] is True

    r2 = client.get("/bariyer/ayarlar", headers=yetkili_header)
    kaydedilen = next(b for b in r2.json() if b["id"] == r.json()["id"])
    assert kaydedilen["auto_ac"] is True


def test_bariyer_guncelle_sil_yeniden_eklemeden_ayarlari_degistirir(client, yetkili_header):
    """Yeni PATCH /bariyer/ayarlar/{id} -- önceden bir bariyerin ayarlarını
    değiştirmenin TEK yolu silip yeniden eklemekti, bu da o bariyere atanmış
    Nokta.bariyer_id referanslarını kırardı."""
    bariyer = client.post("/bariyer/ayarlar", json={"ad": "Guncelle Test Bariyeri", "mod": "simulate", "auto_ac": False}, headers=yetkili_header).json()

    r = client.patch(f"/bariyer/ayarlar/{bariyer['id']}", json={"auto_ac": True, "mod": "http", "http_url": "http://192.168.1.99/ac"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["auto_ac"] is True
    assert r.json()["mod"] == "http"
    assert r.json()["http_url"] == "http://192.168.1.99/ac"
    assert r.json()["id"] == bariyer["id"], "id aynı kalmalı (Nokta.bariyer_id kırılmamalı)"


def test_bariyer_guncelle_bulunamayan_bariyer_404_doner(client, yetkili_header):
    r = client.patch("/bariyer/ayarlar/999999", json={"auto_ac": True}, headers=yetkili_header)
    assert r.status_code == 404


def test_bariyer_guncelle_izleyici_yetkisiz_403_doner(client, izleyici_header):
    r = client.patch("/bariyer/ayarlar/1", json={"auto_ac": True}, headers=izleyici_header)
    assert r.status_code == 403


# ------------------------------------------------------------------
# ELLE BARİYER AÇMA (POST /bariyer/{id}/ac) -- 2026-09-25 sistem taraması:
# fiziksel donanıma komut gönderen bu uç nokta için neredeyse hiç test
# yoktu (yalnızca simülasyon modunda 200 dönüşü, dolaylı olarak).
# ------------------------------------------------------------------

def _bariyer_olustur(client, header, **alanlar):
    govde = {"ad": "Elle Acma Test Bariyeri", "mod": "simulate"}
    govde.update(alanlar)
    r = client.post("/bariyer/ayarlar", json=govde, headers=header)
    assert r.status_code == 200, r.text
    return r.json()


def test_bariyer_ac_simulasyon_basarili_ve_denetim_kaydina_yazilir(client, yetkili_header):
    b = _bariyer_olustur(client, yetkili_header, ad="Denetim Bariyeri Sim")
    r = client.post(f"/bariyer/{b['id']}/ac", headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["basarili"] is True
    assert r.json()["mod"] == "simulate"

    d = client.get("/denetim-kayitlari", params={"eylem": "bariyer_ac"}, headers=yetkili_header)
    assert d.status_code == 200, d.text
    kayitlar = d.json()
    assert any("Denetim Bariyeri Sim" in (k.get("aciklama") or "") for k in kayitlar), \
        "Elle bariyer açma denetim kaydına yazılmalı (kim/ne zaman/hangi bariyer)"


def test_bariyer_ac_operator_acabilir(client, yetkili_header, operator_header):
    b = _bariyer_olustur(client, yetkili_header, ad="Operator Bariyeri")
    r = client.post(f"/bariyer/{b['id']}/ac", headers=operator_header)
    assert r.status_code == 200, r.text


def test_bariyer_ac_izleyici_yetkisiz_403_doner(client, yetkili_header, izleyici_header):
    b = _bariyer_olustur(client, yetkili_header, ad="Izleyici Bariyeri")
    r = client.post(f"/bariyer/{b['id']}/ac", headers=izleyici_header)
    assert r.status_code == 403


def test_bariyer_ac_kimliksiz_401_doner(client, yetkili_header):
    b = _bariyer_olustur(client, yetkili_header, ad="Kimliksiz Bariyer")
    r = client.post(f"/bariyer/{b['id']}/ac")
    assert r.status_code == 401


def test_bariyer_ac_bulunamayan_bariyer_404_doner(client, yetkili_header):
    r = client.post("/bariyer/999999/ac", headers=yetkili_header)
    assert r.status_code == 404


def test_bariyer_ac_pasif_bariyer_404_doner(client, yetkili_header):
    b = _bariyer_olustur(client, yetkili_header, ad="Pasif Bariyer")
    r = client.patch(f"/bariyer/ayarlar/{b['id']}", json={"aktif": False}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["aktif"] is False
    r2 = client.post(f"/bariyer/{b['id']}/ac", headers=yetkili_header)
    assert r2.status_code == 404, "Pasif bir bariyer elle de açılamamalı"


def test_bariyer_ac_http_adresi_bos_400_ve_anlasilir_mesaj(client, yetkili_header):
    b = _bariyer_olustur(client, yetkili_header, ad="Adressiz HTTP Bariyer", mod="http", http_url="")
    r = client.post(f"/bariyer/{b['id']}/ac", headers=yetkili_header)
    assert r.status_code == 400, r.text
    assert "adresi tanımlı değil" in r.json()["detail"]


def test_bariyer_ac_http_basarili(client, yetkili_header, monkeypatch):
    import urllib.request
    gonderilen = {}

    class _SahteCevap:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _sahte_urlopen(req, timeout=None):
        gonderilen["url"] = req.full_url
        gonderilen["metot"] = req.get_method()
        return _SahteCevap()

    monkeypatch.setattr(urllib.request, "urlopen", _sahte_urlopen)
    b = _bariyer_olustur(client, yetkili_header, ad="HTTP Basarili Bariyer", mod="http",
                         http_url="http://192.168.1.50/role/ac", http_metot="POST")
    r = client.post(f"/bariyer/{b['id']}/ac", headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["mod"] == "http"
    assert gonderilen == {"url": "http://192.168.1.50/role/ac", "metot": "POST"}


def test_bariyer_ac_http_rolesine_ulasilamazsa_503_ve_basarisiz_denetim_kaydi(client, yetkili_header, monkeypatch):
    import urllib.request

    def _hata_veren_urlopen(req, timeout=None):
        raise OSError("baglanti reddedildi")

    monkeypatch.setattr(urllib.request, "urlopen", _hata_veren_urlopen)
    b = _bariyer_olustur(client, yetkili_header, ad="Ulasilamaz Role Bariyeri", mod="http",
                         http_url="http://192.168.1.51/role/ac")
    r = client.post(f"/bariyer/{b['id']}/ac", headers=yetkili_header)
    assert r.status_code == 503, r.text

    d = client.get("/denetim-kayitlari", params={"eylem": "bariyer_ac_basarisiz"}, headers=yetkili_header)
    kayitlar = d.json()
    assert any("Ulasilamaz Role Bariyeri" in (k.get("aciklama") or "") for k in kayitlar)


def test_bariyer_sil_bagli_noktanin_bariyer_baglantisini_kaldirir(client, yetkili_header):
    """2026-09-25: noktalar.bariyer_id bir FOREIGN KEY -- eskiden bağlı bir
    bariyerin silinmesi SQL Server'da 500 ile reddediliyor, SQLite'ta ise
    noktada kırık bir referans bırakıyordu."""
    site = client.post("/siteler", json={"ad": "Bariyer Sil Test Sitesi"}, headers=yetkili_header).json()
    b = _bariyer_olustur(client, yetkili_header, ad="Silinecek Bagli Bariyer")
    nokta = client.post("/noktalar", json={
        "site_id": site["id"], "ad": "Bagli Nokta", "yon": "giris", "bariyer_id": b["id"],
    }, headers=yetkili_header).json()

    r = client.delete(f"/bariyer/ayarlar/{b['id']}", headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["baglantisi_kaldirilan_nokta_sayisi"] == 1

    noktalar = client.get("/noktalar", headers=yetkili_header).json()
    guncel = next(n for n in noktalar if n["id"] == nokta["id"])
    assert guncel["bariyer_id"] is None, "Nokta silinmemeli, yalnızca bariyer bağlantısı kaldırılmalı"


def test_nokta_kamera_adi_id_degil_gercek_ad_degerini_dondurur(client, yetkili_header):
    """schemas.NoktaCevap.kamera_adi (2026-09-21, "id vs ad" hata sınıfı --
    bkz. o alanın docstring'i): GET /noktalar, bağlı kameranın "id"sini
    DEĞİL, gerçek geçiş kayıtlarında (Kayit.kamera_id) kullanılan "ad"
    değerini de döndürmeli -- aksi halde frontend (app.js::olayDetayAc) bir
    olayın hangi Nokta'ya ait olduğunu HİÇBİR ZAMAN bulamaz (id != ad)."""
    anahtar = lisans.uret("Nokta Kamera Adi Test", kamera_limiti=10, gun=30)
    r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kamera_ad = "Nokta Testi Kamerası"
    kamera = client.post("/kameralar", json={
        "ad": kamera_ad, "rtsp_url": "rtsp://127.0.0.1/nokta-testi", "yon": "giris",
    }, headers=yetkili_header).json()
    assert kamera["id"] != kamera_ad

    site = client.post("/siteler", json={"ad": "Nokta Kamera Adi Test Sitesi"}, headers=yetkili_header).json()
    nokta = client.post("/noktalar", json={
        "site_id": site["id"], "ad": "Nokta Kamera Adi Test Noktası", "kamera_id": kamera["id"],
    }, headers=yetkili_header).json()
    assert nokta["kamera_id"] == kamera["id"]

    r = client.get("/noktalar", headers=yetkili_header)
    assert r.status_code == 200, r.text
    donen_nokta = next(n for n in r.json() if n["id"] == nokta["id"])
    assert donen_nokta["kamera_adi"] == kamera_ad, (
        "kamera_adi, kameranın 'ad' alanına eşit olmalı (id'ye DEĞİL) -- "
        "frontend olay detayında Nokta'yı Kayit.kamera_id (ad bazlı) ile eşleştirir"
    )


def test_site_silinince_bagli_nokta_da_silinir(client, yetkili_header):
    site = client.post("/siteler", json={"ad": "Silinecek Site"}, headers=yetkili_header).json()
    nokta = client.post("/noktalar", json={"site_id": site["id"], "ad": "Silinecek Nokta"}, headers=yetkili_header).json()

    r = client.delete(f"/siteler/{site['id']}", headers=yetkili_header)
    assert r.status_code == 200, r.text

    kalanlar = client.get("/noktalar", headers=yetkili_header).json()
    assert not any(n["id"] == nokta["id"] for n in kalanlar), "Site silindiğinde bağlı nokta da silinmeliydi (cascade)"


# ------------------------------------------------------------------
# /sistem/saglik — kimlik doğrulama zorunluluğu ve "güvenlik uyarıları" (2026-09-20)
# ------------------------------------------------------------------
# Geniş kapsamlı bir kod denetiminde tespit edildi: bu uç nokta hiçbir kimlik
# doğrulaması istemiyordu -- ağa erişimi olan HERKES (oturum açmadan) aktif
# pipeline/SSE istemci sayısını, yedek durumunu vb. görebiliyordu. Ayrıca,
# PTS_LICENSE_SECRET/PTS_KAMERA_ANAHTARI/PTS_CORS_ORIGINS gibi "varsayılana
# sessizce düşülürse güvensiz" ayarlar yalnızca başlangıçta BİR KEZ log
# dosyasına yazılıyordu -- kimse günlük olarak log dosyasını açıp okumadığı
# için bu, fark edilmeyen bir güvenlik borcuydu. Artık hem kimlik doğrulaması
# zorunlu hem de bu uyarılar panelin de kullandığı yanıtın bir parçası.

def test_sistem_sagligi_girissiz_401_doner(client):
    r = client.get("/sistem/saglik")
    assert r.status_code == 401, r.text


def test_sistem_sagligi_guvenlik_uyarilari_alani_var(client, izleyici_header):
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    uyarilar = r.json()["guvenlik_uyarilari"]
    # Test paketi PTS_LICENSE_SECRET'ı conftest.py'de ZATEN ayarlıyor (bkz.
    # test_suiti_icin_sabit_lisans_secret) -- yani bu bayrak burada True olmalı;
    # PTS_KAMERA_ANAHTARI ve PTS_CORS_ORIGINS ise test ortamında hiç ayarlı değil.
    assert uyarilar == {
        "lisans_secret_ayarli_mi": True,
        "kamera_anahtari_ayarli_mi": False,
        "cors_tum_originlere_acik": False,
    }


def test_sistem_sagligi_guvenlik_uyarilari_ortam_degiskenlerine_gore_degisir(client, izleyici_header, monkeypatch):
    monkeypatch.delenv("PTS_LICENSE_SECRET", raising=False)
    monkeypatch.setenv("PTS_KAMERA_ANAHTARI", "test-kamera-anahtari")
    monkeypatch.setenv("PTS_CORS_ORIGINS", "*")
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    assert r.json()["guvenlik_uyarilari"] == {
        "lisans_secret_ayarli_mi": False,
        "kamera_anahtari_ayarli_mi": True,
        "cors_tum_originlere_acik": True,
    }


# ------------------------------------------------------------------
# /sistem/saglik — SQL Server yedeğinin GERÇEKTEN alınıp alınmadığının izlenmesi
# ------------------------------------------------------------------
# Önceden sistem, SQL Server Agent bakım planının çalışıp çalışmadığını hiçbir
# şekilde izlemiyordu — plan hiç kurulmasa bile sessizce fark edilmezdi.

def test_yedek_izleme_ayarlanmamissa_hicbir_davranis_degismez(client, izleyici_header, monkeypatch):
    monkeypatch.delenv("PTS_SQL_YEDEK_KLASORU", raising=False)
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    assert r.json()["yedek"] == {"izleniyor": False, "son_yedek_zamani": None, "yedek_gecikmis": None}


def test_yedek_izleme_ayarliysa_en_yeni_dosyanin_yasini_raporlar(client, izleyici_header, monkeypatch, tmp_path):
    eski = tmp_path / "eski_yedek.bak"
    eski.write_bytes(b"eski")
    yeni = tmp_path / "yeni_yedek.bak"
    yeni.write_bytes(b"yeni")
    gecmis_zaman = (datetime.now() - timedelta(days=10)).timestamp()
    os.utime(eski, (gecmis_zaman, gecmis_zaman))
    # yeni dosya için mtime'ı elle ayarlamıyoruz — az önce yazıldığı için zaten güncel.

    monkeypatch.setenv("PTS_SQL_YEDEK_KLASORU", str(tmp_path))
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    yedek = r.json()["yedek"]
    assert yedek["izleniyor"] is True
    assert yedek["yedek_gecikmis"] is False  # en yeni dosya (yeni_yedek.bak) az önce yazıldı
    assert yedek["son_yedek_zamani"] is not None


def test_yedek_izleme_klasor_bossa_gecikmis_sayilir(client, izleyici_header, monkeypatch, tmp_path):
    monkeypatch.setenv("PTS_SQL_YEDEK_KLASORU", str(tmp_path))  # var ama boş bir klasör
    r = client.get("/sistem/saglik", headers=izleyici_header)
    yedek = r.json()["yedek"]
    assert yedek["izleniyor"] is True
    assert yedek["yedek_gecikmis"] is True
    assert yedek["son_yedek_zamani"] is None


def test_gecersiz_istek_govdesi_tutarli_422_doner(client, yetkili_header):
    """RequestValidationError (422) için küresel hata yakalayıcı, diğer tüm
    hatalarla aynı `{"detail": ...}` gövde biçimini kullanmalı ve ek olarak
    ham pydantic hata listesini de (`hatalar`) içermeli."""
    r = client.post(
        "/kara-listesi",
        json={"plaka_no": "';--", "sebep": "test"},  # yalnızca geçersiz karakter -> plaka_normalize ValueError fırlatır
        headers=yetkili_header,
    )
    assert r.status_code == 422, r.text
    govde = r.json()
    assert "detail" in govde
    assert "hatalar" in govde
    assert isinstance(govde["hatalar"], list)
    # Gönderilen ham değer (ör. bir giriş isteğindeki parola) yanıta/loga yazılmaz.
    assert all("input" not in h for h in govde["hatalar"])


def test_dogrulama_hatasi_gonderilen_degeri_loga_yazmaz(client, caplog):
    """Geçersiz bir giriş isteğindeki parola, doğrulama hatası loguna sızmamalı."""
    with caplog.at_level("INFO", logger="pts"):
        r = client.post("/auth/giris", json={"kullanici_adi": "x", "parola": 12345})
    assert r.status_code == 422, r.text
    assert "12345" not in caplog.text


# ------------------------------------------------------------------
# /kayitlar, /olaylar, /alarmlar, /sakin/gecmisim — limit/offset sınırları
# ve geçersiz tarih filtresi doğrulaması (2026-09-20)
# ------------------------------------------------------------------
# KÖK NEDEN (geniş kapsamlı denetimde tespit edildi): `limit` parametreleri
# `.limit(min(limit, 500))` deseniyle "üst sınıra kırpılıyordu" -- ama SQLite
# (ve bazı motorlar) NEGATİF bir LIMIT'i "sınırsız" sayıyor: `min(-1, 500)`
# hâlâ `-1`. Yani `?limit=-1` göndererek 500 satırlık üst sınır TAMAMEN
# atlatılabiliyordu (en düşük yetkili "izleyici" rolü dahil) -- KVKK
# kapsamındaki plaka/kişi verilerinin toplu dökümü anlamına gelirdi. Artık
# `Query(ge=1, le=500)` bu değeri isteğin FastAPI'ye ulaştığı anda (422 ile)
# reddediyor. Ayrıca `baslangic`/`bitis` için geçersiz bir tarih artık düz bir
# 500 yerine açık bir 400 döndürüyor.

@pytest.mark.parametrize("uc,parametre", [
    ("/kayitlar", "limit"), ("/kayitlar", "offset"),
    ("/kayitlar/sayfa-bilgisi", "limit"),
    ("/olaylar", "limit"), ("/olaylar", "since_id"),
    ("/alarmlar", "limit"),
])
def test_negatif_limit_offset_artik_422_ile_reddedilir(client, izleyici_header, uc, parametre):
    r = client.get(uc, params={parametre: -1}, headers=izleyici_header)
    assert r.status_code == 422, r.text


def test_asiri_buyuk_limit_500e_kirpilmiyor_422_doner(client, izleyici_header):
    """Önceden `min(limit, 500)` ile sessizce 500'e kırpılıyordu; artık
    açıkça reddediliyor -- istemci gerçek üst sınırı görüp buna göre
    sayfalama yapabilsin diye (sessizce farklı bir sonuç dönmek yerine)."""
    r = client.get("/kayitlar", params={"limit": 100000}, headers=izleyici_header)
    assert r.status_code == 422, r.text


def test_sakin_gecmisim_negatif_limit_422_doner(client, sakin_header):
    r = client.get("/sakin/gecmisim", params={"limit": -5}, headers=sakin_header)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("uc", ["/kayitlar", "/kayitlar/sayfa-bilgisi"])
@pytest.mark.parametrize("alan", ["baslangic", "bitis"])
def test_gecersiz_tarih_filtresi_500_yerine_400_doner(client, izleyici_header, uc, alan):
    r = client.get(uc, params={alan: "bu-bir-tarih-degil"}, headers=izleyici_header)
    assert r.status_code == 400, r.text
    assert alan in r.json()["detail"]


def test_gecerli_tarih_filtresi_normal_calisir(client, izleyici_header):
    """Yukarıdaki 400 doğrulamasının, GEÇERLİ bir ISO tarihini yanlışlıkla
    reddetmediğinden emin olmak için (regresyona karşı)."""
    r = client.get("/kayitlar", params={"baslangic": "2026-01-01", "bitis": "2026-12-31"}, headers=izleyici_header)
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------
# Kayıt filtrelemede SAAT aralığı (2026-09-21 kullanıcı talebi: "kayıt
# filtreleme kısmına saat seçme özelliği de ekler misin, sadece tarih var,
# belirli saat aralıklarıyla da kayıt almam gerekiyor") -- baslangic/bitis
# artık yalnızca tarih değil, saat de içerebiliyor (örn.
# "2026-01-15T14:00:00", frontend'deki yeni saat seçiciyle üretilir, bkz.
# app.js::_tarihSaatDegeriOlustur). Bkz. main.py::_bitis_tarih_filtresi_sinirini_hesapla.
# ------------------------------------------------------------------

def test_kayitlar_saat_araligi_ile_filtrelenebilir(client, yetkili_header):
    """AYNI güne düşen ama farklı SAATLERDE olan üç kaydın, dar bir saat
    aralığı filtresiyle doğru ayrıştırıldığını doğrular."""
    from backend.database import SessionLocal
    from backend import models

    on_ek = "34 SAAT01"  # bu teste özgü, başka hiçbir testle çakışmayacak benzersiz plaka öneki
    db = SessionLocal()
    try:
        db.add_all([
            models.Kayit(plaka_no=f"{on_ek} SABAH", kamera_id="TEST", tarih_saat=datetime(2026, 1, 15, 8, 0, 0)),
            models.Kayit(plaka_no=f"{on_ek} OGLE", kamera_id="TEST", tarih_saat=datetime(2026, 1, 15, 14, 0, 0)),
            models.Kayit(plaka_no=f"{on_ek} AKSAM", kamera_id="TEST", tarih_saat=datetime(2026, 1, 15, 20, 0, 0)),
        ])
        db.commit()
    finally:
        db.close()

    r = client.get("/kayitlar", params={
        "plaka": on_ek,
        "baslangic": "2026-01-15T12:00:00",
        "bitis": "2026-01-15T18:00:00",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    plakalar = {k["plaka_no"] for k in r.json()}
    assert plakalar == {f"{on_ek} OGLE"}, (
        f"12:00-18:00 saat aralığı filtresi yalnızca öğle kaydını döndürmeliydi, dönen: {plakalar}"
    )


def test_kayitlar_bitis_saatsiz_gunun_sonuna_kadar_kapsar(client, yetkili_header):
    """Regresyon: `bitis` saat İÇERMEDİĞİNDE (salt tarih, örn. '2026-01-16')
    eski davranış korunmalı -- o günün TAMAMI (23:59:59'a kadar) dahil
    edilmeli. Saat seçme özelliği eklenirken bu davranış YANLIŞLIKLA
    bozulmamalı."""
    from backend.database import SessionLocal
    from backend import models

    on_ek = "34 SAAT02"
    db = SessionLocal()
    try:
        db.add(models.Kayit(plaka_no=on_ek, kamera_id="TEST", tarih_saat=datetime(2026, 1, 16, 23, 59, 59)))
        db.commit()
    finally:
        db.close()

    r = client.get(
        "/kayitlar", params={"plaka": on_ek, "baslangic": "2026-01-16", "bitis": "2026-01-16"}, headers=yetkili_header,
    )
    assert r.status_code == 200, r.text
    plakalar = {k["plaka_no"] for k in r.json()}
    assert plakalar == {on_ek}, (
        f"Saat içermeyen bitis='2026-01-16' filtresi, o günün 23:59:59'undaki kaydı da KAPSAMALIYDI, dönen: {plakalar}"
    )


def test_kayitlar_sayfa_bilgisi_saat_araligini_kayitlar_ile_tutarli_sayar(client, yetkili_header):
    """/kayitlar ve /kayitlar/sayfa-bilgisi AYNI saat aralığı filtresiyle
    çağrıldığında TUTARLI bir 'toplam' sayısı döndürmeli -- ikisi ayrı ayrı
    aynı üst sınır mantığını (bkz. main.py::_bitis_tarih_filtresi_sinirini_hesapla)
    kullanıyor, bu regresyona karşı doğrulanıyor."""
    from backend.database import SessionLocal
    from backend import models

    on_ek = "34 SAAT03"
    db = SessionLocal()
    try:
        db.add_all([
            models.Kayit(plaka_no=f"{on_ek} A", kamera_id="TEST", tarih_saat=datetime(2026, 1, 17, 9, 0, 0)),
            models.Kayit(plaka_no=f"{on_ek} B", kamera_id="TEST", tarih_saat=datetime(2026, 1, 17, 11, 0, 0)),
        ])
        db.commit()
    finally:
        db.close()

    ortak_params = {"plaka": on_ek, "baslangic": "2026-01-17T08:00:00", "bitis": "2026-01-17T12:00:00"}
    r1 = client.get("/kayitlar", params=ortak_params, headers=yetkili_header)
    r2 = client.get("/kayitlar/sayfa-bilgisi", params=ortak_params, headers=yetkili_header)
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text
    assert len(r1.json()) == 2
    assert r2.json()["toplam"] == 2


def test_kayitlar_yon_filtresi_giris_cikisi_ayirir(client, yetkili_header):
    """2026-09-24 kullanıcı geri bildirimi: "Son Geçişler" ekranında GİRİŞ/ÇIKIŞ
    ızgaraları, yön filtresi OLMAYAN tek bir karma sayfadan istemci tarafında
    ayrılıyordu -- iki yön eşit sıklıkta olmadığından (öz-hizmet giriş/çıkış
    modeli) bu neredeyse her zaman dengesiz bir bölünmeye yol açıyordu (bkz.
    frontend/app.js::sonGecislerYukle'nin bu tarihli notu). Yeni `yon`
    filtresi, her ızgaranın KENDİ türünden kayıtları bağımsız çekebilmesini
    sağlıyor -- burada hem /kayitlar hem /kayitlar/sayfa-bilgisi'nin bu
    filtreyi doğru uyguladığı doğrulanıyor."""
    from backend.database import SessionLocal
    from backend import models

    on_ek = "34 YON01"
    db = SessionLocal()
    try:
        db.add_all([
            models.Kayit(plaka_no=f"{on_ek} A", kamera_id="TEST", yon="giris", tarih_saat=datetime(2026, 2, 1, 9, 0, 0)),
            models.Kayit(plaka_no=f"{on_ek} B", kamera_id="TEST", yon="giris", tarih_saat=datetime(2026, 2, 1, 9, 5, 0)),
            models.Kayit(plaka_no=f"{on_ek} C", kamera_id="TEST", yon="giris", tarih_saat=datetime(2026, 2, 1, 9, 10, 0)),
            models.Kayit(plaka_no=f"{on_ek} D", kamera_id="TEST", yon="cikis", tarih_saat=datetime(2026, 2, 1, 9, 15, 0)),
        ])
        db.commit()
    finally:
        db.close()

    r_giris = client.get("/kayitlar", params={"plaka": on_ek, "yon": "giris"}, headers=yetkili_header)
    r_cikis = client.get("/kayitlar", params={"plaka": on_ek, "yon": "cikis"}, headers=yetkili_header)
    assert r_giris.status_code == 200, r_giris.text
    assert r_cikis.status_code == 200, r_cikis.text
    assert len(r_giris.json()) == 3
    assert all(k["yon"] == "giris" for k in r_giris.json())
    assert len(r_cikis.json()) == 1
    assert all(k["yon"] == "cikis" for k in r_cikis.json())

    sb_giris = client.get("/kayitlar/sayfa-bilgisi", params={"plaka": on_ek, "yon": "giris"}, headers=yetkili_header)
    sb_cikis = client.get("/kayitlar/sayfa-bilgisi", params={"plaka": on_ek, "yon": "cikis"}, headers=yetkili_header)
    assert sb_giris.json()["toplam"] == 3
    assert sb_cikis.json()["toplam"] == 1


def test_guvenlik_baslikları_her_yanitta_var(client):
    """2026-09-20: her yanıta clickjacking/MIME-sniffing'e karşı ek bir
    savunma katmanı ekleyen standart güvenlik başlıkları eklendi (bkz.
    main.py::_guvenlik_basliklarini_ekle). Kimlik doğrulaması gerektirmeyen
    bir uç noktada bile (health-check benzeri) bu başlıkların var olduğunu
    doğruluyoruz -- middleware TÜM yanıtları kapsamalı."""
    r = client.get("/")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "max-age=31536000" in r.headers["Strict-Transport-Security"]


def test_csp_paneli_yalniz_kendi_sunucusuyla_sinirlar(client):
    """2026-11-06: Content-Security-Policy. Panel dış kaynak yüklemez; CSP dış
    betik/bağlantı/form hedeflerini ve gömülmeyi engeller. frontend'de dış bir
    adrese bağımlılık eklenirse bu test ve tarayıcı birlikte uyarır."""
    import re
    csp = client.get("/").headers["Content-Security-Policy"]
    kurallar = dict(k.strip().split(" ", 1) for k in csp.split(";"))
    assert kurallar["default-src"] == "'self'"
    assert kurallar["connect-src"] == "'self'" and kurallar["form-action"] == "'self'"
    assert kurallar["object-src"] == "'none'" and kurallar["frame-ancestors"] == "'self'"
    assert "unsafe-eval" not in csp and "http" not in csp
    # Panel dosyaları dış adresten script/stil/yazı tipi yüklememeli.
    import pathlib
    kok = pathlib.Path(__file__).resolve().parent.parent / "frontend"
    for dosya in ("index.html", "kilavuz.html"):
        metin = (kok / dosya).read_text(encoding="utf-8")
        assert not re.search(r'<(script|link)[^>]+(src|href)="https?://', metin), dosya


def test_api_dokumantasyonu_varsayilan_olarak_kapali(client):
    """2026-09-20 ("daha profesyonel neler yapabilirsin" denetimi): Swagger UI
    (/docs), ReDoc (/redoc) ve ham OpenAPI şeması (/openapi.json) FastAPI'de
    varsayılan olarak açık ve kimliksizdi -- kimlik doğrulaması olmayan bir
    saldırı yüzeyi haritası sunuyordu. Test ortamı PTS_API_DOKUMANTASYONU_AC'ı
    AYARLAMAZ, bu yüzden bu üç uç nokta burada 404 dönmeli (bkz.
    main.py::_api_dokumantasyonu_acik_mi)."""
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_sistem_sagligi_surum_app_version_ile_tek_kaynaktan_geliyor(client, izleyici_header):
    """2026-09-20: /sistem/saglik'teki "surum" alanı önceden "2.0" olarak
    AYRICA sabitlenmişti -- `app = FastAPI(..., version="2.0")`'daki AYNI
    değerin bağımsız bir kopyası. Artık tek kaynak `app.version` (bkz.
    main.py::sistem_sagligi)."""
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    assert r.json()["surum"] == pts_main.app.version


# ------------------------------------------------------------------
# GET /olaylar, GET /alarmlar — temel işlevsellik (2026-09-20)
# ------------------------------------------------------------------
# Denetimde bu iki uç noktanın HİÇ test kapsamında olmadığı tespit edildi
# (yalnızca yukarıdaki negatif-limit doğrulaması dolaylı olarak dokunuyordu).

def test_olaylar_girissiz_401_doner(client):
    r = client.get("/olaylar")
    assert r.status_code == 401, r.text


def test_olaylar_since_id_ile_sonraki_kayitlari_getirir(client, yetkili_header):
    r1 = client.post("/kayitlar", json={"plaka_no": "34 OLY 01", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
    ilk_id = r1.json()["id"]
    r2 = client.post("/kayitlar", json={"plaka_no": "34 OLY 02", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
    ikinci_id = r2.json()["id"]

    r = client.get("/olaylar", params={"since_id": ilk_id}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    idler = {k["id"] for k in r.json()}
    assert ikinci_id in idler
    assert ilk_id not in idler


def test_alarmlar_girissiz_401_doner(client):
    r = client.get("/alarmlar")
    assert r.status_code == 401, r.text


def test_alarmlar_kara_liste_gecisinde_olusur_ve_sadece_acik_filtresi_calisir(client, yetkili_header):
    plaka = "34 ALM 01"
    r0 = client.post("/kara-listesi", json={"plaka_no": plaka, "sebep": "test"}, headers=yetkili_header)
    assert r0.status_code == 200, r0.text
    r1 = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
    assert r1.status_code == 200, r1.text
    assert r1.json()["yetki_durumu"] == "kara_liste"

    r2 = client.get("/alarmlar", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    alarmlar = [a for a in r2.json() if a["plaka_no"] == plaka]
    assert len(alarmlar) >= 1
    assert alarmlar[0]["alarm_tipi"] == "kara_liste"
    assert alarmlar[0]["okundu"] is False

    r3 = client.patch(f"/alarmlar/{alarmlar[0]['id']}/okundu", headers=yetkili_header)
    assert r3.status_code == 200, r3.text

    r4 = client.get("/alarmlar", params={"sadece_acik": True}, headers=yetkili_header)
    kalan_idler = {a["id"] for a in r4.json()}
    assert alarmlar[0]["id"] not in kalan_idler, "okundu=True işaretlenen alarm 'sadece_acik' filtresinde hâlâ görünüyor"


def test_beklenmeyen_hata_loglanir_ve_tutarli_500_doner(client, caplog, izleyici_header):
    """Bilerek fırlatılmamış (HTTPException olmayan) bir hata; istemciye
    traceback sızdırmadan tutarlı bir JSON gövdesiyle dönmeli VE sunucu
    tarafında tam iz düşümüyle loglanmalı (bkz. main.py::_beklenmeyen_hata_yakalayici) —
    aksi halde bu sınıftaki hatalar `/sistem/loglar` üzerinden hiç görülemez.

    NOT (2026-09-20): `/sistem/saglik` artık personel girişi istiyor (bkz.
    test_sistem_sagligi_girissiz_401_doner), bu yüzden burada da
    `izleyici_header` gönderiliyor -- aksi halde bu test kendi patch'lediği
    fonksiyona hiç ulaşmadan 401'e düşerdi."""

    def _patlayan_fonksiyon():
        raise RuntimeError("kaçınılmaz test hatası")

    with caplog.at_level("ERROR", logger="pts"):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(pts_main, "_son_yedek_bilgisini_al", _patlayan_fonksiyon)
            # TestClient varsayılan olarak sunucu hatasını testin İÇİNE yeniden
            # fırlatır (raise_server_exceptions=True); gerçek istemcinin gördüğü
            # 500 yanıtını incelemek için kapatılır.
            with TestClient(app, raise_server_exceptions=False) as hatasiz_istemci:
                r = hatasiz_istemci.get("/sistem/saglik", headers=izleyici_header)

    assert r.status_code == 500, r.text
    govde = r.json()
    assert govde == {
        "detail": "Sunucuda beklenmeyen bir hata oluştu. Lütfen tekrar deneyin veya sistem yöneticisine bildirin."
    }
    assert "kaçınılmaz test hatası" not in r.text  # istemciye traceback sızmamalı
    assert "Beklenmeyen hata" in caplog.text  # ama sunucu logunda İZİ olmalı
    assert "kaçınılmaz test hatası" in caplog.text  # traceback sunucu logunda GÖRÜNÜR olmalı


def test_gorsel_izleme_ayarlanmamissa_pasif_raporlanir(client, izleyici_header):
    """PTS_GORSEL_IZLEME_DIZINI test ortamında ayarlı değil, dolayısıyla
    _klasor_izleyici hiç başlatılmamış olmalı (bkz. main.py::
    _klasor_izlemeyi_baslat_gerekirse) — varsayılan/eski davranış korunur."""
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    assert r.json()["gorsel_izleme"] == {"aktif": False, "klasor": None}


def test_gorsel_izleme_aktifken_klasoruyle_birlikte_raporlanir(client, izleyici_header, monkeypatch):
    """Klasör izleyici çalışıyorken /sistem/saglik bunu ve hangi klasörü
    izlediğini bildirmeli (panelin Sistem sekmesindeki satır buna dayanır)."""

    class _SahteKlasorIzleyici:
        calisiyor = True
        kok_klasor = "/tmp/ornek-izleme-klasoru"

    monkeypatch.setattr(pts_main, "_klasor_izleyici", _SahteKlasorIzleyici())
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    assert r.json()["gorsel_izleme"] == {"aktif": True, "klasor": "/tmp/ornek-izleme-klasoru"}


def test_anpr_dedektor_esigi_kutuphane_yoksa_none_doner(client, izleyici_header, monkeypatch):
    """Kamera kütüphaneleri (cv2/fast-alpr bağımlılıkları) kurulu değilse
    dedektör eşiği bilgisi hiç sorulmaz, sade None raporlanır."""
    monkeypatch.setattr(pts_main, "_CAM_LIBS", False)
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    assert r.json()["anpr_dedektor_esigi"] is None


def test_anpr_dedektor_esigi_motor_olusunca_fiili_deger_raporlanir(client, izleyici_header, monkeypatch):
    """PTS_ANPR_DETECTOR_ESIGI ortam değişkeninin panelden ayarlanan
    'Min. plaka tanıma güveni' ile karıştırılması geçmişte kullanıcı
    karışıklığına yol açmıştı: bu test, motor bir kez oluşturulduktan sonra
    /sistem/saglik'in FİİLEN uygulanan eşiği ve kaynağını (ortam değişkeni mi,
    kütüphane varsayılanı mı) doğru yansıttığını doğrular (bkz.
    camera_reader.py::dedektor_esigi_bilgisi, anpr_engine.py)."""
    from backend import camera_reader as cr

    monkeypatch.setattr(pts_main, "_CAM_LIBS", True)
    monkeypatch.setattr(
        cr, "dedektor_esigi_bilgisi",
        lambda: {
            "esik": 0.25, "kaynak": "PTS_ANPR_DETECTOR_ESIGI ortam değişkeni ('0.25')",
            "model": "yolo-v9-s-608-license-plate-end2end",
            "model_kaynagi": "PTS_ANPR_DETECTOR_MODEL ortam değişkeni",
        },
    )
    r = client.get("/sistem/saglik", headers=izleyici_header)
    assert r.status_code == 200, r.text
    assert r.json()["anpr_dedektor_esigi"] == {
        "esik": 0.25, "kaynak": "PTS_ANPR_DETECTOR_ESIGI ortam değişkeni ('0.25')",
        "model": "yolo-v9-s-608-license-plate-end2end",
        "model_kaynagi": "PTS_ANPR_DETECTOR_MODEL ortam değişkeni",
    }


def test_dogruluk_testi_izleyici_erisemez(client, izleyici_header):
    """Sunucudaki dosya sistemini okuyan bir işlem olduğu için izleyici
    rolüne açık değil -- bkz. main.py::dogruluk_testi_calistir."""
    r = client.post("/sistem/dogruluk-testi", json={"klasor": "/tmp/herhangi"}, headers=izleyici_header)
    assert r.status_code == 403


def test_dogruluk_testi_kutuphane_yoksa_400_doner(client, operator_header, monkeypatch):
    monkeypatch.setattr(pts_main, "_CAM_LIBS", False)
    r = client.post("/sistem/dogruluk-testi", json={"klasor": "/tmp/herhangi"}, headers=operator_header)
    assert r.status_code == 400


def test_dogruluk_testi_operator_calistirabilir_ve_sonucu_doner(client, operator_header, monkeypatch):
    """toplu_dogruluk_testi() gerçekten çağrılıyor mu, verilen parametreler
    (klasor/min_guven_skoru/kontrast_iyilestir) doğru iletiliyor mu ve
    dönen sonuç istemciye olduğu gibi ulaşıyor mu -- bunu doğrular."""
    monkeypatch.setattr(pts_main, "_CAM_LIBS", True)

    cagrilar = []

    def _sahte_test(klasor, min_guven_skoru, kontrast_iyilestir, **diger):
        cagrilar.append((klasor, min_guven_skoru, kontrast_iyilestir))
        return {
            "toplam": 2, "dogru": 1, "yanlis": 0, "esik_altinda": 0,
            "tespit_edilemedi": 1, "etiketlenemedi": 0, "dogruluk_orani": 0.5,
            "detaylar": [],
        }

    from backend import camera_reader as cr
    monkeypatch.setattr(cr, "toplu_dogruluk_testi", _sahte_test)

    r = client.post(
        "/sistem/dogruluk-testi",
        json={"klasor": "/tmp/etiketli-fotograflar", "min_guven_skoru": 0.25, "kontrast_iyilestir": True},
        headers=operator_header,
    )
    assert r.status_code == 200, r.text
    assert r.json()["dogruluk_orani"] == 0.5
    assert cagrilar == [("/tmp/etiketli-fotograflar", 0.25, True)]


def test_dogruluk_testi_klasor_bulunamazsa_400_doner(client, operator_header, monkeypatch):
    monkeypatch.setattr(pts_main, "_CAM_LIBS", True)

    def _hata_firlat(klasor, min_guven_skoru, kontrast_iyilestir, **diger):
        raise ValueError(f"Klasör bulunamadı: {klasor}")

    from backend import camera_reader as cr
    monkeypatch.setattr(cr, "toplu_dogruluk_testi", _hata_firlat)

    r = client.post("/sistem/dogruluk-testi", json={"klasor": "/olmayan"}, headers=operator_header)
    assert r.status_code == 400


# ------------------------------------------------------------------
# Geçiş kaydı tam düzenleme + manuel kayıt notu (bkz. main.py::kayit_duzenle,
# kayit_ekle_manuel; "Plaka Analizi" ekranındaki manuel kayıt/düzenleme
# özellikleri bu uç noktaları kullanır)
# ------------------------------------------------------------------

def test_kayit_manuel_not_metni_ve_manuel_giris_bayragi_kaydedilir(client, operator_header):
    """'Plaka Analizi' ekranındaki 'Manuel Kayıt Ekle' formu bu uca not_metni
    ile POST atıyor -- kayıt hem manuel_giris=True hem de girilen notla
    dönmeli (görsel/güven skoru olmadan)."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 MNL 01", "kamera_id": "PANEL-MANUEL", "yon": "giris",
        "not_metni": "teslimat aracı, güvenlik onayıyla alındı",
    }, headers=operator_header)
    assert r.status_code == 200, r.text
    veri = r.json()
    assert veri["manuel_giris"] is True
    assert veri["not_metni"] == "teslimat aracı, güvenlik onayıyla alındı"
    assert veri["duzenleyen"] is None  # manuel eklemek "düzenleme" sayılmaz


def test_kayit_duzenle_plaka_durum_ve_not_guncellenir_ve_denetim_izi_tutulur(client, operator_header):
    r = client.post("/kayitlar", json={"plaka_no": "34 DZL 02", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    assert r.status_code == 200, r.text
    kayit_id = r.json()["id"]
    assert r.json()["duzenleyen"] is None

    r2 = client.patch(f"/kayitlar/{kayit_id}", json={
        "plaka_no": "34 dzl 02",  # küçük harf + boşluksuz -- normalize edilmeli
        "yetki_durumu": "yetkili",
        "not_metni": "operatör tarafından manuel olarak yetkilendirildi",
    }, headers=operator_header)
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    assert veri["plaka_no"] == "34 DZL 02"
    assert veri["yetki_durumu"] == "yetkili"
    assert veri["not_metni"] == "operatör tarafından manuel olarak yetkilendirildi"
    assert veri["duzenleyen"] == "rbac-operator"
    assert veri["duzenleme_tarihi"] is not None


def test_kayit_duzenle_gecersiz_yetki_durumu_400_doner(client, operator_header):
    r = client.post("/kayitlar", json={"plaka_no": "34 DZL 03", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    kayit_id = r.json()["id"]
    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"yetki_durumu": "gecersiz-deger"}, headers=operator_header)
    assert r2.status_code == 400


def test_kayit_duzenle_kisi_eslestirme_atanir_ve_temizlenir(client, operator_header):
    rk = client.post("/kisiler", json={
        "ad_soyad": "Düzenleme Testi Kişi", "plaka_no": "34 DZL 04", "tip": "personel",
    }, headers=operator_header)
    assert rk.status_code == 200, rk.text
    kisi_id = rk.json()["id"]

    r = client.post("/kayitlar", json={"plaka_no": "06 BSK 05", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    kayit_id = r.json()["id"]

    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"kisi_id": kisi_id}, headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["kisi_id"] == kisi_id
    assert r2.json()["kisi_tip_anlik"] == "personel"

    r3 = client.patch(f"/kayitlar/{kayit_id}", json={"kisi_id_temizle": True}, headers=operator_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["kisi_id"] is None


def test_kayit_duzenle_izleyici_yetkisiz_403_doner(client, operator_header, izleyici_header):
    r = client.post("/kayitlar", json={"plaka_no": "34 DZL 06", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    kayit_id = r.json()["id"]
    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"not_metni": "izleyici bunu yapamamalı"},
                       headers=izleyici_header)
    assert r2.status_code == 403


def test_kayit_sil_yalnizca_yonetici_operator_403_doner(client, operator_header):
    r = client.post("/kayitlar", json={"plaka_no": "34 DZL 07", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    kayit_id = r.json()["id"]
    r2 = client.delete(f"/kayitlar/{kayit_id}", headers=operator_header)
    assert r2.status_code == 403


def test_kayit_duzenle_bulunamayan_kayit_404_doner(client, operator_header):
    r = client.patch("/kayitlar/999999", json={"not_metni": "yok"}, headers=operator_header)
    assert r.status_code == 404


def test_manuel_giris_null_olan_eski_kayit_500_patlamiyor(client, operator_header):
    """REGRESYON (2026-09-17, gerçek kullanıcı ortamında bulundu): SQL
    Server'da ALTER TABLE ... ADD manuel_giris BIT DEFAULT 0, "WITH VALUES"
    açıkça verilmedikçe TABLODA HALİHAZIRDA VAR OLAN satırları NULL bırakıyor
    (SQLite'ın aksine). `manuel_giris` alanı `bool` (Optional değil) olduğu
    için bu, GET /kayitlar gibi uçlarda ResponseValidationError ile 500'e yol
    açtı. Burada bunu, ORM'i atlayıp doğrudan SQL ile manuel_giris'i NULL
    bırakan bir kayıt ekleyerek simüle ediyoruz -- normal POST /kayitlar akışı
    Python tarafında zaten default=False uyguladığı için bunu üretemez, gerçek
    hata yalnızca ham SQL/ALTER TABLE seviyesinde ortaya çıkıyor."""
    from backend.database import engine
    from sqlalchemy import text as sqltext
    # NOT: `tarih_saat` ham SQL'de de verilmeli -- varsayılanı (datetime.now) yalnızca
    # ORM tarafında uygulandığı için eksik bırakılırsa satır tarih_saat=NULL ile
    # girer; bu hem bu testi (ResponseValidationError) hem de veritabanındaki TÜM
    # kayıtları okuyan sonraki testleri (dışa aktarma: 'NoneType'.strftime)
    # bozuyordu (2026-10-05 ilk tam koşuda ortaya çıktı).
    with engine.connect() as conn:
        conn.execute(sqltext(
            "INSERT INTO plaka_kayitlari (plaka_no, tarih_saat, kamera_id, yon, yetki_durumu, manuel_giris) "
            "VALUES ('34 NULLTEST 09', :simdi, 'TEST', 'giris', 'bilinmiyor', NULL)"
        ), {"simdi": datetime.now()})
        conn.commit()

    try:
        r = client.get("/kayitlar", params={"plaka": "NULLTEST"}, headers=operator_header)
        assert r.status_code == 200, r.text
        kayitlar = r.json()
        assert len(kayitlar) == 1
        assert kayitlar[0]["manuel_giris"] is False
    finally:
        # Diğer testlerin kayıt sayımlarını/dışa aktarmalarını etkilemesin.
        with engine.connect() as conn:
            conn.execute(sqltext("DELETE FROM plaka_kayitlari WHERE plaka_no = '34 NULLTEST 09'"))
            conn.commit()


def test_plaka_analiz_yeni_alanlari_dondurur(client, operator_header):
    """Plaka Analizi ekranının görsel/doğrulama/not/manuel-giriş/düzenleme
    denetim bilgilerini gösterebilmesi için bu alanların analiz uç
    noktasından da gelmesi gerekiyor (bkz. main.py::plaka_analiz)."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 ANLZ 08", "kamera_id": "PANEL-MANUEL", "yon": "giris",
        "not_metni": "analiz ekranı testi",
    }, headers=operator_header)
    assert r.status_code == 200, r.text

    r2 = client.get("/kayitlar/analiz/34 ANLZ 08", headers=operator_header)
    assert r2.status_code == 200, r2.text
    kayit = r2.json()["son_kayitlar"][0]
    for alan in ("id", "plaka_no", "goruntu_yolu", "guven_skoru", "dogrulama_kare_sayisi",
                 "farkli_okuma_sayisi",
                 "not_metni", "manuel_giris", "kisi_id", "duzenleyen", "duzenleme_tarihi"):
        assert alan in kayit, f"'{alan}' alanı /kayitlar/analiz yanıtında eksik"
    assert kayit["not_metni"] == "analiz ekranı testi"
    assert kayit["manuel_giris"] is True


def test_plaka_analiz_toplam_gecis_dogru_sayilir(client, operator_header):
    """GÜVENLİK/DOĞRULUK KÖK NEDEN REGRESYON TESTİ (2026-09-17): kullanıcı,
    panelde bir plakaya tıklayınca açılan "Plaka Analizi" penceresinin,
    plakanın GERÇEKTEN var olan geçişlerine rağmen her zaman "Toplam Geçiş:
    0 / Kayıt yok" gösterdiğini bildirdi. Kök neden: main.py::plaka_analiz
    boşluksuz normalize edilmiş bir değerle, boşluklu SAKLANAN
    `Kayit.plaka_no` arasında DOĞRUDAN SQL eşitliği kullanıyordu -- iki taraf
    da farklı biçimde olduğu için sorgu HİÇBİR ZAMAN eşleşmiyordu."""
    for _ in range(3):
        r = client.post("/kayitlar", json={"plaka_no": "34 TGS 09", "kamera_id": "TEST", "yon": "giris"},
                         headers=operator_header)
        assert r.status_code == 200, r.text

    r2 = client.get("/kayitlar/analiz/34 TGS 09", headers=operator_header)
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    assert veri["toplam_gecis"] == 3, "Plaka Analizi gerçek geçiş sayısını göstermeliydi (0 değil)"
    assert veri["son_gecis"] is not None
    assert len(veri["son_kayitlar"]) == 3
    assert veri["plaka_no"] == "34 TGS 09", (
        "Görüntülenen plaka, kayıtlardaki OKUNABİLİR (boşluklu) biçimde dönmeli, "
        "normalize edilmiş/boşluksuz hali değil"
    )


def test_plaka_analiz_kara_liste_durumunu_dogru_gosterir(client, yetkili_header):
    """Aynı kök nedenin bir başka belirtisi: Plaka Analizi'ndeki "Kara Liste"
    rozeti, plaka gerçekten kara listede olsa bile her zaman "Temiz"
    gösteriyordu (bkz. yukarıdaki not)."""
    r = client.post("/kara-listesi", json={"plaka_no": "34 PAK 10", "sebep": "test"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    r2 = client.get("/kayitlar/analiz/34 PAK 10", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["kara_listesinde"] is True


# ------------------------------------------------------------------
# "Son kullanılan not" önerisi -- her gece 23:59'da sıfırlanır (2026-09-17, devam)
# ------------------------------------------------------------------
# Kullanıcı senaryosu: yetkisiz bir araca (örn. bir kargo aracına, "PTT
# Kargo" örneğindeki gibi) panelden elle not eklendiğinde, aynı plaka aynı
# gün tekrar geldiğinde görevli notu yeniden yazmasın diye bir sonraki not
# kutusuna ÖNERİ olarak sunulur (bkz. main.py::_SON_NOT_ONBELLEGI). Kullanıcı
# açıkça bu önerinin bir sonraki güne HİÇ taşınmamasını istedi -- gerçek
# denetim kaydı olan Kayit.not_metni'nden TAMAMEN AYRI, geçici bir önbellek.

def test_son_not_onerisi_kayitsiz_plaka_icin_bos_doner(client, yetkili_header):
    r = client.get("/kayitlar/son-not", params={"plaka": "34 YOK 99"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["not_metni"] is None


def test_manuel_kayit_notu_son_not_onerisine_yansir(client, operator_header, yetkili_header):
    """Kullanıcının verdiği örneğin birebir tekrarı: yetkisiz bir araca
    (kargo aracı) "PTT Kargo" notuyla manuel bir giriş kaydı eklenir; aynı
    plaka için son-not önerisi bu notu döndürmeli."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 PTT 01", "kamera_id": "PANEL-MANUEL", "yon": "giris",
        "guven_skoru": None, "not_metni": "PTT Kargo",
    }, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["yetki_durumu"] in ("yetkisiz", "bilinmiyor")

    r2 = client.get("/kayitlar/son-not", params={"plaka": "34 PTT 01"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["not_metni"] == "PTT Kargo"

    # Aynı gün içinde aynı aracın çıkış kaydı ayrıca eklense bile (örn. saat
    # 13:00), öneri hâlâ aynı notu göstermeli -- kalıcı kayda hiç dokunmadan.
    r3 = client.post("/kayitlar", json={
        "plaka_no": "34 PTT 01", "kamera_id": "PANEL-MANUEL", "yon": "cikis",
    }, headers=operator_header)
    assert r3.status_code == 200, r3.text
    r4 = client.get("/kayitlar/son-not", params={"plaka": "34 PTT 01"}, headers=yetkili_header)
    assert r4.json()["not_metni"] == "PTT Kargo"


def test_kayit_duzenle_notu_da_son_not_onerisine_yansir(client, operator_header, yetkili_header):
    """Not yalnızca yeni kayıt eklerken değil, mevcut bir kaydı (Kayıt
    Düzenle / Ziyaretçi Girişi -- ikisi de PATCH /kayitlar/{id} kullanır)
    düzenlerken eklenirse de önbelleğe yansımalı."""
    r = client.post("/kayitlar", json={"plaka_no": "34 DZL 02", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    assert r.status_code == 200, r.text
    kayit_id = r.json()["id"]

    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"not_metni": "Misafir - B Blok"}, headers=operator_header)
    assert r2.status_code == 200, r2.text

    r3 = client.get("/kayitlar/son-not", params={"plaka": "34 DZL 02"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["not_metni"] == "Misafir - B Blok"


def test_plaka_analiz_son_not_onerisini_dondurur(client, operator_header):
    """Plaka Analizi ekranındaki "Manuel Kayıt Ekle" not kutusunun
    doldurulabilmesi için, analiz uç noktası da öneriyi kendi yanıtında
    döndürmeli (bkz. main.py::plaka_analiz'deki son_not_onerisi alanı)."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 SNO 03", "kamera_id": "PANEL-MANUEL", "yon": "giris", "not_metni": "PTT Kargo",
    }, headers=operator_header)
    assert r.status_code == 200, r.text

    r2 = client.get("/kayitlar/analiz/34 SNO 03", headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["son_not_onerisi"] == "PTT Kargo"


def test_son_not_onerisi_gun_degisince_sifirlanir(client, yetkili_header, operator_header):
    """Kullanıcının açık talebi: bir önceki günün notu bir sonraki güne HİÇ
    taşınmamalı. Arka plan temizlik döngüsünün saat 23:59'u beklemesini
    test içinde simüle etmek yerine (bu, gerçek zamanı beklemeyi gerektirir),
    önbellekteki tarihi doğrudan DÜN olarak ayarlayıp pasif sona erme
    mantığının (_son_not_oku) çalıştığını doğruluyoruz -- aktif 23:59
    döngüsü yalnızca belleği erkenden boşaltmak içindir, doğruluk buna değil
    bu pasif kontrole dayanır (bkz. main.py::_son_not_oku'nun docstring'i)."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 DUN 04", "kamera_id": "PANEL-MANUEL", "yon": "giris", "not_metni": "PTT Kargo",
    }, headers=operator_header)
    assert r.status_code == 200, r.text

    r2 = client.get("/kayitlar/son-not", params={"plaka": "34 DUN 04"}, headers=yetkili_header)
    assert r2.json()["not_metni"] == "PTT Kargo", "Önce normal şekilde önbelleğe düşmeli"

    # Önbellekteki tarihi doğrudan "dün"e çekerek gün değişimini simüle et.
    hedef = pts_main._plaka_normalize("34 DUN 04")
    assert hedef in pts_main._SON_NOT_ONBELLEGI
    pts_main._SON_NOT_ONBELLEGI[hedef]["tarih"] = (datetime.now() - timedelta(days=1)).date()

    r3 = client.get("/kayitlar/son-not", params={"plaka": "34 DUN 04"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["not_metni"] is None, "Dünden kalan not önerisi bugüne taşınmamalıydı"
    # Pasif sıfırlama, önbellekten de fiilen silmeli (bellek şişmesin diye).
    assert hedef not in pts_main._SON_NOT_ONBELLEGI


# ------------------------------------------------------------------
# Kamera yön değiştirme + tespit alanı (ROI) sınırlama
# ------------------------------------------------------------------
# Kök neden (2026-09-17, gerçek kullanıcı ortamında bulundu): giriş ve çıkış
# kameralarının açıları birbirinin şeridini de görecek şekilde örtüşünce,
# giriş yapan bir araç çıkış kamerasına da yansıyıp aynı anda hem "giriş" hem
# "çıkış" olarak iki ayrı kayıt oluşturuyordu. Bunu çözmek için: (1) bir
# kameranın yönünü RTSP adresini/parolasını yeniden girmeye gerek kalmadan
# yerinde değiştirebilen PATCH /kameralar/{id}/yon ve (2) her kameraya
# yüzde tabanlı bir tespit alanı (ROI) tanımlayıp bu alanın dışındaki
# tespitleri oy birikimine hiç sokmayan PATCH /kameralar/{id}/roi eklendi.

@pytest.fixture(scope="module")
def roi_test_kamera_id(client, admin_header):
    """Bu modüldeki lisans limiti daha önceki testlerde (bkz.
    test_lisans_aktivasyonu_ve_kamera_limiti) 1 olarak aktifleştirilip o tek
    hak da kullanılmış durumda -- bu yüzden burada limiti yükselten YENİ bir
    lisans aktive edip kendi test kameramızı ekliyoruz."""
    anahtar = lisans.uret("ROI Test Site", kamera_limiti=10, gun=30)
    r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=admin_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kameralar", json={
        "ad": "ROI Test Kamerası", "rtsp_url": "rtsp://127.0.0.1/roitest", "yon": "giris",
    }, headers=admin_header)
    assert r2.status_code == 200, r2.text
    return r2.json()["id"]


def test_kamera_yon_degistir_operator_calistirabilir_ve_yon_gunceller(client, operator_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/yon", json={"yon": "cikis"}, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["yon"] == "cikis"

    # Panel/başka testler karışmasın diye eski haline geri alıyoruz.
    r2 = client.patch(f"/kameralar/{roi_test_kamera_id}/yon", json={"yon": "giris"}, headers=operator_header)
    assert r2.status_code == 200
    assert r2.json()["yon"] == "giris"


def test_kamera_yon_degistir_gecersiz_deger_400_doner(client, operator_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/yon", json={"yon": "yukari"}, headers=operator_header)
    assert r.status_code == 400


def test_kamera_yon_degistir_bulunamayan_kamera_404_doner(client, operator_header):
    r = client.patch("/kameralar/YOK-BOYLE-BIR-KAMERA/yon", json={"yon": "giris"}, headers=operator_header)
    assert r.status_code == 404


def test_kamera_yon_degistir_izleyici_yetkisiz_403_doner(client, izleyici_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/yon", json={"yon": "cikis"}, headers=izleyici_header)
    assert r.status_code == 403


# ------------------------------------------------------------------
# Kamera adı değiştirme (2026-09-25)
# ------------------------------------------------------------------
# Kullanıcı isteği: "tanımlı kamera listesine tanımlı kameranın ismini
# değiştirmek için buton koyar mısın". Kritik olan kısım -- ve bu testlerin
# asıl amacı -- kameranın "ad"ının yalnızca cameras.json'da bir etiket değil,
# AYNI ZAMANDA Kayit.kamera_id olarak damgalanan değerin ta kendisi olması
# (bkz. main.py::kamera_ad_degistir'in docstring'i): ad değiştiğinde bu
# kameraya ait GEÇMİŞ kayıtların da yeni adla eşleşmesi gerekiyor, aksi
# halde kamera erişim kısıtlaması olan bir hesap o kameranın geçmişini
# sessizce kaybedebilir (2026-09-21 "id vs ad" hata sınıfıyla AYNI risk).

def test_kamera_ad_degistir_operator_calistirabilir_ve_gecmis_kayitlari_gunceller(client, operator_header, roi_test_kamera_id):
    # Ad değişmeden ÖNCE, eski adla bir geçiş kaydı oluştur.
    r_kayit = client.post("/kayitlar", json={
        "plaka_no": "34 KAD 01", "kamera_id": "ROI Test Kamerası", "yon": "giris",
    }, headers=operator_header)
    assert r_kayit.status_code == 200, r_kayit.text
    kayit_id = r_kayit.json()["id"]

    try:
        r = client.patch(f"/kameralar/{roi_test_kamera_id}/ad", json={"ad": "ROI Test Kamerası (Yeni)"}, headers=operator_header)
        assert r.status_code == 200, r.text
        assert r.json()["ad"] == "ROI Test Kamerası (Yeni)"

        # Kameranın id'si ve RTSP adresi DEĞİŞMEMİŞ olmalı.
        assert r.json()["id"] == roi_test_kamera_id

        # Ad değişmeden önce oluşturulan kayıt da yeni adla eşleşmeli --
        # aksi halde "yetim" kalırdı (bkz. yukarıdaki modül notu).
        r_guncel_kayit = client.get(f"/kayitlar/{kayit_id}", headers=operator_header)
        assert r_guncel_kayit.status_code == 200, r_guncel_kayit.text
        assert r_guncel_kayit.json()["kamera_id"] == "ROI Test Kamerası (Yeni)"

        # Ad değişikliğinden SONRA oluşturulan yeni bir kayıt da doğal olarak
        # yeni adla damgalanmalı.
        r_kayit2 = client.post("/kayitlar", json={
            "plaka_no": "34 KAD 02", "kamera_id": "ROI Test Kamerası (Yeni)", "yon": "giris",
        }, headers=operator_header)
        assert r_kayit2.status_code == 200, r_kayit2.text
        assert r_kayit2.json()["kamera_id"] == "ROI Test Kamerası (Yeni)"
    finally:
        # Panel/başka testler karışmasın diye eski haline geri alıyoruz --
        # bkz. yön testindeki AYNI temizlik deseni.
        r_geri = client.patch(f"/kameralar/{roi_test_kamera_id}/ad", json={"ad": "ROI Test Kamerası"}, headers=operator_header)
        assert r_geri.status_code == 200, r_geri.text
        r_kayit_geri = client.get(f"/kayitlar/{kayit_id}", headers=operator_header)
        assert r_kayit_geri.json()["kamera_id"] == "ROI Test Kamerası", "geri alma sonrası eski kayıt da eski ada dönmeli"


def test_kamera_ad_degistir_ayni_ada_degistirmek_no_op_gibi_davranir(client, operator_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/ad", json={"ad": "ROI Test Kamerası"}, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["ad"] == "ROI Test Kamerası"


def test_kamera_ad_degistir_bos_ad_400_doner(client, operator_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/ad", json={"ad": "   "}, headers=operator_header)
    assert r.status_code == 400


def test_kamera_ad_degistir_baska_kamerayla_cakisirsa_400_doner(client, yetkili_header, operator_header, roi_test_kamera_id):
    r_yeni = client.post("/kameralar", json={
        "ad": "Çakışma Test Kamerası", "rtsp_url": "rtsp://127.0.0.1/cakisma", "yon": "giris",
    }, headers=yetkili_header)
    assert r_yeni.status_code == 200, r_yeni.text
    yeni_id = r_yeni.json()["id"]
    try:
        # Büyük/küçük harf ve baştaki/sondaki boşluk farkı da yakalanmalı.
        r = client.patch(f"/kameralar/{roi_test_kamera_id}/ad", json={"ad": " çakışma test kamerası "}, headers=operator_header)
        assert r.status_code == 400
    finally:
        client.delete(f"/kameralar/{yeni_id}", headers=yetkili_header)


def test_kamera_ad_degistir_bulunamayan_kamera_404_doner(client, operator_header):
    r = client.patch("/kameralar/YOK-BOYLE-BIR-KAMERA/ad", json={"ad": "Yeni Ad"}, headers=operator_header)
    assert r.status_code == 404


def test_kamera_ad_degistir_izleyici_yetkisiz_403_doner(client, izleyici_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/ad", json={"ad": "İzleyici Deneme"}, headers=izleyici_header)
    assert r.status_code == 403


def test_kamera_roi_guncelle_operator_calistirabilir_ve_alani_kaydeder(client, operator_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                      json={"x1": 10, "y1": 5, "x2": 90, "y2": 95}, headers=operator_header)
    assert r.status_code == 200, r.text
    kamera = r.json()
    assert kamera["roi"] == {"x1": 10.0, "y1": 5.0, "x2": 90.0, "y2": 95.0}

    # Kalıcı mı diye /kameralar listesinden de doğrula.
    r2 = client.get("/kameralar", headers=operator_header)
    kaydedilen = next(k for k in r2.json() if k["id"] == roi_test_kamera_id)
    assert kaydedilen["roi"] == {"x1": 10.0, "y1": 5.0, "x2": 90.0, "y2": 95.0}


def test_kamera_roi_guncelle_temizle_alani_kaldirir(client, operator_header, roi_test_kamera_id):
    # Önce bir alan tanımlı olduğundan emin ol.
    r0 = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                       json={"x1": 0, "y1": 0, "x2": 50, "y2": 50}, headers=operator_header)
    assert r0.status_code == 200 and r0.json()["roi"] is not None

    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi", json={"temizle": True}, headers=operator_header)
    assert r.status_code == 200, r.text
    # NOT: temizlenince "roi" anahtarı sözlükten tamamen kaldırılıyor
    # (kamera.pop("roi", None)) -- yanıt JSON'unda hiç bulunmaz, None değil.
    assert r.json().get("roi") is None


@pytest.mark.parametrize("govde", [
    {"x1": 50, "y1": 0, "x2": 40, "y2": 100},   # x1 >= x2
    {"x1": 0, "y1": 80, "x2": 100, "y2": 20},   # y1 >= y2
    {"x1": -5, "y1": 0, "x2": 100, "y2": 100},  # 0-100 dışı
    {"x1": 0, "y1": 0, "x2": 100, "y2": 150},   # 0-100 dışı
    {"x1": 0, "y1": 0, "x2": 100},              # eksik alan (y2 yok), temizle=false
])
def test_kamera_roi_guncelle_gecersiz_degerler_400_doner(client, operator_header, roi_test_kamera_id, govde):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi", json=govde, headers=operator_header)
    assert r.status_code == 400, r.text


def test_kamera_roi_guncelle_bulunamayan_kamera_404_doner(client, operator_header):
    r = client.patch("/kameralar/YOK-BOYLE-BIR-KAMERA/roi",
                      json={"x1": 0, "y1": 0, "x2": 100, "y2": 100}, headers=operator_header)
    assert r.status_code == 404


def test_kamera_roi_guncelle_izleyici_yetkisiz_403_doner(client, izleyici_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                      json={"x1": 0, "y1": 0, "x2": 100, "y2": 100}, headers=izleyici_header)
    assert r.status_code == 403


# ------------------------------------------------------------------
# Tespit alanı (ROI) — SERBEST ÇİZİM (polygon), 2026-09-20
#
# Kullanıcı geri bildirimi (birebir): "bir de alan sınırı eklemiştik bu alan
# sınırına serbest çizim ekleme şansımız var mı kare seçimde bazen farklı
# yönden geçen araçları da tespit ediyor bunu istemiyorum" -- dikdörtgenin
# yanına, keyfi köşe sayılı bir çokgen tanımlanabilen `polygon` alanı eklendi
# (bkz. schemas.KameraRoiGuncelle, main.py::_roi_polygon_gecerlilestir).
# ------------------------------------------------------------------

def test_kamera_roi_guncelle_polygon_ile_kaydeder(client, operator_header, roi_test_kamera_id):
    noktalar = [{"x": 0, "y": 0}, {"x": 30, "y": 0}, {"x": 70, "y": 100}, {"x": 0, "y": 100}]
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                      json={"polygon": noktalar}, headers=operator_header)
    assert r.status_code == 200, r.text
    kamera = r.json()
    assert kamera["roi"] == {"tip": "polygon", "noktalar": noktalar}

    # Kalıcı mı diye /kameralar listesinden de doğrula.
    r2 = client.get("/kameralar", headers=operator_header)
    kaydedilen = next(k for k in r2.json() if k["id"] == roi_test_kamera_id)
    assert kaydedilen["roi"] == {"tip": "polygon", "noktalar": noktalar}


def test_kamera_roi_guncelle_polygon_temizlenebilir(client, operator_header, roi_test_kamera_id):
    r0 = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                       json={"polygon": [{"x": 0, "y": 0}, {"x": 50, "y": 0}, {"x": 50, "y": 50}]},
                       headers=operator_header)
    assert r0.status_code == 200 and r0.json()["roi"] is not None

    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi", json={"temizle": True}, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json().get("roi") is None


def test_kamera_roi_guncelle_polygon_2_nokta_ile_400_doner(client, operator_header, roi_test_kamera_id):
    """Bir çokgen için en az 3 köşe gerekir -- 2 nokta (bir doğru parçası)
    geçerli bir alan tanımlamaz."""
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                      json={"polygon": [{"x": 0, "y": 0}, {"x": 50, "y": 50}]}, headers=operator_header)
    assert r.status_code == 400, r.text


def test_kamera_roi_guncelle_polygon_asiri_nokta_ile_400_doner(client, operator_header, roi_test_kamera_id):
    """Aşırı sayıda nokta (örn. bir sürükleme olayının yanlışlıkla yüzlerce
    tıklama olarak işlenmesi) reddedilmeli -- bkz. main.py::
    _ROI_POLIGON_MAX_NOKTA."""
    noktalar = [{"x": i % 100, "y": (i * 3) % 100} for i in range(30)]
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                      json={"polygon": noktalar}, headers=operator_header)
    assert r.status_code == 400, r.text


@pytest.mark.parametrize("noktalar", [
    [{"x": -5, "y": 0}, {"x": 50, "y": 0}, {"x": 50, "y": 50}],   # 0-100 dışı (x)
    [{"x": 0, "y": 0}, {"x": 50, "y": 150}, {"x": 50, "y": 50}],  # 0-100 dışı (y)
])
def test_kamera_roi_guncelle_polygon_gecersiz_koordinat_400_doner(client, operator_header, roi_test_kamera_id, noktalar):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                      json={"polygon": noktalar}, headers=operator_header)
    assert r.status_code == 400, r.text


def test_kamera_roi_guncelle_polygon_izleyici_yetkisiz_403_doner(client, izleyici_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                      json={"polygon": [{"x": 0, "y": 0}, {"x": 50, "y": 0}, {"x": 50, "y": 50}]},
                      headers=izleyici_header)
    assert r.status_code == 403


# ------------------------------------------------------------------
# "sakin" (site sakini öz-hizmet portalı) rolü — 2026-09-17
# ------------------------------------------------------------------
# Kök neden: kullanıcı, ekran görüntüleriyle bir referans ürünün "Abone
# Düzenle" ekranını göstererek site sakinlerinin kendi kullanıcı adı/
# şifresiyle giriş yapıp kendi araç/geçmiş bilgisini yönetebildiği bir
# öz-hizmet hesabı istedi. Bu, panelin önceki üç rolünden (yönetici/
# operatör/izleyici — hepsi "güvenilir iç personel") temelde farklı: bir
# "sakin" DIŞARIDAN bir hesap olduğu için, yalnızca kendi verisine
# erişebilmesi ve tüm dahili/genel amaçlı uçlara (kişi listesi, tüm
# kayıtlar, kameralar, sistem logları vb.) KESİNLİKLE erişememesi gerekir
# (bkz. main.py::_personel_girisi_gerekli ve _sakin_girisi_gerekli).

def test_sakin_olusturma_kisi_id_zorunlu_400_doner(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "sakin-kisisiz", "parola": "GucluParola123!", "rol": "sakin",
    }, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_sakin_olusturma_olmayan_kisi_404_doner(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "sakin-yokkisi", "parola": "GucluParola123!", "rol": "sakin", "kisi_id": 999999,
    }, headers=yetkili_header)
    assert r.status_code == 404, r.text


def test_sakin_olusturma_gecerli_kisiyle_basarili(client, yetkili_header, sakin_kisi_id):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "sakin-basarili", "parola": "GucluParola123!", "rol": "sakin", "kisi_id": sakin_kisi_id,
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["kisi_id"] == sakin_kisi_id
    assert r.json()["rol"] == "sakin"


def test_sakin_olmayan_rolde_kisi_id_yok_sayilir(client, yetkili_header, sakin_kisi_id):
    """rol != 'sakin' iken kisi_id gönderilse bile anlamsızdır ve kayda
    geçmemeli (bkz. main.py::_sakin_kisi_id_dogrula)."""
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "izleyici-kisili", "parola": "GucluParola123!", "rol": "izleyici", "kisi_id": sakin_kisi_id,
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["kisi_id"] is None


def test_kullanici_guncelle_sakine_terfi_kisi_id_gerektirir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "terfi-oncesi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    r2 = client.put(f"/kullanicilar/{kid}", json={"rol": "sakin"}, headers=yetkili_header)
    assert r2.status_code == 400, r2.text


def test_kullanici_guncelle_sakinden_baska_role_kisi_id_temizlenir(client, yetkili_header, sakin_kisi_id):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "sakin-sonra-operator", "parola": "GucluParola123!", "rol": "sakin", "kisi_id": sakin_kisi_id,
    }, headers=yetkili_header)
    kid = r.json()["id"]
    r2 = client.put(f"/kullanicilar/{kid}", json={"rol": "operatör"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["kisi_id"] is None


def test_kullanici_guncelle_rol_degisikligi_loglanir(client, caplog, yetkili_header):
    """2026-09-20: rol değişikliği, hesap aktif/pasif yapma ve parola
    sıfırlama gibi hassas kullanıcı-yönetimi işlemleri önceden HİÇBİR YERE
    loglanmıyordu -- "kim, kimin rolünü ne zaman değiştirdi" sorusu
    cevapsızdı (bkz. main.py::kullanici_guncelle). Parolanın KENDİSİNİN
    asla loglanmadığını da doğruluyoruz."""
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "denetim-log-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    with caplog.at_level("INFO", logger="pts"):
        r2 = client.put(
            f"/kullanicilar/{kid}",
            json={"rol": "operatör", "aktif": False, "parola": "YeniGucluParola456!"},
            headers=yetkili_header,
        )
    assert r2.status_code == 200, r2.text
    assert "denetim-log-testi" in caplog.text
    assert "rol: izleyici -> operatör" in caplog.text
    assert "aktif: True -> False" in caplog.text
    assert "parola sıfırlandı" in caplog.text
    assert "YeniGucluParola456!" not in caplog.text  # parolanın kendisi ASLA loglanmamalı

    # `kullanici_adi` filtresi İŞLEMİ YAPANA göredir; hedef hesabın adı açıklamada geçer.
    r3 = client.get("/denetim-kayitlari", params={"eylem": "kullanici_guncelle"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    kayit = next(k for k in r3.json() if "denetim-log-testi" in k["aciklama"])
    assert "rol: izleyici -> operatör" in kayit["aciklama"]
    assert "YeniGucluParola456!" not in kayit["aciklama"]


def test_kullanici_guncelle_degisiklik_yoksa_loglanmiyor(client, caplog, yetkili_header):
    """Boş/etkisiz bir PUT (mevcut değerlerin aynısı gönderilmesi) log
    spam'ine yol açmamalı (bkz. main.py::kullanici_guncelle)."""
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "degisiklik-yok-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    with caplog.at_level("INFO", logger="pts"):
        # Hesabı OLUŞTURMA işleminin kendi logu (aynı kullanıcı adını içerir) yakalanmış
        # olabilir; yalnızca boş PUT'un log üretmediğini ölçmek için temizlenir.
        caplog.clear()
        r2 = client.put(f"/kullanicilar/{kid}", json={}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert "degisiklik-yok-testi" not in caplog.text


def test_kullanici_silme_loglanir(client, caplog, yetkili_header):
    """2026-09-20: bir kullanıcı hesabının silinmesi önceden hiçbir yere
    loglanmıyordu (bkz. main.py::kullanici_sil)."""
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "silinecek-denetim-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    with caplog.at_level("INFO", logger="pts"):
        r2 = client.delete(f"/kullanicilar/{kid}", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert "silinecek-denetim-testi" in caplog.text

    r3 = client.get("/denetim-kayitlari", params={"eylem": "kullanici_sil"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert any("silinecek-denetim-testi" in k["aciklama"] for k in r3.json())


# ------------------------------------------------------------------
# "Hesap Güvenliği: Parola Kuralı" (2026-09-26, kullanıcı isteği) -- bkz.
# main.py::_parola_politikasi_dogrula. Önceden yalnızca UZUNLUK (en az 8
# karakter) kontrol ediliyordu; "12345678"/"aaaaaaaa" gibi tahmin edilmesi
# çok kolay parolalar sorunsuz kabul ediliyordu.
# ------------------------------------------------------------------

def test_parola_politikasi_dogrula_kisa_parola_reddeder():
    with pytest.raises(Exception) as exc_info:
        pts_main._parola_politikasi_dogrula("Ab1")
    assert exc_info.value.status_code == 400


def test_parola_politikasi_dogrula_harfsiz_parola_reddeder():
    with pytest.raises(Exception) as exc_info:
        pts_main._parola_politikasi_dogrula("12345678")
    assert exc_info.value.status_code == 400
    assert "harf" in exc_info.value.detail


def test_parola_politikasi_dogrula_rakamsiz_parola_reddeder():
    with pytest.raises(Exception) as exc_info:
        pts_main._parola_politikasi_dogrula("abcdefgh")
    assert exc_info.value.status_code == 400
    assert "rakam" in exc_info.value.detail


def test_parola_politikasi_dogrula_kullanici_adiyla_ayni_parola_reddeder():
    with pytest.raises(Exception) as exc_info:
        pts_main._parola_politikasi_dogrula("Bulent123", kullanici_adi="Bulent123")
    assert exc_info.value.status_code == 400


def test_parola_politikasi_dogrula_gecerli_parola_kabul_eder():
    pts_main._parola_politikasi_dogrula("GucluParola123!", kullanici_adi="admin")  # hata fırlatmamalı


def test_kullanici_ekle_zayif_parola_ile_reddedilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "zayif-parola-testi", "parola": "aaaaaaaa", "rol": "izleyici",
    }, headers=yetkili_header)
    assert r.status_code == 400, r.text
    assert "rakam" in r.json()["detail"]


def test_kullanici_guncelle_zayif_parola_ile_reddedilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "guncelle-zayif-parola-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    r2 = client.put(f"/kullanicilar/{kid}", json={"parola": "12345678"}, headers=yetkili_header)
    assert r2.status_code == 400, r2.text


# ------------------------------------------------------------------
# "Hesap Güvenliği: Aktif Oturumları Görme ve Uzaktan Kapatma" (2026-09-26,
# kullanıcı isteği) -- bkz. models.OturumTokeni, main.py::_giris_gerekli/
# _token_uret/_token_coz/_oturum_dogrula_ve_guncelle. KÖK NEDEN: kimlik
# doğrulama önceden TAMAMEN DURUMSUZDU -- bir token'ın imzası geçerliyse
# (süresi -8 saat- dolmadıysa) onu parola değiştirmeden iptal etmenin hiçbir
# yolu yoktu.
# ------------------------------------------------------------------

def test_giris_yapinca_oturum_tokeni_satiri_olusturulur(client, yetkili_header):
    from backend.database import SessionLocal
    from backend import models

    r = client.post("/kullanicilar", json={
        "kullanici_adi": "oturum-satiri-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    r2 = client.post("/auth/giris", json={"kullanici_adi": "oturum-satiri-testi", "parola": "GucluParola123!"})
    assert r2.status_code == 200, r2.text

    db = SessionLocal()
    try:
        satirlar = db.query(models.OturumTokeni).filter(models.OturumTokeni.kullanici_id == kid).all()
        assert len(satirlar) == 1
        assert satirlar[0].jti
        assert satirlar[0].bitis_tarihi is not None
    finally:
        db.close()


def test_oturumlari_listele_yalnizca_yonetici_gorebilir(client, izleyici_header):
    r = client.get("/kullanicilar/oturumlar", headers=izleyici_header)
    assert r.status_code == 403


def test_oturumlari_listele_bu_oturumu_isaretler(client, yetkili_header):
    r = client.get("/kullanicilar/oturumlar", headers=yetkili_header)
    assert r.status_code == 200, r.text
    satirlar = r.json()
    assert any(s["bu_oturum"] for s in satirlar), "İsteği yapan yöneticinin KENDİ oturumu işaretlenmeli"


def test_oturumu_kapatinca_token_gecersiz_olur(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "oturum-kapatma-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    r2 = client.post("/auth/giris", json={"kullanici_adi": "oturum-kapatma-testi", "parola": "GucluParola123!"})
    assert r2.status_code == 200, r2.text
    hedef_header = {"Authorization": f"Bearer {r2.json()['token']}"}

    assert client.get("/kisiler", headers=hedef_header).status_code == 200

    satirlar = client.get("/kullanicilar/oturumlar", headers=yetkili_header).json()
    satir = next(s for s in satirlar if s["kullanici_id"] == kid)

    r3 = client.delete(f"/kullanicilar/oturumlar/{satir['id']}", headers=yetkili_header)
    assert r3.status_code == 200, r3.text

    r4 = client.get("/kisiler", headers=hedef_header)
    assert r4.status_code == 401, "Kapatılmış bir oturumun token'ı ARTIK kabul edilmemeli"


def test_oturumu_kapatma_denetim_kaydina_yazilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "oturum-denetim-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    client.post("/auth/giris", json={"kullanici_adi": "oturum-denetim-testi", "parola": "GucluParola123!"})
    satirlar = client.get("/kullanicilar/oturumlar", headers=yetkili_header).json()
    satir = next(s for s in satirlar if s["kullanici_id"] == kid)
    r2 = client.delete(f"/kullanicilar/oturumlar/{satir['id']}", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    r3 = client.get("/denetim-kayitlari", params={"eylem": "oturum_kapat"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert any("oturum-denetim-testi" in k["aciklama"] for k in r3.json())


def test_oturumu_kapatma_bulunamayan_id_404_doner(client, yetkili_header):
    r = client.delete("/kullanicilar/oturumlar/999999999", headers=yetkili_header)
    assert r.status_code == 404


def test_parola_sifirlaninca_eski_oturumlar_kapatilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "parola-sifirlama-oturum-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    r2 = client.post("/auth/giris", json={"kullanici_adi": "parola-sifirlama-oturum-testi", "parola": "GucluParola123!"})
    eski_header = {"Authorization": f"Bearer {r2.json()['token']}"}
    assert client.get("/kisiler", headers=eski_header).status_code == 200

    r3 = client.put(f"/kullanicilar/{kid}", json={"parola": "YeniGucluParola456!"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text

    r4 = client.get("/kisiler", headers=eski_header)
    assert r4.status_code == 401, "Parola sıfırlanınca ESKİ token hemen geçersiz olmalı"


def test_hesap_pasife_alinca_eski_oturumlar_kapatilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "pasif-oturum-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    r2 = client.post("/auth/giris", json={"kullanici_adi": "pasif-oturum-testi", "parola": "GucluParola123!"})
    header = {"Authorization": f"Bearer {r2.json()['token']}"}
    assert client.get("/kisiler", headers=header).status_code == 200

    r3 = client.put(f"/kullanicilar/{kid}", json={"aktif": False}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text

    r4 = client.get("/kisiler", headers=header)
    assert r4.status_code == 401


def test_kullanici_silinince_oturum_satirlari_da_silinir(client, yetkili_header):
    from backend.database import SessionLocal
    from backend import models

    r = client.post("/kullanicilar", json={
        "kullanici_adi": "silinen-hesap-oturum-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    client.post("/auth/giris", json={"kullanici_adi": "silinen-hesap-oturum-testi", "parola": "GucluParola123!"})

    r2 = client.delete(f"/kullanicilar/{kid}", headers=yetkili_header)
    assert r2.status_code == 200, r2.text

    db = SessionLocal()
    try:
        kalan = db.query(models.OturumTokeni).filter(models.OturumTokeni.kullanici_id == kid).count()
        assert kalan == 0
    finally:
        db.close()


def test_oturum_temizlik_bir_kontrol_suresi_gecmis_satiri_siler():
    from backend.database import SessionLocal
    from backend import models

    db = SessionLocal()
    try:
        gecmis = models.OturumTokeni(
            kullanici_id=1, jti="gecmis-oturum-test-jti-0000", ip_adresi="127.0.0.1",
            bitis_tarihi=datetime.now() - timedelta(hours=1),
        )
        gelecek = models.OturumTokeni(
            kullanici_id=1, jti="gelecek-oturum-test-jti-000", ip_adresi="127.0.0.1",
            bitis_tarihi=datetime.now() + timedelta(hours=1),
        )
        db.add_all([gecmis, gelecek])
        db.commit()
    finally:
        db.close()

    try:
        pts_main._oturum_temizlik_bir_kontrol()

        db = SessionLocal()
        try:
            assert db.query(models.OturumTokeni).filter(
                models.OturumTokeni.jti == "gecmis-oturum-test-jti-0000"
            ).first() is None
            assert db.query(models.OturumTokeni).filter(
                models.OturumTokeni.jti == "gelecek-oturum-test-jti-000"
            ).first() is not None
        finally:
            db.close()
    finally:
        db = SessionLocal()
        db.query(models.OturumTokeni).filter(models.OturumTokeni.jti == "gelecek-oturum-test-jti-000").delete()
        db.commit()
        db.close()


def test_token_coz_eski_bicim_jtisiz_token_500_yerine_401_doner(client):
    """Eski (jti eklenmeden ÖNceki) iki-parçalı imza biçimiyle üretilmiş bir
    token gönderilirse -- ör. sunucu güncellenirken hâlâ tarayıcıda kalmış
    bir oturum -- sunucu çökmeden (500) net bir 401 dönmelidir."""
    import base64
    bitis = int(pts_main.time.time()) + 3600
    govde = f"1:{bitis}".encode("utf-8")
    imza = pts_main.hmac.new(pts_main.AUTH_SECRET.encode("utf-8"), govde, pts_main.hashlib.sha256).digest()
    eski_bicim_token = base64.urlsafe_b64encode(govde + b":" + imza).decode("ascii").rstrip("=")
    r = client.get("/kisiler", headers={"Authorization": f"Bearer {eski_bicim_token}"})
    assert r.status_code == 401


# ------------------------------------------------------------------
# "Nizamiye Bazlı Kamera Erişimi" (2026-09-21) -- bir kullanıcı hesabını
# belirli kameralarla sınırlama (bkz. models.Kullanici.kamera_erisim_listesi,
# main.py::_kullanicinin_izinli_kameralari). Kullanıcı talebi: aynı ağdaki
# farklı bilgisayarlardan/noktalardan çalışan güvenlik personelinin yalnızca
# KENDİ noktasının kameralarını görebilmesi ("Bülent" örneği -- Lojman
# Nizamiye'de yalnızca 2 kamera görmesi gerekiyor, Ana Nizamiye'nin 4
# kamerasını GÖRMEMELİ).
# ------------------------------------------------------------------

@pytest.fixture(scope="module")
def kamera_erisim_test_kameralari(client, admin_header):
    """Bu testler için İKİ ayrı GERÇEK kamera (bkz. roi_test_kamera_id'deki
    AYNI lisans-yükseltme deseni -- bu modüldeki lisans limiti önceki
    testlerde tüketilmiş olabilir).

    Hem "id" (cameras.json'daki KİMLİK -- her zaman rastgele bir UUID, bkz.
    main.py::kamera_ekle) hem de "ad" (gerçek geçiş kayıtlarının
    `Kayit.kamera_id` alanına damgalanan değer, bkz. main.py::_pipeline_
    baslat) döndürülür -- ikisi KASITLI olarak FARKLI (id ASLA "ad" ile aynı
    değildir, gerçek bir kamera eklerken de böyle), ki testler "id ile ad
    tesadüfen aynı" durumunu maskeleyip 2026-09-21'de gerçek üretim
    verisiyle bulunan id/ad karışıklığı hatasını YENİDEN gözden
    kaçırmasın."""
    anahtar = lisans.uret("Kamera Erisim Test Site", kamera_limiti=10, gun=30)
    r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=admin_header)
    assert r.status_code == 200, r.text
    ana_ad = "Ana Nizamiye Kamerası"
    lojman_ad = "Lojman Nizamiye Kamerası"
    r1 = client.post("/kameralar", json={
        "ad": ana_ad, "rtsp_url": "rtsp://127.0.0.1/ana-nizamiye", "yon": "giris",
    }, headers=admin_header)
    assert r1.status_code == 200, r1.text
    r2 = client.post("/kameralar", json={
        "ad": lojman_ad, "rtsp_url": "rtsp://127.0.0.1/lojman-nizamiye", "yon": "giris",
    }, headers=admin_header)
    assert r2.status_code == 200, r2.text
    assert r1.json()["id"] != ana_ad and r2.json()["id"] != lojman_ad, (
        "id, UUID olduğu için 'ad' ile ASLA aynı olmamalı -- aksi halde bu fixture "
        "id/ad karışıklığı hatasını maskeler"
    )
    return {
        "ana": r1.json()["id"], "ana_ad": ana_ad,
        "lojman": r2.json()["id"], "lojman_ad": lojman_ad,
    }


def _kullanici_id_bul(client, yetkili_header, kullanici_adi: str) -> int:
    r = client.get("/kullanicilar", headers=yetkili_header)
    return next(k["id"] for k in r.json() if k["kullanici_adi"] == kullanici_adi)


def test_kullanici_ekle_gecersiz_kamera_id_ile_reddedilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "kamera-kisitli-gecersiz", "parola": "GucluParola123!", "rol": "güvenlik",
        "kamera_erisim_listesi": ["olmayan-kamera-id"],
    }, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_kullanici_ekle_kamera_kisitlamasiyla_olusturulur(client, yetkili_header, kamera_erisim_test_kameralari):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "bulent-lojman", "parola": "GucluParola123!", "rol": "güvenlik",
        "kamera_erisim_listesi": [kamera_erisim_test_kameralari["lojman"]],
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["kamera_erisim_listesi"] == [kamera_erisim_test_kameralari["lojman"]]


def test_kullanici_ekle_kisitlamasiz_kamera_erisim_listesi_null_doner(client, yetkili_header):
    """Geriye dönük uyumluluk: `kamera_erisim_listesi` hiç gönderilmezse
    hesap kısıtlamasız (tüm kameraları görebilir) kalmalı -- mevcut tüm
    hesaplar bu haldeydi, bu özellik onları ETKİLEMEMELİ."""
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "kisitlamasiz-hesap", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["kamera_erisim_listesi"] is None


def test_kamera_kisitli_hesap_kameralar_listesinde_sadece_izinliyi_gorur(client, yetkili_header, kamera_erisim_test_kameralari):
    hedef = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "lojman-izleyici-1", "izleyici")
    kid = _kullanici_id_bul(client, yetkili_header, "lojman-izleyici-1")
    r = client.put(f"/kullanicilar/{kid}", json={
        "kamera_erisim_listesi": [kamera_erisim_test_kameralari["lojman"]],
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.get("/kameralar", headers=hedef)
    assert r2.status_code == 200, r2.text
    assert [k["id"] for k in r2.json()] == [kamera_erisim_test_kameralari["lojman"]]


def test_kamera_kisitli_hesap_izinsiz_kameranin_goruntusunu_alamaz(client, yetkili_header, kamera_erisim_test_kameralari):
    hedef = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "lojman-izleyici-2", "izleyici")
    kid = _kullanici_id_bul(client, yetkili_header, "lojman-izleyici-2")
    client.put(f"/kullanicilar/{kid}", json={
        "kamera_erisim_listesi": [kamera_erisim_test_kameralari["lojman"]],
    }, headers=yetkili_header)

    r = client.get(f"/kameralar/{kamera_erisim_test_kameralari['ana']}/goruntu", headers=hedef)
    assert r.status_code == 403, r.text
    r2 = client.get(f"/kameralar/{kamera_erisim_test_kameralari['ana']}/son-plaka", headers=hedef)
    assert r2.status_code == 403, r2.text
    # İZİNLİ kameraya erişim REDDEDİLMEMELİ -- gerçek bir RTSP bağlantısı
    # olmadığı için "son-plaka" boş liste döner, önemli olan 403 OLMAMASI.
    r3 = client.get(f"/kameralar/{kamera_erisim_test_kameralari['lojman']}/son-plaka", headers=hedef)
    assert r3.status_code == 200, r3.text


def test_kamera_kisitli_hesap_kayitlar_listesinde_sadece_izinli_kameradan_gelenleri_gorur(client, yetkili_header, kamera_erisim_test_kameralari):
    """KÖK NEDEN DÜZELTMESİ (2026-09-21, gerçek üretim verisiyle bulunan hata
    -- "Lojman A Vardiyası" hesabı hiçbir geçiş göremiyordu): gerçek geçiş
    kayıtları `Kayit.kamera_id` alanına kameranın "id"si DEĞİL "ad"ıyla
    damgalanır (bkz. main.py::_pipeline_baslat) -- bu yüzden burada da
    kayıtlar `..._ad` değerleriyle oluşturulur (gerçek pipeline'ı simüle
    eder), ama kısıtlama (kamera_erisim_listesi) YİNE "id" ile ayarlanır
    (panelin/API'nin beklediği biçim budur) -- bkz. main.py::
    _kullanicinin_izinli_kamera_adlari'nın bu ikisini nasıl eşleştirdiği."""
    ana_ad = kamera_erisim_test_kameralari["ana_ad"]
    lojman_ad = kamera_erisim_test_kameralari["lojman_ad"]
    lojman_id = kamera_erisim_test_kameralari["lojman"]
    r1 = client.post("/kayitlar", json={"plaka_no": "34 KAM 01", "kamera_id": ana_ad, "yon": "giris"}, headers=yetkili_header)
    assert r1.status_code == 200, r1.text
    r2 = client.post("/kayitlar", json={"plaka_no": "34 KAM 02", "kamera_id": lojman_ad, "yon": "giris"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text

    hedef = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "lojman-izleyici-3", "izleyici")
    kid = _kullanici_id_bul(client, yetkili_header, "lojman-izleyici-3")
    client.put(f"/kullanicilar/{kid}", json={"kamera_erisim_listesi": [lojman_id]}, headers=yetkili_header)

    r3 = client.get("/kayitlar", params={"plaka": "34 KAM"}, headers=hedef)
    assert r3.status_code == 200, r3.text
    plakalar = {k["plaka_no"] for k in r3.json()}
    assert "34 KAM 02" in plakalar, (
        "kısıtlama id bazlı saklansa da, id'nin cameras.json üzerinden karşılık geldiği "
        "'ad' değeriyle damgalanmış kayıt GÖRÜNMELİ (bkz. _kullanicinin_izinli_kamera_adlari)"
    )
    assert "34 KAM 01" not in plakalar


def test_plaka_analizi_kamera_kisitlamasindan_muaftir(client, yetkili_header, kamera_erisim_test_kameralari):
    """Kullanıcı talebi (2026-09-21): bir vardiya/nokta, BAŞKA bir
    vardiyanın/noktanın kamerasından geçen belirli bir aracı "Plaka Analizi"
    ile TESPİT edebilmeli ("A Vardiyasının nöbet saatinde giriş yapan bir
    aracı, B vardiyası geldiğinde tespit edebilmesi gerekiyor") -- bkz.
    main.py::plaka_analiz'in güncellenen docstring'i. Bu test hem KAMERA hem
    de VARDİYA PENCERESİ kısıtlamasının BİRLİKTE muaf tutulduğunu doğrular:
    kayıt, hedef güvenlik hesabının vardiyası başlamadan ÖNCE ve izinsiz bir
    kameradan oluşturuluyor."""
    ana_id = kamera_erisim_test_kameralari["ana"]
    r1 = client.post("/kayitlar", json={"plaka_no": "34 MUAF 01", "kamera_id": ana_id, "yon": "giris"}, headers=yetkili_header)
    assert r1.status_code == 200, r1.text

    # Giriş (bkz. _rol_ile_kullanici_olustur_ve_giris_yap -> /auth/giris),
    # güvenlik rolü için ŞİMDİ başlayan bir vardiya oturumu açar -- yukarıdaki
    # kayıt bundan ÖNCE oluşturulduğu için normal şartlarda vardiya
    # penceresinin de dışında kalırdı.
    hedef = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "lojman-guvenlik-4", "güvenlik")
    kid = _kullanici_id_bul(client, yetkili_header, "lojman-guvenlik-4")
    client.put(f"/kullanicilar/{kid}", json={
        "kamera_erisim_listesi": [kamera_erisim_test_kameralari["lojman"]],
    }, headers=yetkili_header)

    # Genel "Kayıtlar" listesinde göremez (hem kamera hem vardiya kısıtlaması) ...
    r2 = client.get("/kayitlar", params={"plaka": "34 MUAF"}, headers=hedef)
    assert r2.status_code == 200, r2.text
    assert not any(k["plaka_no"] == "34 MUAF 01" for k in r2.json())

    # ... ama "Plaka Analizi" ile TAM geçmişi görebilir.
    r3 = client.get("/kayitlar/analiz/34 MUAF 01", headers=hedef)
    assert r3.status_code == 200, r3.text
    assert r3.json()["toplam_gecis"] == 1


def test_kamera_erisimi_temizle_kisitlamayi_kaldirir(client, yetkili_header, kamera_erisim_test_kameralari):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "kisitlama-kaldirilacak", "parola": "GucluParola123!", "rol": "izleyici",
        "kamera_erisim_listesi": [kamera_erisim_test_kameralari["lojman"]],
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    assert r.json()["kamera_erisim_listesi"] == [kamera_erisim_test_kameralari["lojman"]]

    r2 = client.put(f"/kullanicilar/{kid}", json={"kamera_erisimi_temizle": True}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["kamera_erisim_listesi"] is None


def test_kamera_erisimi_id_ad_karisikligindan_etkilenmez(client, yetkili_header, kamera_erisim_test_kameralari):
    """KÖK NEDEN REGRESYON TESTİ (2026-09-21, gerçek üretim verisiyle
    bulunan hata): `_kullanicinin_izinli_kamera_adlari`'nin, id bazlı bir
    kısıtlamayı doğru "ad" değerlerine çevirdiğini DOĞRUDAN doğrular --
    `pts_main._kullanicinin_izinli_kameralari` (eski, id bazlı) ile
    KARIŞTIRILMAMASI gereken yeni fonksiyon. Ayrıca tekil kayıt görünürlüğü
    uç noktasının (`/disa-aktar/pdf/kayit/{id}`, bkz. main.py::
    _guvenlik_kayit_gorunur_mu) da AYNI ad-bazlı eşleştirmeyi kullandığını
    doğrular -- bu, `_guvenlik_kayit_filtresi_uygula`'dan AYRI bir kod
    yoludur, düzeltme unutulursa bağımsız olarak bozuk kalabilirdi."""
    import json as _json
    from backend.database import SessionLocal
    from backend import models as _models

    lojman_id = kamera_erisim_test_kameralari["lojman"]
    lojman_ad = kamera_erisim_test_kameralari["lojman_ad"]
    ana_ad = kamera_erisim_test_kameralari["ana_ad"]

    db = SessionLocal()
    try:
        kisitli = _models.Kullanici(
            kullanici_adi="birim-testi-kamera-kisitli-x", parola_hash="x", rol="izleyici",
            kamera_erisim_listesi=_json.dumps([lojman_id]),
        )
        # Fonksiyon sadece kullanici.kamera_erisim_listesi'ne bakıyor, DB'ye
        # eklemeye gerek yok -- ama import döngüsünü basit tutmak için
        # gerçek bir ORM nesnesi kullanılıyor.
        izinli_adlar = pts_main._kullanicinin_izinli_kamera_adlari(kisitli)
    finally:
        db.close()
    assert izinli_adlar == {lojman_ad}, (
        f"id bazlı kısıtlama ({lojman_id}) karşılık gelen 'ad' değerine ({lojman_ad}) "
        f"çevrilmeli, ham id'ye DEĞİL -- döndü: {izinli_adlar}"
    )

    r1 = client.post("/kayitlar", json={"plaka_no": "34 KAM 03", "kamera_id": lojman_ad, "yon": "giris"}, headers=yetkili_header)
    assert r1.status_code == 200, r1.text
    kayit_id_izinli = r1.json()["id"]
    r2 = client.post("/kayitlar", json={"plaka_no": "34 KAM 04", "kamera_id": ana_ad, "yon": "giris"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    kayit_id_izinsiz = r2.json()["id"]

    hedef = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "lojman-izleyici-kamera-x", "izleyici")
    kid = _kullanici_id_bul(client, yetkili_header, "lojman-izleyici-kamera-x")
    client.put(f"/kullanicilar/{kid}", json={"kamera_erisim_listesi": [lojman_id]}, headers=yetkili_header)

    assert client.get(f"/disa-aktar/pdf/kayit/{kayit_id_izinli}", headers=hedef).status_code == 200
    assert client.get(f"/disa-aktar/pdf/kayit/{kayit_id_izinsiz}", headers=hedef).status_code == 403


def test_kisi_silinince_bagli_sakin_hesabinin_kisi_id_temizlenir(client, yetkili_header):
    rk = client.post("/kisiler", json={
        "ad_soyad": "Silinecek Sakin Kişisi", "plaka_no": "34 SLN 02", "tip": "abone",
    }, headers=yetkili_header)
    kisi_id = rk.json()["id"]
    ru = client.post("/kullanicilar", json={
        "kullanici_adi": "sakin-yetim-olacak", "parola": "GucluParola123!", "rol": "sakin", "kisi_id": kisi_id,
    }, headers=yetkili_header)
    kullanici_id = ru.json()["id"]

    rs = client.delete(f"/kisiler/{kisi_id}", headers=yetkili_header)
    assert rs.status_code == 200, rs.text

    rl = client.get("/kullanicilar", headers=yetkili_header)
    hedef = next(k for k in rl.json() if k["id"] == kullanici_id)
    assert hedef["kisi_id"] is None


@pytest.mark.parametrize("yol", ["/kisiler", "/kayitlar", "/kameralar", "/kara-listesi", "/bariyer/ayarlar", "/siteler"])
def test_sakin_genel_amacli_uclara_erisemez_403_doner(client, sakin_header, yol):
    """KÖK NEDEN testi: _personel_girisi_gerekli eklenmeden önce bu uçlar
    yalnızca _giris_gerekli ile korunuyordu -- yani giriş yapmış HERHANGİ
    bir hesap (sakin dahil) tüm kişileri/kayıtları/kameraları görebilirdi."""
    r = client.get(yol, headers=sakin_header)
    assert r.status_code == 403, f"GET {yol}: sakin 403 almalıydı, {r.status_code} aldı ({r.text})"


def test_sakin_auth_me_cagirabilir(client, sakin_header):
    """Bu tek istisna: frontend'in doğru arayüze (öz-hizmet paneli) karar
    verebilmesi için sakin de /auth/me'yi çağırabilmeli."""
    r = client.get("/auth/me", headers=sakin_header)
    assert r.status_code == 200, r.text
    assert r.json()["rol"] == "sakin"


def test_sakin_olmayan_roller_sakin_uclarina_erisemez_403_doner(client, izleyici_header, operator_header, yetkili_header):
    for header in (izleyici_header, operator_header, yetkili_header):
        r = client.get("/sakin/profilim", headers=header)
        assert r.status_code == 403, r.text


def test_sakin_profilim_kendi_kisi_kaydini_doner(client, sakin_header, sakin_kisi_id):
    r = client.get("/sakin/profilim", headers=sakin_header)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == sakin_kisi_id
    assert r.json()["ad_soyad"] == "Sakin Test Kişi"
    assert r.json()["ek_plakalar"] == []


def test_sakin_arac_ekle_ve_sil(client, sakin_header):
    r = client.post("/sakin/arac-ekle", json={"plaka_no": "34 SKN 02", "aciklama": "ikinci aracım"}, headers=sakin_header)
    assert r.status_code == 200, r.text
    plaka_id = r.json()["id"]

    r2 = client.get("/sakin/profilim", headers=sakin_header)
    assert any(p["id"] == plaka_id for p in r2.json()["ek_plakalar"])

    r3 = client.delete(f"/sakin/arac/{plaka_id}", headers=sakin_header)
    assert r3.status_code == 200, r3.text

    r4 = client.get("/sakin/profilim", headers=sakin_header)
    assert not any(p["id"] == plaka_id for p in r4.json()["ek_plakalar"])


def test_sakin_baska_kisinin_plakasini_silemez_404_doner(client, sakin_header, yetkili_header):
    """IDOR regresyonu: bir sakin, kendi kisi_id'sine ait olmayan bir
    KisiPlaka id'sini tahmin ederek silemesin (bkz. main.py::sakin_arac_sil)."""
    rk = client.post("/kisiler", json={
        "ad_soyad": "Başka Sakin", "plaka_no": "34 BSK 03", "tip": "abone",
    }, headers=yetkili_header)
    baska_kisi_id = rk.json()["id"]
    rp = client.post(f"/kisiler/{baska_kisi_id}/plakalar", json={"plaka_no": "34 BSK 04"}, headers=yetkili_header)
    baska_plaka_id = rp.json()["id"]

    r = client.delete(f"/sakin/arac/{baska_plaka_id}", headers=sakin_header)
    assert r.status_code == 404, r.text


def test_sakin_gecmisim_yalnizca_kendi_kayitlarini_doner(client, sakin_header, operator_header, sakin_kisi_id):
    # Sakinin kendi kişisine bağlı bir kayıt oluştur.
    r1 = client.post("/kayitlar", json={"plaka_no": "34 SKN 01", "kamera_id": "TEST-SAKIN", "yon": "giris"}, headers=operator_header)
    assert r1.status_code == 200, r1.text
    assert r1.json()["kisi_id"] == sakin_kisi_id, "Test öncülü: plaka zaten sakin_kisi_id'ye eşleşmeliydi"

    # Başka bir plakaya ait, sakine bağlı OLMAYAN bir kayıt da oluştur.
    r2 = client.post("/kayitlar", json={"plaka_no": "34 BASKASI 05", "kamera_id": "TEST-SAKIN", "yon": "giris"}, headers=operator_header)
    assert r2.status_code == 200, r2.text

    r3 = client.get("/sakin/gecmisim", headers=sakin_header)
    assert r3.status_code == 200, r3.text
    plakalar = {k["plaka_no"] for k in r3.json()}
    assert "34 SKN 01" in plakalar
    assert "34 BASKASI 05" not in plakalar


def test_sakin_hesabi_yetim_kalinca_400_doner(client, yetkili_header):
    """_sakin_kisisini_al'ın 'hesap henüz bağlanmamış' savunmasını, normal
    API akışında bu duruma ULAŞILABİLECEK tek yoldan (bağlı Kişi silinince
    kisi_id NULL'lanır, bkz. test_kisi_silinince_bagli_sakin... ve
    main.py::kisi_sil) uçtan uca doğrular -- ayrı bir kişi/hesap kullanılır
    ki paylaşılan `sakin_header`/`sakin_kisi_id` fixture'ları başka testler
    için bozulmasın."""
    rk = client.post("/kisiler", json={
        "ad_soyad": "Yetim Kalacak Sakin", "plaka_no": "34 YTM 07", "tip": "abone",
    }, headers=yetkili_header)
    kisi_id = rk.json()["id"]
    ru = client.post("/kullanicilar", json={
        "kullanici_adi": "sakin-yetim-kalan", "parola": "GucluParola123!", "rol": "sakin", "kisi_id": kisi_id,
    }, headers=yetkili_header)
    assert ru.status_code == 200, ru.text
    r2 = client.post("/auth/giris", json={"kullanici_adi": "sakin-yetim-kalan", "parola": "GucluParola123!"})
    yetim_header = {"Authorization": f"Bearer {r2.json()['token']}"}

    rs = client.delete(f"/kisiler/{kisi_id}", headers=yetkili_header)
    assert rs.status_code == 200, rs.text

    r3 = client.get("/sakin/profilim", headers=yetim_header)
    assert r3.status_code == 400, r3.text


def test_ziyaretci_onayli_yetki_durumu_kayit_duzenlede_kabul_edilir(client, operator_header):
    """Yeni "Ziyaretçi Girişi" akışının (bkz. app.js::_ziyaretciGirisiKutusunuAyarla,
    ziyaretciBilgileriKaydet) dayandığı whitelist genişletmesi: kayit_duzenle
    artık yetki_durumu="ziyaretci_onayli" değerini kabul etmeli."""
    r = client.post("/kayitlar", json={"plaka_no": "34 ZYR 06", "kamera_id": "TEST-ZYR", "yon": "giris"}, headers=operator_header)
    kayit_id = r.json()["id"]
    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"yetki_durumu": "ziyaretci_onayli"}, headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["yetki_durumu"] == "ziyaretci_onayli"


# ------------------------------------------------------------------
# Otomatik kayıt güven eşiği filtresi (2026-09-17)
# ------------------------------------------------------------------
# Kök neden: kullanıcı, hatalı/yanlış okunan düşük güvenli OCR tespitlerinin
# panele/kayıtlara düşüp kayıtları şişirdiğini bildirdi ve yalnızca %97-%100
# güvenli tespitlerin kayda geçmesini, geri kalanının HİÇ kaydedilmemesini
# istedi (bkz. main.py::kayit_ekle_otomatik'teki gerçek-zamanlı filtre ve
# _VARSAYILAN_AYARLAR'daki "otomatik_kayit_min_guven_skoru" notu). Sabit bir
# değere güvenmek yerine testler her zaman GEÇERLİ ayarı (/sistem/ayarlar)
# okuyup ona göre eşik üstü/altı değerler üretir -- böylece modül içindeki
# başka bir testin ayarı değiştirmesi (şu an hiçbiri değiştirmiyor, ama
# ileride değiştirebilir) bu testleri kırılgan hale getirmez.

def _mevcut_otomatik_kayit_esigi(client, yetkili_header) -> float:
    r = client.get("/sistem/ayarlar", headers=yetkili_header)
    assert r.status_code == 200, r.text
    return float(r.json().get("otomatik_kayit_min_guven_skoru", 0.97))


def test_otomatik_kayit_esigi_varsayilan_097(client, yetkili_header):
    assert _mevcut_otomatik_kayit_esigi(client, yetkili_header) == pytest.approx(0.97)


def test_kayit_ekle_otomatik_dusuk_guven_kayda_dusurulmez(client, yetkili_header):
    esik = _mevcut_otomatik_kayit_esigi(client, yetkili_header)
    dusuk_guven = max(0.0, esik - 0.20)
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 DGV 01", "kamera_id": "TEST-DUSUK-GUVEN", "yon": "giris",
        "guven_skoru": dusuk_guven,
    })
    assert r.status_code == 200, r.text
    veri = r.json()
    assert veri["atlandi"] is True
    assert veri["sebep"] == "dusuk_guven_skoru"

    r2 = client.get("/kayitlar", params={"plaka": "34 DGV 01"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json() == [], "Düşük güvenli tespit hiç kayda düşmemeliydi"


def test_kayit_ekle_otomatik_esik_ve_uzeri_kayda_dusurulur(client, yetkili_header):
    esik = _mevcut_otomatik_kayit_esigi(client, yetkili_header)
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 YGV 02", "kamera_id": "TEST-YUKSEK-GUVEN", "yon": "giris",
        "guven_skoru": esik,  # eşiğe TAM eşit -- sınır dahil (>=) olmalı
    })
    assert r.status_code == 200, r.text
    veri = r.json()
    assert "atlandi" not in veri
    assert veri["plaka_no"] == "34 YGV 02"

    r2 = client.get("/kayitlar", params={"plaka": "34 YGV 02"}, headers=yetkili_header)
    assert len(r2.json()) == 1


# ------------------------------------------------------------------
# /kayitlar/otomatik — PTS_KAMERA_ANAHTARI başlık kontrolü
# (2026-09-21, GERÇEK ÜRETİMDE BULUNAN HATA: bkz. main.py::
# _kamera_anahtari_degeri'nin kök neden notu -- ortam değişkenine sona
# karışan görünmez bir satır sonu (\n), `requests` kütüphanesinin isteği
# HİÇ GÖNDERMEMESİNE yol açıyordu; yani gerçek kameraların doğruladığı HER
# plaka sessizce kayboluyordu. Bu testler hem normal başlık kontrolünü hem
# de .strip() ile bu sınıf hataya karşı bağışıklığı doğrular.)
# ------------------------------------------------------------------

def test_kayit_ekle_otomatik_kamera_anahtari_ayarliyken_basliksiz_401_doner(client, monkeypatch):
    monkeypatch.setenv("PTS_KAMERA_ANAHTARI", "gizli-kamera-anahtari")
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 KAT 01", "kamera_id": "TEST-ANAHTAR-YOK", "yon": "giris",
    })
    assert r.status_code == 401, r.text


def test_kayit_ekle_otomatik_kamera_anahtari_dogru_basliktan_kabul_edilir(client, monkeypatch):
    monkeypatch.setenv("PTS_KAMERA_ANAHTARI", "gizli-kamera-anahtari")
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 KAT 02", "kamera_id": "TEST-ANAHTAR-DOGRU", "yon": "giris",
    }, headers={"X-PTS-Kamera-Anahtari": "gizli-kamera-anahtari"})
    assert r.status_code == 200, r.text


def test_kayit_ekle_otomatik_kamera_anahtarindaki_sondaki_satir_sonu_sessizce_temizlenir(client, monkeypatch):
    """Kök neden testi: ortam değişkeninin (sunucu tarafı) VEYA gönderilen
    başlığın (kamera/CCTV tarafı) sonunda bir \n/boşluk olması, gerçek bir
    kamera pipeline'ının doğruladığı plakanın sessizce reddedilmesine
    (ya da hiç gönderilememesine) yol açmamalı."""
    monkeypatch.setenv("PTS_KAMERA_ANAHTARI", "gizli-kamera-anahtari\n")
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 KAT 03", "kamera_id": "TEST-ANAHTAR-NEWLINE", "yon": "giris",
    }, headers={"X-PTS-Kamera-Anahtari": "gizli-kamera-anahtari"})
    assert r.status_code == 200, r.text


def test_kayit_ekle_otomatik_farkli_okuma_sayisi_kaydedilir_ve_dondurulur(client, yetkili_header):
    """2026-09-18: kamera pipeline'ının bu oturumda kaç FARKLI OCR metin
    varyantı gördüğü (bkz. camera_reader.py::PlakaOyBirikimi.kazanan) artık
    kayıtla birlikte gönderiliyor ve DB'ye kalıcı olarak yazılıyor -- panelin
    "6 kare, ama içlerinde çelişki vardı" durumunu "6 kare, tam oydaşma"
    durumundan ayırt edebilmesi için. Kamera pipeline'ından gelmeyen
    kayıtlarda (bu testte olmayan durum) None kalmalı; burada değeri
    doğrudan kontrol ediyoruz."""
    esik = _mevcut_otomatik_kayit_esigi(client, yetkili_header)
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "02 AFP 552", "kamera_id": "TEST-CELISKILI-OKUMA", "yon": "giris",
        "guven_skoru": esik, "dogrulama_kare_sayisi": 6, "farkli_okuma_sayisi": 2,
    })
    assert r.status_code == 200, r.text
    veri = r.json()
    assert veri["dogrulama_kare_sayisi"] == 6
    assert veri["farkli_okuma_sayisi"] == 2

    r2 = client.get("/kayitlar", params={"plaka": "02 AFP 552"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    kayitlar = r2.json()
    assert len(kayitlar) == 1
    assert kayitlar[0]["farkli_okuma_sayisi"] == 2


def test_kayit_ekle_manuel_farkli_okuma_sayisi_none_kalir(client, operator_header):
    """Manuel/elle eklenen kayıtlar (bkz. kayit_ekle_manuel) kamera
    pipeline'ından gelmediği için bu alan HİÇ gönderilmez -- None kalmalı,
    0 veya başka bir varsayılana sessizce düşmemeli."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 MNL 07", "kamera_id": "PANEL-MANUEL", "yon": "giris",
    }, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["farkli_okuma_sayisi"] is None


# ------------------------------------------------------------------
# Çapraz kamera kısa süreli tekrarı (2026-09-18)
# ------------------------------------------------------------------
# Kullanıcı bildirimi: giriş kamerası bir aracı kaydettikten sonra, araç
# geçişine devam ederken çıkış kamerasının da görüş açısına girebiliyor --
# bu TEK bir fiziksel geçiş olmasına rağmen ikinci kamera bunu AYRI (yanlış
# yönde) bir kayıt olarak düşürmemeli. Bkz. main.py::
# _capraz_kamera_kisa_sureli_tekrar_mi.

def test_capraz_kamera_kisa_surede_farkli_kameradan_ayni_plaka_atlanir(client, yetkili_header):
    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 CKT 01", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text
    assert "atlandi" not in r1.json()

    r2 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 CKT 01", "kamera_id": "CIKIS-KAM", "yon": "cikis", "guven_skoru": 0.99,
    })
    assert r2.status_code == 200, r2.text
    veri2 = r2.json()
    assert veri2["atlandi"] is True
    assert veri2["sebep"] == "capraz_kamera_kisa_sureli_tekrar"
    assert veri2["onceki_kamera_id"] == "GIRIS-KAM"

    r3 = client.get("/kayitlar", params={"plaka": "34 CKT 01"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert len(r3.json()) == 1, "Çapraz kamera tekrarı yine de İKİNCİ bir kayıt oluşturdu"


def test_capraz_kamera_ayni_kameradan_tekrar_engellenmez(client, yetkili_header):
    """Bu kontrol yalnızca FARKLI bir kamera_id için geçerlidir -- AYNI
    kameranın kendi tekrarını bastırmak camera_reader.py'nin (in-process,
    tekrar_gecikme_sn) işidir, backend bunu engellemez/engellememeli (aksi
    halde tek bir kameradan gelen MEŞRU art arda geçişler -- örn. giriş
    kamerasının kendisi -- de yanlışlıkla atlanırdı)."""
    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 CKT 02", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200 and "atlandi" not in r1.json()

    r2 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 CKT 02", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r2.status_code == 200, r2.text
    assert "atlandi" not in r2.json(), "Aynı kameradan gelen kayıt yanlışlıkla çapraz-kamera tekrarı sayıldı"

    r3 = client.get("/kayitlar", params={"plaka": "34 CKT 02"}, headers=yetkili_header)
    assert len(r3.json()) == 2


def test_capraz_kamera_pencere_disindaki_eski_kayit_engellemez(client, yetkili_header):
    """Önceki kayıt yapılandırılmış pencereden (varsayılan 180 sn) daha
    ESKİYSE, bu artık aynı fiziksel geçiş sayılamayacak kadar uzun bir süre
    demektir -- yeni kayıt normal şekilde oluşturulmalı."""
    from backend.database import engine
    from sqlalchemy import text as sqltext

    with engine.connect() as conn:
        conn.execute(sqltext(
            "INSERT INTO plaka_kayitlari (plaka_no, kamera_id, yon, yetki_durumu, tarih_saat, manuel_giris) "
            "VALUES ('34 CKT 03', 'GIRIS-KAM', 'giris', 'yetkisiz', datetime('now', '-10 minutes'), 0)"
        ))
        conn.commit()

    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 CKT 03", "kamera_id": "CIKIS-KAM", "yon": "cikis", "guven_skoru": 0.99,
    })
    assert r.status_code == 200, r.text
    assert "atlandi" not in r.json(), "10 dakika önceki kayıt yanlışlıkla hâlâ 'yakın zamanlı' sayıldı"

    r2 = client.get("/kayitlar", params={"plaka": "34 CKT 03"}, headers=yetkili_header)
    assert len(r2.json()) == 2


def test_capraz_kamera_penceresi_sifirlanirsa_ozellik_kapanir(client, yetkili_header):
    """capraz_kamera_tekrar_penceresi_sn 0'a çekilirse özellik tamamen
    devre dışı kalmalı -- kullanıcı bunu istemezse tamamen kapatabilmeli."""
    r0 = client.put("/sistem/ayarlar", json={"capraz_kamera_tekrar_penceresi_sn": 0}, headers=yetkili_header)
    assert r0.status_code == 200, r0.text
    try:
        r1 = client.post("/kayitlar/otomatik", data={
            "plaka_no": "34 CKT 04", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
        })
        assert r1.status_code == 200 and "atlandi" not in r1.json()

        r2 = client.post("/kayitlar/otomatik", data={
            "plaka_no": "34 CKT 04", "kamera_id": "CIKIS-KAM", "yon": "cikis", "guven_skoru": 0.99,
        })
        assert r2.status_code == 200, r2.text
        assert "atlandi" not in r2.json(), "Pencere 0 iken özellik yine de devrede kaldı"
    finally:
        client.put("/sistem/ayarlar", json={"capraz_kamera_tekrar_penceresi_sn": 180}, headers=yetkili_header)


def test_sistem_ayarlari_degisikligi_loglanir(client, caplog, yetkili_header):
    """2026-09-20: sistem ayarları (ör. şüpheli-alarm eşiği gibi güvenlik
    açısından anlamlı bir değer) değiştirildiğinde önceden hiçbir log satırı
    yazılmıyordu -- "bu ayar ne zaman, kim tarafından değiştirildi" sorusu
    cevapsızdı (bkz. main.py::sistem_ayarlarini_guncelle). Ayrıca aynı
    değerin tekrar gönderilmesinin (gerçek bir değişiklik olmadığı için)
    log spam'i yaratmadığını da doğruluyoruz."""
    onceki = client.get("/sistem/ayarlar", headers=yetkili_header).json()["supheli_esik"]
    try:
        with caplog.at_level("INFO", logger="pts"):
            r = client.put("/sistem/ayarlar", json={"supheli_esik": onceki + 5}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        assert f"supheli_esik: {onceki!r} -> {onceki + 5!r}" in caplog.text

        # 2026-09-20 (devam, kullanıcı talebi): log dosyasına EK olarak kalıcı
        # `denetim_kayitlari` tablosuna da yazılmalı.
        r_denetim = client.get("/denetim-kayitlari", params={"eylem": "sistem_ayarlari_guncelle"}, headers=yetkili_header)
        assert r_denetim.status_code == 200, r_denetim.text
        assert any(f"supheli_esik: {onceki!r} -> {onceki + 5!r}" in k["aciklama"] for k in r_denetim.json())

        caplog.clear()
        with caplog.at_level("INFO", logger="pts"):
            r2 = client.put("/sistem/ayarlar", json={"supheli_esik": onceki + 5}, headers=yetkili_header)
        assert r2.status_code == 200, r2.text
        assert "sistem_ayarlari_guncelle" not in caplog.text  # gerçek değişiklik yoksa log/denetim kaydı YOK
    finally:
        client.put("/sistem/ayarlar", json={"supheli_esik": onceki}, headers=yetkili_header)


# ------------------------------------------------------------------
# PUT /sistem/ayarlar değer doğrulama (2026-09-25, sistem taraması)
# ------------------------------------------------------------------
# Önceden bu uç nokta gönderilen değerin sadece ANAHTARININ geçerli olup
# olmadığına bakıyordu, değerin tipini/aralığını hiç doğrulamıyordu -- bkz.
# main.py::_AYAR_DOGRULAYICILAR'ın docstring'i. Bozuk bir "min_tanima_guveni"
# değeri, TÜM kameraların _pipeline_baslat içinde sürekli çökmesine yol
# açabiliyordu.

def test_sistem_ayarlari_metin_yerine_sayi_beklenen_alanda_400_doner(client, yetkili_header):
    r = client.put("/sistem/ayarlar", json={"min_tanima_guveni": "yüksek"}, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_sistem_ayarlari_0_1_araligi_disindaki_guven_skoru_400_doner(client, yetkili_header):
    r = client.put("/sistem/ayarlar", json={"min_tanima_guveni": 1.5}, headers=yetkili_header)
    assert r.status_code == 400, r.text
    r2 = client.put("/sistem/ayarlar", json={"otomatik_kayit_min_guven_skoru": -0.1}, headers=yetkili_header)
    assert r2.status_code == 400, r2.text


def test_sistem_ayarlari_negatif_supheli_esik_400_doner(client, yetkili_header):
    r = client.put("/sistem/ayarlar", json={"supheli_esik": -1}, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_sistem_ayarlari_bool_alana_sayi_gonderilirse_400_doner(client, yetkili_header):
    r = client.put("/sistem/ayarlar", json={"auto_bariyer_giris": 1}, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_sistem_ayarlari_panel_yenileme_sn_cok_dusuk_400_doner(client, yetkili_header):
    r = client.put("/sistem/ayarlar", json={"panel_yenileme_sn": 1}, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_sistem_ayarlari_gecerli_degerler_kabul_edilir_ve_kalici(client, yetkili_header):
    onceki = client.get("/sistem/ayarlar", headers=yetkili_header).json()
    try:
        r = client.put("/sistem/ayarlar", json={
            "min_tanima_guveni": 0.55, "supheli_esik": 7, "auto_bariyer_giris": True,
        }, headers=yetkili_header)
        assert r.status_code == 200, r.text
        assert r.json()["min_tanima_guveni"] == 0.55
        assert r.json()["supheli_esik"] == 7
        assert r.json()["auto_bariyer_giris"] is True
    finally:
        client.put("/sistem/ayarlar", json={
            "min_tanima_guveni": onceki["min_tanima_guveni"],
            "supheli_esik": onceki["supheli_esik"],
            "auto_bariyer_giris": onceki["auto_bariyer_giris"],
        }, headers=yetkili_header)


# ------------------------------------------------------------------
# LED panel (2026-09-25, sistem taraması) -- önceden hiç testi yoktu
# ------------------------------------------------------------------

def test_led_ayarlari_okunabilir_ve_guncellenebilir(client, operator_header):
    r = client.get("/led/ayarlar", headers=operator_header)
    assert r.status_code == 200, r.text
    assert "led_mod" in r.json()

    r2 = client.put("/led/ayarlar", json={"led_mod": "simulate"}, headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["led_mod"] == "simulate"


def test_led_test_mesaji_simulate_modda_basarili_doner(client, operator_header):
    r = client.put("/led/ayarlar", json={"led_mod": "simulate"}, headers=operator_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/led/test", params={"mesaj": "PTS TEST"}, headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["basarili"] is True


def test_led_test_izleyici_yetkisiz_403_doner(client, izleyici_header):
    r = client.post("/led/test", params={"mesaj": "PTS TEST"}, headers=izleyici_header)
    assert r.status_code == 403


def test_led_durum_son_gonderimleri_dondurur(client, operator_header):
    """DÜZELTME (2026-09-25): `LedMesaj` tablosu önceden yazma-yalnız
    (write-only) idi -- hiçbir uç nokta geri okumuyordu. Bu artık
    /led/durum ile mümkün."""
    r = client.post("/led/test", params={"mesaj": "PTS DURUM TESTİ"}, headers=operator_header)
    assert r.status_code == 200, r.text

    r2 = client.get("/led/durum", headers=operator_header)
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    # /led/durum EN FAZLA 20 mesaj döner. Önceki testlerin kayıt bildirimleri
    # arka plan iş parçacığında, ulaşılamayan panele gönderilirken geç bitip bu
    # testin mesajından SONRA tabloya yazılabilir (toplu koşuda
    # "YETKİSİZ ARAÇ: ..." en üstte görünüyordu) -- bu yüzden "en üstte" değil,
    # "son mesajlar arasında ve başarılı" doğrulanır.
    assert len(veri["son_mesajlar"]) <= 20
    bizim = [m for m in veri["son_mesajlar"] if m["mesaj"] == "PTS DURUM TESTİ"]
    assert bizim, "gönderilen test mesajı /led/durum'da görünmeli"
    assert bizim[0]["basarili"] is True


# ------------------------------------------------------------------
# Otomatik veritabanı yedekleme (2026-09-25, kullanıcı isteği)
# ------------------------------------------------------------------

def test_sqlite_yedek_al_wal_da_bekleyen_veriyi_kacirmaz(tmp_path):
    """DÜZELTME (2026-09-25): manuel /sistem/yedek ve otomatik yedekleme
    ORTAK olarak main.py::_sqlite_yedek_al'ı kullanır -- bu, sqlite3'ün
    kendi backup() API'siyle WAL modunda henüz checkpoint yapılmamış
    (yalnızca ".db-wal" dosyasında duran) veriyi de dahil eder. Önceki
    "ham dosya kopyala" yaklaşımı bunu sessizce kaçırabiliyordu."""
    import sqlite3
    from backend.main import _sqlite_yedek_al

    kaynak = str(tmp_path / "kaynak.db")
    hedef = str(tmp_path / "hedef.db")
    baglanti = sqlite3.connect(kaynak)
    baglanti.execute("PRAGMA journal_mode=WAL")
    baglanti.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    baglanti.execute("INSERT INTO t (v) VALUES ('checkpoint-oncesi')")
    baglanti.commit()
    baglanti.execute("INSERT INTO t (v) VALUES ('wal-da-bekleyen')")
    baglanti.commit()  # WAL modunda bu satır henüz ana .db dosyasına checkpoint yapılmamış olabilir

    _sqlite_yedek_al(kaynak, hedef)
    baglanti.close()

    kontrol = sqlite3.connect(hedef)
    satirlar = [r[0] for r in kontrol.execute("SELECT v FROM t ORDER BY id").fetchall()]
    kontrol.close()
    assert satirlar == ["checkpoint-oncesi", "wal-da-bekleyen"]


def test_sistem_ayarlari_otomatik_yedek_klasoru_bos_400_doner(client, yetkili_header):
    r = client.put("/sistem/ayarlar", json={"otomatik_yedek_klasoru": "   "}, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_sistem_ayarlari_otomatik_yedek_saklama_gun_negatif_400_doner(client, yetkili_header):
    r = client.put("/sistem/ayarlar", json={"otomatik_yedek_saklama_gun": -5}, headers=yetkili_header)
    assert r.status_code == 400, r.text


def test_otomatik_yedek_liste_yonetici_gorebilir(client, yetkili_header, tmp_path):
    """GET /sistem/yedek/otomatik-liste -- otomatik yedekleme arka planda
    sessizce çalıştığı için, bir yöneticinin bunun gerçekten dosya ürettiğini
    panelden görebilmesi gerekir."""
    onceki = client.get("/sistem/ayarlar", headers=yetkili_header).json()["otomatik_yedek_klasoru"]
    yeni_klasor = str(tmp_path / "yedekler_test")
    try:
        r = client.put("/sistem/ayarlar", json={"otomatik_yedek_klasoru": yeni_klasor}, headers=yetkili_header)
        assert r.status_code == 200, r.text

        import sqlite3
        from backend.main import _sqlite_yedek_al, OTOMATIK_YEDEK_DOSYA_ONEKI
        hedef_dosya = os.path.join(yeni_klasor, f"{OTOMATIK_YEDEK_DOSYA_ONEKI}20260101_000000.db")
        kaynak_db = str(tmp_path / "kaynak_liste.db")
        sqlite3.connect(kaynak_db).execute("CREATE TABLE t (id INTEGER)")
        _sqlite_yedek_al(kaynak_db, hedef_dosya)

        r2 = client.get("/sistem/yedek/otomatik-liste", headers=yetkili_header)
        assert r2.status_code == 200, r2.text
        veri = r2.json()
        assert veri["klasor"] == yeni_klasor
        assert any(y["dosya_adi"].startswith(OTOMATIK_YEDEK_DOSYA_ONEKI) for y in veri["yedekler"])
    finally:
        client.put("/sistem/ayarlar", json={"otomatik_yedek_klasoru": onceki}, headers=yetkili_header)


def test_otomatik_yedek_liste_operator_yetkisiz_403_doner(client, operator_header):
    r = client.get("/sistem/yedek/otomatik-liste", headers=operator_header)
    assert r.status_code == 403


# ------------------------------------------------------------------
# Yedek dosyasının GERÇEKTEN sağlam olduğunu doğrulama (2026-09-26,
# kullanıcı isteği: "yedek dosyasının gerçekten sağlam olduğunu otomatik
# doğrulama")
# ------------------------------------------------------------------
# Kök neden: `_sqlite_yedek_al` istisnasız bitse bile (disk doluyken/
# yazma sırasında kesintiye uğrarsa) sonuçtaki ".db" dosyası bozuk/eksik
# olabilir -- önceden bu hiç kontrol edilmiyordu, sorun ancak GERÇEK bir
# geri yükleme ihtiyacında (felaket anında) fark edilirdi.

@pytest.mark.parametrize("url, beklenen", [
    ("sqlite:////home/pts/veritabani/pts.db", "/home/pts/veritabani/pts.db"),  # Linux mutlak yol
    ("sqlite:///C:\\pts_sistemi\\veritabani\\pts.db", "C:\\pts_sistemi\\veritabani\\pts.db"),  # Windows
    ("sqlite:///C:/pts_sistemi/veritabani/pts.db", "C:/pts_sistemi/veritabani/pts.db"),
    ("sqlite:///veritabani/pts.db", "veritabani/pts.db"),  # göreli
])
def test_sqlite_dosya_yolu_linux_ve_windowsta_dogru(url, beklenen):
    """Önceden urlparse(...).path.lstrip("/") Linux'ta mutlak yolun baştaki
    "/"sını silip göreli yapıyordu (yedek indirme 404, otomatik yedek alınmıyordu)."""
    from backend.database import sqlite_dosya_yolu
    assert sqlite_dosya_yolu(url) == beklenen


def test_yedek_dogrulandiktan_sonra_yaninda_wal_shm_kalmaz(tmp_path):
    """Canlı veritabanı WAL modunda; backup() bu modu yedeğe de kopyalıyordu ve
    doğrulamanın salt okunur açılışı yanında silinemeyen -wal/-shm bırakıyordu."""
    import sqlite3
    from backend.main import _sqlite_yedek_al, _yedek_dosyasi_saglam_mi
    kaynak = tmp_path / "canli.db"
    con = sqlite3.connect(kaynak)
    con.execute("PRAGMA journal_mode=WAL")
    for tablo in ("plaka_kayitlari", "kullanicilar", "kisiler"):
        con.execute(f"CREATE TABLE {tablo} (id INTEGER)")
    con.commit()
    hedef = tmp_path / "yedekler" / "pts_otomatik_yedek_1.db"
    try:
        _sqlite_yedek_al(str(kaynak), str(hedef))
    finally:
        con.close()
    _yedek_dosyasi_saglam_mi(str(hedef))
    assert sorted(p.name for p in hedef.parent.iterdir()) == ["pts_otomatik_yedek_1.db"]


def test_eski_yedek_temizligi_yan_dosyalari_da_siler(tmp_path):
    from backend.main import _eski_otomatik_yedekleri_temizle
    eski_zaman = time.time() - 40 * 86400

    def dosya(ad, icerik=b"", eski=False):
        yol = tmp_path / ad
        yol.write_bytes(icerik)
        if eski:
            os.utime(yol, (eski_zaman, eski_zaman))

    # 40 günlük yedek: kendisi ve tüm yan dosyaları gider
    for ad in ("pts_otomatik_yedek_eski.db", "pts_otomatik_yedek_eski.db.verified",
               "pts_otomatik_yedek_eski.db-shm", "pts_otomatik_yedek_eski.db-wal"):
        dosya(ad, eski=True)
    # yeni yedek kalır, eski sürümden kalmış boş -wal/-shm'i temizlenir
    dosya("pts_otomatik_yedek_yeni.db"); dosya("pts_otomatik_yedek_yeni.db.verified")
    dosya("pts_otomatik_yedek_yeni.db-shm", b"x" * 10); dosya("pts_otomatik_yedek_yeni.db-wal")
    # yedeği çoktan silinmiş yetim yan dosyalar
    dosya("pts_otomatik_yedek_yetim.db-shm"); dosya("pts_otomatik_yedek_yetim.db-wal")
    # içi DOLU -wal: veri olabilir, dokunulmaz
    dosya("pts_otomatik_yedek_dolu.db"); dosya("pts_otomatik_yedek_dolu.db-wal", b"veri")
    dosya("pts_otomatik_yedek_dolu.db-shm")
    # yedek olmayan dosyalara dokunulmaz
    dosya("baska.db-wal")

    assert _eski_otomatik_yedekleri_temizle(str(tmp_path), 30) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "baska.db-wal",
        "pts_otomatik_yedek_dolu.db", "pts_otomatik_yedek_dolu.db-shm", "pts_otomatik_yedek_dolu.db-wal",
        "pts_otomatik_yedek_yeni.db", "pts_otomatik_yedek_yeni.db.verified",
    ]


def test_yedek_dosyasi_saglam_mi_gecerli_yedek_icin_true_doner(client, yetkili_header, tmp_path):
    """Gerçek (test) veritabanının kendisinden GERÇEK şemayla bir yedek
    alınırsa sağlam kabul edilmeli."""
    from backend.main import _sqlite_yedek_al, _yedek_dosyasi_saglam_mi, SQLALCHEMY_DATABASE_URL
    from backend.database import sqlite_dosya_yolu

    db_yolu = sqlite_dosya_yolu(SQLALCHEMY_DATABASE_URL)
    hedef = str(tmp_path / "gecerli_yedek.db")
    _sqlite_yedek_al(db_yolu, hedef)
    saglam, hata = _yedek_dosyasi_saglam_mi(hedef)
    assert saglam is True, hata
    assert hata is None


def test_yedek_dosyasi_saglam_mi_bozuk_dosya_icin_false_doner(tmp_path):
    from backend.main import _yedek_dosyasi_saglam_mi

    bozuk = tmp_path / "bozuk_yedek.db"
    bozuk.write_bytes(b"bu gecerli bir sqlite dosyasi degil, sadece rastgele bayt")
    saglam, hata = _yedek_dosyasi_saglam_mi(str(bozuk))
    assert saglam is False
    assert hata


def test_yedek_dosyasi_saglam_mi_bos_dosya_icin_false_doner(tmp_path):
    from backend.main import _yedek_dosyasi_saglam_mi

    bos = tmp_path / "bos_yedek.db"
    bos.write_bytes(b"")
    saglam, hata = _yedek_dosyasi_saglam_mi(str(bos))
    assert saglam is False
    assert "boş" in hata or "bulunamadı" in hata


def test_yedek_dosyasi_saglam_mi_beklenen_tablolar_eksikse_false_doner(tmp_path):
    """integrity_check GEÇEBİLİR ama dosya PTS şemasına hiç ait olmayabilir
    (ör. tamamen farklı/boş bir sqlite dosyası) -- bu da ayrı bir sessiz
    başarısızlık türü, ayrıca kontrol edilmeli."""
    import sqlite3
    from backend.main import _yedek_dosyasi_saglam_mi

    ilgisiz = tmp_path / "ilgisiz.db"
    con = sqlite3.connect(str(ilgisiz))
    con.execute("CREATE TABLE ilgisiz_tablo (id INTEGER)")
    con.commit()
    con.close()
    saglam, hata = _yedek_dosyasi_saglam_mi(str(ilgisiz))
    assert saglam is False
    assert "eksik" in hata.lower() or "tablo" in hata.lower()


def test_otomatik_yedek_dogrula_gecerli_yedegi_isaretler(client, yetkili_header, tmp_path):
    """POST /sistem/yedek/otomatik-liste/{dosya_adi}/dogrula -- geçerli bir
    yedek için `.verified` işaretçisi bırakır, liste uç noktası artık
    `saglam: true` göstermeli."""
    from backend.main import _sqlite_yedek_al, OTOMATIK_YEDEK_DOSYA_ONEKI, SQLALCHEMY_DATABASE_URL
    from backend.database import sqlite_dosya_yolu

    onceki = client.get("/sistem/ayarlar", headers=yetkili_header).json()["otomatik_yedek_klasoru"]
    yeni_klasor = str(tmp_path / "yedekler_dogrula_test")
    os.makedirs(yeni_klasor, exist_ok=True)
    try:
        r0 = client.put("/sistem/ayarlar", json={"otomatik_yedek_klasoru": yeni_klasor}, headers=yetkili_header)
        assert r0.status_code == 200, r0.text

        db_yolu = sqlite_dosya_yolu(SQLALCHEMY_DATABASE_URL)
        dosya_adi = f"{OTOMATIK_YEDEK_DOSYA_ONEKI}20260101_010101.db"
        _sqlite_yedek_al(db_yolu, os.path.join(yeni_klasor, dosya_adi))

        # Doğrulamadan ÖNCE liste "saglam: null" (henüz doğrulanmadı) dönmeli.
        liste_once = client.get("/sistem/yedek/otomatik-liste", headers=yetkili_header).json()
        kayit_once = next(y for y in liste_once["yedekler"] if y["dosya_adi"] == dosya_adi)
        assert kayit_once["saglam"] is None

        r = client.post(f"/sistem/yedek/otomatik-liste/{dosya_adi}/dogrula", headers=yetkili_header)
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["saglam"] is True
        assert v["hata"] is None
        assert v["dosya_adi"] == dosya_adi
        assert os.path.isfile(os.path.join(yeni_klasor, dosya_adi + ".verified"))

        liste_sonra = client.get("/sistem/yedek/otomatik-liste", headers=yetkili_header).json()
        kayit_sonra = next(y for y in liste_sonra["yedekler"] if y["dosya_adi"] == dosya_adi)
        assert kayit_sonra["saglam"] is True
    finally:
        client.put("/sistem/ayarlar", json={"otomatik_yedek_klasoru": onceki}, headers=yetkili_header)


def test_otomatik_yedek_dogrula_bozuk_yedegi_isaretler_ve_yeniden_adlandirir(client, yetkili_header, tmp_path):
    """Bozuk bir yedek dosyası doğrulanınca ".BOZUK.db" olarak yeniden
    adlandırılır (ki panelde/klasörde sağlammış gibi durup yanlışlıkla
    güvenilmesin) ve liste bunu `saglam: false` olarak göstermeli."""
    from backend.main import OTOMATIK_YEDEK_DOSYA_ONEKI

    onceki = client.get("/sistem/ayarlar", headers=yetkili_header).json()["otomatik_yedek_klasoru"]
    yeni_klasor = str(tmp_path / "yedekler_bozuk_test")
    os.makedirs(yeni_klasor, exist_ok=True)
    try:
        r0 = client.put("/sistem/ayarlar", json={"otomatik_yedek_klasoru": yeni_klasor}, headers=yetkili_header)
        assert r0.status_code == 200, r0.text

        dosya_adi = f"{OTOMATIK_YEDEK_DOSYA_ONEKI}20260101_020202.db"
        with open(os.path.join(yeni_klasor, dosya_adi), "wb") as f:
            f.write(b"gecersiz sqlite icerigi")

        r = client.post(f"/sistem/yedek/otomatik-liste/{dosya_adi}/dogrula", headers=yetkili_header)
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["saglam"] is False
        assert v["hata"]
        assert v["dosya_adi"] == dosya_adi.replace(".db", ".BOZUK.db")
        assert os.path.isfile(os.path.join(yeni_klasor, dosya_adi.replace(".db", ".BOZUK.db")))
        assert not os.path.isfile(os.path.join(yeni_klasor, dosya_adi))

        liste = client.get("/sistem/yedek/otomatik-liste", headers=yetkili_header).json()
        kayit = next(y for y in liste["yedekler"] if y["dosya_adi"] == dosya_adi.replace(".db", ".BOZUK.db"))
        assert kayit["saglam"] is False
    finally:
        client.put("/sistem/ayarlar", json={"otomatik_yedek_klasoru": onceki}, headers=yetkili_header)


def test_otomatik_yedek_dogrula_yol_gecisi_ve_bulunamadi(client, yetkili_header, operator_header):
    assert client.post("/sistem/yedek/otomatik-liste/..gizli.db/dogrula", headers=yetkili_header).status_code == 400
    assert client.post("/sistem/yedek/otomatik-liste/rastgele_dosya.db/dogrula", headers=yetkili_header).status_code == 400
    assert client.post("/sistem/yedek/otomatik-liste/pts_otomatik_yedek_hicyok.db/dogrula", headers=yetkili_header).status_code == 404
    assert client.post("/sistem/yedek/otomatik-liste/pts_otomatik_yedek_x.db/dogrula", headers=operator_header).status_code == 403


def test_sistem_yedek_indirme_bozuksa_engellenir(client, yetkili_header, monkeypatch):
    """Elle indirilen /sistem/yedek de artık aynı bütünlük kontrolünden
    geçiyor -- bozuksa indirme İPTAL edilir (kullanıcıya bozuk bir dosya
    sessizce verilmez) ve geçici dosya diskte bırakılmaz."""
    from backend.main import DISA_AKTAR_KLASORU

    monkeypatch.setattr(pts_main, "_yedek_dosyasi_saglam_mi", lambda yol: (False, "test: bilerek bozuk işaretlendi"))
    once = set(os.listdir(DISA_AKTAR_KLASORU)) if os.path.isdir(DISA_AKTAR_KLASORU) else set()
    r = client.get("/sistem/yedek", headers=yetkili_header)
    assert r.status_code == 500, r.text
    assert "bütünlük" in r.json()["detail"]
    sonra = set(os.listdir(DISA_AKTAR_KLASORU)) if os.path.isdir(DISA_AKTAR_KLASORU) else set()
    assert sonra == once, "Bütünlük kontrolünden geçemeyen geçici yedek dosyası diskte kalmamalı"


def test_otomatik_yedek_uret_ve_dogrula_bozuk_ciktiginda_alarm_ve_bildirim_uretir(
    client, yetkili_header, tmp_path, monkeypatch, eszamanli_bildirim
):
    """`_otomatik_yedek_uret_ve_dogrula` (otomatik yedekleme döngüsünün tek
    adımı) bozuk bir yedek ürettiğinde: (1) panelde görülebilir bir
    'yedek_bozuk' alarmı oluşturmalı, (2) artık genelleştirilmiş
    _bildirim_tetikle'yi de çağırmalı (bkz. Patch #111)."""
    from backend.database import SessionLocal
    from backend import models

    klasor = str(tmp_path / "yedekler_uret_test")
    os.makedirs(klasor, exist_ok=True)
    # Kaynak "veritabanı" olarak kasıtlı BOZUK bir dosya kullanılamaz (
    # _sqlite_yedek_al zaten sqlite3.connect ile açamaz, exception fırlatır,
    # ki bu farklı bir kod yoluna girer) -- bunun yerine gerçek
    # _yedek_dosyasi_saglam_mi'yi SAHTE başarısız dönecek şekilde
    # monkeypatch'liyoruz, tıpkı yukarıdaki indirme testinde olduğu gibi.
    monkeypatch.setattr(pts_main, "_yedek_dosyasi_saglam_mi", lambda yol: (False, "test: bilerek bozuk"))

    cagrilanlar = []
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync",
                        lambda tip, hedef, metot, veri: cagrilanlar.append(veri) or (True, None))
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, tetikleyici="yedek_bozuk")
    try:
        from backend.main import SQLALCHEMY_DATABASE_URL
        from backend.database import sqlite_dosya_yolu
        db_yolu = sqlite_dosya_yolu(SQLALCHEMY_DATABASE_URL)

        pts_main._otomatik_yedek_uret_ve_dogrula(db_yolu, klasor)

        db = SessionLocal()
        try:
            alarm = db.query(models.Alarm).filter(models.Alarm.alarm_tipi == "yedek_bozuk").order_by(
                models.Alarm.id.desc()
            ).first()
            assert alarm is not None, "yedek_bozuk alarmı oluşturulmadı"
        finally:
            db.close()

        assert any(v.get("alarm_tipi") == "yedek_bozuk" for v in cagrilanlar)

        # Üretilen dosya ".BOZUK.db" ile işaretlenmiş olmalı.
        bozuk_dosyalar = [ad for ad in os.listdir(klasor) if ad.endswith(".BOZUK.db")]
        assert len(bozuk_dosyalar) == 1
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


# ------------------------------------------------------------------
# Otomatik bariyer açma -- desteklenmeyen mod (gpio) sessiz kalmamalı
# (2026-09-25, sistem taraması)
# ------------------------------------------------------------------

def test_otomatik_bariyer_acma_gpio_modunda_sessiz_kalmaz_alarm_uretir(client, yetkili_header, caplog):
    """Önceden: auto_ac=True ve mod='gpio' olan bir bariyer için yetkili bir
    araç girişinde otomatik açma döngüsü (bkz. main.py'deki ilgili blok)
    HİÇBİR ŞEY yapmıyordu -- ne log, ne alarm. Artık en azından loglanıyor
    ve panelde görülebilir bir 'bariyer_hatasi' alarmı oluşturuluyor."""
    from backend.database import SessionLocal
    from backend import models

    db = SessionLocal()
    try:
        bariyer = models.BariyerAyarlari(ad="GPIO Test Bariyeri", mod="gpio", auto_ac=True, aktif=True)
        db.add(bariyer)
        db.commit()
        db.refresh(bariyer)
        bariyer_id = bariyer.id
    finally:
        db.close()

    try:
        r = client.post("/kisiler", json={
            "ad_soyad": "GPIO Test Abone", "plaka_no": "34 GPIO 01", "tip": "abone",
        }, headers=yetkili_header)
        assert r.status_code == 200, r.text

        with caplog.at_level("ERROR", logger="pts"):
            r2 = client.post("/kayitlar", json={"plaka_no": "34 GPIO 01", "kamera_id": "GPIO-TEST-KAM", "yon": "giris"},
                              headers=yetkili_header)
        assert r2.status_code == 200, r2.text
        assert r2.json()["yetki_durumu"] == "yetkili"
        assert "GPIO Test Bariyeri" in caplog.text and "GPIO" in caplog.text

        r3 = client.get("/alarmlar", params={"alarm_tipi": "bariyer_hatasi"}, headers=yetkili_header)
        assert r3.status_code == 200, r3.text
        assert any("GPIO Test Bariyeri" in a["mesaj"] for a in r3.json())
    finally:
        db = SessionLocal()
        try:
            db.query(models.BariyerAyarlari).filter(models.BariyerAyarlari.id == bariyer_id).delete()
            db.commit()
        finally:
            db.close()


# ------------------------------------------------------------------
# GET /denetim-kayitlari, GET /denetim-kayitlari/eylem-listesi (2026-09-20)
# ------------------------------------------------------------------
# Kullanıcı talebi: "kalıcı bir veritabanı tablosu + panelde ayrı bir Denetim
# Kayıtları ekranı olan tam bir audit-trail sistemi kurabilirim -- bunu
# yapabilirsin". Yukarıdaki *_loglanir testleri her bir çağrı noktasının
# (kullanici_guncelle/sil, kamera_sil, lisans_aktive_et, sistem_ayarlarini_
# guncelle) doğru şekilde kayıt oluşturduğunu doğruluyor; buradaki testler
# uç noktanın kendisinin (RBAC, filtreleme) doğru çalıştığını doğruluyor.

def test_denetim_kayitlari_girissiz_401_doner(client):
    r = client.get("/denetim-kayitlari")
    assert r.status_code == 401, r.text


def test_denetim_kayitlari_yalniz_yonetici_gorebilir(client, izleyici_header, operator_header, yetkili_header):
    """RBAC: hesap yönetimiyle ilgili hassas bilgi taşıdığı için (bkz.
    endpoint docstring'i) operatöre bile KAPALI olmalı -- yalnızca yönetici."""
    assert client.get("/denetim-kayitlari", headers=izleyici_header).status_code == 403
    assert client.get("/denetim-kayitlari", headers=operator_header).status_code == 403
    assert client.get("/denetim-kayitlari", headers=yetkili_header).status_code == 200


def test_kullanici_olusturma_da_denetim_kaydi_birakir(client, yetkili_header):
    """kullanici_ekle önceden de logluyordu (bkz. patch #50) ama YENİ
    denetim tablosuna da yazdığını doğrula (bkz. main.py::kullanici_ekle)."""
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "denetim-olusturma-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    r2 = client.get("/denetim-kayitlari", params={"eylem": "kullanici_olustur"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert any("denetim-olusturma-testi" in k["aciklama"] for k in r2.json())


def test_denetim_kayitlari_kullanici_adina_gore_filtreler(client, yetkili_header):
    """`kullanici_adi` filtresi İŞLEMİ YAPAN kullanıcıya göre çalışır (denetim
    kaydının "kim yaptı" sütunu) -- işlemin HEDEFİ olan hesaba göre değil. Bu
    yüzden iki ayrı yönetici hesabı iki ayrı hedef kullanıcı oluşturur."""
    yonetici_a = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "filtre-yapan-a", "yonetici")
    client.post("/kullanicilar", json={
        "kullanici_adi": "filtre-hedef-a", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yonetici_a)
    client.post("/kullanicilar", json={
        "kullanici_adi": "filtre-hedef-b", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    r = client.get("/denetim-kayitlari", params={"kullanici_adi": "filtre-yapan-a"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    aciklamalar = [k["aciklama"] for k in r.json()]
    assert any("filtre-hedef-a" in a for a in aciklamalar)
    assert not any("filtre-hedef-b" in a for a in aciklamalar)


def test_denetim_kayitlari_negatif_limit_422_doner(client, yetkili_header):
    r = client.get("/denetim-kayitlari", params={"limit": -1}, headers=yetkili_header)
    assert r.status_code == 422, r.text


def test_denetim_eylem_listesi_sonuc_doner(client, yetkili_header):
    client.post("/kullanicilar", json={
        "kullanici_adi": "eylem-listesi-testi", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    r = client.get("/denetim-kayitlari/eylem-listesi", headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert "kullanici_olustur" in r.json()["eylemler"]


def test_denetim_eylem_listesi_operatore_kapali(client, operator_header):
    r = client.get("/denetim-kayitlari/eylem-listesi", headers=operator_header)
    assert r.status_code == 403, r.text


def test_capraz_kamera_manuel_kayitlari_hic_etkilemez(client, operator_header):
    """Görevlinin bilinçli olarak elle girdiği bir kayıt (kayit_ekle_manuel),
    çok yakın zamanda farklı bir kameradan aynı plaka otomatik kaydedilmiş
    olsa bile ASLA sessizce atlanmamalı -- operatör iradesi her zaman
    geçerli olmalı."""
    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 CKT 05", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200 and "atlandi" not in r1.json()

    r2 = client.post("/kayitlar", json={
        "plaka_no": "34 CKT 05", "kamera_id": "CIKIS-KAM", "yon": "cikis",
    }, headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["plaka_no"] == "34 CKT 05"
    assert r2.json()["manuel_giris"] is True


def test_kayit_ekle_otomatik_guven_skoru_gonderilmezse_filtrelenmez(client, yetkili_header):
    """Harici/eski entegrasyonlar güven skoru göndermeyebilir -- bu durumda
    filtre hiç uygulanmaz (geriye dönük uyumluluk), kayıt normal şekilde
    oluşur."""
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GYK 03", "kamera_id": "TEST-GUVENSIZ", "yon": "giris",
    })
    assert r.status_code == 200, r.text
    assert "atlandi" not in r.json()
    r2 = client.get("/kayitlar", params={"plaka": "34 GYK 03"}, headers=yetkili_header)
    assert len(r2.json()) == 1


def test_kayit_ekle_manuel_dusuk_guven_filtreden_etkilenmez(client, operator_header, yetkili_header):
    """Elle girilen (manuel_giris=True) kayıtlar, personelin bilinçli girişi
    olduğu için güven eşiği filtresinden HİÇ etkilenmemeli."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 MNL 04", "kamera_id": "TEST-MANUEL", "yon": "giris", "guven_skoru": 0.1,
    }, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["plaka_no"] == "34 MNL 04"
    r2 = client.get("/kayitlar", params={"plaka": "34 MNL 04"}, headers=yetkili_header)
    assert len(r2.json()) == 1


# ------------------------------------------------------------------
# Otomatik kayıt güven eşiği filtresi — "bilinen araç" istisnası (2026-09-17, devam)
# ------------------------------------------------------------------
# Kök neden (kullanıcı bildirimi): kullanıcının kendi aracı girişte %96.6
# güvenle okundu ama genel eşik (varsayılan %97) altında kaldığı için o geçiş
# HİÇ KAYDEDİLMEDİ; aynı araç çıkışta (daha yüksek güvenle) kaydedildiği için
# giriş/çıkış kayıtları tutarsız hale geldi. Genel eşik, sistemde HİÇ KAYITLI
# OLMAYAN (yanlış okunmuş) plakaların kayıtları şişirmesini önlemek içindir;
# sahada zaten kayıtlı bir plakayla TAM/çok yakın eşleşen düşük güvenli bir
# tespit için artık daha düşük, ikinci bir "bilinen araç" eşiği uygulanıyor
# (bkz. main.py::_bilinen_plakaya_yakin_mi).

def _mevcut_otomatik_kayit_esigi_bilinen_arac(client, yetkili_header) -> float:
    r = client.get("/sistem/ayarlar", headers=yetkili_header)
    assert r.status_code == 200, r.text
    return float(r.json().get("otomatik_kayit_min_guven_skoru_bilinen_arac", 0.80))


def test_otomatik_kayit_bilinen_arac_esigi_varsayilan_080(client, yetkili_header):
    assert _mevcut_otomatik_kayit_esigi_bilinen_arac(client, yetkili_header) == pytest.approx(0.80)


def test_kayit_ekle_otomatik_bilinen_arac_dusuk_guvenle_de_kaydedilir(client, yetkili_header):
    """Genel eşiğin altında ama bilinen-araç eşiğinin üzerinde, sistemde
    kayıtlı bir plakayla TAM eşleşen bir tespit -- artık atlanmıyor, aynen
    kullanıcının bildirdiği canlı senaryodaki gibi."""
    r = client.post("/kisiler", json={
        "ad_soyad": "Bilinen Arac Testi", "plaka_no": "39 BG 262", "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    genel_esik = _mevcut_otomatik_kayit_esigi(client, yetkili_header)
    bilinen_esik = _mevcut_otomatik_kayit_esigi_bilinen_arac(client, yetkili_header)
    assert bilinen_esik < genel_esik, "Test, bilinen-araç eşiğinin genel eşikten düşük olduğunu varsayıyor"
    guven = (genel_esik + bilinen_esik) / 2

    r2 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "39 BG 262", "kamera_id": "TEST-BILINEN-ARAC", "yon": "giris",
        "guven_skoru": guven,
    })
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    assert "atlandi" not in veri, "Bilinen araç olduğu halde tespit yanlışlıkla atlandı"
    assert veri["plaka_no"] == "39 BG 262"

    r3 = client.get("/kayitlar", params={"plaka": "39 BG 262"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert len(r3.json()) == 1, "Bilinen araç, genel eşiğin altında kalsa bile kaydedilmeliydi"


def test_kayit_ekle_otomatik_bilinmeyen_arac_dusuk_guvenle_yine_atlanir(client, yetkili_header):
    """Bilinen-araç istisnası yalnızca SİSTEMDE KAYITLI bir plakayla eşleşen
    tespitler için geçerli -- alakasız/bilinmeyen bir plaka için genel eşik
    hâlâ olduğu gibi uygulanmalı, aksi halde istisna filtreyi anlamsız
    kılardı."""
    genel_esik = _mevcut_otomatik_kayit_esigi(client, yetkili_header)
    bilinen_esik = _mevcut_otomatik_kayit_esigi_bilinen_arac(client, yetkili_header)
    guven = (genel_esik + bilinen_esik) / 2

    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "06 XYZ 999", "kamera_id": "TEST-BILINMEYEN-ARAC", "yon": "giris",
        "guven_skoru": guven,
    })
    assert r.status_code == 200, r.text
    veri = r.json()
    assert veri["atlandi"] is True
    assert veri["sebep"] == "dusuk_guven_skoru"


def test_kayit_ekle_otomatik_bilinen_arac_esiginin_de_altinda_atlanir(client, yetkili_header):
    """Bilinen araç istisnası bir güvenlik tabanını atlamaz -- bilinen-araç
    eşiğinin de altındaki (çok düşük güvenli, muhtemelen gerçekten hatalı)
    bir tespit, plaka bilinen bir araca eşleşse bile yine atlanmalı."""
    r = client.post("/kisiler", json={
        "ad_soyad": "Cok Dusuk Guven Testi", "plaka_no": "34 CDG 555", "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    bilinen_esik = _mevcut_otomatik_kayit_esigi_bilinen_arac(client, yetkili_header)
    cok_dusuk = max(0.0, bilinen_esik - 0.30)

    r2 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 CDG 555", "kamera_id": "TEST-COK-DUSUK-BILINEN", "yon": "giris",
        "guven_skoru": cok_dusuk,
    })
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    assert veri["atlandi"] is True
    assert veri["sebep"] == "dusuk_guven_skoru"


def test_dusuk_guven_kayitlarini_temizle_yalnizca_otomatik_ve_dusuk_olanlari_siler(client, yetkili_header):
    """Geriye dönük temizlik uç noktası (bkz. main.py::dusuk_guven_kayitlarini_temizle):
    yalnızca guven_skoru dolu VE eşiğin altında VE manuel_giris=False olan
    kayıtları hedef almalı; yüksek güvenli ve elle girilmiş kayıtlara
    dokunmamalı."""
    from backend.database import SessionLocal
    from backend import models

    dusuk_dosya = _test_goruntu_dosyasi_olustur(client, "test-dusuk-guven.jpg")
    yuksek_dosya = _test_goruntu_dosyasi_olustur(client, "test-yuksek-guven.jpg")

    db = SessionLocal()
    try:
        dusuk = models.Kayit(
            plaka_no="34 TMZ 05", kamera_id="TEST-TEMIZLE", guven_skoru=0.3,
            goruntu_yolu=dusuk_dosya, manuel_giris=False,
        )
        yuksek = models.Kayit(
            plaka_no="34 TMZ 06", kamera_id="TEST-TEMIZLE", guven_skoru=0.99,
            goruntu_yolu=yuksek_dosya, manuel_giris=False,
        )
        manuel_dusuk = models.Kayit(
            plaka_no="34 TMZ 07", kamera_id="TEST-TEMIZLE", guven_skoru=0.1,
            manuel_giris=True,  # elle girilmiş -- ASLA silinmemeli
        )
        db.add_all([dusuk, yuksek, manuel_dusuk])
        db.commit()
        dusuk_id, yuksek_id, manuel_id = dusuk.id, yuksek.id, manuel_dusuk.id
    finally:
        db.close()

    try:
        r = client.post("/sistem/dusuk-guven-temizle", params={"esik": 0.97}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        veri = r.json()
        assert veri["silinen_kayit"] >= 1
        assert veri["silinen_goruntu"] >= 1

        db2 = SessionLocal()
        try:
            assert db2.query(models.Kayit).filter(models.Kayit.id == dusuk_id).first() is None
            assert db2.query(models.Kayit).filter(models.Kayit.id == yuksek_id).first() is not None
            assert db2.query(models.Kayit).filter(models.Kayit.id == manuel_id).first() is not None
        finally:
            db2.close()
        assert not os.path.isfile(dusuk_dosya)
        assert os.path.isfile(yuksek_dosya)
    finally:
        for yol in (dusuk_dosya, yuksek_dosya):
            try:
                os.remove(yol)
            except OSError:
                pass
        db3 = SessionLocal()
        try:
            db3.query(models.Kayit).filter(
                models.Kayit.plaka_no.in_(["34 TMZ 05", "34 TMZ 06", "34 TMZ 07"])
            ).delete(synchronize_session=False)
            db3.commit()
        finally:
            db3.close()


def test_dusuk_guven_temizle_operator_yetkisiz_403_doner(client, operator_header):
    """Bu toplu/kalıcı silme işlemi kayit_sil ile aynı sıkı kısıtlamayı
    taşır: yalnızca yönetici çalıştırabilir (operatör dahi değil)."""
    r = client.post("/sistem/dusuk-guven-temizle", headers=operator_header)
    assert r.status_code == 403, r.text


def test_dusuk_guven_temizle_izleyici_yetkisiz_403_doner(client, izleyici_header):
    r = client.post("/sistem/dusuk-guven-temizle", headers=izleyici_header)
    assert r.status_code == 403, r.text


# ------------------------------------------------------------------
# Dışa aktarma (Excel/PDF) uç noktaları -- kimlik doğrulama (2026-09-18)
# ------------------------------------------------------------------
# GÜVENLİK KÖK NEDEN DÜZELTMESİ: bu uç noktaların DÖRDÜ de (artı yeni eklenen
# toplu içe aktarma şablonu) önceden HİÇBİR kimlik doğrulama gerektirmiyordu
# -- frontend bunları `window.open()` ile açtığı için Authorization başlığı
# taşıyamıyordu, bu yüzden hiç eklenmemişti. Sonuç: KVKK kapsamındaki plaka/
# ad-soyad/daire/görsel gibi kişisel verileri girişsiz HERHANGİ bir istemciye
# açık ediyordu. Artık `_giris_gerekli` hem Authorization başlığını hem de
# (SADECE başlık yoksa, geriye dönük uyumluluk için değil -- window.open()
# yolunun TEK çalışma biçimi olarak) bir `?token=` sorgu parametresini kabul
# ediyor (bkz. frontend/app.js::indirmeUrlOlustur). Aşağıdaki testler hem
# tokensiz isteğin reddedildiğini hem de her iki yolun (başlık VE sorgu
# parametresi) çalıştığını doğrular.

_DISA_AKTAR_SABIT_YOLLAR = [
    "/disa-aktar/excel/kayitlar",
    "/disa-aktar/pdf/kayitlar",
    "/disa-aktar/excel/kisiler",
    "/kisiler/toplu-import/sablon",
]


def test_disa_aktar_uc_noktalari_tokensiz_401_doner(client):
    for yol in _DISA_AKTAR_SABIT_YOLLAR:
        r = client.get(yol)
        assert r.status_code == 401, f"GET {yol}: token/başlık olmadan 401 beklenirdi, {r.status_code} alındı ({r.text})"


def test_disa_aktar_uc_noktalari_authorization_basligiyla_calisir(client, yetkili_header):
    for yol in _DISA_AKTAR_SABIT_YOLLAR:
        r = client.get(yol, headers=yetkili_header)
        assert r.status_code == 200, f"GET {yol}: Authorization başlığıyla 200 beklenirdi ({r.text})"


def test_disa_aktar_kayitlar_offset_query_nesnesi_olarak_sizmaz(client, yetkili_header):
    """KÖK NEDEN (2026-09-21, kullanıcının paylaştığı GERÇEK hata iziyle
    bulundu): `kayitlari_excel_indir`/`kayitlari_pdf_indir`,
    `kayitlari_listele()`'yi FastAPI'nin DI mekanizması ÜZERİNDEN DEĞİL
    doğrudan bir Python fonksiyonu olarak çağırıyor (bkz. her ikisindeki
    "kullanici AÇIKÇA geçirilmeli" notu) -- ama `offset` parametresi
    AÇIKÇA geçirilmiyordu. `kayitlari_listele`'nin imzasındaki
    `offset: int = Query(0, ge=0)` yalnızca FastAPI'nin kendi routing
    katmanından çağrıldığında gerçek bir tam sayıya çözülür; düz bir
    Python çağrısında `offset`, FastAPI'nin `Query` sınıfının bir örneği
    olarak KALIR. Bu, `.offset(offset)` satırında SQLAlchemy içinde
    yakalanmamış bir `TypeError` fırlatıp HER Excel/PDF dışa aktarma
    isteğini (istek kendisi -- kimlik doğrulaması, veri, hepsi -- tamamen
    geçerli olsa bile) genel 500'e düşürüyordu. Bu test özellikle EN AZ
    bir kayıt varken bu iki uç noktayı çağırır (`.offset()`/`.limit()`
    HER çağrıda -- kayıt sayısından bağımsız olarak -- işletilir, bu
    yüzden aslında sıfır kayıtla da tetiklenirdi, ama gerçekçi bir veri
    kümesiyle test etmek daha az kırılgan)."""
    olusturulan = client.post("/kayitlar", json={
        "plaka_no": "34 DAO 001", "kamera_id": "TEST-DISA-AKTAR-OFFSET", "yon": "giris",
    }, headers=yetkili_header)
    assert olusturulan.status_code == 200, olusturulan.text

    for yol in ("/disa-aktar/excel/kayitlar", "/disa-aktar/pdf/kayitlar"):
        r = client.get(yol, headers=yetkili_header)
        assert r.status_code == 200, (
            f"GET {yol}: 200 beklenirdi ama {r.status_code} döndü -- `offset` parametresi "
            f"kayitlari_listele()'ye açıkça geçirilmiyor olabilir (bkz. kök neden notu), {r.text}"
        )


def test_disa_aktar_uc_noktalari_sorgu_token_ile_calisir(client, admin_token):
    """window.open() ile açılan indirme bağlantıları Authorization başlığı
    TAŞIYAMAZ -- bu yüzden frontend token'ı ?token= sorgu parametresi olarak
    ekliyor. Bu istekler HİÇ Authorization başlığı olmadan da çalışmalı."""
    for yol in _DISA_AKTAR_SABIT_YOLLAR:
        r = client.get(yol, params={"token": admin_token})
        assert r.status_code == 200, f"GET {yol}: sorgu token ile 200 beklenirdi ({r.text})"


def test_disa_aktar_pdf_kayit_detay_tokensiz_401_ve_token_ile_calisir(client, yetkili_header, admin_token):
    """Tek kayıt detay PDF'i, yola gömülü bir id parametresi aldığı için
    yukarıdaki sabit yol listesine uymuyor -- ayrı test edilir."""
    olusturulan = client.post("/kayitlar", json={
        "plaka_no": "34 EXP 001", "kamera_id": "TEST-DISA-AKTAR", "yon": "giris",
    }, headers=yetkili_header)
    assert olusturulan.status_code == 200, olusturulan.text
    kayit_id = olusturulan.json()["id"]

    r = client.get(f"/disa-aktar/pdf/kayit/{kayit_id}")
    assert r.status_code == 401, r.text
    r2 = client.get(f"/disa-aktar/pdf/kayit/{kayit_id}", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    r3 = client.get(f"/disa-aktar/pdf/kayit/{kayit_id}", params={"token": admin_token})
    assert r3.status_code == 200, r3.text


def test_kisi_ice_aktarma_sablonu_gecerli_ve_dogru_basliklara_sahip_xlsx_doner(client, yetkili_header):
    """Şablon uç noktasının döndürdüğü dosya gerçekten açılabilir bir .xlsx
    olmalı ve toplu_kisi_import'un beklediği sütunlarla eşleşmeli (bkz.
    tests/test_excel_export.py -- burada aynı doğrulama, birim testinden
    farklı olarak GERÇEK HTTP uç noktası üzerinden yapılır)."""
    import io
    import openpyxl

    r = client.get("/kisiler/toplu-import/sablon", headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert "Kişiler" in wb.sheetnames
    assert "Açıklama" in wb.sheetnames
    basliklar_ham = [h.value for h in wb["Kişiler"][1]]
    basliklar = [str(b).strip().lower().replace(" ", "_") if b else "" for b in basliklar_ham]
    for zorunlu in ("ad_soyad", "plaka_no", "tip"):
        assert zorunlu in basliklar, f"'{zorunlu}' şablonda eksik -- içe aktarma her zaman başarısız olurdu"


# ------------------------------------------------------------------
# Kayıtlar dışa aktarma raporu -- Site/Daire/Araç Tipi zenginleştirmesi
# (2026-09-18, bkz. backend/main.py::_kayitlari_rapor_satirlari)
# ------------------------------------------------------------------
# Kullanıcının paylaştığı referans "GEÇİŞ RAPORU" biçimine yaklaştırma kararı
# (bkz. README'deki 2026-09-18 notu). Bu testler gerçek bir Site + Nokta +
# personel/abone Kişi + kara liste kaydı oluşturup, dışa aktarılan Excel'in
# Site/Daire/Araç Tipi sütunlarının belgelenen sınıflandırma kurallarıyla
# eşleştiğini UÇTAN UCA (gerçek HTTP + gerçek DB) doğrular.
#
# NOT: aşağıdaki plakalar kasıtlı olarak birbirinden çok FARKLI seçildi (tek
# karakter farkıyla eşleşmiyorlar) -- aksi halde _bilinen_plakaya_yakinlik_
# duzelt (OCR yakınlık düzeltmesi, guven_skoru verilmediği için burada da
# devreye girer) "tanımsız araç" olması gereken bir plakayı yanlışlıkla
# bilinen bir plakaya düzeltip testi anlamsızlaştırabilirdi.

_RAPOR_TEST_PLAKA_PERSONEL = "77RAP9001"
_RAPOR_TEST_PLAKA_ABONE = "88RAP9002"
_RAPOR_TEST_PLAKA_TANIMSIZ = "12TANIMSIZ99"
_RAPOR_TEST_PLAKA_KARALISTE = "34KARALISTE01"


@pytest.fixture(scope="module")
def rapor_test_kurulumu(client, admin_header):
    """(Modül kapsamlı: Site/Kişi/Kayıt tek sefer kurulur -- önceden her testte
    yeniden kurulup `siteler.ad` UNIQUE hatası veriyordu.)
    Site + Nokta'yı doğrudan DB'ye yazar, ama Nokta.kamera_id ve
    Kayit.kamera_id için GERÇEK bir kamera üzerinden GERÇEK "id"/"ad"
    çiftini kullanır (bkz. kamera_erisim_test_kameralari'nin docstring'i,
    2026-09-21 "id vs ad" hata sınıfı): Nokta.kamera_id kamera "id"si
    (cameras.json), Kayit.kamera_id ise kameranın "ad"ı olmalı -- ikisi
    KASITLI olarak farklı tutulur. Bu test eskiden "KAM-RAPTEST" adında
    UYDURMA bir dizeyi HEM Nokta.kamera_id HEM DE Kayit.kamera_id için
    kullanıyordu -- id ile ad'ın TESADÜFEN aynı olduğu bu senaryo,
    _kayitlari_rapor_satirlari'ndaki gerçek id/ad karışıklığı hatasını
    (Nokta/Site sütunlarının HER ZAMAN boş kalması) maskeliyordu."""
    from backend.database import SessionLocal
    from backend import models

    anahtar = lisans.uret("Rapor Test Site", kamera_limiti=10, gun=30)
    r = client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=admin_header)
    assert r.status_code == 200, r.text
    kamera_ad = "RAPTEST KAMERA"
    r = client.post("/kameralar", json={
        "ad": kamera_ad, "rtsp_url": "rtsp://127.0.0.1/raptest", "yon": "giris",
    }, headers=admin_header)
    assert r.status_code == 200, r.text
    kamera_id = r.json()["id"]
    assert kamera_id != kamera_ad, (
        "id, UUID olduğu için 'ad' ile ASLA aynı olmamalı -- aksi halde bu fixture "
        "id/ad karışıklığı hatasını maskeler"
    )

    db = SessionLocal()
    try:
        site = models.Site(ad="RAPTEST SİTESİ")
        db.add(site)
        db.commit()
        db.refresh(site)
        nokta = models.Nokta(site_id=site.id, ad="RAPTEST GİRİŞ", yon="giris", kamera_id=kamera_id)
        db.add(nokta)
        db.commit()
    finally:
        db.close()

    r = client.post("/kisiler", json={
        "ad_soyad": "Ahmet Yılmaz", "plaka_no": _RAPOR_TEST_PLAKA_PERSONEL, "tip": "personel",
        "daire_departman": "GÜVENLİK ŞEFLİĞİ",
    }, headers=admin_header)
    assert r.status_code == 200, r.text

    r = client.post("/kisiler", json={
        "ad_soyad": "Mehmet Demir", "plaka_no": _RAPOR_TEST_PLAKA_ABONE, "tip": "abone",
        "daire_departman": "A BLOK NO 5",
    }, headers=admin_header)
    assert r.status_code == 200, r.text

    r = client.post("/kara-listesi", json={
        "plaka_no": _RAPOR_TEST_PLAKA_KARALISTE, "sebep": "test",
    }, headers=admin_header)
    assert r.status_code == 200, r.text

    for plaka in (
        _RAPOR_TEST_PLAKA_PERSONEL, _RAPOR_TEST_PLAKA_ABONE,
        _RAPOR_TEST_PLAKA_TANIMSIZ, _RAPOR_TEST_PLAKA_KARALISTE,
    ):
        # ÖNEMLİ: gerçek pipeline'ın damgaladığı gibi (kamera_id=kamera["ad"])
        # burada da kamera_id "ad" değeri olarak gönderiliyor, id DEĞİL.
        r = client.post("/kayitlar", json={
            "plaka_no": plaka, "kamera_id": kamera_ad, "yon": "giris",
        }, headers=admin_header)
        assert r.status_code == 200, r.text


def _rapor_satirini_getir(client, yetkili_header, plaka: str) -> dict:
    """Kayıtlar Excel raporunu tek bir plakayla filtreleyip tek satırı, sütun
    adı -> değer sözlüğü olarak döner."""
    import io
    import openpyxl

    r = client.get("/disa-aktar/excel/kayitlar", params={"plaka": plaka}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    ws = wb.active
    basliklar = [h.value for h in ws[1]]
    satirlar = [dict(zip(basliklar, satir)) for satir in ws.iter_rows(min_row=2, values_only=True)]
    assert len(satirlar) == 1, f"'{plaka}' için tam olarak 1 satır bekleniyordu, {len(satirlar)} bulundu"
    return satirlar[0]


def test_kayitlar_raporu_personel_satiri_daire_ve_arac_tipini_dogru_doldurur(client, yetkili_header, rapor_test_kurulumu):
    satir = _rapor_satirini_getir(client, yetkili_header, _RAPOR_TEST_PLAKA_PERSONEL)
    assert satir["Site"] == "RAPTEST SİTESİ"
    assert satir["Nokta"] == "RAPTEST GİRİŞ"
    assert satir["Adı"] == "Ahmet"
    assert satir["Soyadı"] == "Yılmaz"
    assert satir["Daire"] == "PERSONEL", "personel tipi için Daire sütunu her zaman sabit 'PERSONEL' olmalı"
    assert satir["Araç Tipi"] == "GÜVENLİK ŞEFLİĞİ", "personel için Araç Tipi kişinin departman adını göstermeli"
    assert satir["Geçiş Tipi"] == "Giriş"
    assert satir["Blok"] is None, "Blok kavramı bu sistemde yok -- UYDURULMAMALI, her zaman boş kalmalı"
    assert satir["Otopark"] is None, "Otopark kavramı bu sistemde yok -- UYDURULMAMALI, her zaman boş kalmalı"


def test_kayitlar_raporu_abone_satiri_daireyi_ve_tanimli_arac_tipini_dogru_doldurur(client, yetkili_header, rapor_test_kurulumu):
    satir = _rapor_satirini_getir(client, yetkili_header, _RAPOR_TEST_PLAKA_ABONE)
    assert satir["Site"] == "RAPTEST SİTESİ"
    assert satir["Daire"] == "A BLOK NO 5", "abone tipi için Daire, kişinin kendi daire_departman değeri olmalı"
    assert satir["Araç Tipi"] == "Tanımlı"


def test_kayitlar_raporu_taninmayan_plaka_tanimsiz_arac_olarak_isaretlenir(client, yetkili_header, rapor_test_kurulumu):
    satir = _rapor_satirini_getir(client, yetkili_header, _RAPOR_TEST_PLAKA_TANIMSIZ)
    assert satir["Araç Tipi"] == "Tanımsız Araç"
    assert satir["Daire"] is None
    assert satir["Adı"] is None
    assert satir["Soyadı"] is None


def test_kayitlar_raporu_kara_liste_plakasi_ayrica_isaretlenir(client, yetkili_header, rapor_test_kurulumu):
    """Referans raporda yok ama sistemin zaten tuttuğu bir bilgi -- 'Tanımsız
    Araç' içinde gizlenmek yerine ayrıca 'Kara Liste' olarak gösterilir."""
    satir = _rapor_satirini_getir(client, yetkili_header, _RAPOR_TEST_PLAKA_KARALISTE)
    assert satir["Araç Tipi"] == "Kara Liste"
    assert satir["Daire"] is None


# ------------------------------------------------------------------
# Geçmiş kayıtları yeni eklenen/düzenlenen kişiye bağlama (2026-09-18)
# ------------------------------------------------------------------
# Kullanıcı bildirimi: "39 AEZ 645" aracını gerçek kamerayla test etti (araç
# o an sistemde tanımlı değildi -> kayıtlar "yetkisiz" düştü), SONRA aracı
# personel olarak kaydetti. Yeni tespitler doğru şekilde "yetkili"
# gösteriliyordu (bu zaten çalışıyordu -- ayrı bir araştırmayla doğrulandı,
# kamera pipeline'ında hiçbir "bilinen plaka" önbelleği yok, her tespit canlı
# DB sorgusu kullanıyor), ama kayıttan ÖNCEKİ eski tespitler "yetkisiz"
# olarak donmuş kalıyordu. Kullanıcı bunların da düzeltilebilmesini istedi.

def _plaka_ile_manuel_kayit_olustur(client, yetkili_header, plaka: str, kamera_id: str = "TEST-GECMIS") -> dict:
    r = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": kamera_id, "yon": "giris"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    return r.json()


def test_kisi_eklenince_gecmis_yetkisiz_kayitlar_otomatik_yetkiliye_donusur(client, yetkili_header):
    """Kök senaryo: plaka önce bilinmiyorken kayıt oluşur (yetkisiz), SONRA
    aynı plaka personel olarak eklenir -- kisi_ekle bu eski kaydı OTOMATİK
    olarak günceller (bkz. backend/main.py::_gecmis_kayitlari_kisiye_bagla)."""
    plaka = "77GECMIS01"
    eski_kayit = _plaka_ile_manuel_kayit_olustur(client, yetkili_header, plaka)
    assert eski_kayit["yetki_durumu"] == "yetkisiz"
    assert eski_kayit["kisi_id"] is None

    r = client.post("/kisiler", json={
        "ad_soyad": "Test Personel", "plaka_no": plaka, "tip": "personel",
        "daire_departman": "TEST DEPARTMANI",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kisi_id = r.json()["id"]

    r2 = client.get("/kayitlar", params={"plaka": plaka}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    guncellenmis = next(k for k in r2.json() if k["id"] == eski_kayit["id"])
    assert guncellenmis["yetki_durumu"] == "yetkili", "kişi eklendikten sonra eski kayıt otomatik güncellenmedi"
    assert guncellenmis["kisi_id"] == kisi_id
    assert guncellenmis["kisi_tip_anlik"] == "personel"
    assert guncellenmis["duzenleyen"] == "admin", "otomatik düzeltme de denetlenebilirlik için 'duzenleyen' alanını doldurmalı"


def test_gecmis_kayitlari_guncelle_uc_noktasi_elle_tetiklenebilir_ve_idempotenttir(client, yetkili_header):
    """Bu özellik eklenmeden ÖNCE kaydedilmiş kişiler için panelden elle
    tetiklenen uç nokta (bkz. frontend/app.js::kisiGecmisKayitlariGuncelle)."""
    plaka = "77GECMIS02"
    eski_kayit = _plaka_ile_manuel_kayit_olustur(client, yetkili_header, plaka)

    r = client.post("/kisiler", json={
        "ad_soyad": "Test Abone", "plaka_no": plaka, "tip": "abone",
    }, headers=yetkili_header)
    kisi_id = r.json()["id"]

    # kisi_ekle zaten otomatik güncellemiş olmalı (yukarıdaki test bunu
    # doğruluyor) -- bu yüzden burada elle tetiklenen çağrı 0 dönmeli
    # (idempotentlik: zaten bağlı bir kaydı ikinci kez "güncellenen" olarak
    # saymamalı).
    r2 = client.post(f"/kisiler/{kisi_id}/gecmis-kayitlari-guncelle", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["guncellenen_kayit_sayisi"] == 0


def test_gecmis_kayitlari_guncelle_kara_listedeki_plakayi_yetkiliye_cevirmez(client, yetkili_header):
    """GÜVENLİK: bir plaka HEM kara listede HEM de (çelişkili biçimde) bir
    Kişi'ye bağlıysa, kara liste her zaman ÖNCELİKLİDİR (bkz.
    _plaka_yetki_kontrol). Geçmiş kayıtları yeniden değerlendirme özelliği
    bu önceliği BOZMAMALI -- yani bir güvenlik engelini sessizce "yetkili"ye
    çevirmemeli."""
    plaka = "77GECMIS03"
    eski_kayit = _plaka_ile_manuel_kayit_olustur(client, yetkili_header, plaka)
    assert eski_kayit["yetki_durumu"] == "yetkisiz"

    r = client.post("/kara-listesi", json={"plaka_no": plaka, "sebep": "test"}, headers=yetkili_header)
    assert r.status_code == 200, r.text

    r2 = client.post("/kisiler", json={
        "ad_soyad": "Çelişkili Kayıt", "plaka_no": plaka, "tip": "personel",
    }, headers=yetkili_header)
    assert r2.status_code == 200, r2.text

    r3 = client.get("/kayitlar", params={"plaka": plaka}, headers=yetkili_header)
    hala_eski = next(k for k in r3.json() if k["id"] == eski_kayit["id"])
    assert hala_eski["yetki_durumu"] == "yetkisiz", (
        "kara listedeki bir plaka, kişi eklendi diye yanlışlıkla yetkiliye çevrildi -- güvenlik regresyonu"
    )
    assert hala_eski["kisi_id"] is None


def test_gecmis_kayitlari_guncelle_saat_kisitlamasina_uymayan_eski_kaydi_atlar(client, yetkili_header):
    """DOĞRULUK: saat kısıtlaması olan bir personel eklendiğinde, geçmişte bu
    kısıtlamaya UYMAYAN bir saatte oluşmuş eski kayıt "şimdi"ye göre değil
    KENDİ ORİJİNAL saatine göre değerlendirilmeli -- aksi halde örn. yalnızca
    08:00-18:00 arası yetkili bir personelin GECE geçmiş eski bir kaydı,
    güncelleme "şimdi" gündüzse yanlışlıkla yetkili işaretlenirdi."""
    from backend.database import SessionLocal
    from backend import models

    plaka = "77GECMIS04"
    db = SessionLocal()
    try:
        gece_kaydi = models.Kayit(
            plaka_no=plaka, kamera_id="TEST-GECMIS", yon="giris",
            yetki_durumu="yetkisiz", kisi_id=None,
            tarih_saat=datetime(2026, 9, 1, 23, 0, 0),  # 23:00 -- 08-18 dışında
        )
        db.add(gece_kaydi)
        db.commit()
        gece_kaydi_id = gece_kaydi.id
    finally:
        db.close()

    r = client.post("/kisiler", json={
        "ad_soyad": "Saatli Personel", "plaka_no": plaka, "tip": "personel",
        "giris_saati_baslangic": "08:00", "giris_saati_bitis": "18:00",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text

    db2 = SessionLocal()
    try:
        guncel = db2.query(models.Kayit).filter(models.Kayit.id == gece_kaydi_id).first()
        assert guncel.yetki_durumu == "yetkisiz", (
            "saat kısıtlamasına uymayan eski bir kayıt yanlışlıkla yetkili yapıldı -- "
            "'referans_zaman' yerine 'şimdi' kullanılmış olabilir"
        )
        assert guncel.kisi_id is None
    finally:
        db2.close()


def test_gecmis_kayitlari_guncelle_zaten_baska_kisiye_bagli_satiri_ezmiyor(client, yetkili_header):
    """Bir Kayıt satırı zaten (yetki_durumu ne olursa olsun) BAŞKA bir
    kisi_id'ye bağlıysa (ör. daha önce elle düzenlenmiş), yeni eklenen bir
    kişi bu bağlantıyı sessizce ÜZERİNE YAZMAMALI -- yalnızca kisi_id IS NULL
    olan satırlar aday olarak değerlendirilir."""
    from backend.database import SessionLocal
    from backend import models

    plaka = "77GECMIS05"
    r = client.post("/kisiler", json={
        "ad_soyad": "Diğer Kişi", "plaka_no": "77GECMISDIGER", "tip": "abone",
    }, headers=yetkili_header)
    diger_kisi_id = r.json()["id"]

    db = SessionLocal()
    try:
        bagli_kayit = models.Kayit(
            plaka_no=plaka, kamera_id="TEST-GECMIS", yon="giris",
            yetki_durumu="yetkisiz", kisi_id=diger_kisi_id,
        )
        db.add(bagli_kayit)
        db.commit()
        bagli_kayit_id = bagli_kayit.id
    finally:
        db.close()

    r2 = client.post("/kisiler", json={
        "ad_soyad": "Yeni Personel", "plaka_no": plaka, "tip": "personel",
    }, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    yeni_kisi_id = r2.json()["id"]

    db2 = SessionLocal()
    try:
        guncel = db2.query(models.Kayit).filter(models.Kayit.id == bagli_kayit_id).first()
        assert guncel.kisi_id == diger_kisi_id, "zaten başka bir kişiye bağlı kayıt sessizce üzerine yazıldı"
    finally:
        db2.close()
    assert yeni_kisi_id != diger_kisi_id


def test_gecmis_kayitlari_guncelle_izleyici_yetkisiz_403_doner(client, izleyici_header):
    r = client.post("/kisiler/1/gecmis-kayitlari-guncelle", headers=izleyici_header)
    assert r.status_code == 403, r.text


def test_gecmis_kayitlari_guncelle_olmayan_kisi_404_doner(client, yetkili_header):
    r = client.post("/kisiler/999999/gecmis-kayitlari-guncelle", headers=yetkili_header)
    assert r.status_code == 404, r.text


# ------------------------------------------------------------------
# Güvenlik Personeli Vardiya Filtresi (2026-09-18)
# ------------------------------------------------------------------
# Kullanıcı talebi (özetle): güvenlik personeli "operatör" ile AYNI ekranlara
# erişebilmeli ama Kayıtlar listesi/raporları yalnızca KENDİ vardiyasında
# geçen araçları göstermeli; vardiya saatleri günden güne değişebildiği için
# (4 vardiya/vardiya amiri rotasyonu) GÜN BAZLI atanır; çakışan vardiyalarda
# bir kayıt İKİ kullanıcının da listesinde ayrı ayrı görünebilir (dışlayıcı
# değil). Aşağıdaki testler bu üç kararı doğrudan doğrular.
#
# Zamanlamayla ilgili testler (özellikle gece yarısını geçen vardiya testi),
# testin çalıştığı GERÇEK saatten bağımsız olarak HER ZAMAN doğru sonucu
# üretecek şekilde (ör. "00:00 -> 00:00" tam gün penceresi, ya da "-25 saat"
# geri tarihleme) bilinçli olarak kurgulandı -- bkz. her testin kendi notu.

@pytest.fixture
def temiz_vardiya_oturumlari():
    """Vardiya (güvenlik oturumu) testlerini birbirinden YALITIR.

    Bu modüldeki testler aynı veritabanını paylaşır ve çoğu test bir güvenlik
    hesabı oluşturup giriş yapar -- bu da `/auth/cikis` hiç çağrılmadığı için
    AÇIK kalan bir VardiyaOturumu bırakır. Sonraki bir testin "oturumdan
    ÖNCEKİ kayıt hiçbir vardiyaya etiketlenmemeli" ya da "yalnızca A vardiyası"
    gibi iddiaları, önceki testlerin açık bıraktığı oturumlar yüzünden
    ("A/B", "lojman-guvenlik-4; rbac-guvenlik-..." vb.) yanlış sonuç verirdi
    (2026-10-05, kullanıcının tam test koşusunda ortaya çıktı: testler tek tek
    geçiyor, toplu koşuda düşüyordu). Bu fixture testten ÖNCE tüm açık
    oturumları kapatır; testin kendi oluşturduğu oturumlar bundan sonra açılır."""
    from datetime import datetime as _dt
    from backend.database import SessionLocal
    from backend import models as _models

    db = SessionLocal()
    try:
        db.query(_models.VardiyaOturumu).filter(_models.VardiyaOturumu.cikis_zamani.is_(None)).update(
            {"cikis_zamani": _dt.now()}, synchronize_session=False
        )
        db.commit()
    finally:
        db.close()
    yield


def _rbac_guvenlik_kullanici_olustur(client, yetkili_header) -> tuple:
    """Yeni, benzersiz adlı bir 'güvenlik' rolünde kullanıcı oluşturur, giriş
    yapar ve (kullanici_id, header) döner. Fonksiyon-scope'lu bir fixture
    yerine yardımcı fonksiyon olarak tanımlandı ki her çağrı BAĞIMSIZ bir
    kullanıcı versin (testler birbirini etkilemesin).

    NOT (2026-09-20, öz-hizmet vardiya sistemine geçiş): bu çağrı, `/auth/
    giris`'in bir yan etkisi olarak ARTIK OTOMATİK olarak TAM OLARAK BİR açık
    (cikis_zamani=None, giris_zamani=çağrı anı) VardiyaOturumu satırı da
    oluşturur (bkz. main.py::_guvenlik_oturum_baslat) -- yani dönen kullanıcı
    "sıfır vardiyalı" DEĞİLDİR, çağrı anından itibaren AÇIK bir vardiyası
    vardır. Bu ANDAN ÖNCEKİ kayıtlar (bkz. test_guvenlik_oturum_acilmadan_
    onceki_kaydi_gormez) hâlâ görünmez."""
    import uuid
    kullanici_adi = f"rbac-guvenlik-{uuid.uuid4().hex[:10]}"
    r = client.post("/kullanicilar", json={
        "kullanici_adi": kullanici_adi, "parola": "GucluParola123!", "rol": "güvenlik",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kullanici_id = r.json()["id"]
    r2 = client.post("/auth/giris", json={"kullanici_adi": kullanici_adi, "parola": "GucluParola123!"})
    assert r2.status_code == 200, r2.text
    return kullanici_id, {"Authorization": f"Bearer {r2.json()['token']}"}


def test_guvenlik_kullanicisi_operator_yetkilerine_sahip_ama_yonetici_islemi_yapamaz(client, yetkili_header):
    _, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    # operatör-eşdeğeri: manuel kayıt ekleyebilmeli (_rol_dogrula(YONETICI, OPERATOR) gerektirir).
    r1 = client.post("/kayitlar", json={
        "plaka_no": "34 GVN 01", "kamera_id": "PANEL-MANUEL", "yon": "giris",
    }, headers=guvenlik_header)
    assert r1.status_code == 200, r1.text
    # yönetici-only bir işlemi YAPAMAMALI (kullanıcı oluşturma).
    r2 = client.post("/kullanicilar", json={
        "kullanici_adi": "guvenlik-baskasini-olusturamaz", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=guvenlik_header)
    assert r2.status_code == 403, r2.text


def test_vardiya_oturumu_giriste_otomatik_acilir_ve_yalnizca_yonetici_gorup_sonlandirabilir(
    client, yetkili_header, operator_header
):
    """Öz-hizmet sistemde vardiya oturumu ELLE oluşturulmaz -- güvenlik
    rolündeki bir kullanıcı `/auth/giris` ile giriş yapar yapmaz OTOMATİK
    olarak AÇIK (cikis_zamani=None) bir VardiyaOturumu satırı oluşturulmalı
    (bkz. main.py::_guvenlik_oturum_baslat). Bu oturumları yalnızca yönetici
    listeleyebilir/sonlandırabilir (bkz. /vardiya-oturumlari)."""
    guvenlik_id, _ = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)

    assert client.get("/vardiya-oturumlari", headers=operator_header).status_code == 403

    r1 = client.get("/vardiya-oturumlari", params={"kullanici_id": guvenlik_id}, headers=yetkili_header)
    assert r1.status_code == 200, r1.text
    oturumlar = r1.json()
    assert len(oturumlar) == 1, "giriş otomatik olarak TAM OLARAK bir oturum açmalı"
    assert oturumlar[0]["cikis_zamani"] is None, "yeni açılan oturum henüz kapalı olmamalı"
    oturum_id = oturumlar[0]["id"]

    assert client.post(f"/vardiya-oturumlari/{oturum_id}/sonlandir", headers=operator_header).status_code == 403

    r2 = client.post(f"/vardiya-oturumlari/{oturum_id}/sonlandir", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    r3 = client.get("/vardiya-oturumlari", params={"kullanici_id": guvenlik_id}, headers=yetkili_header)
    assert r3.json()[0]["cikis_zamani"] is not None

    # Zaten kapalı bir oturumu tekrar sonlandırmaya çalışmak 400 dönmeli.
    r4 = client.post(f"/vardiya-oturumlari/{oturum_id}/sonlandir", headers=yetkili_header)
    assert r4.status_code == 400, r4.text


def test_guvenlik_oturum_acilmadan_onceki_kaydi_gormez(client, yetkili_header):
    """Fail-closed'ın öz-hizmet sistemdeki karşılığı: vardiya penceresinin
    ALT SINIRI giriş anıdır -- güvenlik kullanıcısının oturumu açılmadan
    (giriş yapmadan) ÖNCE gerçekleşmiş bir kayıt, o oturumun penceresine
    denk düşmediği için görünmemelidir."""
    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 02", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text
    # Kayıt oluşturulduktan SONRA güvenlik kullanıcısı giriş yapıyor -- bu
    # yüzden yeni açılan oturumun penceresi bu kayıttan SONRA başlar.
    _, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)

    r2 = client.get("/kayitlar", params={"plaka": "34 GVN 02"}, headers=guvenlik_header)
    assert r2.status_code == 200, r2.text
    assert r2.json() == []

    # Aynı kayıt, yönetici için (filtresiz) normal şekilde görünmeye devam etmeli.
    r3 = client.get("/kayitlar", params={"plaka": "34 GVN 02"}, headers=yetkili_header)
    assert len(r3.json()) == 1


def test_guvenlik_hic_oturumu_olmayan_kullanici_hicbir_kayit_goremez_fail_closed(client, yetkili_header):
    """Normal akışta bir güvenlik kullanıcısının en az bir vardiya oturumu
    HER ZAMAN vardır (giriş yaptığı an otomatik açılır) -- ama savunma
    amaçlı "sıfır pencere -> sıfır kayıt" varsayılanının (bkz.
    _guvenlik_kayit_filtresi_uygula) hâlâ doğru çalıştığını, oturum
    kaydının veritabanından (ör. elle bir bakım işlemiyle) silinmiş olması
    durumunu simüle ederek doğrular."""
    from backend.database import SessionLocal
    from backend import models as _models

    guvenlik_id, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    db = SessionLocal()
    try:
        db.query(_models.VardiyaOturumu).filter(_models.VardiyaOturumu.kullanici_id == guvenlik_id).delete()
        db.commit()
    finally:
        db.close()

    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 02B", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text
    r2 = client.get("/kayitlar", params={"plaka": "34 GVN 02B"}, headers=guvenlik_header)
    assert r2.status_code == 200 and r2.json() == [], r2.text


def test_guvenlik_giriste_acilan_oturum_su_anki_kaydi_gorur_ve_istatistiklere_yansir(client, yetkili_header):
    """Giriş yapan bir güvenlik kullanıcısının otomatik açılan oturumu,
    giriş ANINDAN itibaren gerçekleşen kayıtları hemen görünür kılmalı --
    ayrıca panel istatistiklerinin kayıt-bazlı alanlarına da yansımalı
    (bkz. istatistikler()'deki not)."""
    _, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)

    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 03", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text

    r2 = client.get("/kayitlar", params={"plaka": "34 GVN 03"}, headers=guvenlik_header)
    assert r2.status_code == 200 and len(r2.json()) == 1, r2.text

    r3 = client.get("/kayitlar/istatistik", headers=guvenlik_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["bugunku_kayit"] >= 1


def test_cikis_yapinca_vardiya_kapanir_ve_sonraki_kayitlar_gorunmez(client, yetkili_header):
    """`/auth/cikis` çağrısı (bkz. frontend/app.js::oturumKapat), o anki
    açık VardiyaOturumu'nu kapatmalı -- kapandıktan SONRA gerçekleşen bir
    kayıt artık bu kullanıcıya görünmemeli (vardiyası bitti). Token'ın
    kendisi sunucu tarafında iptal edilmediği için (bkz. cikis_yap'ın
    docstring'i) aynı header ile istek yapmaya devam edilebiliyor olması
    kasıtlı -- yalnızca vardiya penceresi kapandığı için kayıt görünmüyor."""
    guvenlik_id, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)

    r0 = client.post("/auth/cikis", headers=guvenlik_header)
    assert r0.status_code == 200, r0.text

    r1 = client.get("/vardiya-oturumlari", params={"kullanici_id": guvenlik_id}, headers=yetkili_header)
    assert r1.json()[0]["cikis_zamani"] is not None, "çıkış sonrası oturum kapanmış olmalı"

    r2 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 03B", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r2.status_code == 200, r2.text

    r3 = client.get("/kayitlar", params={"plaka": "34 GVN 03B"}, headers=guvenlik_header)
    assert r3.status_code == 200 and r3.json() == [], r3.text


def test_tekrar_giris_unutulmus_acik_oturumu_kapatip_yenisini_acar(client, yetkili_header):
    """Personel çıkış yapmadan (tarayıcıyı/bilgisayarı kapatıp) tekrar giriş
    yaparsa, ÖNCEKİ açık oturum bu anda kapatılmalı ve YENİ bir oturum
    açılmalı -- böylece unutulan bir çıkış, bir SONRAKİ vardiyanın
    kayıtlarına asla karışmaz (bkz. main.py::_guvenlik_oturum_baslat)."""
    import uuid
    kullanici_adi = f"rbac-guvenlik-{uuid.uuid4().hex[:10]}"
    r = client.post("/kullanicilar", json={
        "kullanici_adi": kullanici_adi, "parola": "GucluParola123!", "rol": "güvenlik",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kullanici_id = r.json()["id"]

    r1 = client.post("/auth/giris", json={"kullanici_adi": kullanici_adi, "parola": "GucluParola123!"})
    assert r1.status_code == 200, r1.text

    # ÇIKIŞ YAPMADAN tekrar giriş yapıyor (unutulmuş oturum senaryosu).
    r2 = client.post("/auth/giris", json={"kullanici_adi": kullanici_adi, "parola": "GucluParola123!"})
    assert r2.status_code == 200, r2.text

    r3 = client.get("/vardiya-oturumlari", params={"kullanici_id": kullanici_id}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    oturumlar = sorted(r3.json(), key=lambda o: o["id"])
    assert len(oturumlar) == 2, "iki giriş, İKİ ayrı oturum satırı üretmeli"
    assert oturumlar[0]["cikis_zamani"] is not None, "birinci (unutulmuş) oturum ikinci girişte otomatik kapanmalı"
    assert oturumlar[1]["cikis_zamani"] is None, "ikinci (güncel) oturum hâlâ açık olmalı"


def test_gece_yarisini_gecen_vardiya_oturumu_dogru_filtrelenir(client, yetkili_header):
    """Öz-hizmet oturumları HH:MM string'ler yerine gerçek datetime'lar
    kullandığı için (bkz. models.VardiyaOturumu) gece yarısını geçen bir
    vardiya artık ÖZEL bir hesaplama gerektirmiyor -- oturum satırı ne kadar
    sürerse pencere de o kadar sürer. Bu test, otomatik açılan oturumu
    (giriş dün 23:00, çıkış bugün 07:00 gibi) DOĞRUDAN veritabanında
    güncelleyip bunun doğru filtrelendiğini kanıtlar (mutlak takvim
    tarihleriyle, testin çalıştığı GERÇEK saatten bağımsız)."""
    from backend.database import engine
    from sqlalchemy import text as sqltext

    guvenlik_id, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    dun = datetime.now().date() - timedelta(days=1)
    bugun = datetime.now().date()
    giris_ts = f"{dun.isoformat()} 23:00:00"
    cikis_ts = f"{bugun.isoformat()} 07:00:00"
    icerde_ts = f"{bugun.isoformat()} 00:30:00"
    disarda_ts = f"{bugun.isoformat()} 12:00:00"

    with engine.connect() as conn:
        # Giriş sırasında otomatik açılan oturumu, testin ihtiyacı olan bilinen
        # bir giriş/çıkışla GÜNCELLİYORUZ (silmek yerine -- ID sabit kalsın diye).
        conn.execute(sqltext(
            "UPDATE vardiya_oturumlari SET giris_zamani=:g, cikis_zamani=:c WHERE kullanici_id=:kid"
        ), {"g": giris_ts, "c": cikis_ts, "kid": guvenlik_id})
        for ts in (icerde_ts, disarda_ts):
            conn.execute(sqltext(
                "INSERT INTO plaka_kayitlari (plaka_no, kamera_id, yon, yetki_durumu, tarih_saat, manuel_giris) "
                "VALUES ('34 GVN 05', 'GIRIS-KAM', 'giris', 'yetkisiz', :ts, 0)"
            ), {"ts": ts})
        conn.commit()

    r1 = client.get("/kayitlar", params={"plaka": "34 GVN 05"}, headers=guvenlik_header)
    assert r1.status_code == 200, r1.text
    kayitlar = r1.json()
    assert len(kayitlar) == 1, "gece yarısını geçen vardiya penceresi yanlış filtrelendi"
    assert "00:30" in kayitlar[0]["tarih_saat"], (
        f"beklenen 'içerde' kayıt (bugün 00:30) yerine farklı bir kayıt döndü: {kayitlar[0]['tarih_saat']}"
    )


def test_ayni_gun_icinde_iki_ayri_oturum_bolunmus_vardiya_dogru_filtrelenir(client, yetkili_header):
    """2026-09-20 kullanıcı sorusu: "Eser sürekli 15:00-23:00'de değil, başka
    vardiyalar da olabiliyor" -- bunun bir uzantısı olarak, aynı personelin
    AYNI GÜN İÇİNDE İKİ AYRI (giriş->çıkış->giriş->çıkış) vardiya oturumu
    olması ("bölünmüş vardiya") senaryosu doğrulanıyor. Öz-hizmet sistemde
    bu, personelin gün içinde iki kez giriş/çıkış yapmasıyla DOĞAL olarak
    elde edilir -- `VardiyaOturumu`'nda (kullanici_id, tarih) üzerinde bir
    TEKİLLİK KISITLAMASI yoktur ve filtre TÜM oturum satırlarını OR ile
    birleştirir (bkz. _guvenlik_kayit_filtresi_uygula). Testin çalıştığı
    GERÇEK saatten bağımsız kalması için oturumlar dünün MUTLAK takvim
    tarihiyle doğrudan veritabanına yazılıyor (gerçek login akışını
    beklemek yerine)."""
    from backend.database import engine
    from sqlalchemy import text as sqltext

    guvenlik_id, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    dun = datetime.now().date() - timedelta(days=1)
    pencere1_ici_ts = f"{dun.isoformat()} 09:00:00"   # 07:00-11:00 penceresi içinde
    bosluk_ts = f"{dun.isoformat()} 15:00:00"          # iki pencere ARASINDAKİ boşlukta
    pencere2_ici_ts = f"{dun.isoformat()} 21:00:00"   # 19:00-23:00 penceresi içinde

    with engine.connect() as conn:
        for ts in (pencere1_ici_ts, bosluk_ts, pencere2_ici_ts):
            conn.execute(sqltext(
                "INSERT INTO plaka_kayitlari (plaka_no, kamera_id, yon, yetki_durumu, tarih_saat, manuel_giris) "
                "VALUES ('34 GVN 08', 'GIRIS-KAM', 'giris', 'yetkisiz', :ts, 0)"
            ), {"ts": ts})
        # Giriş sırasında otomatik açılan oturumu BİRİNCİ pencereye taşı...
        conn.execute(sqltext(
            "UPDATE vardiya_oturumlari SET giris_zamani=:g, cikis_zamani=:c WHERE kullanici_id=:kid"
        ), {"g": f"{dun.isoformat()} 07:00:00", "c": f"{dun.isoformat()} 11:00:00", "kid": guvenlik_id})
        # ...ve İKİNCİ pencereyi ayrı bir oturum satırı olarak ekle (bölünmüş vardiya).
        conn.execute(sqltext(
            "INSERT INTO vardiya_oturumlari (kullanici_id, giris_zamani, cikis_zamani) VALUES (:kid, :g, :c)"
        ), {"kid": guvenlik_id, "g": f"{dun.isoformat()} 19:00:00", "c": f"{dun.isoformat()} 23:00:00"})
        conn.commit()

    r1 = client.get("/kayitlar", params={"plaka": "34 GVN 08"}, headers=guvenlik_header)
    assert r1.status_code == 200, r1.text
    saatler = sorted(k["tarih_saat"] for k in r1.json())
    assert len(saatler) == 2, (
        f"bölünmüş vardiyanın İKİ oturumundaki kayıtlar da görünmeli, boşluktaki görünmemeli: {saatler}"
    )
    assert any("09:00" in s for s in saatler), "1. oturum (07:00-11:00) içindeki kayıt kayıp"
    assert any("21:00" in s for s in saatler), "2. oturum (19:00-23:00) içindeki kayıt kayıp"
    assert not any("15:00" in s for s in saatler), "iki oturum arasındaki boşluktaki kayıt YANLIŞLIKLA görünüyor"


def test_cakisan_acik_oturumlarda_ayni_kayit_iki_guvenlik_kullanicisinda_da_gorunur(client, yetkili_header):
    """Kullanıcı talebi: aynı anda birden fazla güvenlik personelinin
    vardiyası (öz-hizmet sistemde: açık oturumu) çakışıyorsa, bir kayıt
    DIŞLAYICI bir şekilde tek bir kullanıcıya atanmaz -- ikisinin de
    listesinde ayrı ayrı görünür. İki güvenlik kullanıcısının GİRİŞ yapması
    zaten örtüşen açık oturumlar üretir, ayrıca bir işlem GEREKMEZ."""
    _, guvenlik1_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    _, guvenlik2_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)

    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 06", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text

    for header in (guvenlik1_header, guvenlik2_header):
        r2 = client.get("/kayitlar", params={"plaka": "34 GVN 06"}, headers=header)
        assert r2.status_code == 200 and len(r2.json()) == 1, r2.text


def test_disa_aktar_uc_noktalari_guvenlik_kullanicisiyla_calisir(client, yetkili_header):
    """kayitlari_listele() /disa-aktar/... uçlarından FastAPI DI'ı olmadan
    doğrudan çağrıldığı için (bkz. kayitlari_excel_indir/kayitlari_pdf_indir
    içindeki not), `kullanici` parametresinin açıkça geçirilmemesi bir
    TypeError'a (ve dolayısıyla 500'e) yol açardı -- bu test asıl olarak bu
    kablolamanın doğru yapıldığını doğrular."""
    _, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    assert client.get("/disa-aktar/excel/kayitlar", headers=guvenlik_header).status_code == 200
    assert client.get("/disa-aktar/pdf/kayitlar", headers=guvenlik_header).status_code == 200


def test_disa_aktar_pdf_kayit_detay_vardiya_disinda_403_doner(client, yetkili_header):
    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 07", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text
    r2 = client.get("/kayitlar", params={"plaka": "34 GVN 07"}, headers=yetkili_header)
    kayit_id = r2.json()[0]["id"]

    # Güvenlik kullanıcısı KAYITTAN SONRA giriş yapıyor -> oturumu bu kayıttan
    # SONRA başlıyor, kayıt onun vardiyasına ait DEĞİL.
    _, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)

    r3 = client.get(f"/disa-aktar/pdf/kayit/{kayit_id}", headers=guvenlik_header)
    assert r3.status_code == 403, r3.text


def test_vardiya_oturumu_durumum_guvenlik_disi_rol_icin_zararsiz_yanit_doner(client, yetkili_header):
    """/vardiya-oturumlari/durumum rol kontrolü YAPMAZ (bkz. uç noktanın
    docstring'i) -- yönetici/operatör gibi güvenlik-dışı roller için de 200
    döner, ama yalnızca rol_guvenlik_mi: false ve sunucu saatini içerir."""
    r = client.get("/vardiya-oturumlari/durumum", headers=yetkili_header)
    assert r.status_code == 200, r.text
    gövde = r.json()
    assert gövde["rol_guvenlik_mi"] is False
    assert "sunucu_simdiki_zaman" in gövde
    assert "oturumlar" not in gövde


def test_vardiya_oturumu_durumum_yeni_girisin_acik_oturumunu_dogru_bildirir(client, yetkili_header):
    """Yeni giriş yapmış bir güvenlik kullanıcısı için `su_an_aktif_vardiya_
    var_mi` TRUE ve tek oturumun `devam_ediyor` alanı da TRUE olmalı."""
    _, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    r = client.get("/vardiya-oturumlari/durumum", headers=guvenlik_header)
    assert r.status_code == 200, r.text
    gövde = r.json()
    assert gövde["rol_guvenlik_mi"] is True
    assert gövde["su_an_aktif_vardiya_var_mi"] is True
    assert gövde["toplam_oturum_sayisi"] == 1
    assert len(gövde["oturumlar"]) == 1
    assert gövde["oturumlar"][0]["devam_ediyor"] is True
    assert gövde["oturumlar"][0]["cikis_zamani"] is None


def test_vardiya_oturumu_durumum_cikis_sonrasi_aktif_degil(client, yetkili_header):
    _, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    r0 = client.post("/auth/cikis", headers=guvenlik_header)
    assert r0.status_code == 200, r0.text
    r = client.get("/vardiya-oturumlari/durumum", headers=guvenlik_header)
    assert r.status_code == 200, r.text
    gövde = r.json()
    assert gövde["su_an_aktif_vardiya_var_mi"] is False
    assert gövde["oturumlar"][0]["devam_ediyor"] is False
    assert gövde["oturumlar"][0]["cikis_zamani"] is not None


def test_rapor_vardiya_sutunu_acik_oturumdaki_kaydi_dogru_etiketler(client, yetkili_header, temiz_vardiya_oturumlari):
    """2026-09-20 kullanıcı talebi: "her vardiya için kendi geçiş raporları
    olsun ... raporda bir sütun tanımlansın" -- dışa aktarma (Excel/PDF)
    satırlarına main.py::_kayitlari_rapor_satirlari tarafından eklenen
    "vardiya" alanının, kaydın gerçekleştiği anda AÇIK olan güvenlik
    oturumunu (kullanıcı adı + giriş saati) doğru etiketlediğini,
    oturumdan ÖNCEKİ bir kaydı ise BOŞ bıraktığını doğrular."""
    from backend.database import SessionLocal
    from backend import models as _models

    r0 = client.get("/auth/me", headers=yetkili_header)
    assert r0.status_code == 200, r0.text

    r_eski = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 09A", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r_eski.status_code == 200, r_eski.text

    guvenlik_id, guvenlik_header = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    r1 = client.get("/auth/me", headers=guvenlik_header)
    assert r1.status_code == 200, r1.text
    guvenlik_adi = r1.json()["kullanici_adi"]

    r_yeni = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 GVN 09B", "kamera_id": "GIRIS-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r_yeni.status_code == 200, r_yeni.text

    db = SessionLocal()
    try:
        eski_kayit = db.query(_models.Kayit).filter(_models.Kayit.plaka_no == "34 GVN 09A").first()
        yeni_kayit = db.query(_models.Kayit).filter(_models.Kayit.plaka_no == "34 GVN 09B").first()
        satirlar = pts_main._kayitlari_rapor_satirlari([eski_kayit, yeni_kayit], db)
    finally:
        db.close()

    satir_by_plaka = {s["plaka_no"]: s for s in satirlar}
    assert satir_by_plaka["34 GVN 09A"]["vardiya"] == "", (
        "güvenlik kullanıcısının oturumu açılmadan ÖNCEKİ kayıt hiçbir vardiyaya etiketlenmemeli"
    )
    assert guvenlik_adi in satir_by_plaka["34 GVN 09B"]["vardiya"], (
        f"oturum AÇIKKEN oluşan kayıt, o oturumun sahibiyle etiketlenmeli: {satir_by_plaka['34 GVN 09B']['vardiya']}"
    )


# ================================================================
# "VARDİYA GRUPLARI" (2026-09-21) -- kullanıcı talebi: "kayıtlar ekranına
# yeni bir sütun ekleyebilir miyiz. A B C D Vardiyaları olacak şekilde ...
# LOJMAN A Vardiyası Bülent ile aynı zaman aralığında çalışacağı için ...
# Ana nizamiyeden bülent kontrol ettiğinde Lojman A geçişlerini de
# görebilecek ... A B C D vardiyaları 8 saat bazlı çalışmakta ... giriş
# saatinden 8 saat sonra otomatik çıkış yapılsın." Aşağıdaki testler:
#  1) kullanici_ekle/guncelle'nin vardiya_adi'nı doğru normalize/atayıp
#     kaldırdığını,
#  2) AYNI vardiya adını paylaşan (farklı hesap/nokta) iki güvenlik
#     kullanıcısının birbirinin kayıtlarını görebildiğini,
#  3) Kayıtlar ekranındaki "Vardiya" (A/B/C/D) filtresini,
#  4) Plaka Analizi'ndeki "vardiya_adi" etiketleme alanını,
#  5) 8 saati aşan açık oturumların otomatik kapandığını
# doğrudan doğrular.
# ================================================================

def _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, vardiya_adi: str) -> tuple:
    """`_rbac_guvenlik_kullanici_olustur` ile AYNI ama oluşturulan hesaba
    ADLANDIRILMIŞ bir vardiya grubu (bkz. models.Kullanici.vardiya_adi)
    atar."""
    import uuid
    kullanici_adi = f"rbac-guvenlik-vardiyali-{uuid.uuid4().hex[:10]}"
    r = client.post("/kullanicilar", json={
        "kullanici_adi": kullanici_adi, "parola": "GucluParola123!", "rol": "güvenlik",
        "vardiya_adi": vardiya_adi,
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["vardiya_adi"] == vardiya_adi
    kullanici_id = r.json()["id"]
    r2 = client.post("/auth/giris", json={"kullanici_adi": kullanici_adi, "parola": "GucluParola123!"})
    assert r2.status_code == 200, r2.text
    return kullanici_id, {"Authorization": f"Bearer {r2.json()['token']}"}


def test_kullanici_ekle_vardiya_adi_normalize_edilir(client, yetkili_header):
    """Baş/son boşluk temizlenmeli, büyük harfe çevrilmeli (bkz.
    main.py::_vardiya_adi_normalize) -- arayüz A/B/C/D önerir ama alan
    serbest metindir."""
    import uuid
    kullanici_adi = f"vardiya-normalize-{uuid.uuid4().hex[:10]}"
    r = client.post("/kullanicilar", json={
        "kullanici_adi": kullanici_adi, "parola": "GucluParola123!", "rol": "güvenlik",
        "vardiya_adi": "  a  ",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["vardiya_adi"] == "A"


def test_kullanici_ekle_vardiya_adi_gonderilmezse_none_doner(client, yetkili_header):
    """Varsayılan: vardiya_adi hiç gönderilmezse hesap bağımsız kalır (eski/
    varsayılan davranış -- yalnızca KENDİ oturumlarını görür)."""
    import uuid
    kullanici_adi = f"vardiya-yok-{uuid.uuid4().hex[:10]}"
    r = client.post("/kullanicilar", json={
        "kullanici_adi": kullanici_adi, "parola": "GucluParola123!", "rol": "güvenlik",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["vardiya_adi"] is None


def test_kullanici_guncelle_vardiya_adi_atanir_ve_kaldirilir(client, yetkili_header):
    """`kullanici_guncelle`: None = değiştirme; boş string (normalize
    sonrası) = kaldır; dolu string = ata (bkz. schemas.KullaniciGuncelle.
    vardiya_adi docstring'i)."""
    guvenlik_id, _ = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)

    # Boş PUT (vardiya_adi göndermeden) -- None kalmalı.
    r0 = client.put(f"/kullanicilar/{guvenlik_id}", json={}, headers=yetkili_header)
    assert r0.status_code == 200, r0.text
    assert r0.json()["vardiya_adi"] is None

    r1 = client.put(f"/kullanicilar/{guvenlik_id}", json={"vardiya_adi": " b "}, headers=yetkili_header)
    assert r1.status_code == 200, r1.text
    assert r1.json()["vardiya_adi"] == "B"

    r2 = client.put(f"/kullanicilar/{guvenlik_id}", json={"vardiya_adi": "   "}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["vardiya_adi"] is None, "boş string (normalize sonrası) ataması KALDIRMALI"


def test_vardiya_grubu_paylasimli_gorunurluk_farkli_hesaplar_arasinda(client, yetkili_header, temiz_vardiya_oturumlari):
    """Ana özellik: AYNI vardiya adına ("A") atanmış, birbirinden BAĞIMSIZ
    iki güvenlik hesabı (ör. Ana Nizamiye + Lojman Nizamiye) birbirinin
    vardiya penceresindeki kayıtları görebilmeli -- kullanıcı talebi:
    "Ana nizamiyeden bülent kontrol ettiğinde Lojman A geçişlerini de
    görebilecek." Farklı ("B") bir gruba atanmış üçüncü bir hesap ise
    GÖREMEMELİ."""
    _, ana_a_header = _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "A")
    _, lojman_a_header = _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "A")

    # "lojman-A" hesabının oturumu AÇIKKEN oluşan bir kayıt.
    r = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 VG 01", "kamera_id": "LOJMAN-KAM", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r.status_code == 200, r.text

    # "B" grubu kayıttan SONRA nöbete gelir. DÜZELTME (2026-10-12): önceden B de
    # kayıttan ÖNCE giriş yapıyordu; o zaman kayıt anında B de nöbette olur ve
    # tasarım gereği (aynı anda birden çok vardiya açık olabilir, kayıt hepsinin
    # penceresine düşer -- bkz. main.py::_kayitlarin_vardiya_adlarini_ekle) kaydı
    # görür; test ilk commit'ten beri bu yüzden kırmızıydı.
    _, b_header = _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "B")

    # AYNI ("A") gruptaki diğer hesap (farklı fiziksel nokta) bu kaydı görmeli.
    r_ana = client.get("/kayitlar", params={"plaka": "34 VG 01"}, headers=ana_a_header)
    assert r_ana.status_code == 200, r_ana.text
    assert len(r_ana.json()) == 1, "aynı vardiya grubundaki BAŞKA bir hesap bu kaydı görebilmeli"

    # FARKLI ("B") gruptaki hesap GÖREMEMELİ.
    r_b = client.get("/kayitlar", params={"plaka": "34 VG 01"}, headers=b_header)
    assert r_b.status_code == 200, r_b.text
    assert r_b.json() == [], "farklı vardiya grubundaki bir hesap bu kaydı GÖRMEMELİ"


def test_kayitlar_vardiya_adi_filtresi_dogru_kayitlari_getirir(client, yetkili_header, temiz_vardiya_oturumlari):
    """Kayıtlar ekranındaki "Vardiya" filtresi (rol ne olursa olsun
    çağrılabilir, bkz. main.py::_vardiya_adi_filtresi_uygula) -- "Tüm
    Güvenlik Personeli kayıtlar ekranından A B C D Vardiyalarında geçen
    araçları filtreleyip ... arayabilsin" talebini doğrular."""
    _, a_header = _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "A")

    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 VG 02", "kamera_id": "KAM-1", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text

    # Yönetici (filtresiz görünürlük) "A" filtresini uygularsa yalnızca bu kaydı görmeli.
    r_a = client.get("/kayitlar", params={"plaka": "34 VG 02", "vardiya_adi": "a"}, headers=yetkili_header)
    assert r_a.status_code == 200, r_a.text
    assert len(r_a.json()) == 1, "küçük harfle gönderilse bile normalize edilip eşleşmeli"
    assert r_a.json()[0]["vardiya_adi"] == "A"

    # Hiç kullanılmayan bir vardiya adı -- GÜVENLİ TARAF: boş liste döner.
    r_c = client.get("/kayitlar", params={"plaka": "34 VG 02", "vardiya_adi": "C"}, headers=yetkili_header)
    assert r_c.status_code == 200, r_c.text
    assert r_c.json() == []

    # Filtre uygulanmadan (vardiya_adi yok) da kayıt görünmeli VE "Vardiya" sütunu dolu olmalı.
    r_tumu = client.get("/kayitlar", params={"plaka": "34 VG 02"}, headers=yetkili_header)
    assert r_tumu.status_code == 200, r_tumu.text
    assert r_tumu.json()[0]["vardiya_adi"] == "A"
    del a_header  # yalnızca hesabı oluşturmak için gerekliydi


def test_kayitlar_vardiya_adi_filtresi_guvenlik_hesabi_kendi_disindaki_vardiyayi_da_bulur(client, yetkili_header, temiz_vardiya_oturumlari):
    """GERÇEK ÜRETİMDE BULUNAN HATA (2026-09-22, ekran görüntüleriyle
    bildirildi): yukarıdaki test (test_kayitlar_vardiya_adi_filtresi_dogru_
    kayitlari_getirir) bu filtreyi YALNIZCA kısıtlamasız bir `yetkili_header`
    (yönetici) ile test ediyordu -- bu rol için _guvenlik_kayit_filtresi_
    uygula zaten no-op olduğundan, testin kendisi asıl üretim hatasını hiç
    yakalayamıyordu. Gerçek hata SADECE bir GÜVENLİK hesabı KENDİ vardiyası
    DIŞINDA bir vardiyayı bu filtreyle ararsa ortaya çıkıyordu: kendi vardiya
    penceresi kısıtlaması ile "Vardiya" filtresi ANDlanıyor, iki farklı
    vardiyanın pencereleri çakışmadığı için sonuç HER ZAMAN boş dönüyordu --
    kullanıcı raporu tam olarak buydu ("A" hesabı "D" filtresini seçince
    "Kayıt bulunamadı", plaka yazsa bile).

    Bu test doğrudan o senaryoyu kurar: "A" vardiyasındaki bir güvenlik
    hesabı, "D" vardiyasının oturumu SIRASINDA oluşmuş bir kaydı, hem
    plakasız HEM DE plaka ile (kullanıcının bildirdiği ikinci belirti) "D"
    filtresiyle bulabilmeli; kendi ("A") vardiyasını filtrelerken ise o
    kaydı GÖRMEMELİ (çapraz filtre sınırsız bir görünürlük açığına
    dönüşmemeli, yalnızca SEÇİLEN vardiyayı göstermeli)."""
    _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "D")  # "D" oturumunu açar

    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 XVD 01", "kamera_id": "KAM-1", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text
    # "A" kayıttan SONRA nöbete gelir (kayıt yalnızca "D" penceresinde). DÜZELTME
    # (2026-10-12): önceden A kayıttan ÖNCE giriş yapıyordu; kayıt o zaman tasarım
    # gereği "A/D" etiketi alıp A'nın kendi penceresine de düşüyordu.
    _, a_header = _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "A")

    # "A" hesabı, "D" filtresiyle (plakasız) bu kaydı bulabilmeli.
    r_d_plakasiz = client.get("/kayitlar", params={"vardiya_adi": "D"}, headers=a_header)
    assert r_d_plakasiz.status_code == 200, r_d_plakasiz.text
    assert any(k["plaka_no"] == "34 XVD 01" for k in r_d_plakasiz.json()), (
        "güvenlik hesabı KENDİ vardiyası dışındaki bir vardiyayı filtreleyince "
        "boş dönmemeli -- iki filtre birbirini ANDlamamalı"
    )

    # AYNI şey plaka filtresiyle BİRLİKTE de çalışmalı (kullanıcının ikinci belirtisi).
    r_d_plakali = client.get(
        "/kayitlar", params={"plaka": "34 XVD 01", "vardiya_adi": "D"}, headers=a_header,
    )
    assert r_d_plakali.status_code == 200, r_d_plakali.text
    assert len(r_d_plakali.json()) == 1
    assert r_d_plakali.json()[0]["vardiya_adi"] == "D"

    # Sayfalama sayacı (/kayitlar/sayfa-bilgisi) da AYNI şekilde tutarlı olmalı.
    r_sayfa = client.get(
        "/kayitlar/sayfa-bilgisi", params={"plaka": "34 XVD 01", "vardiya_adi": "D"}, headers=a_header,
    )
    assert r_sayfa.status_code == 200, r_sayfa.text
    assert r_sayfa.json()["toplam"] == 1

    # Sınırsız bir görünürlük açığı DEĞİL: kendi ("A") vardiyasıyla filtrelerken bu kayıt GÖRÜNMEMELİ.
    r_a = client.get(
        "/kayitlar", params={"plaka": "34 XVD 01", "vardiya_adi": "A"}, headers=a_header,
    )
    assert r_a.status_code == 200, r_a.text
    assert r_a.json() == []


def test_disa_aktar_pdf_kayit_detay_vardiya_adi_filtresiyle_baska_vardiyadan_izin_verir(client, yetkili_header, temiz_vardiya_oturumlari):
    """İkinci, ilişkili GERÇEK ÜRETİM hatası: yukarıdaki listede "D" filtresiyle
    görünür hale gelen bir kaydı, kullanıcı satırdaki "PDF indir" düğmesiyle
    indirmeye çalışınca (bkz. app.js::kayitPdfIndir, artık aynı filtre
    değerini bu uca da iletiyor) HÂLÂ 403 alıyordu -- çünkü tekil kayıt
    görünürlüğü (_guvenlik_kayit_gorunur_mu) `vardiya_adi` parametresini hiç
    bilmiyor, yalnızca kullanıcının KENDİ vardiya penceresine bakıyordu.
    `test_disa_aktar_pdf_kayit_detay_vardiya_disinda_403_doner` bu ucun
    varsayılan (parametre olmadan) davranışının BOZULMADIĞINI zaten
    doğruluyor; bu test yeni `vardiya_adi` parametresinin gerçekten izin
    verdiğini doğrular."""
    _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "D")  # "D" oturumunu açar

    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 XVD 02", "kamera_id": "KAM-1", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text
    # "A" kayıttan SONRA nöbete gelir (kayıt yalnızca "D" penceresinde). DÜZELTME
    # (2026-10-12): önceden A kayıttan ÖNCE giriş yapıyordu; kayıt o zaman tasarım
    # gereği "A/D" etiketi alıp A'nın kendi penceresine de düşüyordu.
    _, a_header = _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "A")
    r2 = client.get("/kayitlar", params={"plaka": "34 XVD 02", "vardiya_adi": "D"}, headers=a_header)
    kayit_id = r2.json()[0]["id"]

    # `vardiya_adi` OLMADAN hâlâ 403 (varsayılan/eski davranış korunuyor).
    r3 = client.get(f"/disa-aktar/pdf/kayit/{kayit_id}", headers=a_header)
    assert r3.status_code == 403, r3.text

    # `vardiya_adi=D` İLE artık izin verilmeli (listede zaten görünüyordu).
    r4 = client.get(f"/disa-aktar/pdf/kayit/{kayit_id}", params={"vardiya_adi": "D"}, headers=a_header)
    assert r4.status_code == 200, r4.text


def test_plaka_analizinde_vardiya_adi_alani_dolar(client, yetkili_header, temiz_vardiya_oturumlari):
    """"plaka arayınca karşısına kimin vardiyasında girip çıktığı
    gözükebilsin" talebi -- bkz. main.py::plaka_analiz, son_kayitlar[].
    vardiya_adi."""
    _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "D")
    r1 = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 VG 03", "kamera_id": "KAM-1", "yon": "giris", "guven_skoru": 0.99,
    })
    assert r1.status_code == 200, r1.text
    r2 = client.get("/kayitlar/analiz/34 VG 03", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    son_kayitlar = r2.json()["son_kayitlar"]
    assert len(son_kayitlar) == 1
    assert son_kayitlar[0]["vardiya_adi"] == "D"


def test_vardiya_otomatik_kapama_8_saati_asan_acik_oturumu_kapatir(client, yetkili_header):
    """"A B C D vardiyaları 8 saat bazlı çalışmakta yani vardiya amiri
    çıkış yapmayı unutsa bile giriş saatinden 8 saat sonra otomatik çıkış
    yapılsın" -- bkz. main.py::_vardiya_otomatik_kapama_calistir. Giriş
    zamanı elle 9 saat geriye alınarak "unutulmuş, süresi geçmiş" bir açık
    oturum simüle edilir; 7 saat önce açılmış bir oturum ise HENÜZ
    kapanmamalı."""
    from backend.database import SessionLocal
    from backend import models as _models

    guvenlik_id, _ = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
    db = SessionLocal()
    try:
        oturum = db.query(_models.VardiyaOturumu).filter(
            _models.VardiyaOturumu.kullanici_id == guvenlik_id
        ).first()
        assert oturum is not None and oturum.cikis_zamani is None
        gercek_giris = datetime.now() - timedelta(hours=9)
        oturum.giris_zamani = gercek_giris
        db.commit()

        guvenlik_id2, _ = _rbac_guvenlik_kullanici_olustur(client, yetkili_header)
        oturum2 = db.query(_models.VardiyaOturumu).filter(
            _models.VardiyaOturumu.kullanici_id == guvenlik_id2
        ).first()
        oturum2.giris_zamani = datetime.now() - timedelta(hours=7)
        db.commit()

        kapatilan = pts_main._vardiya_otomatik_kapama_calistir(db)
        assert kapatilan == 1, "yalnızca 8 saati AŞAN oturum kapatılmalı"

        db.refresh(oturum)
        db.refresh(oturum2)
        assert oturum.cikis_zamani is not None, "9 saat önce açılmış oturum 8 saat sınırını aştığı için kapanmalı"
        assert oturum.cikis_zamani == gercek_giris + timedelta(hours=8), (
            "çıkış zamanı ŞİMDİ değil, giriş+8 saat olarak ayarlanmalı"
        )
        assert oturum2.cikis_zamani is None, "7 saat önce açılmış oturum HENÜZ 8 saati aşmadığı için kapanmamalı"
    finally:
        db.close()


# ------------------------------------------------------------------
# "Kişiler" ekranı — geçiş özeti (ilk/son geçiş, son not, yetkisiz kırmızı)
# ------------------------------------------------------------------
# 2026-09-22 kullanıcı isteği: "bu ekrana aracın sisteme kayıtlara ilk giriş
# tarihi eklensin. son güncel geçiş tarihi ve saati eklensin. Not ekleyen
# Personel veya vardiyanın da bilgisi yazılsın istiyorum. yetkisiz araç
# olduğunda kırmızı ile belirtilsin yetkili ve personel araçları mavi olarak
# kalabilir." (bkz. backend/main.py::_kisilerin_gecis_ozetini_ekle,
# frontend/app.js::kisileriYukle).

def test_kisiler_listesinde_ilk_son_gecis_ve_not_bilgisi_dogru_hesaplanir(client, yetkili_header):
    """Bir kişinin BİRDEN FAZLA geçiş kaydı varsa: ilk_gecis en ESKİ kaydın,
    son_gecis/son_yetki_durumu/son_not_metni/son_not_ekleyen ise en YENİ
    kaydın (tarih_saat'e göre) bilgilerini yansıtmalı -- oluşturulma sırasına
    göre değil. Ayrıca son geçişi "yetkisiz" olan bir kişi, panelde kırmızı
    işaretlenebilsin diye bu durumu (son_yetki_durumu) döndürmeli."""
    from backend.database import SessionLocal
    from backend import models

    plaka = "77GECOZET1"
    r = client.post("/kisiler", json={
        "ad_soyad": "Geçiş Özeti Testi", "plaka_no": plaka, "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kisi_id = r.json()["id"]

    db = SessionLocal()
    try:
        # Bilerek TERS sırada ekleniyor (önce "son", sonra "ilk") ki test
        # yanlışlıkla "en son eklenen satır" gibi bir sıraya değil, GERÇEKTEN
        # tarih_saat'e göre en yeni/en eski olana baksın.
        son_kayit = models.Kayit(
            plaka_no=plaka, kamera_id="TEST-OZET", yon="giris",
            yetki_durumu="yetkisiz", kisi_id=kisi_id,
            not_metni="kargo teslimatı", duzenleyen="guvenlik1",
            tarih_saat=datetime(2026, 9, 22, 9, 35, 0),
        )
        ilk_kayit = models.Kayit(
            plaka_no=plaka, kamera_id="TEST-OZET", yon="giris",
            yetki_durumu="yetkili", kisi_id=kisi_id,
            tarih_saat=datetime(2026, 1, 5, 8, 30, 0),
        )
        db.add_all([son_kayit, ilk_kayit])
        db.commit()
    finally:
        db.close()

    r2 = client.get("/kisiler", params={"arama": plaka}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    veri = next(k for k in r2.json() if k["id"] == kisi_id)
    assert veri["ilk_gecis"].startswith("2026-01-05"), veri["ilk_gecis"]
    assert veri["son_gecis"].startswith("2026-09-22"), veri["son_gecis"]
    assert veri["son_yetki_durumu"] == "yetkisiz"
    assert veri["son_not_metni"] == "kargo teslimatı"
    assert veri["son_not_ekleyen"] == "guvenlik1"

    # Tekil kayıt uç noktası (GET /kisiler/{id}) da AYNI özeti dönmeli.
    r3 = client.get(f"/kisiler/{kisi_id}", headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["son_yetki_durumu"] == "yetkisiz"


def test_kisiler_listesinde_gecis_kaydi_olmayan_kisi_icin_ozet_alanlari_none_doner(client, yetkili_header):
    """Henüz hiç kapıdan geçmemiş (yeni eklenmiş) bir kişi için özet alanları
    hata fırlatmadan None dönmeli."""
    r = client.post("/kisiler", json={
        "ad_soyad": "Hiç Geçmemiş Kişi", "plaka_no": "77HICGECIS", "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kisi_id = r.json()["id"]

    r2 = client.get(f"/kisiler/{kisi_id}", headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    assert veri["ilk_gecis"] is None
    assert veri["son_gecis"] is None
    assert veri["son_yetki_durumu"] is None
    assert veri["son_not_metni"] is None
    assert veri["son_not_ekleyen"] is None


def test_kisiler_listesinde_ek_plakanin_gecisleri_de_ozete_dahil_olur(client, yetkili_header):
    """Bir kişinin ANA plakası dışında ek plakaları da olabilir (çoklu araç
    desteği). Kayit.kisi_id, tespit anında kişinin TÜM plakalarıyla eşleşen
    geçişleri zaten bu foreign key ile bağladığı için (bkz.
    _yetki_kontrol_et), ek plakadan gelen bir geçiş de İLK/SON GEÇİŞ özetine
    yansımalı -- yalnızca ana plaka_no ile string eşleştirme yapılıyor
    olsaydı bu kayıt sessizce atlanırdı."""
    from backend.database import SessionLocal
    from backend import models

    r = client.post("/kisiler", json={
        "ad_soyad": "Çoklu Araç Testi", "plaka_no": "77EKPLAKA1", "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kisi_id = r.json()["id"]

    r2 = client.post(f"/kisiler/{kisi_id}/plakalar", json={"plaka_no": "77EKPLAKA2"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text

    db = SessionLocal()
    try:
        ek_plaka_kaydi = models.Kayit(
            plaka_no="77EKPLAKA2", kamera_id="TEST-OZET", yon="giris",
            yetki_durumu="yetkili", kisi_id=kisi_id,
            tarih_saat=datetime(2026, 6, 1, 12, 0, 0),
        )
        db.add(ek_plaka_kaydi)
        db.commit()
    finally:
        db.close()

    r3 = client.get(f"/kisiler/{kisi_id}", headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["son_gecis"].startswith("2026-06-01"), (
        "ek plakadan gelen geçiş, geçiş özetine yansımadı"
    )


# ------------------------------------------------------------------
# Misafir adı (misafir_adi) ve kişi eşleştirmesi görünürlüğü (kisi_adi)
# (2026-09-22 kullanıcı geri bildirimi): "gelen tüm araçların bu ekranda
# misafirse de isim soyisimlerini kaydetmek için bir sütun'a daha ihtiyacım
# var bir de bu son eklemiş olduğum patch ile kişi eşleştirmesi Örn: Hasan
# ÇETİN seçtim fakat herhangi bir yerde gözükmüyor olduğu"
# ------------------------------------------------------------------

def test_kayit_ekle_misafir_adi_kaydeder_ve_dondurur(client, operator_header):
    """POST /kayitlar ile gönderilen misafir_adi kalıcı olarak saklanmalı ve
    KayitCevap içinde geri dönmeli -- kisi_id atanmamış (Kişi tablosuna
    bağlı olmayan) bir misafir geçişi için tek isim kaynağı budur."""
    r = client.post("/kayitlar", json={
        "plaka_no": "34 MSF 01", "kamera_id": "TEST", "yon": "giris",
        "misafir_adi": "Ahmet Yılmaz",
    }, headers=operator_header)
    assert r.status_code == 200, r.text
    veri = r.json()
    assert veri["misafir_adi"] == "Ahmet Yılmaz"
    # Kişiye bağlı olmadığı için kisi_adi bu kayıtta boş kalmalı.
    assert veri["kisi_adi"] is None


def test_kayit_duzenle_misafir_adi_gunceller(client, operator_header):
    """PATCH /kayitlar/{id} ile misafir_adi, not_metni ile AYNI şekilde
    (yalnızca gönderildiğinde) güncellenebilmeli."""
    r = client.post("/kayitlar", json={"plaka_no": "34 MSF 02", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    assert r.status_code == 200, r.text
    kayit_id = r.json()["id"]
    assert r.json()["misafir_adi"] is None

    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"misafir_adi": "Mehmet Demir"}, headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["misafir_adi"] == "Mehmet Demir"

    # Boş string gönderilirse (kullanıcı alanı temizlerse) None'a dönmeli --
    # not_metni'nin aynı davranışıyla tutarlı (bkz. kayit_duzenle'deki
    # `.strip() or None`).
    r3 = client.patch(f"/kayitlar/{kayit_id}", json={"misafir_adi": "   "}, headers=operator_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["misafir_adi"] is None


def test_kayit_duzenle_kisi_eslestirince_kisi_adi_listede_ve_analizde_gorunur(client, operator_header, yetkili_header):
    """Kök neden testi -- kullanıcının tam olarak yaşadığı senaryo:
    "Kayıt Düzenle" ekranından bir kayda "Kişi eşleştirmesi" (kisi_id) ile
    kayıtlı bir kişi bağlanınca, o kişinin adı (kisi_adi) hem GET /kayitlar
    (Kayıtlar ana tablosu) hem de GET /kayitlar/analiz/{plaka} (Plaka
    Analizi geçmiş tablosu) yanıtlarında görünmeli -- daha önce HİÇBİRİNDE
    görünmüyordu (bkz. main.py::_kayitlara_kisi_adini_ekle)."""
    rk = client.post("/kisiler", json={
        "ad_soyad": "Hasan ÇETİN", "plaka_no": "34 HSC 09", "tip": "abone",
    }, headers=yetkili_header)
    assert rk.status_code == 200, rk.text
    kisi_id = rk.json()["id"]

    r = client.post("/kayitlar", json={"plaka_no": "34 MSF 03", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    assert r.status_code == 200, r.text
    kayit_id = r.json()["id"]
    assert r.json()["kisi_adi"] is None

    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"kisi_id": kisi_id}, headers=operator_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["kisi_adi"] == "Hasan ÇETİN"

    # GET /kayitlar (Kayıtlar ana tablosu) -- kişi eşleştirmesi burada da
    # görünmeli.
    r3 = client.get("/kayitlar", params={"arama": "34 MSF 03"}, headers=yetkili_header)
    assert r3.status_code == 200, r3.text
    kayit_listede = next(k for k in r3.json() if k["id"] == kayit_id)
    assert kayit_listede["kisi_adi"] == "Hasan ÇETİN", (
        "Kişi eşleştirmesi yapılan kaydın adı Kayıtlar tablosunda görünmüyor"
    )

    # GET /kayitlar/analiz/{plaka} (Plaka Analizi geçmiş tablosu) -- aynı
    # bilgi burada da (son_kayitlar içinde) görünmeli.
    r4 = client.get("/kayitlar/analiz/34 MSF 03", headers=operator_header)
    assert r4.status_code == 200, r4.text
    analiz_kaydi = next(k for k in r4.json()["son_kayitlar"] if k["id"] == kayit_id)
    assert analiz_kaydi["kisi_adi"] == "Hasan ÇETİN", (
        "Kişi eşleştirmesi yapılan kaydın adı Plaka Analizi tablosunda görünmüyor"
    )


def test_kayit_duzenle_kisi_id_temizlenince_kisi_adi_kaybolur_misafir_adi_kalir(client, operator_header, yetkili_header):
    """Bir kayıttaki kişi eşleştirmesi kaldırılırsa (kisi_id_temizle=True),
    kisi_adi de kaybolmalı -- ama aynı kayda ayrıca girilmiş misafir_adi
    (varsa) etkilenmemeli, çünkü ikisi ayrı alanlardır."""
    rk = client.post("/kisiler", json={
        "ad_soyad": "Geçici Eşleşme", "plaka_no": "34 GEC 10", "tip": "abone",
    }, headers=yetkili_header)
    kisi_id = rk.json()["id"]

    r = client.post("/kayitlar", json={
        "plaka_no": "34 MSF 04", "kamera_id": "TEST", "yon": "giris",
        "misafir_adi": "Yedek İsim",
    }, headers=operator_header)
    kayit_id = r.json()["id"]

    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"kisi_id": kisi_id}, headers=operator_header)
    assert r2.json()["kisi_adi"] == "Geçici Eşleşme"

    r3 = client.patch(f"/kayitlar/{kayit_id}", json={"kisi_id_temizle": True}, headers=operator_header)
    assert r3.status_code == 200, r3.text
    assert r3.json()["kisi_adi"] is None
    assert r3.json()["misafir_adi"] == "Yedek İsim"


def test_kayit_duzenle_yaniti_liste_uc_noktalariyla_tutarlidir(client, operator_header, yetkili_header):
    """KÖK NEDEN TESTİ (2026-09-22 kullanıcı geri bildirimi, ekran
    görüntüleriyle): "bu ekran şimdi not ve isim ekledim ekranı kapatıp
    açmadan güncellenmiyor". Frontend artık PATCH /kayitlar/{id} yanıtını
    sonKayitlarCache'e DOĞRUDAN yazıyor (bkz. app.js::
    _kayitCacheYerindeGuncelle) -- bu yüzden bu uç noktanın yanıtı, GET
    /kayitlar (liste) yanıtıyla TUTARLI olmalı, yani kisi_adi/vardiya_adi
    gibi hesaplanan alanları da içermeli. Öncesinde kayit_duzenle çıplak
    ORM nesnesini dönüyordu ve bu alanlar hep None geliyordu -- kullanıcı
    aynı kaydı tekrar açana kadar (ya da sayfayı tam yenileyene kadar)
    kişi eşleştirmesinin adını hiç göremiyordu."""
    rk = client.post("/kisiler", json={
        "ad_soyad": "Tutarlılık Testi", "plaka_no": "34 TUT 01", "tip": "abone",
    }, headers=yetkili_header)
    kisi_id = rk.json()["id"]

    r = client.post("/kayitlar", json={"plaka_no": "34 TUT 02", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    kayit_id = r.json()["id"]

    # TEK bir PATCH çağrısında hem kişi eşleştirmesi HEM not/misafir_adi --
    # yanıt (bir sonraki liste yenilemesini beklemeden) hepsini içermeli.
    r2 = client.patch(f"/kayitlar/{kayit_id}", json={
        "kisi_id": kisi_id, "not_metni": "kapıda bekliyor", "misafir_adi": "Yedek İsim",
    }, headers=operator_header)
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    assert veri["kisi_adi"] == "Tutarlılık Testi", (
        "PATCH yanıtı kişi eşleştirmesinin adını içermiyor -- kullanıcı "
        "ekranı kapatıp açana kadar bunu göremez"
    )
    assert veri["not_metni"] == "kapıda bekliyor"
    assert veri["misafir_adi"] == "Yedek İsim"


# ------------------------------------------------------------------
# 2026-09-22 kod incelemesi: proaktif iyileştirme turu -- silme sonrası
# kalan sorunlar için ek testler.
# ------------------------------------------------------------------

def test_kayit_plaka_no_15_karakterden_uzunsa_temiz_422_doner(client, operator_header):
    """KÖK NEDEN TESTİ: KayitManuel.plaka_no önceden uzunluk sınırı
    taşımıyordu -- gerçek üretim ortamı SQL Server'da (NVARCHAR(15)) bunun
    yerine opak bir veritabanı hatası (500) oluşurdu. Artık pydantic
    seviyesinde temiz bir 422 dönmeli."""
    r = client.post("/kayitlar", json={
        "plaka_no": "A" * 16, "kamera_id": "TEST", "yon": "giris",
    }, headers=operator_header)
    assert r.status_code == 422, r.text


def test_kayit_ekle_gecersiz_yon_422_doner(client, operator_header):
    r = client.post("/kayitlar", json={
        "plaka_no": "34 ABC 123", "kamera_id": "TEST", "yon": "IN",
    }, headers=operator_header)
    assert r.status_code == 422, r.text


def test_kayit_duzenle_plaka_no_15_karakterden_uzunsa_temiz_422_doner(client, operator_header):
    r = client.post("/kayitlar", json={"plaka_no": "34 UZN 01", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    kayit_id = r.json()["id"]
    r2 = client.patch(f"/kayitlar/{kayit_id}", json={"plaka_no": "B" * 16}, headers=operator_header)
    assert r2.status_code == 422, r2.text


def test_kayit_ekle_manuel_yaniti_kisi_adini_hemen_icerir(client, operator_header, yetkili_header):
    """TUTARLILIK TESTİ: bir kişinin plakasıyla manuel kayıt eklendiğinde
    (kisi_id backend'de otomatik atanır), POST /kayitlar yanıtı GET
    /kayitlar ile TUTARLI olarak kisi_adi'yı hemen içermeli -- önceden
    _kayit_olustur_ve_bildir bu alanı hiç doldurmadan çıplak kayıt
    dönüyordu."""
    client.post("/kisiler", json={
        "ad_soyad": "Manuel Kayıt Testi", "plaka_no": "34 MKT 01", "tip": "abone",
    }, headers=yetkili_header)
    r = client.post("/kayitlar", json={"plaka_no": "34 MKT 01", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["kisi_adi"] == "Manuel Kayıt Testi"
    assert r.json()["yetki_durumu"] == "yetkili"


def test_kisi_ekle_ve_guncelle_yaniti_gecis_ozetini_hemen_icerir(client, operator_header, yetkili_header):
    """TUTARLILIK TESTİ: kisi_ekle/kisi_guncelle de kayit_duzenle'deki AYNI
    kök nedenle (bkz. _kisilerin_gecis_ozetini_ekle) ilk_gecis/son_gecis
    gibi hesaplanan alanları önceden hiç doldurmuyordu. Önce geçmiş bir
    geçiş kaydı (kisi henüz yokken "yetkisiz" olarak) oluşturulup, kişi
    eklenince _gecmis_kayitlari_kisiye_bagla onu otomatik bağlıyor -- yanıt
    bunu HEMEN yansıtmalı."""
    plaka = "34 GOZ 01"
    client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST", "yon": "giris"},
                headers=operator_header)

    r = client.post("/kisiler", json={
        "ad_soyad": "Özet Testi", "plaka_no": plaka, "tip": "abone",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["son_gecis"] is not None, (
        "POST /kisiler yanıtı geçiş özetini içermiyor -- GET /kisiler ile tutarsız"
    )

    r2 = client.put(f"/kisiler/{r.json()['id']}", json={"aciklama": "güncellendi"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["son_gecis"] is not None, (
        "PUT /kisiler/{id} yanıtı geçiş özetini içermiyor -- GET /kisiler ile tutarsız"
    )


def test_plaka_yetki_kontrol_saat_kisitlamasi_bozuksa_yetkisiz_sayilir(yetkili_header, client):
    """GÜVENLİK KÖK NEDEN TESTİ (2026-09-22): _plaka_yetki_kontrol'deki saat
    kısıtlaması değerlendirmesi önceden `except Exception: pass` ile bir
    hata oluşursa sessizce "yetkili"ye düşüyordu -- bir erişim kontrol
    sistemi için TERS yönde bir hata (fail-open, "değerlendiremedim" ==
    "izin ver" gibi davranıyordu).

    Normal API/pydantic yollarıyla giris_saati_baslangic her zaman
    "^\\d{2}:\\d{2}$" ile doğrulandığından, ADİ bir string karşılaştırması
    (ör. "bozuk-deger" <= "09:35") Python'da ASLA TypeError fırlatmaz --
    yalnızca (yanlış ama) sessiz bir sonuç üretir, bu yüzden bu testin
    "doğru sebeple" geçtiğini garanti etmek için pydantic'i TAMAMEN
    atlayıp fonksiyonu doğrudan, alanı GERÇEKTEN karşılaştırılamaz bir
    tipe (int) ayarlanmış bir Kisi nesnesiyle çağırıyoruz -- bu, gerçek bir
    `'<=' not supported between instances of 'int' and 'str'` TypeError'ı
    tetikler ve except bloğunun fiilen çalıştığını doğrular (ileride bir
    toplu içe aktarma/manuel DB düzeltmesi yolunun pydantic'i atlayıp
    benzer bir tutarsız tip yazması ihtimaline karşı)."""
    from backend.database import SessionLocal
    from backend import models
    from backend.main import _plaka_yetki_kontrol

    plaka = "34 BOZUK1"
    r = client.post("/kisiler", json={
        "ad_soyad": "Bozuk Saat Testi", "plaka_no": plaka, "tip": "abone",
        "giris_saati_baslangic": "08:00", "giris_saati_bitis": "18:00",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kisi_id = r.json()["id"]

    db = SessionLocal()
    try:
        kisi = db.query(models.Kisi).filter(models.Kisi.id == kisi_id).first()
        # Yalnızca bellek-içi (commit edilmiyor) -- pydantic/DB tip
        # zorlamasını atlayıp GERÇEK bir karşılaştırma hatası üretmek için.
        kisi.giris_saati_baslangic = 12345
        yetki_durumu, _, _ = _plaka_yetki_kontrol(db, plaka)
        assert yetki_durumu == "yetkisiz", (
            "Saat kısıtlaması değerlendirilemediğinde (TypeError) sistem "
            "YANLIŞLIKLA yetkili verdi (fail-open)"
        )
    finally:
        db.rollback()
        db.close()


# ------------------------------------------------------------------
# 2026-09-23 kullanıcı geri bildirimi (birebir): "şu ekranda son
# geçişlerde tüm alarmlar okundu işaretle demeden son giriş yapan
# araçların ekranı açılmıyor onları da otomatik yapar mısın" -- yeni
# GET /kayitlar/{id} uç noktası için testler (bkz. main.py::kayit_getir
# ve app.js::olayDetayAc'in güncellenmiş sürümü).
# ------------------------------------------------------------------

def test_kayit_getir_tekil_yanit_liste_uc_noktalariyla_tutarlidir(client, operator_header, yetkili_header):
    """GET /kayitlar/{id} de (GET /kayitlar listesi ve PATCH /kayitlar/{id}
    gibi) kisi_adi hesaplanan alanını içermeli -- aksi halde frontend'in
    önbellek-dışı bu yeni geri düşüş (fallback) yolu, sonKayitlarCache
    içindeki normal girdilerden EKSİK bir obje üretir ve olayDetayAc'teki
    "İSİM" alanı sessizce '-' gösterir."""
    rk = client.post("/kisiler", json={
        "ad_soyad": "Tekil Getir Testi", "plaka_no": "34 TEK 01", "tip": "abone",
    }, headers=yetkili_header)
    assert rk.status_code == 200, rk.text
    kisi_id = rk.json()["id"]

    r = client.post("/kayitlar", json={"plaka_no": "34 TEK 01", "kamera_id": "TEST", "yon": "giris"},
                     headers=operator_header)
    assert r.status_code == 200, r.text
    kayit_id = r.json()["id"]

    r2 = client.get(f"/kayitlar/{kayit_id}", headers=operator_header)
    assert r2.status_code == 200, r2.text
    veri = r2.json()
    assert veri["id"] == kayit_id
    assert veri["kisi_adi"] == "Tekil Getir Testi", (
        "GET /kayitlar/{id} yanıtı kişi eşleştirmesinin adını içermiyor -- "
        "önbellekte olmayan bir kayıt için bu alan hep None gelirdi"
    )


def test_kayit_getir_var_olmayan_kayit_404_doner(client, operator_header):
    r = client.get("/kayitlar/999999999", headers=operator_header)
    assert r.status_code == 404, r.text


def test_kayit_getir_kamera_erisimi_kisitli_kullanici_icin_403_doner(client, yetkili_header, operator_header, kamera_erisim_test_kameralari):
    """KÖK NEDEN REGRESYON TESTİ: bu yeni uç nokta da (bkz.
    test_kamera_erisimi_id_ad_karisikligindan_etkilenmez'deki AYNI gerekçe)
    _guvenlik_kayit_gorunur_mu'yu kullanmalı -- ham kamera 'id'siyle DEĞİL,
    kamera 'ad'ıyla karşılaştırmalı, aksi halde kamera erişimi kısıtlı bir
    kullanıcı asla erişemeyeceği bir kaydı da görebilir/hiçbirini göremez."""
    lojman_id = kamera_erisim_test_kameralari["lojman"]
    lojman_ad = kamera_erisim_test_kameralari["lojman_ad"]
    ana_ad = kamera_erisim_test_kameralari["ana_ad"]

    r1 = client.post("/kayitlar", json={"plaka_no": "34 TEK 02", "kamera_id": lojman_ad, "yon": "giris"}, headers=operator_header)
    assert r1.status_code == 200, r1.text
    kayit_id_izinli = r1.json()["id"]
    r2 = client.post("/kayitlar", json={"plaka_no": "34 TEK 03", "kamera_id": ana_ad, "yon": "giris"}, headers=operator_header)
    assert r2.status_code == 200, r2.text
    kayit_id_izinsiz = r2.json()["id"]

    hedef = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "lojman-izleyici-tekil-getir", "izleyici")
    kid = _kullanici_id_bul(client, yetkili_header, "lojman-izleyici-tekil-getir")
    client.put(f"/kullanicilar/{kid}", json={"kamera_erisim_listesi": [lojman_id]}, headers=yetkili_header)

    assert client.get(f"/kayitlar/{kayit_id_izinli}", headers=hedef).status_code == 200
    assert client.get(f"/kayitlar/{kayit_id_izinsiz}", headers=hedef).status_code == 403


# ------------------------------------------------------------------
# /entegrasyonlar/arvento/webhook -- Arvento sürücü kimliği entegrasyonu
# (2026-09-23 kullanıcı isteği: "Arvento Sisteminde kimlik kartı ile aracın
# çalıştıran personelin ... bilgisi pts sistemine entegre edilmesini
# istiyorum ... o araç plaka tanıma sisteminden geçiş yaptığında direkt
# olarak aracı kullanan personel ismi ona göre güncellenecek.")
#
# NOT: bu dosya bu sandbox'ta fastapi/sqlalchemy KURULU OLMADIĞI için
# ÇALIŞTIRILAMIYOR (yalnızca py_compile ile sözdizimi doğrulanabiliyor) --
# bkz. oturumun standart notu. Testler yine de gerçek davranışı belgelemek
# ve ileride (gerçek ortamda) regresyona karşı koruma sağlamak için
# yazılıyor.
# ------------------------------------------------------------------

def test_arvento_webhook_anahtar_ayarliyken_basliksiz_401_doner(client, monkeypatch):
    monkeypatch.setenv("PTS_ARVENTO_ANAHTARI", "gizli-arvento-anahtari")
    r = client.post("/entegrasyonlar/arvento/webhook", json={"plaka": "34 ARV 01", "surucu_adi": "Test Sürücü"})
    assert r.status_code == 401, r.text


def test_arvento_webhook_dogru_basliktan_kabul_edilir(client, monkeypatch):
    monkeypatch.setenv("PTS_ARVENTO_ANAHTARI", "gizli-arvento-anahtari")
    r = client.post(
        "/entegrasyonlar/arvento/webhook",
        json={"plaka": "34 ARV 02", "surucu_adi": "Ahmet Yılmaz"},
        headers={"X-Arvento-Anahtari": "gizli-arvento-anahtari"},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"durum": "ok", "plaka_no": "34 ARV 02", "surucu_adi": "Ahmet Yılmaz"}


def test_arvento_webhook_anahtar_ayarli_degilse_basliksiz_de_kabul_edilir(client):
    """PTS_KAMERA_ANAHTARI ile AYNI desen: entegrasyon opsiyoneldir, anahtar
    ayarlanmadıysa uç nokta kimliksiz çalışmaya devam eder (bilinçli, bkz.
    main.py::_arvento_anahtari_uyarisi)."""
    r = client.post("/entegrasyonlar/arvento/webhook", json={"plaka": "34 ARV 03", "surucu_adi": "Test Sürücü"})
    assert r.status_code == 200, r.text


def test_arvento_webhook_plaka_alani_eksikse_422_doner(client):
    r = client.post("/entegrasyonlar/arvento/webhook", json={"surucu_adi": "Test Sürücü"})
    assert r.status_code == 422, r.text
    assert "plaka" in r.json()["detail"].lower()


def test_arvento_webhook_surucu_alani_eksikse_422_doner(client):
    r = client.post("/entegrasyonlar/arvento/webhook", json={"plaka": "34 ARV 04"})
    assert r.status_code == 422, r.text


def test_arvento_webhook_liste_govdesi_400_doner(client):
    """Gövde bir JSON nesnesi/obje değilse (ör. Arvento yanlışlıkla bir dizi
    gönderirse) net bir 400 dönmeli, sunucu hatasına düşmemeli."""
    r = client.post("/entegrasyonlar/arvento/webhook", json=[{"plaka": "34 ARV 05"}])
    assert r.status_code == 400, r.text


def test_arvento_webhook_alternatif_alan_adlarini_kabul_eder(client):
    """Arvento'nun gerçek gövde biçimi netleşmediği için yaygın alternatif
    alan adları da (İngilizce, camelCase) denenir -- bkz.
    main.py::_ARVENTO_PLAKA_ALANLARI/_ARVENTO_SURUCU_ALANLARI."""
    r = client.post("/entegrasyonlar/arvento/webhook", json={"plate": "34 ARV 06", "driverName": "Alt Alan Testi"})
    assert r.status_code == 200, r.text
    assert r.json() == {"durum": "ok", "plaka_no": "34 ARV 06", "surucu_adi": "Alt Alan Testi"}


def test_arvento_webhook_sonrasi_yeni_kayit_surucu_adini_otomatik_alir(client, operator_header):
    """ASIL ÖZELLİK: Arvento'dan gelen sürücü ataması, bu plaka için
    OLUŞTURULACAK BİR SONRAKİ geçiş kaydına otomatik işlenmeli -- kullanıcı
    isteğinin tam karşılığı."""
    r_webhook = client.post("/entegrasyonlar/arvento/webhook", json={"plaka": "34 ARV 07", "surucu_adi": "Mehmet Demir"})
    assert r_webhook.status_code == 200, r_webhook.text

    r_kayit = client.post("/kayitlar", json={"plaka_no": "34 ARV 07", "kamera_id": "TEST-ARVENTO", "yon": "giris"}, headers=operator_header)
    assert r_kayit.status_code == 200, r_kayit.text
    assert r_kayit.json()["surucu_adi"] == "Mehmet Demir"


def test_arvento_webhook_farkli_plakayi_etkilemez(client, operator_header):
    """Bir plaka için gelen Arvento ataması, BAŞKA bir plakanın kaydına
    sızmamalı."""
    r_webhook = client.post("/entegrasyonlar/arvento/webhook", json={"plaka": "34 ARV 08", "surucu_adi": "Yanlış Eşleşmemeli"})
    assert r_webhook.status_code == 200, r_webhook.text

    r_kayit = client.post("/kayitlar", json={"plaka_no": "34 ARV 09", "kamera_id": "TEST-ARVENTO-DIGER", "yon": "giris"}, headers=operator_header)
    assert r_kayit.status_code == 200, r_kayit.text
    assert r_kayit.json()["surucu_adi"] is None


def test_arvento_webhook_en_son_olay_kazanir(client, operator_header):
    """Aynı plaka için birden fazla Arvento olayı gelirse (ör. vardiya
    değişimi), bir sonraki geçiş kaydına EN SON gelen sürücü işlenmeli --
    bkz. models.ArventoSuruculuOlay'ın docstring'i (alinma_zamani'ya göre
    sıralama)."""
    plaka = "34 ARV 10"
    r1 = client.post("/entegrasyonlar/arvento/webhook", json={"plaka": plaka, "surucu_adi": "İlk Sürücü"})
    assert r1.status_code == 200, r1.text
    r2 = client.post("/entegrasyonlar/arvento/webhook", json={"plaka": plaka, "surucu_adi": "İkinci Sürücü"})
    assert r2.status_code == 200, r2.text

    r_kayit = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST-ARVENTO-SIRA", "yon": "giris"}, headers=operator_header)
    assert r_kayit.status_code == 200, r_kayit.text
    assert r_kayit.json()["surucu_adi"] == "İkinci Sürücü"


def test_arvento_webhook_surucu_adi_olmayan_kayit_disaktarma_listesinde_none_doner(client, operator_header):
    """Plaka Analizi ekranının (main.py::plaka_analiz) elle kurulan
    'son_kayitlar' sözlüğü de surucu_adi'yi içermeli -- kisi_adi ile daha
    önce yaşanan AYNI sınıf 'ORM sütunu var ama elle kurulan dict'te
    unutuldu' hatasının tekrarlanmadığını doğrular."""
    plaka = "34 ARV 11"
    client.post("/entegrasyonlar/arvento/webhook", json={"plaka": plaka, "surucu_adi": "Plaka Analizi Testi"})
    r_kayit = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST-ARVENTO-ANALIZ", "yon": "giris"}, headers=operator_header)
    assert r_kayit.status_code == 200, r_kayit.text

    r_analiz = client.get(f"/kayitlar/analiz/{plaka}", headers=operator_header)
    assert r_analiz.status_code == 200, r_analiz.text
    son_kayitlar = r_analiz.json()["son_kayitlar"]
    assert son_kayitlar, "son_kayitlar boş dönmemeli"
    assert son_kayitlar[0]["surucu_adi"] == "Plaka Analizi Testi"


# ------------------------------------------------------------------
# OTOMATİK KAYIT GÖRSELLERİ (2026-09-25, sistem taraması, Patch #104)
# ------------------------------------------------------------------

_KUCUK_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xdb\x00C\x00" + bytes([8] * 64) + b"\xff\xd9"
)


def test_ayni_saniyede_ayni_plakanin_iki_gorseli_birbirinin_uzerine_yazmaz(client, yetkili_header):
    """Eskiden dosya adı `PLAKA_unixsaniye.jpg` idi -- aynı saniyede aynı
    plakayı gönderen iki istek AYNI dosyaya yazıyordu (ikincisi birincinin
    fotoğrafını eziyordu; çapraz-kamera tekrarı olarak atlanınca da onu
    siliyordu)."""
    yollar = []
    for _ in range(2):
        r = client.post(
            "/kayitlar/otomatik",
            data={"plaka_no": "34 GRS 01", "kamera_id": "GORSEL-CAKISMA-KAM", "yon": "giris", "guven_skoru": 0.99},
            files={"gorsel": ("kare.jpg", _KUCUK_JPEG, "image/jpeg")},
        )
        assert r.status_code == 200, r.text
        yollar.append(r.json()["goruntu_yolu"])
    assert yollar[0] != yollar[1], "İki ayrı kayıt aynı görsel dosyasını paylaşmamalı"
    assert all(os.path.isfile(y) for y in yollar)


def test_capraz_kamera_tekrari_ilk_kaydin_fotografini_silmez(client, yetkili_header):
    r1 = client.post(
        "/kayitlar/otomatik",
        data={"plaka_no": "34 GRS 02", "kamera_id": "GRS-GIRIS", "yon": "giris", "guven_skoru": 0.99},
        files={"gorsel": ("kare.jpg", _KUCUK_JPEG, "image/jpeg")},
    )
    assert r1.status_code == 200, r1.text
    ilk_yol = r1.json()["goruntu_yolu"]

    r2 = client.post(
        "/kayitlar/otomatik",
        data={"plaka_no": "34 GRS 02", "kamera_id": "GRS-CIKIS", "yon": "cikis", "guven_skoru": 0.99},
        files={"gorsel": ("kare.jpg", _KUCUK_JPEG, "image/jpeg")},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["atlandi"] is True
    assert os.path.isfile(ilk_yol), "Çapraz kamera tekrarı, İLK kaydın fotoğrafını silmemeli"


def test_gorsel_diske_yazilamazsa_kayit_fotografsiz_olusur_ve_alarm_uretilir(client, yetkili_header, monkeypatch):
    import builtins

    gercek_open = builtins.open

    def _disk_dolu_open(yol, mod="r", *a, **kw):
        if "wb" in mod and str(yol).startswith(pts_main.GORUNTU_KLASORU):
            # Dosya oluşturulup yarım yazılmış gibi davran, sonra hata ver.
            with gercek_open(yol, "wb") as f:
                f.write(b"\xff\xd8yarim")
            raise OSError(28, "No space left on device")
        return gercek_open(yol, mod, *a, **kw)

    monkeypatch.setattr(pts_main, "open", _disk_dolu_open, raising=False)
    monkeypatch.setattr(pts_main, "_son_gorsel_yazma_alarm_zamani", 0.0)
    once = set(os.listdir(pts_main.GORUNTU_KLASORU))

    r = client.post(
        "/kayitlar/otomatik",
        data={"plaka_no": "34 DSK 01", "kamera_id": "DISK-DOLU-KAM", "yon": "giris", "guven_skoru": 0.99},
        files={"gorsel": ("kare.jpg", _KUCUK_JPEG, "image/jpeg")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["plaka_no"] == "34 DSK 01", "Geçiş kaydı fotoğraf yazılamasa bile oluşmalı"
    assert r.json()["goruntu_yolu"] is None
    assert set(os.listdir(pts_main.GORUNTU_KLASORU)) == once, "Yarım yazılmış dosya diskte kalmamalı"

    alarmlar = client.get("/alarmlar", headers=yetkili_header).json()
    assert any(a["alarm_tipi"] == "disk_hatasi" for a in alarmlar)


def test_kayit_olusturulamazsa_yetim_gorsel_dosyasi_kalmaz(client, monkeypatch):
    def _db_hatasi(*a, **kw):
        raise RuntimeError("veritabanına ulaşılamıyor")

    monkeypatch.setattr(pts_main, "_kayit_olustur_ve_bildir", _db_hatasi)
    once = set(os.listdir(pts_main.GORUNTU_KLASORU))
    with pytest.raises(RuntimeError):
        client.post(
            "/kayitlar/otomatik",
            data={"plaka_no": "34 YTM 01", "kamera_id": "YETIM-KAM", "yon": "giris", "guven_skoru": 0.99},
            files={"gorsel": ("kare.jpg", _KUCUK_JPEG, "image/jpeg")},
        )
    assert set(os.listdir(pts_main.GORUNTU_KLASORU)) == once, "Hiçbir kayda bağlanmayan görsel diskte kalmamalı"


# ------------------------------------------------------------------
# PERFORMANS PAKETİ (2026-09-25, Patch #106) -- kullanıcı: "pdf ve excel
# indirirken ... kayıtlarda araç arattığımda ... her an çökecekmiş gibi yavaş"
# ------------------------------------------------------------------

def test_disa_aktar_yetki_durumu_filtresini_uygular(client, yetkili_header):
    """Eskiden rapor uçları `yetki_durumu`nu yok sayıyordu: ekranda
    "Yetkisiz" filtresi seçiliyken alınan Excel TÜM kayıtları içeriyordu."""
    import io
    import openpyxl

    for yon in ("giris", "cikis"):
        r = client.post("/kayitlar", json={"plaka_no": "34 FLT 777", "kamera_id": "FILTRE-RAPOR", "yon": yon},
                        headers=yetkili_header)
        assert r.status_code == 200, r.text
    durumlar = {k["yetki_durumu"] for k in client.get("/kayitlar", params={"plaka": "34 FLT 777"}, headers=yetkili_header).json()}
    hedef = sorted(durumlar)[0]

    r = client.get("/disa-aktar/excel/kayitlar", params={"plaka": "34 FLT 777", "yetki_durumu": "bu_durum_yok"},
                   headers=yetkili_header)
    assert r.status_code == 200, r.text
    ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
    plakalar = [row[1] for row in ws.iter_rows(min_row=2, values_only=True) if row and row[1]]
    assert "34 FLT 777" not in plakalar, "yetki_durumu filtresi rapora uygulanmadı"

    r = client.get("/disa-aktar/excel/kayitlar", params={"plaka": "34 FLT 777", "yetki_durumu": hedef},
                   headers=yetkili_header)
    ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
    plakalar = [row[1] for row in ws.iter_rows(min_row=2, values_only=True) if row and row[1]]
    assert plakalar.count("34 FLT 777") == 2


def test_disa_aktar_uretilen_dosya_indirildikten_sonra_silinir(client, yetkili_header):
    once = set(os.listdir(pts_main.DISA_AKTAR_KLASORU))
    for yol in ("/disa-aktar/excel/kayitlar", "/disa-aktar/pdf/kayitlar", "/disa-aktar/excel/kisiler"):
        r = client.get(yol, headers=yetkili_header)
        assert r.status_code == 200, r.text
    assert set(os.listdir(pts_main.DISA_AKTAR_KLASORU)) <= once, \
        "Rapor dosyaları indirildikten sonra disa_aktarilanlar/ klasöründe birikmemeli"


def test_gorsel_kucuk_parametresiyle_kucuk_resim_doner(client, yetkili_header):
    import io
    from PIL import Image

    tampon = io.BytesIO()
    Image.new("RGB", (1920, 1080), (30, 60, 90)).save(tampon, format="JPEG", quality=90)
    r = client.post(
        "/kayitlar/otomatik",
        data={"plaka_no": "34 KCK 01", "kamera_id": "KUCUK-KAM", "yon": "giris", "guven_skoru": 0.99},
        files={"gorsel": ("kare.jpg", tampon.getvalue(), "image/jpeg")},
    )
    assert r.status_code == 200, r.text
    ad = os.path.basename(r.json()["goruntu_yolu"])

    tam = client.get(f"/goruntuler/{ad}", headers=yetkili_header)
    kucuk = client.get(f"/goruntuler/{ad}", params={"kucuk": 1}, headers=yetkili_header)
    assert tam.status_code == 200 and kucuk.status_code == 200
    assert Image.open(io.BytesIO(tam.content)).size == (1920, 1080)
    assert max(Image.open(io.BytesIO(kucuk.content)).size) <= 480
    assert "private" in kucuk.headers.get("cache-control", "")

    # Yol geçişi koruması küçük resim modunda da geçerli.
    assert client.get("/goruntuler/..%5Cmain.py", params={"kucuk": 1}, headers=yetkili_header).status_code in (400, 404)
    assert client.get(f"/goruntuler/{ad}", params={"kucuk": 1}).status_code == 401


def test_plaka_analiz_toplam_gecis_50_sinirina_takilmaz(client, operator_header):
    """Eskiden `toplam_gecis` = listelenen (en fazla 50) kayıt sayısıydı."""
    for i in range(53):
        r = client.post("/kayitlar", json={"plaka_no": "34 ELL 053", "kamera_id": "ELLI-KAM", "yon": "giris" if i % 2 else "cikis"},
                        headers=operator_header)
        assert r.status_code == 200, r.text
    v = client.get("/kayitlar/analiz/34 ELL 053", headers=operator_header).json()
    assert v["toplam_gecis"] == 53
    # Yanıttaki `son_kayitlar` listesi 15 satırla sınırlıdır (bkz. main.py::plaka_analiz
    # `kayitlar[:15]`); önceden test 50 bekliyordu (bayat).
    assert len(v["son_kayitlar"]) == 15


# ------------------------------------------------------------------
# OKUMA DOĞRULUĞU ARAÇLARI (2026-09-25, Patch #107)
# ------------------------------------------------------------------

def _otomatik_kayit(client, plaka, kamera, kare, farkli=1, yon="giris", harici_katkili=None):
    gonderi = {
        "plaka_no": plaka, "kamera_id": kamera, "yon": yon, "guven_skoru": 0.99,
        "dogrulama_kare_sayisi": kare, "farkli_okuma_sayisi": farkli,
    }
    if harici_katkili is not None:
        gonderi["harici_katkili"] = harici_katkili
    r = client.post("/kayitlar/otomatik", data=gonderi)
    assert r.status_code == 200, r.text
    assert "atlandi" not in r.json(), r.json()
    return r.json()


def test_kayitlar_dogrulama_filtresi_riskli_okumalari_getirir(client, yetkili_header):
    tek = _otomatik_kayit(client, "34 DGF 001", "DOGRULAMA-KAM-1", kare=1)
    kararsiz = _otomatik_kayit(client, "34 DGF 002", "DOGRULAMA-KAM-2", kare=9, farkli=3)
    saglam = _otomatik_kayit(client, "34 DGF 003", "DOGRULAMA-KAM-3", kare=12)
    manuel = client.post("/kayitlar", json={"plaka_no": "34 DGF 004", "kamera_id": "DOGRULAMA-KAM-4", "yon": "giris"},
                         headers=yetkili_header).json()

    def idler(deger):
        r = client.get("/kayitlar", params={"plaka": "34 DGF", "dogrulama": deger, "limit": 500}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        return {k["id"] for k in r.json()}

    assert tek["id"] in idler("tek_kare") and saglam["id"] not in idler("tek_kare")
    assert idler("kararsiz") >= {kararsiz["id"]} and tek["id"] not in idler("kararsiz")
    riskli = idler("riskli")
    assert {tek["id"], kararsiz["id"]} <= riskli
    assert saglam["id"] not in riskli and manuel["id"] not in riskli, "Elle girilen kayıt riskli sayılmamalı"

    sayfa = client.get("/kayitlar/sayfa-bilgisi", params={"plaka": "34 DGF", "dogrulama": "riskli"}, headers=yetkili_header)
    assert sayfa.json()["toplam"] == len(riskli)

    assert client.get("/kayitlar", params={"dogrulama": "gecersiz"}, headers=yetkili_header).status_code == 400
    assert client.get("/disa-aktar/excel/kayitlar", params={"dogrulama": "riskli"}, headers=yetkili_header).status_code == 200


def test_kamera_okuma_kalitesi_kamera_basina_oranlari_verir(client, yetkili_header):
    for i in range(8):
        _otomatik_kayit(client, f"34 OKK {100 + i}", "OKUMA-KALITE-ZAYIF", kare=1, yon="giris" if i % 2 else "cikis")
    for i in range(4):
        _otomatik_kayit(client, f"34 OKK {200 + i}", "OKUMA-KALITE-ZAYIF", kare=10, yon="giris" if i % 2 else "cikis")

    r = client.get("/kameralar/okuma-kalitesi", params={"gun": 7}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    satir = next(k for k in r.json()["kameralar"] if k["kamera"] == "OKUMA-KALITE-ZAYIF")
    assert satir["toplam"] >= 12
    assert satir["tek_kare_orani"] >= 0.5
    assert satir["durum"] == "zayif"
    assert satir["tanimli"] is False  # cameras.json'da bu adla bir kamera yok
    assert any("TEK karede" in o for o in satir["oneriler"])


def test_kamera_okuma_kalitesi_izleyici_yetkisiz_ve_gun_sinirli(client, yetkili_header, izleyici_header):
    assert client.get("/kameralar/okuma-kalitesi", headers=izleyici_header).status_code == 403
    assert client.get("/kameralar/okuma-kalitesi", params={"gun": 0}, headers=yetkili_header).status_code == 422
    assert client.get("/kameralar/okuma-kalitesi", params={"gun": 91}, headers=yetkili_header).status_code == 422


# ------------------------------------------------------------------
# "DAHUA KATKISI" GRAFİĞİ (2026-09-25/26, Patch #110) -- kullanıcı isteği:
# "Bu akşamki geçişleri takip etmek için yeni yaptığım dahua eklemesiyle
# hangisi daha verimli çalışmış tespit edebilmem için bir grafik patch'i
# atabilir misin". bkz. main.py::kayit_ekle_otomatik'in harici_katkili
# form alanı, models.Kayit.harici_katkili ve main.py::kamera_dahua_karsilastirma.
# ------------------------------------------------------------------

def test_kayit_ekle_otomatik_harici_katkili_alani_kaydedilir_ve_donulur(client, yetkili_header):
    """`harici_katkili` gönderilmezse (harici bir ANPR sistemi/eski
    camera_reader.py sürümü) None kalmalı; True/False açıkça gönderildiğinde
    aynen kaydedilip /kayitlar üzerinden de geri okunabilmeli."""
    hesaplanmadi = _otomatik_kayit(client, "34 HKT 001", "HKT-KAM", kare=3)
    assert hesaplanmadi["harici_katkili"] is None

    dahua_katkili = _otomatik_kayit(client, "34 HKT 002", "HKT-KAM", kare=1, harici_katkili=True)
    assert dahua_katkili["harici_katkili"] is True

    sadece_pts = _otomatik_kayit(client, "34 HKT 003", "HKT-KAM", kare=5, harici_katkili=False)
    assert sadece_pts["harici_katkili"] is False

    liste = client.get("/kayitlar", params={"plaka": "34 HKT"}, headers=yetkili_header).json()
    donenler = {k["id"]: k["harici_katkili"] for k in liste}
    assert donenler[hesaplanmadi["id"]] is None
    assert donenler[dahua_katkili["id"]] is True
    assert donenler[sadece_pts["id"]] is False


def test_kamera_dahua_karsilastirma_dahua_aktif_kameralari_isaretler(client, yetkili_header):
    r = client.post("/kameralar", json={
        "ad": "Dahua Karsilastirma Kam", "rtsp_url": "rtsp://admin:gizli@127.0.0.1:554/cam", "yon": "giris",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    try:
        r = client.patch(f"/kameralar/{kid}/dahua", json={"aktif": True, "olaylar": "TrafficJunction"},
                         headers=yetkili_header)
        assert r.status_code == 200, r.text

        for i in range(3):
            _otomatik_kayit(client, f"34 DKB {100 + i}", "Dahua Karsilastirma Kam", kare=5,
                            harici_katkili=(i == 0))
        _otomatik_kayit(client, "34 DKB 200", "OKUMA-KALITE-ZAYIF-2", kare=1)

        v = client.get("/kameralar/dahua-karsilastirma", params={"saat": 24}, headers=yetkili_header)
        assert v.status_code == 200, v.text
        veri = v.json()
        assert veri["saat"] == 24

        aktif_kamera = next(k for k in veri["kameralar"] if k["kamera"] == "Dahua Karsilastirma Kam")
        assert aktif_kamera["dahua_aktif"] is True
        assert aktif_kamera["toplam"] >= 3
        assert aktif_kamera["harici_katkili_kayit"] >= 1
        assert aktif_kamera["harici_katki_orani"] is not None

        kapali_kamera = next(k for k in veri["kameralar"] if k["kamera"] == "OKUMA-KALITE-ZAYIF-2")
        assert kapali_kamera["dahua_aktif"] is False
        assert kapali_kamera["harici_katkili_kayit"] == 0

        # Dahua açık kameralar listenin başında görünmeli.
        assert veri["kameralar"][0]["dahua_aktif"] is True
    finally:
        client.delete(f"/kameralar/{kid}", headers=yetkili_header)


def test_kamera_dahua_karsilastirma_yetki_ve_saat_sinirlari(client, yetkili_header, izleyici_header):
    assert client.get("/kameralar/dahua-karsilastirma", headers=izleyici_header).status_code == 403
    assert client.get("/kameralar/dahua-karsilastirma", params={"saat": 0}, headers=yetkili_header).status_code == 422
    assert client.get("/kameralar/dahua-karsilastirma", params={"saat": 169}, headers=yetkili_header).status_code == 422
    assert client.get("/kameralar/dahua-karsilastirma", params={"saat": 12}, headers=yetkili_header).status_code == 200


def test_anpr_modelleri_listesi(client, yetkili_header, izleyici_header):
    r = client.get("/sistem/anpr-modelleri", headers=yetkili_header)
    assert r.status_code == 200, r.text
    v = r.json()
    assert any(m["ad"] == "yolo-v9-s-608-license-plate-end2end" for m in v["dedektor_modelleri"])
    assert any(m["ad"] == "cct-xs-v2-global-model" for m in v["ocr_modelleri"])
    assert v["canli_dedektor_modeli"] and v["canli_ocr_modeli"]
    assert client.get("/sistem/anpr-modelleri", headers=izleyici_header).status_code == 403


def test_dogruluk_testi_model_adi_yol_iceremez(client, operator_header):
    r = client.post("/sistem/dogruluk-testi", json={"klasor": "/tmp", "ocr_modeli": "../../etc/passwd"}, headers=operator_header)
    assert r.status_code == 422


# ------------------------------------------------------------------
# KAMERANIN KENDİ PLAKA OKUMASI (Dahua) -- 2026-09-25, Patch #109
# ------------------------------------------------------------------

def test_dahua_rtsp_adresinde_kimlik_yoksa_acilamaz(client, yetkili_header, roi_test_kamera_id):
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/dahua", json={"aktif": True}, headers=yetkili_header)
    assert r.status_code == 400
    assert "kullanıcı adı" in r.json()["detail"]


def test_dahua_ac_kapat_durum_ve_test(client, yetkili_header, operator_header, roi_test_kamera_id):
    r = client.post("/kameralar", json={
        "ad": "Dahua Test Kamerası", "rtsp_url": "rtsp://admin:gizli@127.0.0.1:554/cam", "yon": "giris",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    try:
        r = client.patch(f"/kameralar/{kid}/dahua", json={"aktif": True, "olaylar": "TrafficJunction", "http_port": 1},
                         headers=yetkili_header)
        assert r.status_code == 200, r.text
        assert r.json()["dahua_anpr"] == {"aktif": True, "olaylar": "TrafficJunction", "http_port": 1}
        assert "gizli" not in r.text, "Parola yanıtta görünmemeli"

        liste = next(k for k in client.get("/kameralar", headers=yetkili_header).json() if k["id"] == kid)
        assert liste["dahua_anpr"]["aktif"] is True

        durum = client.get(f"/kameralar/{kid}/dahua-durum", headers=operator_header).json()
        assert durum["ayar"]["aktif"] is True

        # Port 1'de kamera yok: test anlaşılır bir hatayla başarısız olmalı (çökmemeli).
        t = client.post(f"/kameralar/{kid}/dahua-test", json={"aktif": True, "http_port": 1}, headers=yetkili_header)
        assert t.status_code == 200, t.text
        assert t.json()["basarili"] is False and "bağlanılamadı" in t.json()["hata"]

        d = client.get("/denetim-kayitlari", params={"eylem": "kamera_dahua_anpr"}, headers=yetkili_header).json()
        assert any("Dahua Test Kamerası" in k["aciklama"] for k in d)

        r = client.patch(f"/kameralar/{kid}/dahua", json={"aktif": False}, headers=yetkili_header)
        assert r.json()["dahua_anpr"]["aktif"] is False
    finally:
        client.delete(f"/kameralar/{kid}", headers=yetkili_header)


def test_dahua_yetki_ve_olay_adi_dogrulamasi(client, yetkili_header, operator_header, roi_test_kamera_id):
    assert client.patch(f"/kameralar/{roi_test_kamera_id}/dahua", json={"aktif": False},
                        headers=operator_header).status_code == 403
    assert client.post(f"/kameralar/{roi_test_kamera_id}/dahua-test", json={"aktif": True},
                       headers=operator_header).status_code == 403
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/dahua", json={"aktif": False, "olaylar": "Traffic]&x=1"},
                     headers=yetkili_header)
    assert r.status_code == 422
    assert client.patch("/kameralar/olmayan-id/dahua", json={"aktif": False}, headers=yetkili_header).status_code == 404


# ------------------------------------------------------------------
# BİLDİRİM AYARLARI: Telegram + genel dispatch (2026-09-26, Patch #111)
# ------------------------------------------------------------------
# Kullanıcı isteği: "Telegram ile anlık dış bildirim". Bu bölüm üç şeyi
# doğrular: (1) `tip` alanı artık gerçekten doğrulanıyor (önceden "email"
# gibi hiç uygulanmamış bir değer sessizce kabul edilip işe yaramıyordu),
# (2) `/bildirim/test/{id}` artık tip'e göre GERÇEK dispatcher'ı
# (_bildirim_gonder_sync) kullanıyor ve hata metnini yanıtta dönüyor,
# (3) daha önce hiçbir dış bildirime bağlı olmayan üç alarm türü
# (supheli_arac / bariyer_hatasi / disk_hatasi) artık gerçekten
# _bildirim_tetikle çağırıyor.

class _EszamanliThread:
    """`threading.Thread`'i taklit eder: `start()` HEMEN ve AYNI thread'de
    `target`'ı senkron çalıştırır. `_bildirim_tetikle` her eşleşen ayar için
    gerçek bir arka plan thread'i başlattığından, testlerin bunu `time.sleep`
    ile yarışmadan deterministik biçimde doğrulayabilmesi için kullanılır."""

    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self):
        if self._target:
            self._target(*self._args, **self._kwargs)

    def join(self, *a, **kw):
        pass


@pytest.fixture
def eszamanli_bildirim(monkeypatch):
    monkeypatch.setattr(pts_main.threading, "Thread", _EszamanliThread)


def _bildirim_ayari_olustur(client, yetkili_header, **alanlar) -> int:
    govde = {"ad": "Test Bildirimi", "hedef": "https://example.com/hook", "tetikleyici": "hepsi"}
    govde.update(alanlar)
    r = client.post("/bildirim/ayarlar", json=govde, headers=yetkili_header)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _bildirim_ayari_sil(client, yetkili_header, ayar_id: int) -> None:
    client.delete(f"/bildirim/ayarlar/{ayar_id}", headers=yetkili_header)


def test_bildirim_ayari_desteklenmeyen_tip_400_doner(client, yetkili_header):
    """Kök neden regresyonu: desteklenmeyen tip ayar OLUŞTURULURKEN açıkça reddedilir.
    "email" 2026-10-31'de eklendi (backend/eposta.py): e-posta sunucusu ayarlı değilse
    yine sessizce kabul edilmez, nedeni söylenir."""
    r = client.post("/bildirim/ayarlar", json={
        "ad": "X", "hedef": "test@example.com", "tip": "email",
    }, headers=yetkili_header)
    assert r.status_code == 400, r.text
    assert "PTS_SMTP_SUNUCU" in r.json()["detail"]

    r2 = client.post("/bildirim/ayarlar", json={
        "ad": "X", "hedef": "https://example.com", "tip": "webbhook",
    }, headers=yetkili_header)
    assert r2.status_code == 400, r2.text


def test_bildirim_ayari_telegram_token_yoksa_400_doner(client, yetkili_header, monkeypatch):
    monkeypatch.delenv("PTS_TELEGRAM_BOT_TOKEN", raising=False)
    r = client.post("/bildirim/ayarlar", json={
        "ad": "Telegram Test", "hedef": "123456789", "tip": "telegram",
    }, headers=yetkili_header)
    assert r.status_code == 400, r.text
    assert "PTS_TELEGRAM_BOT_TOKEN" in r.json()["detail"]


def test_bildirim_ayari_telegram_token_varsa_olusturulabilir(client, yetkili_header, monkeypatch):
    monkeypatch.setenv("PTS_TELEGRAM_BOT_TOKEN", "123456:sahte-test-token")
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, ad="Telegram Test", hedef="987654321", tip="telegram")
    try:
        liste = client.get("/bildirim/ayarlar", headers=yetkili_header).json()
        ayar = next(a for a in liste if a["id"] == ayar_id)
        assert ayar["tip"] == "telegram"
        assert ayar["hedef"] == "987654321"
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


def test_bildirim_test_webhook_basarisiz_hata_metni_doner(client, yetkili_header, monkeypatch):
    """`_bildirim_gonder_sync`'in gerçekten çağrıldığını VE yanıtın artık
    `tip`/`hata` alanlarını içerdiğini doğrular (önceden yalnızca
    `basarili`/`hedef` dönüyordu)."""
    monkeypatch.setattr(pts_main, "_webhook_gonder_sync", lambda url, metot, veri: (False, "sahte bağlantı hatası"))
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, tip="webhook")
    try:
        r = client.post(f"/bildirim/test/{ayar_id}", headers=yetkili_header)
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["basarili"] is False
        assert v["tip"] == "webhook"
        assert v["hata"] == "sahte bağlantı hatası"
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


def test_webhook_gonder_sync_sertifika_hatasinda_ipucu_ekler(monkeypatch):
    """Kök neden (2026-09-26, gerçek üretimde bulunan hata): kurumsal ağdaki
    bir SSL inceleme/proxy cihazı yüzünden `CERTIFICATE_VERIFY_FAILED` alan
    bir yönetici, önceden yalnızca sabit "Webhook isteği başarısız oldu
    (bkz. sunucu logu)" görüyordu -- gerçek sebebi görmek için sunucuya
    dosya erişimi gerekiyordu. Artık gerçek hata metni VE somut bir çözüm
    ipucu ("truststore" paketini kurun) panelde doğrudan görünür."""
    def _sahte_urlopen(*a, **kw):
        raise Exception(
            "<urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify "
            "failed: self-signed certificate in certificate chain (_ssl.c:1010)>"
        )
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", _sahte_urlopen)
    basarili, hata = pts_main._webhook_gonder_sync("https://example.com/webhook", "POST", {"test": True})
    assert basarili is False
    assert "CERTIFICATE_VERIFY_FAILED" in hata
    assert "truststore" in hata


def test_webhook_gonder_sync_normal_hatada_ipucu_eklemez(monkeypatch):
    def _sahte_urlopen(*a, **kw):
        raise Exception("connection refused")
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", _sahte_urlopen)
    basarili, hata = pts_main._webhook_gonder_sync("https://example.com/webhook", "POST", {"test": True})
    assert basarili is False
    assert hata == "connection refused"
    assert "truststore" not in hata


def test_disaridan_http_hatasi_aciklamasi_sertifika_disinda_dokunmaz():
    assert pts_main._disaridan_http_hatasi_aciklamasi(Exception("connection refused")) == "connection refused"


def test_telegram_gonder_sync_sertifika_hatasinda_ipucu_ekler(monkeypatch):
    """`backend/telegram_bildirim.py`'nin -- main.py'den bağımsız, kendi
    kendine yeten tasarımını korumak için kasıtlı olarak kopyalanmış --
    AYNI kök neden düzeltmesi."""
    import backend.telegram_bildirim as tb

    monkeypatch.setenv("PTS_TELEGRAM_BOT_TOKEN", "123456:sahte-test-token")

    def _sahte_urlopen(*a, **kw):
        raise Exception(
            "<urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify "
            "failed: self-signed certificate in certificate chain (_ssl.c:1010)>"
        )
    monkeypatch.setattr(tb.urllib.request, "urlopen", _sahte_urlopen)
    basarili, hata = tb.telegram_gonder_sync("123456789", {"test": True})
    assert basarili is False
    assert "CERTIFICATE_VERIFY_FAILED" in hata
    assert "truststore" in hata


def test_bildirim_test_telegram_basarili_ve_basarisiz(client, yetkili_header, monkeypatch):
    monkeypatch.setenv("PTS_TELEGRAM_BOT_TOKEN", "123456:sahte-test-token")
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, ad="Telegram Test", hedef="42", tip="telegram")
    try:
        import backend.telegram_bildirim as tb

        monkeypatch.setattr(tb, "telegram_gonder_sync", lambda chat_id, veri: (True, None))
        r = client.post(f"/bildirim/test/{ayar_id}", headers=yetkili_header)
        assert r.status_code == 200, r.text
        assert r.json() == {"basarili": True, "hedef": "42", "tip": "telegram", "hata": None}

        monkeypatch.setattr(tb, "telegram_gonder_sync", lambda chat_id, veri: (False, "Bad Request: chat not found"))
        r2 = client.post(f"/bildirim/test/{ayar_id}", headers=yetkili_header)
        assert r2.status_code == 200, r2.text
        assert r2.json()["basarili"] is False
        assert "chat not found" in r2.json()["hata"]
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


def test_bildirim_test_operator_403_doner(client, operator_header, yetkili_header):
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header)
    try:
        assert client.post(f"/bildirim/test/{ayar_id}", headers=operator_header).status_code == 403
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


def test_bildirim_tetikle_yalnizca_aktif_ve_eslesen_tetikleyicileri_cagirir(client, yetkili_header, eszamanli_bildirim, monkeypatch):
    """`_bildirim_tetikle`'i doğrudan çağırıp: (a) `tetikleyici="hepsi"` olan
    aktif bir ayarın, (b) tam eşleşen tetikleyicili aktif bir ayarın
    ÇAĞRILDIĞINI; (c) eşleşmeyen tetikleyicili ve (d) pasif bir ayarın
    ÇAĞRILMADIĞINI doğrular."""
    from backend.database import SessionLocal

    hepsi_id = _bildirim_ayari_olustur(client, yetkili_header, ad="Hepsi", hedef="https://example.com/hepsi", tetikleyici="hepsi")
    eslesen_id = _bildirim_ayari_olustur(client, yetkili_header, ad="Eslesen", hedef="https://example.com/eslesen", tetikleyici="supheli_arac")
    eslesmeyen_id = _bildirim_ayari_olustur(client, yetkili_header, ad="Eslesmeyen", hedef="https://example.com/eslesmeyen", tetikleyici="disk_hatasi")
    pasif_id = _bildirim_ayari_olustur(client, yetkili_header, ad="Pasif", hedef="https://example.com/pasif", tetikleyici="hepsi")
    client.patch(f"/bildirim/ayarlar/{pasif_id}/aktif", headers=yetkili_header)
    try:
        cagrilan_hedefler = []
        monkeypatch.setattr(pts_main, "_bildirim_gonder_sync",
                            lambda tip, hedef, metot, veri: cagrilan_hedefler.append(hedef))

        db = SessionLocal()
        try:
            pts_main._bildirim_tetikle(db, "supheli_arac", {"olay": "supheli_arac", "mesaj": "test"})
        finally:
            db.close()

        assert set(cagrilan_hedefler) == {"https://example.com/hepsi", "https://example.com/eslesen"}
    finally:
        for aid in (hepsi_id, eslesen_id, eslesmeyen_id, pasif_id):
            _bildirim_ayari_sil(client, yetkili_header, aid)


def test_supheli_arac_alarmi_bildirim_tetikliyor(client, yetkili_header, eszamanli_bildirim, monkeypatch):
    """Kök neden: ŞÜPHELİ ARAÇ alarmı önceden yalnızca panelde görünüyordu,
    hiçbir dış bildirime bağlı değildi -- artık `_bildirim_tetikle` çağrılıyor."""
    onceki_esik = client.get("/sistem/ayarlar", headers=yetkili_header).json()["supheli_esik"]
    r0 = client.put("/sistem/ayarlar", json={"supheli_esik": 2}, headers=yetkili_header)
    assert r0.status_code == 200, r0.text

    cagrilanlar = []
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync",
                        lambda tip, hedef, metot, veri: cagrilanlar.append(veri) or (True, None))
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, tetikleyici="supheli_arac")
    try:
        plaka = "34 SPH 01"
        for _ in range(2):
            r = client.post("/kayitlar", json={
                "plaka_no": plaka, "kamera_id": "SUPHELI-KAM", "yon": "giris", "guven_skoru": 0.97,
            }, headers=yetkili_header)
            assert r.status_code == 200, r.text
        assert any(v.get("plaka_no") == plaka and v.get("alarm_tipi") == "supheli_arac" for v in cagrilanlar)
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)
        client.put("/sistem/ayarlar", json={"supheli_esik": onceki_esik}, headers=yetkili_header)


def test_bariyer_hatasi_alarmi_bildirim_tetikliyor(client, yetkili_header, eszamanli_bildirim, monkeypatch):
    """GPIO modunda tanımlı, otomatik açılması gereken bir bariyer başarısız
    olduğunda artık yalnızca panel alarmı değil, dış bildirim de tetiklenir
    (bkz. test_otomatik_bariyer_acma_gpio_modunda_sessiz_kalmaz_alarm_uretir)."""
    from backend.database import SessionLocal
    from backend import models

    cagrilanlar = []
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync",
                        lambda tip, hedef, metot, veri: cagrilanlar.append(veri) or (True, None))

    db = SessionLocal()
    try:
        bariyer = models.BariyerAyarlari(ad="Bildirim GPIO Bariyeri", mod="gpio", auto_ac=True, aktif=True)
        db.add(bariyer)
        db.commit()
        db.refresh(bariyer)
        bariyer_id = bariyer.id
    finally:
        db.close()

    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, tetikleyici="bariyer_hatasi")
    try:
        r = client.post("/kisiler", json={
            "ad_soyad": "Bildirim GPIO Abone", "plaka_no": "34 BLD 02", "tip": "abone",
        }, headers=yetkili_header)
        assert r.status_code == 200, r.text

        r2 = client.post("/kayitlar", json={"plaka_no": "34 BLD 02", "kamera_id": "BLD-GPIO-KAM", "yon": "giris"},
                          headers=yetkili_header)
        assert r2.status_code == 200, r2.text
        assert any(v.get("alarm_tipi") == "bariyer_hatasi" and "Bildirim GPIO Bariyeri" in v.get("mesaj", "")
                   for v in cagrilanlar)
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)
        db = SessionLocal()
        try:
            db.query(models.BariyerAyarlari).filter(models.BariyerAyarlari.id == bariyer_id).delete()
            db.commit()
        finally:
            db.close()


def test_disk_hatasi_alarmi_bildirim_tetikliyor(client, yetkili_header, monkeypatch, eszamanli_bildirim):
    """Diske yazma hatası alarmı da artık dış bildirime bağlı (bkz.
    test_gorsel_diske_yazilamazsa_kayit_fotografsiz_olusur_ve_alarm_uretilir
    -- burada aynı senaryo, ek olarak dispatch'in gerçekten çağrıldığını
    doğruluyor)."""
    import builtins

    gercek_open = builtins.open

    def _disk_dolu_open(yol, mod="r", *a, **kw):
        if "wb" in mod and str(yol).startswith(pts_main.GORUNTU_KLASORU):
            with gercek_open(yol, "wb") as f:
                f.write(b"\xff\xd8yarim")
            raise OSError(28, "No space left on device")
        return gercek_open(yol, mod, *a, **kw)

    cagrilanlar = []
    monkeypatch.setattr(pts_main, "open", _disk_dolu_open, raising=False)
    monkeypatch.setattr(pts_main, "_son_gorsel_yazma_alarm_zamani", 0.0)
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync",
                        lambda tip, hedef, metot, veri: cagrilanlar.append(veri) or (True, None))

    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, tetikleyici="disk_hatasi")
    try:
        r = client.post(
            "/kayitlar/otomatik",
            data={"plaka_no": "34 DSK 02", "kamera_id": "DISK-DOLU-KAM-2", "yon": "giris", "guven_skoru": 0.99},
            files={"gorsel": ("kare.jpg", _KUCUK_JPEG, "image/jpeg")},
        )
        assert r.status_code == 200, r.text
        assert any(v.get("alarm_tipi") == "disk_hatasi" for v in cagrilanlar)
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


# ------------------------------------------------------------------
# Diskin GERÇEKTEN dolmasına karşı ERKEN uyarı (2026-09-26, kullanıcı
# isteği: "diskin gerçekten dolmasına karşı erken uyarı")
# ------------------------------------------------------------------
# Kök neden: mevcut "disk_hatasi" alarmı yalnızca bir yazma FİİLEN
# başarısız OLDUKTAN SONRA (disk zaten doluyken) tetiklenir. Bu bölüm,
# disk henüz dolmadan doluluk YÜZDESİNE bakarak proaktif uyaran YENİ
# mekanizmayı (_disk_izleme_bir_kontrol) test eder.

def test_disk_kullanim_yuzdesi_gercek_yol_icin_makul_deger_doner():
    from backend.main import _disk_kullanim_yuzdesi

    yuzde = _disk_kullanim_yuzdesi("/tmp")
    assert yuzde is not None
    assert 0.0 <= yuzde <= 100.0


def test_disk_kullanim_yuzdesi_var_olmayan_alt_klasor_icin_de_calisir(tmp_path):
    """`shutil.disk_usage` var olmayan bir yol için FileNotFoundError
    fırlatır -- _var_olan_en_yakin_klasor var olan en yakın üst klasöre
    çıkarak bunu önlemeli (ör. otomatik yedek klasörü ilk yedekten önce)."""
    from backend.main import _disk_kullanim_yuzdesi

    var_olmayan = tmp_path / "hic" / "olusturulmamis" / "alt_klasor"
    yuzde = _disk_kullanim_yuzdesi(str(var_olmayan))
    assert yuzde is not None
    assert 0.0 <= yuzde <= 100.0


def test_izlenen_disk_yollari_beklenen_etiketleri_icerir():
    from backend.main import _izlenen_disk_yollari, _sistem_ayarlari_oku

    yollar = _izlenen_disk_yollari(_sistem_ayarlari_oku())
    assert "Araç görselleri" in yollar
    assert "Otomatik yedekler" in yollar
    assert "Veritabanı" in yollar  # test ortamı SQLite kullanıyor


def test_sistem_disk_kullanimi_yeni_alanlari_doner(client, yetkili_header):
    r = client.get("/sistem/disk-kullanimi", headers=yetkili_header)
    assert r.status_code == 200, r.text
    v = r.json()
    assert "diskler" in v and isinstance(v["diskler"], list)
    assert len(v["diskler"]) >= 1
    for d in v["diskler"]:
        assert "etiket" in d and "yol" in d and "kullanim_yuzdesi" in d
    assert v["uyari_esigi_yuzde"] == 90  # varsayılan


def test_sistem_ayarlari_disk_uyari_esigi_araligi_dogrulanir(client, yetkili_header):
    onceki = client.get("/sistem/ayarlar", headers=yetkili_header).json()["disk_uyari_esik_yuzde"]
    try:
        assert client.put("/sistem/ayarlar", json={"disk_uyari_esik_yuzde": 40}, headers=yetkili_header).status_code == 400
        assert client.put("/sistem/ayarlar", json={"disk_uyari_esik_yuzde": 100}, headers=yetkili_header).status_code == 400
        r = client.put("/sistem/ayarlar", json={"disk_uyari_esik_yuzde": 85}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        assert r.json()["disk_uyari_esik_yuzde"] == 85
    finally:
        client.put("/sistem/ayarlar", json={"disk_uyari_esik_yuzde": onceki}, headers=yetkili_header)


def test_disk_izleme_bir_kontrol_esigi_asan_diski_alarma_baglar(client, yetkili_header, monkeypatch, eszamanli_bildirim):
    """Sahte olarak %95 dolu döndüren bir disk için: panelde görülebilir bir
    'disk_doluyor' alarmı oluşturulmalı VE _bildirim_tetikle üzerinden dış
    bildirim de tetiklenmeli (bkz. Patch #111)."""
    from backend.database import SessionLocal
    from backend import models

    monkeypatch.setattr(pts_main, "_izlenen_disk_yollari", lambda ayarlar: {"Sahte Disk": "/tmp"})
    monkeypatch.setattr(pts_main, "_disk_kullanim_yuzdesi", lambda yol: 95.0)
    monkeypatch.setattr(pts_main, "_disk_son_alarm_zamani", {})

    cagrilanlar = []
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync",
                        lambda tip, hedef, metot, veri: cagrilanlar.append(veri) or (True, None))
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, tetikleyici="disk_doluyor")
    try:
        pts_main._disk_izleme_bir_kontrol({"disk_izleme_aktif": True, "disk_uyari_esik_yuzde": 90})

        db = SessionLocal()
        try:
            alarm = db.query(models.Alarm).filter(models.Alarm.alarm_tipi == "disk_doluyor").order_by(
                models.Alarm.id.desc()
            ).first()
            assert alarm is not None, "disk_doluyor alarmı oluşturulmadı"
            assert "Sahte Disk" in alarm.mesaj
        finally:
            db.close()

        assert any(v.get("alarm_tipi") == "disk_doluyor" for v in cagrilanlar)

        # Aynı disk için HEMEN tekrar çağrılırsa (spam önleme) yeni bir
        # bildirim TETİKLENMEMELİ.
        onceki_sayi = len(cagrilanlar)
        pts_main._disk_izleme_bir_kontrol({"disk_izleme_aktif": True, "disk_uyari_esik_yuzde": 90})
        assert len(cagrilanlar) == onceki_sayi, "Aynı disk için tekrar tekrar bildirim üretilmemeli (spam önleme)"
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


def test_disk_izleme_bir_kontrol_kapaliysa_hicbir_sey_yapmaz(monkeypatch):
    monkeypatch.setattr(pts_main, "_izlenen_disk_yollari", lambda ayarlar: {"Sahte Disk": "/tmp"})
    monkeypatch.setattr(pts_main, "_disk_kullanim_yuzdesi", lambda yol: 99.0)
    cagrildi = []
    monkeypatch.setattr(pts_main, "_bildirim_tetikle", lambda *a, **kw: cagrildi.append(1))
    pts_main._disk_izleme_bir_kontrol({"disk_izleme_aktif": False, "disk_uyari_esik_yuzde": 90})
    assert not cagrildi


# ================================================================
# GÜNLÜK ÖZET BİLDİRİMİ + GÖRSEL İSTATİSTİK PANOSU (2026-09-26 kullanıcı
# isteği: "başka ne yapsak bu proje güzel ve kullanışlı olur")
# ================================================================

def test_gunluk_ozet_verisi_hesapla_yalnizca_dunu_sayar():
    """_gunluk_ozet_verisi_hesapla yalnızca DÜN (dün 00:00 - bugün 00:00)
    aralığındaki kayıtları sayar; bugünün ve önceki günün kayıtları
    (mevcut, başka testlerden kalma veriler dahil) DIŞARIDA kalmalı. Test,
    başlangıç sayılarını ÖNCE okuyup sonra DELTA'ya bakarak diğer testlerin
    (module-scope paylaşılan veritabanı) kayıtlarından etkilenmeden çalışır."""
    from backend.database import SessionLocal
    from backend import models

    db = SessionLocal()
    try:
        onceki = pts_main._gunluk_ozet_verisi_hesapla(db)
        dun = datetime.now() - timedelta(days=1)
        on_ek = "GNLKOZET"
        db.add_all([
            models.Kayit(plaka_no=f"{on_ek} 1", kamera_id="TEST", yetki_durumu="yetkili",
                         tarih_saat=dun.replace(hour=10, minute=0, second=0, microsecond=0)),
            models.Kayit(plaka_no=f"{on_ek} 2", kamera_id="TEST", yetki_durumu="yetkisiz",
                         tarih_saat=dun.replace(hour=11, minute=0, second=0, microsecond=0)),
            models.Kayit(plaka_no=f"{on_ek} 3", kamera_id="TEST", yetki_durumu="kara_liste",
                         tarih_saat=dun.replace(hour=12, minute=0, second=0, microsecond=0)),
            models.Kayit(plaka_no=f"{on_ek} 4", kamera_id="TEST", yetki_durumu="suresi_dolmus",
                         tarih_saat=dun.replace(hour=13, minute=0, second=0, microsecond=0)),
            # Bugün ve dünden önceki gün -- SAYILMAMALI.
            models.Kayit(plaka_no=f"{on_ek} BUGUN", kamera_id="TEST", yetki_durumu="yetkisiz",
                         tarih_saat=datetime.now()),
            models.Kayit(plaka_no=f"{on_ek} ONCEKI", kamera_id="TEST", yetki_durumu="yetkisiz",
                         tarih_saat=dun - timedelta(days=1)),
        ])
        db.commit()

        veri = pts_main._gunluk_ozet_verisi_hesapla(db)
        assert veri["toplam_gecis"] == onceki["toplam_gecis"] + 4
        assert veri["yetkisiz_deneme"] == onceki["yetkisiz_deneme"] + 1
        assert veri["kara_liste_gecis"] == onceki["kara_liste_gecis"] + 1
        assert veri["suresi_dolmus_gecis"] == onceki["suresi_dolmus_gecis"] + 1
        assert veri["olay"] == "Günlük Özet"
        assert "Toplam geçiş" in veri["mesaj"]
        assert str(veri["toplam_gecis"]) in veri["mesaj"]
    finally:
        db.close()


def test_gunluk_ozet_gonder_dogru_tetikleyiciyle_cagirir(monkeypatch):
    """_gunluk_ozet_gonder, mevcut _bildirim_tetikle dispatch'ini "gunluk_ozet"
    tetikleyicisiyle çağırmalı -- yeni bir gönderim yolu icat edilmediğini
    doğrular (bkz. main.py'deki tasarım notu)."""
    cagrilar = []
    monkeypatch.setattr(pts_main, "_bildirim_tetikle", lambda db, tetikleyici, veri: cagrilar.append((tetikleyici, veri)))
    pts_main._gunluk_ozet_gonder()
    assert len(cagrilar) == 1
    tetikleyici, veri = cagrilar[0]
    assert tetikleyici == "gunluk_ozet"
    assert "toplam_gecis" in veri and "mesaj" in veri


def test_gunluk_ozet_bildirimi_uctan_uca_gonderilir(client, yetkili_header, eszamanli_bildirim, monkeypatch):
    """tetikleyici='gunluk_ozet' olan bir bildirim ayarı, _gunluk_ozet_gonder()
    çağrıldığında GERÇEKTEN dispatch edilir (disk/webhook testleriyle AYNI
    uçtan uca desen)."""
    cagrilanlar = []
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync",
                        lambda tip, hedef, metot, veri: cagrilanlar.append(veri) or (True, None))
    ayar_id = _bildirim_ayari_olustur(client, yetkili_header, tetikleyici="gunluk_ozet")
    try:
        pts_main._gunluk_ozet_gonder()
        assert any(v.get("olay") == "Günlük Özet" for v in cagrilanlar)
    finally:
        _bildirim_ayari_sil(client, yetkili_header, ayar_id)


def test_gunluk_ozet_bir_kontrol_gunde_bir_kez_ve_gec_baslarsa_yakalar(monkeypatch):
    """_gunluk_ozet_bir_kontrol: (1) hedef saatten önce hiç göndermez, (2) hedef
    saate ulaşınca günde bir kez gönderir, aynı gün tekrar tekrar ÇAĞRILMAZ,
    (3) sunucu geç açılmış gibi hedef saat geçtikten SONRA ilk kez çalışırsa
    bile o gün için YAKALAYIP gönderir (bkz. fonksiyonun docstring'i)."""
    cagrilar = []
    monkeypatch.setattr(pts_main, "_gunluk_ozet_gonder", lambda: cagrilar.append(1))
    monkeypatch.setattr(pts_main, "_son_gunluk_ozet_gunu", None)
    monkeypatch.setattr(pts_main, "GUNLUK_OZET_SAATI", 8)

    gun1_erken = datetime(2026, 3, 1, 7, 59, 0)
    assert pts_main._gunluk_ozet_bir_kontrol(gun1_erken) is False
    assert len(cagrilar) == 0

    gun1_saat8 = datetime(2026, 3, 1, 8, 0, 0)
    assert pts_main._gunluk_ozet_bir_kontrol(gun1_saat8) is True
    assert len(cagrilar) == 1

    gun1_saat8_1 = datetime(2026, 3, 1, 8, 1, 0)
    assert pts_main._gunluk_ozet_bir_kontrol(gun1_saat8_1) is False
    assert len(cagrilar) == 1, "Aynı gün için ikinci kez gönderilmemeli"

    # Sunucu ikinci gün 12:00'da (yeniden başlamış gibi) ilk kez kontrol ediyor.
    gun2_gec = datetime(2026, 3, 2, 12, 0, 0)
    assert pts_main._gunluk_ozet_bir_kontrol(gun2_gec) is True, "Hedef saat geçmiş olsa bile o gün YAKALANIP gönderilmeli"
    assert len(cagrilar) == 2


def test_kayitlar_grafik_saatlik_ve_sorunlu_plakalar(client, yetkili_header):
    """/kayitlar/grafik artık saatlik yoğunluk ve en sık yetkisiz/kara liste/
    süresi dolmuş plakaları da dönüyor (Panel sekmesindeki yeni grafikler
    için, kullanıcı isteği: "görsel istatistik panosu")."""
    from backend.database import SessionLocal
    from backend import models

    db = SessionLocal()
    try:
        simdi = datetime.now()
        on_ek = "GRAFIKSAAT"
        db.add_all([
            models.Kayit(plaka_no=f"{on_ek} TEKRAR", kamera_id="TEST", yetki_durumu="yetkisiz", tarih_saat=simdi),
            models.Kayit(plaka_no=f"{on_ek} TEKRAR", kamera_id="TEST", yetki_durumu="yetkisiz", tarih_saat=simdi),
            models.Kayit(plaka_no=f"{on_ek} TEKRAR", kamera_id="TEST", yetki_durumu="kara_liste", tarih_saat=simdi),
            models.Kayit(plaka_no=f"{on_ek} TEK", kamera_id="TEST", yetki_durumu="yetkisiz", tarih_saat=simdi),
        ])
        db.commit()

        v = client.get("/kayitlar/grafik?gun=1", headers=yetkili_header).json()

        assert "saatlik" in v and isinstance(v["saatlik"], list) and len(v["saatlik"]) == 24
        assert v["saatlik"][simdi.hour] >= 4

        assert "en_sik_sorunlu_plakalar" in v
        assert len(v["en_sik_sorunlu_plakalar"]) <= 5
        eslesen = [p for p in v["en_sik_sorunlu_plakalar"] if p["plaka_no"] == f"{on_ek} TEKRAR"]
        assert eslesen, "Tekrarlı sorunlu plaka en sık sorunlu plakalar listesinde görünmeli"
        assert eslesen[0]["sayi"] >= 3
    finally:
        db.close()


# ------------------------------------------------------------------
# 2026-10-05 gerçek kullanıcı geri bildirimi: "giriş yapınca F5 yapmadan
# yönetici ekranları gelmiyor" + "her araç geçtiğinde alarmlar otomatik
# okunsun" (bkz. main.py::giris_yap, _gecis_alarmlarini_otomatik_okundu_isaretle)
# ------------------------------------------------------------------

def test_giris_cevabi_kullanici_bilgisini_eksiksiz_icerir(client, admin_token):
    """POST /auth/giris yanıtındaki `kullanici` ÖNCEDEN, `_token_uret`'in
    commit'i nesneyi 'expire' ettiği için boş `{}` dönüyordu; frontend rol/
    kullanıcı adı bulamayıp yönetici ekranlarını F5'e kadar gizliyordu."""
    r = client.post("/auth/giris", json={"kullanici_adi": "admin", "parola": "GucluParola123!"})
    assert r.status_code == 200, r.text
    k = r.json()["kullanici"]
    assert k["kullanici_adi"] == "admin"
    assert k["rol"] == "yonetici"
    assert k["aktif"] is True
    assert isinstance(k["id"], int)
    # /auth/me ile (F5 yolu) AYNI alanları içermeli
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()
    assert {a: k.get(a) for a in ("id", "kullanici_adi", "rol", "aktif")} == {a: me.get(a) for a in ("id", "kullanici_adi", "rol", "aktif")}


def test_giris_cevabi_guvenlik_rolunde_de_kullanici_bilgisini_icerir(client, yetkili_header):
    header = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "guvenlik_giris_cevabi", "güvenlik")
    me = client.get("/auth/me", headers=header).json()
    assert me["rol"] == "güvenlik"
    r = client.post("/auth/giris", json={"kullanici_adi": "guvenlik_giris_cevabi", "parola": "GucluParola123!"})
    assert r.status_code == 200, r.text
    assert r.json()["kullanici"]["rol"] == "güvenlik"
    assert r.json()["kullanici"]["kullanici_adi"] == "guvenlik_giris_cevabi"


def test_yeni_gecis_onceki_yetkisiz_alarmlari_otomatik_okundu_isaretler(client, yetkili_header):
    onceki_ayar = client.get("/sistem/ayarlar", headers=yetkili_header).json().get("alarm_otomatik_okundu", True)
    try:
        r0 = client.put("/sistem/ayarlar", json={"alarm_otomatik_okundu": True}, headers=yetkili_header)
        assert r0.status_code == 200, r0.text

        r1 = client.post("/kayitlar", json={"plaka_no": "34 AOK 01", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
        assert r1.status_code == 200, r1.text
        assert r1.json()["yetki_durumu"] == "yetkisiz"
        a1 = [a for a in client.get("/alarmlar", headers=yetkili_header).json() if a["plaka_no"] == "34 AOK 01"]
        assert a1 and a1[0]["alarm_tipi"] == "yetkisiz_arac"
        # Geçişin KENDİ alarmı, bir sonraki geçişe kadar açık kalır.
        assert a1[0]["okundu"] is False

        r2 = client.post("/kayitlar", json={"plaka_no": "34 AOK 02", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
        assert r2.status_code == 200, r2.text
        alarmlar = client.get("/alarmlar", headers=yetkili_header).json()
        eski = [a for a in alarmlar if a["plaka_no"] == "34 AOK 01"]
        yeni = [a for a in alarmlar if a["plaka_no"] == "34 AOK 02"]
        assert eski and all(a["okundu"] is True for a in eski), "önceki geçişin alarmı otomatik okundu işaretlenmedi"
        assert yeni and yeni[0]["okundu"] is False, "yeni geçişin kendi alarmı henüz okundu OLMAMALI"
    finally:
        client.put("/sistem/ayarlar", json={"alarm_otomatik_okundu": onceki_ayar}, headers=yetkili_header)


def test_otomatik_okundu_kara_liste_alarmina_dokunmaz(client, yetkili_header):
    plaka = "34 AOK 03"
    assert client.post("/kara-listesi", json={"plaka_no": plaka, "sebep": "test"}, headers=yetkili_header).status_code == 200
    onceki_ayar = client.get("/sistem/ayarlar", headers=yetkili_header).json().get("alarm_otomatik_okundu", True)
    try:
        client.put("/sistem/ayarlar", json={"alarm_otomatik_okundu": True}, headers=yetkili_header)
        assert client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header).status_code == 200
        assert client.post("/kayitlar", json={"plaka_no": "34 AOK 04", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header).status_code == 200
        kara = [a for a in client.get("/alarmlar", headers=yetkili_header).json() if a["plaka_no"] == plaka]
        assert kara and kara[0]["alarm_tipi"] == "kara_liste"
        assert kara[0]["okundu"] is False, "kara liste alarmı otomatik okundu OLMAMALI (açık onay gerekir)"
    finally:
        client.put("/sistem/ayarlar", json={"alarm_otomatik_okundu": onceki_ayar}, headers=yetkili_header)


def test_alarm_otomatik_okundu_ayari_kapaliyken_alarmlar_acik_kalir(client, yetkili_header):
    onceki_ayar = client.get("/sistem/ayarlar", headers=yetkili_header).json().get("alarm_otomatik_okundu", True)
    try:
        r0 = client.put("/sistem/ayarlar", json={"alarm_otomatik_okundu": False}, headers=yetkili_header)
        assert r0.status_code == 200, r0.text
        assert r0.json()["alarm_otomatik_okundu"] is False
        assert client.post("/kayitlar", json={"plaka_no": "34 AOK 05", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header).status_code == 200
        assert client.post("/kayitlar", json={"plaka_no": "34 AOK 06", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header).status_code == 200
        eski = [a for a in client.get("/alarmlar", headers=yetkili_header).json() if a["plaka_no"] == "34 AOK 05"]
        assert eski and eski[0]["okundu"] is False
    finally:
        client.put("/sistem/ayarlar", json={"alarm_otomatik_okundu": onceki_ayar}, headers=yetkili_header)


# ------------------------------------------------------------------
# 2026-10-05 Kişi Kartı (çoklu araç yönetimi): PUT /kisiler/{id}/plakalar/{pid},
# POST /kisiler/{id}/plakalar/{pid}/ana-yap, plaka çakışması (409)
# ------------------------------------------------------------------

def _kart_kisi_olustur(client, yetkili_header, ad, plaka):
    r = client.post("/kisiler", json={"ad_soyad": ad, "plaka_no": plaka, "tip": "abone"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_kisi_karti_ek_plaka_cakisma_409_doner(client, yetkili_header):
    a = _kart_kisi_olustur(client, yetkili_header, "Kart Cakisma A", "34 KRT 101")
    b = _kart_kisi_olustur(client, yetkili_header, "Kart Cakisma B", "34 KRT 201")
    # Kendi ana plakası
    r = client.post(f"/kisiler/{a}/plakalar", json={"plaka_no": "34KRT101"}, headers=yetkili_header)
    assert r.status_code == 409, r.text
    # Başka kişinin ana plakası
    r = client.post(f"/kisiler/{a}/plakalar", json={"plaka_no": "34 KRT 201"}, headers=yetkili_header)
    assert r.status_code == 409, r.text
    assert "Kart Cakisma B" in r.json()["detail"]
    # Normal ekleme çalışır; aynısını tekrar eklemek 409
    assert client.post(f"/kisiler/{a}/plakalar", json={"plaka_no": "34 KRT 102"}, headers=yetkili_header).status_code == 200
    assert client.post(f"/kisiler/{a}/plakalar", json={"plaka_no": "34 KRT 102"}, headers=yetkili_header).status_code == 409
    # Başka kişinin ek plakası da çakışır
    assert client.post(f"/kisiler/{b}/plakalar", json={"plaka_no": "34 KRT 102"}, headers=yetkili_header).status_code == 409


def test_kisi_karti_ek_plaka_guncelle_aciklama_ve_pasif_yap(client, yetkili_header):
    kisi = _kart_kisi_olustur(client, yetkili_header, "Kart Guncelle", "34 KRT 301")
    pid = client.post(f"/kisiler/{kisi}/plakalar", json={"plaka_no": "34 KRT 302"}, headers=yetkili_header).json()["id"]

    r = client.put(f"/kisiler/{kisi}/plakalar/{pid}", json={"aciklama": "Beyaz Fiat"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["aciklama"] == "Beyaz Fiat" and r.json()["aktif"] is True and r.json()["plaka_no"] == "34 KRT 302"

    # Aktifken yetkili
    k1 = client.post("/kayitlar", json={"plaka_no": "34 KRT 302", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
    assert k1.json()["yetki_durumu"] == "yetkili"

    # Pasif yapılınca artık yetkili DEĞİL (kişi aktif kalsa bile)
    r = client.put(f"/kisiler/{kisi}/plakalar/{pid}", json={"aktif": False}, headers=yetkili_header)
    assert r.status_code == 200 and r.json()["aktif"] is False
    k2 = client.post("/kayitlar", json={"plaka_no": "34 KRT 302", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
    assert k2.json()["yetki_durumu"] == "yetkisiz"
    # Ana plaka hâlâ yetkili
    k3 = client.post("/kayitlar", json={"plaka_no": "34 KRT 301", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
    assert k3.json()["yetki_durumu"] == "yetkili"

    # Plaka değiştirme + çakışma
    assert client.put(f"/kisiler/{kisi}/plakalar/{pid}", json={"plaka_no": "34 KRT 303"}, headers=yetkili_header).json()["plaka_no"] == "34 KRT 303"
    assert client.put(f"/kisiler/{kisi}/plakalar/{pid}", json={"plaka_no": "34 KRT 301"}, headers=yetkili_header).status_code == 409
    # Olmayan plaka id'si
    assert client.put(f"/kisiler/{kisi}/plakalar/999999", json={"aktif": True}, headers=yetkili_header).status_code == 404


def test_kisi_karti_ek_plaka_guncelle_baska_kisinin_plakasina_404(client, yetkili_header):
    a = _kart_kisi_olustur(client, yetkili_header, "Kart IDOR A", "34 KRT 401")
    b = _kart_kisi_olustur(client, yetkili_header, "Kart IDOR B", "34 KRT 501")
    pid_b = client.post(f"/kisiler/{b}/plakalar", json={"plaka_no": "34 KRT 502"}, headers=yetkili_header).json()["id"]
    assert client.put(f"/kisiler/{a}/plakalar/{pid_b}", json={"aktif": False}, headers=yetkili_header).status_code == 404
    assert client.post(f"/kisiler/{a}/plakalar/{pid_b}/ana-yap", headers=yetkili_header).status_code == 404


def test_kisi_karti_ana_yap_plakalari_degistirir(client, yetkili_header):
    kisi = _kart_kisi_olustur(client, yetkili_header, "Kart Ana Yap", "34 KRT 601")
    pid = client.post(f"/kisiler/{kisi}/plakalar", json={"plaka_no": "34 KRT 602", "aciklama": "Eski araç"}, headers=yetkili_header).json()["id"]

    r = client.post(f"/kisiler/{kisi}/plakalar/{pid}/ana-yap", headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["plaka_no"] == "34 KRT 602"
    ekler = r.json()["ek_plakalar"]
    assert [e["plaka_no"] for e in ekler] == ["34 KRT 601"]
    assert ekler[0]["aktif"] is True and ekler[0]["aciklama"] is None
    # İki plaka da hâlâ yetkili
    for plaka in ("34 KRT 601", "34 KRT 602"):
        k = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
        assert k.json()["yetki_durumu"] == "yetkili", plaka


def test_kisi_karti_ana_plaka_degistirme_cakismada_409(client, yetkili_header):
    a = _kart_kisi_olustur(client, yetkili_header, "Kart Ana Cakisma A", "34 KRT 701")
    _kart_kisi_olustur(client, yetkili_header, "Kart Ana Cakisma B", "34 KRT 801")
    r = client.put(f"/kisiler/{a}", json={"plaka_no": "34 KRT 801"}, headers=yetkili_header)
    assert r.status_code == 409, r.text
    # Aynı plakayı (boşluksuz yazımla) yeniden göndermek çakışma SAYILMAZ
    r = client.put(f"/kisiler/{a}", json={"plaka_no": "34KRT701", "telefon": "555"}, headers=yetkili_header)
    assert r.status_code == 200, r.text


def test_kisi_karti_operator_olmayan_plaka_guncelleyemez(client, yetkili_header, izleyici_header):
    kisi = _kart_kisi_olustur(client, yetkili_header, "Kart Rol", "34 KRT 901")
    pid = client.post(f"/kisiler/{kisi}/plakalar", json={"plaka_no": "34 KRT 902"}, headers=yetkili_header).json()["id"]
    assert client.put(f"/kisiler/{kisi}/plakalar/{pid}", json={"aktif": False}, headers=izleyici_header).status_code == 403
    assert client.post(f"/kisiler/{kisi}/plakalar/{pid}/ana-yap", headers=izleyici_header).status_code == 403


# ------------------------------------------------------------------
# 2026-10-05 Kişiler ekranı arama kutusu: GET /kisiler?arama=
# ------------------------------------------------------------------

def test_kisi_arama_ek_plaka_telefon_ve_turkce_harf_duyarsiz(client, yetkili_header):
    r = client.post("/kisiler", json={
        "ad_soyad": "Gökhan Çiflikli", "plaka_no": "06 ARM 111", "tip": "abone",
        "telefon": "0555 987 65 43", "daire_departman": "Blok Zeta-9",
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    kisi_id = r.json()["id"]
    assert client.post(f"/kisiler/{kisi_id}/plakalar", json={"plaka_no": "34 ARM 222"}, headers=yetkili_header).status_code == 200

    def ara(metin):
        r = client.get("/kisiler", params={"arama": metin}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        return {k["id"] for k in r.json()}

    assert kisi_id in ara("Gökhan Çiflikli")
    assert kisi_id in ara("gokhan ciflikli"), "Türkçe harf (ö/ç/ş/ı/İ) duyarsız aranmalı"
    assert kisi_id in ara("GÖKHAN")
    assert kisi_id in ara("06arm111"), "ana plaka boşluksuz da bulunmalı"
    assert kisi_id in ara("34 ARM 222"), "EK plakayla da bulunmalı"
    assert kisi_id in ara("34arm"), "ek plakanın boşluksuz parçasıyla da bulunmalı"
    assert kisi_id in ara("987 65"), "telefonla bulunmalı"
    assert kisi_id in ara("zeta"), "daire/departmanla bulunmalı"
    assert kisi_id not in ara("hiçbirkişidebuyok123")
    # Boş / sadece boşluk arama = filtre yok
    assert kisi_id in ara("   ")


def test_kisi_arama_tip_filtresiyle_birlikte_calisir_ve_excel_indirir(client, yetkili_header):
    r = client.post("/kisiler", json={"ad_soyad": "Arama Personel Zxq", "plaka_no": "06 ZXQ 001", "tip": "personel"}, headers=yetkili_header)
    kisi_id = r.json()["id"]
    liste = client.get("/kisiler", params={"arama": "zxq", "tip": "abone"}, headers=yetkili_header).json()
    assert kisi_id not in {k["id"] for k in liste}
    liste = client.get("/kisiler", params={"arama": "zxq", "tip": "personel"}, headers=yetkili_header).json()
    assert kisi_id in {k["id"] for k in liste}
    rx = client.get("/disa-aktar/excel/kisiler", params={"arama": "zxq"}, headers=yetkili_header)
    assert rx.status_code == 200, rx.text


# ---------------------- SQL Server yedekleme (2026-10-05) ----------------------
# Gerçek bir SQL Server olmadan: mssql kipi ve backend.mssql_yedek çağrıları
# monkeypatch ile taklit edilir (modülün kendi mantığı tests/test_mssql_yedek.py'de).


def test_sistem_ayarlari_mssql_yedek_klasoru_bos_ve_yol_kabul_eder(client, yetkili_header, tmp_path):
    onceki = client.get("/sistem/ayarlar", headers=yetkili_header).json()["mssql_yedek_klasoru"]
    try:
        r = client.put("/sistem/ayarlar", json={"mssql_yedek_klasoru": ""}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        r = client.put("/sistem/ayarlar", json={"mssql_yedek_klasoru": r"D:\SQLYedek"}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        assert client.get("/sistem/ayarlar", headers=yetkili_header).json()["mssql_yedek_klasoru"] == r"D:\SQLYedek"
    finally:
        client.put("/sistem/ayarlar", json={"mssql_yedek_klasoru": onceki}, headers=yetkili_header)


def test_sistem_yedek_mssql_kipinde_yedek_alir_ve_json_doner(client, yetkili_header, monkeypatch):
    import backend.main as m

    monkeypatch.setattr(m, "_mssql_modu", lambda: True)
    monkeypatch.setattr(
        m, "_mssql_yedek_al_ve_dogrula",
        lambda ayarlar, otomatik: {"yol": r"C:\Yedek\pts_manuel_yedek_x.bak", "saglam": True, "dogrulama_hatasi": None},
    )
    r = client.get("/sistem/yedek", headers=yetkili_header)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["mod"] == "mssql" and v["saglam"] is True and v["yol"].endswith(".bak")


def test_sistem_yedek_mssql_kipinde_hata_500_ve_anlasilir_mesaj(client, yetkili_header, monkeypatch):
    import backend.main as m

    def patlat(ayarlar, otomatik):
        raise m.mssql_yedek.YedekHatasi("servis hesabı yazamıyor")

    monkeypatch.setattr(m, "_mssql_modu", lambda: True)
    monkeypatch.setattr(m, "_mssql_yedek_al_ve_dogrula", patlat)
    r = client.get("/sistem/yedek", headers=yetkili_header)
    assert r.status_code == 500
    assert "servis hesabı yazamıyor" in r.text


def test_sistem_yedek_mssql_operator_yetkisiz_403_doner(client, operator_header, monkeypatch):
    import backend.main as m

    monkeypatch.setattr(m, "_mssql_modu", lambda: True)
    assert client.get("/sistem/yedek", headers=operator_header).status_code == 403


def test_otomatik_yedek_liste_mssql_kipinde_msdb_gecmisini_gosterir(client, yetkili_header, monkeypatch):
    import backend.main as m

    monkeypatch.setattr(m, "_mssql_modu", lambda: True)
    monkeypatch.setattr(m.mssql_yedek, "etkin_yedek_klasoru", lambda engine, ayarlar: r"C:\Yedek")
    monkeypatch.setattr(
        m.mssql_yedek, "yedek_gecmisi",
        lambda engine, adet=30: [{"dosya_adi": "pts.bak", "yol": r"C:\pts.bak", "boyut_bayt": 10,
                                  "tarih_saat": "2026-01-01T10:00:00", "sadece_kopya": False}],
    )
    r = client.get("/sistem/yedek/otomatik-liste", headers=yetkili_header)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["mod"] == "mssql" and v["klasor"] == r"C:\Yedek"
    assert v["yedekler"][0]["dosya_adi"] == "pts.bak"
    assert v["uyari"]  # 2026 başındaki yedek bugüne göre eski


def test_otomatik_yedek_liste_mssql_msdb_hatasi_sessiz_degil(client, yetkili_header, monkeypatch):
    import backend.main as m

    def patlat(engine, adet=30):
        raise RuntimeError("SELECT permission was denied on the object 'backupset'")

    monkeypatch.setattr(m, "_mssql_modu", lambda: True)
    monkeypatch.setattr(m.mssql_yedek, "etkin_yedek_klasoru", lambda engine, ayarlar: r"C:\Yedek")
    monkeypatch.setattr(m.mssql_yedek, "yedek_gecmisi", patlat)
    v = client.get("/sistem/yedek/otomatik-liste", headers=yetkili_header).json()
    assert v["hata"] and "msdb" in v["hata"]


def test_otomatik_yedek_dogrula_mssql_yalnizca_gecmisteki_dosyayi_dogrular(client, yetkili_header, monkeypatch):
    import backend.main as m

    dogrulananlar = []
    monkeypatch.setattr(m, "_mssql_modu", lambda: True)
    monkeypatch.setattr(
        m.mssql_yedek, "yedek_gecmisi",
        lambda engine, adet=30: [{"dosya_adi": "pts.bak", "yol": r"C:\pts.bak", "boyut_bayt": 1,
                                  "tarih_saat": "2026-01-01T10:00:00", "sadece_kopya": False}],
    )
    monkeypatch.setattr(m.mssql_yedek, "yedegi_dogrula", lambda engine, yol: dogrulananlar.append(yol) or (True, None))
    r = client.post("/sistem/yedek/otomatik-liste/pts.bak/dogrula", headers=yetkili_header)
    assert r.status_code == 200 and r.json()["saglam"] is True
    assert dogrulananlar == [r"C:\pts.bak"]
    r2 = client.post("/sistem/yedek/otomatik-liste/baska.bak/dogrula", headers=yetkili_header)
    assert r2.status_code == 404
    assert dogrulananlar == [r"C:\pts.bak"]  # kullanıcı girdisi RESTORE'a gitmedi


def test_sistem_saglik_mssql_kipinde_yedek_durumu_msdb_den_gelir(client, yetkili_header, monkeypatch):
    import backend.main as m

    monkeypatch.delenv("PTS_SQL_YEDEK_KLASORU", raising=False)
    monkeypatch.setattr(m, "_mssql_modu", lambda: True)
    monkeypatch.setattr(
        m.mssql_yedek, "son_yedek_ozeti",
        lambda engine: {"basarili": True, "son_yedek_zamani": "2026-01-01T10:00:00", "gecikmis": True},
    )
    assert m._son_yedek_bilgisini_al() == {"izleniyor": True, "son_yedek_zamani": "2026-01-01T10:00:00", "yedek_gecikmis": True}
    monkeypatch.setattr(
        m.mssql_yedek, "son_yedek_ozeti",
        lambda engine: {"basarili": False, "son_yedek_zamani": None, "gecikmis": None},
    )
    assert m._son_yedek_bilgisini_al()["izleniyor"] is False


# ---------------------- Kişiler toplu işlemler / yeniden bağlama (2026-10-05) ----------------------
# İşlev mantığı tests/test_kisi_toplu_islemler.py'de izole bellek veritabanıyla
# test edilir; burada yalnızca yol/yetki/doğrulama HTTP üzerinden (ve paylaşımlı
# veritabanını DEĞİŞTİRMEDEN) denenir.

def test_kisi_toplu_islem_izleyici_403_doner(client, izleyici_header):
    r = client.post("/kisiler/toplu-islem", json={"ids": [1], "islem": "pasif"}, headers=izleyici_header)
    assert r.status_code == 403, r.text


def test_kisi_toplu_islem_gecersiz_islem_422_doner(client, yetkili_header):
    r = client.post("/kisiler/toplu-islem", json={"ids": [1], "islem": "yoket"}, headers=yetkili_header)
    assert r.status_code == 422, r.text
    r2 = client.post("/kisiler/toplu-islem", json={"ids": [], "islem": "pasif"}, headers=yetkili_header)
    assert r2.status_code == 422, r2.text


def test_kisi_toplu_islem_olmayan_kisiler_404_doner(client, yetkili_header):
    r = client.post("/kisiler/toplu-islem", json={"ids": [987654, 987655], "islem": "pasif"}, headers=yetkili_header)
    assert r.status_code == 404, r.text


def test_kisi_toplu_islem_operator_silemez_403_doner(client, operator_header):
    r = client.post("/kisiler/toplu-islem", json={"ids": [987654], "islem": "sil"}, headers=operator_header)
    assert r.status_code == 403, r.text


def test_kisi_toplu_islem_pasif_yapar_ve_aktif_geri_alir(client, yetkili_header):
    a = client.post("/kisiler", json={"ad_soyad": "Toplu A", "plaka_no": "34 TPA 001", "tip": "abone"}, headers=yetkili_header).json()
    b = client.post("/kisiler", json={"ad_soyad": "Toplu B", "plaka_no": "34 TPB 002", "tip": "abone"}, headers=yetkili_header).json()
    r = client.post("/kisiler/toplu-islem", json={"ids": [a["id"], b["id"]], "islem": "pasif"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["islenen"] == 2
    assert client.get(f"/kisiler/{a['id']}", headers=yetkili_header).json()["aktif"] is False
    r2 = client.post("/kisiler/toplu-islem", json={"ids": [a["id"], b["id"]], "islem": "aktif"}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert client.get(f"/kisiler/{b['id']}", headers=yetkili_header).json()["aktif"] is True


def test_gecmis_yeniden_bagla_operator_403_doner(client, operator_header):
    assert client.post("/kisiler/gecmis-kayitlari-yeniden-bagla", headers=operator_header).status_code == 403


def test_gecmis_yeniden_bagla_onizleme_sayilari_doner_ve_yazmaz(client, yetkili_header):
    r = client.post("/kisiler/gecmis-kayitlari-yeniden-bagla", headers=yetkili_header)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["uygulandi"] is False and v["yetkisiz_duzeltilen"] == 0
    for alan in ("baglanan_kayit", "etkilenen_kisi", "yetkisiz_aday", "eslesmeyen_yetkili"):
        assert isinstance(v[alan], int), alan


def test_toplu_import_gecersiz_mod_400_doner(client, yetkili_header):
    r = client.post(
        "/kisiler/toplu-import?mod=sil",
        files={"dosya": ("k.xlsx", b"x", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=yetkili_header,
    )
    assert r.status_code == 400, r.text


# ---------------------- Aynı gün notu otomatik taşıma (2026-10-05) ----------------------

def test_kamera_gecisi_ayni_gunku_onceki_notu_devralir(client, yetkili_header):
    plaka, kamera = "34 NTA 701", "NOT-TASI-KAM"
    # İlk geçiş (aynı kamera: çapraz-kamera tekrar filtresine takılmasın) not ile kaydedilir.
    r = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": kamera, "yon": "cikis", "not_metni": "HAMITABAT"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    sonraki = _otomatik_kayit(client, plaka, kamera, kare=5, yon="giris")
    assert sonraki["not_metni"] == "HAMITABAT"
    uc = _otomatik_kayit(client, plaka, kamera, kare=5, yon="cikis")
    assert uc["not_metni"] == "HAMITABAT"  # zincir devam eder
    # Başka bir plaka etkilenmez.
    diger = _otomatik_kayit(client, "34 NTB 702", kamera, kare=5)
    assert diger["not_metni"] is None


def test_kamera_gecisi_degistirilen_notu_son_hali_ile_devralir_silineni_tasimaz(client, yetkili_header):
    plaka, kamera = "34 NTC 703", "NOT-DEGIS-KAM"
    client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": kamera, "yon": "giris", "not_metni": "ESKİ NOT"},
                headers=yetkili_header)
    ikinci = _otomatik_kayit(client, plaka, kamera, kare=5)
    assert ikinci["not_metni"] == "ESKİ NOT"
    # Görevli en son geçişin notunu değiştirir -> sonraki geçiş YENİ notu alır.
    r = client.patch(f"/kayitlar/{ikinci['id']}", json={"not_metni": "YENİ NOT"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert _otomatik_kayit(client, plaka, kamera, kare=5)["not_metni"] == "YENİ NOT"
    # Bu kez notu bilerek siler -> taşıma durur.
    uc = _otomatik_kayit(client, plaka, kamera, kare=5)
    r2 = client.patch(f"/kayitlar/{uc['id']}", json={"not_metni": ""}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert _otomatik_kayit(client, plaka, kamera, kare=5)["not_metni"] is None


def test_kamera_gecisi_dunun_notunu_devralmaz(client):
    from backend.database import SessionLocal
    from backend import models

    plaka, kamera = "34 NTD 704", "NOT-DUN-KAM"
    db = SessionLocal()
    try:
        db.add(models.Kayit(plaka_no=plaka, kamera_id=kamera, yon="giris", yetki_durumu="yetkili",
                            not_metni="DÜNKÜ NOT", tarih_saat=datetime.now() - timedelta(days=1)))
        db.commit()
    finally:
        db.close()
    assert _otomatik_kayit(client, plaka, kamera, kare=5)["not_metni"] is None


# ------------------------------------------------------------------
# İçerideki Araçlar (2026-10-12)
# ------------------------------------------------------------------

def _kayit_ekle_db(plaka, yon, yetki="yetkili", kamera="NIZ-GIRIS", once=timedelta(minutes=5), **ek):
    """Kaydı doğrudan veritabanına ekler: zamanı serbestçe verebilmek ve
    çapraz kamera tekrar bastırmasına takılmamak için."""
    from backend.database import SessionLocal
    from backend import models as _models
    db = SessionLocal()
    try:
        k = _models.Kayit(plaka_no=plaka, kamera_id=kamera, yon=yon, yetki_durumu=yetki,
                          tarih_saat=datetime.now() - once, **ek)
        db.add(k)
        db.commit()
        return k.id
    finally:
        db.close()


def _iceride(client, header):
    r = client.get("/araclar/iceridedurum", headers=header)
    assert r.status_code == 200, r.text
    veri = r.json()
    return veri, {a["plaka_no"]: a for a in veri["araclar"]}, {a["plaka_no"]: a for a in veri["onaysiz"]}


def test_iceride_onayli_ziyaretci_sayilir_ve_cikisi_yetkisiz_olsa_da_cikar(client, operator_header):
    _kayit_ekle_db("34 ICR 01", "giris", "ziyaretci_onayli", misafir_adi="Ali Kargo", not_metni="Teslimat")
    veri, araclar, _ = _iceride(client, operator_header)
    a = araclar["34 ICR 01"]
    assert (a["kim"], a["tip"], a["ziyaretci"], a["not_metni"]) == ("Ali Kargo", "Ziyaretçi", True, "Teslimat")
    assert veri["iceride_sayisi"] == len(veri["araclar"]) and veri["ziyaretci_sayisi"] >= 1

    # Ziyaretçinin çıkışı tanımsız plaka olarak "yetkisiz" kaydedilir -- yine de çıkıştır.
    _kayit_ekle_db("34 ICR 01", "cikis", "yetkisiz", kamera="NIZ-CIKIS", once=timedelta(minutes=1))
    _, araclar, onaysiz = _iceride(client, operator_header)
    assert "34 ICR 01" not in araclar and "34 ICR 01" not in onaysiz


def test_iceride_bir_kapidan_girip_digerinden_cikan_disarida(client, operator_header):
    _kayit_ekle_db("34 ICR 02", "giris", kamera="NIZ-GIRIS", once=timedelta(hours=2))
    _kayit_ekle_db("34 ICR 02", "cikis", kamera="LOJMAN-CIKIS", once=timedelta(hours=1))
    _, araclar, _ = _iceride(client, operator_header)
    assert "34 ICR 02" not in araclar


def test_iceride_onaylanmamis_giris_ayri_listede_ve_24_saatle_sinirli(client, operator_header):
    _kayit_ekle_db("34 ICR 03", "giris", "yetkisiz", once=timedelta(hours=2))
    _kayit_ekle_db("34 ICR 04", "giris", "yetkisiz", once=timedelta(hours=30))
    _, araclar, onaysiz = _iceride(client, operator_header)
    assert "34 ICR 03" in onaysiz and "34 ICR 03" not in araclar
    assert "34 ICR 04" not in onaysiz and "34 ICR 04" not in araclar


def test_iceride_takip_suresinden_eski_giris_sayilmaz(client, operator_header):
    _kayit_ekle_db("34 ICR 05", "giris", once=timedelta(days=40))  # çıkışı okunamamış eski giriş
    _kayit_ekle_db("34 ICR 06", "giris", once=timedelta(days=20))  # lojmanda günlerdir duran araç
    _, araclar, _ = _iceride(client, operator_header)
    assert "34 ICR 05" not in araclar and "34 ICR 06" in araclar


def test_iceride_kisi_bilgisi_ve_tipi(client, operator_header):
    r = client.post("/kisiler", json={"ad_soyad": "Ayşe Demir", "plaka_no": "34 ICR 07", "tip": "abone",
                                      "daire_departman": "A Blok 5"}, headers=operator_header)
    assert r.status_code == 200, r.text
    _kayit_ekle_db("34 ICR 07", "giris", kisi_id=r.json()["id"], once=timedelta(days=2))
    _, araclar, _ = _iceride(client, operator_header)
    a = araclar["34 ICR 07"]
    assert (a["kim"], a["tip"], a["ziyaretci"], a["uyari"]) == ("Ayşe Demir – A Blok 5", "Abone", False, None)


def test_iceride_kamera_kisitli_hesap_yalnizca_kendi_kapisindan_gireni_gorur(client, operator_header, monkeypatch):
    _kayit_ekle_db("34 ICR 08", "giris", kamera="LOJMAN-GIRIS")
    _kayit_ekle_db("34 ICR 09", "giris", kamera="NIZ-GIRIS")
    monkeypatch.setattr(pts_main, "_kullanicinin_izinli_kamera_adlari", lambda k: {"LOJMAN-GIRIS"})
    _, araclar, _ = _iceride(client, operator_header)
    assert "34 ICR 08" in araclar and "34 ICR 09" not in araclar


def test_iceriden_cikar_araci_listeden_dusurur_ve_geri_alinir(client, operator_header):
    kid = _kayit_ekle_db("34 ICR 20", "giris", once=timedelta(days=3))
    r = client.post("/araclar/iceriden-cikar", json={"kayit_idleri": [kid]}, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["cikarilan"] == 1
    veri, araclar, _ = _iceride(client, operator_header)
    assert "34 ICR 20" not in araclar
    elle = {a["plaka_no"]: a for a in veri["elle_cikarilan"]}
    assert elle["34 ICR 20"]["elle_cikis_yapan"] and elle["34 ICR 20"]["kayit_id"] == kid
    # Tekrar çıkarmak bir şey değiştirmez.
    assert client.post("/araclar/iceriden-cikar", json={"kayit_idleri": [kid]}, headers=operator_header).json()["cikarilan"] == 0
    r2 = client.post("/araclar/iceriden-cikar/geri-al", json={"kayit_idleri": [kid]}, headers=operator_header)
    assert r2.status_code == 200 and r2.json()["geri_alinan"] == 1
    veri, araclar, _ = _iceride(client, operator_header)
    assert "34 ICR 20" in araclar and all(a["plaka_no"] != "34 ICR 20" for a in veri["elle_cikarilan"])


def test_iceriden_cikarilan_arac_yeniden_girince_listeye_doner(client, operator_header):
    kid = _kayit_ekle_db("34 ICR 21", "giris", once=timedelta(days=2))
    client.post("/araclar/iceriden-cikar", json={"kayit_idleri": [kid]}, headers=operator_header)
    _kayit_ekle_db("34 ICR 21", "giris", once=timedelta(minutes=1))
    veri, araclar, _ = _iceride(client, operator_header)
    assert "34 ICR 21" in araclar and all(a["plaka_no"] != "34 ICR 21" for a in veri["elle_cikarilan"])


def test_iceriden_cikar_kurallari(client, operator_header, izleyici_header):
    giris = _kayit_ekle_db("34 ICR 22", "giris", once=timedelta(hours=30))
    cikis = _kayit_ekle_db("34 ICR 23", "cikis")
    assert client.post("/araclar/iceriden-cikar", json={"kayit_idleri": [giris]}, headers=izleyici_header).status_code == 403
    assert client.post("/araclar/iceriden-cikar", json={"kayit_idleri": [cikis]}, headers=operator_header).status_code == 400
    assert client.post("/araclar/iceriden-cikar", json={"kayit_idleri": [99999999]}, headers=operator_header).status_code == 404
    assert client.post("/araclar/iceriden-cikar", json={"kayit_idleri": []}, headers=operator_header).status_code == 422


@pytest.mark.parametrize("giris, simdi, ziyaretci, beklenen", [
    ("2026-10-12 09:00", "2026-10-12 12:59", True, None),     # 3 sa 59 dk
    ("2026-10-12 09:00", "2026-10-12 13:00", True, "uzun"),   # 4 saat: turuncu
    ("2026-10-11 22:00", "2026-10-12 00:30", True, "gece"),   # gece yarısını geçti: kırmızı
    ("2026-10-10 08:00", "2026-10-12 12:00", False, None),    # personel/abone işaretlenmez
])
def test_iceride_ziyaretci_sure_uyarisi(giris, simdi, ziyaretci, beklenen):
    from backend import models as _models
    k = _models.Kayit(id=1, plaka_no="34 ICR 10", kamera_id="K", yon="giris",
                      yetki_durumu="ziyaretci_onayli" if ziyaretci else "yetkili",
                      tarih_saat=datetime.strptime(giris, "%Y-%m-%d %H:%M"))
    satir = pts_main._iceride_satiri(k, None, datetime.strptime(simdi, "%Y-%m-%d %H:%M"), uyari_saat=4)
    assert satir["uyari"] == beklenen
    assert pts_main._iceride_satiri(k, None, datetime.strptime(simdi, "%Y-%m-%d %H:%M"), uyari_saat=0)["uyari"] is None


# ------------------------------------------------------------------
# Nöbet defteri -- vardiya devir-teslim notları (2026-10-12)
# ------------------------------------------------------------------

def test_nobet_notu_yazilir_ve_baskasinin_okunmamislarinda_gorunur(client, yetkili_header, operator_header):
    _, giden = _rbac_guvenlik_kullanici_olustur_vardiyali(client, yetkili_header, "A")
    r = client.post("/nobet-defteri", json={"metin": "  34 NBT 01 yarın 09:00'da gelecek, içeri alın  ", "kapi": "Lojman"},
                    headers=giden)
    assert r.status_code == 200, r.text
    n = r.json()
    assert (n["metin"], n["kapi"], n["vardiya_adi"], n["kapali"], n["benim_notum"], n["okundu"]) == (
        "34 NBT 01 yarın 09:00'da gelecek, içeri alın", "Lojman", "A", False, True, True)
    # Yazan kendi notunu "okunmamış" olarak görmez; başkası görür.
    assert n["id"] not in [x["id"] for x in client.get("/nobet-defteri/okunmamis", headers=giden).json()]
    gelen_okunmamis = client.get("/nobet-defteri/okunmamis", headers=operator_header).json()
    assert n["id"] in [x["id"] for x in gelen_okunmamis]


def test_nobet_notu_okudum_kaydedilir_ve_tekrarlanabilir(client, yetkili_header, operator_header):
    n = client.post("/nobet-defteri", json={"metin": "NBT okuma testi"}, headers=yetkili_header).json()
    assert n["kapi"] == "Genel"
    for _ in range(2):  # ikinci çağrı da sorunsuz (tekrarlanabilir)
        r = client.post("/nobet-defteri/okudum", json={"not_idleri": [n["id"]]}, headers=operator_header)
        assert r.status_code == 200, r.text
    assert n["id"] not in [x["id"] for x in client.get("/nobet-defteri/okunmamis", headers=operator_header).json()]
    liste = client.get("/nobet-defteri", params={"ara": "NBT okuma testi"}, headers=yetkili_header).json()
    me = client.get("/auth/me", headers=operator_header).json()["kullanici_adi"]
    assert [o["kullanici_adi"] for o in liste[0]["okuyanlar"]] == [me], "iki 'Okudum' tek okuma kaydı olmalı"
    r = client.post("/nobet-defteri/okudum", json={"not_idleri": [999999]}, headers=operator_header)
    assert r.status_code == 404


def test_nobet_notu_kapatilinca_acik_listeden_ve_okunmamislardan_cikar(client, yetkili_header, operator_header):
    n = client.post("/nobet-defteri", json={"metin": "NBT Lojman bariyeri takılıyor", "kapi": "Lojman"},
                    headers=yetkili_header).json()
    r = client.post(f"/nobet-defteri/{n['id']}/kapat", json={"kapanis_notu": "Tamir edildi"}, headers=operator_header)
    assert r.status_code == 200, r.text
    assert (r.json()["kapali"], r.json()["kapanis_notu"]) == (True, "Tamir edildi")
    assert r.json()["kapatan_adi"]
    acik = [x["id"] for x in client.get("/nobet-defteri", headers=operator_header).json()]
    kapali = [x["id"] for x in client.get("/nobet-defteri", params={"durum": "kapali"}, headers=operator_header).json()]
    assert n["id"] not in acik and n["id"] in kapali
    assert n["id"] not in [x["id"] for x in client.get("/nobet-defteri/okunmamis", headers=operator_header).json()]
    assert client.post(f"/nobet-defteri/{n['id']}/kapat", json={}, headers=operator_header).status_code == 409
    eylemler = [d["eylem"] for d in client.get("/denetim-kayitlari", headers=yetkili_header).json()]
    assert "nobet_notu_ekle" in eylemler and "nobet_notu_kapat" in eylemler


def test_nobet_defteri_yetki_ve_dogrulama(client, yetkili_header, izleyici_header):
    assert client.post("/nobet-defteri", json={"metin": "izleyici yazamaz"}, headers=izleyici_header).status_code == 403
    assert client.get("/nobet-defteri", headers=izleyici_header).status_code == 200
    assert client.post("/nobet-defteri", json={"metin": "   "}, headers=yetkili_header).status_code in (400, 422)
    assert client.post("/nobet-defteri", json={"metin": "x" * 1001}, headers=yetkili_header).status_code == 422
    assert client.get("/nobet-defteri").status_code == 401


def test_nobet_defteri_kapi_filtresi_ve_kapi_onerileri(client, yetkili_header):
    client.post("/nobet-defteri", json={"metin": "NBT kapı filtresi", "kapi": "Ana Nizamiye"}, headers=yetkili_header)
    liste = client.get("/nobet-defteri", params={"kapi": "Ana Nizamiye", "ara": "kapı filtresi"}, headers=yetkili_header).json()
    assert len(liste) == 1 and liste[0]["kapi"] == "Ana Nizamiye"
    assert client.get("/nobet-defteri", params={"kapi": "Lojman", "ara": "kapı filtresi"}, headers=yetkili_header).json() == []
    kapilar = client.get("/nobet-defteri/kapilar", headers=yetkili_header).json()
    assert kapilar[:3] == ["Genel", "Ana Nizamiye", "Lojman"] and len(kapilar) == len(set(kapilar))


# ------------------------------------------------------------------
# Vardiya çizelgesi -- Lojman A/B/C/D girişsiz (2026-10-12)
# ------------------------------------------------------------------

@pytest.fixture
def cizelge_kameralari(monkeypatch):
    """Lojman ("lojman" adlı) ve Ana Nizamiye kameraları; ayar None => adında lojman geçenler."""
    monkeypatch.setattr(pts_main, "_kameralari_oku", lambda: [
        {"id": "kam-loj", "ad": "Lojman"}, {"id": "kam-loj1", "ad": "Lojman1"}, {"id": "kam-niz", "ad": "Nizamıye"},
    ])


def _kayit_zamanli(plaka, kamera, zaman):
    from backend.database import SessionLocal
    from backend import models as _models
    db = SessionLocal()
    try:
        k = _models.Kayit(plaka_no=plaka, kamera_id=kamera, yon="giris", yetki_durumu="yetkili", tarih_saat=zaman)
        db.add(k)
        db.commit()
        return k.id
    finally:
        db.close()


@pytest.mark.parametrize("plaka, zaman, beklenen", [
    ("34 CZL 01", datetime(2026, 10, 12, 10, 0), "C"),   # sabah
    ("34 CZL 02", datetime(2026, 10, 12, 15, 0), "D"),   # akşam başlangıcı
    ("34 CZL 03", datetime(2026, 10, 13, 2, 30), "A"),   # 12 Ekim gecesi, ertesi gün 02:30
    ("34 CZL 04", datetime(2026, 10, 1, 3, 0), "B"),     # 30 Eylül gecesi (döngüden)
    ("34 CZL 05", datetime(2026, 11, 1, 8, 0), "C"),     # Kasım: 20 günlük döngü
])
def test_lojman_gecisi_cizelgeden_vardiya_alir(client, yetkili_header, cizelge_kameralari, plaka, zaman, beklenen):
    _kayit_zamanli(plaka, "Lojman1", zaman)
    r = client.get("/kayitlar", params={"plaka": plaka}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()[0]["vardiya_adi"] == beklenen
    bulunan = client.get("/kayitlar", params={"plaka": plaka, "vardiya_adi": beklenen}, headers=yetkili_header).json()
    assert len(bulunan) == 1
    baska = "A" if beklenen != "A" else "B"
    assert client.get("/kayitlar", params={"plaka": plaka, "vardiya_adi": baska}, headers=yetkili_header).json() == []


def test_ana_nizamiye_gecisi_cizelgeden_etiket_almaz(client, yetkili_header, cizelge_kameralari):
    _kayit_zamanli("34 CZL 06", "Nizamıye", datetime(2026, 10, 12, 10, 0))
    r = client.get("/kayitlar", params={"plaka": "34 CZL 06"}, headers=yetkili_header).json()
    assert r[0]["vardiya_adi"] is None
    assert client.get("/kayitlar", params={"plaka": "34 CZL 06", "vardiya_adi": "C"}, headers=yetkili_header).json() == []


def test_raporda_cizelge_vardiyasi_ve_saatleri(client, yetkili_header, cizelge_kameralari):
    from backend.database import SessionLocal
    from backend import models as _models
    kid = _kayit_zamanli("34 CZL 07", "Lojman", datetime(2026, 10, 12, 23, 30))
    db = SessionLocal()
    try:
        kayit = db.get(_models.Kayit, kid)
        assert pts_main._vardiya_etiketleri_haritasi([kayit], db)[kid] == "A vardiyası (23:00-07:00)"
    finally:
        db.close()


def test_cizelge_ay_gorunumu(client, operator_header, cizelge_kameralari):
    r = client.get("/vardiya-cizelgesi", params={"yil": 2026, "ay": 10}, headers=operator_header)
    assert r.status_code == 200, r.text
    v = r.json()
    assert len(v["gunler"]) == 31 and {g["kaynak"] for g in v["gunler"]} == {"liste"}
    g12 = v["gunler"][11]
    assert (g12["gun"], g12["sabah"], g12["aksam"], g12["gece"], g12["tatil"]) == ("2026-10-12", "C", "D", "A", "B")
    assert v["kameralar"] == ["Lojman", "Lojman1"]
    kasim = client.get("/vardiya-cizelgesi", params={"yil": 2026, "ay": 11}, headers=operator_header).json()
    assert {g["kaynak"] for g in kasim["gunler"]} == {"otomatik"} and len(kasim["gunler"]) == 30


def test_cizelge_ay_listesi_girilir_ve_sonraki_aylar_ondan_devam_eder(client, yetkili_header, operator_header, cizelge_kameralari):
    # Aralık 2026 için farklı (4 günlük) bir düzen girilir; Ocak 2027 bundan devam etmeli.
    s, a, g = ("ABCD" * 8)[:31], ("BCDA" * 8)[:31], ("CDAB" * 8)[:31]
    govde = {"sabah": s, "aksam": a, "gece": g}
    assert client.put("/vardiya-cizelgesi/2026/12", json=govde, headers=operator_header).status_code == 403
    assert client.put("/vardiya-cizelgesi/2026/12", json={**govde, "sabah": "A" * 31}, headers=yetkili_header).status_code == 400
    r = client.put("/vardiya-cizelgesi/2026/12", json=govde, headers=yetkili_header)
    assert r.status_code == 200, r.text
    aralik = r.json()["gunler"]
    assert {x["kaynak"] for x in aralik} == {"liste"} and aralik[0]["sabah"] == "A"
    ocak = client.get("/vardiya-cizelgesi", params={"yil": 2027, "ay": 1}, headers=yetkili_header).json()["gunler"]
    # 1 Ocak = döngüde 31 Aralık'tan sonraki gün: son 20 gün 12-31 Aralık, 1 Ocak = 12 Aralık
    assert (ocak[0]["sabah"], ocak[0]["aksam"], ocak[0]["gece"]) == (s[11], a[11], g[11])
    # Ekim listesi etkilenmez; girilmeyen Kasım boş kalmaz, Ekim'in döngüsünden devam eder.
    ekim = client.get("/vardiya-cizelgesi", params={"yil": 2026, "ay": 10}, headers=yetkili_header).json()["gunler"]
    assert ekim[11]["sabah"] == "C"
    kasim = client.get("/vardiya-cizelgesi", params={"yil": 2026, "ay": 11}, headers=yetkili_header).json()["gunler"]
    assert len(kasim) == 30 and (kasim[0]["sabah"], kasim[0]["aksam"], kasim[0]["gece"]) == ("C", "D", "A")



def test_arac_kaydi_led_gonderimini_beklemez(client, yetkili_header, monkeypatch):
    """2026-10-12 ("sistem çok ağır çalışıyor"): Huidu'ya yazmak ~1 sn sürüyor;
    kayıt akışı onu beklediği için async uç noktada tüm sunucu donuyordu."""
    import threading
    import time as _time
    birak = threading.Event()
    gonderilen = []

    def yavas_led(mesaj, satirlar=None, **_):
        birak.wait(5)
        gonderilen.append(satirlar)
        return True

    monkeypatch.setattr(pts_main.led_panel, "led_mesaj_gonder", yavas_led)
    t = _time.perf_counter()
    r = client.post("/kayitlar", json={"plaka_no": "34 LED 77", "kamera_id": "TEST", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert _time.perf_counter() - t < 2, "kayıt LED gönderimini beklememeli"
    assert gonderilen == []
    birak.set()
    pts_main._led_kuyrugunu_bekle()
    assert gonderilen and gonderilen[0][1] == "34 LED 77"
    durum = client.get("/led/durum", headers=yetkili_header).json()
    assert any("34 LED 77" in m["mesaj"] and m["basarili"] for m in durum["son_mesajlar"])


def test_elle_girilen_kayit_canli_bildirimi_tetikler(client, yetkili_header, monkeypatch):
    """2026-10-12: POST /kayitlar senkron uç nokta (threadpool); kayıt akışındaki
    asyncio.get_event_loop() orada RuntimeError verdiği için canlı ekran (SSE) ve
    webhook bildirimi SESSİZCE atlanıyordu."""
    import threading
    gelen, olay = [], threading.Event()

    async def sahte_sse(olay_turu, veri, db=None):
        gelen.append((olay_turu, veri["plaka_no"]))
        olay.set()

    monkeypatch.setattr(pts_main, "_sse_yayinla", sahte_sse)
    r = client.post("/kayitlar", json={"plaka_no": "34 SSE 01", "kamera_id": "TEST", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert olay.wait(5), "canlı bildirim gönderilmedi"
    assert ("kayit", "34 SSE 01") in gelen


def test_olay_dongusunde_calistir_baska_is_parcaciginda():
    import asyncio
    import threading
    dongu = asyncio.new_event_loop()
    t = threading.Thread(target=dongu.run_forever, daemon=True)
    t.start()
    eski = pts_main._ana_olay_dongusu
    pts_main._ana_olay_dongusu = dongu
    bitti = threading.Event()

    async def is_():
        assert threading.current_thread() is t
        bitti.set()

    try:
        pts_main._olay_dongusunde_calistir(is_())  # test iş parçacığından (döngü yok)
        assert bitti.wait(5)
    finally:
        pts_main._ana_olay_dongusu = eski
        dongu.call_soon_threadsafe(dongu.stop)
        t.join(5)
        dongu.close()


def test_kamera_okumasi_farkliysa_kayitta_saklanir_ve_filtrelenir(client, yetkili_header):
    """2026-10-12: kameranın kendi ANPR'ı kayıttan FARKLI bir plaka okuduysa
    kayıt "Kontrol gerekli" diye işaretlenir (kamera_okumasi); aynıysa ya da
    boşsa işaret konmaz. "Kameranın okuması farklı" filtresi ve "riskli"
    filtresi bu kayıtları getirir."""
    farkli = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 KOF 101", "kamera_id": "KOF-KAM", "guven_skoru": 0.99,
        "dogrulama_kare_sayisi": 8, "farkli_okuma_sayisi": 2, "kamera_okumasi": "34 KOF 107",
    }).json()
    assert farkli["kamera_okumasi"] == "34 KOF 107"
    ayni = client.post("/kayitlar/otomatik", data={
        "plaka_no": "34 KOF 102", "kamera_id": "KOF-KAM", "guven_skoru": 0.99,
        "dogrulama_kare_sayisi": 8, "kamera_okumasi": "34KOF102",
    }).json()
    assert ayni["kamera_okumasi"] is None
    bos = _otomatik_kayit(client, "34 KOF 103", "KOF-KAM", kare=8)
    assert bos["kamera_okumasi"] is None

    def idler(deger):
        r = client.get("/kayitlar", params={"plaka": "34 KOF", "dogrulama": deger}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        return {k["id"] for k in r.json()}

    assert idler("kamera_farkli") == {farkli["id"]}
    assert farkli["id"] in idler("riskli")
    assert ayni["id"] not in idler("riskli")


def test_sonradan_gelen_kamera_okumasi_son_kaydi_isaretler(client, yetkili_header):
    kayit = _otomatik_kayit(client, "34 KOG 201", "KOG-KAM", kare=6)
    baska_kamera = _otomatik_kayit(client, "34 KOG 202", "KOG-KAM-2", kare=6)

    r = client.post("/kayitlar/otomatik/kamera-okumasi", data={
        "plaka_no": "34 KOG 201", "kamera_id": "KOG-KAM", "kamera_okumasi": "34 KOG 207",
    })
    assert r.status_code == 200, r.text
    assert r.json() == {"guncellendi": True, "kayit_id": kayit["id"], "kamera_okumasi": "34 KOG 207"}

    # İkinci bildirim ilk işareti değiştirmez; başka kameranın kaydı ve
    # eşleşmeyen plaka hiç etkilenmez.
    r = client.post("/kayitlar/otomatik/kamera-okumasi", data={
        "plaka_no": "34 KOG 201", "kamera_id": "KOG-KAM", "kamera_okumasi": "34 KOG 208",
    })
    assert r.json()["guncellendi"] is False
    r = client.post("/kayitlar/otomatik/kamera-okumasi", data={
        "plaka_no": "34 KOG 202", "kamera_id": "KOG-KAM", "kamera_okumasi": "34 KOG 209",
    })
    assert r.json() == {"guncellendi": False, "sebep": "kayit_bulunamadi"}

    liste = {k["id"]: k["kamera_okumasi"] for k in
             client.get("/kayitlar", params={"plaka": "34 KOG"}, headers=yetkili_header).json()}
    assert liste[kayit["id"]] == "34 KOG 207"
    assert liste[baska_kamera["id"]] is None


def test_sonradan_gelen_kamera_okumasi_kamera_anahtari_ister(client, monkeypatch):
    monkeypatch.setenv("PTS_KAMERA_ANAHTARI", "gizli-anahtar")
    r = client.post("/kayitlar/otomatik/kamera-okumasi", data={
        "plaka_no": "34 KOG 301", "kamera_id": "KOG-KAM", "kamera_okumasi": "34 KOG 307",
    })
    assert r.status_code == 401


def test_kamera_yon_filtresi_roiye_dokunmadan_kaydedilir_ve_kapatilir(client, operator_header, roi_test_kamera_id):
    """2026-10-14: hareket yönü filtresi ROI penceresinden ayarlanır; yalnızca
    yon_filtresi gönderilirse mevcut tespit alanı korunur."""
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                     json={"x1": 10, "y1": 5, "x2": 90, "y2": 95}, headers=operator_header)
    assert r.status_code == 200, r.text

    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi", json={"yon_filtresi": "yaklasan"}, headers=operator_header)
    assert r.status_code == 200, r.text
    assert r.json()["yon_filtresi"] == "yaklasan"
    assert r.json()["roi"] == {"x1": 10.0, "y1": 5.0, "x2": 90.0, "y2": 95.0}

    # Alanla birlikte gönderilince ikisi de kaydedilir.
    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi",
                     json={"x1": 0, "y1": 0, "x2": 50, "y2": 50, "yon_filtresi": "uzaklasan"}, headers=operator_header)
    assert r.json()["yon_filtresi"] == "uzaklasan"
    assert r.json()["roi"] == {"x1": 0.0, "y1": 0.0, "x2": 50.0, "y2": 50.0}

    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi", json={"yon_filtresi": "kapali"}, headers=operator_header)
    assert r.json().get("yon_filtresi") is None
    assert r.json()["roi"] == {"x1": 0.0, "y1": 0.0, "x2": 50.0, "y2": 50.0}

    r = client.patch(f"/kameralar/{roi_test_kamera_id}/roi", json={"yon_filtresi": "sola"}, headers=operator_header)
    assert r.status_code == 422


def test_alarmlar_haric_tip_filtresi(client, yetkili_header):
    """2026-10-14: Son Geçişler panelindeki alarm satırlarından yetkisiz /
    süresi dolmuş araç alarmları çıkarılır (geçiş satırı zaten işaretli);
    kara liste alarmı görünmeye devam eder."""
    r = client.post("/kara-listesi", json={"plaka_no": "34 HRC 999", "sebep": "test"}, headers=yetkili_header)
    assert r.status_code in (200, 201), r.text
    client.post("/kayitlar/otomatik", data={"plaka_no": "34 HRC 999", "kamera_id": "HRC-KAM", "guven_skoru": 0.99})
    client.post("/kayitlar/otomatik", data={"plaka_no": "34 HRC 998", "kamera_id": "HRC-KAM", "guven_skoru": 0.99})

    tumu = client.get("/alarmlar", params={"limit": 500}, headers=yetkili_header).json()
    tipler = {a["alarm_tipi"] for a in tumu if a["plaka_no"].startswith("34 HRC")}
    assert {"kara_liste", "yetkisiz_arac"} <= tipler

    r = client.get("/alarmlar", params=[("limit", 500), ("haric_tip", "yetkisiz_arac"), ("haric_tip", "suresi_dolmus")],
                   headers=yetkili_header)
    assert r.status_code == 200, r.text
    tipler = {a["alarm_tipi"] for a in r.json() if a["plaka_no"].startswith("34 HRC")}
    assert tipler == {"kara_liste"}


def test_yonu_dogrulanan_ters_yonlu_gecis_capraz_kamera_tekrari_sayilmaz(client, yetkili_header):
    """2026-10-14 saha: araç Lojman'dan girip 50 sn sonra diğer kameradan
    çıktı; çıkış "çapraz kamera tekrarı" sayılıp atlanıyordu. Kamera aracın
    kendisine yaklaştığını doğruladıysa (yon_dogrulandi) TERS yönlü önceki
    kayıt tekrar sayılmaz; aynı yönlü kayıt ya da doğrulanmamış geçiş eskisi
    gibi atlanır."""
    def gonder(plaka, kamera, yon, dogrulandi=None):
        veri = {"plaka_no": plaka, "kamera_id": kamera, "yon": yon, "guven_skoru": 0.99}
        if dogrulandi is not None:
            veri["yon_dogrulandi"] = dogrulandi
        r = client.post("/kayitlar/otomatik", data=veri)
        assert r.status_code == 200, r.text
        return r.json()

    assert "atlandi" not in gonder("34 CKT 101", "CKT-GIRIS", "giris")
    assert gonder("34 CKT 101", "CKT-CIKIS", "cikis").get("atlandi") is True          # doğrulanmamış: eski davranış
    assert "atlandi" not in gonder("34 CKT 101", "CKT-CIKIS", "cikis", dogrulandi=True)

    assert "atlandi" not in gonder("34 CKT 102", "CKT-GIRIS", "giris")
    assert gonder("34 CKT 102", "CKT-GIRIS-2", "giris", dogrulandi=True).get("atlandi") is True  # aynı yön


# ---------------------------------------------------------------------------
# 2026-10-14: otomatik (parolasız) giriş portu -- Lojman 8787
# ---------------------------------------------------------------------------
# TestClient istekleri ("testserver", 80) sunucusuna gelmiş gibi görünür;
# "otomatik giriş portu" testte 80'e ayarlanarak 8787'den gelen istek taklit edilir.

def test_otomatik_giris_ana_porttan_kapali(client):
    r = client.post("/auth/otomatik-giris")
    assert r.status_code == 403


def test_otomatik_giris_kendi_portundan_parolasiz_oturum_acar(client, yetkili_header, monkeypatch):
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_PORTU", "80")
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_KULLANICI", "lojman_kiosk")
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_IPLERI", "testclient")   # TestClient'ın istemci adresi
    anahtar = lisans.uret("Kiosk Test", kamera_limiti=50, gun=30)
    assert client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header).status_code == 200
    r = client.post("/kameralar", json={"ad": "Lojman Kiosk Kam", "rtsp_url": "rtsp://127.0.0.1:554/k", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    kamera_id = r.json()["id"]
    try:
        r = client.post("/auth/otomatik-giris")
        assert r.status_code == 200, r.text
        assert r.json()["otomatik"] is True
        token = r.json()["token"]
        ben = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
        assert ben["kullanici_adi"] == "lojman_kiosk"
        assert ben["rol"] == "operatör"
        # Hesap ilk kullanımda yalnızca çizelge (adında "lojman" geçen) kameralarla sınırlanır.
        kullanicilar = client.get("/kullanicilar", headers=yetkili_header).json()
        hesap = next(k for k in kullanicilar if k["kullanici_adi"] == "lojman_kiosk")
        assert kamera_id in (hesap.get("kamera_erisim_listesi") or [])

        # İkinci açılış aynı hesabı kullanır (yeni hesap oluşturmaz).
        assert client.post("/auth/otomatik-giris").status_code == 200
        kullanicilar = client.get("/kullanicilar", headers=yetkili_header).json()
        assert sum(1 for k in kullanicilar if k["kullanici_adi"] == "lojman_kiosk") == 1

        # Bu hesap ana girişte bilinen bir parolayla açılamaz.
        assert client.post("/auth/giris", json={"kullanici_adi": "lojman_kiosk", "parola": ""}).status_code in (401, 422)
    finally:
        client.delete(f"/kameralar/{kamera_id}", headers=yetkili_header)


def test_otomatik_giris_ip_kisiti_ve_yonetici_hesabi_reddedilir(client, yetkili_header, monkeypatch):
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_PORTU", "80")
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_IPLERI", "172.17.1.50, 172.17.1.51")
    assert client.post("/auth/otomatik-giris").status_code == 403   # TestClient IP'si listede değil

    monkeypatch.delenv("PTS_OTOMATIK_GIRIS_IPLERI")
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_KULLANICI", "lojman_kiosk")
    r = client.post("/auth/otomatik-giris")                            # boş liste: yalnızca sunucunun kendisi
    assert r.status_code == 403 and "izni yok" in r.json()["detail"]

    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_IPLERI", "testclient")
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_KULLANICI", "admin")       # yönetici hesabı
    assert client.post("/auth/otomatik-giris").status_code == 403

    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_PORTU", "0")               # kapalı
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_KULLANICI", "lojman_kiosk")
    assert client.post("/auth/otomatik-giris").status_code == 403


def test_ana_port_otomatik_giris_yalnizca_ayarliysa_ve_var_olan_hesapla(client, yetkili_header, monkeypatch):
    """2026-10-14 (devam): ana port (8000) da PTS_ANA_PORT_OTOMATIK_GIRIS_KULLANICI
    ayarlıysa o hesapla parolasız açılır; ayarsızsa kapalıdır. Hesap otomatik
    oluşturulmaz (yazım hatası sessizce yeni hesap açmasın)."""
    monkeypatch.setenv("PTS_PORT", "80")
    monkeypatch.setenv("PTS_OTOMATIK_GIRIS_PORTU", "8787")
    monkeypatch.setenv("PTS_ANA_PORT_OTOMATIK_GIRIS_IPLERI", "testclient")
    assert client.post("/auth/otomatik-giris").status_code == 403          # ayarsız: kapalı

    monkeypatch.setenv("PTS_ANA_PORT_OTOMATIK_GIRIS_KULLANICI", "nizamiye_yok_boyle")
    r = client.post("/auth/otomatik-giris")
    assert r.status_code == 403 and "bulunamadı" in r.json()["detail"]

    r = client.post("/kullanicilar", json={"kullanici_adi": "nizamiye_kiosk", "parola": "GucluParola123!",
                                           "rol": "operatör"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    monkeypatch.setenv("PTS_ANA_PORT_OTOMATIK_GIRIS_KULLANICI", "nizamiye_kiosk")
    r = client.post("/auth/otomatik-giris")
    assert r.status_code == 200, r.text
    ben = client.get("/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()
    assert ben["kullanici_adi"] == "nizamiye_kiosk" and ben["rol"] == "operatör"

    monkeypatch.setenv("PTS_ANA_PORT_OTOMATIK_GIRIS_IPLERI", "172.17.1.245")
    assert client.post("/auth/otomatik-giris").status_code == 403          # bu bilgisayara izin yok


def test_nizamiye_filtresi_liste_sayac_ve_raporlara_uygulanir(client, yetkili_header):
    """2026-10-14: Kayıtlar ekranındaki "Nizamiye" seçimi (Lojman / Nizamiye)
    listeye, sayfa sayacına, PDF'e ve Excel'e uygulanır. Sahadaki kamera adları:
    Lojman, Lojman1, Nizamiye, Nizamıye. Seçenekler yalnızca TANIMLI
    kameralardan gelir; eski kayıtlarda kalmış adlar ("Nizamiye Giri",
    "Lojman C", "GIRIS-KAMERA") hiçbir nizamiyeye sayılmaz (kullanıcı: "eski
    adları da kullanma") -- yalnızca "Tümü"de / Excel'de "Diğer"de görünür."""
    import io
    import openpyxl
    anahtar = lisans.uret("Nizamiye Test", kamera_limiti=50, gun=30)
    assert client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header).status_code == 200
    kamera_idleri = []
    for ad in ("Lojman", "Lojman1", "Nizamiye", "Nizamıye"):
        r = client.post("/kameralar", json={"ad": ad, "rtsp_url": f"rtsp://127.0.0.1:554/{len(kamera_idleri)}", "yon": "giris"},
                        headers=yetkili_header)
        assert r.status_code == 200, r.text
        kamera_idleri.append(r.json()["id"])
    try:
        for plaka, kamera in (("34 NZF 001", "Lojman"), ("34 NZF 002", "Lojman1"),
                              ("34 NZF 003", "Nizamiye"), ("34 NZF 004", "Nizamıye"),
                              ("34 NZF 005", "Nizamiye Giri"), ("34 NZF 006", "Lojman C"),
                              ("34 NZF 007", "GIRIS-KAMERA")):
            r = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": kamera, "yon": "giris"}, headers=yetkili_header)
            assert r.status_code == 200, r.text

        secenekler = client.get("/kayitlar/nizamiyeler", headers=yetkili_header).json()
        degerler = {s["deger"]: s["ad"] for s in secenekler}
        assert degerler.get("lojman") == "Lojman" and degerler.get("nizamiye") == "Nizamiye"
        assert not any("giri" in d for d in degerler), degerler

        def plakalar(nizamiye):
            r = client.get("/kayitlar", params={"plaka": "34 NZF", "nizamiye": nizamiye, "limit": 50}, headers=yetkili_header)
            return sorted(k["plaka_no"] for k in r.json())

        assert plakalar("lojman") == ["34 NZF 001", "34 NZF 002"]
        assert plakalar("nizamiye") == ["34 NZF 003", "34 NZF 004"]
        sayac = client.get("/kayitlar/sayfa-bilgisi", params={"plaka": "34 NZF", "nizamiye": "lojman"},
                           headers=yetkili_header).json()
        assert sayac["toplam"] == 2

        r = client.get("/disa-aktar/excel/kayitlar", params={"plaka": "34 NZF", "nizamiye": "nizamiye"}, headers=yetkili_header)
        ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
        assert sorted(row[1] for row in ws.iter_rows(min_row=2, values_only=True)) == ["34 NZF 003", "34 NZF 004"]

        # Tümü: tanımlı nizamiyeler ayrı sayfada, eski adlar "Diğer"de.
        r = client.get("/disa-aktar/excel/kayitlar", params={"plaka": "34 NZF"}, headers=yetkili_header)
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        assert wb.sheetnames == ["Lojman", "Nizamiye", "Diğer"]
        assert sorted(r[1] for r in wb["Diğer"].iter_rows(min_row=2, values_only=True)) == \
            ["34 NZF 005", "34 NZF 006", "34 NZF 007"]

        r = client.get("/disa-aktar/pdf/kayitlar", params={"plaka": "34 NZF", "nizamiye": "lojman"}, headers=yetkili_header)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
    finally:
        for kid in kamera_idleri:
            client.delete(f"/kameralar/{kid}", headers=yetkili_header)



def test_eski_kayit_temizle_once_rapor_sonra_onayla_siler(client, yetkili_header, tmp_path, monkeypatch, capsys):
    """2026-10-14: backend/eski_kayit_temizle.py -- tanımlı olmayan (eski/test)
    kamera adlı kayıtları raporlar; --sil ile siler, elle girilenleri korur."""
    import json as _json
    from backend import eski_kayit_temizle as tm, models as M
    from backend.database import SessionLocal
    kameralar = tmp_path / "cameras.json"
    kameralar.write_text(_json.dumps([{"id": "1", "ad": "TMZ Lojman"}, {"id": "2", "ad": "TMZ Nizamiye"}]), encoding="utf-8")
    monkeypatch.setattr(tm, "KAMERA_DOSYASI", str(kameralar))
    gorsel = tmp_path / "eski.jpg"
    gorsel.write_bytes(b"x")
    monkeypatch.setattr(tm, "GORUNTU_KLASORU", str(tmp_path))

    db = SessionLocal()
    try:
        # Bu testten önce başka testlerin bıraktığı tüm kamera adları da "eski" sayılır;
        # yalnızca kendi adlarımızla (--ad) çalışıyoruz.
        for plaka, kamera, manuel, yol in (("34 TMZ 001", "TMZ Lojman", False, None),
                                           ("34 TMZ 002", "TMZ Nizamiye Giri", False, str(gorsel)),
                                           ("34 TMZ 003", "TMZ GIRIS-KAMERA", False, None),
                                           ("34 TMZ 004", "TMZ GIRIS-KAMERA", True, None)):
            db.add(M.Kayit(plaka_no=plaka, kamera_id=kamera, yon="giris", yetki_durumu="yetkisiz",
                           manuel_giris=manuel, goruntu_yolu=yol))
        db.commit()
        kayit = db.query(M.Kayit).filter(M.Kayit.plaka_no == "34 TMZ 002").first()
        db.add(M.Alarm(kayit_id=kayit.id, plaka_no="34 TMZ 002", alarm_tipi="yetkisiz_arac", mesaj="t"))
        db.commit()
    finally:
        db.close()

    secim = ["--ad", "TMZ Nizamiye Giri", "--ad", "TMZ GIRIS-KAMERA"]
    assert tm.main(secim) == 0                                     # yalnızca rapor
    cikti = capsys.readouterr().out
    assert "TMZ GIRIS-KAMERA" in cikti and "hiçbir şey değiştirilmedi" in cikti

    def plakalar():
        db = SessionLocal()
        try:
            return sorted(p for (p,) in db.query(M.Kayit.plaka_no).filter(M.Kayit.plaka_no.like("34 TMZ%")).all())
        finally:
            db.close()

    assert plakalar() == ["34 TMZ 001", "34 TMZ 002", "34 TMZ 003", "34 TMZ 004"]
    assert tm.main(secim + ["--sil", "--evet"]) == 0
    assert plakalar() == ["34 TMZ 001", "34 TMZ 004"]              # tanımlı kamera ve elle giriş korundu
    assert not gorsel.exists()
    db = SessionLocal()
    try:
        alarm = db.query(M.Alarm).filter(M.Alarm.plaka_no == "34 TMZ 002").first()
        assert alarm is not None and alarm.kayit_id is None         # alarm korunur, bağlantı kopar
        assert db.query(M.DenetimKaydi).filter(M.DenetimKaydi.eylem == "eski_kayit_sil").count() >= 1
    finally:
        db.close()
    assert tm.main(["--ad", "TMZ GIRIS-KAMERA", "--sil", "--manuel-dahil", "--evet"]) == 0
    assert plakalar() == ["34 TMZ 001"]


def test_vardiya_oturumu_olan_kullanici_silinebilir_bagli_satirlar_temizlenir(client, yetkili_header):
    """2026-10-14 saha hatası (SQL Server): vardiya oturumu açmış bir güvenlik
    hesabını silmek yabancı anahtar ihlaliyle 500 veriyordu (SQLite testlerde
    yabancı anahtarı denetlemediği için görülmemişti). Bağlı satırlar
    (vardiya oturumu, push token, nöbet okuma) birlikte silinmeli -- yetim
    satır kalmamalı."""
    from backend import models as M
    from backend.database import SessionLocal
    _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "silinecek_guvenlik", "güvenlik")
    db = SessionLocal()
    try:
        hedef = db.query(M.Kullanici).filter(M.Kullanici.kullanici_adi == "silinecek_guvenlik").first()
        hid = hedef.id
        assert db.query(M.VardiyaOturumu).filter(M.VardiyaOturumu.kullanici_id == hid).count() >= 1
        db.add(M.PushToken(kullanici_id=hid, expo_push_token="ExponentPushToken[silinecek]"))
        db.commit()
    finally:
        db.close()

    r = client.delete(f"/kullanicilar/{hid}", headers=yetkili_header)
    assert r.status_code == 200, r.text

    db = SessionLocal()
    try:
        assert db.query(M.Kullanici).filter(M.Kullanici.id == hid).count() == 0
        for tablo in (M.VardiyaOturumu, M.PushToken, M.OturumTokeni, M.VardiyaAtamasi, M.NobetNotuOkuma):
            assert db.query(tablo).filter(tablo.kullanici_id == hid).count() == 0, tablo.__name__
    finally:
        db.close()


def test_kisinin_otomatik_notu_yeni_gecise_yazilir(client, yetkili_header):
    """2026-10-22: kişide "otomatik not" varsa, notsuz gelen geçişin notu o olur;
    görevlinin yazdığı not ise korunur."""
    r = client.post("/kisiler", json={"ad_soyad": "Servis Deneme", "plaka_no": "34 OTN 01", "tip": "personel",
                                      "otomatik_not": "Servis"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["otomatik_not"] == "Servis"
    r = client.post("/kayitlar", json={"plaka_no": "34 OTN 01", "kamera_id": "TEST", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["not_metni"] == "Servis"
    r = client.post("/kayitlar", json={"plaka_no": "34 OTN 01", "kamera_id": "TEST", "yon": "cikis",
                                       "not_metni": "Şoför değişti"}, headers=yetkili_header)
    assert r.json()["not_metni"] == "Şoför değişti"
    pts_main._led_kuyrugunu_bekle()


def test_not_kisilere_aktar_tpic_ve_servis(client, yetkili_header, capsys):
    """2026-10-22: backend/not_kisilere_aktar.py -- notlarında TPIC / Servis geçen
    araçları "TPIC" / "Servis" kişilerine ekler; önce yalnızca rapor verir."""
    from backend import not_kisilere_aktar as na, models as M
    from backend.database import SessionLocal
    r = client.post("/kisiler", json={"ad_soyad": "Ahmet Şoför", "plaka_no": "34 SRV 002", "tip": "personel"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    ahmet_id = r.json()["id"]
    db = SessionLocal()
    try:
        for plaka, notu in (("34 TPC 001", "TPIC"), ("34 TPC 001", "tpıc personel"), ("34 TPC 002", "TPİC"),
                            ("34 SRV 001", "Personel servisi"), ("34 SRV 002", "SERVİS"),
                            ("34 TPC 003", "teknik servis"), ("XX", "servis"), ("34 YOK 001", "misafir")):
            db.add(M.Kayit(plaka_no=plaka, kamera_id="TEST", yon="giris", yetki_durumu="yetkisiz", not_metni=notu))
        db.commit()
    finally:
        db.close()

    assert na.notun_grubu("Tpic aracı") == "TPIC" and na.notun_grubu("T.P.İ.C") == "TPIC"
    assert na.notun_grubu("PERSONEL SERVİSİ") == "SERVIS" and na.notun_grubu("misafir") is None

    secim = ["--haric", "34 TPC 003"]
    assert na.main(secim) == 0
    cikti = capsys.readouterr().out
    assert "34 TPC 001" in cikti and "hiçbir şey değiştirilmedi" in cikti and "Ahmet Şoför" in cikti
    db = SessionLocal()
    try:
        assert db.query(M.Kisi).filter(M.Kisi.ad_soyad == "TPIC").count() == 0
    finally:
        db.close()

    assert na.main(secim + ["--uygula", "--evet"]) == 0
    db = SessionLocal()
    try:
        tpic = db.query(M.Kisi).filter(M.Kisi.ad_soyad == "TPIC").one()
        servis = db.query(M.Kisi).filter(M.Kisi.ad_soyad == "Servis").one()
        assert tpic.otomatik_not == "TPIC" and tpic.tip == "alt_isveren" and servis.otomatik_not == "Servis"
        tpic_plakalar = {tpic.plaka_no} | {p.plaka_no for p in db.query(M.KisiPlaka).filter(M.KisiPlaka.kisi_id == tpic.id)}
        assert tpic_plakalar == {"34 TPC 001", "34 TPC 002"}
        assert servis.plaka_no == "34 SRV 001"
        assert db.get(M.Kisi, ahmet_id).otomatik_not == "Servis"            # başka kişide: araç taşınmadı
        assert db.query(M.KisiPlaka).filter(M.KisiPlaka.plaka_no == "34 SRV 002").count() == 0
        assert db.query(M.Kisi).filter(M.Kisi.plaka_no == "34 TPC 003").count() == 0   # --haric
        gecmis = db.query(M.Kayit).filter(M.Kayit.plaka_no == "34 TPC 001").all()
        assert all(k.yetki_durumu == "yetkili" and k.kisi_id == tpic.id for k in gecmis)
    finally:
        db.close()

    assert na.main(secim + ["--uygula", "--evet"]) == 0                  # ikinci kez: değişiklik yok
    db = SessionLocal()
    try:
        assert db.query(M.Kisi).filter(M.Kisi.ad_soyad == "TPIC").count() == 1
        assert db.query(M.KisiPlaka).filter(M.KisiPlaka.plaka_no == "34 TPC 002").count() == 1
    finally:
        db.close()


def test_not_kisilere_aktar_personel_acilmis_tpic_alt_isverene_cevrilir(client, yetkili_header):
    """2026-10-22: aracı daha önce personel olarak açılmış "TPIC" kişisi aktarımda
    alt işverene çevrilir (panelde "Alt İşveren" olarak ayrı görünsün)."""
    from backend import not_kisilere_aktar as na, models as M
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        kisi = db.query(M.Kisi).filter(M.Kisi.ad_soyad == "TPIC").first()
        if kisi is None:
            kisi = M.Kisi(ad_soyad="TPIC", plaka_no="34 TPX 001", tip="personel")
            db.add(kisi)
        kisi.tip = "personel"
        db.commit()
        kisi_id = kisi.id
    finally:
        db.close()
    assert na.main(["--uygula", "--evet", "--haric", "34 TPC 003"]) == 0
    db = SessionLocal()
    try:
        assert db.get(M.Kisi, kisi_id).tip == "alt_isveren"
    finally:
        db.close()


def test_gecmis_yeniden_bagla_onizleme_kisi_kisi_doker(client, yetkili_header):
    """2026-10-22: önizleme hangi kişinin hangi plakalarından kaç kaydın
    bağlanacağını da döner (kullanıcı: "bunlar kimi kapsıyor görebilir miyim")."""
    from backend import models as M
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        for _ in range(3):
            db.add(M.Kayit(plaka_no="34 YBD 001", kamera_id="TEST", yon="giris", yetki_durumu="yetkili"))
        db.add(M.Kayit(plaka_no="34 YBD 001", kamera_id="TEST", yon="giris", yetki_durumu="yetkisiz"))
        db.commit()
    finally:
        db.close()
    r = client.post("/kisiler", json={"ad_soyad": "Döküm Kişi", "plaka_no": "34 YBD 001", "tip": "personel"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    v = client.post("/kisiler/gecmis-kayitlari-yeniden-bagla", headers=yetkili_header).json()
    satir = next(a for a in v["ayrinti"] if a["ad_soyad"] == "Döküm Kişi")
    assert satir["baglanacak"] == 3 and satir["plakalar"] == ["34 YBD 001"] and satir["tip"] == "personel"
    assert sum(a["baglanacak"] for a in v["ayrinti"]) == v["baglanan_kayit"]


def test_alt_isveren_gorevi_kayitlarda_ve_iceride_gorunur(client, yetkili_header):
    """2026-10-22: alt işveren görevi (Bahçivan, Temizlik İşleri, Garson...) kişinin
    departman alanında tutulur; kayıt listesinde kisi_departman olarak gelir."""
    r = client.post("/kisiler", json={"ad_soyad": "Bahçe Ekibi", "plaka_no": "34 BHC 01", "tip": "alt_isveren",
                                      "daire_departman": "Bahçivan"}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    r = client.post("/kayitlar", json={"plaka_no": "34 BHC 01", "kamera_id": "TEST", "yon": "giris"},
                    headers=yetkili_header)
    assert r.status_code == 200, r.text
    pts_main._led_kuyrugunu_bekle()
    kayitlar = client.get("/kayitlar", params={"plaka": "BHC"}, headers=yetkili_header).json()
    assert kayitlar and kayitlar[0]["kisi_departman"] == "Bahçivan" and kayitlar[0]["kisi_tip_anlik"] == "alt_isveren"


def test_rapor_dosya_adi_filtrelenen_tarihlerden(client, yetkili_header):
    """2026-10-22: Excel/PDF dosya adı filtrelenen tarihler ("21.10.2026-22.10.2026 kayıt.xlsx")."""
    from urllib.parse import unquote
    r = client.get("/disa-aktar/excel/kayitlar", params={"baslangic": "2026-10-21", "bitis": "2026-10-22"},
                   headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert "21.10.2026-22.10.2026 kayıt.xlsx" in unquote(r.headers["content-disposition"])
    r = client.get("/disa-aktar/pdf/kayitlar", params={"baslangic": "2026-10-21", "bitis": "2026-10-21"},
                   headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert "21.10.2026 kayıt.pdf" in unquote(r.headers["content-disposition"])


def test_kayitlar_arama_ve_kim_filtresi(client, yetkili_header):
    """2026-10-22 Kapı Modu "Ara / Rapor": arama plaka (boşluksuz), not ve kişi
    adında; kim = personel / ziyaretci / alt_isveren."""
    for k in ({"ad_soyad": "Arama Personel", "plaka_no": "34 QKP 01", "tip": "personel"},
              {"ad_soyad": "Arama Firma", "plaka_no": "34 QKA 02", "tip": "alt_isveren", "daire_departman": "Garson"}):
        assert client.post("/kisiler", json=k, headers=yetkili_header).status_code == 200
    for plaka, notu in (("34 QKP 01", None), ("34 QKA 02", None), ("34 QKZ 03", "aramakargo teslim")):
        r = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": "TEST", "yon": "giris",
                                           **({"not_metni": notu} if notu else {})}, headers=yetkili_header)
        assert r.status_code == 200, r.text
    pts_main._led_kuyrugunu_bekle()

    def plakalar(**p):
        r = client.get("/kayitlar", params={"limit": 500, **p}, headers=yetkili_header)
        assert r.status_code == 200, r.text
        return {k["plaka_no"] for k in r.json() if k["plaka_no"].startswith("34 QK")}

    assert plakalar(arama="34QKP01") == {"34 QKP 01"}                 # boşluksuz plaka
    assert plakalar(arama="aramakargo") == {"34 QKZ 03"}               # not
    assert plakalar(arama="Arama Firma") == {"34 QKA 02"}              # kişi adı
    assert plakalar(arama="34 QK", kim="personel") == {"34 QKP 01"}
    assert plakalar(arama="34 QK", kim="alt_isveren") == {"34 QKA 02"}
    assert plakalar(arama="34 QK", kim="ziyaretci") == {"34 QKZ 03"}
    sayi = client.get("/kayitlar/sayfa-bilgisi", params={"arama": "34 QK", "kim": "alt_isveren"}, headers=yetkili_header).json()
    assert sayi["toplam"] == 1
    assert client.get("/kayitlar", params={"kim": "yanlis"}, headers=yetkili_header).status_code == 400
    r = client.get("/disa-aktar/excel/kayitlar", params={"arama": "34 QK", "kim": "personel"}, headers=yetkili_header)
    assert r.status_code == 200


def test_plaka_duzeltme_yeniden_degerlendirir(client, yetkili_header):
    """2026-10-22 Kapı Modu "Plaka Yanlış": düzeltilen plaka sahibine göre kayıt
    yeniden değerlendirilir ve kişinin otomatik notu yazılır."""
    assert client.post("/kisiler", json={"ad_soyad": "Düzeltme Servis", "plaka_no": "34 DZT 10", "tip": "alt_isveren",
                                         "otomatik_not": "Servis"}, headers=yetkili_header).status_code == 200
    r = client.post("/kayitlar", json={"plaka_no": "34 DZT 18", "kamera_id": "TEST", "yon": "giris"}, headers=yetkili_header)
    assert r.json()["yetki_durumu"] == "yetkisiz"
    pts_main._led_kuyrugunu_bekle()
    r = client.patch(f"/kayitlar/{r.json()['id']}", json={"plaka_no": "34 DZT 10", "yeniden_degerlendir": True},
                     headers=yetkili_header)
    assert r.status_code == 200, r.text
    v = r.json()
    assert (v["plaka_no"], v["yetki_durumu"], v["kisi_tip_anlik"], v["not_metni"]) == ("34 DZT 10", "yetkili", "alt_isveren", "Servis")


# ------------------------------------------------------------------
# KVKK: geçiş kayıtlarının anonimleştirilmesi (2026-10-23)
# ------------------------------------------------------------------
def test_kvkk_anonimlestirme_suresi_dogrulanir(client, admin_header):
    assert client.put("/sistem/ayarlar", json={"kayit_anonimlestirme_gun": 10}, headers=admin_header).status_code == 400
    assert client.put("/sistem/ayarlar", json={"kayit_anonimlestirme_gun": 730}, headers=admin_header).status_code == 200
    assert client.put("/sistem/ayarlar", json={"kayit_anonimlestirme_gun": 0}, headers=admin_header).status_code == 200


def test_kvkk_eski_gecislerin_kisisel_verisi_silinir_istatistik_kalir(client):
    from backend import models
    db = pts_main.SessionLocal()
    try:
        eski_zaman = datetime.now() - timedelta(days=400)
        eski = models.Kayit(plaka_no="34KVK001", tarih_saat=eski_zaman, kamera_id="Lojman1", yon="giris",
                            not_metni="Kargo", misafir_adi="Ali Veli", surucu_adi="Ayşe", ham_plaka_metni="34KVK0O1",
                            kisi_tip_anlik="ziyaretci", yetki_durumu="yetkisiz")
        yeni = models.Kayit(plaka_no="34KVK002", tarih_saat=datetime.now() - timedelta(days=5), kamera_id="Lojman1",
                            yon="cikis", not_metni="Kalmalı")
        db.add_all([eski, yeni])
        db.commit()
        alarm = models.Alarm(kayit_id=eski.id, plaka_no="34KVK001", alarm_tipi="yetkisiz",
                             mesaj="Yetkisiz araç: 34KVK001", tarih_saat=eski_zaman)
        sistem = models.Alarm(plaka_no="SISTEM", alarm_tipi="disk_doluyor", mesaj="Disk doluyor", tarih_saat=eski_zaman)
        db.add_all([alarm, sistem])
        db.commit()

        assert pts_main._kayitlari_anonimlestir(365, db) >= 1
        db.expire_all()
        assert eski.plaka_no == pts_main.KVKK_ANONIM_PLAKA
        assert (eski.not_metni, eski.misafir_adi, eski.surucu_adi, eski.ham_plaka_metni, eski.kisi_id) == (None,) * 5
        # İstatistik için gereken alanlar korunur.
        assert (eski.kamera_id, eski.yon, eski.kisi_tip_anlik, eski.tarih_saat) == ("Lojman1", "giris", "ziyaretci", eski_zaman)
        assert (yeni.plaka_no, yeni.not_metni) == ("34KVK002", "Kalmalı")
        assert alarm.plaka_no == pts_main.KVKK_ANONIM_PLAKA and "34KVK001" not in alarm.mesaj
        assert (sistem.plaka_no, sistem.mesaj) == ("SISTEM", "Disk doluyor")
        assert pts_main._kayitlari_anonimlestir(365, db) == 0   # ikinci tur: yapılacak iş yok
        assert pts_main._kayitlari_anonimlestir(0, db) == 0     # kapalı
    finally:
        db.close()


# ------------------------------------------------------------------
# İki adımlı doğrulama (2026-10-23)
# ------------------------------------------------------------------
def test_iki_adimli_dogrulama_kurulum_giris_ve_sifirlama(client, admin_header):
    from backend import totp
    r = client.post("/kullanicilar", json={"kullanici_adi": "ikiadim", "parola": "GucluParola123!", "rol": "yonetici"},
                    headers=admin_header)
    assert r.status_code == 200, r.text
    hedef_id = r.json()["id"]
    giris = lambda **ek: client.post("/auth/giris", json={"kullanici_adi": "ikiadim", "parola": "GucluParola123!", **ek})
    h = {"Authorization": f"Bearer {giris().json()['token']}"}

    kurulum = client.post("/auth/iki-adim/kurulum", headers=h).json()
    gizli = kurulum["gizli"]
    assert kurulum["uri"].startswith("otpauth://totp/PTS:ikiadim?secret=" + gizli)
    assert client.post("/auth/iki-adim/etkinlestir", json={"kod": "000000"}, headers=h).status_code == 400
    r = client.post("/auth/iki-adim/etkinlestir", json={"kod": totp.kod(gizli)}, headers=h)
    assert r.status_code == 200 and r.json()["totp_aktif"] is True

    # Parola doğru ama kod yok -> arayüz kod alanını açsın.
    r = giris()
    assert r.status_code == 401 and r.json()["detail"] == pts_main.IKI_ADIM_GEREKLI_MESAJI
    assert giris(kod="123456").status_code == 401
    # Yanlış parola + doğru kod: parola mesajı (kodun varlığı bilgi sızdırmasın).
    r = client.post("/auth/giris", json={"kullanici_adi": "ikiadim", "parola": "YanlisParola1", "kod": totp.kod(gizli)})
    assert r.status_code == 401 and "parola" in r.json()["detail"].lower()
    r = giris(kod=totp.kod(gizli, time.time() + 30))
    assert r.status_code == 200, r.text
    # Aynı kod ikinci kez kullanılamaz.
    assert giris(kod=totp.kod(gizli, time.time() + 30)).status_code == 401

    # Kendi hesabını sıfırlayamaz; başka yönetici sıfırlar.
    assert client.post(f"/kullanicilar/{hedef_id}/iki-adim-sifirla", headers=h).status_code == 400
    r = client.post(f"/kullanicilar/{hedef_id}/iki-adim-sifirla", headers=admin_header)
    assert r.status_code == 200 and r.json()["totp_aktif"] is False
    pts_main._basarisiz_girisler.pop("ikiadim", None)
    assert giris().status_code == 200


def test_iki_adim_kurulumu_yalniz_yoneticiye_acik(client, izleyici_header):
    assert client.post("/auth/iki-adim/kurulum", headers=izleyici_header).status_code == 403


# ------------------------------------------------------------------
# Lisans modülleri (2026-10-23, ürünleştirme)
# ------------------------------------------------------------------
def test_modulsuz_lisans_tum_modulleri_acar(client, yetkili_header):
    anahtar = lisans.uret("Eski Tip Lisans", kamera_limiti=5, gun=30)
    assert client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header).status_code == 200
    j = client.get("/lisans", headers=yetkili_header).json()
    assert j["moduller"] is None
    # Listesiz lisansta yalnız "varsayılan kapalı" modüller (misafir daveti) kapalı.
    assert all(m["acik"] == (ad not in lisans.VARSAYILAN_KAPALI) for ad, m in j["modul_durumu"].items())
    assert client.put("/led/ayarlar", json={}, headers=yetkili_header).status_code != 403


def test_modullu_lisans_yalniz_listedekileri_acar(client, yetkili_header, monkeypatch):
    anahtar = lisans.uret("Modüllü Müşteri", kamera_limiti=5, gun=30, moduller=["led"])
    assert client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header).status_code == 200
    try:
        j = client.get("/lisans", headers=yetkili_header).json()
        assert j["moduller"] == ["led"]
        assert j["modul_durumu"]["led"]["acik"] and not j["modul_durumu"]["bildirim"]["acik"]
        assert client.put("/led/ayarlar", json={}, headers=yetkili_header).status_code != 403
        r = client.post("/bildirim/ayarlar", json={"ad": "x", "tip": "webhook", "hedef": "https://example.com"},
                        headers=yetkili_header)
        assert r.status_code == 403 and "modülü lisansınızda yok" in r.json()["detail"]
        assert client.put("/vardiya-cizelgesi/2026/11", json={}, headers=yetkili_header).status_code == 403
        assert pts_main._cizelge_kamera_adlari() == set()
        # license.json elle değiştirilse de imzalı anahtar esas alınır.
        durum = pts_main._lisans_durumunu_oku()
        durum["moduller"] = list(lisans.MODULLER)
        pts_main._lisans_durumunu_yaz(durum)
        assert not pts_main._modul_acik_mi("bildirim")
    finally:
        anahtar = lisans.uret("Eski Tip Lisans", kamera_limiti=5, gun=30)
        client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)


def test_bilinmeyen_modul_reddedilir():
    with pytest.raises(ValueError, match="Bilinmeyen modül"):
        lisans.uret("X", kamera_limiti=1, gun=1, moduller=["uydu"])


# ---------------- Kullanıcı bazlı ekran kısıtlaması (2026-10-23) ----------------

def test_kullanici_ekran_listesiyle_olusturulur_ve_giriste_doner(client, yetkili_header):
    ekranlar = ["canli", "panel", "kontrol", "iceride", "kayitlar"]
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "ekran-kisitli", "parola": "GucluParola123!", "rol": "izleyici", "ekran_listesi": ekranlar,
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["ekran_listesi"] == ekranlar
    g = client.post("/auth/giris", json={"kullanici_adi": "ekran-kisitli", "parola": "GucluParola123!"})
    assert g.status_code == 200, g.text
    assert g.json()["kullanici"]["ekran_listesi"] == ekranlar
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {g.json()['token']}"})
    assert me.json()["ekran_listesi"] == ekranlar


def test_kullanici_ekran_listesi_yoksa_null(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "ekran-serbest", "parola": "GucluParola123!", "rol": "izleyici", "ekran_listesi": [],
    }, headers=yetkili_header)
    assert r.status_code == 200, r.text
    assert r.json()["ekran_listesi"] is None


def test_kullanici_bilinmeyen_ekran_reddedilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "ekran-gecersiz", "parola": "GucluParola123!", "rol": "izleyici", "ekran_listesi": ["canli", "yok"],
    }, headers=yetkili_header)
    assert r.status_code == 422, r.text


def test_kullanici_ekran_listesi_guncellenir_ve_kaldirilir(client, yetkili_header):
    r = client.post("/kullanicilar", json={
        "kullanici_adi": "ekran-guncelle", "parola": "GucluParola123!", "rol": "izleyici",
    }, headers=yetkili_header)
    kid = r.json()["id"]
    r2 = client.put(f"/kullanicilar/{kid}", json={"ekran_listesi": ["kayitlar", "canli", "canli"]}, headers=yetkili_header)
    assert r2.status_code == 200, r2.text
    assert r2.json()["ekran_listesi"] == ["kayitlar", "canli"]
    # Alan gönderilmezse dokunulmaz.
    r3 = client.put(f"/kullanicilar/{kid}", json={"rol": "operatör"}, headers=yetkili_header)
    assert r3.json()["ekran_listesi"] == ["kayitlar", "canli"]
    r4 = client.put(f"/kullanicilar/{kid}", json={"ekran_listesi": []}, headers=yetkili_header)
    assert r4.json()["ekran_listesi"] is None


# ---------------- Beklenen ziyaretçi / ön kayıt (2026-10-26) ----------------

def _beklenen_ekle(client, header, **ek):
    govde = {"plaka_no": "34 BKL 01", "misafir_adi": "Mehmet Yılmaz", "ev_sahibi": "Ahmet Bey (Satın Alma)",
             "tarih": datetime.now().date().isoformat(), **ek}
    return client.post("/beklenen-ziyaretciler", json=govde, headers=header)


def test_beklenen_ziyaretci_gelince_onayli_sayilir_ve_geldi_olur(client, operator_header):
    r = _beklenen_ekle(client, operator_header, plaka_no="34 bkl 01", aciklama="Toplantı", beklenen_saat="09:00")
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["plaka_no"], b["durum"], b["tanimli_arac"]) == ("34 BKL 01", "bekleniyor", False)
    k = _otomatik_kayit(client, "34BKL01", "BEKLENEN-KAM", kare=5)
    assert k["yetki_durumu"] == "ziyaretci_onayli"
    assert k["misafir_adi"] == "Mehmet Yılmaz"
    assert k["not_metni"] == "Ön kayıtlı misafir · Ahmet Bey (Satın Alma) · Toplantı"
    liste = {x["id"]: x for x in client.get("/beklenen-ziyaretciler", headers=operator_header).json()}
    assert liste[b["id"]]["durum"] == "geldi" and liste[b["id"]]["ilk_gelis_kayit_id"] == k["id"]
    # Onaylı ziyaretçi içeride sayılır ve yetkisiz araç alarmı üretilmez.
    _, araclar, _ = _iceride(client, operator_header)
    assert "34BKL01" in araclar
    alarmlar = client.get("/alarmlar", headers=operator_header).json()
    assert not any(a.get("kayit_id") == k["id"] for a in alarmlar)


def test_beklenen_ziyaretci_iptal_ve_tarih_disinda_eslesmez(client, operator_header):
    yarin = (datetime.now() + timedelta(days=1)).date().isoformat()
    r = _beklenen_ekle(client, operator_header, plaka_no="34 BKL 02", tarih=yarin)
    assert r.status_code == 200 and r.json()["durum"] == "ileri_tarih"
    assert _otomatik_kayit(client, "34 BKL 02", "BEKLENEN-KAM", kare=5)["yetki_durumu"] == "yetkisiz"
    r2 = _beklenen_ekle(client, operator_header, plaka_no="34 BKL 03")
    iptal = client.post(f"/beklenen-ziyaretciler/{r2.json()['id']}/iptal", headers=operator_header)
    assert iptal.status_code == 200 and iptal.json()["durum"] == "iptal"
    assert _otomatik_kayit(client, "34 BKL 03", "BEKLENEN-KAM", kare=5)["yetki_durumu"] == "yetkisiz"


def test_beklenen_ziyaretci_kurallari(client, operator_header, izleyici_header):
    dun = (datetime.now() - timedelta(days=1)).date().isoformat()
    assert _beklenen_ekle(client, operator_header, tarih=dun).status_code == 400
    assert _beklenen_ekle(client, izleyici_header).status_code == 403
    bugun = datetime.now().date()
    assert _beklenen_ekle(client, operator_header, bitis_tarihi=(bugun - timedelta(days=1)).isoformat()).status_code == 422
    assert _beklenen_ekle(client, operator_header, beklenen_saat="25:00").status_code == 422
    r = client.post("/kara-listesi", json={"plaka_no": "34 BKL 09", "sebep": "test"}, headers=operator_header)
    assert r.status_code == 200, r.text
    assert _beklenen_ekle(client, operator_header, plaka_no="34 BKL 09").status_code == 409


# ---------------- Kaçırılan geçişler (2026-10-26) ----------------

def test_kacirilan_gecisler_ardisik_giris_ve_cikislari_sayar(client, operator_header):
    # Kaçırılan çıkış: giriş -> (çıkış okunmadı) -> ertesi gün giriş
    _kayit_ekle_db("34 KCR 01", "giris", kamera="Kacir Kapi Giris", once=timedelta(days=2))
    _kayit_ekle_db("34 KCR 01", "giris", kamera="Kacir Kapi Giris", once=timedelta(days=1))
    # Kaçırılan giriş: çıkış -> (giriş okunmadı) -> çıkış
    _kayit_ekle_db("34 KCR 02", "cikis", kamera="Kacir Kapi Cikis", once=timedelta(days=2))
    _kayit_ekle_db("34 KCR 02", "cikis", kamera="Kacir Kapi Cikis", once=timedelta(hours=3))
    # Çift okuma (5 dk arayla iki giriş) sayılmaz; reddedilen (yetkisiz) giriş de sayılmaz.
    _kayit_ekle_db("34 KCR 03", "giris", kamera="Kacir Kapi Giris", once=timedelta(minutes=30))
    _kayit_ekle_db("34 KCR 03", "giris", kamera="Kacir Kapi Giris", once=timedelta(minutes=25))
    _kayit_ekle_db("34 KCR 04", "giris", "yetkisiz", kamera="Kacir Kapi Giris", once=timedelta(hours=5))
    _kayit_ekle_db("34 KCR 04", "giris", kamera="Kacir Kapi Giris", once=timedelta(hours=2))
    # Elle içeriden çıkarılan araç da kaçırılmış çıkıştır.
    kid = _kayit_ekle_db("34 KCR 05", "giris", kamera="Kacir Kapi Giris", once=timedelta(days=3))
    client.post("/araclar/iceriden-cikar", json={"kayit_idleri": [kid]}, headers=operator_header)

    r = client.get("/analiz/kacirilan-gecisler?gun=7", headers=operator_header)
    assert r.status_code == 200, r.text
    veri = r.json()
    kapi = next(k for k in veri["kapilar"] if k["kapi"].lower().startswith("kacir"))
    assert (kapi["kacirilan_cikis"], kapi["kacirilan_giris"], kapi["elle_cikarilan"]) == (2, 1, 1)
    plakalar = {(o["plaka_no"], o["tur"]) for o in veri["ornekler"]}
    assert {("34 KCR 01", "cikis"), ("34 KCR 02", "giris"), ("34 KCR 05", "cikis")} <= plakalar
    assert not any(p in ("34 KCR 03", "34 KCR 04") for p, _ in plakalar)


# ---------------- Kapı kutusu (2026-10-28) ----------------

def _kutu_olustur(client, header, ad="Test Kutu", girisler=None):
    r = client.post("/kapi-kutulari", json={"ad": ad, "girisler": girisler if girisler is not None else [
        {"giris": 1, "kamera": "Kutu Kapi Cikis", "yon": "cikis"}]}, headers=header)
    assert r.status_code == 200, r.text
    return r.json()


def _kutu_gonder(client, anahtar, olaylar, acilis=1):
    return client.post("/kapi-kutusu/olay", headers={"X-Kutu-Anahtar": anahtar},
                       json={"kutu": "k", "surum": "1.0.0", "acilis": acilis, "girisler": 1, "olaylar": olaylar})


def test_kutu_anahtari_ve_kalp_atisi(client, yetkili_header):
    k = _kutu_olustur(client, yetkili_header, ad="Kalp Kutu")
    assert len(k["anahtar"]) == 32 and k["cevrimici"] is False
    assert _kutu_gonder(client, "yanlis", []).status_code == 401
    assert client.post("/kapi-kutusu/olay", json={"acilis": 1}).status_code == 401
    assert _kutu_gonder(client, k["anahtar"], []).status_code == 200
    liste = {x["id"]: x for x in client.get("/kapi-kutulari", headers=yetkili_header).json()}
    assert liste[k["id"]]["cevrimici"] is True and liste[k["id"]]["surum"] == "1.0.0"


def test_kutu_gecisi_kamera_kaydiyla_eslesir_ya_da_okunamadi_olur(client, yetkili_header, operator_header):
    from backend.database import SessionLocal
    k = _kutu_olustur(client, yetkili_header, ad="Eslesme Kutu")
    # 60 sn önce kamera bu çıkışı okumuş; kutu da 55 sn önce araç gördü -> eşleşir
    kid = _kayit_ekle_db("34 KTU 01", "cikis", kamera="Kutu Kapi Cikis", once=timedelta(seconds=60))
    assert _kutu_gonder(client, k["anahtar"], [
        {"sira": 1, "tur": "giris", "giris": 1, "durum": "var", "once_ms": 55000},
        {"sira": 2, "tur": "giris", "giris": 1, "durum": "yok", "once_ms": 52000},  # bırakma geçiş sayılmaz
        {"sira": 3, "tur": "giris", "giris": 2, "durum": "var", "once_ms": 50000},  # eşlenmemiş giriş
        # 40 sn önce ikinci araç: kamera okumadı
        {"sira": 4, "tur": "giris", "giris": 1, "durum": "var", "once_ms": 40000},
    ]).status_code == 200
    # Aynı paket tekrar gelirse (yanıt kaybolduysa) çift kayıt olmaz
    assert _kutu_gonder(client, k["anahtar"], [{"sira": 4, "tur": "giris", "giris": 1, "durum": "var", "once_ms": 41000}]).status_code == 200
    db = SessionLocal()
    try:
        pts_main._kutu_olaylarini_eslestir(db)
    finally:
        db.close()
    okunamayan = [o for o in client.get("/kapi-kutusu/okunamayanlar", headers=operator_header).json() if o["kutu"] == "Eslesme Kutu"]
    assert len(okunamayan) == 1 and okunamayan[0]["kamera_id"] == "Kutu Kapi Cikis" and okunamayan[0]["yon"] == "cikis"
    db = SessionLocal()
    try:
        from backend import models as _m
        olaylar = db.query(_m.KutuOlayi).filter(_m.KutuOlayi.kutu_id == k["id"]).all()
        assert sorted(o.durum for o in olaylar) == ["eslesti", "okunamadi"]
        assert next(o for o in olaylar if o.durum == "eslesti").eslesen_kayit_id == kid
    finally:
        db.close()

    # Görevli plakayı yazar: geçiş anına tarihli kayıt açılır, bariyer/LED tetiklenmez
    oid = okunamayan[0]["id"]
    r = client.post(f"/kapi-kutusu/okunamayanlar/{oid}/coz", json={"plaka_no": "34 ktu 02"}, headers=operator_header)
    assert r.status_code == 200, r.text
    kayit = client.get(f"/kayitlar/{r.json()['kayit_id']}", headers=operator_header).json()
    assert (kayit["plaka_no"], kayit["yon"], kayit["kamera_id"]) == ("34 KTU 02", "cikis", "Kutu Kapi Cikis")
    assert abs((datetime.now() - datetime.fromisoformat(kayit["tarih_saat"])).total_seconds() - 40) < 10
    assert client.post(f"/kapi-kutusu/okunamayanlar/{oid}/coz", json={"plaka_no": "34 KTU 02"}, headers=operator_header).status_code == 409
    assert not any(o["id"] == oid for o in client.get("/kapi-kutusu/okunamayanlar", headers=operator_header).json())


def test_kutu_yok_say_ve_yetkiler(client, yetkili_header, operator_header, izleyici_header):
    from backend.database import SessionLocal
    k = _kutu_olustur(client, yetkili_header, ad="Yetki Kutu")
    _kutu_gonder(client, k["anahtar"], [{"sira": 1, "tur": "giris", "giris": 1, "durum": "var", "once_ms": 90000}])
    db = SessionLocal()
    try:
        pts_main._kutu_olaylarini_eslestir(db)
    finally:
        db.close()
    oid = next(o["id"] for o in client.get("/kapi-kutusu/okunamayanlar", headers=operator_header).json() if o["kutu"] == "Yetki Kutu")
    assert client.post(f"/kapi-kutusu/okunamayanlar/{oid}/yok-say", headers=izleyici_header).status_code == 403
    assert client.post(f"/kapi-kutusu/okunamayanlar/{oid}/yok-say", headers=operator_header).status_code == 200
    assert client.get("/kapi-kutulari", headers=operator_header).status_code == 403
    assert client.post("/kapi-kutulari", json={"ad": "Yetki Kutu"}, headers=yetkili_header).status_code == 409
    assert client.post("/kapi-kutulari", json={"ad": "Cift", "girisler": [
        {"giris": 1, "kamera": "A", "yon": "giris"}, {"giris": 1, "kamera": "B", "yon": "cikis"}]}, headers=yetkili_header).status_code == 422
    yeni = client.post(f"/kapi-kutulari/{k['id']}/anahtar-yenile", headers=yetkili_header).json()["anahtar"]
    assert yeni != k["anahtar"] and _kutu_gonder(client, k["anahtar"], []).status_code == 401
    assert client.delete(f"/kapi-kutulari/{k['id']}", headers=yetkili_header).status_code == 200
    assert _kutu_gonder(client, yeni, []).status_code == 401  # pasif kutu kabul edilmez


# ---------------- Klon plaka şüphesi (2026-10-30) ----------------

def _klon_alarmlari(client, header, plaka):
    return [a for a in client.get("/alarmlar", headers=header).json()
            if a["alarm_tipi"] == "klon_plaka" and a["plaka_no"] == plaka]


def _manuel_gecis(client, header, plaka, kamera, yon):
    r = client.post("/kayitlar", json={"plaka_no": plaka, "kamera_id": kamera, "yon": yon}, headers=header)
    assert r.status_code == 200, r.text
    return r.json()


def test_klon_plaka_iki_ayri_kapidan_ayni_yonde_giris_alarm_verir(client, operator_header):
    _kayit_ekle_db("34 KLN 01", "giris", kamera="Klon Ana Giris", once=timedelta(minutes=4))
    _manuel_gecis(client, operator_header, "34 KLN 01", "Lojmanklon Giris", "giris")
    alarmlar = _klon_alarmlari(client, operator_header, "34 KLN 01")
    assert len(alarmlar) == 1 and "iki ayrı kapıdan giriş" in alarmlar[0]["mesaj"]
    # Aynı şüphe için ikinci alarm üretilmez
    _manuel_gecis(client, operator_header, "34 KLN 01", "Klon Ana Giris", "giris")
    assert len(_klon_alarmlari(client, operator_header, "34 KLN 01")) == 1


def test_klon_plaka_normal_gecisler_alarm_vermez(client, operator_header):
    # Bir kapıdan girip içeriden diğer kapıdan çıkmak normal
    _kayit_ekle_db("34 KLN 02", "giris", kamera="Klon Ana Giris", once=timedelta(minutes=5))
    _manuel_gecis(client, operator_header, "34 KLN 02", "Lojmanklon Cikis", "cikis")
    # Aynı kapıdan tekrar giriş (çıkış okunmamış) klon değildir
    _kayit_ekle_db("34 KLN 03", "giris", kamera="Klon Ana Giris", once=timedelta(minutes=5))
    _manuel_gecis(client, operator_header, "34 KLN 03", "Klon Ana Giris", "giris")
    # Süre penceresinden (10 dk) eski geçiş sayılmaz
    _kayit_ekle_db("34 KLN 04", "giris", kamera="Klon Ana Giris", once=timedelta(minutes=30))
    _manuel_gecis(client, operator_header, "34 KLN 04", "Lojmanklon Giris", "giris")
    for p in ("34 KLN 02", "34 KLN 03", "34 KLN 04"):
        assert _klon_alarmlari(client, operator_header, p) == []


def test_klon_plaka_bir_dakikadan_kisa_surede_iki_kapi_ve_ayar_kapali(client, operator_header, yetkili_header):
    _kayit_ekle_db("34 KLN 05", "giris", kamera="Klon Ana Giris", once=timedelta(seconds=30))
    _manuel_gecis(client, operator_header, "34 KLN 05", "Lojmanklon Cikis", "cikis")
    assert "iki ayrı kapıda" in _klon_alarmlari(client, operator_header, "34 KLN 05")[0]["mesaj"]
    ayarlar = client.get("/sistem/ayarlar", headers=yetkili_header).json()
    r = client.put("/sistem/ayarlar", json={**ayarlar, "klon_sure_dk": 0}, headers=yetkili_header)
    assert r.status_code == 200, r.text
    try:
        _kayit_ekle_db("34 KLN 06", "giris", kamera="Klon Ana Giris", once=timedelta(minutes=2))
        _manuel_gecis(client, operator_header, "34 KLN 06", "Lojmanklon Giris", "giris")
        assert _klon_alarmlari(client, operator_header, "34 KLN 06") == []
    finally:
        client.put("/sistem/ayarlar", json=ayarlar, headers=yetkili_header)


# ---------------- Misafir daveti (2026-10-30, lisans modülü) ----------------

def _davet(client, header, **ek):
    govde = {"plaka_no": "34 DVT 01", "misafir_adi": "Ayla Konuk", "tarih": datetime.now().date().isoformat(), **ek}
    return client.post("/sakin/davetler", json=govde, headers=header)


def test_misafir_daveti_listesiz_lisansta_kapali(client, sakin_header):
    assert client.get("/sakin/davetler", headers=sakin_header).status_code == 403
    assert _davet(client, sakin_header).status_code == 403


def test_misafir_daveti_lisansla_acilir_ve_kapida_onaylanir(client, yetkili_header, sakin_header, operator_header, admin_header):
    anahtar = lisans.uret("Dış Kurulum", kamera_limiti=5, gun=30, moduller=["misafir_daveti"])
    assert client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header).status_code == 200
    try:
        r = _davet(client, sakin_header, aciklama="Akşam yemeği")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["davet"] is True and d["durum"] == "bekleniyor" and d["ev_sahibi"]
        # Görevlinin listesinde "davet" olarak görünür
        assert any(x["id"] == d["id"] and x["davet"] for x in client.get("/beklenen-ziyaretciler", headers=operator_header).json())
        # Araç gelince onaylı ziyaretçi
        k = _otomatik_kayit(client, "34 DVT 01", "DAVET-KAM", kare=5)
        assert k["yetki_durumu"] == "ziyaretci_onayli" and k["misafir_adi"] == "Ayla Konuk"
        assert next(x for x in client.get("/sakin/davetler", headers=sakin_header).json() if x["id"] == d["id"])["durum"] == "geldi"
        # Kurallar
        ileri = (datetime.now() + timedelta(days=40)).date().isoformat()
        assert _davet(client, sakin_header, plaka_no="34 DVT 02", tarih=ileri).status_code == 400
        client.post("/kara-listesi", json={"plaka_no": "34 DVT 09", "sebep": "test"}, headers=operator_header)
        assert _davet(client, sakin_header, plaka_no="34 DVT 09").status_code == 409
        # Başkasının davetini iptal edemez (yöneticinin ön kaydı)
        bk = client.post("/beklenen-ziyaretciler", json={"plaka_no": "34 DVT 03", "tarih": datetime.now().date().isoformat()},
                         headers=operator_header).json()
        assert client.post(f"/sakin/davetler/{bk['id']}/iptal", headers=sakin_header).status_code == 404
        # Açık davet sınırı
        for i in range(10):
            r = _davet(client, sakin_header, plaka_no=f"34 DVS {i:02d}")
            if r.status_code == 429:
                break
            assert r.status_code == 200, r.text
        assert _davet(client, sakin_header, plaka_no="34 DVS 99").status_code == 429
        # Kendi davetini iptal edebilir
        son = client.get("/sakin/davetler", headers=sakin_header).json()[0]
        assert client.post(f"/sakin/davetler/{son['id']}/iptal", headers=sakin_header).json()["durum"] == "iptal"
        # Personel hesabı bu uçları kullanamaz
        assert client.get("/sakin/davetler", headers=operator_header).status_code == 403
    finally:
        anahtar = lisans.uret("Eski Tip Lisans", kamera_limiti=5, gun=30)
        client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header)


# ---------------- Resmi araç görev takibi (2026-10-30, lisans modülü) ----------------

def _resmi_alarmlari(client, header, plaka):
    return [a for a in client.get("/alarmlar", headers=header).json()
            if a["alarm_tipi"] == "resmi_arac" and a["plaka_no"] == plaka]


@pytest.fixture
def resmi_modul(client, yetkili_header):
    anahtar = lisans.uret("Kurum", kamera_limiti=5, gun=30, moduller=["resmi_arac"])
    assert client.post("/lisans/aktive-et", json={"anahtar": anahtar}, headers=yetkili_header).status_code == 200
    ayarlar = client.get("/sistem/ayarlar", headers=yetkili_header).json()
    yield lambda **ek: client.put("/sistem/ayarlar", json={**ayarlar, **ek}, headers=yetkili_header)
    client.put("/sistem/ayarlar", json=ayarlar, headers=yetkili_header)
    client.post("/lisans/aktive-et", json={"anahtar": lisans.uret("Eski Tip Lisans", kamera_limiti=5, gun=30)},
                headers=yetkili_header)


def _resmi_arac(client, header, plaka, ad="Makam Aracı"):
    r = client.post("/resmi-araclar", json={"plaka_no": plaka, "ad": ad, "birim": "İdari İşler"}, headers=header)
    assert r.status_code == 200, r.text
    return r.json()


def _gorev(client, header, arac_id, bas, bit, gorevli="Ali Sürücü"):
    return client.post("/gorev-emirleri", json={"resmi_arac_id": arac_id, "gorevli": gorevli, "guzergah": "Valilik",
                                                "baslangic": bas.isoformat(), "bitis": bit.isoformat()}, headers=header)


def test_resmi_arac_listesiz_lisansta_kapali_ve_alarm_vermez(client, operator_header):
    assert client.get("/resmi-araclar", headers=operator_header).status_code == 403
    assert client.get("/gorev-emirleri", headers=operator_header).status_code == 403
    _manuel_gecis(client, operator_header, "06 RSM 99", "Resmi Ana Cikis", "cikis")
    assert _resmi_alarmlari(client, operator_header, "06 RSM 99") == []


def test_mesai_icinde_mi_gunduz_ve_gece_vardiyasi():
    from backend.main import _mesai_icinde_mi
    ayar = {"resmi_mesai_baslangic": "08:00", "resmi_mesai_bitis": "18:00", "resmi_mesai_gunleri": "0,1,2,3,4"}
    assert _mesai_icinde_mi(datetime(2026, 10, 26, 9, 0), ayar)           # Pazartesi
    assert not _mesai_icinde_mi(datetime(2026, 10, 26, 18, 0), ayar)
    assert not _mesai_icinde_mi(datetime(2026, 10, 31, 10, 0), ayar)      # Cumartesi
    gece = {"resmi_mesai_baslangic": "22:00", "resmi_mesai_bitis": "06:00", "resmi_mesai_gunleri": "4"}
    assert _mesai_icinde_mi(datetime(2026, 10, 30, 23, 0), gece)          # Cuma gecesi
    assert _mesai_icinde_mi(datetime(2026, 10, 31, 5, 0), gece)           # ... Cumartesi sabahına sarkar
    assert not _mesai_icinde_mi(datetime(2026, 10, 31, 23, 0), gece)


def test_resmi_arac_gorevsiz_cikis_alarm_gorevli_cikis_sessiz(client, operator_header, resmi_modul):
    assert resmi_modul(resmi_mesai_baslangic="00:00", resmi_mesai_bitis="23:59", resmi_mesai_gunleri="0,1,2,3,4,5,6").status_code == 200
    a = _resmi_arac(client, operator_header, "06 RSM 01")
    assert client.post("/resmi-araclar", json={"plaka_no": "06RSM01", "ad": "Kopya"}, headers=operator_header).status_code == 409
    # Görev emri yok: alarm
    _manuel_gecis(client, operator_header, "06 RSM 01", "Resmi Ana Cikis", "cikis")
    alarmlar = _resmi_alarmlari(client, operator_header, "06 RSM 01")
    assert len(alarmlar) == 1 and alarmlar[0]["mesaj"].startswith("GÖREVSİZ ÇIKIŞ") and "mesai dışında" not in alarmlar[0]["mesaj"]
    _manuel_gecis(client, operator_header, "06 RSM 01", "Resmi Ana Giris", "giris")  # mesai içinde dönüş: alarm yok
    # Görev emri var: alarm yok, kayda not düşülür, çıkış/dönüş göreve yazılır
    simdi = datetime.now()
    g = _gorev(client, operator_header, a["id"], simdi - timedelta(minutes=10), simdi + timedelta(hours=2))
    assert g.status_code == 200, g.text
    k = _manuel_gecis(client, operator_header, "06 RSM 01", "Resmi Ana Cikis", "cikis")
    assert k["not_metni"].startswith(f"Görev emri #{g.json()['id']}: Ali Sürücü")
    assert client.post(f"/gorev-emirleri/{g.json()['id']}/iptal", headers=operator_header).status_code == 409  # çıkmış görev
    _manuel_gecis(client, operator_header, "06 RSM 01", "Resmi Ana Giris", "giris")
    assert len(_resmi_alarmlari(client, operator_header, "06 RSM 01")) == 1
    gorev = next(x for x in client.get("/gorev-emirleri", headers=operator_header).json() if x["id"] == g.json()["id"])
    assert gorev["durum"] == "tamamlandı" and gorev["cikis_zamani"] and gorev["donus_zamani"]
    arac = next(x for x in client.get("/resmi-araclar", headers=operator_header).json() if x["id"] == a["id"])
    assert arac["konum"] == "iceride"


def test_resmi_arac_mesai_disi_ve_gec_donus(client, operator_header, resmi_modul):
    assert resmi_modul(resmi_mesai_gunleri="", resmi_gorev_tolerans_dk=15).status_code == 200  # her an mesai dışı
    a = _resmi_arac(client, operator_header, "06 RSM 02")
    _manuel_gecis(client, operator_header, "06 RSM 02", "Resmi Ana Cikis", "cikis")
    _manuel_gecis(client, operator_header, "06 RSM 02", "Resmi Ana Giris", "giris")
    mesajlar = [x["mesaj"] for x in _resmi_alarmlari(client, operator_header, "06 RSM 02")]
    assert len(mesajlar) == 1 and "mesai dışında" in mesajlar[0]  # dönüş için ikinci alarm yok
    # Başka araç: önceden çıkmış, görev bitişi 2 saat önce -> geç dönüş
    b = _resmi_arac(client, operator_header, "06 RSM 03", ad="Servis")
    simdi = datetime.now()
    g = _gorev(client, operator_header, b["id"], simdi - timedelta(hours=5), simdi + timedelta(minutes=1))
    assert g.status_code == 200
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        from backend import models as _models
        emir = db.get(_models.GorevEmri, g.json()["id"])
        emir.cikis_zamani = simdi - timedelta(hours=4)
        emir.bitis = simdi - timedelta(hours=2)
        db.commit()
    finally:
        db.close()
    assert next(x for x in client.get("/gorev-emirleri", headers=operator_header).json() if x["id"] == g.json()["id"])["durum"] == "gecikti"
    _manuel_gecis(client, operator_header, "06 RSM 03", "Resmi Ana Giris", "giris")
    mesaj = _resmi_alarmlari(client, operator_header, "06 RSM 03")[0]["mesaj"]
    assert mesaj.startswith("GEÇ DÖNÜŞ") and "geç döndü" in mesaj


def test_resmi_arac_gorev_emri_kurallari_ve_yetki(client, operator_header, izleyici_header, resmi_modul):
    a = _resmi_arac(client, operator_header, "06 RSM 04")
    simdi = datetime.now()
    assert _gorev(client, operator_header, a["id"], simdi + timedelta(hours=2), simdi + timedelta(hours=1)).status_code == 400
    assert _gorev(client, operator_header, a["id"], simdi - timedelta(hours=3), simdi - timedelta(hours=1)).status_code == 400
    assert _gorev(client, operator_header, a["id"], simdi, simdi + timedelta(days=40)).status_code == 400
    assert _gorev(client, izleyici_header, a["id"], simdi, simdi + timedelta(hours=1)).status_code == 403
    assert client.post("/resmi-araclar", json={"plaka_no": "06 RSM 05", "ad": "X"}, headers=izleyici_header).status_code == 403
    g = _gorev(client, operator_header, a["id"], simdi + timedelta(hours=1), simdi + timedelta(hours=3)).json()
    assert g["durum"] == "bekliyor"
    assert client.post(f"/gorev-emirleri/{g['id']}/iptal", headers=operator_header).json()["durum"] == "iptal"
    # Pasif araca görev emri verilmez
    r = client.put(f"/resmi-araclar/{a['id']}", json={"plaka_no": "06 RSM 04", "ad": "Makam Aracı", "aktif": False}, headers=operator_header)
    assert r.status_code == 200 and r.json()["aktif"] is False
    assert _gorev(client, operator_header, a["id"], simdi, simdi + timedelta(hours=1)).status_code == 404


def test_resmi_arac_aylik_rapor_json_ve_excel(client, operator_header, izleyici_header, resmi_modul):
    assert resmi_modul(resmi_mesai_baslangic="00:00", resmi_mesai_bitis="23:59", resmi_mesai_gunleri="0,1,2,3,4,5,6").status_code == 200
    a = _resmi_arac(client, operator_header, "06 RSM 06")
    simdi = datetime.now()
    _manuel_gecis(client, operator_header, "06 RSM 06", "Resmi Ana Cikis", "cikis")       # görevsiz
    _manuel_gecis(client, operator_header, "06 RSM 06", "Resmi Ana Giris", "giris")
    _gorev(client, operator_header, a["id"], simdi - timedelta(minutes=5), simdi + timedelta(hours=1))
    _manuel_gecis(client, operator_header, "06 RSM 06", "Resmi Ana Cikis", "cikis")       # görevli, dönmedi
    ay = simdi.strftime("%Y-%m")
    r = client.get(f"/resmi-araclar/rapor?ay={ay}", headers=izleyici_header)
    assert r.status_code == 200, r.text
    o = next(x for x in r.json()["ozet"] if x["plaka_no"] == "06 RSM 06")
    assert (o["cikis"], o["gorevli"], o["gorevsiz"]) == (2, 1, 1)
    satirlar = [s for s in r.json()["satirlar"] if s["plaka_no"] == "06 RSM 06"]
    assert satirlar[0]["donus"] and satirlar[1]["donus"] is None and satirlar[1]["gorevli"] == "Ali Sürücü"
    x = client.get(f"/resmi-araclar/rapor?ay={ay}&bicim=xlsx", headers=operator_header)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert client.get("/resmi-araclar/rapor?ay=2026-13", headers=operator_header).status_code == 422


def test_resmi_arac_guvenlik_kamera_cikisindan_sonra_gorev_girer_ve_duzenler(client, operator_header, yetkili_header, resmi_modul):
    assert resmi_modul(resmi_mesai_baslangic="00:00", resmi_mesai_bitis="23:59", resmi_mesai_gunleri="0,1,2,3,4,5,6").status_code == 200
    guvenlik = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "resmi-guvenlik", "güvenlik")
    a = _resmi_arac(client, operator_header, "06 RSM 07")
    # Kamera çıkışı görür: görev emri yok -> alarm
    k = _manuel_gecis(client, operator_header, "06 RSM 07", "Resmi Ana Cikis", "cikis")
    alarm = _resmi_alarmlari(client, operator_header, "06 RSM 07")[0]
    assert alarm["okundu"] is False
    arac = next(x for x in client.get("/resmi-araclar", headers=guvenlik).json() if x["id"] == a["id"])
    assert arac["gorevsiz_cikis_kayit_id"] == k["id"]
    # Güvenlik çıkışa görev bilgisini girer (geçmiş dönüş saati de olabilir)
    donus = datetime.now() + timedelta(hours=3)
    r = client.post("/gorev-emirleri", json={"kayit_id": k["id"], "gorevli": "Veli Şoför", "guzergah": "Liman",
                                             "bitis": donus.isoformat()}, headers=guvenlik)
    assert r.status_code == 200, r.text
    g = r.json()
    assert g["sonradan_giren"] == "resmi-guvenlik" and g["cikis_kayit_id"] == k["id"] and g["durum"] == "görevde"
    assert _resmi_alarmlari(client, operator_header, "06 RSM 07")[0]["okundu"] is True
    assert next(x for x in client.get("/resmi-araclar", headers=guvenlik).json() if x["id"] == a["id"])["gorevsiz_cikis_kayit_id"] is None
    # Aynı çıkışa ikinci görev yok; resmi olmayan / giriş kaydına görev yok
    assert client.post("/gorev-emirleri", json={"kayit_id": k["id"], "gorevli": "X", "bitis": donus.isoformat()},
                       headers=guvenlik).status_code == 409
    giris = _manuel_gecis(client, operator_header, "34 NRM 01", "Resmi Ana Giris", "giris")
    assert client.post("/gorev-emirleri", json={"kayit_id": giris["id"], "gorevli": "X", "bitis": donus.isoformat()},
                       headers=guvenlik).status_code == 404
    # Düzenleme: görevli ve dönüş saati değişir, iz kalır
    r = client.put(f"/gorev-emirleri/{g['id']}", json={"gorevli": "Veli Kaya", "guzergah": "Liman / Gümrük",
                                                       "bitis": (donus + timedelta(hours=1)).isoformat()}, headers=guvenlik)
    assert r.status_code == 200 and r.json()["gorevli"] == "Veli Kaya" and r.json()["guncelleyen"] == "resmi-guvenlik"
    eski = (datetime.now() - timedelta(days=2)).isoformat()
    assert client.put(f"/gorev-emirleri/{g['id']}", json={"gorevli": "V", "bitis": eski}, headers=guvenlik).status_code == 400
    # Dönüşte geç dönüş alarmı yok (süre içinde); raporda görevli ve "sonradan" sayılır
    _manuel_gecis(client, operator_header, "06 RSM 07", "Resmi Ana Giris", "giris")
    assert len(_resmi_alarmlari(client, operator_header, "06 RSM 07")) == 1
    o = next(x for x in client.get(f"/resmi-araclar/rapor?ay={datetime.now():%Y-%m}", headers=operator_header).json()["ozet"]
             if x["plaka_no"] == "06 RSM 07")
    assert (o["gorevli"], o["gorevsiz"], o["sonradan"]) == (1, 0, 1)
    # Güvenlik çıkıştan önce de görev girebilir
    simdi = datetime.now()
    assert _gorev(client, guvenlik, a["id"], simdi, simdi + timedelta(hours=1)).status_code == 200


def test_resmi_arac_donmus_araca_sonradan_gorev_donuste_biter(client, operator_header, resmi_modul):
    assert resmi_modul(resmi_mesai_baslangic="00:00", resmi_mesai_bitis="23:59", resmi_mesai_gunleri="0,1,2,3,4,5,6").status_code == 200
    _resmi_arac(client, operator_header, "06 RSM 08")
    cikis = _kayit_ekle_db("06 RSM 08", "cikis", kamera="Resmi Ana Cikis", once=timedelta(hours=3))
    _kayit_ekle_db("06 RSM 08", "giris", kamera="Resmi Ana Giris", once=timedelta(hours=1))
    r = client.post("/gorev-emirleri", json={"kayit_id": cikis, "gorevli": "Ayşe", "bitis": (datetime.now() + timedelta(hours=5)).isoformat()},
                    headers=operator_header)
    assert r.status_code == 200, r.text
    g = r.json()
    assert g["durum"] == "tamamlandı" and g["bitis"] == g["donus_zamani"]


def test_resmi_arac_gorevle_cikan_araca_cikisi_isle_onerilmez(client, operator_header, resmi_modul):
    a = _resmi_arac(client, operator_header, "06 RSM 09")
    simdi = datetime.now()
    assert _gorev(client, operator_header, a["id"], simdi - timedelta(minutes=5), simdi + timedelta(hours=1)).status_code == 200
    k = _manuel_gecis(client, operator_header, "06 RSM 09", "Resmi Ana Cikis", "cikis")
    arac = next(x for x in client.get("/resmi-araclar", headers=operator_header).json() if x["id"] == a["id"])
    assert arac["konum"] == "disarida" and arac["gorevsiz_cikis_kayit_id"] is None
    assert client.post("/gorev-emirleri", json={"kayit_id": k["id"], "gorevli": "X", "bitis": (simdi + timedelta(hours=2)).isoformat()},
                       headers=operator_header).status_code == 409


def test_resmi_arac_kisilerden_toplu_ekleme(client, operator_header, izleyici_header, resmi_modul):
    k = client.post("/kisiler", json={"ad_soyad": "B.HAVUZ", "plaka_no": "34 TPH 01", "tip": "personel",
                                      "daire_departman": "Araç Havuzu"}, headers=operator_header)
    assert k.status_code == 200, k.text
    assert client.post(f"/kisiler/{k.json()['id']}/plakalar", json={"plaka_no": "34 TPH 02", "aciklama": "Doblo"},
                       headers=operator_header).status_code in (200, 201)
    client.post("/kisiler", json={"ad_soyad": "Ahmet Yılmaz", "plaka_no": "34 TPS 01", "tip": "personel",
                                  "daire_departman": "SONDAJ ŞEFLİK"}, headers=operator_header)
    client.post("/kisiler", json={"ad_soyad": "Pickup", "plaka_no": "39 TPY 77", "tip": "personel"}, headers=operator_header)
    client.post("/kisiler", json={"ad_soyad": "Alakasız", "plaka_no": "06 TPZ 01", "tip": "personel"}, headers=operator_header)
    assert client.get("/resmi-araclar/adaylar?kurum=x", headers=izleyici_header).status_code == 403
    assert client.get("/resmi-araclar/adaylar", headers=operator_header).status_code == 400
    r = client.get("/resmi-araclar/adaylar", params={"kurum": "b. havuz, Şeflik", "plaka": "39 TPY"}, headers=operator_header)
    assert r.status_code == 200, r.text
    plakalar = {a["plaka_no"] for a in r.json()}
    assert {"34 TPH 01", "34 TPH 02", "34 TPS 01", "39 TPY 77"} <= plakalar and "06 TPZ 01" not in plakalar
    # İl kodsuz seri de eşleşir
    assert any(a["plaka_no"] == "39 TPY 77" for a in client.get("/resmi-araclar/adaylar", params={"plaka": "TPY"}, headers=operator_header).json())
    secili = [{"plaka_no": a["plaka_no"], "ad": a["ad"], "birim": a["birim"]} for a in r.json()]
    t = client.post("/resmi-araclar/toplu", json={"araclar": secili + secili[:1]}, headers=operator_header)
    assert t.status_code == 200 and t.json()["eklenen"] == len(secili) and t.json()["atlanan"] == 1
    assert all(a["zaten_kayitli"] for a in client.get("/resmi-araclar/adaylar", params={"kurum": "b.havuz"}, headers=operator_header).json())
    ek = next(x for x in client.get("/resmi-araclar", headers=operator_header).json() if x["plaka_no"] == "34 TPH 02")
    assert ek["ad"] == "B.HAVUZ · Doblo" and ek["birim"] == "Araç Havuzu"


def test_kullanim_kilavuzu_sayfasi(client):
    r = client.get("/kilavuz")
    assert r.status_code == 200 and "Kullanım Kılavuzu" in r.text
    # Metin statik olarak açıkta değil; yalnız süzülmüş uçtan gelir
    assert client.get("/static/kilavuz_icerik.html").status_code == 404


def test_kullanim_kilavuzu_yonetim_bolumu_yetkiye_gore(client, yetkili_header, operator_header, izleyici_header):
    def metin(header=None):
        r = client.get("/kilavuz/icerik", headers=header or {})
        assert r.status_code == 200, r.text
        return r.json()["html"]
    yonetici = metin(yetkili_header)
    assert 'id="yonetim"' in yonetici and "Lisans Yönetimi" in yonetici and 'id="kapi-modu"' in yonetici
    for baska in (metin(operator_header), metin(izleyici_header), metin(), metin({"Authorization": "Bearer bozuk"})):
        assert 'id="yonetim"' not in baska and "Lisans Yönetimi" not in baska and "Kameralar</h3>" not in baska
        assert 'id="kapi-modu"' in baska and "<!--" not in baska
    # Listesiz lisansta resmi araç kapalı: bölümleri de yok
    assert 'id="resmi-araclar"' not in yonetici and "<!--MODUL" not in yonetici
    assert "rolünüze göre" in client.get("/kilavuz/icerik", headers=operator_header).json()["rol_aciklama"]


def test_kullanim_kilavuzu_resmi_arac_modulu_acikken(client, resmi_modul, operator_header, yetkili_header):
    h = client.get("/kilavuz/icerik", headers=operator_header).json()["html"]
    assert 'id="resmi-araclar"' in h and 'id="resmi-arac-kapi"' in h and "Mesai Saatleri</b> kartında" not in h
    assert "Mesai Saatleri</b> kartında" in client.get("/kilavuz/icerik", headers=yetkili_header).json()["html"]


# ---------------- Sunucu kesintisi: kameranın hafızasından geçiş aktarma (2026-10-30) ----------------

@pytest.fixture
def dahua_kamera(monkeypatch):
    kameralar = pts_main._kameralari_oku()
    kamera = {"id": "kesinti-kam", "ad": "Kesinti Nizamiye Giriş", "rtsp_url": "rtsp://admin:x@10.0.0.9/cam",
              "yon": "giris", "aktif": False,
              "dahua_anpr": {"aktif": True, "olaylar": "TrafficJunction", "http_port": 80, "saat_farki_sn": 0}}
    pts_main._kameralari_yaz(kameralar + [kamera])
    simdi = datetime.now().replace(microsecond=0)
    kayitlar = [{"plaka": "34 KSN 01", "zaman": simdi - timedelta(hours=2), "dosya": None},
                {"plaka": "34 KSN 02", "zaman": simdi - timedelta(hours=1), "dosya": None},
                {"plaka": "34 KSN 03", "zaman": simdi - timedelta(minutes=50), "dosya": None},
                {"plaka": "72AB", "zaman": simdi - timedelta(minutes=40), "dosya": None}]  # yarım okuma
    monkeypatch.setattr("backend.dahua_kayit.kayitlari_getir",
                        lambda *a, **k: {"basarili": True, "yontem": "recordFinder", "kayitlar": kayitlar, "ham": [], "hata": None})
    yield kamera, simdi
    pts_main._kameralari_yaz(kameralar)


def test_kameradan_gecmis_onizle_ve_aktar(client, yetkili_header, operator_header, dahua_kamera):
    kamera, simdi = dahua_kamera
    _kayit_ekle_db("34 KSN 01", "giris", kamera="Kesinti Nizamiye Giriş", once=timedelta(hours=2, seconds=-40))  # zaten var
    client.post("/kara-listesi", json={"plaka_no": "34 KSN 03", "sebep": "test"}, headers=operator_header)
    govde = {"baslangic": (simdi - timedelta(hours=3)).isoformat(), "bitis": simdi.isoformat()}
    assert client.post("/kameralar/kesinti-kam/dahua-gecmis", json=govde, headers=operator_header).status_code == 403
    r = client.post("/kameralar/kesinti-kam/dahua-gecmis", json=govde, headers=yetkili_header)
    assert r.status_code == 200, r.text
    o = r.json()
    assert (o["aktarilan"], o["zaten_vardi"], o["eksik_okuma"]) == (2, 1, 1) and len(o["onizleme"]) == 4
    assert next(x for x in o["onizleme"] if x["plaka_no"] == "72AB")["eksik_okuma"] is True
    assert not client.get("/kayitlar?plaka=34 KSN 02", headers=yetkili_header).json()  # önizleme kayıt eklemez
    r = client.post("/kameralar/kesinti-kam/dahua-gecmis", json={**govde, "aktar": True}, headers=yetkili_header).json()
    assert (r["aktarilan"], r["zaten_vardi"], r["kara_liste"], r["eksik_okuma"]) == (2, 1, 1, 1)
    assert not client.get("/kayitlar?plaka=72AB", headers=yetkili_header).json()
    k = client.get("/kayitlar?plaka=34 KSN 02", headers=yetkili_header).json()[0]
    assert k["sonradan_aktarildi"] is True and k["kamera_id"] == "Kesinti Nizamiye Giriş" and k["yon"] == "giris"
    assert k["tarih_saat"].startswith((simdi - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"))
    alarm = [a for a in client.get("/alarmlar?alarm_tipi=kara_liste&limit=500", headers=yetkili_header).json() if a["plaka_no"] == "34 KSN 03"]
    assert alarm and "sunucu kapalıyken" in alarm[0]["mesaj"]
    # İkinci aktarımda hepsi zaten var
    r = client.post("/kameralar/kesinti-kam/dahua-gecmis", json={**govde, "aktar": True}, headers=yetkili_header).json()
    assert (r["aktarilan"], r["zaten_vardi"]) == (0, 3)


def test_sunucu_kesintisi_tespit_ve_otomatik_aktarim(client, yetkili_header, dahua_kamera, monkeypatch):
    kamera, simdi = dahua_kamera
    yeni = [{"plaka": "34 KSN 11", "zaman": simdi - timedelta(hours=2, minutes=30), "dosya": None}]
    monkeypatch.setattr("backend.dahua_kayit.kayitlari_getir",
                        lambda *a, **k: {"basarili": True, "yontem": "recordFinder", "kayitlar": yeni, "ham": [], "hata": None})
    monkeypatch.setattr(pts_main.threading, "Thread",
                        lambda target, args=(), daemon=None: type("T", (), {"start": lambda self: target(*args)})())
    pts_main._kesinti_kaydet(simdi - timedelta(hours=3), simdi, "KAPALIYDI")
    kesinti = client.get("/sunucu-kesintileri", headers=yetkili_header).json()[0]
    assert kesinti["durum"] == "tamamlandi" and kesinti["aktarilan"] == 1 and kesinti["sure"] == "3 sa 0 dk"
    assert kesinti["ayrinti"][0]["kamera"] == "Kesinti Nizamiye Giriş"
    mesajlar = [a["mesaj"] for a in client.get("/alarmlar?alarm_tipi=sunucu_kesintisi&limit=500", headers=yetkili_header).json()]
    assert any(m.startswith("SUNUCU KAPALIYDI") for m in mesajlar) and any("geçiş aktarıldı" in m for m in mesajlar)


def test_nabiz_dosyasi_yaz_oku(tmp_path, monkeypatch):
    monkeypatch.setattr(pts_main, "_NABIZ_DOSYASI", str(tmp_path / "nabiz.json"))
    assert pts_main._nabiz_oku() is None
    an = datetime(2026, 10, 30, 2, 14, 5)
    pts_main._nabiz_yaz(an)
    assert pts_main._nabiz_oku() == an


def _saat_farki_sifirla():
    pts_main._kameralari_yaz([k if k["id"] != "kesinti-kam" else
                              {**k, "dahua_anpr": {kk: v for kk, v in k["dahua_anpr"].items() if kk != "saat_farki_sn"}}
                              for k in pts_main._kameralari_oku()])


def _kamera_saati_senaryosu(client, header, monkeypatch, simdi, plaka_onek, kamera_eksi_gercek):
    """Kamera, gerçek saatten `kamera_eksi_gercek` farklı bir "duvar saati"ni unix saniyesine yazar;
    PTS aynı geçişleri gerçek saatle kaydetmiştir."""
    _saat_farki_sifirla()
    gercek = [simdi - timedelta(hours=h, minutes=7 * h) for h in range(2, 9)]
    for i, z in enumerate(gercek):
        _kayit_ekle_db(f"34 {plaka_onek} {i:02d}", "giris", kamera="Kesinti Nizamiye Giriş", once=simdi - z)

    def kamera_cevabi(*a, kayma=None, **k):
        return {"basarili": True, "yontem": "recordFinder", "ham": [], "hata": None,
                "kayitlar": [{"plaka": f"34{plaka_onek}{i:02d}", "zaman": z + kamera_eksi_gercek + (kayma or timedelta(0)),
                              "dosya": None} for i, z in enumerate(gercek)]}
    monkeypatch.setattr("backend.dahua_kayit.kayitlari_getir", kamera_cevabi)
    govde = {"baslangic": (simdi - timedelta(hours=10)).isoformat(), "bitis": simdi.isoformat()}
    return client.post("/kameralar/kesinti-kam/dahua-gecmis", json=govde, headers=header).json()


def test_kamera_saat_farki_olculur_yerel_ve_kaymis(client, yetkili_header, dahua_kamera, monkeypatch):
    """Sahada (2026-10-31): kamera yerel saati yazıyordu ve "yerel"/"UTC" yorumlarının ikisi de
    yalnız 1 geçişte eşleşti -- kamera saati ayrıca kaymıştı. Fark artık ölçülür."""
    kamera, simdi = dahua_kamera
    monkeypatch.setattr("backend.dahua_kayit.yerel_saat_farki", lambda an=None: timedelta(hours=3))
    r = _kamera_saati_senaryosu(client, yetkili_header, monkeypatch, simdi, "SFA", -timedelta(seconds=95))
    assert r["basarili"], r
    # Kayıtlar testte birkaç yüz ms geç yazılır: ölçülen fark 95-96 sn
    assert re.search(r"yerel saati; kamera saati sistemden 1 dk 3[56] sn geri \(otomatik ölçüldü", r["saat_yorumu"]), r["saat_yorumu"]
    assert (r["zaten_vardi"], r["aktarilan"]) == (7, 0)
    kam = next(k for k in pts_main._kameralari_oku() if k["id"] == "kesinti-kam")
    assert kam["dahua_anpr"]["saat_farki_sn"] in (95, 96)
    # İkinci sorguda ölçüm tekrarlanmaz
    r = client.post("/kameralar/kesinti-kam/dahua-gecmis", json={"baslangic": (simdi - timedelta(hours=10)).isoformat(),
                                                                  "bitis": simdi.isoformat()}, headers=yetkili_header).json()
    assert "daha önce ölçüldü" in r["saat_yorumu"]


def test_kamera_saat_farki_olculur_utc(client, yetkili_header, dahua_kamera, monkeypatch):
    kamera, simdi = dahua_kamera
    monkeypatch.setattr("backend.dahua_kayit.yerel_saat_farki", lambda an=None: timedelta(hours=3))
    r = _kamera_saati_senaryosu(client, yetkili_header, monkeypatch, simdi, "SFB", -timedelta(hours=3))
    assert r["basarili"] and r["saat_yorumu"].startswith("UTC, kamera saati sistemle uyumlu"), r
    assert (r["zaten_vardi"], r["aktarilan"]) == (7, 0)


def test_kamera_saati_dogrulanamazsa_aktarim_yapilmaz(client, yetkili_header, dahua_kamera, monkeypatch):
    kamera, simdi = dahua_kamera
    _saat_farki_sifirla()
    monkeypatch.setattr("backend.dahua_kayit.kayitlari_getir", lambda *a, **k: {
        "basarili": True, "yontem": "recordFinder", "ham": [], "hata": None,
        "kayitlar": [{"plaka": f"34ZZZ{i:02d}", "zaman": simdi - timedelta(hours=1, minutes=i), "dosya": None} for i in range(9)]})
    govde = {"baslangic": (simdi - timedelta(hours=3)).isoformat(), "bitis": simdi.isoformat(), "aktar": True}
    r = client.post("/kameralar/kesinti-kam/dahua-gecmis", json=govde, headers=yetkili_header).json()
    assert r["basarili"] is False and "doğrulanamadı" in r["hata"] and "sistemde hiç yok" in r["hata"] and r["aktarilan"] == 0
    # Kamerada çok az kayıt varsa bunu söyler
    monkeypatch.setattr("backend.dahua_kayit.kayitlari_getir", lambda *a, **k: {
        "basarili": True, "yontem": "recordFinder", "ham": [{"yontem": "recordFinder", "http": 200, "ornek": "found=1"}],
        "hata": None, "kayitlar": [{"plaka": "34ZZZ50", "zaman": simdi - timedelta(hours=1), "dosya": None}]})
    r = client.post("/kameralar/kesinti-kam/dahua-gecmis", json={**govde, "aktar": False}, headers=yetkili_header).json()
    assert "yalnızca 1 geçerli plaka" in r["hata"] and r["ham"][0]["ornek"] == "found=1"
    # Elle seçilirse kullanılır
    r = client.post("/kameralar/kesinti-kam/dahua-gecmis", json={**govde, "aktar": False, "saat": "yerel"},
                    headers=yetkili_header).json()
    assert r["basarili"] and "elle seçildi" in r["saat_yorumu"]


def test_tr_plaka_bicimi():
    for p in ("34 MSM 171", "06EE1242", "39T1157", "34CSZ32", "34YR5662"):
        assert pts_main._gecerli_tr_plaka(p), p
    for p in ("72AB", "EAJ910", "394208", "9AAE958", "45FR", "ACY6", "06285", "39XXC"):
        assert not pts_main._gecerli_tr_plaka(p), p


# ---------------- Gece mutabakatı, sessiz kamera, öneriler, Telegram sorgu, günlük rapor (2026-10-31) ----------------

def test_gece_mutabakati_eksikleri_ekler_ve_oran_kaydeder(client, yetkili_header, dahua_kamera, monkeypatch):
    kamera, simdi = dahua_kamera
    dun = (datetime.now() - timedelta(days=1)).date()
    z = lambda saat, dk=0: datetime.combine(dun, datetime.min.time()) + timedelta(hours=saat, minutes=dk)
    # PTS'te olan iki geçiş; biri PTS'te 1 karakter farklı okunmuş
    for plaka, an in (("34 MUT 01", z(9)), ("34 MUT 02", z(10)), ("34 MUT O3", z(11))):
        _kayit_ekle_db(plaka, "giris", kamera="Kesinti Nizamiye Giriş", once=datetime.now() - an)
    kayitlar = [{"plaka": "34MUT01", "zaman": z(9), "dosya": None},
                {"plaka": "34MUT02", "zaman": z(10, 1), "dosya": None},
                {"plaka": "34MUT03", "zaman": z(11), "dosya": None},   # PTS "34 MUT O3" okumuş: aynı geçiş
                {"plaka": "34MUT04", "zaman": z(12), "dosya": None},   # PTS kaçırmış
                {"plaka": "34MU", "zaman": z(13), "dosya": None}]      # yarım okuma
    monkeypatch.setattr("backend.dahua_kayit.kayitlari_getir",
                        lambda *a, **k: {"basarili": True, "yontem": "recordFinder", "kayitlar": kayitlar, "ham": [], "hata": None})
    sonuc = pts_main._mutabakat_calistir(dun, [next(k for k in pts_main._kameralari_oku() if k["id"] == "kesinti-kam")])
    m = sonuc[0]
    assert (m["kamera_gecis"], m["pts_yakalanan"], m["eklenen"], m["eksik_okuma"]) == (4, 3, 1, 1) and m["oran"] == 75.0
    eklenen = client.get("/kayitlar?plaka=34 MUT 04", headers=yetkili_header).json()[0]
    assert eklenen["sonradan_aktarildi"] is True
    liste = client.get("/kamera-mutabakati", headers=yetkili_header).json()
    assert any(x["kamera"] == "Kesinti Nizamiye Giriş" and x["gun"] == dun.isoformat() for x in liste)
    # Aynı gün yeniden: satır yenilenir, ikinci kez eklenmez
    m2 = pts_main._mutabakat_calistir(dun, [next(k for k in pts_main._kameralari_oku() if k["id"] == "kesinti-kam")])[0]
    assert (m2["pts_yakalanan"], m2["eklenen"]) == (4, 0)
    assert sum(1 for x in client.get("/kamera-mutabakati", headers=yetkili_header).json()
               if x["kamera"] == "Kesinti Nizamiye Giriş" and x["gun"] == dun.isoformat()) == 1


def test_gece_mutabakati_gunde_bir_kez_ayarli_saatte(monkeypatch):
    cagrilar = []
    monkeypatch.setattr(pts_main, "_mutabakat_calistir", lambda gun, kameralar=None: cagrilar.append((gun, len(kameralar))))
    monkeypatch.setattr(pts_main, "_dahua_kayitli_kameralar", lambda: [{"id": "x", "ad": "Mutabakat Test Kam"}])
    monkeypatch.setattr(pts_main, "_son_mutabakat_gunu", None)
    monkeypatch.setattr(pts_main, "_sistem_ayarlari_oku", lambda: {"gece_mutabakati_saat": "03:30"})
    assert pts_main._mutabakat_bir_kontrol(datetime(2026, 11, 2, 3, 0)) is False
    assert pts_main._mutabakat_bir_kontrol(datetime(2026, 11, 2, 3, 31)) is True
    assert pts_main._mutabakat_bir_kontrol(datetime(2026, 11, 2, 9, 0)) is False
    assert cagrilar == [(datetime(2026, 11, 1).date(), 1)]
    monkeypatch.setattr(pts_main, "_sistem_ayarlari_oku", lambda: {"gece_mutabakati_saat": ""})
    assert pts_main._mutabakat_bir_kontrol(datetime(2026, 11, 3, 4, 0)) is False


def test_sessiz_kamera_alarmi(client, yetkili_header, monkeypatch):
    simdi = datetime.now().replace(microsecond=0)
    kam = {"id": "sessiz-kam", "ad": "Sessiz Test Kamera", "aktif": True, "rtsp_url": "rtsp://x"}
    monkeypatch.setattr(pts_main, "_kameralari_oku", lambda: [kam])
    monkeypatch.setitem(pts_main._aktif_pipelineler, "sessiz-kam", type("P", (), {"calisiyor": True})())
    monkeypatch.setattr(pts_main, "_sistem_ayarlari_oku", lambda: {"sessiz_kamera_dk": 60})
    # Son 14 günde her gün bu saatlerde 5 geçiş; son kayıt 3 saat önce
    for g in range(1, 15):
        for i in range(5):
            _kayit_ekle_db(f"34 SES {g:02d}{i}", "giris", kamera="Sessiz Test Kamera", once=timedelta(days=g, minutes=10 * i + 5))
    _kayit_ekle_db("34 SES 999", "giris", kamera="Sessiz Test Kamera", once=timedelta(hours=3))
    assert pts_main._sessiz_kamera_bir_kontrol(simdi) == ["Sessiz Test Kamera"]
    alarm = [a for a in client.get("/alarmlar?alarm_tipi=sessiz_kamera&limit=50", headers=yetkili_header).json()
             if "Sessiz Test Kamera" in a["mesaj"]]
    assert alarm and alarm[0]["mesaj"].startswith("SESSİZ KAMERA: Sessiz Test Kamera 60 dakikadır plaka okumuyor (son plaka")
    assert pts_main._sessiz_kamera_bir_kontrol(simdi) == []  # aynı sessizlik için ikinci alarm yok
    # Yeni plaka gelince sessizlik biter
    _kayit_ekle_db("34 SES 998", "giris", kamera="Sessiz Test Kamera", once=timedelta(minutes=1))
    assert pts_main._sessiz_kamera_bir_kontrol(simdi) == []
    # Trafiği olmayan kamera (gece/az kullanılan) alarm vermez
    kam2 = {"id": "sakin-kam", "ad": "Sakin Kamera", "aktif": True}
    monkeypatch.setattr(pts_main, "_kameralari_oku", lambda: [kam2])
    monkeypatch.setitem(pts_main._aktif_pipelineler, "sakin-kam", type("P", (), {"calisiyor": True})())
    assert pts_main._sessiz_kamera_bir_kontrol(simdi) == []


def test_sik_gelen_tanimsiz_arac_onerileri(client, operator_header, izleyici_header):
    for g in range(6):
        _kayit_ekle_db("34 ONR 01", "giris", yetki="yetkisiz", once=timedelta(days=g, hours=1), not_metni="Kargo")
    for g in range(2):
        _kayit_ekle_db("34 ONR 02", "giris", yetki="yetkisiz", once=timedelta(days=g, hours=2))
    for g in range(6):
        _kayit_ekle_db("34 ONR 03", "giris", yetki="yetkisiz", once=timedelta(days=g, hours=3))
    client.post("/kisiler", json={"ad_soyad": "Tanımlı", "plaka_no": "34 ONR 03", "tip": "personel"}, headers=operator_header)
    assert client.get("/kisi-onerileri", headers=izleyici_header).status_code == 403
    liste = client.get("/kisi-onerileri", headers=operator_header).json()
    o = next(x for x in liste if x["plaka_no"] == "34 ONR 01")
    assert o["gun_sayisi"] == 6 and o["en_sik_not"] == "Kargo"
    assert not any(x["plaka_no"] in ("34 ONR 02", "34 ONR 03") for x in liste)  # az gelen / zaten tanımlı
    assert client.post("/kisi-onerileri/yoksay", json={"plaka_no": "34 ONR 01"}, headers=operator_header).status_code == 200
    assert not any(x["plaka_no"] == "34 ONR 01" for x in client.get("/kisi-onerileri", headers=operator_header).json())


def test_telegram_komut_cozme():
    from backend.telegram_sorgu import komut_coz
    assert komut_coz("/start") == ("yardim", None)
    assert komut_coz("İçeride") == ("iceride", None)
    assert komut_coz("özet") == ("ozet", None)
    assert komut_coz("alarmlar") == ("alarmlar", None)
    assert komut_coz("34 abc 123") == ("plaka", "34ABC123")
    assert komut_coz("merhaba nasılsın") == ("bilinmiyor", "merhaba nasılsın")
    # Sahada (2026-10-31): doğal cümle
    assert komut_coz("Plaka 34 MRU 811 içeride mi") == ("plaka", "34MRU811")
    assert komut_coz("34mru811 nerede?") == ("plaka", "34MRU811")
    assert komut_coz("MRU81 diye bir araç var mı") == ("plaka", "MRU81")
    assert komut_coz("içeride kaç araç var") == ("iceride", None)
    assert komut_coz("bugünün özetini atar mısın") == ("ozet", None)
    assert komut_coz("Son alarmlar neler") == ("alarmlar", None)


def test_telegram_sorgu_yalniz_kayitli_sohbete_cevap_verir(client, operator_header):
    from backend.database import SessionLocal
    from backend import models as _m
    db = SessionLocal()
    try:
        db.add(_m.BildirimAyarlari(ad="Amir", tip="telegram", hedef="555001", tetikleyici="gunluk_ozet", aktif=True))
        db.commit()
        _kayit_ekle_db("34 TLG 01", "giris", once=timedelta(minutes=20), not_metni="Teknik servis")
        simdi = time.time()
        sohbet, cevap = pts_main._telegram_mesaji_isle(db, {"chat": {"id": 555001}, "text": "34 tlg 01", "date": simdi})
        assert sohbet == "555001" and "İÇERİDE" in cevap and "Teknik servis" in cevap
        _, cevap = pts_main._telegram_mesaji_isle(db, {"chat": {"id": 555001}, "text": "TLG0", "date": simdi})
        assert "Benzer plakalar" in cevap and "34 TLG 01" in cevap
        _, cevap = pts_main._telegram_mesaji_isle(db, {"chat": {"id": 555001}, "text": "özet", "date": simdi})
        assert "Giriş:" in cevap and "Şu an içeride" in cevap
        _, cevap = pts_main._telegram_mesaji_isle(db, {"chat": {"id": 999}, "text": "34 TLG 01", "date": simdi})
        assert "yetkili değil" in cevap and "TLG" not in cevap
        assert pts_main._telegram_mesaji_isle(db, {"chat": {"id": 555001}, "text": "özet", "date": simdi - 3600}) is None
        assert db.query(_m.DenetimKaydi).filter(_m.DenetimKaydi.eylem == "telegram_sorgu").count() >= 3
    finally:
        db.close()


def test_gunluk_yonetici_raporu_pdf(client, yetkili_header, izleyici_header):
    dun = (datetime.now() - timedelta(days=1)).date()
    an = datetime.combine(dun, datetime.min.time()) + timedelta(hours=9)
    _kayit_ekle_db("34 GRP 01", "giris", yetki="kara_liste", kamera="Rapor Kapı", once=datetime.now() - an)
    r = client.get(f"/raporlar/gunluk.pdf?gun={dun.isoformat()}", headers=izleyici_header)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        v = pts_main._gunluk_rapor_verisi(db, dun)
    finally:
        db.close()
    assert any(p == "34 GRP 01" for _, p, _ in v["kara_liste"]) and sum(v["saatlik"]) >= 1
    assert client.get(f"/raporlar/gunluk.pdf?gun={(datetime.now() + timedelta(days=2)).date().isoformat()}",
                      headers=yetkili_header).status_code == 400


def test_gunluk_ozet_pdf_eposta_eki_ve_webhooka_yol_gitmez(monkeypatch):
    yakalanan = {}
    monkeypatch.setattr(pts_main, "_bildirim_tetikle", lambda db, t, veri: yakalanan.update(veri))
    pts_main._gunluk_ozet_gonder()
    assert os.path.isfile(yakalanan["pdf_yolu"]) and yakalanan["pdf_yolu"].endswith(".pdf")
    from backend import eposta
    gonderilen = {}
    monkeypatch.setattr(eposta, "eposta_gonder_sync", lambda alici, konu, metin, ek_yolu=None: gonderilen.update(
        alici=alici, konu=konu, ek=ek_yolu) or (True, None))
    assert pts_main._bildirim_gonder_sync("email", "mudur@kurum.gov.tr", "POST", yakalanan) == (True, None)
    assert gonderilen["ek"] == yakalanan["pdf_yolu"] and gonderilen["konu"].startswith("PTS: Günlük Özet")
    webhook = {}
    monkeypatch.setattr(pts_main, "_webhook_gonder_sync", lambda h, m, veri: webhook.update(veri) or (True, None))
    pts_main._bildirim_gonder_sync("webhook", "https://x", "POST", yakalanan)
    assert "pdf_yolu" not in webhook and webhook["olay"] == "Günlük Özet"


def test_bildirim_art_arda_gonderilemezse_alarm(client, yetkili_header, monkeypatch):
    """Sahada (2026-10-31): Telegram bot anahtarı geçersiz olmuş, iki hafta bildirim gitmemiş, fark edilmemişti."""
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync", lambda *a: (False, "Telegram bot anahtarı geçersiz (Unauthorized)"))
    monkeypatch.setattr(pts_main, "_bildirim_hata_sayaci", {})
    for _ in range(2):
        pts_main._bildirim_gonder_izle(990, "Nöbetçi Telegram", "telegram", "123", "POST", {"olay": "x"})
    alarmlar = lambda: [a for a in client.get("/alarmlar?alarm_tipi=bildirim_hatasi&limit=50", headers=yetkili_header).json()
                        if "Nöbetçi Telegram" in a["mesaj"]]
    assert alarmlar() == []
    for _ in range(3):
        pts_main._bildirim_gonder_izle(990, "Nöbetçi Telegram", "telegram", "123", "POST", {"olay": "x"})
    assert len(alarmlar()) == 1 and "Unauthorized" in alarmlar()[0]["mesaj"]  # günde bir kez
    monkeypatch.setattr(pts_main, "_bildirim_gonder_sync", lambda *a: (True, None))
    pts_main._bildirim_gonder_izle(990, "Nöbetçi Telegram", "telegram", "123", "POST", {"olay": "x"})
    assert 990 not in pts_main._bildirim_hata_sayaci


def test_telegram_401_aciklamasi():
    import io
    import urllib.error
    from backend import telegram_bildirim
    hata = urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b'{"ok":false,"description":"Unauthorized"}'))
    assert "BotFather" in telegram_bildirim._http_hatasi_aciklamasi(hata)


def test_resmi_arac_listeden_kaldirma(client, operator_header, izleyici_header, resmi_modul):
    a = _resmi_arac(client, operator_header, "06 RSM 41")
    assert client.delete(f"/resmi-araclar/{a['id']}", headers=izleyici_header).status_code == 403
    assert client.delete(f"/resmi-araclar/{a['id']}", headers=operator_header).status_code == 200
    assert not any(x["id"] == a["id"] for x in client.get("/resmi-araclar", headers=operator_header).json())
    # Görev geçmişi olan araç silinmez
    b = _resmi_arac(client, operator_header, "06 RSM 42")
    simdi = datetime.now()
    assert _gorev(client, operator_header, b["id"], simdi, simdi + timedelta(hours=1)).status_code == 200
    r = client.delete(f"/resmi-araclar/{b['id']}", headers=operator_header)
    assert r.status_code == 409 and "pasif" in r.json()["detail"]


# ---------------- Araç rengi, fotoğraflı bildirim (2026-10-31; marka/tip 2026-11-02 kaldırıldı) ----------------

def test_arac_rengi_kayittan_once_gelirse_kayda_yazilir_marka_yazilmaz(client, operator_header, monkeypatch):
    monkeypatch.setattr(pts_main, "_arac_ozellik_onbellek", {})
    pts_main._arac_ozelligi_geldi("Renk Kam", "34UYS01", {"renk": "Kırmızı", "marka": "Hyundai", "tip": "SUV"})
    k = _manuel_gecis(client, operator_header, "34 UYS 01", "Renk Kam", "giris")
    assert k["arac_renk"] == "Kırmızı"
    assert "arac_marka" not in k and "arac_tip" not in k
    assert client.get("/alarmlar?alarm_tipi=arac_uyusmazligi&limit=100", headers=operator_header).json() == []


def test_arac_rengi_kayittan_sonra_gelirse_kayit_guncellenir(client, operator_header, monkeypatch):
    monkeypatch.setattr(pts_main, "_arac_ozellik_onbellek", {})
    k = _manuel_gecis(client, operator_header, "34 UYS 02", "Renk Kam", "giris")
    assert k["arac_renk"] is None
    pts_main._arac_ozelligi_geldi("Renk Kam", "34UYS02", {"renk": "Siyah", "marka": "Renault"})
    guncel = next(x for x in client.get("/kayitlar?plaka=34 UYS 02", headers=operator_header).json() if x["id"] == k["id"])
    assert guncel["arac_renk"] == "Siyah"


def test_eski_marka_tip_acilista_silinir():
    import asyncio
    from backend.database import SessionLocal
    k = _kayit_ekle_db("34 UYS 06", "giris", arac_renk="Beyaz", arac_marka="Honda", arac_tip="SUV")
    asyncio.run(pts_main._bozuk_arac_ozelliklerini_temizle())
    db = SessionLocal()
    try:
        from backend import models as _models
        kayit = db.get(_models.Kayit, k)
        assert (kayit.arac_renk, kayit.arac_marka, kayit.arac_tip) == ("Beyaz", None, None)
    finally:
        db.close()


def test_alarm_bildirimleri_fotografli_olagan_gecis_metin(tmp_path, monkeypatch):
    foto = tmp_path / "arac.jpg"
    foto.write_bytes(b"\xff\xd8" + b"x" * 2000)
    from backend import telegram_bildirim, eposta
    cagri = {}
    monkeypatch.setattr(telegram_bildirim, "fotografli_gonder_sync", lambda c, v, f: cagri.update(foto=f) or (True, None))
    monkeypatch.setattr(telegram_bildirim, "telegram_gonder_sync", lambda c, v: cagri.update(metin=True) or (True, None))
    pts_main._bildirim_gonder_sync("telegram", "1", "POST", {"yetki_durumu": "kara_liste", "goruntu_yolu": str(foto)})
    assert cagri == {"foto": str(foto)}
    cagri.clear()
    pts_main._bildirim_gonder_sync("telegram", "1", "POST", {"yetki_durumu": "yetkili", "goruntu_yolu": str(foto)})
    assert cagri == {"metin": True}
    eklenen = {}
    monkeypatch.setattr(eposta, "eposta_gonder_sync", lambda a, k, m, ek_yolu=None: eklenen.update(ek=ek_yolu) or (True, None))
    pts_main._bildirim_gonder_sync("email", "a@b.co", "POST", {"alarm_tipi": "klon_plaka", "goruntu_yolu": str(foto)})
    assert eklenen["ek"] == str(foto)


def test_telegram_plaka_cevabinda_arac_rengi(client):
    from backend.database import SessionLocal
    _kayit_ekle_db("34 UYS 05", "giris", once=timedelta(days=1), arac_renk="Beyaz")
    db = SessionLocal()
    try:
        cevap = pts_main._telegram_plaka_cevabi(db, "34UYS05")
        assert "Araç rengi: Beyaz" in cevap and "Ford" not in cevap
    finally:
        db.close()


# ------------------------------------------------------------------
# Merkezi izleme (2026-10-31): sağlık özeti satıcının merkezine gider; kişisel veri gitmez.
# ------------------------------------------------------------------
def test_merkez_izleme_yalniz_yonetici(client, operator_header, admin_header):
    assert client.get("/merkez-izleme", headers=operator_header).status_code == 403
    assert client.get("/merkez-izleme/ozet", headers=operator_header).status_code == 403
    d = client.get("/merkez-izleme", headers=admin_header).json()
    assert d["aktif"] is False and d["anahtar_var"] is False


def test_merkez_ozeti_kisisel_veri_icermez(client, admin_header, monkeypatch):
    from backend import merkez_istemci
    # Gerçek kurulumdaki gibi kamera tanımlı olsun (2026-10-31: kamera alanı adı yasaklı
    # listeyle çakışıp gönderimi durduruyordu; kamerasız testte görünmemişti).
    monkeypatch.setattr(pts_main, "_kameralari_oku", lambda: [
        {"id": "k1", "ad": "Ana Kapı Giriş", "aktif": True, "rtsp_url": "rtsp://kullanici:parola@10.0.0.5/1"}])
    client.post("/kayitlar", json={"plaka_no": "34 MRK 001", "yon": "giris", "kamera_id": "Ana Kapı Giriş"}, headers=admin_header)
    ozet = client.get("/merkez-izleme/ozet", headers=admin_header).json()
    assert ozet["kameralar"][0]["ad"] == "Ana Kapı Giriş" and ozet["kameralar"][0]["bugun_okuma"] >= 1
    assert "rtsp" not in json.dumps(ozet) and "parola" not in json.dumps(ozet)
    for alan in ("kameralar", "disk", "yedek", "lisans", "alarmlar_24s", "kesintiler_7g", "uyarilar", "surum"):
        assert alan in ozet
    assert merkez_istemci.yasakli_alan_var_mi(ozet) is None
    assert "34 MRK 001" not in json.dumps(ozet, ensure_ascii=False)
    assert "34MRK001" not in json.dumps(ozet, ensure_ascii=False)


def test_merkez_izleme_ayar_dogrulama(client, admin_header):
    r = client.put("/merkez-izleme", json={"aktif": True, "url": "http://izleme.firma.com", "anahtar": "x" * 20}, headers=admin_header)
    assert r.status_code == 400 and "https" in r.json()["detail"]
    r = client.put("/merkez-izleme", json={"aktif": True, "url": "https://izleme.firma.com"}, headers=admin_header)
    assert r.status_code == 400 and "anahtar" in r.json()["detail"]


def test_merkez_izleme_uctan_uca(client, admin_header, tmp_path, monkeypatch):
    """PTS -> merkez: anahtar merkezden alınır, PTS'e girilir, özet gider, panoda görünür."""
    import base64 as _b64
    import io
    from backend import merkez_istemci
    from merkez import uygulama as merkez_uyg
    monkeypatch.setenv("MERKEZ_VERITABANI", str(tmp_path / "merkez.db"))
    monkeypatch.setenv("MERKEZ_YONETICI_PAROLA", "merkez-parola-12345")
    monkeypatch.setenv("MERKEZ_BILDIRIM_DONGUSU", "0")
    yetki = {"Authorization": "Basic " + _b64.b64encode(b"yonetici:merkez-parola-12345").decode()}
    merkez = TestClient(merkez_uyg.app)
    anahtar = merkez.post("/api/kurulumlar", json={"ad": "Test Lojman"}, headers=yetki).json()["anahtar"]

    class _Yanit(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _sahte_urlopen(istek, timeout=None):
        assert istek.full_url == "https://merkez.test/api/nabiz"
        r = merkez.post("/api/nabiz", content=istek.data, headers=dict(istek.header_items()))
        if r.status_code != 200:
            raise merkez_istemci.urllib.error.HTTPError(istek.full_url, r.status_code, r.text, {}, None)
        return _Yanit(r.content)

    monkeypatch.setattr(merkez_istemci.urllib.request, "urlopen", _sahte_urlopen)
    r = client.put("/merkez-izleme", json={"aktif": True, "url": "https://merkez.test", "anahtar": "yanlis-anahtar-123",
                                           "aralik_sn": 300}, headers=admin_header)
    assert r.status_code == 200 and "tanınmıyor" in r.json()["son_hata"]

    r = client.put("/merkez-izleme", json={"aktif": True, "url": "https://merkez.test", "anahtar": anahtar,
                                           "aralik_sn": 300}, headers=admin_header)
    d = r.json()
    assert r.status_code == 200 and d["son_hata"] is None and d["son_basarili"]
    assert anahtar not in json.dumps(d) and d["anahtar_var"] is True
    # Anahtar boş gönderilirse kayıtlı anahtar korunur.
    assert client.post("/merkez-izleme/gonder", headers=admin_header).status_code == 200
    client.put("/merkez-izleme", json={"aktif": True, "url": "https://merkez.test", "aralik_sn": 600}, headers=admin_header)
    assert client.post("/merkez-izleme/gonder", headers=admin_header).status_code == 200

    k = merkez.get("/api/kurulumlar", headers=yetki).json()["kurulumlar"][0]
    assert k["ad"] == "Test Lojman" and k["son_nabiz"] and k["surum"]

    client.put("/merkez-izleme", json={"aktif": False, "url": "https://merkez.test"}, headers=admin_header)
    r = client.post("/merkez-izleme/gonder", headers=admin_header)
    assert r.status_code == 400 and "kapalı" in r.json()["detail"]


def test_istatistik_bugun_sayilari(client, admin_header):
    """2026-11-02: Kontrol Merkezi "Bugün" şeridi."""
    once = client.get("/kayitlar/istatistik", headers=admin_header).json()
    for alan in ("bugun_giris", "bugun_cikis", "bugun_ziyaretci", "bugun_kara_liste"):
        assert alan in once
    _kayit_ekle_db("34 BGN 01", "giris", yetki="yetkisiz", once=timedelta(minutes=1))
    _kayit_ekle_db("34 BGN 01", "cikis", yetki="yetkisiz", once=timedelta(seconds=30))
    sonra = client.get("/kayitlar/istatistik", headers=admin_header).json()
    assert sonra["bugun_giris"] == once["bugun_giris"] + 1
    assert sonra["bugun_cikis"] == once["bugun_cikis"] + 1
    assert sonra["bugun_ziyaretci"] == once["bugun_ziyaretci"] + 1


def test_kisi_sayilari(client, admin_header, operator_header):
    """2026-11-02: Kişiler ekranındaki sekme sayıları."""
    once = client.get("/kisi-sayilari", headers=operator_header).json()
    r = client.post("/kisiler", json={"ad_soyad": "Sayı Ziyaretçi", "plaka_no": "34 SAY 01", "tip": "ziyaretci",
                                      "bitis_tarihi": (datetime.now() + timedelta(days=3)).isoformat()}, headers=admin_header)
    assert r.status_code == 200, r.text
    sonra = client.get("/kisi-sayilari", headers=operator_header).json()
    assert sonra["toplam"] == once["toplam"] + 1
    assert sonra["tipler"].get("ziyaretci", 0) == once["tipler"].get("ziyaretci", 0) + 1
    assert sonra["bitecek"] == once["bitecek"] + 1


def test_genel_arama(client, admin_header, operator_header):
    """2026-11-03: üst çubuktaki genel arama (Ctrl+K)."""
    r = client.post("/kisiler", json={"ad_soyad": "Arama Deneme Kişisi", "plaka_no": "34 ARA 77", "tip": "personel"}, headers=admin_header)
    assert r.status_code == 200, r.text
    _kayit_ekle_db("34 ARA 77", "giris", once=timedelta(minutes=2))
    client.post("/kara-listesi", json={"plaka_no": "34 ARK 01", "sebep": "deneme"}, headers=admin_header)
    d = client.get("/ara?q=ara 77", headers=operator_header).json()
    assert any(k["plaka_no"] == "34 ARA 77" for k in d["kisiler"])
    assert d["gecisler"] and d["gecisler"][0]["plaka_no"] == "34 ARA 77"
    assert "34 ARA 77" in d["iceride"]
    assert client.get("/ara?q=deneme kişi", headers=operator_header).json()["kisiler"]
    assert [x["plaka_no"] for x in client.get("/ara?q=34ARK", headers=operator_header).json()["kara_liste"]] == ["34 ARK 01"]
    assert client.get("/ara?q=a", headers=operator_header).json()["kisiler"] == []


def test_her_geciste_foto_ayari(tmp_path, monkeypatch):
    """2026-11-03: ayar açıkken tanımlı araç geçişi de Telegram'a fotoğraflı gider."""
    foto = tmp_path / "arac.jpg"
    foto.write_bytes(b"\xff\xd8" + b"x" * 2000)
    from backend import telegram_bildirim
    cagri = {}
    monkeypatch.setattr(telegram_bildirim, "fotografli_gonder_sync", lambda c, v, f: cagri.update(foto=f) or (True, None))
    monkeypatch.setattr(telegram_bildirim, "telegram_gonder_sync", lambda c, v: cagri.update(metin=True) or (True, None))
    ayarlar = dict(pts_main._sistem_ayarlari_oku())
    monkeypatch.setattr(pts_main, "_sistem_ayarlari_oku", lambda: {**ayarlar, "bildirim_her_geciste_foto": True})
    pts_main._bildirim_gonder_sync("telegram", "1", "POST", {"yetki_durumu": "yetkili", "goruntu_yolu": str(foto)})
    assert cagri == {"foto": str(foto)}
    cagri.clear()
    monkeypatch.setattr(pts_main, "_sistem_ayarlari_oku", lambda: {**ayarlar, "bildirim_her_geciste_foto": False})
    pts_main._bildirim_gonder_sync("telegram", "1", "POST", {"yetki_durumu": "yetkili", "goruntu_yolu": str(foto)})
    assert cagri == {"metin": True}


def test_uzun_akislar_veritabani_baglantisi_tutmaz(client, yetkili_header):
    """2026-11-06 saha hatası: FastAPI 0.118+ ile /olaylar/sse ve kamera akışı açık
    kaldıkça havuzdan birer veritabanı bağlantısı tutuyordu; birkaç panel (SSE +
    kamera akışları) 15'lik havuzu doldurunca tüm sayfalar dakikalarca açılmadı.
    Akış dönerken havuzda ödünç bağlantı kalmamalı; uzun akış uçları get_db
    bağımlılığı kullanmamalı."""
    import asyncio
    from backend.database import engine, get_db

    class SahteIstek:
        async def is_disconnected(self):
            return True

    onceki = len(pts_main._sse_istemcileri)
    yanit = asyncio.run(pts_main.sse_baglantisi(SahteIstek(), authorization=yetkili_header["Authorization"]))
    assert yanit.media_type == "text/event-stream"
    assert engine.pool.checkedout() == 0
    del pts_main._sse_istemcileri[onceki:]
    for yol in ("/olaylar/sse", "/kameralar/{kamera_id}/akis"):
        rota = next(r for r in app.routes if getattr(r, "path", None) == yol)
        assert all(d.call is not get_db for d in rota.dependant.dependencies), yol


def test_yazilim_guncellemeleri_tarama_alarm_ve_uygula(client, yetkili_header, monkeypatch, tmp_path):
    """2026-11-06: Yönetim Paneli > Yazılım Güncellemeleri."""
    from backend import yazilim_guncelleme as yg
    from backend.database import SessionLocal
    monkeypatch.setenv("PTS_GUNCELLEME_KLASORU", str(tmp_path / "yg"))
    sonuc = {"zaman": "2026-11-06T10:00:00", "acik_paket": 1, "acik_sayisi": 1, "hata": 0, "paketler": [
        {"ad": "pillow", "surum": "11.0.0", "en_yeni": "13.0.0", "onerilen": "12.1.1", "tutulan": False,
         "guncel_degil": True, "aciklar": [{"id": "CVE-X", "ozet": "", "duzelten": ["12.1.1"]}]},
        {"ad": "onnxruntime", "surum": "1.29.0", "en_yeni": "1.31.0", "onerilen": "1.30.0", "tutulan": True,
         "guncel_degil": True, "aciklar": [{"id": "CVE-Y", "ozet": "", "duzelten": ["1.30.0"]}]}]}
    monkeypatch.setattr(yg, "tara", lambda: dict(sonuc))
    bildirim = []
    monkeypatch.setattr(pts_main, "_bildirim_tetikle", lambda db, t, v: bildirim.append(t))

    bos = client.get("/yazilim-guncellemeleri", headers=yetkili_header).json()
    assert bos["tarama"] is None and bos["plan"] == [] and bos["siklik"] == "haftalik"
    # Elle tarama alarm üretmez; zamanlanmış tarama yeni açıkta bir kez üretir.
    r = client.post("/yazilim-guncellemeleri/tara", headers=yetkili_header).json()
    assert [(p["ad"], p["yeni"]) for p in r["plan"]] == [("pillow", "12.1.1")]   # plaka motoru paketi plana girmez
    assert bildirim == []
    sonuc["paketler"][0]["aciklar"].append({"id": "CVE-Z", "ozet": "", "duzelten": ["12.1.1"]})
    pts_main._yazilim_taramasi_yap()
    pts_main._yazilim_taramasi_yap()
    assert bildirim == ["yazilim_guncellemesi"]
    db = SessionLocal()
    try:
        from backend import models as M
        assert db.query(M.Alarm).filter(M.Alarm.alarm_tipi == "yazilim_guncellemesi").count() >= 1
    finally:
        db.close()

    # Sıklık ayarı ve zamanlama.
    assert client.put("/yazilim-guncellemeleri/ayar", headers=yetkili_header, json={"siklik": "her_gun"}).status_code == 400
    assert client.put("/yazilim-guncellemeleri/ayar", headers=yetkili_header, json={"siklik": "aylik"}).json()["siklik"] == "aylik"
    from datetime import datetime
    assert pts_main._yazilim_taramasi_gerekli_mi(datetime(2026, 11, 20)) is False
    assert pts_main._yazilim_taramasi_gerekli_mi(datetime(2026, 12, 7)) is True
    client.put("/yazilim-guncellemeleri/ayar", headers=yetkili_header, json={"siklik": "kapali"})
    assert pts_main._yazilim_taramasi_gerekli_mi(datetime(2027, 1, 1)) is False
    client.put("/yazilim-guncellemeleri/ayar", headers=yetkili_header, json={"siklik": "haftalik"})

    # Uygula: plan dosyası yazılır, betik başlatılır (burada taklit).
    baslatilan = []
    monkeypatch.setattr(pts_main, "_guncelleme_betigini_baslat", lambda islem: (baslatilan.append(islem) or (True, "ok")))
    u = client.post("/yazilim-guncellemeleri/uygula", headers=yetkili_header).json()
    assert u["basladi"] is True and baslatilan == ["uygula"]
    assert [(p["ad"], p["yeni"]) for p in yg.json_oku("plan.json")] == [("pillow", "12.1.1")]
    # İşlem sürerken ikinci istek reddedilir; izleme bitince serbest.
    yg.json_yaz("durum.json", {"islem": "uygula", "baslangic": datetime.now().isoformat(), "bitis": None})
    assert client.post("/yazilim-guncellemeleri/uygula", headers=yetkili_header).status_code == 409
    yg.main(["izleme-sonucu", "ok", "180"])
    assert yg.json_oku("durum.json")["izleme"] == "PTS yeniden başlatıldı; 180 sn izleme sorunsuz"
    assert client.get("/yazilim-guncellemeleri", headers=yetkili_header).json()["suruyor"] is False
    # Yedek yokken geri alma reddedilir.
    assert client.post("/yazilim-guncellemeleri/geri-al", headers=yetkili_header).status_code == 400


def test_yazilim_guncellemeleri_yalniz_yonetici(client, yetkili_header):
    h = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "yg_operator", "operatör")
    assert client.get("/yazilim-guncellemeleri", headers=h).status_code == 403
    assert client.post("/yazilim-guncellemeleri/uygula", headers=h).status_code == 403


def test_yazilim_guncellemesi_demoda_uygulanamaz(client, yetkili_header, monkeypatch, tmp_path):
    from backend import yazilim_guncelleme as yg
    monkeypatch.setenv("PTS_GUNCELLEME_KLASORU", str(tmp_path / "yg"))
    monkeypatch.setenv("PTS_GUNCELLEME_UYGULAMA_KAPALI", "1")
    yg.json_yaz("tarama.json", {"paketler": [{"ad": "pillow", "surum": "11.0.0", "aciklar": [{"id": "X"}],
                                             "onerilen": "12.1.1", "tutulan": False}]})
    assert client.get("/yazilim-guncellemeleri", headers=yetkili_header).json()["uygulama_kapali"] is True
    assert client.post("/yazilim-guncellemeleri/uygula", headers=yetkili_header).status_code == 403
    assert client.post("/yazilim-guncellemeleri/geri-al", headers=yetkili_header).status_code in (400, 403)


def test_yalniz_pip_guncellemesi_yeniden_baslatmadan_uygulanir(client, yetkili_header, monkeypatch, tmp_path):
    """2026-11-06 sahada: açıkların hepsi pip'teydi. pip PTS çalışırken kullanılmaz: dış görev
    ve yeniden başlatma olmadan bu süreçten uygulanır."""
    import time
    from backend import yazilim_guncelleme as yg
    monkeypatch.setenv("PTS_GUNCELLEME_KLASORU", str(tmp_path / "yg"))
    monkeypatch.delenv("PTS_GUNCELLEME_UYGULAMA_KAPALI", raising=False)
    yg.json_yaz("tarama.json", {"paketler": [{"ad": "pip", "surum": "25.0.1", "aciklar": [{"id": "CVE-P"}],
                                             "onerilen": "26.2", "tutulan": False}]})
    betik = []
    monkeypatch.setattr(pts_main, "_guncelleme_betigini_baslat", lambda islem: betik.append(islem) or (True, ""))

    def sahte_uygula():
        yg.json_yaz("durum.json", {"islem": "uygula", "baslangic": "2026-11-06T13:00:00", "basarili": True,
                                   "mesaj": "1 kütüphane güncellendi; PTS yeniden başlatılıp izlenecek"})
        return {"basarili": True}
    monkeypatch.setattr(yg, "uygula", sahte_uygula)
    r = client.post("/yazilim-guncellemeleri/uygula", headers=yetkili_header).json()
    assert r["basladi"] is True and "yeniden başlatılmayacak" in r["aciklama"] and betik == []
    for _ in range(50):
        if (yg.json_oku("durum.json") or {}).get("izleme_bitti"):
            break
        time.sleep(0.05)
    d = yg.json_oku("durum.json")
    assert d["izleme_bitti"] and "gerekmedi" in d["izleme"]
    # 2026-11-06 saha hatası: başarılı pip güncellemesi "Başarısız" görünüyordu.
    assert d["basarili"] is True and d["mesaj"] == "1 kütüphane güncellendi"


def test_kapanan_akislar_sunucuda_hayalet_kalmaz(client, yetkili_header):
    """2026-11-09 saha hatası: starlette 1.x + uvicorn 0.30.6 + BaseHTTPMiddleware ile
    tarayıcı sekmesi kapanınca canlı görüntü (MJPEG) ve SSE akışları sunucuda dönmeye
    devam ediyordu; günler içinde yüzlercesi birikip sayfaları ~30 sn'ye, plaka okumayı
    yavaşlattı. Gerçek bir uvicorn sunucusunda bağlantı aniden kapatılır; akışlar
    birkaç saniye içinde durmalı."""
    import socket
    import threading
    import time
    import uvicorn

    okuma = {"n": 0}

    class SahtePipeline:
        calisiyor = True
        def __init__(self):
            self.i = 0
        def son_goruntu_al(self):
            okuma["n"] += 1
            self.i += 1
            return b"kare" * 100 + self.i.to_bytes(8, "big")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    sunucu = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off"))
    threading.Thread(target=sunucu.run, daemon=True).start()
    for _ in range(100):
        if sunucu.started:
            break
        time.sleep(0.05)
    kamera = {"id": "hayalet-kam", "ad": "Hayalet", "rtsp_url": "rtsp://10.0.0.1/s", "yon": "giris", "aktif": False}
    eski_oku = pts_main._kameralari_oku
    pts_main._kameralari_oku = lambda: [kamera]
    pts_main._aktif_pipelineler["hayalet-kam"] = SahtePipeline()
    sse_once = len(pts_main._sse_istemcileri)
    try:
        def ac_kapat(yol):
            b = socket.create_connection(("127.0.0.1", port))
            b.sendall(f"GET {yol} HTTP/1.1\r\nHost: x\r\nAuthorization: {yetkili_header['Authorization']}\r\n\r\n".encode())
            b.recv(1024)
            b.close()
        for _ in range(3):
            ac_kapat("/kameralar/hayalet-kam/akis")
            ac_kapat("/olaylar/sse")
        time.sleep(4)
        n = okuma["n"]
        time.sleep(1)
        assert okuma["n"] == n, "kapanmış canlı görüntü akışı hâlâ kare okuyor"
        assert len(pts_main._sse_istemcileri) == sse_once, "kapanmış SSE bağlantısı listede kaldı"
        from backend import performans as pf
        assert pf.SAYACLAR.akislar() == {"mjpeg": 0, "sse": 0}, "performans bekçisinin akış sayacı sıfıra dönmedi"
    finally:
        pts_main._kameralari_oku = eski_oku
        pts_main._aktif_pipelineler.pop("hayalet-kam", None)
        sunucu.should_exit = True


def test_sabitlenmis_paket_acigi_alarm_uretmez(client, yetkili_header, monkeypatch, tmp_path):
    from backend import yazilim_guncelleme as yg
    monkeypatch.setenv("PTS_GUNCELLEME_KLASORU", str(tmp_path / "yg"))
    sonuc = {"zaman": "z", "acik_paket": 1, "tutulan_acik_paket": 1, "acik_sayisi": 1, "hata": 0, "paketler": [
        {"ad": "starlette", "surum": "0.38.6", "onerilen": "1.3.1", "tutulan": True, "aciklar": [{"id": "CVE-S"}]}]}
    monkeypatch.setattr(yg, "tara", lambda: dict(sonuc))
    bildirim = []
    monkeypatch.setattr(pts_main, "_bildirim_tetikle", lambda db, t, v: bildirim.append(t))
    pts_main._yazilim_taramasi_yap()
    assert bildirim == []


def test_performans_bekcisi_olcer_alarm_verir_ve_duzelmeyi_bildirir(client, yetkili_header, monkeypatch):
    """2026-11-09: performans bekçisi. Ara katman istekleri ölçer, akışları süreye katmaz;
    veritabanı üst üste yavaşsa (sahadaki gibi) bildirim, veritabanına bağımlı olmadan,
    önbellekteki hedeflere gider; düzelince 'normale döndü' gönderilir."""
    from backend import performans as pf
    monkeypatch.setattr(pts_main, "_performans_bekcisi", pf.Bekci())
    pf.SAYACLAR.bosalt()
    for _ in range(5):
        client.get("/saglik")
    o = pts_main._performans_bir_olcum(pf.IslemciOlcer())
    assert o["istek_sayisi"] >= 5 and o["veritabani_ms"] < 2000 and o.get("havuz_kapasite")
    assert 0 <= o["havuz_kullanim"] <= 1 and "bellek_mb" in o

    gonderilen = []
    monkeypatch.setattr(pts_main, "_bildirim_gonder_izle", lambda *a: gonderilen.append(a[-1]["mesaj"]))
    monkeypatch.setattr(pts_main, "_performans_bildirim_hedefleri", [(1, "tg", "telegram", "123", "POST")])
    monkeypatch.setattr(pts_main, "_performans_bildirim_hedeflerini_yenile", lambda: None)
    yavas = {"zaman": "z", "veritabani_ms": 30000, "havuz_kullanim": 1.0, "havuz_dolu": 15, "havuz_kapasite": 15}
    monkeypatch.setattr(pts_main, "_performans_ornegi_al", lambda olcer: dict(yavas))
    for _ in range(3):
        pts_main._performans_bir_olcum(None)
    import time
    for _ in range(50):
        if gonderilen:
            break
        time.sleep(0.02)
    assert len(gonderilen) == 1 and gonderilen[0].startswith("PERFORMANS SORUNU") and "havuzu %100" in gonderilen[0]
    d = client.get("/performans", headers=yetkili_header).json()
    assert {s["kod"] for s in d["sorunlar"]} == {"veritabani_ms", "havuz_kullanim"} and d["son"]["veritabani_ms"] == 30000
    monkeypatch.setattr(pts_main, "_performans_ornegi_al", lambda olcer: {"zaman": "z", "veritabani_ms": 30})
    pts_main._performans_bir_olcum(None)
    for _ in range(50):
        if len(gonderilen) == 2:
            break
        time.sleep(0.02)
    assert gonderilen[1].startswith("PERFORMANS NORMALE DÖNDÜ")
    # Merkeze giden özette performans bilgisi var, kişisel veri yok.
    from backend import merkez_istemci
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        ozet = pts_main._merkez_saglik_ozeti(db)
    finally:
        db.close()
    assert "performans" in ozet and merkez_istemci.yasakli_alan_var_mi(ozet) is None


def test_performans_ucu_yalniz_yonetici(client, yetkili_header):
    h = _rol_ile_kullanici_olustur_ve_giris_yap(client, yetkili_header, "perf_operator", "operatör")
    assert client.get("/performans", headers=h).status_code == 403


def test_led_panel_kontrolu_ucu_ve_alarm(client, yetkili_header, monkeypatch, tmp_path):
    """2026-12: LED kartı sabit IP'sini kaybedince (169.254'e düşünce) PTS teşhis eder."""
    from backend import led_panel, led_saglik
    monkeypatch.setattr(led_saglik, "_dosya", lambda: str(tmp_path / "led.json"))
    led_saglik._sifirla_test_icin()
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: {**led_panel.VARSAYILAN_AYARLAR, "led_mod": "simulate"})
    assert client.get("/led/panel-durumu", headers=yetkili_header).json() == {"huidu": False, "paneller": []}
    ayar = {**led_panel.VARSAYILAN_AYARLAR, "led_mod": "huidu",
            "huidu_paneller": [{"ad": "Nizamiye", "host": "172.17.1.224", "port": 6101}]}
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: ayar)
    monkeypatch.setattr(led_saglik, "port_acik", lambda h, p, zaman_asimi=2.0: False)
    monkeypatch.setattr(led_saglik, "ping", lambda h: False)
    monkeypatch.setattr(led_saglik, "arp_mac", lambda h: None)
    monkeypatch.setattr(led_saglik, "kart_ara", lambda hedefler: [])     # ağa yayın yapılmasın
    r = client.post("/led/panel-durumu/kontrol", headers=yetkili_header).json()
    p = r["paneller"][0]
    assert p["ad"] == "Nizamiye" and p["son_teshis"]["durum"] == "adres_yok" and "169.254" in p["son_teshis"]["mesaj"]
    assert "aramaya da yanıt vermedi" in p["son_teshis"]["mesaj"] and p["kart_ayari_okunamadi"]
    # Alarm + bildirim (led_saglik.BILDIRIM açılışta bu işleve bağlanır).
    assert led_saglik.BILDIRIM is pts_main._led_panel_bildirimi
    gonderilen = []
    monkeypatch.setattr(pts_main, "_bildirim_tetikle", lambda db, t, v: gonderilen.append((t, v["mesaj"])))
    pts_main._led_panel_bildirimi("sorun", "Nizamiye", "Nizamiye LED paneline yazılamıyor. Kart adresinde yok")
    pts_main._led_panel_bildirimi("duzeldi", "Nizamiye", "Nizamiye LED paneline yeniden yazılabiliyor")
    assert [t for t, _ in gonderilen] == ["led_panel", "led_panel"] and gonderilen[1][1].startswith("LED PANEL DÜZELDİ")
    from backend import models as M
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        # "Düzeldi" o panelin açık alarmını kapatır (Kapı Modu'ndaki uyarı kendiliğinden kalkar).
        alarm = db.query(M.Alarm).filter(M.Alarm.alarm_tipi == "led_panel").one()
        assert alarm.okundu is True and alarm.plaka_no == "-"
    finally:
        db.close()
    pts_main._led_panel_bildirimi("sorun", "Lojman", "Lojman LED paneline yazılamıyor. IP çakışması")
    pts_main._led_panel_bildirimi("duzeldi", "Nizamiye", "Nizamiye LED paneline yeniden yazılabiliyor")
    acik = client.get("/alarmlar?sadece_acik=true&alarm_tipi=led_panel", headers=yetkili_header).json()
    assert [a["mesaj"][:24] for a in acik] == ["LED PANEL: Lojman LED pa"]   # başka panelin düzelmesi kapatmaz
    # Kartın ağ ayarı bozuk (panel çalışıyor): ayrı "led_ayar" alarmı; düzelince yalnız o kapanır.
    pts_main._led_panel_bildirimi("ayar_sorun", "Lojman", "Lojman LED kartının ağ ayarı bozuk: ağ maskesi geçersiz")
    acik = client.get("/alarmlar?sadece_acik=true&alarm_tipi=led_ayar", headers=yetkili_header).json()
    assert [a["mesaj"][:30] for a in acik] == ["LED KART AYARI: Lojman LED kar"]
    pts_main._led_panel_bildirimi("ayar_duzeldi", "Lojman", "Lojman LED kartının ağ ayarı düzeldi")
    assert client.get("/alarmlar?sadece_acik=true&alarm_tipi=led_ayar", headers=yetkili_header).json() == []
    assert len(client.get("/alarmlar?sadece_acik=true&alarm_tipi=led_panel", headers=yetkili_header).json()) == 1
    assert gonderilen[-1] == ("led_panel", "LED KART AYARI DÜZELDİ: Lojman LED kartının ağ ayarı düzeldi")
    led_saglik._sifirla_test_icin()


def test_led_ag_ayari_yazma_ucu_ve_otomatik_ayar_yetkisi(client, yetkili_header, operator_header, monkeypatch, tmp_path):
    """2026-12-23: kartın ağ ayarını yazma (HD2018 > Ayarlar) yalnız yönetici; otomatik düzeltme ayarını
    da yalnız yönetici değiştirir."""
    from backend import led_panel, led_saglik
    monkeypatch.setattr(led_saglik, "_dosya", lambda: str(tmp_path / "led.json"))
    led_saglik._sifirla_test_icin()
    ayar = {**led_panel.VARSAYILAN_AYARLAR, "led_mod": "huidu",
            "huidu_paneller": [{"ad": "Lojman", "host": "172.17.1.242", "port": 6101}]}
    monkeypatch.setattr(led_panel, "ayarlari_oku", lambda: ayar)
    monkeypatch.setattr(led_panel, "ayarlari_kaydet", lambda a: ayar.update(a))
    monkeypatch.setattr(led_panel, "bekleme_yazisini_goster_arka_planda", lambda: None)
    assert ayar["huidu_ag_otomatik_duzelt"] is False                        # varsayılan kapalı
    # Operatör LED ayarlarını kaydedebilir ama otomatik düzeltmeyi açamaz.
    r = client.put("/led/ayarlar", json={"huidu_mesaj_suresi": 12, "huidu_ag_otomatik_duzelt": False}, headers=operator_header)
    assert r.status_code == 200
    assert client.put("/led/ayarlar", json={"huidu_ag_otomatik_duzelt": True}, headers=operator_header).status_code == 403
    assert client.put("/led/ayarlar", json={"huidu_ag_otomatik_duzelt": True}, headers=yetkili_header).json()[
        "huidu_ag_otomatik_duzelt"] is True
    # Yazma ucu: operatöre kapalı, tanımsız panel 404, yönetici için ag_ayarini_yaz çağrılır.
    yazilan = []
    monkeypatch.setattr(led_saglik, "ag_ayarini_yaz",
                        lambda p, neden: yazilan.append((p["host"], neden)) or {"durum": "basarili", "mesaj": "tamam"})
    govde = {"host": "172.17.1.242", "port": 6101}
    assert client.post("/led/panel-durumu/ag-ayari-yaz", json=govde, headers=operator_header).status_code == 403
    assert client.post("/led/panel-durumu/ag-ayari-yaz", json={"host": "1.2.3.4", "port": 6101},
                       headers=yetkili_header).status_code == 404
    r = client.post("/led/panel-durumu/ag-ayari-yaz", json=govde, headers=yetkili_header).json()
    assert r["sonuc"]["durum"] == "basarili" and yazilan == [("172.17.1.242", "elle")]
    led_saglik._sifirla_test_icin()
