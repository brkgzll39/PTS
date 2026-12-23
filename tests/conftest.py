"""Tüm testler için ortak ayarlar.

ÖNEMLİ: main.py import edildiği anda (modül seviyesinde) veritabanı motorunu
kurar, dizinleri oluşturur ve log dosyasını açar. Bu yüzden test veritabanı
gibi ortam değişkenlerinin, `backend.main` (veya `backend.database`) herhangi
bir test dosyası tarafından import edilmeden ÖNCE ayarlanmış olması gerekir.
conftest.py, pytest tarafından test modülleri toplanmadan/import edilmeden
önce yüklendiği için bu ayarı burada, modül seviyesinde (fixture içinde değil)
yapıyoruz.
"""
import os
import tempfile

# HERMETİK ORTAM (2026-10-05): testler HİÇBİR ZAMAN gerçek kurulumun ayarlarını
# (ortam değişkenleri ya da proje kökündeki .env) kullanmamalı. Özellikle:
# - PTS_KAMERA_ANAHTARI .env'de doluysa /kayitlar/otomatik'e giden TÜM test
#   istekleri 401 alırdı (kullanıcının ilk tam koşusunda ~35 test böyle düştü);
# - PTS_DATABASE_URL gerçek bir SQL Server'ı gösteriyorsa testler ÜRETİM
#   veritabanına yazardı (önceden `setdefault` kullanıldığı için gerçek değer
#   kazanırdı).
# Bu yüzden önce TÜM PTS_* değişkenleri temizlenir, .env yüklemesi kapatılır ve
# test değerleri DOĞRUDAN atanır (setdefault DEĞİL).
for _anahtar in [k for k in os.environ if k.startswith("PTS_")]:
    del os.environ[_anahtar]
os.environ["PTS_ENV_DOSYASINI_ATLA"] = "1"

_TEST_DB_DIZINI = tempfile.mkdtemp(prefix="pts-test-db-")
os.environ["PTS_DATABASE_URL"] = f"sqlite:///{os.path.join(_TEST_DB_DIZINI, 'test_pts.db')}"
os.environ["PTS_LICENSE_SECRET"] = "test-suiti-icin-sabit-lisans-secret"
os.environ["PTS_AUTH_SECRET"] = "test-suiti-icin-sabit-auth-secret-0123456789"
# Gerçek bir kurulumun license.json/cameras.json/sistem_ayarlari.json dosyalarının
# testler tarafından ezilmemesi için bunları da geçici dizine yönlendiriyoruz.
os.environ["PTS_LICENSE_FILE"] = os.path.join(_TEST_DB_DIZINI, "license.json")
os.environ["PTS_CAMERAS_FILE"] = os.path.join(_TEST_DB_DIZINI, "cameras.json")
os.environ["PTS_SISTEM_AYARLARI_FILE"] = os.path.join(_TEST_DB_DIZINI, "sistem_ayarlari.json")
# Kamera parolası şifreleme anahtarı (2026-11-06, backend/gizli.py).
os.environ["PTS_GIZLI_ANAHTAR_DOSYASI"] = os.path.join(_TEST_DB_DIZINI, "gizli_anahtar.key")
# LED ayarları (backend/config.json) da: önceden testler canlı kurulumun LED
# modunu "simulate"e çeviriyordu ve araç kaydı testleri, config.json hangi
# paneli gösteriyorsa (ör. kapıdaki gerçek panel) ona mesaj gönderiyordu.
os.environ["PTS_LED_CONFIG_FILE"] = os.path.join(_TEST_DB_DIZINI, "led_config.json")
# Otomatik yedek klasörü de: uygulama açılışındaki günlük yedek görevi (TestClient
# her açılışta tetikler) gerçek kurulumun yedekler/ klasörüne test yedeği yazıyordu.
os.environ["PTS_YEDEK_KLASORU"] = os.path.join(_TEST_DB_DIZINI, "yedekler")
# Marka (2026-10-23): olmayan bir dosya -> TPAO varsayılanları; derlenmiş müşteri
# paketindeki kurumsuz marka.json testlerin beklentisini değiştirmesin.
os.environ["PTS_MARKA_FILE"] = os.path.join(_TEST_DB_DIZINI, "marka.json")
# LED kart ayarı bekçisi (2026-12) kapalı: bir test Huidu modunu açtığında arka plandaki
# iş parçacığı gerçek ağa kart araması (UDP yayını) yapmasın.
os.environ["PTS_LED_AYAR_KONTROL_SN"] = "0"


def pytest_collection_modifyitems(config, items):
    """Kamera okuyucu testlerini (gerçek thread/video/zamanlama kullanırlar)
    test_api.py'den ÖNCE çalıştırır.

    Tam koşuda bu testler, test_api.py'nin başlattığı uygulama (kamera
    pipeline'ları, arka plan döngüleri, model yüklemesi) CPU'yu/GIL'i
    kullanırken çalışıyor ve hazırlık adımları 200-300 sn sürüp zaman
    aşımına düşüyordu; tek başına 13 sn'de geçiyorlardı (2026-10-05).
    Temiz bir süreçte çalışmaları bu yarışı ortadan kaldırır. Sıralama kararlıdır:
    diğer testlerin göreli sırası değişmez."""
    items.sort(key=lambda item: 0 if item.path.name == "test_camera_reader.py" else 1)
