"""LED panel kontrolü: kart IP'sini kaybetti mi, adresinde başka cihaz mı var? (2026-12)

Sahada (TPAO, Huidu HD-E62): kartlar sabit IP'de (Nizamiye 172.17.1.224, Lojman
172.17.1.242) olmasına rağmen ara sıra 169.254.x.x gibi adreslere düşüyor, panele
yazılamıyordu. 169.254 bir cihazın kendine verdiği adrestir: ya açılışta aynı IP'yi
kullanan başka bir cihaz gördü (IP çakışması), ya da sabit IP ayarını kaybetti.

PTS ne yapar:
  * Her başarılı yazımda kartın 16 baytlık kimliğini (onaydan) ve MAC adresini (ARP
    tablosundan, saatte bir) öğrenip saklar.
  * Bir panele üst üste yazılamazsa (en az 3 deneme, en az 1 dakika) teşhis eder:
      port_acik  : kartın portu yanıt veriyor -> geçici hata, IP sorunu değil
      cakisma    : adreste MAC'i karttan farklı bir cihaz var -> IP çakışması
      port_kapali: kartın kendisi ağda (aynı MAC) ama LED portu yanıt vermiyor
      adres_yok  : adreste hiçbir cihaz yok -> kart adresini kaybetmiş (169.254...)
                   ya da elektriği/kablosu yok
  * Yeni bir sorunda ve düzelince bildirir (BILDIRIM geri çağrısı, main.py kurar).
Kartın ağ ayarını PTS yalnız iki durumda yazar (HD2018 > Ayarlar ile aynı komut):
yönetici panelden "Ağ ayarını yaz" derse ya da LED ayarlarında "bozuk ağ ayarını
otomatik düzelt" açıksa (varsayılan kapalı). Yazılan değerler: IP = ayarlardaki panel
adresi, maske ve ağ geçidi = kartın son SAĞLAM okunan ayarı (dosyada saklanır).

Kart ayarı bekçisi (2026-12, HD2018 kaydından): PTS 10 dakikada bir HD2018 gibi kart
araması yapıp her kartın kendi bildirdiği IP / maske / ağ geçidini okur. Sahada Lojman
kartının maskesi 239.115.211.0, ağ geçidi 164.17.0.0 olmuştu ve panel tesadüfen hâlâ
çalışıyordu; böyle bir bozulma artık panel düşmeden "led_ayar" alarmıyla bildirilir.
"""
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from typing import Callable, Optional

from backend import huidu

logger = logging.getLogger("pts.led.saglik")

ARDISIK_HATA_ESIGI = 3          # bu kadar üst üste başarısız yazım ...
SURE_ESIGI_SN = 60              # ... ve ilk hatadan bu kadar süre geçmişse teşhis
TESHIS_ARALIK_SN = 300          # aynı panel için en fazla 5 dakikada bir teşhis
MAC_YENILEME_SN = 3600          # başarılı yazımlarda MAC en fazla saatte bir okunur
MAC_BULUNAMADI_SN = 300         # MAC okunamadıysa (ör. kart başka alt ağda) 5 dk'da bir yeniden denenir
TEKRAR_BILDIRIM_SN = 3600       # aynı sorun için en fazla saatte bir bildirim
SORUN_DURUMLARI = ("cakisma", "adres_yok", "port_kapali")
AYAR_KONTROL_SN = int(os.getenv("PTS_LED_AYAR_KONTROL_SN", "600"))   # kart ayarı okuma aralığı; 0 = kapalı
AYAR_TEKRAR_BILDIRIM_SN = 6 * 3600   # süren ayar bozukluğu için en fazla 6 saatte bir bildirim
OTOMATIK_DUZELTME_ARALIK_SN = 6 * 3600   # aynı kart için en fazla 6 saatte bir otomatik yazım
DOGRULAMA_BEKLEME_SN = 8        # yazdıktan sonra kart ayarı uygularken bekle, sonra yeniden oku
DOGRULAMA_DENEME = 3            # ... en fazla bu kadar arama (aralarında DOGRULAMA_BEKLEME_SN)

# main.py kurar: BILDIRIM(olay, panel_ad, mesaj); olay "sorun"/"duzeldi" (yazılamıyor)
# ya da "ayar_sorun"/"ayar_duzeldi" (kartın ağ ayarı bozuk; otomatik düzeltme
# başarısızsa da "ayar_sorun").
BILDIRIM: Optional[Callable[[str, str, str], None]] = None

_kilit = threading.Lock()
_durumlar: dict = {}            # "host:port" -> dict
_yuklendi = False


def _dosya() -> str:
    from backend import led_panel
    return os.path.join(os.path.dirname(os.path.abspath(led_panel.CONFIG_YOLU)), "led_panel_durumu.json")


def _anahtar(panel: dict) -> str:
    return f"{panel['host']}:{panel['port']}"


def _yukle() -> None:
    global _yuklendi
    if _yuklendi:
        return
    _yuklendi = True
    try:
        with open(_dosya(), encoding="utf-8") as f:
            for k, v in (json.load(f) or {}).items():
                _durumlar[k] = {"kimlik": v.get("kimlik"), "mac": v.get("mac"), "ad": v.get("ad"),
                                "saglam_ayar": v.get("saglam_ayar")}
    except (OSError, ValueError):
        pass


def _kaydet() -> None:
    kalici = {k: {"ad": v.get("ad"), "kimlik": v.get("kimlik"), "mac": v.get("mac"), "saglam_ayar": v.get("saglam_ayar")}
              for k, v in _durumlar.items()}
    try:
        gecici = _dosya() + ".tmp"
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump(kalici, f, ensure_ascii=False, indent=2)
        os.replace(gecici, _dosya())
    except OSError as exc:
        logger.warning("LED panel durumu kaydedilemedi: %s", exc)


def _durum(panel: dict) -> dict:
    _yukle()
    d = _durumlar.setdefault(_anahtar(panel), {})
    d["ad"] = panel.get("ad") or panel["host"]
    d.setdefault("ardisik_hata", 0)
    return d


# ------------------------------------------------------------------ ağ yardımcıları
_MAC = re.compile(r"([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}")


def mac_ayikla(cikti: str, host: str) -> Optional[str]:
    """`arp -a <ip>` (Windows) ya da `ip neigh show <ip>` (Linux) çıktısından MAC."""
    for satir in (cikti or "").splitlines():
        if host in satir.split() or satir.strip().startswith(host + " "):
            m = _MAC.search(satir)
            if m:
                mac = m.group(0).lower().replace("-", ":")
                if mac not in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
                    return mac
    return None


def _calistir(komut: list, zaman_asimi: float = 5) -> str:
    try:
        r = subprocess.run(komut, capture_output=True, text=True, timeout=zaman_asimi, errors="replace")
        return r.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def arp_mac(host: str) -> Optional[str]:
    if sys.platform == "win32":
        return mac_ayikla(_calistir(["arp", "-a", host]), host)
    return mac_ayikla(_calistir(["ip", "neigh", "show", host]) or _calistir(["arp", "-n", host]), host)


def ping(host: str) -> bool:
    komut = ["ping", "-n", "1", "-w", "1000", host] if sys.platform == "win32" else ["ping", "-c", "1", "-W", "1", host]
    try:
        return subprocess.run(komut, capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def port_acik(host: str, port: int, zaman_asimi: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=zaman_asimi):
            return True
    except OSError:
        return False


# ------------------------------------------------------------------ teşhis
def teshis(host: str, port: int, bilinen_mac: Optional[str]) -> dict:
    """{durum, mesaj, mac}. Ağa yalnız bu adres için bakılır (tarama yapılmaz)."""
    if port_acik(host, port):
        return {"durum": "port_acik", "mac": None,
                "mesaj": f"Kart {host} adresinde yanıt veriyor (bağlantı sorunu yok); bir hata olduysa geçiciydi."}
    ping(host)                                     # ARP tablosuna adresi düşürmek için
    mac = arp_mac(host)
    if mac and bilinen_mac and mac != bilinen_mac:
        return {"durum": "cakisma", "mac": mac,
                "mesaj": (f"IP çakışması: {host} adresini başka bir cihaz kullanıyor (MAC {mac}; kartın MAC'i "
                          f"{bilinen_mac}). Kart bu yüzden 169.254.x.x'e düşmüş olabilir. Bilgi işlem bu MAC'teki "
                          f"cihazı bulup adresini değiştirmeli.")}
    if mac and not bilinen_mac:
        return {"durum": "port_kapali", "mac": mac,
                "mesaj": (f"{host} adresinde bir cihaz var (MAC {mac}) ama LED kartı gibi yanıt vermiyor. "
                          f"IP çakışması olabilir; kartın MAC'i henüz bilinmiyor (kart çalışırken öğrenilir).")}
    if mac:
        return {"durum": "port_kapali", "mac": mac,
                "mesaj": (f"Kart {host} adresinde ağda görünüyor (MAC {mac}) ama LED portu ({port}) yanıt vermiyor: "
                          f"kart yeniden başlıyor ya da takılmış olabilir. Sürerse kartın elektriğini kesip açın.")}
    return {"durum": "adres_yok", "mac": None,
            "mesaj": (f"Kart {host} adresinde yok: sabit IP'sini kaybetmiş (muhtemelen 169.254.x.x'e düştü) ya da "
                      f"elektriği/ağ kablosu yok. HD2018 ile kartı bulup sabit IP'yi yeniden verin.")}


def _bildir(olay: str, d: dict, mesaj: str) -> None:
    if BILDIRIM is None:
        return
    try:
        BILDIRIM(olay, d.get("ad") or "", mesaj)
    except Exception:
        logger.exception("LED panel bildirimi gönderilemedi")


# ------------------------------------------------------------------ led_panel'den çağrılanlar
def basarili(panel: dict, kimlik: Optional[str] = None, simdi: Optional[float] = None,
             arka_planda: bool = False) -> None:
    """Başarılı yazım. arka_planda=True: MAC okuma (arp, alt süreç) ayrı iş parçacığında."""
    simdi = time.time() if simdi is None else simdi
    with _kilit:
        d = _durum(panel)
        onceki_sorun = d.get("aktif_sorun")
        d.update(ardisik_hata=0, ilk_hata=None, son_basarili=simdi, aktif_sorun=None)
        kaydet = False
        if kimlik and d.get("kimlik") != kimlik:
            if d.get("kimlik"):
                logger.warning("LED panel %s: kart kimliği değişti (%s -> %s); kart değiştirilmiş olabilir",
                               d["ad"], d["kimlik"], kimlik)
            d["kimlik"] = kimlik
            kaydet = True
        son = d.get("mac_zamani")
        mac_gerekli = son is None or simdi - son >= (MAC_YENILEME_SN if d.get("mac") else MAC_BULUNAMADI_SN)
        if mac_gerekli:
            d["mac_zamani"] = simdi
    # Yavaş işler (dosyaya kaydetme, arp alt süreci, bildirim -> veritabanı) LED gönderim
    # yolunu bekletmesin: arka_planda=True ise tek bir arka plan işinde yapılır.
    if not (kaydet or mac_gerekli or onceki_sorun):
        return
    if arka_planda:
        threading.Thread(target=_basari_sonrasi, args=(panel, d, kaydet, mac_gerekli, onceki_sorun),
                         name="led-saglik", daemon=True).start()
    else:
        _basari_sonrasi(panel, d, kaydet, mac_gerekli, onceki_sorun)


def _basari_sonrasi(panel: dict, d: dict, kaydet: bool, mac_gerekli: bool, onceki_sorun) -> None:
    mac = arp_mac(panel["host"]) if mac_gerekli else None
    with _kilit:
        if mac and mac != d.get("mac"):
            d["mac"] = mac
            kaydet = True
        if kaydet:
            _kaydet()
    if onceki_sorun:
        _bildir("duzeldi", d, f"{d['ad']} LED paneline yeniden yazılabiliyor ({panel['host']}).")


def basarisiz(panel: dict, hata: Exception, simdi: Optional[float] = None, arka_planda: bool = False):
    """Başarısız yazım. Eşik aşıldıysa teşhis eder; teşhisi (ya da None) döner.
    arka_planda=True: sayım hemen, teşhis (port/ping/ARP, birkaç sn) ayrı iş parçacığında --
    LED gönderim iş parçacığı araç mesajlarını bekletmesin."""
    simdi = time.time() if simdi is None else simdi
    with _kilit:
        d = _durum(panel)
        d["ardisik_hata"] += 1
        if d.get("ilk_hata") is None:
            d["ilk_hata"] = simdi
        d["son_hata"] = str(hata)[:200]
        son_teshis = d.get("teshis_zamani")
        if (d["ardisik_hata"] < ARDISIK_HATA_ESIGI or simdi - d["ilk_hata"] < SURE_ESIGI_SN
                or (son_teshis is not None and simdi - son_teshis < TESHIS_ARALIK_SN)):
            return None
        d["teshis_zamani"] = simdi
        bilinen_mac = d.get("mac")
    if arka_planda:
        threading.Thread(target=_teshis_et_ve_bildir, args=(panel, d, bilinen_mac, simdi),
                         name="led-teshis", daemon=True).start()
        return None
    return _teshis_et_ve_bildir(panel, d, bilinen_mac, simdi)


def _teshis_et_ve_bildir(panel: dict, d: dict, bilinen_mac: Optional[str], simdi: float) -> dict:
    sonuc = teshis(panel["host"], panel["port"], bilinen_mac)
    if sonuc["durum"] in SORUN_DURUMLARI:
        sonuc["mesaj"] += _arama_notu(panel, d, kart_ara(_arama_hedefleri([panel])))
    with _kilit:
        d["son_teshis"] = {**sonuc, "zaman": datetime.fromtimestamp(simdi).isoformat(timespec="seconds")}
        son_bildirim = d.get("son_bildirim")
        yeni = sonuc["durum"] in SORUN_DURUMLARI and (
            sonuc["durum"] != d.get("aktif_sorun")
            or son_bildirim is None or simdi - son_bildirim >= TEKRAR_BILDIRIM_SN)
        if sonuc["durum"] in SORUN_DURUMLARI:
            d["aktif_sorun"] = sonuc["durum"]
        if yeni:
            d["son_bildirim"] = simdi
    logger.warning("LED panel %s teşhis: %s", d["ad"], sonuc["mesaj"])
    if yeni:
        _bildir("sorun", d, f"{d['ad']} LED paneline yazılamıyor. {sonuc['mesaj']}")
    return sonuc


def elle_teshis(panel: dict, kartlar: Optional[list] = None) -> dict:
    """Panelden 'Şimdi kontrol et': eşik beklemeden teşhis (bildirim göndermez).
    kartlar: aynı kontroldeki kart aramasının sonucu (verilmişse teşhise eklenir)."""
    with _kilit:
        d = _durum(panel)
        bilinen_mac = d.get("mac")
    sonuc = teshis(panel["host"], panel["port"], bilinen_mac)
    if kartlar is not None and sonuc["durum"] in SORUN_DURUMLARI:
        sonuc["mesaj"] += _arama_notu(panel, d, kartlar)
    with _kilit:
        d["son_teshis"] = {**sonuc, "zaman": datetime.now().isoformat(timespec="seconds")}
    return sonuc


# ------------------------------------------------------------------ kart ayarı (arama ile)
def kart_ara(hedefler: list) -> list:
    """huidu.kart_ara; testler bunu değiştirir (ağa yayın yapılmasın)."""
    try:
        return huidu.kart_ara(hedefler)
    except OSError as exc:
        logger.warning("Huidu kart araması yapılamadı: %s", exc)
        return []


def _ip_mi(s: str) -> bool:
    return bool(re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", s or "")) and all(int(x) < 256 for x in s.split("."))


def _ip_int(s: str) -> int:
    return int.from_bytes(bytes(int(x) for x in s.split(".")), "big")


def _arama_hedefleri(paneller: list) -> list:
    """Kartların IP'leri, /24 yayın adresleri ve genel yayın (HD2018 de ikisini kullanıyor)."""
    hedefler = []
    for p in paneller:
        if _ip_mi(p["host"]):
            hedefler += [p["host"], p["host"].rsplit(".", 1)[0] + ".255"]
    return list(dict.fromkeys(hedefler + ["255.255.255.255"]))


def ag_ayari_sorunlari(kart: dict, beklenen_ip: Optional[str]) -> list:
    """Kartın bildirdiği ağ ayarındaki sorunlar (boş liste = sağlam)."""
    sorunlar = []
    ip, maske, gw = kart["ip"], kart["maske"], kart["ag_gecidi"]
    if ip.startswith("169.254."):
        sorunlar.append(f"kart IP'sini kaybetmiş ({ip})")
    elif beklenen_ip and _ip_mi(beklenen_ip) and ip != beklenen_ip:
        sorunlar.append(f"IP değişmiş ({beklenen_ip} yerine {ip})")
    m = _ip_int(maske)
    ters = ~m & 0xFFFFFFFF
    if m == 0 or ters & (ters + 1):          # maske bitleri ardışık değil (ör. 239.115.211.0)
        sorunlar.append(f"ağ maskesi geçersiz ({maske})")
        m = 0xFFFFFF00                       # ağ geçidini yine de /24'e göre denetle
    if gw != "0.0.0.0" and (_ip_int(gw) & m) != (_ip_int(ip) & m):
        sorunlar.append(f"ağ geçidi kartın ağında değil ({gw})")
    return sorunlar


def _kart_eslestir(panel: dict, d: dict, kartlar: list) -> Optional[dict]:
    """Önce öğrenilmiş kimlik, sonra MAC, en son IP ile eşleştirir."""
    for alan in ("kimlik", "mac"):
        if d.get(alan):
            for k in kartlar:
                if k[alan] == d[alan]:
                    return k
    return next((k for k in kartlar if k["ip"] == panel["host"]), None)


def _arama_notu(panel: dict, d: dict, kartlar: list) -> str:
    k = _kart_eslestir(panel, d, kartlar)
    if k is None:
        return (" Kart ağdaki aramaya da yanıt vermedi (elektriği/kablosu yok ya da başka bir alt ağa düşmüş "
                "olabilir; HD2018 ile arayın).")
    yer = f"{k['ip']} adresinde" if k["ip"] != panel["host"] else "kendi adresinde"
    return f" Kart aramaya {yer} yanıt veriyor (maske {k['maske']}, ağ geçidi {k['ag_gecidi']})."


def kart_ayarlarini_kontrol_et(paneller: list, kartlar: Optional[list] = None,
                               simdi: Optional[float] = None, otomatik_duzelt: bool = False,
                               arka_planda: bool = True) -> list:
    """Kartların ağ ayarını okur, bozuksa 'ayar_sorun' bildirir. Kart listesini döner.
    otomatik_duzelt: LED ayarlarındaki seçenek; açıksa bozuk ayar son sağlam ayarla yazılır."""
    simdi = time.time() if simdi is None else simdi
    if kartlar is None:
        kartlar = kart_ara(_arama_hedefleri(paneller))
    bildirimler = []
    duzeltilecek = []
    with _kilit:
        kaydet = False
        for p in paneller:
            d = _durum(p)
            k = _kart_eslestir(p, d, kartlar)
            if k is None:
                d["kart_ayari_okunamadi"] = datetime.fromtimestamp(simdi).isoformat(timespec="seconds")
                continue
            d["kart_ayari_okunamadi"] = None
            d["kart_ayari"] = {**{a: k[a] for a in ("ip", "maske", "ag_gecidi", "mac", "ad")},
                               "zaman": datetime.fromtimestamp(simdi).isoformat(timespec="seconds")}
            if not d.get("kimlik"):
                d["kimlik"], kaydet = k["kimlik"], True
            if not d.get("mac"):
                d["mac"], kaydet = k["mac"], True
            sorunlar = ag_ayari_sorunlari(k, p["host"])
            metin = "; ".join(sorunlar) or None
            onceki = d.get("ayar_sorunu")
            d["ayar_sorunu"] = metin
            if not metin and k["ip"] == p["host"]:
                saglam = {"maske": k["maske"], "ag_gecidi": k["ag_gecidi"]}
                if d.get("saglam_ayar") != saglam:
                    d["saglam_ayar"], kaydet = saglam, True
            oto = bool(metin and otomatik_duzelt and not d.get("duzeltiliyor")
                       and (d.get("son_otomatik_duzeltme") is None
                            or simdi - d["son_otomatik_duzeltme"] >= OTOMATIK_DUZELTME_ARALIK_SN))
            if oto:
                d["son_otomatik_duzeltme"] = simdi
                duzeltilecek.append(p)
            if metin:
                son = d.get("ayar_son_bildirim")
                if metin != onceki or son is None or simdi - son >= AYAR_TEKRAR_BILDIRIM_SN:
                    d["ayar_son_bildirim"] = simdi
                    bildirimler.append(("ayar_sorun", d, (
                        f"{d['ad']} LED kartının ağ ayarı bozuk: {metin}. Kart yeniden başlayınca ağdan düşebilir; "
                        + ("PTS son sağlam ayarı otomatik olarak yeniden yazıyor." if oto
                           else "HD2018'den doğru IP, maske ve ağ geçidini verin."))))
            elif onceki:
                d["ayar_son_bildirim"] = None
                yazan = " PTS kartın ayarını yeniden yazdı." if d.get("duzeltiliyor") else ""
                bildirimler.append(("ayar_duzeldi", d, (
                    f"{d['ad']} LED kartının ağ ayarı düzeldi (IP {k['ip']}, maske {k['maske']}, "
                    f"ağ geçidi {k['ag_gecidi']}).{yazan}")))
        if kaydet:
            _kaydet()
    for olay, d, mesaj in bildirimler:
        logger.warning("LED panel %s: %s", d["ad"], mesaj)
        _bildir(olay, d, mesaj)
    for p in duzeltilecek:
        if arka_planda:
            threading.Thread(target=ag_ayarini_yaz, args=(p, "otomatik"), name="led-ayar-duzelt", daemon=True).start()
        else:
            ag_ayarini_yaz(p, "otomatik")
    return kartlar


def ag_ayarini_yaz(panel: dict, neden: str = "elle", kartlar: Optional[list] = None) -> dict:
    """Kartın ağ ayarını yazar (HD2018 > Ayarlar gibi) ve yeniden okuyup doğrular.

    neden: "elle" (yönetici düğmesi) ya da "otomatik" (bekçi). Otomatikte başarısızlık
    bildirilir; elle yapılanda sonuç yalnız döner. Döner: {"durum": "basarili"/"basarisiz", "mesaj"}."""
    with _kilit:
        d = _durum(panel)
        if d.get("duzeltiliyor"):
            return {"durum": "basarisiz", "mesaj": "Bu kartın ayarı zaten yazılıyor; biraz sonra yeniden deneyin."}
        d["duzeltiliyor"] = True
    try:
        sonuc = _ag_ayarini_yaz(panel, d, kartlar)
    except Exception as exc:     # beklenmeyen hata bekçiyi durdurmasın
        logger.exception("LED kart ayarı yazılamadı")
        sonuc = {"durum": "basarisiz", "mesaj": f"Beklenmeyen hata: {exc}"}
    with _kilit:
        d["duzeltiliyor"] = False
        d["son_duzeltme"] = {**sonuc, "neden": neden, "zaman": datetime.now().isoformat(timespec="seconds")}
    log = logger.info if sonuc["durum"] == "basarili" else logger.warning
    log("LED panel %s ağ ayarı yazımı (%s): %s", d["ad"], neden, sonuc["mesaj"])
    if neden == "otomatik" and sonuc["durum"] != "basarili":
        _bildir("ayar_sorun", d, f"{d['ad']} LED kartının ağ ayarı otomatik düzeltilemedi: {sonuc['mesaj']} "
                                 f"HD2018 ile düzeltin.")
    return sonuc


def _ag_ayarini_yaz(panel: dict, d: dict, kartlar: Optional[list]) -> dict:
    hedefler = _arama_hedefleri([panel])
    if kartlar is None:
        kartlar = kart_ara(hedefler)
    with _kilit:
        k = _kart_eslestir(panel, d, kartlar)
        saglam = d.get("saglam_ayar")
        kimlik = d.get("kimlik")
    if k is None:
        return {"durum": "basarisiz", "mesaj": "Kart ağdaki aramaya yanıt vermedi; PTS ona ulaşamıyor."}
    if not kimlik:
        return {"durum": "basarisiz", "mesaj": "Kartın kimliği henüz öğrenilmedi; ayar yazılmadı."}
    if k["kimlik"] != kimlik:
        return {"durum": "basarisiz", "mesaj": (f"Adreste PTS'nin tanıdığı karttan farklı bir kart yanıt veriyor "
                                                f"({huidu.kimlik_guid(k['kimlik'])}); ayar yazılmadı.")}
    if not saglam:
        return {"durum": "basarisiz", "mesaj": "Kartın sağlam maske/ağ geçidi henüz bilinmiyor; ayar yazılmadı."}
    hedef = {"ip": panel["host"], "maske": saglam["maske"], "ag_gecidi": saglam["ag_gecidi"]}
    if not _ip_mi(hedef["ip"]) or ag_ayari_sorunlari(hedef, panel["host"]):
        return {"durum": "basarisiz", "mesaj": f"Yazılacak ayar geçersiz ({hedef}); ayar yazılmadı."}
    # Önce kartın kendi bildirdiği IP, olmazsa yanıtın geldiği adres (sahada ikisi aynı).
    hata = None
    for adres in dict.fromkeys(a for a in (k["ip"], k.get("yanit_ip")) if a):
        try:
            huidu.ag_ayari_yaz(adres, k["kimlik"], hedef["ip"], hedef["maske"], hedef["ag_gecidi"], k["mac"],
                               port=int(panel["port"]))
            hata = None
            break
        except (huidu.HuiduHatasi, ValueError) as exc:
            hata = exc
    if hata is not None:
        return {"durum": "basarisiz", "mesaj": f"Kart ayarı kabul etmedi ya da ulaşılamadı ({hata})."}
    # Doğrulama: kart yeni ayarı bildiriyor mu?
    yazilan = f"IP {hedef['ip']}, maske {hedef['maske']}, ağ geçidi {hedef['ag_gecidi']}"
    for _ in range(DOGRULAMA_DENEME):
        time.sleep(DOGRULAMA_BEKLEME_SN)
        yeni = kart_ara(hedefler)
        k2 = next((x for x in yeni if x["kimlik"] == kimlik), None)
        if k2 and all(k2[a] == hedef[a] for a in ("ip", "maske", "ag_gecidi")):
            kart_ayarlarini_kontrol_et([panel], yeni)       # "düzeldi" bildirimi + tablo
            return {"durum": "basarili", "mesaj": f"Kart onayladı ve yeni ayarı bildiriyor: {yazilan}."}
    return {"durum": "basarisiz", "mesaj": f"Kart komutu onayladı ama yeniden okunan ayar beklenen değil ({yazilan})."}


def elle_kontrol(paneller: list, otomatik_duzelt: bool = False) -> None:
    """'Şimdi kontrol et': tek kart araması + her panel için teşhis."""
    kartlar = kart_ayarlarini_kontrol_et(paneller, otomatik_duzelt=otomatik_duzelt)
    for p in paneller:
        elle_teshis(p, kartlar)


_bekci_baslatildi = False


def ayar_bekcisini_baslat(ilk_bekleme: float = 60) -> None:
    """Uygulama açılışında bir kez (main.py). Huidu modunda AYAR_KONTROL_SN'de bir kart ayarlarını okur."""
    global _bekci_baslatildi
    if _bekci_baslatildi or AYAR_KONTROL_SN <= 0:
        return
    _bekci_baslatildi = True

    def _dongu():
        time.sleep(ilk_bekleme)
        while True:
            try:
                from backend import led_panel
                ayarlar = led_panel.ayarlari_oku()
                if ayarlar.get("led_mod") == "huidu":
                    kart_ayarlarini_kontrol_et(led_panel.huidu_panelleri(ayarlar),
                                               otomatik_duzelt=bool(ayarlar.get("huidu_ag_otomatik_duzelt")))
            except Exception:
                logger.exception("LED kart ayarı kontrolünde hata")
            time.sleep(AYAR_KONTROL_SN)

    threading.Thread(target=_dongu, name="led-ayar-bekcisi", daemon=True).start()


def durumlar(paneller: list) -> list:
    """Ekran için: ayarlardaki her panelin durumu."""
    sonuc = []
    with _kilit:
        for p in paneller:
            d = dict(_durum(p))
            sonuc.append({
                "ad": d.get("ad"), "host": p["host"], "port": p["port"], "kimlik": d.get("kimlik"), "mac": d.get("mac"),
                "son_basarili": (datetime.fromtimestamp(d["son_basarili"]).isoformat(timespec="seconds")
                                 if d.get("son_basarili") else None),
                "ardisik_hata": d.get("ardisik_hata", 0), "son_hata": d.get("son_hata"),
                "aktif_sorun": d.get("aktif_sorun"), "son_teshis": d.get("son_teshis"),
                "kart_id": huidu.kimlik_guid(d.get("kimlik")), "kart_ayari": d.get("kart_ayari"),
                "kart_ayari_okunamadi": d.get("kart_ayari_okunamadi"), "ayar_sorunu": d.get("ayar_sorunu"),
                "saglam_ayar": d.get("saglam_ayar"), "duzeltiliyor": bool(d.get("duzeltiliyor")),
                "son_duzeltme": d.get("son_duzeltme"),
            })
    return sonuc


def _sifirla_test_icin() -> None:
    global _yuklendi
    with _kilit:
        _durumlar.clear()
        _yuklendi = False
