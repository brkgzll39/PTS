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
Kartın IP'sini PTS DEĞİŞTİRMEZ (HD2018'in kullandığı protokol bilinmiyor).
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

logger = logging.getLogger("pts.led.saglik")

ARDISIK_HATA_ESIGI = 3          # bu kadar üst üste başarısız yazım ...
SURE_ESIGI_SN = 60              # ... ve ilk hatadan bu kadar süre geçmişse teşhis
TESHIS_ARALIK_SN = 300          # aynı panel için en fazla 5 dakikada bir teşhis
MAC_YENILEME_SN = 3600          # başarılı yazımlarda MAC en fazla saatte bir okunur
MAC_BULUNAMADI_SN = 300         # MAC okunamadıysa (ör. kart başka alt ağda) 5 dk'da bir yeniden denenir
TEKRAR_BILDIRIM_SN = 3600       # aynı sorun için en fazla saatte bir bildirim
SORUN_DURUMLARI = ("cakisma", "adres_yok", "port_kapali")

# main.py kurar: BILDIRIM(olay, panel_ad, mesaj); olay "sorun" ya da "duzeldi".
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
                _durumlar[k] = {"kimlik": v.get("kimlik"), "mac": v.get("mac"), "ad": v.get("ad")}
    except (OSError, ValueError):
        pass


def _kaydet() -> None:
    kalici = {k: {"ad": v.get("ad"), "kimlik": v.get("kimlik"), "mac": v.get("mac")} for k, v in _durumlar.items()}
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
                "mesaj": f"Kart {host} adresinde yanıt veriyor (IP sorunu yok); bir hata olduysa geçiciydi."}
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


def elle_teshis(panel: dict) -> dict:
    """Panelden 'Şimdi kontrol et': eşik beklemeden teşhis (bildirim göndermez)."""
    with _kilit:
        d = _durum(panel)
        bilinen_mac = d.get("mac")
    sonuc = teshis(panel["host"], panel["port"], bilinen_mac)
    with _kilit:
        d["son_teshis"] = {**sonuc, "zaman": datetime.now().isoformat(timespec="seconds")}
    return sonuc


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
            })
    return sonuc


def _sifirla_test_icin() -> None:
    global _yuklendi
    with _kilit:
        _durumlar.clear()
        _yuklendi = False
