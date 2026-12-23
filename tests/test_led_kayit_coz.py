"""araclar/led_kayit_coz.py: HD2018 kaydından yalnız kartla ilgili paketleri özetler (2026-12)."""
import importlib.util
import os
import struct

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("led_kayit_coz", os.path.join(KOK, "araclar", "led_kayit_coz.py"))
lk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lk)

PC_MAC = bytes.fromhex("aabbccddeeff")
KART_MAC = bytes.fromhex("001a2b3c4d5e")
KAMERA_MAC = bytes.fromhex("0011223344aa")
YAYIN = b"\xff" * 6


def _ip(s):
    return bytes(int(x) for x in s.split("."))


def _cerceve(kmac, hmac, kip, hip, proto, kport, hport, yuk):
    if proto == "UDP":
        l4 = struct.pack(">HHHH", kport, hport, 8 + len(yuk), 0) + yuk
        no = 17
    else:
        l4 = struct.pack(">HHIIBBHHH", kport, hport, 1, 1, 5 << 4, 0x18, 1024, 0, 0) + yuk
        no = 6
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(l4), 0, 0, 64, no, 0, _ip(kip), _ip(hip)) + l4
    return hmac + kmac + b"\x08\x00" + ip + b"\x00" * 6   # Ethernet dolgusu da olsun


def _pcapng(cerceveler):
    def blok(tip, govde):
        govde += b"\x00" * (-len(govde) % 4)
        return struct.pack("<II", tip, len(govde) + 12) + govde + struct.pack("<I", len(govde) + 12)
    veri = blok(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    veri += blok(1, struct.pack("<HHI", 1, 0, 0) + struct.pack("<HHB3x", 9, 1, 6) + struct.pack("<HH", 0, 0))
    for n, c in enumerate(cerceveler):
        ts = 1_700_000_000_000_000 + n * 250_000
        veri += blok(6, struct.pack("<IIIII", 0, ts >> 32, ts & 0xFFFFFFFF, len(c), len(c)) + c)
    return veri


def _ornek():
    arama = b"HDSEARCH\x01\x02"
    return [
        _cerceve(PC_MAC, YAYIN, "172.17.1.239", "255.255.255.255", "UDP", 50000, 9999, arama),
        _cerceve(PC_MAC, YAYIN, "172.17.1.239", "172.17.1.255", "UDP", 50001, 137, b"NETBIOS"),        # gürültü
        _cerceve(KART_MAC, PC_MAC, "169.254.10.20", "172.17.1.239", "UDP", 9999, 50000, b"CARD\x00\x1a"),
        _cerceve(PC_MAC, YAYIN, "172.17.1.239", "255.255.255.255", "UDP", 50000, 9999, arama),        # tekrar
        _cerceve(PC_MAC, KART_MAC, "172.17.1.239", "172.17.1.224", "TCP", 51000, 6101,
                 b"HT\x00\x1b\x01\x2d\x19" + bytes(40)),                                               # PTS yazımı
        _cerceve(PC_MAC, KAMERA_MAC, "172.17.1.239", "172.17.1.71", "TCP", 52000, 554, b"RTSP gizli"),  # ilgisiz
        _cerceve(PC_MAC, KART_MAC, "172.17.1.239", "169.254.10.20", "TCP", 51001, 6101,
                 b"HT\x00\x1b\x00\x30\x55SETIP" + bytes([172, 17, 1, 224]) + b"parola88"),
    ]


def test_yalniz_kartla_ilgili_ve_yayin_paketleri_ozetlenir(tmp_path):
    yol = tmp_path / "hd2018.pcapng"
    yol.write_bytes(_pcapng(_ornek()))
    metin = "\n".join(lk.ozetle(lk.paketleri_oku(str(yol)), lk.mac_normalle("00-1A-2B-3C-4D-5E")))
    assert "Toplam paket: 7, seçilen: 4" in metin and "bilinen ekran yazımı (gösterilmedi): 1" in metin
    assert "UDP 172.17.1.239:50000 -> 255.255.255.255:9999" in metin and "2 paket, 1 farklı içerik" in metin
    assert "yüksüz bağlantı paketi: 0" in metin and "[Huidu HT komut 0x55]" in metin
    assert "UDP 169.254.10.20:9999 -> 172.17.1.239:50000" in metin
    assert "(aynı içerik: #1)" in metin
    assert b"SETIP".hex() in metin and "ac1101e0" in metin
    assert b"RTSP".hex() not in metin and b"NETBIOS".hex() not in metin   # kamera ve gürültü dışarıda


def test_birden_fazla_kart_mac(tmp_path, capsys):
    """Sahada iki kart (Nizamiye, Lojman) aynı kayıtta: ikisinin trafiği de seçilir."""
    yol = tmp_path / "k.pcapng"
    yol.write_bytes(_pcapng(_ornek()))
    assert lk.main([str(yol), "--kart-mac", "60:00:22:01:40:00", "00-1A-2B-3C-4D-5E"]) == 0
    cikti = capsys.readouterr().out
    assert "seçilen: 4" in cikti and "00:1a:2b:3c:4d:5e, 60:00:22:01:40:00" in cikti


def test_sahadaki_gurultu_ayiklanir_ve_hd2018_aramasi_etiketlenir(tmp_path):
    """İlk saha kaydı (2026-12): HD2018 araması (UDP 5101->6101, komut 0x1B), Ubiquiti duyuruları,
    IP'siz şifreli yayınlar ve PTS'nin yüksüz TCP paketleri."""
    arama = bytes.fromhex("4854001b00281b0000000000000000000000000000000000000002000ac70706890000010e0272aa")
    cerceveler = [
        _cerceve(PC_MAC, YAYIN, "172.17.1.239", "172.17.1.255", "UDP", 5101, 6101, arama),
        _cerceve(bytes.fromhex("e43883bcc364"), YAYIN, "169.254.195.100", "255.255.255.255", "UDP", 52045, 10002, b"\x01\x06LiteBeam"),
        _cerceve(bytes.fromhex("105f026c886e"), YAYIN, "0.0.0.0", "0.0.0.0", "UDP", 50003, 21760, b"##dest:all#type:crypto#U2Fs"),
        _cerceve(KART_MAC, PC_MAC, "64.100.1.32", "172.17.1.254", "TCP", 0, 64806, b""),
    ]
    yol = tmp_path / "k.pcapng"
    yol.write_bytes(_pcapng(cerceveler))
    metin = "\n".join(lk.ozetle(lk.paketleri_oku(str(yol)), lk.mac_normalle("00-1A-2B-3C-4D-5E")))
    assert "seçilen: 2" in metin and "yüksüz bağlantı paketi: 1" in metin
    assert "[Huidu HT komut 0x1B]" in metin and "LiteBeam" not in metin and "crypto" not in metin
    assert "64.100.1.32" not in metin   # yüksüz paket akış listesinde değil


def test_kart_mac_verilmezse_yayin_ve_yanitlari(tmp_path):
    yol = tmp_path / "k.pcapng"
    yol.write_bytes(_pcapng(_ornek()))
    metin = "\n".join(lk.ozetle(lk.paketleri_oku(str(yol))))
    assert "seçilen: 3" in metin and b"CARD".hex() in metin and b"SETIP".hex() not in metin


def test_parola_gizlenir_ve_cikti_dosyasi_yazilir(tmp_path, monkeypatch, capsys):
    yol = tmp_path / "hd2018.pcapng"
    yol.write_bytes(_pcapng(_ornek()))
    monkeypatch.setattr(lk.getpass, "getpass", lambda _: "parola88")
    assert lk.main([str(yol), "--kart-mac", "00:1a:2b:3c:4d:5e", "--parola-gizle"]) == 0
    ozet = (tmp_path / "hd2018_ozet.txt").read_text(encoding="utf-8")
    assert b"parola88".hex() not in ozet and (b"*" * 8).hex() in ozet and "kapatıldı" in ozet
    assert "Özet kaydedildi" in capsys.readouterr().out


def test_klasik_pcap_ve_hatali_dosya(tmp_path):
    c = _ornek()[0]
    yol = tmp_path / "k.pcap"
    yol.write_bytes(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1) + struct.pack("<IIII", 1, 0, len(c), len(c)) + c)
    assert "seçilen: 1" in "\n".join(lk.ozetle(lk.paketleri_oku(str(yol))))
    (tmp_path / "x.etl").write_bytes(b"\x00" * 64)
    try:
        list(lk.paketleri_oku(str(tmp_path / "x.etl")))
        assert False
    except ValueError as e:
        assert "etl2pcap" in str(e)
