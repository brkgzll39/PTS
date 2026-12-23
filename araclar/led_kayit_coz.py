"""HD2018 ağ kaydını (pktmon -> pcapng) PTS için özetler. (2026-12)

Amaç: HD2018'in Huidu kartını ağda bulurken ve IP'sini ayarlarken gönderdiği
komutları çözmek; böylece kart 169.254.x.x'e düştüğünde PTS kartın sabit IP'sini
kendisi yeniden verebilsin.

Ham kayıt kamera, PTS ve diğer trafiği de içerebilir; bu araç YALNIZCA kartla
ilgili paketleri (kartın MAC'ine giden/gelen) ve gürültü olmayan UDP yayınlarını
seçer, aynı içerikleri tekrar etmez ve PTS'nin bilinen ekran yazımlarını sayıya
indirir. Çıktıyı (…_ozet.txt) gönderin; ham kaydı göndermeyin.

Kullanım (PTS klasöründe, yönetici olmayan PowerShell yeterli):
    .\\.venv\\Scripts\\python.exe led_kayit_coz.py C:\\pts_kayit\\hd2018.pcapng --kart-mac 00-1A-2B-3C-4D-5E [ikinci kartın MAC'i]
HD2018 parola sorduysa --parola-gizle ekleyin: parola sorulur (ekrana/geçmişe
yazılmaz) ve paketlerde düz metin olarak geçiyorsa yıldızla kapatılır.
Yalnız Python standart kütüphanesi kullanır.
"""
import argparse
import getpass
import os
import struct
import sys

# 10001/10002: Ubiquiti (ör. LiteBeam köprüleri) cihaz duyuruları -- sahadaki ilk kayıtta (2026-12) çoktu.
GURULTU_UDP_PORTLARI = {53, 67, 68, 123, 137, 138, 1900, 3702, 5353, 5355, 10001, 10002}
BILINEN_EKRAN_KOMUTLARI = {0x18, 0x19, 0x1A}   # PTS'nin panele yazma komutları (backend/huidu.py)
HEX_SINIRI = 600                               # paket başına gösterilen en fazla bayt


def mac_normalle(mac):
    temiz = (mac or "").replace("-", "").replace(":", "").replace(".", "").lower()
    if len(temiz) != 12 or any(c not in "0123456789abcdef" for c in temiz):
        raise ValueError(f"geçersiz MAC: {mac}")
    return bytes.fromhex(temiz)


def mac_metin(b):
    return ":".join(f"{x:02x}" for x in b)


# ------------------------------------------------------------------ pcap / pcapng okuma
def paketleri_oku(yol):
    """(zaman_sn, linktype, çerçeve) üretir. pcapng ve klasik pcap."""
    with open(yol, "rb") as f:
        veri = f.read()
    if len(veri) < 24:
        raise ValueError("dosya çok kısa")
    sihir = veri[:4]
    if sihir in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        yield from _pcap_oku(veri)
    elif sihir == b"\x0a\x0d\x0d\x0a":
        yield from _pcapng_oku(veri)
    else:
        raise ValueError("pcap/pcapng değil (önce: pktmon etl2pcap kayit.etl --out kayit.pcapng)")


def _pcap_oku(veri):
    kucuk = veri[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1")
    nano = veri[:4] in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
    e = "<" if kucuk else ">"
    linktype = struct.unpack(e + "I", veri[20:24])[0]
    i = 24
    while i + 16 <= len(veri):
        sn, alt, boy, _ = struct.unpack(e + "IIII", veri[i:i + 16])
        i += 16
        yield sn + alt / (1e9 if nano else 1e6), linktype, veri[i:i + boy]
        i += boy


def _pcapng_oku(veri):
    e = "<"
    arayuzler = []   # (linktype, çözünürlük)
    i = 0
    while i + 12 <= len(veri):
        tip = struct.unpack(e + "I", veri[i:i + 4])[0]
        if tip == 0x0A0D0D0A:
            e = "<" if veri[i + 8:i + 12] == b"\x4d\x3c\x2b\x1a" else ">"
            arayuzler = []
        boy = struct.unpack(e + "I", veri[i + 4:i + 8])[0]
        if boy < 12 or i + boy > len(veri):
            break
        govde = veri[i + 8:i + boy - 4]
        if tip == 1:  # IDB
            linktype = struct.unpack(e + "H", govde[:2])[0]
            cozunurluk = 1e-6
            j = 8
            while j + 4 <= len(govde):
                kod, uz = struct.unpack(e + "HH", govde[j:j + 4])
                if kod == 0:
                    break
                if kod == 9 and uz >= 1:
                    v = govde[j + 4]
                    cozunurluk = 2.0 ** -(v & 0x7F) if v & 0x80 else 10.0 ** -v
                j += 4 + uz + (-uz % 4)
            arayuzler.append((linktype, cozunurluk))
        elif tip == 6:  # EPB
            arayuz, ust, alt, yakalanan = struct.unpack(e + "IIII", govde[:16])
            linktype, coz = arayuzler[arayuz] if arayuz < len(arayuzler) else (1, 1e-6)
            yield ((ust << 32) | alt) * coz, linktype, govde[20:20 + yakalanan]
        elif tip == 3:  # SPB
            linktype = arayuzler[0][0] if arayuzler else 1
            yield 0.0, linktype, govde[4:]
        i += boy


# ------------------------------------------------------------------ çözümleme
def cozumle(cerceve):
    """Ethernet/IPv4/UDP-TCP. Anlaşılmayan çerçeve için None."""
    if len(cerceve) < 14:
        return None
    hedef_mac, kaynak_mac = cerceve[:6], cerceve[6:12]
    ethtip = struct.unpack(">H", cerceve[12:14])[0]
    i = 14
    while ethtip in (0x8100, 0x88A8) and len(cerceve) >= i + 4:
        ethtip = struct.unpack(">H", cerceve[i + 2:i + 4])[0]
        i += 4
    p = {"hedef_mac": hedef_mac, "kaynak_mac": kaynak_mac, "ethtip": ethtip, "proto": None, "yuk": b""}
    if ethtip != 0x0800 or len(cerceve) < i + 20:
        return p
    ihl = (cerceve[i] & 0x0F) * 4
    toplam = struct.unpack(">H", cerceve[i + 2:i + 4])[0]
    proto = cerceve[i + 9]
    p["kaynak_ip"] = ".".join(map(str, cerceve[i + 12:i + 16]))
    p["hedef_ip"] = ".".join(map(str, cerceve[i + 16:i + 20]))
    ip_son = min(len(cerceve), i + toplam) if toplam else len(cerceve)
    j = i + ihl
    if proto == 17 and ip_son >= j + 8:
        p["proto"] = "UDP"
        p["kaynak_port"], p["hedef_port"] = struct.unpack(">HH", cerceve[j:j + 4])
        p["yuk"] = cerceve[j + 8:ip_son]
    elif proto == 6 and ip_son >= j + 20:
        p["proto"] = "TCP"
        p["kaynak_port"], p["hedef_port"] = struct.unpack(">HH", cerceve[j:j + 4])
        p["bayraklar"] = cerceve[j + 13]
        p["yuk"] = cerceve[j + (cerceve[j + 12] >> 4) * 4:ip_son]
    else:
        p["proto"] = f"IP{proto}"
    return p


def bilinen_ekran_yazimi_mi(p):
    """PTS'nin bilinen panel yazımı (HT 0x18/19/1A) ya da kartın bunlara onayı."""
    y = p["yuk"]
    if p["proto"] != "TCP" or 6101 not in (p.get("kaynak_port"), p.get("hedef_port")) or len(y) < 7:
        return False
    if y[:2] == b"HT" and y[6] in BILINEN_EKRAN_KOMUTLARI:
        return True
    return y[:2] == b"HR" and len(y) >= 21 and y[18:20] == b"\x00\x1c" and y[20] in BILINEN_EKRAN_KOMUTLARI


def huidu_etiketi(y):
    """Huidu çerçevesiyse komut kodunu gösterir: PC->kart "HT", kart->PC "HR" (bkz. backend/huidu.py)."""
    if y[:2] == b"HT" and len(y) >= 7:
        return f" [Huidu HT komut 0x{y[6]:02X}]"
    if y[:2] == b"HR" and len(y) >= 21:
        return f" [Huidu HR yanıt, komut 0x{y[20]:02X}]"
    return ""


def ozetle(paketler, kart_mac=None, gizle=None, en_fazla=150):
    """paketler: (zaman, linktype, çerçeve); kart_mac: bir MAC (bytes) ya da MAC listesi. Metin satırları döner."""
    kartlar = {kart_mac} if isinstance(kart_mac, bytes) else set(kart_mac or ())
    toplam = 0
    ilgili = []
    yayin_uclari = set()          # yayın gönderen (ip, port): yanıtları da ilgili say
    ekran_sayisi = 0
    diger_linktype = set()
    for zaman, linktype, cerceve in paketler:
        toplam += 1
        if linktype != 1:
            diger_linktype.add(linktype)
            continue
        p = cozumle(cerceve)
        if p is None or p["ethtip"] == 0x0806:
            continue
        if p.get("kaynak_ip") == "0.0.0.0" and p.get("hedef_ip") == "0.0.0.0":
            continue  # IP'siz yayınlar (sahada şifreli "#dest:all#type:crypto" duyuruları): kartla ilgisiz
        kartla = p["kaynak_mac"] in kartlar or p["hedef_mac"] in kartlar
        yayin = bool(p["hedef_mac"][0] & 1) and p["proto"] == "UDP" and not (
            {p["kaynak_port"], p["hedef_port"]} & GURULTU_UDP_PORTLARI)
        yanit = p["proto"] == "UDP" and (p.get("hedef_ip"), p.get("hedef_port")) in yayin_uclari
        if not (kartla or yayin or yanit):
            continue
        if yayin:
            yayin_uclari.add((p["kaynak_ip"], p["kaynak_port"]))
        if bilinen_ekran_yazimi_mi(p):
            ekran_sayisi += 1
            continue
        if gizle:
            p["yuk"] = p["yuk"].replace(gizle, b"*" * len(gizle))
        p["zaman"] = zaman
        ilgili.append(p)

    satirlar = [
        "PTS LED kayıt özeti (HD2018 kart arama / IP ayarlama)",
        f"Toplam paket: {toplam}, seçilen: {len(ilgili)}, PTS'nin bilinen ekran yazımı (gösterilmedi): {ekran_sayisi}",
        f"Kart MAC: {', '.join(sorted(mac_metin(m) for m in kartlar)) if kartlar else 'verilmedi (yalnız UDP yayınları)'}",
    ]
    if gizle:
        satirlar.append("Parola: düz metin olarak geçtiği yerler * ile kapatıldı.")
    if diger_linktype:
        satirlar.append(f"UYARI: Ethernet dışı bağlantı türü atlandı: {sorted(diger_linktype)}")
    if not ilgili:
        satirlar.append("İlgili paket bulunamadı: kart MAC'ini ve kaydın HD2018 bilgisayarında yapıldığını kontrol edin.")
        return satirlar
    t0 = ilgili[0]["zaman"]

    def uc(p, yon):
        ip = p.get(f"{yon}_ip", "?")
        port = p.get(f"{yon}_port")
        return f"{ip}:{port}" if port is not None else ip

    # Yalnız yükü olan akışlar listelenir; PTS'nin kartla TCP bağlantı açıp kapatma paketleri
    # (yüksüz) sayıya indirilir -- ilk sahada kaydında akış listesinin çoğu bunlardı.
    akislar = {}
    yuksuz = 0
    for p in ilgili:
        if not p["yuk"]:
            yuksuz += 1
            continue
        a = (p["proto"], uc(p, "kaynak"), uc(p, "hedef"), mac_metin(p["kaynak_mac"]), mac_metin(p["hedef_mac"]))
        k = akislar.setdefault(a, {"sayi": 0, "icerik": set(), "ilk": p["zaman"]})
        k["sayi"] += 1
        k["icerik"].add(p["yuk"])
    satirlar += ["", f"== Akışlar (yükü olanlar; yüksüz bağlantı paketi: {yuksuz}) =="]
    for (proto, kay, hed, kmac, hmac), k in sorted(akislar.items(), key=lambda x: x[1]["ilk"]):
        satirlar.append(f"{proto} {kay} -> {hed}  [{kmac} -> {hmac}]  {k['sayi']} paket, "
                        f"{len(k['icerik'])} farklı içerik, ilk +{k['ilk'] - t0:.3f} sn")

    satirlar += ["", "== Paketler (yükü olanlar; aynı içerik tekrar yazılmaz) =="]
    gorulen = {}
    yazilan = 0
    for n, p in enumerate(ilgili, 1):
        if not p["yuk"]:
            continue
        bas = (f"#{n} +{p['zaman'] - t0:.3f} sn {p['proto']} {uc(p, 'kaynak')} -> {uc(p, 'hedef')} "
               f"{len(p['yuk'])} bayt{huidu_etiketi(p['yuk'])}")
        if p["yuk"] in gorulen:
            satirlar.append(f"{bas} (aynı içerik: #{gorulen[p['yuk']]})")
            continue
        gorulen[p["yuk"]] = n
        if yazilan >= en_fazla:
            satirlar.append(f"{bas} (sınır doldu, içerik yazılmadı)")
            continue
        yazilan += 1
        satirlar.append(bas)
        h = p["yuk"][:HEX_SINIRI].hex()
        satirlar += ["   " + h[i:i + 64] for i in range(0, len(h), 64)]
        if len(p["yuk"]) > HEX_SINIRI:
            satirlar.append(f"   … (+{len(p['yuk']) - HEX_SINIRI} bayt kesildi)")
    return satirlar


def main(argv=None):
    ap = argparse.ArgumentParser(description="HD2018 ağ kaydını PTS için özetler")
    ap.add_argument("dosya", help="pktmon etl2pcap ile üretilen .pcapng")
    ap.add_argument("--kart-mac", nargs="+", help="LED kart(lar)ının MAC adresi (PTS > LED Paneller > Panel bağlantısı)")
    ap.add_argument("--parola-gizle", action="store_true", help="HD2018'e girilen parolayı sor ve çıktıda kapat")
    ap.add_argument("--en-fazla", type=int, default=150)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    kart = [mac_normalle(m) for m in a.kart_mac or ()]
    gizle = None
    if a.parola_gizle:
        parola = getpass.getpass("HD2018'e girdiğiniz parola (ekranda görünmez): ")
        gizle = parola.encode("utf-8") if parola else None
    satirlar = ozetle(paketleri_oku(a.dosya), kart, gizle, a.en_fazla)
    cikti = os.path.splitext(a.dosya)[0] + "_ozet.txt"
    with open(cikti, "w", encoding="utf-8") as f:
        f.write("\n".join(satirlar) + "\n")
    print("\n".join(satirlar))
    print(f"\nÖzet kaydedildi: {cikti}  ({os.path.getsize(cikti) // 1024 + 1} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
