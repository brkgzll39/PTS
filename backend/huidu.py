"""
Huidu HD-E62 LED kontrol kartı -- ağ protokolü
----------------------------------------------
Kartın kendi metin komutu yok: PC metni 128x16 piksel, 1 bit/piksel bir
bitmap olarak çizip gönderir. Protokol, sahadaki NİZAMİYE kartı
(172.17.1.224) ile eski Pts.exe arasındaki trafiğin pktmon yakalamasından
(2026-10-10) çözüldü; bilinmeyen başlık alanları yakalamadaki değerlerle
birebir gönderilir.

Bir bölgenin güncellenmesi = kartın TCP 6101 portuna tek bağlantı, 3 komut:
    0x18  başla / bölge seç
    0x19  bitmap (128x16, 256 bayt, satır başına 16 bayt, MSB solda, 1 = yanık)
    0x1A  bitir / uygula
Kart her komutu 31 baytlık bir onayla yanıtlar; onay gelmeden sonraki komut
gönderilmez.

Çerçeve (PC -> kart):
    0   2  "HT"
    2   2  0x001B (sabit)
    4   2  toplam çerçeve uzunluğu (big-endian)
    6   1  komut
    7  19  0x00
    26  1  sıra no (her çerçevede +1)
    27  1  komuta bağlı sabit (0x18 -> 2F, 0x19 -> 05, 0x1A -> 03)
    28  2  milisaniye sayacı (big-endian, taşar)
    30  .. komut gövdesi
    -3  2  checksum = baştan buraya kadar tüm baytların toplamı & 0xFFFF (big-endian)
    -1  1  0xAA

Onay (kart -> PC, 31 bayt):
    "HR" + cihaz kimliği (16) + 0x001C + komut + 0x00 x 6 + sıra no + checksum + 0xAA
"""
import logging
import os
import re
import socket
import threading
import time
import uuid
from datetime import datetime
from typing import Optional, Sequence

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("pts.led.huidu")

VARSAYILAN_PORT = 6101
GENISLIK = 128
YUKSEKLIK = 16
BITMAP_BOYUTU = GENISLIK * YUKSEKLIK // 8  # 256
# Bitmap her zaman 128 px gönderilir ama panel daha dar olabilir: NİZAMİYE paneli
# 64x32 (fotoğraf, 2026-10-12) ve yalnızca soldaki 64 sütunu gösteriyor; bölge 0
# üst, bölge 1 alt yarı. Pts.exe de yazıyı 64 px'in ortasına çiziyordu (x=13..50).
VARSAYILAN_GORUNUR_GENISLIK = 64

KOMUT_BASLA = 0x18
KOMUT_BITMAP = 0x19
KOMUT_BITIR = 0x1A

ONAY_BOYUTU = 31
_BASLIK_BOYUTU = 30

# Anlamı çözülmemiş, yakalamada sabit görülen değerler.
_KOMUT_ALT_KODU = {KOMUT_BASLA: 0x2F, KOMUT_BITMAP: 0x05, KOMUT_BITIR: 0x03}
_BITMAP_BOLGE_KODU = {0: 0x1E, 1: 0x19}
BOLGELER = tuple(sorted(_BITMAP_BOLGE_KODU))

FONT_YOLU = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "DejaVuSans-Bold.ttf")


class HuiduHatasi(Exception):
    """Kart bağlantısı, zaman aşımı ya da geçersiz onay."""


# ------------------------------------------------------------------
# Çerçeve oluşturma / doğrulama
# ------------------------------------------------------------------

def checksum(veri: bytes) -> int:
    return sum(veri) & 0xFFFF


def cerceve(komut: int, sira: int, sayac: int, govde: bytes = b"") -> bytes:
    uzunluk = _BASLIK_BOYUTU + len(govde) + 3
    ham = (
        b"HT\x00\x1b"
        + uzunluk.to_bytes(2, "big")
        + bytes([komut])
        + bytes(19)
        + bytes([sira & 0xFF, _KOMUT_ALT_KODU[komut]])
        + (sayac & 0xFFFF).to_bytes(2, "big")
        + govde
    )
    return ham + checksum(ham).to_bytes(2, "big") + b"\xaa"


def basla_govdesi(bolge: int) -> bytes:
    _bolge_dogrula(bolge)
    return b"\x00\x01\x00\x07" + bolge.to_bytes(2, "big") + bytes(4) + b"\x01\x15" + bytes(32)


def bitmap_govdesi(bolge: int, bitmap: bytes) -> bytes:
    _bolge_dogrula(bolge)
    if len(bitmap) != BITMAP_BOYUTU:
        raise ValueError(f"bitmap {BITMAP_BOYUTU} bayt olmalı, {len(bitmap)} bayt verildi")
    return (
        b"\x00\x00\x48\x56\x00\x15"
        + bytes(6)
        + bytes([_BITMAP_BOLGE_KODU[bolge]])
        + bytes(5)
        + b"\x01\x00\x00\x01\x15"
        + bitmap
    )


def onay_dogrula(onay: bytes, komut: int, sira: int) -> None:
    """Kartın onayı beklenen komut/sıra no için geçerli değilse HuiduHatasi."""
    if len(onay) != ONAY_BOYUTU or onay[:2] != b"HR" or onay[-1] != 0xAA:
        raise HuiduHatasi(f"geçersiz onay çerçevesi: {onay.hex()}")
    if checksum(onay[:-3]) != int.from_bytes(onay[-3:-1], "big"):
        raise HuiduHatasi(f"onay checksum hatalı: {onay.hex()}")
    if onay[18:20] != b"\x00\x1c" or onay[20] != komut or onay[27] != (sira & 0xFF):
        raise HuiduHatasi(
            f"beklenmeyen onay (komut=0x{komut:02X}, sıra=0x{sira & 0xFF:02X}): {onay.hex()}"
        )
    if any(onay[21:27]):
        # Yakalamada bu alan hep sıfırdı; sıfır dışı değer büyük olasılıkla hata kodu.
        raise HuiduHatasi(
            f"kart hata kodu döndü (komut=0x{komut:02X}, sıra=0x{sira & 0xFF:02X}): "
            f"{onay[21:27].hex()} -- onay: {onay.hex()}"
        )


def _bolge_dogrula(bolge: int) -> None:
    if bolge not in _BITMAP_BOLGE_KODU:
        raise ValueError(f"desteklenmeyen bölge: {bolge} (desteklenen: {BOLGELER})")


# ------------------------------------------------------------------
# Metin -> bitmap
# ------------------------------------------------------------------

_font_onbellegi: dict = {}


def _font(boyut: int) -> ImageFont.FreeTypeFont:
    if boyut not in _font_onbellegi:
        _font_onbellegi[boyut] = ImageFont.truetype(FONT_YOLU, boyut)
    return _font_onbellegi[boyut]


def _buyuk_harf_yuksekligi(font: ImageFont.FreeTypeFont) -> int:
    return -font.getbbox("H", anchor="ls")[1]


def _font_sec(
    metin: str, alan_yuksekligi: int, en_buyuk: int, en_kucuk: int, genislik: int
) -> Optional[ImageFont.FreeTypeFont]:
    """Metnin genişliğe, büyük harf yüksekliğinin alana (1 px pay ile) sığdığı en büyük font."""
    for boyut in range(en_buyuk, en_kucuk - 1, -1):
        font = _font(boyut)
        if _buyuk_harf_yuksekligi(font) <= alan_yuksekligi - 2 and font.getlength(metin) <= genislik:
            return font
    return None


def _ikiye_bol(metin: str) -> list:
    """Metni kelime sınırından, uzun satır en kısa olacak şekilde ikiye böler."""
    kelimeler = metin.split()
    if len(kelimeler) < 2:
        return [metin]
    en_iyi = min(
        range(1, len(kelimeler)),
        key=lambda i: max(len(" ".join(kelimeler[:i])), len(" ".join(kelimeler[i:]))),
    )
    return [" ".join(kelimeler[:en_iyi]), " ".join(kelimeler[en_iyi:])]


def _satir_ciz(
    ciz: ImageDraw.ImageDraw, metin: str, alan_ust: int, alan_yuksekligi: int, en_buyuk: int, genislik: int
) -> None:
    font = _font_sec(metin, alan_yuksekligi, en_buyuk, en_kucuk=6, genislik=genislik)
    if font is None:
        font = _font(6)
        logger.warning("LED metni panele sığmıyor, kırpılacak: %r", metin)
    taban = alan_ust + (alan_yuksekligi + _buyuk_harf_yuksekligi(font)) // 2
    ciz.text((genislik // 2, taban), metin, font=font, fill=1, anchor="ms")


def _genislik_dogrula(genislik: int) -> int:
    genislik = int(genislik)
    if not 8 <= genislik <= GENISLIK:
        raise ValueError(f"görünür genişlik 8-{GENISLIK} px olmalı, {genislik} verildi")
    return genislik


# Türk plakası ("34 MRU 013"): panelde ASLA iki satıra bölünmez.
_PLAKA_DESENI = re.compile(r"^\d{2} ?[A-ZÇĞİÖŞÜ]{1,3} ?\d{2,4}$")


def _sigan_boyut(metin: str, alan_yuksekligi: int, en_buyuk: int, genislik: int) -> int:
    font = _font_sec(metin, alan_yuksekligi, en_buyuk, en_kucuk=6, genislik=genislik)
    return font.size if font is not None else 0


def satirlari_duzenle(satirlar: Sequence[str], genislik: int = VARSAYILAN_GORUNUR_GENISLIK) -> list:
    """Boşları atar; tek satırı yalnızca ikiye bölününce DAHA BÜYÜK yazılabiliyorsa böler.

    2026-10-14 (saha: 64 px'lik panelde "34 MRU 013" -> "34 MRU" / "013"):
    eskiden tek satır 10 pt'ye sığmayınca hep bölünüyordu; oysa bölünen
    satırlar 8'er px'e düştüğü için daha da küçük çiziliyordu. Plaka 9 pt'de
    tek satıra sığıyor ve harf yüksekliği PERSONEL yazısıyla aynı (7 px).
    Plakalar hiç bölünmez."""
    genislik = _genislik_dogrula(genislik)
    temiz = [s.strip() for s in satirlar if s and s.strip()][:2]
    if len(temiz) != 1 or _PLAKA_DESENI.match(temiz[0].upper()):
        return temiz
    tek = _sigan_boyut(temiz[0], YUKSEKLIK, 20, genislik)
    if tek >= 10:
        return temiz
    parcalar = _ikiye_bol(temiz[0])
    if len(parcalar) < 2:
        return temiz
    iki = min(_sigan_boyut(p, YUKSEKLIK // 2, 10, genislik) for p in parcalar)
    return parcalar if iki > tek or tek == 0 else temiz


def metin_bitmap(satirlar: Sequence[str], genislik: int = VARSAYILAN_GORUNUR_GENISLIK) -> bytes:
    """En fazla 2 satırı 128x16 bitmap'in soldaki `genislik` sütununa çizer:
    1 satır tam yükseklikte, 2 satır 8'er px."""
    img = Image.new("1", (GENISLIK, YUKSEKLIK), 0)
    ciz = ImageDraw.Draw(img)
    ciz.fontmode = "1"
    duzen = satirlari_duzenle(satirlar, genislik)
    if len(duzen) == 1:
        _satir_ciz(ciz, duzen[0], 0, YUKSEKLIK, en_buyuk=20, genislik=genislik)
    elif len(duzen) == 2:
        _satir_ciz(ciz, duzen[0], 0, YUKSEKLIK // 2, en_buyuk=10, genislik=genislik)
        _satir_ciz(ciz, duzen[1], YUKSEKLIK // 2, YUKSEKLIK // 2, en_buyuk=10, genislik=genislik)
    return img.tobytes()


# ------------------------------------------------------------------
# Gönderim
# ------------------------------------------------------------------

_sira_kilidi = threading.Lock()
_sira = 0
# Aynı karta iki gönderim iç içe geçmesin (kayıt bildirimi + /led/test gibi).
# Kart başına ayrı kilit: ulaşılamayan bir panel (zaman aşımı) diğerini bekletmesin.
_gonderim_kilitleri: dict = {}
_kilitler_kilidi = threading.Lock()


def _gonderim_kilidi(host: str, port: int) -> threading.Lock:
    with _kilitler_kilidi:
        return _gonderim_kilitleri.setdefault((host, int(port)), threading.Lock())


def _siradaki() -> int:
    global _sira
    with _sira_kilidi:
        _sira = (_sira + 1) & 0xFF
        return _sira


def _sayac() -> int:
    return int(time.monotonic() * 1000) & 0xFFFF


def _tam_oku(s: socket.socket, boyut: int) -> bytes:
    veri = b""
    while len(veri) < boyut:
        parca = s.recv(boyut - len(veri))
        if not parca:
            raise HuiduHatasi(f"kart bağlantıyı kapattı ({len(veri)}/{boyut} bayt onay alındı)")
        veri += parca
    return veri


# ------------------------------------------------------------------
# Kart arama ve ağ ayarını okuma (2026-12, HD2018 kaydından çözüldü)
# ------------------------------------------------------------------
# Nizamiye PC'sindeki (172.17.1.239) HD2018'in pktmon kaydı: HD2018 5 sn'de bir UDP
# 5101'den yayın:6101'e 40 baytlık bir HT çerçevesi (komut 0x1B) gönderiyor; her kart
# kendi UDP 6101'inden 574 baytlık bir HR yanıtı veriyor. Yanıtta (ofsetler bayt):
#     2..18   cihaz kimliği (HD2018'deki "Kart IDsi" GUID'inin bayt dizilişi)
#     56..60  IP, 60..64 ağ maskesi, 64..68 ağ geçidi (dördü de little-endian)
#     68..74  MAC
#     96..    kart adı (UTF-16LE, ör. "E62_1669371357 NİZAMİYE")
# İstek HD2018'in gönderdiği baytların aynısıdır (sabit; bilinmeyen alanlar kayıttaki gibi).
# Ayarı yazan komut aşağıda (ag_ayari_yaz).
ARAMA_ISTEGI = bytes.fromhex("4854001b00281b" + "00" * 19 + "01000aff2fff89ff06470e0515aa")
KOMUT_ARA = 0x1B
ARAMA_KAYNAK_PORTU = 5101          # HD2018'in kullandığı; doluysa rastgele port
_ARAMA_YANIT_GOVDESI = 543         # 574 baytlık yanıt (ağ ayarlı olan)
_arama_kilidi = threading.Lock()


def kimlik_guid(kimlik_hex: Optional[str]) -> Optional[str]:
    """Onaydaki 16 baytlık kimliği HD2018'in gösterdiği biçime çevirir (7C60FFA7-A066-...)."""
    try:
        return str(uuid.UUID(bytes_le=bytes.fromhex(kimlik_hex))).upper()
    except (TypeError, ValueError):
        return None


def _ip_le(b: bytes) -> str:
    return ".".join(str(x) for x in reversed(b))


def arama_yanitini_coz(veri: bytes) -> Optional[dict]:
    """Kartın arama yanıtını çözer; ağ ayarlı yanıt değilse None."""
    if (len(veri) != 31 + _ARAMA_YANIT_GOVDESI or veri[:2] != b"HR" or veri[-1] != 0xAA
            or veri[18:20] != b"\x00\x1c" or veri[20] != KOMUT_ARA
            or int.from_bytes(veri[21:24], "big") != _ARAMA_YANIT_GOVDESI
            or checksum(veri[:-3]) != int.from_bytes(veri[-3:-1], "big")):
        return None
    ad = veri[96:192].decode("utf-16-le", errors="replace").split("\x00")[0].strip()
    return {
        "kimlik": veri[2:18].hex().upper(),
        "ip": _ip_le(veri[56:60]),
        "maske": _ip_le(veri[60:64]),
        "ag_gecidi": _ip_le(veri[64:68]),
        "mac": ":".join(f"{x:02x}" for x in veri[68:74]),
        "ad": ad,
    }


def kart_ara(hedefler: Sequence[str] = ("255.255.255.255",), port: int = VARSAYILAN_PORT,
             sure: float = 1.5, kaynak_port: int = ARAMA_KAYNAK_PORTU) -> list:
    """HD2018 gibi kart araması yapar; yanıt veren kartların ağ ayarlarını döner.

    hedefler: yayın ve/veya kartların IP'leri. Yalnız okuma isteğidir (HD2018 bunu
    zaten 5 sn'de bir yayınlıyor). Aynı anda tek arama yapılır (kaynak portu ortak)."""
    with _arama_kilidi:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            try:
                s.bind(("", kaynak_port))
            except OSError:
                s.bind(("", 0))     # ör. HD2018 aynı bilgisayarda açık
            for hedef in dict.fromkeys(hedefler):
                try:
                    s.sendto(ARAMA_ISTEGI, (hedef, port))
                except OSError as e:
                    logger.debug("Huidu arama gönderilemedi (%s): %s", hedef, e)
            bulunan = {}
            bitis = time.monotonic() + sure
            while True:
                kalan = bitis - time.monotonic()
                if kalan <= 0:
                    break
                s.settimeout(kalan)
                try:
                    veri, (yanit_ip, _) = s.recvfrom(2048)
                except socket.timeout:
                    break
                except ConnectionResetError:
                    continue        # Windows: önceki tekil gönderime "port kapalı" (ICMP) yanıtı
                except OSError:
                    break
                kart = arama_yanitini_coz(veri)
                if kart:
                    kart["yanit_ip"] = yanit_ip
                    onceki = bulunan.get(kart["kimlik"])
                    # Aynı kart birden çok yoldan yanıt verirse kendi IP'sinden geleni tut.
                    if onceki is None or onceki["yanit_ip"] != onceki["ip"]:
                        bulunan[kart["kimlik"]] = kart
            return list(bulunan.values())
        finally:
            s.close()


# ------------------------------------------------------------------
# Kartın ağ ayarını yazma (2026-12-23, HD2018 "Ayarlar" kaydından çözüldü)
# ------------------------------------------------------------------
# HD2018 Lojman kartına aynı IP/maske/ağ geçidini yeniden yazarken TCP 6101'den tek bir
# 141 baytlık çerçeve gönderdi; kart standart 31 baytlık onayla (komut 0x10, sıra 2)
# yanıt verdi. Ekran çerçevelerinden farkı: başlıkta 00 1F ve 19 sıfırın ilk 16'sı
# kartın kimliği (çerçeve yalnız o karta gider). Gövde (çerçevede ofset):
#     36..40 IP, 40..44 maske, 44..48 ağ geçidi (BIG-endian; aramada little-endian)
#     48..54 MAC
#     74..93 "YYYY/MM/DD HH:MM:SS" (HD2018'in saati), ardından ",,hd2018,<GUID>"
# Diğer baytların anlamı bilinmiyor: HD2018'in gönderdiği gibi aynen kalır (iki kartın
# arama yanıtında bu alanlar da aynıydı). Yazı kısmı da aynı uzunlukta kalsın diye
# HD2018'in metni değiştirilmez; yalnız saat güncellenir.
KOMUT_AG_AYARI = 0x10
_AG_AYARI_SABLONU = bytes.fromhex(
    "4854001f008d10a4fff27c146e2ba79b3427e02283964100000002003900511a"
    "00000002ac1101f2ffffff00ac11010160002201400000000100110001010000"
    "001100400011ffffffff323032362f31322f32332031363a34333a30362c2c68"
    "64323031382c43353638304331432d313841342d343334412d383133312d3644"
    "3932423244313746384421faaa")
_AG_AYARI_SIRA = _AG_AYARI_SABLONU[26]
_SAAT_BICIMI = "%Y/%m/%d %H:%M:%S"


def _ip_bayt(ip: str) -> bytes:
    parcalar = (ip or "").split(".")
    if len(parcalar) != 4 or not all(p.isdigit() and int(p) < 256 for p in parcalar):
        raise ValueError(f"geçersiz IPv4 adresi: {ip!r}")
    return bytes(int(p) for p in parcalar)


def ag_ayari_cercevesi(kimlik_hex: str, ip: str, maske: str, ag_gecidi: str, mac: str,
                       zaman: Optional[datetime] = None) -> bytes:
    """Kartın ağ ayarını yazan çerçeve (HD2018'in "Ayarlar" çerçevesinin aynısı, alanlar değişik)."""
    kimlik = bytes.fromhex(kimlik_hex or "")
    if len(kimlik) != 16:
        raise ValueError("kart kimliği 16 bayt olmalı")
    mac_bayt = bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", mac or ""))
    if len(mac_bayt) != 6:
        raise ValueError(f"geçersiz MAC: {mac!r}")
    b = bytearray(_AG_AYARI_SABLONU)
    b[7:23] = kimlik
    b[36:40], b[40:44], b[44:48] = _ip_bayt(ip), _ip_bayt(maske), _ip_bayt(ag_gecidi)
    b[48:54] = mac_bayt
    b[74:93] = (zaman or datetime.now()).strftime(_SAAT_BICIMI).encode("ascii")
    b[-3:-1] = checksum(bytes(b[:-3])).to_bytes(2, "big")
    return bytes(b)


def ag_ayari_yaz(host: str, kimlik_hex: str, ip: str, maske: str, ag_gecidi: str, mac: str,
                 port: int = VARSAYILAN_PORT, zaman_asimi: float = 5.0) -> None:
    """Kartın IP/maske/ağ geçidini yazar (HD2018 > Ayarlar gibi). Kart onaylamazsa HuiduHatasi.

    host: kartın ŞU ANKİ adresi (ayar bozuksa yeni IP'den farklı olabilir)."""
    cer = ag_ayari_cercevesi(kimlik_hex, ip, maske, ag_gecidi, mac)
    try:
        with _gonderim_kilidi(host, port):      # PTS'nin ekran yazımıyla karışmasın
            with socket.create_connection((host, port), timeout=zaman_asimi) as s:
                s.sendall(cer)
                onay = _tam_oku(s, ONAY_BOYUTU)
    except HuiduHatasi:
        raise
    except OSError as e:
        raise HuiduHatasi(f"{host}:{port} ağ ayarı yazılamadı: {e}") from e
    onay_dogrula(onay, KOMUT_AG_AYARI, _AG_AYARI_SIRA)
    if onaydaki_kimlik(onay) != kimlik_hex.upper():
        raise HuiduHatasi(f"{host}:{port} adresinde başka bir kart yanıt verdi ({onaydaki_kimlik(onay)})")


def onaydaki_kimlik(onay: bytes) -> str:
    """Onaydaki 16 baytlık cihaz kimliği (hex). 2026-12: LED panel kontrolü kartı bununla tanır
    (IP'si değişse ya da adresine başka bir cihaz gelse bile)."""
    return onay[2:18].hex().upper()


def bolge_gonder(host: str, port: int, bolge: int, bitmap: bytes, zaman_asimi: float = 3.0) -> str:
    """Bölgeyi yazar; kartın cihaz kimliğini (hex) döner."""
    adimlar = [
        (KOMUT_BASLA, basla_govdesi(bolge)),
        (KOMUT_BITMAP, bitmap_govdesi(bolge, bitmap)),
        (KOMUT_BITIR, b""),
    ]
    # Bir bölgenin 3 çerçevesi AYNI sayaç değerini taşımalı (yakalamada bölge 0
    # için hep F6B8, bölge 1 için hep F82F). Her çerçevede yeni sayaç alınınca
    # kart 0x18'i kabul edip 0x19/0x1A'yı 05 ile reddediyordu (2026-10-12 saha).
    sayac = _sayac()
    kimlik = ""
    try:
        with socket.create_connection((host, port), timeout=zaman_asimi) as s:
            for komut, govde in adimlar:
                sira = _siradaki()
                s.sendall(cerceve(komut, sira, sayac, govde))
                onay = _tam_oku(s, ONAY_BOYUTU)
                onay_dogrula(onay, komut, sira)
                kimlik = kimlik or onaydaki_kimlik(onay)
        return kimlik
    except HuiduHatasi:
        raise
    except OSError as e:  # socket.timeout dahil
        raise HuiduHatasi(f"{host}:{port} bölge {bolge}: {e}") from e


def gonder(
    host: str,
    port: int = VARSAYILAN_PORT,
    satirlar: Sequence[str] = (),
    iki_bolge: bool = False,
    zaman_asimi: float = 3.0,
    genislik: int = VARSAYILAN_GORUNUR_GENISLIK,
) -> str:
    """Metni panele yazar; kartın cihaz kimliğini döner. Hata durumunda HuiduHatasi fırlatır.

    iki_bolge=False: tüm metin bölge 0'a çizilir, bölge 1 boşaltılır (Pts.exe'nin
    yaptığı). iki_bolge=True: 1. satır bölge 0'a, 2. satır bölge 1'e, her biri
    tam 16 px yükseklikte -- panel 32 px yüksekse (ör. 64x32) bu kullanılmalı.
    genislik: panelin gösterdiği sütun sayısı (yazı bunun ortasına sığdırılır).
    """
    if iki_bolge:
        duzen = satirlari_duzenle(satirlar, genislik)
        bitmapler = {0: metin_bitmap(duzen[:1], genislik), 1: metin_bitmap(duzen[1:2], genislik)}
    else:
        bitmapler = {0: metin_bitmap(satirlar, genislik), 1: bytes(BITMAP_BOYUTU)}
    return _bitmapleri_gonder(host, port, bitmapler, " / ".join(s for s in satirlar if s), zaman_asimi)


# Bekleme ekranı (ör. T.P.A.O. / TRAKYA) iki bölgeli panelde: iki satır 32 px'lik
# ekranın TAMAMINA göre birlikte dikey ortalanır, yanlarda kenar boşluğu kalır.
# İlk saha denemesinde (2026-10-12) bölge başına tam boyutta çizilen yazılar tüm
# ekranı kaplıyordu; kullanıcı daha küçük ve ortalı istedi.
BEKLEME_KENAR_PX = 4      # sağ/sol en az boşluk
BEKLEME_MAKS_HARF_PX = 9  # üst satırın büyük harf yüksekliği en fazla
BEKLEME_ALT_FARK_PT = 2   # alt satır üsttekinden bu kadar pt küçük
BEKLEME_SATIR_ARASI_PX = 3


def bekleme_bitmapleri(ust: str, alt: str = "", genislik: int = VARSAYILAN_GORUNUR_GENISLIK) -> tuple:
    """Bekleme yazısını 128x32 olarak çizip (bölge 0, bölge 1) bitmap'lerine böler."""
    alan = max(8, _genislik_dogrula(genislik) - 2 * BEKLEME_KENAR_PX)
    yukseklik_siniri = BEKLEME_MAKS_HARF_PX + 2  # _font_sec 1'er px pay bırakır
    satirlar = []
    font = _font_sec(ust, yukseklik_siniri, 20, 6, alan) or _font(6)
    satirlar.append((ust, font))
    if alt:
        kucuk = max(6, font.size - BEKLEME_ALT_FARK_PT)
        satirlar.append((alt, _font_sec(alt, yukseklik_siniri, kucuk, 6, alan) or _font(6)))
    harf = [_buyuk_harf_yuksekligi(f) for _, f in satirlar]
    y = (2 * YUKSEKLIK - sum(harf) - BEKLEME_SATIR_ARASI_PX * (len(satirlar) - 1)) // 2
    img = Image.new("1", (GENISLIK, 2 * YUKSEKLIK), 0)
    ciz = ImageDraw.Draw(img)
    ciz.fontmode = "1"
    for (metin, f), h in zip(satirlar, harf):
        ciz.text((genislik // 2, y + h), metin, font=f, fill=1, anchor="ms")
        y += h + BEKLEME_SATIR_ARASI_PX
    veri = img.tobytes()
    return veri[:BITMAP_BOYUTU], veri[BITMAP_BOYUTU:]


def bekleme_yazisi_gonder(
    host: str,
    port: int,
    ust: str,
    alt: str = "",
    iki_bolge: bool = False,
    zaman_asimi: float = 3.0,
    genislik: int = VARSAYILAN_GORUNUR_GENISLIK,
) -> str:
    """Panelin boştaki yazısı (ör. T.P.A.O. / TRAKYA). iki_bolge=True (32 px
    yüksek panel): satırlar tüm ekrana göre ortalanır, alt satır biraz küçük
    (bkz. bekleme_bitmapleri). iki_bolge=False: hepsi bölge 0'a, bölge 1 boş."""
    ust, alt = ust.strip(), alt.strip()
    if iki_bolge:
        bitmapler = dict(enumerate(bekleme_bitmapleri(ust, alt, genislik)))
    else:
        bitmapler = {0: metin_bitmap([ust, alt], genislik), 1: bytes(BITMAP_BOYUTU)}
    return _bitmapleri_gonder(host, port, bitmapler, " / ".join(s for s in (ust, alt) if s), zaman_asimi)


def _bitmapleri_gonder(host: str, port: int, bitmapler: dict, etiket: str, zaman_asimi: float) -> str:
    baslangic = time.monotonic()
    kimlik = ""
    with _gonderim_kilidi(host, port):
        bekleme = time.monotonic() - baslangic
        for bolge, bitmap in bitmapler.items():
            kimlik = bolge_gonder(host, port, bolge, bitmap, zaman_asimi) or kimlik
    # Gecikme teşhisi: kilit beklemesi (önceki gönderim sürüyordu) ve karta yazma süresi.
    logger.info(
        "Huidu panele yazıldı (%s): %s (kilit bekleme %.2f sn, karta yazma %.2f sn)",
        host, etiket, bekleme, time.monotonic() - baslangic - bekleme,
    )
    return kimlik
