const API = "";  // aynı sunucudan servis edildiği için boş bırakıldı
let sonKayitlarCache = [];

// ---------------------- PWA: "ana ekrana ekle" desteği (2026-09-27) ----------------------
// Panelin telefona kurulabilir (installable) bir PWA olarak çalışabilmesi için
// service worker kaydı. SW yalnızca statik kabuk dosyalarını (HTML/CSS/JS/ikon)
// önbelleğe alır -- kayıtlar/canlı izleme/auth gibi hiçbir güvenlik verisi
// SW'ye hiç uğramaz (bkz. sw.js'teki gerekçe). Kayıt başarısız olsa bile
// (ör. eski tarayıcı, güvenlik profili SW'yi engelliyor) uygulamanın normal
// çalışmasını hiçbir şekilde etkilemez -- panel her zaman SW'siz de tam
// işlevseldir, bu sadece "ana ekrana ekle" kurulabilirliği için bir katkı.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch((err) => {
      console.warn("PWA service worker kaydı başarısız (uygulama yine de normal çalışır):", err);
    });
  });
}

// ---------------------- Kurum markası (2026-10-23, ürünleştirme) ----------------------
// Kurum adı, logo ve iletişim bilgisi backend/marka.py'den (marka.json; yoksa
// TPAO). index.html'deki metinler varsayılanla aynı olduğu için yükleme
// sırasında görünür bir değişiklik olmaz; başka kurumda üzerlerine yazılır.
async function markaUygula() {
  let m;
  try {
    const r = await fetch(`${API}/marka`);
    if (!r.ok) return;
    m = await r.json();
  } catch { return; }
  document.title = m.uygulama_adi;
  document.querySelector('meta[name="apple-mobile-web-app-title"]')?.setAttribute("content", m.kisa_ad);
  document.querySelectorAll("[data-marka]").forEach(el => {
    const deger = m[el.dataset.marka];
    if (typeof deger === "string") el.textContent = deger;
  });
  document.querySelectorAll("[data-marka-logo]").forEach(img => {
    img.alt = m.logo_alt;
    if (m.logo_url) img.src = `${API}${m.logo_url}`;
  });
  const i = m.iletisim || {};
  const satiriAyarla = (el, metin) => el.closest(".contact-row")?.classList.toggle("d-none", !metin);
  document.querySelectorAll("[data-marka-tel]").forEach(a => {
    a.href = `tel:${i.telefon_uri || ""}`; a.textContent = i.telefon || ""; satiriAyarla(a, i.telefon);
  });
  document.querySelectorAll("[data-marka-dahili]").forEach(el => { el.textContent = i.dahili || ""; satiriAyarla(el, i.dahili); });
  document.querySelectorAll("[data-marka-eposta]").forEach(a => {
    a.href = `mailto:${i.eposta || ""}`; a.textContent = i.eposta || ""; satiriAyarla(a, i.eposta);
  });
}
markaUygula();

// manifest.json'daki "shortcuts" (Kontrol Merkezi / Son Geçişler / Kayıtlar)
// ve PWA start_url'i "/?ekran=..." sorgu parametresiyle belirli bir sekmeyi
// açar -- örn. yönetici telefonun ana ekranındaki kısayoldan doğrudan
// "Kontrol Merkezi" özetine düşer, her seferinde varsayılan "Canlı İzleme"
// sekmesinden elle gezinmesi gerekmez. Normal (parametresiz) girişte hiçbir
// şey değişmez, varsayılan sekme aynı kalır.
const _PWA_EKRAN_HEDEFLERI = {
  kontrol: "#kontrol-sekme",
  panel: "#panel-sekme",
  kayitlar: "#kayitlar-sekme",
};

function _pwaKisaYolunuUygula() {
  const ekran = new URLSearchParams(location.search).get("ekran");
  const hedef = _PWA_EKRAN_HEDEFLERI[ekran];
  if (hedef) sekmeAc(hedef);
}

// ---------------------- KÜRESEL HATA YAKALAYICI (2026-09-20) ----------------------
// Backend'in "sıfır sessiz hata" ilkesi (küresel exception handler'lar,
// hemen hemen her uçta try/except + loglama) frontend'de KARŞILIKSIZDI: bir
// render/olay-işleyici fonksiyonundaki yakalanmamış bir hata, yalnızca
// tarayıcı konsoluna (geliştiricinin açıp baktığı yere) düşüp kullanıcıya
// HİÇ görünmeden kayboluyordu. Güvenlik masasındaki bir kullanıcı devtools
// konsolunu asla açmaz, bu yüzden "ekranda bir şey güncellenmiyor ama neden
// bilmiyorum" türü şikayetlerin kök nedeni hiç görünür olmuyordu -- bu, geniş
// kapsamlı bir kod denetiminde tespit edilen en büyük "sessiz hata"
// asimetrisiydi. Artık yakalanmamış HER hata en azından bir toast ile
// bildiriliyor; art arda patlayan bir döngü toast'u spam'lemesin diye
// 10 saniyede bir ile sınırlanıyor. `toastGoster` bu dosyada daha aşağıda
// tanımlı ama fonksiyon bildirimleri JS'te hoisted olduğu için burada
// (dosyanın en başında) çağrılması güvenlidir.
let _sonKuresekHataToastZamani = 0;

function _kuresekHataBildir(mesaj) {
  console.error(mesaj);
  const simdi = Date.now();
  if (simdi - _sonKuresekHataToastZamani < 10000) return;  // spam koruması
  _sonKuresekHataToastZamani = simdi;
  try {
    toastGoster(
      "Beklenmeyen bir arayüz hatası oluştu. Sorun sürerse sayfayı yenileyin veya sistem yöneticisine bildirin.",
      "hata",
    );
  } catch {
    // toastGoster'ın kendisi (örn. DOM/Bootstrap henüz hazır değilse)
    // çağrılamıyorsa sessizce vazgeç -- konsola zaten yukarıda yazıldı.
  }
}

window.addEventListener("error", (olay) => {
  // Kaynak yükleme hataları (örn. başarısız bir <img>) da bu olayı tetikler
  // ama bunlarda `error` alanı hep null'dur -- yalnızca GERÇEK JS
  // hatalarını (script çalışırken fırlatılan) ele alıyoruz.
  if (!olay.error) return;
  _kuresekHataBildir(`Yakalanmamış hata: ${olay.message}`);
});

window.addEventListener("unhandledrejection", (olay) => {
  const sebep = olay.reason;
  const mesaj = sebep instanceof Error ? sebep.message : String(sebep);
  _kuresekHataBildir(`Yakalanmamış promise reddi: ${mesaj}`);
});

// ---------------------- ROL BAZLI ARAYÜZ (RBAC) ----------------------
// Backend'deki _rol_dogrula() politikasıyla birebir eşleşir (backend/main.py).
// izleyici: salt okunur | operatör: günlük işlemler | yonetici: tam yetki
// "sakin" bilinçli olarak -1: panel personeli hiyerarşisinin (izleyici/
// operatör/yönetici) DIŞINDadır, bu yüzden hiçbir data-rol-min eşiğini
// (en düşüğü "izleyici"=0 dahil) hiç sağlamamalı -- normalde sakin girişinde
// zaten authBasarili() erken dönüp rolBazliArayuzuUygula()'yı hiç
// çağırmıyor (bkz. sakinModunuBaslat), ama bu satır ek bir güvenlik katmanı.
// "güvenlik" (Güvenlik Personeli) bilinçli olarak "operatör" ile AYNI
// seviyede (1): görünürlük/yetki açısından ikisi birebir aynıdır (bkz.
// backend/main.py::_rol_dogrula'daki eşdeğerlik notu) -- TEK farkı kayıtlar
// listesinin kendi vardiya saatleriyle filtrelenmesi olup bu FİLTRE backend
// tarafından uygulanır, frontend'de ayrı bir rol seviyesi gerektirmez.
const ROL_SEVIYE = { sakin: -1, izleyici: 0, "operatör": 1, "güvenlik": 1, yonetici: 2 };
let mevcutRol = null;

function rolYeterli(minRol) {
  return (ROL_SEVIYE[mevcutRol] ?? 0) >= (ROL_SEVIYE[minRol] ?? 0);
}

function rolBazliArayuzuUygula() {
  document.querySelectorAll("[data-rol-min]").forEach(el => {
    const izinli = rolYeterli(el.dataset.rolMin);
    if (el.dataset.rolDavranis === "gizle") {
      el.classList.toggle("d-none", !izinli);
      return;
    }
    if (el.tagName === "FORM") {
      el.querySelectorAll("input, select, textarea, button").forEach(f => { f.disabled = !izinli; });
    } else {
      el.disabled = !izinli;
    }
  });
  // "Güvenlik Personeli Vardiya Filtresi" (bkz. README, 2026-09-18): kayıtlar
  // listesinin backend tarafından SESSİZCE kısaltılması yerine, güvenlik
  // rolündeki kullanıcıya bunun neden olduğu Kayıtlar sekmesinde açıkça
  // belirtilir -- data-rol-min mekanizması yalnızca "en az X rolü" gizleyip/
  // kilitleyebildiği için (tam tersi: "SADECE X rolünde göster" değil) bu
  // banner ayrıca burada, doğrudan mevcutRol karşılaştırmasıyla yönetiliyor.
  const guvenlikBanner = document.getElementById("guvenlikVardiyaBilgisi");
  if (guvenlikBanner) guvenlikBanner.classList.toggle("d-none", mevcutRol !== "güvenlik");
  if (mevcutRol === "güvenlik") guvenlikVardiyaDurumunuGuncelle();
}

// Kullanıcı bazlı ekran kısıtlaması (2026-10-23): yönetici bir hesaba yalnız
// seçtiği ekranları verebilir (bkz. models.Kullanici.ekran_listesi). Bu yalnız
// görünürlüktür; asıl yetki rol ile backend'de (_rol_dogrula) denetlenir.
// Anahtarlar schemas.EKRANLAR ile aynı.
const EKRAN_ADLARI = {
  canli: "Canlı İzleme", kontrol: "Kontrol Merkezi", panel: "Son Geçişler", iceride: "İçerideki Araçlar",
  nobet: "Nöbet Defteri", kayitlar: "Geçiş Kayıtları", kisiler: "Kişiler", karaliste: "Kara Liste", resmi: "Resmi Araçlar",
  kapi: "Kapı Modu", kamera: "Kameralar", bariyer: "Bariyer", site: "Site / Nokta", bildirim: "Bildirimler",
  led: "LED", kullanicilar: "Kullanıcılar", test: "Test", lisans: "Lisans", sistem: "Sistem / Log",
  denetim: "Denetim Kayıtları", iletisim: "İletişim / Arıza",
};
let mevcutEkranlar = null; // null = rolün tüm ekranları

function _ekranIzinli(ekran) {
  return !Array.isArray(mevcutEkranlar) || mevcutEkranlar.includes(ekran);
}

function ekranKisitlamasiUygula() {
  const sekmeAdi = hedef => (hedef || "").replace(/^#/, "").replace(/-sekme$/, "");
  document.querySelectorAll('[data-bs-target$="-sekme"], [data-target$="-sekme"]').forEach(el => {
    const ekran = sekmeAdi(el.dataset.bsTarget || el.dataset.target);
    if (!(ekran in EKRAN_ADLARI)) return;
    (el.closest("li.nav-item") || el).classList.toggle("ekran-gizli", !_ekranIzinli(ekran));
  });
  document.querySelectorAll('[onclick="gorunumDegistir(\'kapi\')"]').forEach(el => el.classList.toggle("ekran-gizli", !_ekranIzinli("kapi")));
  // Altındaki bağlantıların hepsi gizlenen kenar çubuğu başlıkları da gizlenir.
  document.querySelectorAll(".pts-sidebar .sidebar-section-label").forEach(baslik => {
    let el = baslik.nextElementSibling, gorunur = false;
    while (el && !el.classList.contains("sidebar-section-label")) {
      if (el.classList.contains("side-link") && !el.classList.contains("ekran-gizli")) gorunur = true;
      if (el.classList.contains("side-grup") && el.querySelector(".side-link:not(.ekran-gizli)")) gorunur = true;
      el = el.nextElementSibling;
    }
    baslik.classList.toggle("ekran-gizli", !gorunur);
  });
  const aktif = document.querySelector("#anaSekme .nav-link.active");
  if (aktif && aktif.closest(".ekran-gizli")) {
    const ilk = document.querySelector('#anaSekme li.nav-item:not(.ekran-gizli):not(.d-none) .nav-link');
    if (ilk) sekmeAc(ilk.dataset.bsTarget);
  }
}

function sekmeAc(target) {
  const sekme = document.querySelector(`[data-bs-target="${target}"]`);
  if (sekme && window.bootstrap) bootstrap.Tab.getOrCreateInstance(sekme).show();
  document.querySelectorAll(".side-link").forEach(link => link.classList.toggle("active", link.dataset.target === target));
}

document.querySelectorAll("[data-target]").forEach(link => link.addEventListener("click", () => sekmeAc(link.dataset.target)));
// 2026-11-02: üstteki sekme çubuğu gizlendi; sekme hangi yoldan açılırsa açılsın
// (kart tıklaması, bildirim, ekran kısıtlaması) sol menüde doğru satır seçili kalsın.
document.getElementById("anaSekme")?.addEventListener("shown.bs.tab", (e) => {
  const hedef = e.target.dataset.bsTarget;
  document.querySelectorAll(".side-link[data-target]").forEach(link => link.classList.toggle("active", link.dataset.target === hedef));
  // Yönetim paneli (2026-11-02): açık sayfa bir yönetim ekranıysa panel görünümü, günlük
  // ekransa güvenlik görünümü; Destek sayfaları görünümü değiştirmez.
  if (document.querySelector(`#yonetimGrubu .side-link[data-target="${hedef}"]`)) _yonetimGorunumu(true);
  else if (document.querySelector(`.side-link.gunluk-oge[data-target="${hedef}"]`)) { _yonetimGorunumu(false); _sonGunlukSekme = hedef; }
  if (hedef === "#yonetim-sekme") yonetimGenelBakisYukle();
  sayfaBasligiGuncelle(hedef);
});

let _sonGunlukSekme = "#kontrol-sekme";
function _yonetimGorunumu(acik) {
  document.body.classList.toggle("yonetim-modu", acik);
  const d = document.getElementById("yonetimGecisDugme");
  if (d) d.innerHTML = acik ? '<i class="bi bi-shield-check"></i> <span>Güvenlik ekranı</span>' : '<i class="bi bi-gear"></i> <span>Yönetim Paneli</span>';
}
function yonetimModu() {
  sekmeAc(document.body.classList.contains("yonetim-modu") ? _sonGunlukSekme : "#yonetim-sekme");
}

// Yönetim Genel Bakış: her kutu bir parçanın durumu; durum rengi iyi / uyarı / sorun.
async function yonetimGenelBakisYukle() {
  const izgara = document.getElementById("ygIzgara");
  if (!izgara) return;
  const al = yol => apiCagir(yol).catch(() => null);
  const [saglik, lisans, merkez, bildirim, kullanicilar, denetim, yazilim, perf] = await Promise.all([
    al("/saglik"), al("/lisans"), al("/merkez-izleme"), al("/bildirim/ayarlar"), al("/kullanicilar"), al("/denetim-kayitlari?limit=6"),
    al("/yazilim-guncellemeleri"), al("/performans")]);
  const kutu = (hedef, ikon, baslik, deger, alt, durum) => `<button type="button" class="yg-kutu ${durum}" data-yg-hedef="${hedef}">
      <span class="yg-ikon"><i class="bi ${ikon}"></i></span><span class="yg-metin"><small>${baslik}</small><b>${deger}</b><span>${alt}</span></span>
      <i class="bi bi-chevron-right yg-ok"></i></button>`;
  const k = [];
  if (saglik) {
    const kam = saglik.kameralar || {};
    if (!kam.aktif) k.push(kutu("#kamera-sekme", "bi-camera-video", "Kameralar", "Yok", "açık kamera tanımlı değil", "uyari"));
    else k.push(kutu("#kamera-sekme", "bi-camera-video", "Kameralar", `${kam.calisan} / ${kam.aktif}`,
      kam.calisan < kam.aktif ? `${kam.aktif - kam.calisan} kamera görüntü vermiyor` : "hepsi çalışıyor",
      kam.calisan < kam.aktif ? "sorun" : "iyi"));
    const disk = saglik.disk_yuzde;
    k.push(kutu("#sistem-sekme", "bi-hdd", "Disk", disk == null ? "-" : `%${Math.round(disk)}`, "en dolu disk",
      disk >= 90 ? "sorun" : disk >= 80 ? "uyari" : "iyi"));
    const y = saglik.son_yedek_saat;
    k.push(kutu("#sistem-sekme", "bi-archive", "Son yedek", y == null ? "yok" : y < 1 ? "1 saatten yeni" : y < 48 ? `${Math.round(y)} saat önce` : `${Math.round(y / 24)} gün önce`,
      "otomatik yedek", y == null ? "uyari" : y > 72 ? "sorun" : y > 36 ? "uyari" : "iyi"));
    if (saglik.sertifika_kalan_gun != null) k.push(kutu("#sistem-sekme", "bi-shield-lock", "HTTPS sertifikası", `${saglik.sertifika_kalan_gun} gün`, "kalan süre",
      saglik.sertifika_kalan_gun <= 14 ? "uyari" : "iyi"));
  }
  if (lisans) k.push(kutu("#lisans-sekme", "bi-key", "Lisans", !lisans.aktif ? "Pasif" : lisans.kalan_gun != null ? `${lisans.kalan_gun} gün` : "Aktif",
    lisans.aktif ? `${lisans.kamera_limiti || "-"} kamera hakkı` : "kamera eklemek için lisans gerekli",
    !lisans.aktif ? "sorun" : lisans.kalan_gun != null && lisans.kalan_gun <= 30 ? "uyari" : "iyi"));
  if (bildirim) {
    const aktif = bildirim.filter(b => b.aktif !== false).length;
    k.push(kutu("#bildirim-sekme", "bi-bell", "Bildirimler", `${aktif} kanal`, aktif ? "Telegram / e-posta / webhook" : "hiç bildirim tanımlı değil", aktif ? "iyi" : "uyari"));
  }
  if (merkez) k.push(kutu("#sistem-sekme", "bi-broadcast", "Merkezi izleme", !merkez.aktif ? "Kapalı" : merkez.son_hata ? "Gönderilemiyor" : "Bağlı",
    merkez.aktif && merkez.son_basarili ? `son gönderim ${new Date(merkez.son_basarili).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" })}` : "bakım firmasına sağlık bilgisi",
    !merkez.aktif ? "notr" : merkez.son_hata ? "sorun" : "iyi"));
  if (perf) {
    const s = perf.sorunlar || [];
    k.push(kutu("#sistem-sekme", "bi-activity", "Performans", !perf.son ? "Ölçülüyor" : s.length ? "Sorun var" : "Normal",
      s.length ? s[0].mesaj.slice(0, 60) : perf.son ? `sayfa yanıtı ${perf.son.istek_p95_ms ?? "-"} ms · veritabanı ${perf.son.veritabani_ms ?? "-"} ms` : "ilk ölçüm 1 dk içinde",
      !perf.son ? "notr" : s.length ? "sorun" : "iyi"));
  }
  if (yazilim) {
    const t = yazilim.tarama;
    const rozet = document.getElementById("yazilimAcikRozet");
    if (rozet) { const _n = (t?.acik_paket || 0) - (t?.tutulan_acik_paket || 0); rozet.textContent = _n || ""; rozet.classList.toggle("d-none", !_n); }
    k.push(kutu("#guncelleme-sekme", "bi-arrow-up-circle", "Yazılım güncellemeleri",
      !t ? "Taranmadı" : t.acik_paket - (t.tutulan_acik_paket || 0) ? `${t.acik_paket - (t.tutulan_acik_paket || 0)} açık` : t.acik_paket ? "Sabitlenmiş" : "Güncel",
      !t ? "kütüphane güvenlik taraması" : `son tarama ${new Date(t.zaman).toLocaleDateString("tr-TR")}`,
      !t ? "uyari" : t.acik_paket - (t.tutulan_acik_paket || 0) ? "sorun" : t.acik_paket ? "uyari" : "iyi"));
  }
  if (kullanicilar) k.push(kutu("#kullanicilar-sekme", "bi-people", "Kullanıcılar", `${kullanicilar.filter(u => u.aktif).length} hesap`,
    `${kullanicilar.filter(u => u.rol === "yonetici" && u.aktif).length} yönetici`, "notr"));
  izgara.innerHTML = k.join("");
  const uyarilar = (saglik?.uyarilar || []);
  document.getElementById("ygUyarilar").innerHTML = uyarilar.length
    ? `<div class="yg-uyari"><i class="bi bi-exclamation-triangle-fill"></i><div><b>Dikkat:</b> ${uyarilar.map(escapeHtml).join(" · ")}</div></div>`
    : '<div class="yg-uyari iyi"><i class="bi bi-check-circle-fill"></i><div>Sistem sağlıklı: veritabanı, kameralar, disk ve yedek sorunsuz.</div></div>';
  const ad = { kullanici_olustur: "Kullanıcı eklendi", kullanici_sil: "Kullanıcı silindi", sistem_ayarlari: "Sistem ayarları değişti", lisans_aktivasyon: "Lisans girildi",
    kamera_sil: "Kamera silindi", merkez_izleme_ayar: "Merkezi izleme ayarı" };
  document.getElementById("ygDenetim").innerHTML = (denetim || []).map(d => `<li><span class="yg-zaman">${escapeHtml(tarihFormatla(d.zaman))}</span>
      <span><b>${escapeHtml(ad[d.eylem] || d.eylem.replace(/_/g, " "))}</b> · ${escapeHtml(d.kullanici_adi)}<small>${escapeHtml((d.aciklama || "").slice(0, 120))}</small></span></li>`).join("")
    || '<li class="text-muted small p-3">Henüz kayıt yok.</li>';
}
document.getElementById("ygIzgara")?.addEventListener("click", e => {
  const kutu = e.target.closest("[data-yg-hedef]");
  if (kutu) sekmeAc(kutu.dataset.ygHedef);
});

// Sayfa başlığı (2026-11-02): üstteki sekme çubuğu yerine her ekranın adı ve ne işe yaradığı.
const SAYFA_BASLIKLARI = {
  "#canli-sekme": ["Canlı İzleme", "Kamera görüntüleri ve son geçişler"],
  "#kontrol-sekme": ["Kontrol Merkezi", "Bugünün özeti ve dikkat gerektirenler"],
  "#panel-sekme": ["Son Geçişler", "Tüm giriş ve çıkışlar, en yeniden eskiye"],
  "#iceride-sekme": ["İçerideki Araçlar", "Şu an tesiste bulunan araçlar"],
  "#nobet-sekme": ["Nöbet Defteri", "Vardiya devir notları ve beklenen ziyaretçiler"],
  "#kayitlar-sekme": ["Geçiş Kayıtları", "Geçmiş geçişleri arayın, süzün ve dışa aktarın"],
  "#kisiler-sekme": ["Kişiler ve Araçlar", "Personel, abone, alt işveren ve araçları"],
  "#karaliste-sekme": ["Kara Liste", "Girişi engellenen ya da izlenen araçlar"],
  "#resmi-sekme": ["Resmi Araçlar", "Kurum araçları ve görev emirleri"],
  "#yonetim-sekme": ["Genel Bakış", "Sistemin her parçasının durumu; bir kutuya basınca ilgili ayar açılır", "Yönetim Paneli"],
  "#kamera-sekme": ["Kameralar", "Kamera bağlantıları, okuma kalitesi ve gece mutabakatı", "Yönetim Paneli"],
  "#bariyer-sekme": ["Bariyerler", "Bariyer bağlantıları ve kapı kutuları", "Yönetim Paneli"],
  "#bildirim-sekme": ["Bildirimler", "Telegram, e-posta ve webhook bildirimleri", "Yönetim Paneli"],
  "#lisans-sekme": ["Lisans", "Lisans durumu ve açık modüller", "Yönetim Paneli"],
  "#led-sekme": ["LED Paneller", "Kapıdaki LED panellerin bağlantısı ve yazıları", "Yönetim Paneli"],
  "#site-sekme": ["Site ve Erişim Noktaları", "Siteler, nizamiyeler ve kameraların bağlı olduğu noktalar", "Yönetim Paneli"],
  "#kullanicilar-sekme": ["Kullanıcılar", "Hesaplar, roller ve ekran yetkileri", "Yönetim Paneli"],
  "#sistem-sekme": ["Sistem", "Sistem durumu, ayarlar, yedek ve uygulama kayıtları", "Yönetim Paneli"],
  "#guncelleme-sekme": ["Yazılım Güncellemeleri", "Kütüphanelerdeki güvenlik açıkları ve güncellemeler", "Yönetim Paneli"],
  "#denetim-sekme": ["Denetim Kayıtları", "Kim, ne zaman, neyi değiştirdi", "Yönetim Paneli"],
  "#test-sekme": ["Elle Kayıt", "Deneme amaçlı ya da kameranın göremediği bir geçişi elle girin", "Yönetim Paneli"],
  "#iletisim-sekme": ["İletişim ve Arıza Bildirimi", "Destek ekibine ulaşın"],
};
// Sayfanın kendi düğmeleri (ör. Ziyaretçi Girişi, Yenile) başlığın sağına taşınır; sayfadan
// çıkınca yerine döner (düğmeler ve olayları aynı kalır, kopyalanmaz).
let _eylemKaynak = null, _eylemDugum = null;
function _sayfaEylemleriniTasi(hedef) {
  const yuva = document.getElementById("sayfaEylem");
  if (!yuva) return;
  if (_eylemDugum && _eylemKaynak) _eylemKaynak.appendChild(_eylemDugum);
  _eylemDugum = _eylemKaynak = null;
  const kaynak = document.querySelector(`${hedef} > .dashboard-heading`);
  const dugum = kaynak?.firstElementChild;
  if (dugum) { yuva.appendChild(dugum); _eylemKaynak = kaynak; _eylemDugum = dugum; }
}
function sayfaBasligiGuncelle(hedef) {
  _sayfaEylemleriniTasi(hedef);
  const b = SAYFA_BASLIKLARI[hedef];
  if (!b) return;
  document.getElementById("sayfaAdi").textContent = b[0];
  document.getElementById("sayfaAciklama").textContent = b[1];
  const yol = document.getElementById("sayfaYol");
  yol.textContent = b[2] || "";
  yol.hidden = !b[2];
  document.title = `${b[0]} · ${document.title.split(" · ").pop()}`;
}

// YÖNETİM grubu (2026-11-02): açık/kapalı durumu bu tarayıcıda hatırlanır.
function yonetimGrubuAyarla(acik) {
  const grup = document.getElementById("yonetimGrubu");
  if (!grup) return;
  if (acik === undefined) acik = !grup.classList.contains("acik");
  grup.classList.toggle("acik", acik);
  document.querySelector(".side-grup-baslik")?.setAttribute("aria-expanded", String(acik));
  try { localStorage.setItem("pts_yonetim_acik", acik ? "1" : "0"); } catch (e) { /* tarayıcı izin vermiyor */ }
}
(function () {
  let acik = false;
  try { acik = localStorage.getItem("pts_yonetim_acik") === "1"; } catch (e) { /* yok */ }
  yonetimGrubuAyarla(acik);
})();

// GÜVENLİK: plaka numarası gibi kullanıcı/kamera kaynaklı metinleri asla
// `onclick="fonksiyon('${deger}')"` biçiminde bir HTML attribute'u içine JS
// string literali olarak GÖMME — tarayıcı attribute değerini JS'e vermeden
// ÖNCE HTML-decode ettiği için escapeHtml()'in eklediği `&#39;` gibi kaçışlar
// bu noktada işe yaramaz (decode edilip tekrar tek tırnak haline döner) ve
// değer içinde tek tırnak varsa JS string'inden çıkıp keyfi kod çalıştırabilir
// (stored XSS). Backend artık plaka_no'yu harf/rakam/boşluk dışındaki tüm
// karakterlerden arındırıyor (bkz. schemas.py::plaka_normalize) ama bu,
// SADECE bu alan için geçerli tek bir savunma katmanı; aynı hataya başka bir
// alanda tekrar düşülmesin diye burada da kök neden kapatılıyor: değer asla
// bir attribute'un İÇİNE JS kodu olarak gömülmüyor, yalnızca bir `data-*`
// attribute'unda düz veri olarak taşınıyor ve olay delegasyonuyla okunuyor.
document.addEventListener("click", (e) => {
  const analizEl = e.target.closest("[data-plaka-analiz]");
  if (analizEl) {
    plakaAnalizAc(analizEl.dataset.plakaAnaliz);
    return;
  }
  const karaEkleEl = e.target.closest("[data-kara-ekle]");
  if (karaEkleEl) {
    karaListeyeEkleModal(karaEkleEl.dataset.karaEkle);
    return;
  }
  // 2026-09-22 GERÇEK ÜRETİMDE BULUNAN HATA: Panel'deki "NİZAMİYE DURUMU"
  // kartlarına (bkz. nizamiyeSemasiniYukle) tıklayınca "Beklenmeyen bir arayüz
  // hatası oluştu" toast'ı çıkıyordu. Kök neden, o kartların eskiden
  // `onclick="document.querySelector('[data-target=\\"#canli-sekme\\"]')...`
  // biçiminde, JS template literal'i içinde \" ile kaçışlanmış bir inline
  // onclick üretmesiydi -- bu kaçış YALNIZCA JS string literalleri içinde
  // geçerlidir, HTML attribute değerleri İÇİNDE \" diye bir kaçış YOKTUR (HTML
  // bunun yerine &quot; kullanır). `innerHTML` bu diziyi HTML olarak
  // ayrıştırırken onclick attribute'u backslash'ten HEMEN ÖNCEKİ `"`de
  // kesiliyor, geriye `document.querySelector('[data-target=` gibi eksik/
  // sözdizimi hatalı bir JS gövdesi kalıyor -- tıklanınca bu, tam olarak
  // yakalanmamış bir hata olarak patlıyordu. Bu, dosyanın başındaki (satır
  // ~102) "kullanıcı/kamera verisini asla onclick="..." içine JS string'i
  // olarak gömme" uyarısıyla AYNI kök nedenin bir başka görünümü -- burada
  // gömülen veri kullanıcı girdisi değildi ama kaçışlama yine de HTML'de
  // GEÇERSİZDİ. Düzeltme: kartlar artık düz bir `data-gate-hedef` attribute'u
  // taşıyor, hedefe geçiş bu delege edilmiş tık dinleyicisi üzerinden (diğer
  // data-* örüntüleriyle aynı, güvenli yöntemle) yapılıyor.
  const gateEl = e.target.closest("[data-gate-hedef]");
  if (gateEl) {
    sekmeAc(gateEl.dataset.gateHedef);
    return;
  }
  // NOT (2026-09-17): burada eskiden `.thumb[data-goruntu-yolu]` seçiciydi.
  // Ancak korumaliGorselleriYukle() bir tabloyu doldurduktan HEMEN SONRA, o
  // görsel yüklenmeyi bile beklemeden `data-goruntu-yolu` attribute'unu DOM'dan
  // SİLİYOR (bkz. aşağısı) — yani bir kullanıcı fiziksel olarak tıklayana kadar
  // bu seçici zaten hiçbir şeye eşleşmiyordu. Küçük resimlere tıklayıp büyütme
  // özelliği UYGULAMANIN HER YERİNDE (Panel, Kayıtlar, Plaka Analizi) baştan
  // beri hiç çalışmamıştı. Artık kalıcı olan `.thumb`/`.zoomable-img`
  // sınıflarına göre eşleşiyor.
  const thumbEl = e.target.closest(".thumb, .zoomable-img");
  if (thumbEl) {
    buyukGorselAc(thumbEl);
  }
  // "Kaydı Düzenle" ekranındaki Hızlı Not Şablonları (2026-09-26 kullanıcı
  // isteği) -- yukarıdaki data-plaka-analiz/data-kara-ekle/data-gate-hedef ile
  // AYNI kalıp: şablonun kendi metnini bir onclick içine JS string'i olarak
  // gömmek yerine (kullanıcı verisi olmasa da tutarlılık için) sabit bir
  // sayısal indeks data-* attribute'unda taşınır, gerçek metin NOT_SABLONLARI
  // dizisinden okunur (bkz. aşağısı).
  const notSablonEl = e.target.closest("[data-not-sablon-index]");
  if (notSablonEl) {
    const sablon = NOT_SABLONLARI[Number(notSablonEl.dataset.notSablonIndex)];
    const notEl = document.getElementById("duzenleKayitNot");
    if (sablon && notEl) {
      notEl.value = notEl.value.trim() ? `${notEl.value.trim()}\n${sablon.metin}` : sablon.metin;
      notEl.focus();
    }
    return;
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " " && e.key !== "Spacebar") return;
  const thumbEl = e.target.closest && e.target.closest(".thumb, .zoomable-img");
  if (!thumbEl) return;
  e.preventDefault();
  buyukGorselAc(thumbEl);
});

// ERİŞİLEBİLİRLİK: küçük resim (thumbnail) önizlemeleri bir <img> üzerinde
// yalnızca `onclick` ile açılıyordu — bir <img> öntanımlı olarak klavyeyle
// odaklanamaz/tetiklenemez, yani klavye veya ekran okuyucu kullanan biri bu
// büyütülmüş görsele hiç erişemezdi. Şablonlarda artık `role="button"
// tabindex="0"` ekleniyor (bkz. panelYenile/kayıtlar tabloları ve
// olayModalGorsel); bu da o öğeleri Enter/Boşluk tuşuyla tetiklenebilir hale
// getiriyor.
//
// GÖRSEL BÜYÜTME (ZOOM/PAN) LIGHTBOX (2026-09-17): eskiden `window.open(imgEl.src)`
// yeni bir sekme açıyordu (blob: URL'leri için garip/tutarsız davranıyordu ve
// yakınlaştırma imkânı yoktu). Artık uygulama içinde, plakayı yakından
// görebilmek için yakınlaştırma/kaydırma (pan) destekli bir modal açılıyor.
let _gorselZoom = 1;
let _gorselPanX = 0;
let _gorselPanY = 0;
let _gorselSurukleniyor = false;
let _gorselSurukleBaslangic = { x: 0, y: 0, panX: 0, panY: 0 };
const GORSEL_ZOOM_MIN = 1;
const GORSEL_ZOOM_MAX = 6;
const GORSEL_ZOOM_ADIM = 0.5;

function _gorselTransformUygula() {
  const img = document.getElementById("gorselBuyutImg");
  if (!img) return;
  img.style.transform = `translate(${_gorselPanX}px, ${_gorselPanY}px) scale(${_gorselZoom})`;
  img.style.cursor = _gorselZoom > GORSEL_ZOOM_MIN ? (_gorselSurukleniyor ? "grabbing" : "grab") : "zoom-in";
  const yuzdeEl = document.getElementById("gorselBuyutYuzde");
  if (yuzdeEl) yuzdeEl.textContent = `${Math.round(_gorselZoom * 100)}%`;
}

// `odakX`/`odakY` verilirse (fare tekerleği ile yakınlaştırmada), imlecin
// altındaki nokta ekranda sabit kalacak şekilde pan orantılı olarak ölçeklenir.
function gorselZoomAyarla(yeniZoom, odakX, odakY) {
  const eskiZoom = _gorselZoom;
  _gorselZoom = Math.min(GORSEL_ZOOM_MAX, Math.max(GORSEL_ZOOM_MIN, yeniZoom));
  if (_gorselZoom === GORSEL_ZOOM_MIN) {
    _gorselPanX = 0;
    _gorselPanY = 0;
  } else if (typeof odakX === "number" && eskiZoom !== _gorselZoom) {
    const oran = _gorselZoom / eskiZoom;
    _gorselPanX = odakX - (odakX - _gorselPanX) * oran;
    _gorselPanY = odakY - (odakY - _gorselPanY) * oran;
  }
  _gorselTransformUygula();
}

function gorselZoomSifirla() {
  _gorselZoom = 1;
  _gorselPanX = 0;
  _gorselPanY = 0;
  _gorselTransformUygula();
}

let _buyukGorselBlobUrl = null;
let _buyukGorselIstekNo = 0;

function buyukGorselAc(imgEl) {
  if (!imgEl || !imgEl.src) return;
  const buyukImg = document.getElementById("gorselBuyutImg");
  if (!buyukImg) return;
  // Önce eldeki (küçük) görsel ANINDA gösterilir; kaynak bir küçük resimse
  // (bkz. korumaliGorselAta'nın `kucuk` notu) tam çözünürlüklü görsel arka
  // planda indirilip hazır olunca yerine konur -- plakayı okuyabilmek için
  // büyütmede tam çözünürlük gerekir.
  buyukImg.src = imgEl.src;
  gorselZoomSifirla();
  bootstrap.Modal.getOrCreateInstance(document.getElementById("gorselBuyutModal")).show();
  const tamAd = imgEl.dataset.tamGorsel;
  const token = sessionStorage.getItem("pts_token");
  if (!tamAd || !token) return;
  const istekNo = ++_buyukGorselIstekNo;
  fetch(`/goruntuler/${encodeURIComponent(tamAd)}`, { headers: { Authorization: `Bearer ${token}` } })
    .then(r => (r.ok ? r.blob() : null))
    .then(blob => {
      // Bu arada lightbox kapatıldıysa ya da başka bir görsel açıldıysa dokunma.
      if (!blob || istekNo !== _buyukGorselIstekNo || !buyukImg.getAttribute("src")) return;
      if (_buyukGorselBlobUrl) URL.revokeObjectURL(_buyukGorselBlobUrl);
      _buyukGorselBlobUrl = URL.createObjectURL(blob);
      buyukImg.src = _buyukGorselBlobUrl;
    })
    .catch(e => console.warn("Tam boyutlu görsel yüklenemedi:", e));
}

(function () {
  const modalEl = document.getElementById("gorselBuyutModal");
  const kapsayici = document.getElementById("gorselBuyutKapsayici");
  if (!modalEl || !kapsayici) return;

  // Modal kapanınca zoom/pan durumu ve src sıfırlanır ki bir sonraki açılışta
  // önceki görselin büyütülmüş hali bir an için görünmesin.
  modalEl.addEventListener("hidden.bs.modal", () => {
    gorselZoomSifirla();
    const img = document.getElementById("gorselBuyutImg");
    if (img) img.removeAttribute("src");
    _buyukGorselIstekNo++; // hâlâ inen tam boyutlu görsel geç gelirse yok sayılsın
    if (_buyukGorselBlobUrl) { URL.revokeObjectURL(_buyukGorselBlobUrl); _buyukGorselBlobUrl = null; }
  });

  // 2026-09-22: bkz. style.css'teki #gorselBuyutModal z-index notu -- bu
  // modal olay detayı/plaka geçmişi gibi ZATEN AÇIK olan başka bir modalin
  // içinden de açılabiliyor. CSS'teki yüksek z-index modalin KENDİSİNİ öne
  // çıkarır, ama Bootstrap'ın bu modal için oluşturduğu `.modal-backdrop`
  // AYRI bir elemandır ve varsayılan olarak hâlâ eski (1050) katmanda kalır
  // -- bu da alttaki (görünür) modalin (1055) üstünü örtemeyeceği anlamına
  // gelir. `shown.bs.modal` anında (backdrop DOM'a eklendikten SONRA) en son
  // eklenen backdrop'u (Bootstrap her zaman en sona ekler, yani bu modala
  // ait olan budur) bulup z-index'ini modalin kendisinin altına ama diğer
  // TÜM modal/backdrop'ların üstüne çekiyoruz.
  modalEl.addEventListener("shown.bs.modal", () => {
    const backdroplar = document.querySelectorAll(".modal-backdrop");
    const buBackdrop = backdroplar[backdroplar.length - 1];
    if (buBackdrop) buBackdrop.style.zIndex = "1071";
  });

  document.getElementById("gorselBuyutBtn")?.addEventListener("click", () => gorselZoomAyarla(_gorselZoom + GORSEL_ZOOM_ADIM));
  document.getElementById("gorselKucultBtn")?.addEventListener("click", () => gorselZoomAyarla(_gorselZoom - GORSEL_ZOOM_ADIM));
  document.getElementById("gorselSifirlaBtn")?.addEventListener("click", gorselZoomSifirla);

  kapsayici.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = kapsayici.getBoundingClientRect();
    const odakX = e.clientX - rect.left - rect.width / 2;
    const odakY = e.clientY - rect.top - rect.height / 2;
    gorselZoomAyarla(_gorselZoom + (e.deltaY < 0 ? GORSEL_ZOOM_ADIM : -GORSEL_ZOOM_ADIM), odakX, odakY);
  }, { passive: false });

  // Çift tık: yakınlaştırılmamışsa 2.5x'e yakınlaştır, yakınlaştırılmışsa sıfırla.
  kapsayici.addEventListener("dblclick", () => {
    gorselZoomAyarla(_gorselZoom > GORSEL_ZOOM_MIN ? GORSEL_ZOOM_MIN : 2.5);
  });

  kapsayici.addEventListener("pointerdown", (e) => {
    if (_gorselZoom <= GORSEL_ZOOM_MIN) return;
    _gorselSurukleniyor = true;
    _gorselSurukleBaslangic = { x: e.clientX, y: e.clientY, panX: _gorselPanX, panY: _gorselPanY };
    kapsayici.setPointerCapture(e.pointerId);
    _gorselTransformUygula();
  });
  kapsayici.addEventListener("pointermove", (e) => {
    if (!_gorselSurukleniyor) return;
    _gorselPanX = _gorselSurukleBaslangic.panX + (e.clientX - _gorselSurukleBaslangic.x);
    _gorselPanY = _gorselSurukleBaslangic.panY + (e.clientY - _gorselSurukleBaslangic.y);
    _gorselTransformUygula();
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach(evtAdi =>
    kapsayici.addEventListener(evtAdi, () => { _gorselSurukleniyor = false; _gorselTransformUygula(); })
  );
})();

// ---------------------- YARDIMCI FONKSİYONLAR ----------------------

function gorselAdiAl(yol) {
  // Windows ("\") ve Linux/Mac ("/") yol ayırıcılarının ikisini de destekler
  return yol.split(/[\\/]/).pop();
}

// GÜVENLİK: /goruntuler artık kimlik doğrulaması gerektiriyor (araç/sürücü
// görselleri KVKK kapsamında kişisel veridir — bkz. backend/main.py::gorsel_getir).
// `<img src="...">` Authorization header TAŞIYAMADIĞI için (canlı kamera
// akışında ve DB yedek indirmede olduğu gibi), görseller token'lı bir
// fetch() ile alınıp blob URL'ine çevrilerek gösteriliyor. Bir img elemanına
// önceden atanmış blob URL'i varsa, bellek sızıntısı olmasın diye önce
// serbest bırakılır (revokeObjectURL).
const _korumaliGorselBlobURLleri = new WeakMap();

// `kucuk` (2026-09-25, kullanıcı: "kayıtlarda araç arattığımda ... yavaş"):
// tablolar/kartlar/Plaka Analizi artık TAM kamera karesi (150-400 KB) yerine
// sunucudaki küçük resmi (~20 KB, bkz. backend/kucuk_gorsel.py) istiyor --
// 50 satırlık bir sayfa her yenilemede ~10-20 MB yerine ~1 MB. Tam boyutlu
// görsel yalnızca büyütülünce (buyukGorselAc) indiriliyor; bunun için
// görselin adı `data-tam-gorsel` olarak saklanıyor.
async function korumaliGorselAta(imgEl, goruntuYolu, kucuk = false) {
  if (!imgEl || !goruntuYolu) return;
  const token = sessionStorage.getItem("pts_token");
  if (!token) return;
  const ad = gorselAdiAl(goruntuYolu);
  if (kucuk) imgEl.dataset.tamGorsel = ad; else delete imgEl.dataset.tamGorsel;
  try {
    const yanit = await fetch(`/goruntuler/${encodeURIComponent(ad)}${kucuk ? "?kucuk=1" : ""}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!yanit.ok) return;
    const blob = await yanit.blob();
    const eskiUrl = _korumaliGorselBlobURLleri.get(imgEl);
    if (eskiUrl) URL.revokeObjectURL(eskiUrl);
    const url = URL.createObjectURL(blob);
    _korumaliGorselBlobURLleri.set(imgEl, url);
    imgEl.src = url;
  } catch (e) {
    console.error("Görsel yüklenemedi:", e);
  }
}

// Bir tabloyu innerHTML ile doldurduktan HEMEN SONRA çağrılır: içindeki tüm
// `data-goruntu-yolu` taşıyan (henüz src'siz) <img> etiketlerine korumalı
// görseli asenkron olarak atar.
function korumaliGorselleriYukle(kapsayici) {
  kapsayici.querySelectorAll("img[data-goruntu-yolu]").forEach(img => {
    korumaliGorselAta(img, img.dataset.goruntuYolu, true);
    img.removeAttribute("data-goruntu-yolu");
  });
}

// ---------------------- ARANABİLİR KİŞİ SEÇİMİ ----------------------
// 2026-09-22 kullanıcı isteği: kayıtlı kişi sayısı arttıkça (bkz. ekran
// görüntüsü, onlarca isim) "kişiye bağla" <select>'i içinde doğru kişiyi
// bulmak zorlaşıyor -- "kişi ismi yazınca kayıtlı kişilerin ismi öyle
// gözüksün" istendi. Tarayıcılar native <select>'te "yazarak filtrele"
// desteği sunmaz (yalnızca ilk harfe atlama yapılır); bu yüzden dört ayrı
// kişi-seçim <select>'inin (Ziyaretçi Girişi, Manuel Kayıt, Kaydı Düzenle,
// Yeni Kullanıcı) HİÇBİRİNİ yeniden yazmadan üzerlerine ortak, hafif bir
// "yazarak filtrele" katmanı ekleniyor: select'in hemen üstüne bir arama
// kutusu ekleniyor; yazıldıkça <option>'lar DOM'dan KALDIRILMIYOR (bu,
// zaten seçili bir değeri kaybettirebilir), yalnızca eşleşmeyenler `hidden`
// yapılıyor (tüm modern tarayıcılar <option hidden> öğesini dropdown'dan
// gizler) -- select'in kendi value/onchange davranışı ve onu kullanan
// mevcut kod hiç değişmeden çalışmaya devam eder.
function aramaliSecimEkle(selectEl) {
  if (!selectEl) return;
  let kutu = document.getElementById(selectEl.id + "AramaKutusu");
  if (!kutu) {
    kutu = document.createElement("input");
    kutu.type = "text";
    kutu.id = selectEl.id + "AramaKutusu";
    kutu.className = "form-control form-control-sm mb-1";
    kutu.placeholder = "İsim veya plaka ile ara...";
    kutu.setAttribute("aria-label", "Kişi ara");
    kutu.addEventListener("input", () => {
      const q = kutu.value.trim().toLocaleLowerCase("tr-TR");
      Array.from(selectEl.options).forEach(o => {
        // İlk "Kişiye bağlamadan..." / "Eşleştirme yok" seçeneği (value="")
        // filtreden bağımsız her zaman görünür kalır.
        o.hidden = !!o.value && q !== "" && !o.textContent.toLocaleLowerCase("tr-TR").includes(q);
      });
      // Filtre, o an seçili olan (artık gizlenmiş) bir seçeneği ekrandan
      // kaldırdıysa, kullanıcının görmediği bir kişiye bağlı kalınmasın diye
      // seçim boş seçeneğe çekilir.
      if (selectEl.selectedOptions[0]?.hidden) selectEl.value = "";
    });
    selectEl.parentNode.insertBefore(kutu, selectEl);
  }
  kutu.value = "";
  Array.from(selectEl.options).forEach(o => { o.hidden = false; });
}

function escapeHtml(deger) {
  // Kamera/kullanıcı kaynaklı verileri innerHTML'e basmadan önce kaçış karakterlerine çevirir (XSS önlemi).
  return String(deger ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// 2026-09-23 kullanıcı geri bildirimi (ekran görüntüsüyle): "kişi silmek
// istediğim zaman üstten böyle localhost:8000 gibi gelmesin normal ana
// ekrana kişi silinsin mi diye buton eklensin" -- tarayıcının yerleşik
// confirm() penceresi sitenin adresini ("localhost:8000 web sitesinin
// mesajı") gösteriyor ve uygulamanın geri kalanıyla görsel olarak hiç
// tutarlı değil. Bu, uygulamadaki (yalnızca Kişiler değil) TÜM silme/onay
// akışlarının paylaştığı tek bir sorun sınıfı olduğu için (bkz. aşağıdaki
// tüm confirm() çağrılarının yerini alan kullanım noktaları) tek, paylaşılan
// bir uygulama-içi onay modaliyle (index.html #onayModal) değiştirildi.
//
// confirm()'in aksine ASENKRON'dur (bir modal animasyonla açılıp kullanıcı
// bir düğmeye basana kadar beklemek zorunda) -- bu yüzden çağıran taraf
// `if (!confirm(...)) return;` yerine `if (!(await onayAl(...))) return;`
// kullanmalı (tüm çağıran fonksiyonlar zaten async'ti, bu değişiklik ek bir
// async dönüşümü GEREKTİRMEDİ). Modal kapatma/İptal/Esc/backdrop tıklama
// gibi "onaylanmadı" yollarının HEPSİ `hidden.bs.modal` olayı üzerinden tek
// bir noktada yakalanır, bu yüzden her kapanma yolunu ayrı ayrı ele almaya
// gerek yoktur.
// Kullanım kılavuzu yeni sekmede: window.open açan sekmenin oturumunu (sessionStorage)
// yeni sekmeye kopyalar; düz target="_blank" bağlantı kopyalamaz ve kılavuz rolünüze
// göre süzülemezdi (bkz. main.py::kilavuz_icerik).
function kilavuzAc(e) {
  const pencere = window.open(e.currentTarget.getAttribute("href"), "_blank");
  return !pencere;  // açılamadıysa (engelleyici) bağlantı kendisi açsın
}

function onayAl(mesaj, secenekler = {}) {
  return new Promise((resolve) => {
    const modalEl = document.getElementById("onayModal");
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    document.getElementById("onayModalBaslik").textContent = secenekler.baslik || "Emin misiniz?";
    document.getElementById("onayModalMetin").textContent = mesaj;
    const onayBtn = document.getElementById("onayModalOnayBtn");
    onayBtn.textContent = secenekler.onayMetni || "Evet, Onayla";
    onayBtn.className = `btn ${secenekler.guvenli ? "btn-primary" : "btn-danger"}`;
    let onaylandi = false;
    onayBtn.addEventListener("click", () => { onaylandi = true; modal.hide(); }, { once: true });
    // Başka bir pencerenin üstünde açılırsa (ör. toplu ekleme) onu da karartsın;
    // kapanınca alttaki pencere açık kaldığı için sayfa kaydırması kilitli kalsın.
    const ustte = !!document.querySelector(".modal.show:not(#onayModal)");
    modalEl.classList.toggle("onay-ustte", ustte);
    if (ustte) {
      modalEl.addEventListener("shown.bs.modal", () => {
        const perdeler = document.querySelectorAll(".modal-backdrop");
        perdeler[perdeler.length - 1]?.classList.add("onay-ustte");
      }, { once: true });
    }
    modalEl.addEventListener("hidden.bs.modal", () => {
      if (document.querySelector(".modal.show")) document.body.classList.add("modal-open");
      resolve(onaylandi);
    }, { once: true });
    modal.show();
  });
}

function tarihFormatla(iso) {
  const d = new Date(iso);
  return d.toLocaleString("tr-TR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

// 2026-10-15 kullanıcı isteği: "Yetkili/Yetkisiz" yerine araç kimin:
// tanımlı araç Personel (ziyaretçi olarak tanımlıysa Ziyaretçi, VIP
// listesindeyse Bölge Müdürü), tanımsız araç Ziyaretçi.
function durumEtiketi(durum, kisiTip, departman) {
  // Alt işveren görevi (Bahçivan, Temizlik İşleri, Garson, TPIC...) 2026-10-22.
  if (durum === "yetkili" && kisiTip === "alt_isveren") return departman ? `Alt İşveren · ${departman}` : "Alt İşveren";
  if (durum === "yetkili") return kisiTip === "vip" ? "Bölge Müdürü" : kisiTip === "ziyaretci" ? "Ziyaretçi" : "Personel";
  const etiketler = { yetkisiz: "Ziyaretçi", suresi_dolmus: "Süresi Dolmuş", bilinmiyor: "Bilinmiyor", kara_liste: "Kara Liste", ziyaretci_onayli: "Ziyaretçi (Onaylı)" };
  return etiketler[durum] || durum;
}

function durumRozeti(durum, kisiTip, departman) {
  const sinif = durum === "yetkili" && (kisiTip === "vip" || kisiTip === "alt_isveren") ? kisiTip : durum;
  return `<span class="badge badge-${escapeHtml(sinif)}">${escapeHtml(durumEtiketi(durum, kisiTip, departman))}</span>`;
}

function alarmTipiEtiketi(tip) {
  const etiketler = {
    yetkisiz_arac: "Yetkisiz araç",
    suresi_dolmus: "Süresi dolmuş ziyaretçi",
    kara_liste: "Kara liste geçişi",
    supheli_arac: "Şüpheli araç (tekrarlı red)",
    klon_plaka: "Klon plaka şüphesi",
    resmi_arac: "Resmi araç (görevsiz / mesai dışı / geç dönüş)",
    sunucu_kesintisi: "Sunucu kapalı kaldı",
    sessiz_kamera: "Sessiz kamera (plaka okumuyor)",
    kamera_ayari: "Kamera ayarı (saat / NTP / yön / kaçırma)",
    anpr_motoru: "Plaka motoru ekran kartını kullanamıyor",
    yazilim_guncellemesi: "Yazılım güncellemesi (güvenlik açığı)",
    performans: "Performans sorunu",
    led_panel: "LED paneline yazılamıyor",
    led_ayar: "LED kartının ağ ayarı bozuk",
    bildirim_hatasi: "Bildirim gönderilemiyor",
    arac_uyusmazligi: "Plaka-araç uyuşmazlığı",
    kamera_arizasi: "Kamera arızası / bağlantı sorunu",
    // 2026-09-25 (sistem taraması): bu iki alarm tipi backend'de üretiliyor
    // ama burada etiketi yoktu -- panelde ham "bariyer_hatasi" metni görünüyordu.
    bariyer_hatasi: "Bariyer otomatik açılamadı",
    disk_hatasi: "Disk hatası (fotoğraf kaydedilemiyor)",
  };
  return etiketler[tip] || escapeHtml(tip || "Bilinmeyen alarm");
}

function tipEtiketiMetni(tip) {
  return { abone: "Abone", personel: "Personel", ziyaretci: "Ziyaretçi", vip: "Bölge Müdürü", alt_isveren: "Alt İşveren" }[tip] || tip || "-";
}

function tipRozeti(tip) {
  if (!tip) return '<span class="text-muted">-</span>';
  const etiketler = { abone: "Abone", personel: "Personel", ziyaretci: "Ziyaretçi", vip: "Bölge Müdürü", alt_isveren: "Alt İşveren" };
  return `<span class="badge badge-${tip}">${etiketler[tip] || escapeHtml(tip)}</span>`;
}

// 2026-09-22 GERÇEK KULLANICI GERİ BİLDİRİMİ: "Kaydı Düzenle" ekranındaki
// "Kişi eşleştirmesi" alanından bir kişi seçilip kaydedildiğinde, kisi_id
// backend'de doğru güncelleniyordu AMA Kayıtlar/Plaka Analizi tablolarının
// HİÇBİRİ eşleştirilen kişinin ADINI göstermiyordu -- yalnızca TİPİNİ
// (tipRozeti, Abone/Personel/Ziyaretçi rozeti) gösteren "Kişi/Tip" sütunu
// vardı. Bu yardımcı, kayıtta eşleşen bir Kişi varsa onun adını (bkz.
// backend/main.py::_kayitlara_kisi_adini_ekle'nin doldurduğu kisi_adi),
// yoksa (sistemde kayıtlı olmayan bir misafirse) misafir_adi'yı (bkz.
// models.Kayit.misafir_adi) gösterir -- ikisi de yoksa "-" döner.
function kayitIsimGoster(kayit) {
  const isim = kayit.kisi_adi || kayit.misafir_adi;
  return isim ? escapeHtml(isim) : '<span class="text-muted">-</span>';
}

// Bu okumanın kaç farklı karede tekrarlanıp oy aldığını gösterir (bkz.
// backend/camera_reader.py::PlakaOyBirikimi.toplam_kare_sayisi ve
// README.md'deki 2026-09-17 notu). null/undefined: kamera pipeline'ından
// gelmeyen (manuel giriş, eski) kayıt -- uygulanamaz. 1: bu okuma başka
// HİÇBİR karede doğrulanmadan tek başına kesinleşmiş -- yanlış okuma riski
// daha yüksek, operatör dikkat etsin diye ayrıca işaretlenir. >=2: birden
// fazla karenin oydaşmasıyla kesinleşmiş, daha güvenilir.
function dogrulamaRozeti(kareSayisi, farkliOkumaSayisi, kameraOkumasi, sonradanAktarildi) {
  // 2026-10-30: sunucu kapalıyken kameranın kendi hafızasına yazdığı, sonradan alınan geçiş.
  if (sonradanAktarildi) {
    return '<span class="badge text-bg-secondary" title="PTS bu geçişi canlı kaydedemedi (sunucu kapalıydı ya da plakayı okuyamadı); kameranın kendi hafızasından sonradan eklendi. Plaka kameranın okumasıdır.">Kameradan sonradan eklendi</span>';
  }
  if (kareSayisi === null || kareSayisi === undefined) return '<span class="text-muted small">-</span>';
  // 2026-10-12: kameranın kendi ANPR'ı kayıttan FARKLI bir plaka okuduysa
  // (bkz. backend/models.py::Kayit.kamera_okumasi) iki okumadan biri yanlıştır
  // -- kare sayısından bağımsız olarak operatörün kontrol etmesi gerekir.
  if (kameraOkumasi) {
    return `<span class="badge badge-dogrulama-zayif" title="Kameranın kendi plaka okuması farklı: ${escapeHtml(kameraOkumasi)}. Fotoğraftan doğru plakayı kontrol edin.">⚠ Kontrol: kamera ${escapeHtml(kameraOkumasi)}</span>`;
  }
  if (kareSayisi <= 1) {
    return `<span class="badge badge-dogrulama-zayif" title="Bu okuma yalnızca TEK bir karede yapıldı, başka hiçbir karede doğrulanmadı -- yanlış okuma ihtimali daha yüksektir.">⚠ 1 kare</span>`;
  }
  // 2026-09-18: "N kare" oydaşması TEK BAŞINA garanti değildir -- kazanan,
  // azınlıkta kalan farklı bir okumaya rağmen seçilmiş olabilir (örn. kamera
  // kutuyu kenar boşluksuz kırptığı için bazı karelerde son karakter hiç
  // görülmemiş olabilir). farkli_okuma_sayisi > 1 ise bunu operatöre ayrıca
  // (yeşil değil, uyarı rengiyle) işaretliyoruz -- bkz. README.md'deki ilgili
  // not ve backend/camera_reader.py::PlakaOyBirikimi.kazanan.
  if (farkliOkumaSayisi && farkliOkumaSayisi > 1) {
    return `<span class="badge badge-dogrulama-zayif" title="Bu ${kareSayisi} karede OCR ${farkliOkumaSayisi} FARKLI metin önerdi; gösterilen yalnızca en çok oyu alan okumadır. Özellikle plakanın son karakterini elle kontrol edin (kamera kutuyu dar kırpınca son karakter OCR'a hiç ulaşmayabilir).">⚠ ${kareSayisi} kare (çelişkili)</span>`;
  }
  return `<span class="badge badge-dogrulama-guclu" title="Bu okuma ${kareSayisi} farklı karenin TAMAMEN AYNI metni üreterek oydaşmasıyla kesinleşti.">✓ ${kareSayisi} kare</span>`;
}

function saatiGuncelle() {
  const el = document.getElementById("saatGosterge");
  if (el) el.textContent = new Date().toLocaleString("tr-TR");
}
setInterval(saatiGuncelle, 1000);
saatiGuncelle();

async function apiCagir(yol, secenekler = {}) {
  const token = sessionStorage.getItem("pts_token");
  secenekler.headers = { ...(secenekler.headers || {}), ...(token ? { Authorization: `Bearer ${token}` } : {}) };
  let cevap;
  try {
    cevap = await fetch(API + yol, secenekler);
  } catch (agHatasi) {
    // Sunucuya HİÇ ulaşılamadı (PTS kapalı/yeniden başlıyor, ağ kopuk).
    _baglantiDurumunuBildir(false);
    const e = new Error("Sunucuya ulaşılamıyor");
    e.agHatasi = true;
    throw e;
  }
  _baglantiDurumunuBildir(true);
  if (!cevap.ok) {
    const hata = await cevap.json().catch(() => ({ detail: "Bilinmeyen hata" }));
    // Oturum süresi doldu (token 8 saat geçerli, bkz. main.py::_token_uret):
    // bkz. _oturumSuresiDoldu'nun notu. /auth/* uçları kendi 401'lerini
    // (yanlış parola, açılışta eski token) zaten kendileri ele alıyor.
    if (cevap.status === 401 && token && !String(yol).startsWith("/auth/")) {
      _oturumSuresiDoldu();
    }
    const e = new Error(hata.detail || "İstek başarısız");
    e.status = cevap.status;
    throw e;
  }
  return cevap.status === 204 ? null : cevap.json();
}

// ---------------------- BAĞLANTI / OTURUM DURUMU (2026-09-25) ----------------------
// Sistem taraması bulgusu: panelin arka planda kendini yenileyen yükleyicileri
// (panelYenile, bariyerleriYukle, siteleriYukle, ...) hataları yalnızca
// `console.error` ile yutuyordu. Sonuç: PTS sunucusu yeniden başlarken/kapalıyken
// ya da oturumun süresi dolduğunda ekran ESKİ verileri göstermeye sessizce devam
// ediyordu -- nizamiyedeki görevli ekranın donduğunu fark edemiyordu.

let _baglantiKopuk = false;
function _baglantiDurumunuBildir(ulasildi) {
  if (ulasildi === !_baglantiKopuk) return; // durum değişmedi
  _baglantiKopuk = !ulasildi;
  let el = document.getElementById("baglantiUyarisi");
  if (!el) {
    el = document.createElement("div");
    el.id = "baglantiUyarisi";
    el.setAttribute("role", "alert");
    el.className = "alert alert-danger text-center fw-semibold mb-0 rounded-0 d-none";
    el.style.cssText = "position:fixed;top:0;left:0;right:0;z-index:2000;";
    el.innerHTML = '<i class="bi bi-wifi-off"></i> PTS sunucusuna ulaşılamıyor — ekrandaki bilgiler güncel olmayabilir. Bağlantı geri geldiğinde otomatik olarak yenilenecek.';
    document.body.appendChild(el);
  }
  el.classList.toggle("d-none", !_baglantiKopuk);
  if (!_baglantiKopuk && sessionStorage.getItem("pts_token") && typeof panelYenile === "function" && mevcutRol && mevcutRol !== "sakin") {
    // Bağlantı geri geldi: beklemeden tazele (kopukluk sırasında kaçırılan
    // geçişler görünsün).
    try { panelYenile(); sonGecislerYukle(false); } catch { }
  }
}

// Oturum süresi dolduğunda (ya da hesap pasife alındığında) sunucu her isteği
// 401 ile reddeder. Eskiden bu da sessizce yutuluyordu: ekran 8 saat sonra
// donuyor, canlı bildirimler (SSE) de 401 aldığı için hiç gelmiyordu -- ta ki
// biri sayfayı elle yenileyene kadar. Artık kullanıcı açık bir mesajla giriş
// ekranına yönlendiriliyor.
let _oturumSuresiDolduBildirildi = false;
function _oturumSuresiDoldu() {
  if (_oturumSuresiDolduBildirildi) return;
  _oturumSuresiDolduBildirildi = true;
  sessionStorage.removeItem("pts_token");
  // Otomatik girişli ekran: mesaj göstermeden yenile, sayfa yeniden girer.
  if (_otomatikGirisMi()) { location.reload(); return; }
  try {
    sessionStorage.setItem("pts_oturum_mesaji", "Oturumunuzun süresi doldu. Devam etmek için lütfen tekrar giriş yapın.");
  } catch { }
  location.reload();
}

// Token'ın bitiş zamanı (sn) token'ın içinde düz metin olarak duruyor
// ("kullanici_id:bitis:imza", base64url) -- imza doğrulaması sunucuda
// yapılır, burada yalnızca kullanıcıyı ÖNCEDEN uyarmak için okunuyor.
function _tokenBitisZamaniMs(token) {
  try {
    let b64 = String(token).replace(/-/g, "+").replace(/_/g, "/");
    while (b64.length % 4) b64 += "=";
    const bitis = parseInt(atob(b64).split(":")[1], 10);
    return Number.isFinite(bitis) ? bitis * 1000 : null;
  } catch {
    return null;
  }
}

const _OTURUM_UYARI_ONCESI_MS = 10 * 60 * 1000;
let _oturumUyariZamanlayici = null;
function _oturumBitisUyarisiniKur() {
  if (_oturumUyariZamanlayici) clearTimeout(_oturumUyariZamanlayici);
  const bitis = _tokenBitisZamaniMs(sessionStorage.getItem("pts_token"));
  if (!bitis) return;
  const kalan = bitis - Date.now();
  if (_otomatikGirisMi()) {
    // Otomatik girişli ekranda uyarı yerine süre dolmadan 1 dk önce sessizce
    // yeniden giriş yapılır (nizamiye ekranı 8 saatte bir donmasın).
    _oturumUyariZamanlayici = setTimeout(() => {
      sessionStorage.removeItem("pts_token");
      location.reload();
    }, Math.max(kalan - 60 * 1000, 1000));
    return;
  }
  const uyar = () => toastGoster(
    `Oturumunuz ${Math.max(1, Math.round((bitis - Date.now()) / 60000))} dakika içinde sona erecek. Süre dolunca giriş ekranına yönlendirileceksiniz.`,
    "uyari"
  );
  if (kalan <= 0) return;
  if (kalan <= _OTURUM_UYARI_ONCESI_MS) { uyar(); return; }
  // setTimeout ~24,8 günden uzun gecikmeleri desteklemez; token zaten 8 saat.
  _oturumUyariZamanlayici = setTimeout(uyar, Math.min(kalan - _OTURUM_UYARI_ONCESI_MS, 2147483000));
}

// Arka plan yükleyicileri için ortak hata bildirimi: konsola HER ZAMAN yazar;
// kullanıcıya ise yalnızca anlamlı olduğunda ve bölüm başına en fazla dakikada
// bir kez toast gösterir (15 sn'lik yedek yenileme her turda aynı hatayı
// tekrar üretip ekranı boğmasın). Yetki (403) hataları gösterilmez -- bir
// operatörün yönetici verisini görememesi beklenen bir durumdur; ağ
// kopukluğu da gösterilmez -- onu tek bir sabit bant (_baglantiDurumunuBildir)
// zaten gösteriyor; 401 ise giriş ekranına yönlendiriyor.
const _yuklemeHatasiSonGosterim = {};
function _yuklemeHatasi(bolum, e) {
  console.error(`${bolum} yüklenemedi:`, e);
  if (!e || e.agHatasi || e.status === 401 || e.status === 403) return;
  const simdi = Date.now();
  if (simdi - (_yuklemeHatasiSonGosterim[bolum] || 0) < 60000) return;
  _yuklemeHatasiSonGosterim[bolum] = simdi;
  toastGoster(`${bolum} yüklenemedi: ${e.message || e}`, "uyari");
}

// DOSYA İNDİRME URL'İ (2026-09-18): `/disa-aktar/...` ve şablon indirme
// uçları `window.open()` ile açılır -- bu, `fetch()`in aksine bir
// Authorization header TAŞIYAMAZ (bkz. korumaliGorselAta'nın aynı kısıtlama
// için neden fetch+blob kullandığını anlatan not). GÜVENLİK KÖK NEDEN
// DÜZELTMESİ: bu uç noktalar önceden hiç kimlik doğrulaması istemiyordu --
// artık istiyor (bkz. main.py::_giris_gerekli), bu yüzden token'ın buradan
// `?token=` sorgu parametresi olarak eklenmesi ZORUNLU, aksi halde her
// indirme 401 ile başarısız olur.
function indirmeUrlOlustur(yol, params = new URLSearchParams()) {
  const token = sessionStorage.getItem("pts_token");
  if (token) params.set("token", token);
  const sorgu = params.toString();
  return sorgu ? `${yol}?${sorgu}` : yol;
}

// SON KULLANILAN NOT ÖNERİSİ (2026-09-17, devam): kullanıcı talebi -- aynı
// plakaya (örn. bir kargo aracına) art arda günlerde not eklerken görevli
// notu her seferinde yeniden yazmak zorunda kalmasın diye, bir önceki not
// giriş kutusuna ÖNERİ olarak sunulur (her zaman düzenlenebilir). Bu bir
// kalıcı kayıt DEĞİLDİR -- backend'de her gece 23:59'da otomatik sıfırlanan
// geçici bir önbellektir (bkz. main.py::_SON_NOT_ONBELLEGI), yani ertesi
// güne asla taşınmaz. Herhangi bir sebeple alınamazsa (ağ hatası, boş sonuç)
// sessizce boş döner -- bu yalnızca bir kolaylık, işlemi asla engellemez.
async function sonNotOnerisiGetir(plaka) {
  if (!plaka) return "";
  try {
    const r = await apiCagir(`/kayitlar/son-not?plaka=${encodeURIComponent(plaka)}`);
    return r?.not_metni || "";
  } catch {
    return "";
  }
}

async function authBaslat() {
  // Oturum süresi dolduğu için giriş ekranına yönlendirildiysek (bkz.
  // _oturumSuresiDoldu) nedenini göster -- görevli neden tekrar giriş
  // yapması gerektiğini bilsin.
  let oturumMesaji = null;
  try {
    oturumMesaji = sessionStorage.getItem("pts_oturum_mesaji");
    sessionStorage.removeItem("pts_oturum_mesaji");
  } catch { }
  if (oturumMesaji) {
    const sonucEl = document.getElementById("authSonuc");
    if (sonucEl) { sonucEl.className = "small mt-3 text-warning fw-semibold"; sonucEl.textContent = oturumMesaji; }
  }
  const durum = await apiCagir("/auth/durum");
  if (!durum.kurulum_tamamlandi) {
    document.getElementById("authBaslik").textContent = "Yönetici hesabı oluştur";
    document.getElementById("authAciklama").textContent = "Bu PTS kurulumu için ilk yönetici hesabını belirleyin.";
    document.getElementById("authButon").textContent = "Hesabı oluştur";
    document.getElementById("authForm").dataset.ilkKurulum = "true";
  }
  document.getElementById("authForm").addEventListener("submit", authFormGonder);
  const token = sessionStorage.getItem("pts_token");
  if (token) {
    try { const kullanici = await apiCagir("/auth/me"); authBasarili(kullanici); return true; } catch { sessionStorage.removeItem("pts_token"); }
  }
  if (durum.kurulum_tamamlandi && !_otomatikGirisAtlansinMi() && await _otomatikGirisDene()) return true;
  return false;
}

// OTOMATİK (PAROLASIZ) GİRİŞ (2026-10-14): panel sunucunun otomatik giriş
// portundan (varsayılan 8787, Lojman) açıldıysa sunucu parola sormadan oturum
// verir (bkz. backend/main.py::otomatik_giris). Ana porttan (8000) 403 döner
// ve normal giriş ekranı gösterilir.
function _otomatikGirisMi() {
  try { return sessionStorage.getItem("pts_otomatik") === "1"; } catch { return false; }
}

// "Farklı kullanıcı" düğmesine basıldıysa bu sekmede otomatik giriş yapılmaz,
// normal giriş ekranı gösterilir (ör. yöneticinin 8000'den parolayla girmesi).
function _otomatikGirisAtlansinMi() {
  try { return sessionStorage.getItem("pts_otomatik_atla") === "1"; } catch { return false; }
}

function farkliKullaniciylaGiris() {
  try { sessionStorage.setItem("pts_otomatik_atla", "1"); } catch { }
  sessionStorage.removeItem("pts_token");
  sessionStorage.removeItem("pts_otomatik");
  location.reload();
}

async function _otomatikGirisDene() {
  try {
    const cevap = await apiCagir("/auth/otomatik-giris", { method: "POST" });
    sessionStorage.setItem("pts_token", cevap.token);
    sessionStorage.setItem("pts_otomatik", "1");
    const kullanici = await apiCagir("/auth/me");
    authBasarili(kullanici);
    return true;
  } catch (e) {
    sessionStorage.removeItem("pts_otomatik");
    if (e && e.status !== 403) console.error("Otomatik giriş yapılamadı:", e);
    return false;
  }
}

function authBasarili(kullanici) {
  document.getElementById("authKapisi").classList.add("d-none");
  // Otomatik girişli ekranda "Çıkış" anlamsız (sayfa hemen yeniden girer);
  // yerine parolalı girişe geçiren "Farklı kullanıcı" düğmesi gösterilir.
  document.getElementById("cikisButonu")?.classList.toggle("d-none", _otomatikGirisMi());
  document.getElementById("farkliKullaniciButonu")?.classList.toggle("d-none", !_otomatikGirisMi());
  _oturumBitisUyarisiniKur();
  document.getElementById("oturumKullanici").textContent = kullanici.kullanici_adi;
  mevcutRol = kullanici.rol;
  // "sakin" (site sakini öz-hizmet) hesabı panel PERSONELİ değil -- normal
  // sidebar/sekme arayüzünü hiç göstermeden, yalnızca kendi profili/
  // plakaları/geçmişini gördüğü sadeleştirilmiş ayrı bir görünüme yönlendir
  // (bkz. main.py::_personel_girisi_gerekli'nin arkasındaki aynı ayrım).
  if (mevcutRol === "sakin") {
    sakinModunuBaslat();
    return;
  }
  mevcutEkranlar = Array.isArray(kullanici.ekran_listesi) && kullanici.ekran_listesi.length ? kullanici.ekran_listesi : null;
  rolBazliArayuzuUygula();
  ekranKisitlamasiUygula();
  resmiModulHazirla();
  uygulamaVerileriniYukle();
  _pwaKisaYolunuUygula();
  _nobetDefteriniBaslat();
  _cizelgeBaslat();
  // Kapı Modu (2026-10-22, bkz. kapi.js): görevlinin sade ekranı. Klasik panel
  // arkada yüklü kalır (Nöbet Defteri, canlı bildirim, okunmamış not penceresi).
  if (typeof kapiModuAcilsinMi === "function" && kapiModuAcilsinMi()) kapiModunuBaslat(kullanici);
}

async function uygulamaVerileriniYukle() {
  panelYenile(); sonGecislerYukle(); kayitlariYukle(); nizamiyeSecenekleriniYukle(); kisileriYukle(); ledAyarlariYukle(); lisansYukle(); kameralariYukle();
  grafikYukle(); karaListesiYukle(); bariyerleriYukle(); kullanicilariYukle(); sistemSagliginiYukle();
  bildirimAyarlariYukle(); vardiyaOturumlariniYukle(); oturumlariYukle(); _panelYenilemeAyariniYukle();
  await siteleriYukle(); noktalariYukle();
  sseBaslat();
}

async function oturumKapat() {
  // ÖZ-HİZMET VARDİYA OTURUMU (2026-09-20): rol=="güvenlik" için sunucudaki
  // açık VardiyaOturumu'nu burada, token silinmeden ÖNCE kapatmalıyız (bkz.
  // backend/main.py::cikis_yap) -- aksi halde vardiya "kapanmamış" (yani hâlâ
  // açıkmış) gibi kalır ve bu kullanıcının bir SONRAKİ girişine kadar tüm yeni
  // geçişler kayıtlar listesinde görünmeye devam eder. Çağrı başarısız olsa
  // bile (ağ hatası vb.) çıkışı ASLA engellemeyiz -- token zaten siliniyor,
  // en kötü ihtimalle oturum sunucuda "açık" kalır (bu da bir sonraki girişte
  // zaten otomatik kapanır, bkz. _guvenlik_oturum_baslat).
  try {
    await apiCagir("/auth/cikis", { method: "POST" });
  } catch (e) {
    console.error(e);
  }
  sessionStorage.removeItem("pts_token");
  // "Farklı kullanıcı" ile girilmişse çıkışta ekran otomatik girişe döner.
  sessionStorage.removeItem("pts_otomatik_atla");
  location.reload();
}

// ================================================================
// SAKİN ÖZ-HİZMET PANELİ (2026-09-17)
// ================================================================
// Bir "sakin" hesabı yalnızca /sakin/... uçlarını çağırabilir (bkz.
// backend/main.py::_sakin_girisi_gerekli) -- bu yüzden burada da normal
// panelin diğer TÜM veri yükleme fonksiyonları (kayitlariYukle, kisileriYukle,
// vb.) hiç çağrılmaz; onlar zaten 403 alırdı.
function sakinModunuBaslat() {
  document.querySelector(".app-layout")?.classList.add("d-none");
  document.querySelector(".navbar-pts small")?.classList.add("d-none");
  document.getElementById("sakinPaneli").classList.remove("d-none");
  sakinPaneliYukle();
  sakinDavetleriYukle();
}

// MİSAFİR DAVETİ (2026-10-30): öz-hizmet hesabının kendi misafirleri. Modül
// lisansta kapalıysa uç 403 döner ve kart hiç gösterilmez.
async function sakinDavetleriYukle() {
  const kart = document.getElementById("sakinDavetKart");
  let liste;
  try {
    liste = await apiCagir("/sakin/davetler");
  } catch (e) {
    kart.classList.add("d-none");
    return;
  }
  kart.classList.remove("d-none");
  const tarih = document.getElementById("sdTarih");
  if (!tarih.value) tarih.value = _yerelTarihMetni(new Date());
  document.getElementById("sakinDavetTablo").innerHTML = liste.length ? liste.map(b => {
    const bas = new Date(b.baslangic).toLocaleDateString("tr-TR");
    const bit = new Date(b.bitis).toLocaleDateString("tr-TR");
    const geldi = b.ilk_gelis_zamani ? `<div class="small text-muted">${escapeHtml(tarihFormatla(b.ilk_gelis_zamani))}</div>` : "";
    return `<tr>
      <td class="fw-bold text-nowrap">${escapeHtml(b.plaka_no)}</td>
      <td>${b.misafir_adi ? escapeHtml(b.misafir_adi) : '<span class="text-muted">-</span>'}</td>
      <td class="small text-nowrap">${bas === bit ? bas : `${bas} – ${bit}`}${b.beklenen_saat ? ` · ${escapeHtml(b.beklenen_saat)}` : ""}</td>
      <td>${_BEKLENEN_DURUM[b.durum] || escapeHtml(b.durum)}${geldi}</td>
      <td class="text-end">${["bekleniyor", "ileri_tarih"].includes(b.durum)
        ? `<button type="button" class="btn btn-sm btn-outline-danger" onclick="sakinDavetIptal(${Number(b.id)})" title="Daveti iptal et" aria-label="Daveti iptal et"><i class="bi bi-x-lg"></i></button>` : ""}</td>
    </tr>`;
  }).join("") : '<tr><td colspan="5" class="text-muted text-center py-2">Henüz davetiniz yok</td></tr>';
}

async function sakinDavetIptal(id) {
  if (!(await onayAl("Bu davet iptal edilsin mi?"))) return;
  try {
    await apiCagir(`/sakin/davetler/${id}/iptal`, { method: "POST" });
    sakinDavetleriYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

document.getElementById("sakinDavetForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("sakinDavetSonuc");
  const tarih = document.getElementById("sdTarih").value;
  const gun = Math.max(1, Math.min(31, Number(document.getElementById("sdGun").value) || 1));
  const govde = {
    plaka_no: document.getElementById("sdPlaka").value,
    misafir_adi: document.getElementById("sdAd").value,
    aciklama: document.getElementById("sdAciklama").value,
    beklenen_saat: document.getElementById("sdSaat").value || null,
    tarih,
  };
  if (gun > 1) {
    const bitis = new Date(`${tarih}T12:00:00`);
    bitis.setDate(bitis.getDate() + gun - 1);
    govde.bitis_tarihi = _yerelTarihMetni(bitis);
  }
  const btn = e.target.querySelector('button[type="submit"]');
  btn.disabled = true;
  try {
    const b = await apiCagir("/sakin/davetler", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde) });
    sonuc.className = "small mb-2 text-success";
    sonuc.textContent = `${b.plaka_no} için davet oluşturuldu. Misafiriniz kapıda kendiliğinden onaylanacak.`;
    ["sdPlaka", "sdAd", "sdAciklama", "sdSaat"].forEach(id => { document.getElementById(id).value = ""; });
    document.getElementById("sdGun").value = 1;
    sakinDavetleriYukle();
  } catch (err) {
    sonuc.className = "small mb-2 text-danger";
    sonuc.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
});

async function sakinPaneliYukle() {
  try {
    const profil = await apiCagir("/sakin/profilim");
    document.getElementById("sakinAdSoyad").textContent = profil.ad_soyad;
    document.getElementById("sakinAnaPlaka").textContent = profil.plaka_no;
    document.getElementById("sakinDaire").textContent = profil.daire_departman || "-";
    document.getElementById("sakinDurum").textContent = profil.aktif ? "Aktif" : "Pasif";

    const tablo = document.getElementById("sakinAraclarTablo");
    const anaPlaka = `<tr><td class="fw-bold">${escapeHtml(profil.plaka_no)}</td><td class="text-muted small">Ana plaka</td><td></td></tr>`;
    const ekPlakalar = profil.ek_plakalar.map(p => `
      <tr>
        <td class="fw-bold">${escapeHtml(p.plaka_no)}</td>
        <td>${escapeHtml(p.aciklama || "-")}</td>
        <td><button class="btn btn-sm btn-outline-danger" onclick="sakinAracSil(${p.id})" title="Sil" aria-label="Sil"><i class="bi bi-trash"></i></button></td>
      </tr>`).join("");
    tablo.innerHTML = anaPlaka + ekPlakalar;
  } catch (err) {
    document.getElementById("sakinAdSoyad").textContent = "Hata: " + err.message;
  }

  try {
    const gecmis = await apiCagir("/sakin/gecmisim?limit=50");
    const tablo = document.getElementById("sakinGecmisTablo");
    tablo.innerHTML = gecmis.map(k => `
      <tr>
        <td>${tarihFormatla(k.tarih_saat)}</td>
        <td>${escapeHtml(k.kamera_id)}</td>
        <td>${k.yon === "giris" ? "Giriş" : "Çıkış"}</td>
        <td>${durumRozeti(k.yetki_durumu, k.kisi_tip_anlik, k.kisi_departman)}</td>
      </tr>
    `).join("") || `<tr><td colspan="4" class="text-center text-muted py-3">Henüz geçiş kaydınız yok</td></tr>`;
  } catch (err) {
    document.getElementById("sakinGecmisTablo").innerHTML = `<tr><td colspan="4" class="text-center text-danger py-3">${escapeHtml(err.message)}</td></tr>`;
  }
}

document.getElementById("sakinAracEkleForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("sakinAracSonuc");
  try {
    await apiCagir("/sakin/arac-ekle", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        plaka_no: document.getElementById("sakinYeniPlaka").value,
        aciklama: document.getElementById("sakinYeniAciklama").value || null,
      }),
    });
    document.getElementById("sakinAracEkleForm").reset();
    sonuc.className = "small mt-1 text-success";
    sonuc.textContent = "Araç eklendi.";
    sakinPaneliYukle();
  } catch (err) {
    sonuc.className = "small mt-1 text-danger";
    sonuc.textContent = err.message;
  }
});

// DÜZELTME (2026-09-25, sistem taraması): 2026-09-23'te confirm() TAM OLARAK
// şu gerekçeyle onayAl()'a taşınmıştı: "tarayıcının yerleşik confirm()
// penceresi sitenin adresini (ör. localhost:8000) gösteriyor ... uygulamanın
// geri kalanıyla görsel olarak hiç tutarlı değil". alert() da aynı tarayıcı
// penceresidir ve aynı kusuru taşır -- ama o zaman gözden kaçmış, bu dosyada
// hâlâ 14 yerde kullanılıyordu. Bu bölümdeki tüm alert() çağrıları panelin
// kendi toast bildirimine (toastGoster) veya (varsa) ilgili formun kendi
// sonuç kutusuna taşındı.
async function sakinAracSil(id) {
  if (!(await onayAl("Bu aracı listenizden kaldırmak istiyor musunuz?"))) return;
  try {
    await apiCagir(`/sakin/arac/${id}`, { method: "DELETE" });
    sakinPaneliYukle();
  } catch (err) {
    toastGoster(err.message, "hata");
  }
}

async function authFormGonder(e) {
  e.preventDefault();
  const form = e.target;
  const sonuc = document.getElementById("authSonuc");
  const govde = { kullanici_adi: document.getElementById("authKullanici").value, parola: document.getElementById("authParola").value };
  const kodAlani = document.getElementById("authKodAlani");
  if (kodAlani && !kodAlani.classList.contains("d-none")) govde.kod = document.getElementById("authKod").value;
  try {
    const yol = form.dataset.ilkKurulum === "true" ? "/auth/ilk-yonetici" : "/auth/giris";
    const cevap = await apiCagir(yol, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde) });
    if (yol === "/auth/ilk-yonetici") {
      form.dataset.ilkKurulum = "false";
      document.getElementById("authBaslik").textContent = "Güvenli giriş";
      document.getElementById("authAciklama").textContent = "Yönetici hesabınız oluşturuldu. Giriş yapın.";
      document.getElementById("authButon").textContent = "Giriş yap";
      sonuc.className = "small mt-3 text-success"; sonuc.textContent = "Hesap hazır.";
    } else {
      sessionStorage.setItem("pts_token", cevap.token);
      // 2026-10-05 KRİTİK HATA DÜZELTMESİ ("giriş yapınca F5 yapmadan yönetici
      // ekranları gelmiyor"): POST /auth/giris yanıtındaki `kullanici`
      // (backend'de eskiden boş `{}` dönüyordu) artık doğru dolduruluyor, ama
      // sayfa yenilendiğindeki (F5) yolla BİREBİR aynı davranış için kullanıcı
      // bilgisi HER ZAMAN /auth/me'den (tek doğruluk kaynağı) alınır; böylece
      // giriş yanıtının biçimi bir daha rol/menü görünürlüğünü bozamaz. Eksik
      // /geçersiz bir kullanıcı bilgisiyle arayüze GEÇİLMEZ (sessiz yarım
      // yüklenme yerine açık bir hata gösterilir).
      let kullanici;
      try {
        kullanici = await apiCagir("/auth/me");
      } catch (meHata) {
        sessionStorage.removeItem("pts_token");
        throw new Error("Giriş yapıldı ancak kullanıcı bilgisi alınamadı: " + meHata.message);
      }
      if (!kullanici || !kullanici.kullanici_adi || !kullanici.rol) {
        sessionStorage.removeItem("pts_token");
        throw new Error("Giriş yapıldı ancak kullanıcı bilgisi eksik döndü; lütfen tekrar deneyin.");
      }
      authBasarili(kullanici);
    }
  } catch (err) {
    // İki adımlı doğrulama (2026-10-23): parola doğru, kod isteniyor.
    if (err.message === "İki adımlı doğrulama kodu gerekli" && kodAlani) {
      kodAlani.classList.remove("d-none");
      document.getElementById("authKod").focus();
      sonuc.className = "small mt-3 text-primary";
      sonuc.textContent = "Telefonunuzdaki doğrulama uygulamasında görünen 6 haneli kodu girin.";
      return;
    }
    if (kodAlani && !kodAlani.classList.contains("d-none")) document.getElementById("authKod").value = "";
    sonuc.className = "small mt-3 text-danger"; sonuc.textContent = err.message;
  }
}

// ---------------------- PANEL (DASHBOARD) ----------------------

// Backend'deki VARDIYA_MAKS_SURE_SAAT = 8 (main.py, "8 saatlik otomatik
// kapanma") ile AYNI değer -- yalnızca vardiya durum şeridinde kalan süreyi
// göstermek için burada tekrarlanır, sunucudaki gerçek kapanma mantığı
// (main.py::_vardiya_otomatik_kapama_calistir) BU değere değil kendi sabitine
// bakar; ikisi değişirse burası da güncellenmeli.
const VARDIYA_MAKS_SURE_SAAT_DK = 8 * 60;

// Dakika cinsinden bir süreyi "3 sa 12 dk" / "45 dk" biçiminde okunur hale
// getirir -- vardiya durum şeridinde (geçen/kalan süre) ve ileride benzer
// ihtiyaçlarda kullanılmak üzere genel amaçlı tutuldu.
function _saatDkMetni(toplamDk) {
  const dk = Math.max(0, Math.round(toplamDk));
  const saat = Math.floor(dk / 60);
  const kalanDk = dk % 60;
  if (saat > 0) return kalanDk > 0 ? `${saat} sa ${kalanDk} dk` : `${saat} sa`;
  return `${kalanDk} dk`;
}

// "Nizamiye Durumu" şeması (2026-09-21, "benzersiz ana sayfa" isteği): Panel
// sekmesinin en üstünde, soyut KPI sayıları yerine GERÇEK fiziksel giriş
// noktalarının (nizamiye) o anki canlılık durumunu gösterir. Kullanıcının
// tercihi doğrultusunda tamamen KAMERA LİSTESİNDEN OTOMATİK türetilir --
// kameranın "ad" alanına göre gruplanır (bkz. backend'deki aynı "ad bazlı
// nokta kimliği" kuralı: Vardiya Grupları ve Kamera Erişimi de aynı alanı
// kullanır, bkz. main.py::_kullanicinin_izinli_kamera_adlari'nin kök neden
// notu) -- yeni bir kamera eklenip aynı "ad" ile kaydedildiğinde şema elle
// güncellenmeden otomatik büyür. `/kameralar` zaten Canlı İzleme sekmesinde
// kullanılan, TCP/soket açmayan HAFİF bir uç nokta olduğu için (aksine
// `/kameralar/saglik/tumu` her çağrıda gerçek bir soket bağlantısı dener,
// bkz. tumKameralarSaglikKontrol) burada da o kullanılıyor -- panelYenile
// her 15 saniyede bir veya her SSE olayında tetiklendiği için ağır bir
// sağlık taramasını burada tekrar tekrar çalıştırmak istemeyiz.
async function nizamiyeSemasiniYukle() {
  const el = document.getElementById("nizamiyeSemasi");
  if (!el) return;
  try {
    const kameralar = await apiCagir("/kameralar");
    if (!kameralar.length) {
      el.innerHTML = '<div class="empty-state">Henüz kamera eklenmedi</div>';
      return;
    }
    const gruplar = {};
    kameralar.forEach(k => {
      const ad = k.ad || "Adsız";
      (gruplar[ad] = gruplar[ad] || []).push(k);
    });
    el.innerHTML = Object.entries(gruplar).map(([ad, liste]) => {
      const aktifOlanlar = liste.filter(k => k.aktif !== false);
      const canliSayisi = aktifOlanlar.filter(k => k.pipeline_calisiyor && !k.donmus).length;
      const donmusSayisi = aktifOlanlar.filter(k => k.pipeline_calisiyor && k.donmus).length;
      let durumSinif = "down", durumMetni = "Bağlı değil", ikon = "bi-x-circle-fill";
      if (!aktifOlanlar.length) {
        durumSinif = "off"; durumMetni = "Pasif"; ikon = "bi-dash-circle";
      } else if (canliSayisi === aktifOlanlar.length) {
        durumSinif = "ok"; durumMetni = liste.length > 1 ? "Tüm kameralar canlı" : "Canlı"; ikon = "bi-check-circle-fill";
      } else if (canliSayisi > 0 || donmusSayisi > 0) {
        durumSinif = "warn";
        durumMetni = donmusSayisi && !canliSayisi ? "Görüntü donmuş" : `${canliSayisi}/${aktifOlanlar.length} kamera canlı`;
        ikon = "bi-exclamation-triangle-fill";
      }
      const yonler = [...new Set(liste.map(k => k.yon === "giris" ? "Giriş" : "Çıkış"))].join(" + ");
      return `<button type="button" class="gate-card ${durumSinif}" data-gate-hedef="#canli-sekme">
        <div class="gate-dot"></div>
        <div><strong>${escapeHtml(ad)}</strong><span class="gate-status"><i class="bi ${ikon} me-1"></i>${durumMetni}</span><span class="gate-meta">${liste.length} kamera · ${yonler || "-"}</span></div>
      </button>`;
    }).join("");
  } catch (e) {
    el.innerHTML = `<div class="empty-state text-danger">Nizamiye durumu alınamadı: ${escapeHtml(e.message)}</div>`;
  }
}

// Canlı İzleme > "Son Geçişler" listesindeki TEK bir satırın HTML'i --
// panelYenile() (ilk yükleme/tam yenileme) VE _sseKayitAl() (anlık SSE
// ekleme) TAM OLARAK aynı satır biçimini üretsin diye (2026-09-24 tarihli
// "sol/sağ taraf tutarsız" hata sınıfının bir benzerine burada da
// düşülmesin) tek bir yerde tanımlanır. 2026-09-27 kullanıcı isteği
// ("board4 gibi olsun"): düz renkli daire ikon yerine küçük bir araç
// görseli (varsa) + doğrudan #kayitDuzenleModal'ı açan bir kalem düğmesi.
function _canliOlayHtml(k) {
  const yon = k.yon === "giris" ? "Giriş" : "Çıkış";
  const durumSinif = k.yetki_durumu === "yetkili" ? "allowed" : "blocked";
  const thumb = k.goruntu_yolu
    ? `<img data-goruntu-yolu="${escapeHtml(k.goruntu_yolu)}" alt="${escapeHtml(k.plaka_no)} geçiş görseli">`
    : `<i class="bi ${k.yon === "giris" ? "bi-box-arrow-in-right" : "bi-box-arrow-right"}"></i>`;
  return `<div class="event-row event-button" role="button" tabindex="0" onclick="olayDetayAc(${k.id})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();olayDetayAc(${k.id})}">` +
    `<div class="event-thumb ${durumSinif}">${thumb}</div>` +
    `<div class="event-main"><strong>${escapeHtml(k.plaka_no)}</strong><span>${escapeHtml(k.kamera_id)} · ${yon}</span></div>` +
    `<div class="event-time">${new Date(k.tarih_saat).toLocaleTimeString("tr-TR")}</div>` +
    (rolYeterli("operatör") ? `<button type="button" class="event-edit-btn" title="Kaydı düzenle / not ekle" aria-label="Kaydı düzenle / not ekle" onclick="event.stopPropagation(); kayitDuzenleAc(${k.id})"><i class="bi bi-pencil"></i></button>` : "") +
    `</div>`;
}

// KONTROL MERKEZİ "Dikkat gerektirenler" (2026-11-02): okunmamış uyarılar, uzun kalan ve
// onaylanmadan giren ziyaretçiler tek listede; her satır ilgili yere götürür.
const _DIKKAT_IKON = { kara_liste: "bi-slash-circle", klon_plaka: "bi-copy", supheli_arac: "bi-exclamation-diamond",
  resmi_arac: "bi-briefcase", sessiz_kamera: "bi-camera-video-off", kamera_arizasi: "bi-camera-video-off",
  sunucu_kesintisi: "bi-power", bildirim_hatasi: "bi-bell-slash", bariyer_hatasi: "bi-door-closed",
  disk_doluyor: "bi-hdd", disk_hatasi: "bi-hdd", yedek_bozuk: "bi-archive", sertifika_bitiyor: "bi-shield-exclamation", kamera_ayari: "bi-sliders", anpr_motoru: "bi-gpu-card", yazilim_guncellemesi: "bi-arrow-up-circle", performans: "bi-activity", led_panel: "bi-hdd-network", led_ayar: "bi-hdd-network" };
function _gecenSure(iso) {
  const dk = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (dk < 1) return "az önce";
  if (dk < 60) return `${dk} dk önce`;
  if (dk < 1440) return `${Math.round(dk / 60)} sa önce`;
  return new Date(iso).toLocaleDateString("tr-TR");
}
function _sifresizAgBaglantisi() {
  const h = location.hostname;
  return location.protocol === "http:" && !["localhost", "127.0.0.1", "[::1]", "::1"].includes(h);
}
async function kontrolDikkatYukle(iceride) {
  const liste = document.getElementById("kmDikkatListe");
  if (!liste) return;
  if (iceride === undefined) iceride = await apiCagir("/araclar/iceridedurum").catch(() => null);
  let alarmlar = [];
  try { alarmlar = await apiCagir("/alarmlar?sadece_acik=true&limit=8&haric_tip=yetkisiz_arac&haric_tip=suresi_dolmus"); }
  catch (e) { liste.innerHTML = `<li class="km-bos text-danger">${escapeHtml(e.message)}</li>`; return; }
  const satirlar = [];
  // 2026-11-06: panel ağdan şifresiz (http://) açıldıysa yöneticiye söyle -- parolalar ağda açık gider.
  if (_sifresizAgBaglantisi() && rolYeterli("yonetici")) satirlar.push(`<li><a class="km-satir kritik" href="/kilavuz#https" target="_blank" rel="noopener">
      <i class="bi bi-unlock"></i><span><b>Panel şifresiz bağlantıyla açıldı (HTTP)</b>
      <small>Ağdaki biri giriş parolalarını görebilir · HTTPS'i açma adımları</small></span></a></li>`);
  if (iceride?.uyarili_sayisi) satirlar.push(`<li><button type="button" class="km-satir uyari" data-km-sekme="#iceride-sekme">
      <i class="bi bi-hourglass-split"></i><span><b>${iceride.uyarili_sayisi} ziyaretçi uzun süredir içeride</b>
      <small>${iceride.uyari_saat} saatten uzun kalanlar · listeyi açın</small></span></button></li>`);
  if (iceride?.onaysiz?.length) satirlar.push(`<li><button type="button" class="km-satir uyari" data-km-sekme="#iceride-sekme">
      <i class="bi bi-person-exclamation"></i><span><b>${iceride.onaysiz.length} araç onaylanmadan girdi</b>
      <small>Son 24 saat · kimin misafiri olduğunu işleyin</small></span></button></li>`);
  alarmlar.forEach(a => satirlar.push(`<li><button type="button" class="km-satir ${["kara_liste", "klon_plaka"].includes(a.alarm_tipi) ? "kritik" : ""}"
      ${a.kayit_id ? `data-km-kayit="${a.kayit_id}"` : ""}>
      <i class="bi ${_DIKKAT_IKON[a.alarm_tipi] || "bi-exclamation-triangle"}"></i>
      <span><b>${escapeHtml(alarmTipiEtiketi(a.alarm_tipi))}${a.plaka_no && a.plaka_no !== "-" ? ` · ${escapeHtml(a.plaka_no)}` : ""}</b>
      <small>${escapeHtml((a.mesaj || "").slice(0, 140))}</small></span>
      <time>${_gecenSure(a.tarih_saat)}</time></button>
      ${rolYeterli("operatör") ? `<button type="button" class="km-okundu" data-km-okundu="${a.id}" title="Okundu" aria-label="Okundu işaretle"><i class="bi bi-check2"></i></button>` : ""}</li>`));
  liste.innerHTML = satirlar.join("") || '<li class="km-bos"><i class="bi bi-check2-circle"></i> Dikkat gerektiren bir şey yok.</li>';
  const sayi = document.getElementById("kmDikkatSayi");
  if (sayi) { sayi.textContent = satirlar.length; sayi.classList.toggle("d-none", !satirlar.length); }
}
document.getElementById("kmDikkatListe")?.addEventListener("click", async (e) => {
  const okundu = e.target.closest("[data-km-okundu]");
  if (okundu) {
    try { await apiCagir(`/alarmlar/${okundu.dataset.kmOkundu}/okundu`, { method: "PATCH" }); } catch (err) { toastGoster(err.message, "hata"); }
    kontrolDikkatYukle();
    return;
  }
  const satir = e.target.closest(".km-satir");
  if (!satir) return;
  if (satir.dataset.kmKayit) olayDetayAc(Number(satir.dataset.kmKayit));
  else if (satir.dataset.kmSekme) sekmeAc(satir.dataset.kmSekme);
});

async function panelYenile() {
  try {
    nizamiyeSemasiniYukle();
    const ist = await apiCagir("/kayitlar/istatistik");
    document.getElementById("istToplam").textContent = ist.toplam_kayit;
    document.getElementById("istBugun").textContent = ist.bugunku_kayit;
    document.getElementById("istYetkisiz").textContent = ist.yetkisiz_giris_denemesi;
    document.getElementById("istKisi").textContent = ist.aktif_kisi_sayisi;
    const elKL = document.getElementById("istKaraListe");
    if (elKL) elKL.textContent = ist.kara_liste_gecis ?? 0;
    const elKLS = document.getElementById("istKaraListeSayisi");
    if (elKLS) elKLS.textContent = ist.kara_liste_kayit_sayisi ?? 0;

    // Araç içeride sayısı
    const yaz = (id, deger) => { const el = document.getElementById(id); if (el) el.textContent = deger ?? 0; };
    yaz("kmGiris", ist.bugun_giris); yaz("kmCikis", ist.bugun_cikis);
    yaz("kmZiyaretci", ist.bugun_ziyaretci); yaz("kmKaraListe", ist.bugun_kara_liste);
    document.getElementById("kmKaraListe")?.classList.toggle("text-danger", (ist.bugun_kara_liste || 0) > 0);
    apiCagir("/araclar/iceridedurum").then(d => {
      const el = document.getElementById("istIceride");
      if (el) el.textContent = d.iceride_sayisi;
      const z = document.getElementById("kmIcerideZiyaretci");
      if (z) z.textContent = d.ziyaretci_sayisi ? `${d.ziyaretci_sayisi} ziyaretçi` : "";
      kontrolDikkatYukle(d);
    }).catch(() => kontrolDikkatYukle(null));

    const kayitlar = await apiCagir("/kayitlar?limit=10");
    const canliOlaylar = document.getElementById("canliOlaylar");
    if (canliOlaylar) {
      // 2026-10-14 kullanıcı isteği: yetkisiz / süresi dolmuş araç alarmları
      // bu listede ayrı (ünlemli) satır olarak çıkmasın -- aynı geçiş hemen
      // altındaki son geçiş satırında zaten yetki durumuyla işaretli. Kara
      // liste, şüpheli araç ve sistem (kamera, disk, bariyer) alarmları
      // görünmeye devam eder.
      const alarmlar = await apiCagir("/alarmlar?sadece_acik=true&limit=4&haric_tip=yetkisiz_arac&haric_tip=suresi_dolmus");
      // 2026-09-23 KULLANICI GERİ BİLDİRİMİ (birebir): "şu ekranda son
      // geçişlerde tüm alarmlar okundu işaretle demeden son giriş yapan
      // araçların ekranı açılmıyor onları da otomatik yapar mısın" --
      // alarm satırları (ör. "Yetkisiz araç") önceden yalnızca "okundu
      // işaretle" düğmesine sahipti, satırın KENDİSİNE tıklamak hiçbir şey
      // yapmıyordu; kullanıcı aynı geçişin ayrıntısını görebilmek için önce
      // "tüm alarmlar okundu işaretle"ye basıp alarm satırının kaybolup
      // yerine (eğer son 8 kayıt içindeyse) tıklanabilir bir "son geçiş"
      // satırının görünmesini bekliyordu. Artık models.Alarm.kayit_id (bkz.
      // schemas.AlarmCevap) doluysa satırın kendisi de aynı olayDetayAc(id)
      // ile açılıyor -- diğer "son geçiş" satırlarıyla BİREBİR aynı davranış.
      // "Okundu işaretle" düğmesi kendi tıklamasını event.stopPropagation()
      // ile durdurup yalnızca kendi işlevini yapmaya devam eder.
      const alarmSatirlari = alarmlar.map(a => {
        const tiklanabilirMi = a.kayit_id != null;
        const tiklanabilirOznitelikler = tiklanabilirMi
          ? ` role="button" tabindex="0" onclick="olayDetayAc(${a.kayit_id})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();olayDetayAc(${a.kayit_id})}"`
          : "";
        return `<div class="event-row alarm-row${tiklanabilirMi ? " alarm-row-tiklanabilir" : ""}"${tiklanabilirOznitelikler}><div class="event-icon blocked"><i class="bi bi-exclamation-triangle-fill"></i></div><div class="event-main"><strong>${escapeHtml(a.plaka_no)}</strong><span>${alarmTipiEtiketi(a.alarm_tipi)}</span></div>${rolYeterli("operatör") ? `<button class="btn btn-sm btn-light" title="Okundu işaretle" aria-label="Okundu işaretle" onclick="event.stopPropagation(); alarmOkundu(${a.id})"><i class="bi bi-check2"></i></button>` : ""}</div>`;
      }).join("");
      const olaySatirlari = kayitlar.slice(0, 8).map(k => _canliOlayHtml(k)).join("");
      canliOlaylar.innerHTML = alarmSatirlari + olaySatirlari || '<div class="empty-state">Henüz geçiş kaydı yok</div>';
      // Yukarıdaki satırlardaki `data-goruntu-yolu` taşıyan (henüz src'siz)
      // <img>'lere korumalı görseli asenkron olarak atar (bkz. fonksiyonun
      // kendi docstring'i, gecis-karti/kayıtlar tablosuyla AYNI kalıp).
      korumaliGorselleriYukle(canliOlaylar);
    }
    _kayitCacheBirlestir(kayitlar);
    const canliYenileme = document.getElementById("canliYenileme");
    if (canliYenileme) canliYenileme.textContent = new Date().toLocaleTimeString("tr-TR");
    if (mevcutRol === "güvenlik") guvenlikVardiyaDurumunuGuncelle();
  } catch (e) {
    _yuklemeHatasi("Panel", e);
  }
}

// ---------------------- SON GEÇİŞLER (sınırsız, sayfalama destekli) ----------------------
// 2026-09-23 kullanıcı isteği: "Panel ekranında sadece Son geçişleri görmek
// istiyorum bir de son geçişler sınırlı olmasın sayfa geçişleri de olmasını
// istiyorum" -- Panel sekmesindeki eski "Son Kayıtlar" kutusu (bkz. yukarıdaki
// panelYenile'nin ESKİ sürümü) her zaman yalnızca en son 10 kaydı gösteriyordu
// ve önceki/sonraki sayfa GEZİNMESİ YOKTU. Panel artık YALNIZCA bu bölümü
// içeriyor (istatistik/grafik/nizamiye durumu gibi diğer her şey, kullanıcının
// tercihiyle, ayrı bir "Kontrol Merkezi" sekmesine taşındı, bkz. index.html).
// Bu fonksiyon, Kayıtlar sekmesindeki kayitlariYukle/sayfaDegistir ile AYNI
// sayfalama desenini (limit/offset + /kayitlar/sayfa-bilgisi) kullanır, ama
// FİLTRE alanları olmadan -- bu ekranın tek amacı ham, kesintisiz bir geçiş
// akışı sunmak.
//
// 2026-09-24 kullanıcı geri bildirimi: "sol taraf 16 araç gösterirken 1.
// sayfada sağ taraf 10 tane araç kaydı gösteriyor, sayfa geçişi yaptığımda
// eksik yansımalar oluyor". İKİ AYRI kök neden bulunup ikisi de düzeltildi:
//
// 1) DENGESİZ SÜTUNLAR: önceden TEK bir karma sorgu (`/kayitlar?limit=25`,
//    yön filtresi YOK) çekilip GİRİŞ/ÇIKIŞ'a istemci tarafında ayrılıyordu.
//    Öz-hizmet giriş/çıkış modelinde (bkz. 2026-09-20 notu) iki yön eşit
//    sıklıkta olmadığından, paylaşılan 25'lik pencere neredeyse HER ZAMAN
//    dengesiz bölünüyordu (ör. 16 giriş / 10 çıkış toplamı bile 25'i geçebilir
//    -- otomatik yenilemeler arada yeni kayıt eklediği için iki çağrı arasında
//    kaymalar da olabiliyordu). DAHA KÖTÜSÜ: bir yönün kaydı seyrekse, o
//    yönün ızgarası sayfalar boyu "kayıt yok" gösterip aslında var olan
//    kayıtlara ulaşmak için gereksiz yere çok sayfa tıklamak gerekiyordu --
//    "daha verimli olsun" isteğinin karşılığı budur. ÇÖZÜM: backend'e eklenen
//    `yon` filtresiyle (bkz. main.py::kayitlari_listele) artık GİRİŞ ve ÇIKIŞ
//    ayrı ayrı, HER BİRİ KENDİ limit/offset'iyle çekiliyor -- her ızgara,
//    kendi türünden yeterince kayıt olduğu sürece HER SAYFADA dolu (25 kart)
//    görünür; sayfa sayısı iki yönden UZUN olanına göre belirlenir (kısa olan
//    yön biterse -- bu artık GERÇEKTEN son sayfasına gelindiği anlamına gelir,
//    rastgele bir bölünme kazası değil).
//
// 2) "EKSİK YANSIMALAR" (sayfa geçişken): bu fonksiyon hem "Önceki/Sonraki"
//    tıklamasıyla HEM DE otomatik yenilemelerle (SSE debounce'u, 15sn'lik
//    kalp atışı) `sifirla=false` ile çağrılıyor -- yani AYNI ANDA birden
//    fazla çağrı iç içe geçebiliyordu. Önceki kod, `await` sonrasında sayfa
//    numarasını (_sonGecislerSayfa) TEKRAR OKUYUP etiketi/butonları ona göre
//    çiziyordu -- ama o ana kadar kullanıcı "Sonraki"ye bir kez daha basmışsa
//    bu değişken artık İLERİ gitmiş oluyordu. Sonuç: yavaş/geç dönen ESKİ bir
//    isteğin verisi, YENİ sayfa numarasının etiketiyle ekrana yazılıyordu
//    (veya ağ sırası tersine döndüyse eski istek yeni isteğin ÜZERİNE yazıp
//    doğru veriyi siliyordu) -- kullanıcının "eksik yansımalar" dediği tam
//    olarak budur. ÇÖZÜM: her çağrıya artan bir "istek numarası" veriliyor;
//    yanıt geldiğinde hâlâ EN SON başlatılan istek DEĞİLSE (araya başka bir
//    çağrı girmişse) sonuç sessizce atılıyor, DOM'a hiç dokunulmuyor -- ekranda
//    her zaman yalnızca en son istenen sayfa görünür.
let _sonGecislerSayfa = 0;
const _sonGecislerLimit = 25;
let _sonGecislerIstekNo = 0;

async function sonGecislerYukle(sifirla = true) {
  if (sifirla) _sonGecislerSayfa = 0;
  const istekNo = ++_sonGecislerIstekNo;
  const sayfa = _sonGecislerSayfa; // bu isteğin ait olduğu sayfa -- await sonrası tekrar okunmaz (bkz. yukarıdaki 2. madde)
  const ortakParams = { limit: _sonGecislerLimit, offset: sayfa * _sonGecislerLimit };
  try {
    const [girisKayitlari, cikisKayitlari, girisSayfaBilgisi, cikisSayfaBilgisi] = await Promise.all([
      apiCagir(`/kayitlar?${new URLSearchParams({ ...ortakParams, yon: "giris" }).toString()}`),
      apiCagir(`/kayitlar?${new URLSearchParams({ ...ortakParams, yon: "cikis" }).toString()}`),
      apiCagir(`/kayitlar/sayfa-bilgisi?${new URLSearchParams({ limit: _sonGecislerLimit, yon: "giris" }).toString()}`),
      apiCagir(`/kayitlar/sayfa-bilgisi?${new URLSearchParams({ limit: _sonGecislerLimit, yon: "cikis" }).toString()}`),
    ]);
    // Araya (bu istek başladıktan SONRA) başka bir sonGecislerYukle çağrısı
    // girdiyse -- ör. kullanıcı "Sonraki"ye tekrar bastı veya bir SSE olayı
    // arka planda yeniden yükleme tetikledi -- bu artık BAYAT bir yanıt: DOM'a
    // hiç dokunma, en son (daha yeni) çağrının kendi yanıtı ekranı zaten
    // güncelleyecek/güncelledi.
    if (istekNo !== _sonGecislerIstekNo) return;

    _kayitCacheBirlestir(girisKayitlari);
    _kayitCacheBirlestir(cikisKayitlari);

    const toplam = girisSayfaBilgisi.toplam + cikisSayfaBilgisi.toplam;
    const sayfaSayisi = Math.max(1, girisSayfaBilgisi.sayfa_sayisi, cikisSayfaBilgisi.sayfa_sayisi);
    const sayacEl = document.getElementById("sonGecislerSayac");
    if (sayacEl) sayacEl.textContent = `${toplam} geçiş · Sayfa ${sayfa + 1}/${sayfaSayisi}`;

    // Artık her ızgara KENDİ yönünden gelen, kendi limit/offset'iyle çekilmiş
    // kayıtları gösteriyor -- bkz. yukarıdaki 1. madde. Sunucudan gelen sıra
    // (en yeniden en eskiye) korunuyor.
    const girisGrid = document.getElementById("sonGecislerGirisGrid");
    const cikisGrid = document.getElementById("sonGecislerCikisGrid");
    if (girisGrid && cikisGrid) {
      girisGrid.innerHTML = girisKayitlari.map(_gecisKartiOlustur).join("") || '<div class="empty-state">Bu sayfada giriş kaydı yok</div>';
      cikisGrid.innerHTML = cikisKayitlari.map(_gecisKartiOlustur).join("") || '<div class="empty-state">Bu sayfada çıkış kaydı yok</div>';
      korumaliGorselleriYukle(girisGrid);
      korumaliGorselleriYukle(cikisGrid);
    }

    const sayfaEl = document.getElementById("sonGecislerSayfalama");
    if (sayfaEl) {
      const onceki = sayfa > 0;
      const sonraki = sayfa < sayfaSayisi - 1;
      sayfaEl.innerHTML = `
        <div class="d-flex gap-2">
          <button class="btn btn-sm btn-outline-secondary" ${!onceki ? "disabled" : ""} onclick="sonGecislerSayfaDegistir(-1)"><i class="bi bi-chevron-left"></i> Önceki</button>
          <button class="btn btn-sm btn-outline-secondary" ${!sonraki ? "disabled" : ""} onclick="sonGecislerSayfaDegistir(1)">Sonraki <i class="bi bi-chevron-right"></i></button>
        </div>
        <span class="small text-muted">${girisKayitlari.length + cikisKayitlari.length ? `Sayfa başına en fazla ${_sonGecislerLimit} giriş + ${_sonGecislerLimit} çıkış · toplam ${toplam}` : ""}</span>`;
    }
  } catch (e) {
    if (istekNo !== _sonGecislerIstekNo) return; // bayat bir isteğin hatası -- yok say
    console.error("Son Geçişler yüklenemedi:", e);
  }
}

function sonGecislerSayfaDegistir(delta) {
  _sonGecislerSayfa = Math.max(0, _sonGecislerSayfa + delta);
  sonGecislerYukle(false);
}

// "Son Geçişler" ızgarasındaki TEK bir kartın HTML'i (bkz. sonGecislerYukle).
// 2026-09-23 kullanıcı isteği (başka bir ANPR panelinden ekran görüntüsüyle):
// eski tablo satırı yerine, görsel üzerine plaka+tarih bindirilmiş bir kart.
//
// Eski tablodaki bilgilerden HİÇBİRİ sessizce kaybolmadı:
// - "Durum" (yetkili/yetkisiz/kara liste vb.) -- artık kartın SOL KENAR
//   ŞERİDİNDE (durum-* sınıfı, badge-* ile AYNI renk paletini kullanır, bkz.
//   style.css) VE görsel üzerindeki rozette (durumRozeti) korunuyor. Bu,
//   güvenlik personelinin "Yetkisiz araç" gibi durumları tablo sütunu
//   olmadan da tek bakışta ayırt edebilmesi için bilinçli bir tercih --
//   yalnızca yön (giriş/çıkış) başlık şeridine göre renklendirseydik bu
//   kritik bilgi kaybolurdu.
// - "Kişi/Tip" rozeti (tipRozeti) kartlara TAŞINMADI (kullanıcının kabul
//   ettiği bilinçli bir sadeleştirme) -- kartın tamamına tıklayınca açılan
//   olayDetayAc() detay modalında hâlâ "Araç Tipi" olarak gösteriliyor.
// - "İsim" ve "Vardiya" kart altında küçük, ikincil bir satırda korunuyor.
//
// 2026-09-24 kullanıcı isteği: "son geçişlerde direkt araç resmine
// tıkladığımda büyük ekranda araç görüntüsü açılmasın not ekleme sayfası
// gelsin". ESKİ davranış: tıklama İKİYE ayrılmıştı -- görsel `.thumb`
// sınıfını taşıyordu ve dosyanın üstündeki paylaşılan `.thumb`/`.zoomable-img`
// document-level tıklama delegasyonu üzerinden büyütme/lightbox
// (buyukGorselAc) açıyordu; yalnızca plaka/tarih şeridi ve not ikonu
// olayDetayAc(id) ile detay/not modalini açıyordu. Artık görsel `.thumb`
// sınıfını TAŞIMIYOR (bkz. style.css::.gecis-karti-gorsel notu) -- bunun
// yerine kartın HER ÜÇ tıklanabilir alanı da (görsel, plaka/tarih şeridi,
// not ikonu) AYNI olayDetayAc(id) detay/not modalini açıyor. Görsel yine de
// kendi onclick/onkeydown'ını taşıyor (kartın TAMAMINA tek bir onclick
// eklenmedi) -- salt erişilebilirlik/tutarlılık için, üç alan da birbirinden
// bağımsız ayrı düğmeler gibi davranmaya devam ediyor. Büyük/yakınlaştırılmış
// görseli görmek isteyen kullanıcı artık açılan detay modalindeki görsele
// tıklayabilir (o hâlâ `.zoomable-img`, bkz. #olayModalGorsel).
function _gecisKartiOlustur(k) {
  const yonSinifi = k.yon === "giris" ? "yon-giris" : "yon-cikis";
  const yonEtiketi = k.yon === "giris" ? "GİRİŞ" : "ÇIKIŞ";
  const isim = kayitIsimGoster(k);
  const isimBos = isim === '<span class="text-muted">-</span>';
  // İsim boşsa (kişiye/misafire bağlı değilse) yalnızca "- · A" gibi anlamsız
  // bir tire kalmasın diye, alt bilgi satırı yalnızca GERÇEKTEN dolu olan
  // parçalardan (isim, vardiya) kuruluyor.
  const altBilgiParcalari = [isimBos ? null : isim, k.vardiya_adi ? escapeHtml(k.vardiya_adi) : null].filter(Boolean);
  return `
    <div class="gecis-karti durum-${k.yetki_durumu === "yetkili" && (k.kisi_tip_anlik === "vip" || k.kisi_tip_anlik === "alt_isveren") ? k.kisi_tip_anlik : escapeHtml(k.yetki_durumu)} ${yonSinifi}">
      <div class="gecis-karti-baslik">
        <span class="gecis-karti-kamera" title="${escapeHtml(k.kamera_id)}">${escapeHtml(k.kamera_id)} - ${yonEtiketi}</span>
        <button class="gecis-karti-not-btn" onclick="olayDetayAc(${k.id})" title="${k.not_metni ? "Not var, görmek için tıklayın" : "Detay / not ekle"}" aria-label="Detay ve not">
          <i class="bi ${k.not_metni ? "bi-chat-left-text-fill" : "bi-chat-left-text"}"></i>
        </button>
      </div>
      <div class="gecis-karti-gorsel-wrap">
        ${k.goruntu_yolu
          ? `<img class="gecis-karti-gorsel" data-goruntu-yolu="${escapeHtml(k.goruntu_yolu)}" role="button" tabindex="0" onclick="olayDetayAc(${k.id})" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();olayDetayAc(${k.id})}" alt="${escapeHtml(k.plaka_no)} geçiş görseli, detay ve not eklemek için tıklayın veya Enter'a basın">`
          : `<div class="gecis-karti-gorsel-yok"><i class="bi bi-camera-video-off"></i></div>`}
        <span class="gecis-karti-durum-rozeti">${durumRozeti(k.yetki_durumu, k.kisi_tip_anlik, k.kisi_departman)}</span>
        <button class="gecis-karti-alt-serit" onclick="olayDetayAc(${k.id})" title="Kaydı görüntüle">
          <span class="gecis-karti-plaka">${escapeHtml(k.plaka_no)}</span>
          <span class="gecis-karti-tarih">${tarihFormatla(k.tarih_saat)}</span>
        </button>
      </div>
      ${altBilgiParcalari.length ? `<div class="gecis-karti-footer small text-muted">${altBilgiParcalari.join(" · ")}</div>` : ""}
    </div>`;
}

// Güvenlik personeli için teşhis: sunucunun "şu an" bilgisi + kullanıcının
// kendi vardiya OTURUMLARI (2026-09-20: öz-hizmet giriş/çıkış tabanlı sisteme
// geçildi, bkz. backend/main.py::vardiya_oturumu_durumum ve README'deki aynı
// tarihli not). 2026-09-18 kullanıcı geri bildirimi -- vardiyası olmasına
// rağmen canlı geçişlerin Kayıtlar sekmesinde görünmediği bildirilmişti --
// bu, filtrenin NEDEN boş kaldığını sunucu/istemci saat karşılaştırmasıyla
// teşhis etmeye yarar; aynı gerekçe öz-hizmet sistemi için de geçerli.
// Kontrol Merkezi sekmesindeki vardiya durum şeridi (bkz. index.html
// #vardiyaHeroSeridi, "benzersiz ana sayfa" isteği, 2026-09-21; 2026-09-23'te
// bu şerit -- Panel sekmesinin geri kalanıyla birlikte -- Panel'den ayrı bir
// "Kontrol Merkezi" sekmesine taşındı, bkz. sonGecislerYukle'nin üstündeki
// not). Ayrı bir uç nokta çağırmaz --
// guvenlikVardiyaDurumunuGuncelle'nin ZATEN çektiği /vardiya-oturumlari/durumum
// yanıtını (d) yeniden kullanır, bu yüzden bu fonksiyon o fonksiyonun İÇİNDEN
// çağrılır, ayrı bir async akış olarak DEĞİL.
function _vardiyaHeroSeridiniGuncelle(d) {
  const heroEl = document.getElementById("vardiyaHeroSeridi");
  if (!heroEl) return;
  if (!d || !d.rol_guvenlik_mi) { heroEl.classList.add("d-none"); heroEl.innerHTML = ""; return; }
  const grupMu = !!d.vardiya_adi;
  const adEtiketi = grupMu ? `"${escapeHtml(d.vardiya_adi)}" Vardiyası` : "Vardiyanız";
  const acikOturum = (d.oturumlar || []).find(o => o.devam_ediyor);
  let sinif, ozet;
  if (acikOturum) {
    const simdi = new Date(d.sunucu_simdiki_zaman);
    const giris = new Date(acikOturum.giris_zamani);
    const gecenDk = (simdi - giris) / 60000;
    const kalanDk = VARDIYA_MAKS_SURE_SAAT_DK - gecenDk;
    sinif = "active";
    ozet = kalanDk > 0
      ? `${_saatDkMetni(gecenDk)} önce giriş yapıldı · ${_saatDkMetni(kalanDk)} sonra otomatik kapanacak`
      : "8 saatlik süre doldu, sıradaki otomatik kapanma taramasında kapatılacak";
  } else {
    sinif = "inactive";
    ozet = "Şu an açık bir oturum yok";
  }
  heroEl.classList.remove("d-none");
  heroEl.className = `shift-banner mb-3 ${sinif}`;
  heroEl.innerHTML = `<div class="shift-dot"></div><div><strong>${adEtiketi} ${acikOturum ? "aktif" : "kapalı"}</strong><span>${ozet}</span></div>`;
}

async function guvenlikVardiyaDurumunuGuncelle() {
  const el = document.getElementById("guvenlikVardiyaDurumu");
  if (!el || mevcutRol !== "güvenlik") return;
  try {
    const d = await apiCagir("/vardiya-oturumlari/durumum");
    _vardiyaHeroSeridiniGuncelle(d);
    if (!d.rol_guvenlik_mi) { el.innerHTML = ""; return; }
    const sunucuSaati = tarihFormatla(d.sunucu_simdiki_zaman);
    const istemciSaati = tarihFormatla(new Date().toISOString());
    // "Vardiya Grupları" (2026-09-21): vardiya_adi doluysa bu bilgi ARTIK
    // yalnızca bu hesabı değil, AYNI grubu paylaşan tüm hesapları yansıtır
    // (bkz. backend/main.py::vardiya_oturumu_durumum) -- metin buna göre
    // netleştirilir, aksi halde "vardiyanız açık/kapalı" ifadesi başka bir
    // hesabın oturumuna dayandığında kafa karıştırıcı olurdu.
    const grupMu = !!d.vardiya_adi;
    const aktifDurum = d.su_an_aktif_vardiya_var_mi
      ? `<span class="text-success fw-bold"><i class="bi bi-check-circle-fill"></i> ${grupMu ? `"${escapeHtml(d.vardiya_adi)}" vardiya grubunda şu an AÇIK bir oturum var` : "Vardiyanız şu an AÇIK (giriş yaptığınızdan beri)"}</span>`
      : `<span class="text-danger fw-bold"><i class="bi bi-x-circle-fill"></i> ${grupMu ? `"${escapeHtml(d.vardiya_adi)}" vardiya grubunda şu an AÇIK bir oturum YOK` : "Şu an açık bir vardiyanız YOK -- çıkış yapmış görünüyorsunuz"}</span>`;
    let oturumListesi = "";
    if (!d.toplam_oturum_sayisi) {
      oturumListesi = '<div class="text-warning">Hiç vardiya oturumu yok -- bu normalde olmamalı (her girişte otomatik açılır), lütfen sayfayı yenileyin.</div>';
    } else {
      const satirlar = (d.oturumlar || []).map(o => {
        const rozet = o.devam_ediyor ? '<span class="badge bg-success">devam ediyor</span>' : '<span class="badge bg-secondary">kapandı</span>';
        const cikisMetni = o.cikis_zamani ? tarihFormatla(o.cikis_zamani) : "devam ediyor";
        return `<div>${tarihFormatla(o.giris_zamani)} → ${cikisMetni} ${rozet}</div>`;
      }).join("");
      oturumListesi = `<div class="mt-1">Son ${d.oturumlar.length} ${grupMu ? `"${escapeHtml(d.vardiya_adi)}" vardiya grubu` : "vardiya"} oturumu:</div>${satirlar}`;
    }
    el.innerHTML = `<div>Sunucu saati: <strong>${sunucuSaati}</strong> · Tarayıcınızın saati: <strong>${istemciSaati}</strong></div><div>${aktifDurum}</div>${oturumListesi}` +
      (sunucuSaati !== istemciSaati ? '<div class="text-warning mt-1"><i class="bi bi-exclamation-triangle-fill"></i> Sunucu ile tarayıcınızın saati farklı görünüyor -- kayıt görünürlüğü SUNUCU saatine göre belirlenir.</div>' : "");
  } catch (e) {
    el.textContent = "Vardiya durumu alınamadı: " + e.message;
    const heroEl = document.getElementById("vardiyaHeroSeridi");
    if (heroEl) heroEl.classList.add("d-none");
  }
}

async function alarmOkundu(id) {
  try {
    await apiCagir(`/alarmlar/${id}/okundu`, { method: "PATCH" });
    panelYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

// 2026-09-25 (sistem taraması): olayDetayAc birden çok ağ isteği bekliyor
// (kayıt, kişi, erişim noktaları, siteler). Kullanıcı iki farklı geçişe art
// arda hızlıca tıklarsa (ya da bir satıra tıklarken yeni bir SSE bildirimine
// tıklarsa), İLK tıklamanın geç dönen cevabı modali ikinci aracın
// bilgileriyle doldurduktan SONRA eski aracın plakası/fotoğrafıyla ÜZERİNE
// yazabiliyordu -- operatör yanlış araca not yazabilir/yanlış kaydı
// onaylayabilirdi. `sonGecislerYukle`/`kayitlariYukle`'deki aynı istek sıra
// numarası deseniyle yalnızca EN SON açılma isteği modali doldurur.
let _olayDetayIstekNo = 0;

// YANLIŞ ARACA NOT (2026-10-30): yeni geçiş gelince "Son Geçişler" listesi ve
// bildirim balonları yer değiştirir; tam o anda yapılan tıklama başka bir aracın
// satırına düşebilir. Liste değiştikten sonraki kısa sürede fareyle/dokunarak
// yapılan açma yok sayılır (görevli doğru satıra tekrar basar).
let _sonListeDegisimi = 0;
function _listeYeniDegistiMi() {
  const olay = window.event;
  if (!olay || olay.type !== "click" || Date.now() - _sonListeDegisimi > 900) return false;
  toastGoster("Liste yeni bir geçişle değişti. Açmak istediğiniz araca tekrar basın.", "uyari");
  return true;
}

async function olayDetayAc(id) {
  if (_listeYeniDegistiMi()) return;
  const istekNo = ++_olayDetayIstekNo;
  let kayit = sonKayitlarCache.find(item => item.id === id);
  if (!kayit) {
    // 2026-09-23 KRİTİK HATA DÜZELTMESİ (gerçek kullanıcı geri bildirimi:
    // "tüm alarmlar okundu işaretle demeden son giriş yapan araçların ekranı
    // açılmıyor"): sonKayitlarCache yalnızca panelYenile'nin çektiği "son 10"
    // kaydı tutuyor (bkz. dosyanın başındaki değişkenin tanımı ve
    // _kayitCacheBirlestir). "Son Geçişler" widget'ındaki bir ALARM satırına
    // (ör. "Yetkisiz araç") bağlı kayıt, aradan geçen başka trafik yüzünden
    // bu "son 10" listesinin dışında kalmışsa, önceden bu fonksiyon burada
    // SESSİZCE `return` ediyordu -- kullanıcı satıra tıklayınca HİÇBİR ŞEY
    // olmuyordu, tüm alarmlar okundu işaretlenip panel yenilendiğinde kayıt
    // tesadüfen tekrar "son 10" içine girince çalışıyormuş GİBİ görünüyordu.
    // Artık önbellekte yoksa kayıt doğrudan sunucudan (GET /kayitlar/{id})
    // çekilip önbelleğe eklenir; bu da başarısız olursa (kayıt silinmiş,
    // vardiya/kamera erişimi yetersiz vb.) sessiz kalmak yerine kullanıcıya
    // AÇIKÇA bir hata bildirilir.
    try {
      kayit = await apiCagir(`/kayitlar/${id}`);
      _kayitCacheYerindeGuncelle(kayit);
    } catch (e) {
      if (istekNo !== _olayDetayIstekNo) return;
      toastGoster("Kayıt açılamadı: " + e.message, "hata");
      return;
    }
    if (istekNo !== _olayDetayIstekNo) return;
  }
  // 2026-09-22 KRİTİK HATA DÜZELTMESİ: bu fonksiyon YENİ bir SSE bildirimine
  // tıklanınca da çağrılıyor (bkz. sseBaslat içindeki toastGoster(...,
  // () => olayDetayAc(kayit.id)) çağrısı). #gorselBuyutModal, kendisini
  // AÇTIĞI modalin (bu modal dahil) önünde görünmesi için bilinçli olarak
  // her zaman en yüksek z-index'e sahip (bkz. style.css notu, 2026-09-22
  // önceki düzeltme). Ama bu SABİT yüksek z-index, o lightbox açıkken
  // SONRADAN gösterilen bu modali de (yeni aracın bilgisiyle güncellenmiş
  // olsa bile) görsel olarak KAPATIYORDU -- kullanıcı bildirimine tıklamasına
  // rağmen ekranda eski, artık geçersiz büyütülmüş fotoğraf kalmaya devam
  // ediyordu, yeni aracı görmek için onu elle kapatması gerekiyordu. Bu
  // modal her (yeniden) gösterildiğinde, eğer lightbox hâlâ açıksa önce onu
  // kapatıyoruz ki altındaki (az önce güncellenen) bu modal görünür olsun.
  bootstrap.Modal.getInstance(document.getElementById("gorselBuyutModal"))?.hide();
  // Kişi ve erişim noktası istekleri birbirinden bağımsız -- paralel çek.
  const [detay, noktalar] = await Promise.all([
    kayit.kisi_id ? apiCagir(`/kisiler/${kayit.kisi_id}`).catch(() => null) : Promise.resolve(null),
    apiCagir("/noktalar").catch(() => []),
  ]);
  if (istekNo !== _olayDetayIstekNo) return;
  // Kameranın bağlı olduğu erişim noktasını (ve varsa sitesini/bariyerini) bul —
  // kameralar ile siteler/bariyerler arasındaki tek bağlantı Nokta kaydıdır.
  // ÖNEMLİ (2026-09-21, "id vs ad" hata sınıfı -- bkz. schemas.NoktaCevap.
  // kamera_adi'nin docstring'i): kayit.kamera_id HER ZAMAN kameranın "ad"
  // alanıdır, Nokta.kamera_id ise "id"dir -- bu yüzden burada n.kamera_id
  // DEĞİL, sunucunun ayrıca hesapladığı n.kamera_adi ile karşılaştırılır.
  // Eskiden n.kamera_id ile karşılaştırılıyordu ve id!=ad olduğu (yani
  // neredeyse HER kurulumda) bu eşleşme hiçbir zaman tutmuyor, "Bağlı site
  // tanımlı değil" her olayda sessizce gösteriliyordu.
  const nokta = (noktalar || []).find(n => n.kamera_adi && n.kamera_adi === kayit.kamera_id) || null;
  let siteAdi = null;
  if (nokta) {
    const siteler = await apiCagir("/siteler").catch(() => []);
    if (istekNo !== _olayDetayIstekNo) return;
    siteAdi = (siteler || []).find(s => s.id === nokta.site_id)?.ad || null;
  }
  const gorsel = document.getElementById("olayModalGorsel");
  const gorselYok = document.getElementById("olayModalGorselYok");
  if (kayit.goruntu_yolu) { korumaliGorselAta(gorsel, kayit.goruntu_yolu); gorsel.classList.remove("d-none"); gorselYok.classList.add("d-none"); } else { gorsel.removeAttribute("src"); gorsel.classList.add("d-none"); gorselYok.classList.remove("d-none"); }
  document.getElementById("olayModalTur").textContent = kayit.yetki_durumu === "yetkili" ? "TANIMLI ARAÇ"
    : kayit.yetki_durumu === "ziyaretci_onayli" ? "ZİYARETÇİ GİRİŞİ ONAYLANDI"
    : kayit.yetki_durumu === "suresi_dolmus" ? "ZİYARETÇİ GİRİŞİ" : "YETKİSİZ ARAÇ";
  document.getElementById("olayModalPlaka").textContent = kayit.plaka_no;
  document.getElementById("olayModalTarih").textContent = new Date(kayit.tarih_saat).toLocaleDateString("tr-TR");
  document.getElementById("olayModalSaat").textContent = new Date(kayit.tarih_saat).toLocaleTimeString("tr-TR");
  document.getElementById("olayModalSite").textContent = siteAdi || "Bağlı site tanımlı değil";
  document.getElementById("olayModalNokta").textContent = nokta?.ad || kayit.kamera_id;
  document.getElementById("olayModalYon").textContent = kayit.yon === "giris" ? "Giriş" : "Çıkış";
  // 2026-09-22 kullanıcı isteği: "tanımsız araç dediği yer boş dönüyorsa
  // onlar güncellensin" -- sistemde kayıtlı bir Kişi'ye (detay) bağlı
  // OLMAYAN bir kayıt için artık her zaman düz "Tanımsız araç" yerine,
  // varsa kaydın misafir_adi'sı (bkz. models.Kayit.misafir_adi, "Kaydı
  // Düzenle"/Ziyaretçi Girişi'nde girilebilir) gösteriliyor.
  document.getElementById("olayModalKisi").textContent = detay?.ad_soyad || kayit.misafir_adi || "Tanımsız araç";
  document.getElementById("olayModalDaire").textContent = detay?.daire_departman || "-";
  const aracMetni = kayit.arac_renk || "";
  document.getElementById("olayModalAracAlani").classList.toggle("d-none", !aracMetni);
  document.getElementById("olayModalArac").textContent = aracMetni || "-";
  document.getElementById("olayModalAracTipi").textContent = detay ? (detay.tip === "ziyaretci" ? "Ziyaretçi" : detay.tip === "vip" ? "Bölge Müdürü" : detay.tip === "alt_isveren" ? "Alt İşveren" : "Tanımlı") : (kayit.misafir_adi ? "Misafir" : "Tanımsız araç");
  // 2026-09-22: kullanıcı isteği -- "OCR güven skoru gibi şeyleri görmeme
  // gerek yok, onların yerine Not yazınca not bilgisi eklensin". GÜVEN
  // SKORU/OCR DÜZELTMESİ alanları (operasyonel personel için anlamsız, teknik
  // OCR ayrıntıları) kaldırıldı; yerine kaydın NOT alanı (Kayit.not_metni)
  // gösteriliyor. Bu bilgiler tamamen kaybolmuyor -- Excel/PDF dışa aktarımda
  // ve "Kaydı Düzenle" ekranında hâlâ mevcut, yalnızca bu hızlı-bakış
  // modalinden çıkarıldı.
  const notEl = document.getElementById("olayModalNot");
  notEl.textContent = kayit.not_metni || "-";
  notEl.title = kayit.not_metni || "";
  _olayModalAnalizButonunuAyarla(kayit);
  _olayModalNotButonunuAyarla(kayit);
  await _ziyaretciGirisiKutusunuAyarla(kayit);
  if (istekNo !== _olayDetayIstekNo) return;
  bootstrap.Modal.getOrCreateInstance(document.getElementById("olayDetayModal")).show();
}

// "Son Geçişler" panelinden (ve Ana Sayfa'daki son kayıtlar tablosundan)
// olayDetayAc() ile açılan TEK bir geçiş kaydına özel bu modal, kullanıcının
// başka ekranlarda (Kayıtlar/Kara Liste/Kişiler) zaten alışık olduğu, PLAKA
// bazlı tam geçmiş + manuel kayıt ekleme ekranına (plakaAnalizAc) da buradan
// erişim sağlar — bkz. kullanıcı isteği: "son geçişlerde gözüken plakalara
// da tıklandığında ziyaretçi ekleme aracın resmini görme kayıt etme gibi
// şeylerin aynısını görmek istiyorum". kayit.plaka_no zaten backend'de
// schemas.py::plaka_normalize ile harf/rakam/boşluk dışı karakterlerden
// arındırıldığı için burada güvenlidir; yine de HTML attribute'una GÖMMEK
// yerine (bkz. yukarıdaki data-plaka-analiz güvenlik notu) kapanışta doğrudan
// JS değişkeni olarak kullanılıyor.
function _olayModalAnalizButonunuAyarla(kayit) {
  const btn = document.getElementById("olayModalAnalizBtn");
  if (!btn) return;
  btn.onclick = () => {
    bootstrap.Modal.getInstance(document.getElementById("olayDetayModal"))?.hide();
    plakaAnalizAc(kayit.plaka_no);
  };
}

// 2026-09-22: "NOT" alanının yanındaki kalem ikonu -- kaydın notunu (ve
// gerekirse plaka/yön/durum/kişi eşleştirmesini) tam düzenleyebilmek için
// zaten var olan "Kaydı Düzenle" ekranına (kayitDuzenleAc, main.py::kayit_duzenle)
// yönlendirir. Yeni bir düzenleme arayüzü İCAT ETMEK yerine mevcut, zaten
// rol bazlı (data-rol-min="operatör") kısıtlı ve test edilmiş akış yeniden
// kullanılıyor -- bkz. _olayModalAnalizButonunuAyarla'daki AYNI "önce bu
// modali kapat, sonra diğerini aç" deseni.
function _olayModalNotButonunuAyarla(kayit) {
  const btn = document.getElementById("olayModalNotDuzenleBtn");
  if (!btn) return;
  btn.onclick = () => {
    bootstrap.Modal.getInstance(document.getElementById("olayDetayModal"))?.hide();
    kayitDuzenleAc(kayit.id);
  };
}

// "Ziyaretçi Girişi" hızlı onay kutusu: bir tespiti tek tuşla bir kişiye/
// daireye bağlayıp yetki_durumu="ziyaretci_onayli" yapan akış (PATCH
// /kayitlar/{id}, yeni bir backend uç noktası GEREKMEZ -- bkz. README'deki
// 2026-09-17 "Ziyaretçi Girişi" notu). 2026-09-24 kullanıcı isteği:
// "ziyaretçi giriş onayla + bariyer aç kısmınıda düzelt sadece ziyaretçi
// giriş onayla kalsın" -- bu akış eskiden AYNI ANDA bariyeri de açıyordu
// (POST /bariyer/{id}/ac), artık YALNIZCA onaylıyor, bariyer açmıyor (bkz.
// index.html'deki aynı tarihli yorum ve README). "Bağımsız Ziyaretçi
// Girişi" formu (ziyaretciBilgileriAc, aşağıda) BUNDAN ETKİLENMEDİ -- o
// akışta kamera tespiti hiç yok, bariyeri açmak formun TEK amacı.
async function _ziyaretciGirisiKutusunuAyarla(kayit) {
  const kutu = document.getElementById("ziyaretciGirisiKutusu");
  const zatenOnayli = kayit.yetki_durumu === "yetkili" || kayit.yetki_durumu === "ziyaretci_onayli";
  document.getElementById("ziyaretciGirisiSonuc").textContent = "";
  document.getElementById("olayModalZiyaretciNot").value = "";
  if (zatenOnayli || !rolYeterli("operatör")) {
    kutu.classList.add("d-none");
    return;
  }
  kutu.classList.remove("d-none");
  // Not kutusu boş açılır (yukarısı); varsa aynı plakanın bugün için "son
  // kullanılan not" önerisi asenkron olarak doldurulur (kutu zaten boşsa).
  sonNotOnerisiGetir(kayit.plaka_no).then(oneri => {
    const notEl = document.getElementById("olayModalZiyaretciNot");
    if (oneri && notEl && !notEl.value) notEl.value = oneri;
  });
  const btn = document.getElementById("ziyaretciGirisiBtn");
  btn.onclick = async () => {
    const sonuc = document.getElementById("ziyaretciGirisiSonuc");
    if (kayit.yetki_durumu === "kara_liste" && !(await onayAl("Bu araç KARA LİSTEDE. Yine de ziyaretçi olarak onaylamak istediğinize emin misiniz? Bu işlem kayda geçer."))) {
      return;
    }
    btn.disabled = true;
    sonuc.className = "small mt-1";
    sonuc.textContent = "İşleniyor...";
    try {
      const govde = { yetki_durumu: "ziyaretci_onayli" };
      const notMetni = document.getElementById("olayModalZiyaretciNot").value.trim();
      if (notMetni) govde.not_metni = notMetni;
      const guncelKayit = await apiCagir(`/kayitlar/${kayit.id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
      });
      // 2026-09-22 KRİTİK HATA DÜZELTMESİ: bkz. _kayitCacheYerindeGuncelle'nin
      // docstring'i -- panelYenile()/kayitlariYukle(false) YARIŞ DURUMU
      // yüzünden bu kaydın az önce girilen not/misafir_adi/kişi
      // eşleştirmesini SİLEBİLİYORDU, kullanıcı aynı olayı (ekranı kapatıp
      // açmadan) tekrar açtığında eski veriyi görüyordu. Önce önbellek
      // DOĞRUDAN güncellenir, SONRA hâlâ açık olan bu modal aynı kaydın artık
      // güncel hâliyle (yeni başlık: "ZİYARETÇİ GİRİŞİ ONAYLANDI", İSİM/NOT
      // dolu, onay kutusu gizli) YENİDEN ÇİZİLİR -- kullanıcının modali
      // kapatıp tekrar açmasına gerek kalmaz.
      _kayitCacheYerindeGuncelle(guncelKayit);
      sonuc.className = "small mt-1 text-success";
      sonuc.textContent = "Ziyaretçi girişi onaylandı.";
      toastGoster("Ziyaretçi girişi onaylandı: " + kayit.plaka_no, "basari");
      kutu.classList.add("d-none");
      panelYenile();
      sonGecislerYukle(false);
      kayitlariYukle(false);
      await olayDetayAc(guncelKayit.id);
    } catch (err) {
      sonuc.className = "small mt-1 text-danger";
      sonuc.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  };
}

// 2026-09-24 kullanıcı isteği: "araçlarda bariyer aç kısmını kaldıralım,
// kayıtsız olan araçlarda da sadece ziyaretçi giriş diye bir buton
// ekleyelim bariyer aç butonu gereksiz" -- olayDetayModal'daki koşulsuz,
// ayrı "Bariyer Aç" düğmesi (#bariyerAcBtn) ve onu yöneten bu fonksiyon
// KALDIRILDI (bkz. index.html'deki aynı tarihli yorum). Bariyer açma artık
// yalnızca _ziyaretciGirisiKutusunuAyarla'nın kurduğu "Ziyaretçi Girişi"
// akışı üzerinden yapılıyor; "yetkili" araçlar için zaten backend'de
// otomatik açılıyor (bkz. main.py). Genel bariyer test/yönetim paneli
// (bariyerAc(id), aşağıda) bundan ETKİLENMEDİ -- o donanım kurulum/test
// amaçlı ayrı bir ekran.

async function lisansYukle() {
  try {
    const lisans = await apiCagir("/lisans");
    // Lisans AKTİF olsa bile bitişe _LISANS_UYARI_ESIK_GUN (14) gün veya daha
    // az kaldıysa "yakinda_doluyor" true döner (2026-09-20 -- bkz. backend
    // _lisans_kalan_gun_ekle): süre dolup kameralar aniden durmadan ÖNCE
    // turuncu bir uyarı gösteriyoruz, "aktif"/"pasif" ikili durumunun
    // dışında üçüncü bir görsel durum olarak.
    const yakindaDoluyor = lisans.aktif && lisans.yakinda_doluyor;
    const durumMetni = !lisans.aktif ? "Aktivasyon bekliyor" : yakindaDoluyor ? "Süresi yakında doluyor" : "Aktif";
    const ikonSinifi = !lisans.aktif ? "bi-shield-exclamation" : yakindaDoluyor ? "bi-shield-exclamation" : "bi-shield-check";
    const kartSinifi = !lisans.aktif ? "pending" : yakindaDoluyor ? "warning" : "active";
    const durumEl = document.getElementById("lisansDurum");
    const altMetin = !lisans.aktif
      ? "Kamera kullanımını etkinleştirmek için anahtar girin"
      : yakindaDoluyor
        ? `Lisans ${lisans.kalan_gun} gün içinde dolacak — süresi dolmadan yeni bir anahtar girin, aksi halde kameralar otomatik olarak durur`
        : "Kamera bağlantıları kullanılabilir";
    if (durumEl) durumEl.innerHTML = `<div class="license-icon ${kartSinifi}"><i class="bi ${ikonSinifi}"></i></div><div><strong>${durumMetni}</strong><span>${escapeHtml(altMetin)}</span></div>`;
    document.getElementById("lisansMiniDurum").innerHTML = `<i class="bi ${ikonSinifi}"></i> Lisans ${!lisans.aktif ? "pasif" : yakindaDoluyor ? `${lisans.kalan_gun} gün kaldı` : "aktif"}`;
    document.getElementById("lisansMiniDurum").classList.toggle("active", lisans.aktif && !yakindaDoluyor);
    document.getElementById("lisansMiniDurum").classList.toggle("warning", yakindaDoluyor);
    document.getElementById("cihazKodu").textContent = lisans.cihaz_kodu;
    document.getElementById("kameraLimiti").textContent = lisans.aktif ? `${lisans.kamera_limiti} kamera` : "0 kamera";
    document.getElementById("lisansBitisi").textContent = lisans.bitis_tarihi || "Aktif değil";
  } catch (err) { _yuklemeHatasi("Lisans bilgisi", err); }
}

// Kamera Yön/ROI değişikliklerinde (kameraYonDegistir, kameraRoiAc/Kaydet)
// RTSP adresi gibi başka alanlara tekrar erişebilmek için son yüklenen liste
// burada tutulur.
let _kameralarCache = [];

async function kameralariYukle() {
  try {
    const kameralar = await apiCagir("/kameralar");
    _kameralarCache = kameralar;
    document.getElementById("kameraSayac").textContent = `${kameralar.length} kamera tanımlı`;
    document.getElementById("kameralarTablo").innerHTML = kameralar.map(k => {
      const durum = !k.kutuphaneler_mevcut
        ? `<span class="badge bg-warning text-dark" title="fast-alpr + opencv kurulu değil">Kütüphane Yok</span>`
        : !k.pipeline_calisiyor
          ? `<span class="badge bg-danger">Durdu</span>`
          : k.baglaniyor
            ? `<span class="badge bg-secondary" title="Kamera bağlantısı kuruluyor, ilk kare bekleniyor"><i class="bi bi-hourglass-split"></i> Bağlanıyor</span>`
          : k.donmus
            ? `<span class="badge bg-warning text-dark" title="${k.son_kare_yasi_sn != null ? k.son_kare_yasi_sn + ' sn önceki kare' : ''}"><i class="bi bi-exclamation-triangle-fill"></i> Görüntü Donmuş</span>`
            : `<span class="badge bg-success">Çalışıyor</span>`;
      const yenidenBaglanmaBadge = (k.yeniden_baglanma_sayisi > 0)
        ? `<span class="badge bg-light text-muted ms-1" title="Bu oturumda yeniden bağlanma denemesi">↻ ${k.yeniden_baglanma_sayisi}</span>`
        : "";
      const saglik = _kameraSaglikCache[k.id];
      const tcpBadge = saglik
        ? (saglik.tcp_erisim
            ? `<span class="badge bg-success" title="${saglik.gecikme_ms}ms">${saglik.gecikme_ms}ms</span>`
            : `<span class="badge bg-danger">Erişilemiyor</span>`)
        : `<span class="badge bg-light text-muted">-</span>`;
      // Yön artık düz metin değil, DÜZENLENEBİLİR bir seçim kutusu: iki kamera
      // aynı bariyeri farklı açılardan izlediğinde biri yanlış yönle
      // tanımlanmış olabiliyor (bkz. README.md'deki 2026-09-17 notu) — bunu
      // düzeltmenin tek yolu artık kamerayı silip RTSP'yi elden yeniden
      // yazmak değil, burada tek tıkla değiştirmek (kamera id'si/RTSP'si hiç
      // değişmez, bkz. main.py::kamera_yon_degistir).
      const yonSecim = rolYeterli("operatör")
        ? `<select class="form-select form-select-sm" style="width:auto" onchange="kameraYonDegistir('${k.id}', this)">
             <option value="giris" ${k.yon === "giris" ? "selected" : ""}>Giriş</option>
             <option value="cikis" ${k.yon === "cikis" ? "selected" : ""}>Çıkış</option>
           </select>`
        : (k.yon === "giris" ? "Giriş" : "Çıkış");
      // 2026-09-20: ROI artık dikdörtgen (x1..y2) VEYA serbest çizim/polygon
      // ({tip:"polygon", noktalar:[...]}) olabilir -- rozet metni buna göre
      // ayrılır (bkz. backend/schemas.py::KameraRoiGuncelle).
      const roiRozeti = k.roi
        ? (k.roi.tip === "polygon"
          ? `<span class="badge bg-info-subtle text-info-emphasis ms-1" title="Tespit alanı sınırlı: ${k.roi.noktalar.length} köşeli serbest çizim (polygon) alanı geçerli"><i class="bi bi-pentagon"></i> Alan sınırlı</span>`
          : `<span class="badge bg-info-subtle text-info-emphasis ms-1" title="Tespit alanı sınırlı: yalnızca karenin %${Math.round(k.roi.x1)}-%${Math.round(k.roi.x2)} (yatay) / %${Math.round(k.roi.y1)}-%${Math.round(k.roi.y2)} (dikey) bölgesi geçerli"><i class="bi bi-crop"></i> Alan sınırlı</span>`)
        : "";
      const roiBtn = rolYeterli("operatör")
        ? `<button class="btn btn-sm btn-outline-warning ms-1" title="Tespit alanını (ROI) ayarla" onclick="kameraRoiAc('${k.id}')"><i class="bi bi-crop"></i></button>`
        : "";
      const yenidenBtn = rolYeterli("operatör")
        ? `<button class="btn btn-sm btn-outline-secondary ms-1" title="Pipeline'ı yeniden başlat" onclick="kameraYenidenBaslat('${k.id}')"><i class="bi bi-arrow-repeat"></i></button>`
        : "";
      const silBtn = rolYeterli("operatör")
        ? `<button class="btn btn-sm btn-outline-danger" title="Kamerayı sil" onclick="kameraSil('${k.id}')"><i class="bi bi-trash"></i></button>`
        : "";
      // 2026-09-25 kullanıcı isteği: "tanımlı kamera listesine tanımlı
      // kameranın ismini değiştirmek için buton koyar mısın" -- kameranın
      // GÜNCEL adı, olası özel karakterler (tek/çift tırnak vb.) yüzünden
      // onclick attribute'una GÖMÜLMEDEN (bkz. dosyada başka yerlerde
      // tekrarlanan AYNI güvenlik notu, ör. olayModalAnaliz/plaka
      // örüntüleri), yalnızca güvenli bir id ile çağrılıyor --
      // kameraAdDuzenleAc(id) kendi içinde _kameralarCache'ten okuyor.
      const adDuzenleBtn = rolYeterli("operatör")
        ? `<button type="button" class="btn btn-sm btn-link p-0 ms-1 align-baseline" title="Kamera adını değiştir" aria-label="Kamera adını değiştir" onclick="kameraAdDuzenleAc('${k.id}')"><i class="bi bi-pencil-square"></i></button>`
        : "";
      // 2026-09-25: kameranın kendi plaka okuması (Dahua) -- bkz. kameraDahuaAc.
      const dahuaAyar = k.dahua_anpr || {};
      const dahuaRozeti = dahuaAyar.aktif
        ? (k.dahua && k.dahua.bagli
          ? `<span class="badge bg-success-subtle text-success-emphasis ms-1" title="Kameranın kendi plaka okuması PTS'e aktarılıyor${k.dahua.son_plaka ? " — son: " + escapeHtml(k.dahua.son_plaka) : ""}"><i class="bi bi-broadcast"></i> Kamera ANPR</span>`
          : `<span class="badge bg-danger-subtle text-danger-emphasis ms-1" title="${escapeHtml((k.dahua && k.dahua.son_hata) || "Kameranın olay akışına bağlanılamadı")}"><i class="bi bi-broadcast"></i> Kamera ANPR bağlı değil</span>`)
        : "";
      const dahuaBtn = rolYeterli("yonetici")
        ? `<button class="btn btn-sm btn-outline-info ms-1" title="Kameranın kendi plaka okumasını (Dahua) PTS'e aktar" onclick="kameraDahuaAc('${k.id}')"><i class="bi bi-broadcast"></i></button>`
        : "";
      return `<tr><td><strong>${escapeHtml(k.ad)}</strong>${adDuzenleBtn}${roiRozeti}${dahuaRozeti}</td><td>${yonSecim}</td><td class="text-muted small text-truncate" style="max-width: 180px">${escapeHtml(k.rtsp_url)}</td><td>${durum}${yenidenBaglanmaBadge}</td><td>${tcpBadge}</td><td class="text-nowrap">${silBtn}${yenidenBtn}${roiBtn}${dahuaBtn}</td></tr>`;
    }).join("") || '<tr><td colspan="6" class="text-center text-muted py-4">Henüz kamera tanımlanmadı</td></tr>';
    kameraDuvariniGuncelle(kameralar);
  } catch (err) { _yuklemeHatasi("Kamera listesi", err); }
}

async function kameraYonDegistir(id, selectEl) {
  const eskiDeger = selectEl.value === "giris" ? "cikis" : "giris";  // geri almak için
  try {
    await apiCagir(`/kameralar/${id}/yon`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ yon: selectEl.value }),
    });
    toastGoster("Kamera yönü güncellendi, pipeline yeniden başlatılıyor.", "basari");
    kameralariYukle();
  } catch (err) {
    selectEl.value = eskiDeger;  // istek başarısızsa arayüzü eski haline döndür
    toastGoster(err.message, "hata");
  }
}

// ---------------------- KAMERA ADINI DEĞİŞTİRME ----------------------
// 2026-09-25 kullanıcı isteği: "tanımlı kamera listesine tanımlı kameranın
// ismini değiştirmek için buton koyar mısın". Yön değiştirmede olduğu gibi
// (bkz. yukarıdaki kameraYonDegistir'in dayandığı main.py::kamera_yon_degistir
// notu) kameranın id'si/RTSP adresi hiç değişmeden yalnızca "ad" güncellenir
// -- ama bu sefer backend AYRICA bu kameraya ait geçmiş Kayit satırlarını da
// günceller (bkz. main.py::kamera_ad_degistir'in docstring'i, "id vs ad" kök
// nedeni) -- bu yüzden basit bir satır-içi metin kutusu yerine, ne olacağını
// açıklayan bir uyarı metniyle birlikte küçük bir onay modali kullanıldı.
let _kameraAdDuzenleId = null;

function kameraAdDuzenleAc(id) {
  const kamera = (_kameralarCache || []).find(k => k.id === id);
  if (!kamera) return;
  _kameraAdDuzenleId = id;
  document.getElementById("kameraAdDuzenleGirdi").value = kamera.ad;
  document.getElementById("kameraAdDuzenleSonuc").textContent = "";
  bootstrap.Modal.getOrCreateInstance(document.getElementById("kameraAdDuzenleModal")).show();
}

async function kameraAdDuzenleKaydet() {
  const sonuc = document.getElementById("kameraAdDuzenleSonuc");
  const yeniAd = document.getElementById("kameraAdDuzenleGirdi").value.trim();
  if (!yeniAd) {
    sonuc.className = "small mt-2 text-danger";
    sonuc.textContent = "Kamera adı boş olamaz.";
    return;
  }
  const btn = document.getElementById("kameraAdDuzenleKaydetBtn");
  btn.disabled = true;
  sonuc.className = "small mt-2";
  sonuc.textContent = "Kaydediliyor...";
  try {
    await apiCagir(`/kameralar/${_kameraAdDuzenleId}/ad`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ad: yeniAd }),
    });
    toastGoster("Kamera adı güncellendi.", "basari");
    bootstrap.Modal.getInstance(document.getElementById("kameraAdDuzenleModal"))?.hide();
    kameralariYukle();
  } catch (err) {
    sonuc.className = "small mt-2 text-danger";
    sonuc.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
}

document.getElementById("kameraAdDuzenleKaydetBtn")?.addEventListener("click", kameraAdDuzenleKaydet);

// DÜZELTME (2026-09-25): modal-body bir <form> DEĞİL (aşağıdaki yorumda
// açıklandığı gibi, ayrı bir işlem olduğu için bilinçli tercih edilmiş) --
// bu yüzden bu diyalogdaki tek metin alanında Enter'a basmak hiçbir şey
// yapmıyordu, uygulamanın geri kalanındaki tüm form alanlarından farklı
// olarak (orada Enter = gönder). Kaydet düğmesiyle aynı işlemi tetikliyoruz.
document.getElementById("kameraAdDuzenleGirdi")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    kameraAdDuzenleKaydet();
  }
});

// ---------------------- KAMERANIN KENDİ PLAKA OKUMASI (Dahua, 2026-09-25) ----------------------
let _kameraDahuaId = null;

function _dahuaFormGovdesi() {
  const port = document.getElementById("kameraDahuaPort").value.trim();
  const govde = {
    aktif: document.getElementById("kameraDahuaAktif").checked,
    olaylar: document.getElementById("kameraDahuaOlaylar").value.trim() || null,
  };
  if (port) govde.http_port = parseInt(port, 10);
  return govde;
}

async function _kameraDahuaDurumunuGoster() {
  const el = document.getElementById("kameraDahuaDurum");
  if (!el || !_kameraDahuaId) return;
  try {
    const v = await apiCagir(`/kameralar/${encodeURIComponent(_kameraDahuaId)}/dahua-durum`);
    const d = v.durum;
    if (!v.ayar || !v.ayar.aktif) { el.innerHTML = '<span class="text-muted">Kapalı — PTS yalnızca kendi okumasını kullanıyor.</span>'; return; }
    if (!d) { el.innerHTML = '<span class="text-warning">Açık, ancak kamera pipeline\'ı çalışmıyor (kamera pasif ya da kütüphaneler eksik).</span>'; return; }
    const zaman = t => t ? new Date(t * 1000).toLocaleString("tr-TR") : "—";
    const ham = (d.ham_ornekler || []).slice(-5).reverse().map(o => `<pre class="small bg-light p-2 mb-1" style="white-space:pre-wrap">${escapeHtml(o.metin)}</pre>`).join("");
    el.innerHTML = `
      <div><strong>Durum:</strong> ${d.bagli ? '<span class="text-success">Bağlı</span>' : '<span class="text-danger">Bağlı değil</span>'}
        · Adres: ${escapeHtml(d.adres || "—")} · Olay: <code>${escapeHtml(d.olaylar || "")}</code></div>
      <div>Alınan plaka olayı: ${d.olay_sayisi} · Son: ${escapeHtml(d.son_plaka || "—")} (${zaman(d.son_olay)}) · Kalp atışı: ${d.kalp_atisi_sayisi}</div>
      ${d.son_hata ? `<div class="text-danger">Son hata: ${escapeHtml(d.son_hata)}</div>` : ""}
      ${ham ? `<details class="mt-2"><summary>Kameradan gelen son ham mesajlar (teşhis)</summary>${ham}</details>` : ""}`;
  } catch (e) {
    el.innerHTML = `<span class="text-danger">Durum alınamadı: ${escapeHtml(e.message)}</span>`;
  }
}

function kameraDahuaAc(id) {
  const kamera = (_kameralarCache || []).find(k => k.id === id);
  if (!kamera) return;
  _kameraDahuaId = id;
  const ayar = kamera.dahua_anpr || {};
  document.getElementById("kameraDahuaAd").textContent = kamera.ad;
  document.getElementById("kameraDahuaAktif").checked = !!ayar.aktif;
  document.getElementById("kameraDahuaOlaylar").value = ayar.olaylar || "";
  document.getElementById("kameraDahuaPort").value = ayar.http_port || "";
  document.getElementById("kameraDahuaTestSonuc").innerHTML = "";
  _dahuaGecmisVarsayilan();
  document.getElementById("kameraDahuaDurum").innerHTML = '<span class="text-muted">Yükleniyor…</span>';
  bootstrap.Modal.getOrCreateInstance(document.getElementById("kameraDahuaModal")).show();
  _kameraDahuaDurumunuGoster();
}

document.getElementById("kameraDahuaTestBtn")?.addEventListener("click", async () => {
  const btn = document.getElementById("kameraDahuaTestBtn");
  const el = document.getElementById("kameraDahuaTestSonuc");
  btn.disabled = true;
  el.innerHTML = '<div class="text-muted small"><span class="spinner-border spinner-border-sm"></span> Kameraya bağlanılıyor ve 8 sn dinleniyor…</div>';
  try {
    const r = await apiCagir(`/kameralar/${encodeURIComponent(_kameraDahuaId)}/dahua-test`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(_dahuaFormGovdesi()),
    });
    const olaylar = (r.olaylar || []).map(o => `<li><strong>${escapeHtml(o.plaka)}</strong> (${escapeHtml(o.kod || "?")}${o.fotograf ? ", fotoğraflı" : ""})</li>`).join("");
    const ham = (r.ham_ornekler || []).map(m => `<pre class="small bg-light p-2 mb-1" style="white-space:pre-wrap">${escapeHtml(m)}</pre>`).join("");
    el.innerHTML = `
      <div class="alert ${r.basarili ? "alert-success" : "alert-danger"} py-2 small mb-2">
        ${r.basarili ? "Bağlantı başarılı: kamera olay akışı geliyor." : escapeHtml(r.hata || "Bağlantı başarısız")}
        <div class="text-muted">Adres: ${escapeHtml(r.adres || "—")} · HTTP: ${r.http_durum ?? "—"} · Kalp atışı: ${r.kalp_atisi_sayisi}</div>
      </div>
      ${olaylar ? `<div class="small">Bu sürede okunan plakalar:<ul class="mb-1">${olaylar}</ul></div>` : (r.basarili ? '<div class="small text-muted">Bu 8 saniyede kameranın önünden araç geçmedi (normal). Kaydedip açtıktan sonra gelen plakalar aşağıdaki durumda görünür.</div>' : "")}
      ${ham ? `<details><summary class="small">Ham mesajlar (teşhis)</summary>${ham}</details>` : ""}`;
  } catch (e) {
    el.innerHTML = `<div class="alert alert-danger py-2 small">${escapeHtml(e.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("kameraDahuaKaydetBtn")?.addEventListener("click", async () => {
  const btn = document.getElementById("kameraDahuaKaydetBtn");
  btn.disabled = true;
  try {
    await apiCagir(`/kameralar/${encodeURIComponent(_kameraDahuaId)}/dahua`, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(_dahuaFormGovdesi()),
    });
    toastGoster("Kamera ayarı kaydedildi; kamera yeniden başlatıldı.", "basari");
    kameralariYukle();
    // Dinleyicinin bağlanması birkaç saniye sürer.
    setTimeout(_kameraDahuaDurumunuGoster, 3000);
  } catch (e) {
    toastGoster("Kaydedilemedi: " + e.message, "hata");
  } finally {
    btn.disabled = false;
  }
});

// ---------------------- KAMERA TESPİT ALANI (ROI) ----------------------
// Giriş ve çıkış kameralarının açıları birbirinin şeridini de görüyorsa, bir
// araç her iki kamerada da tespit edilip hem "giriş" hem "çıkış" olarak ayrı
// ayrı kaydedilebiliyor (bkz. README.md'deki 2026-09-17 notu). Bu modal, canlı
// bir kare üzerinde yüzdesel bir dikdörtgen (ROI) tanımlayarak her kameranın
// SADECE kendi şeridine denk gelen bölgeyi izlemesini sağlar.
//
// GÜNCELLEME (2026-09-20, kullanıcı geri bildirimi birebir): "kare seçimde
// bazen farklı yönden geçen araçları da tespit ediyor bunu istemiyorum" --
// bir şerit çapraz/eğik açıdan görüntülendiğinde dikdörtgen komşu şeridi de
// kapsayabiliyor. Bu yüzden dikdörtgenin YANINA (onun yerine değil -- basit
// durumlarda dikdörtgen hâlâ daha hızlı/kolay) SERBEST ÇİZİM (polygon) modu
// eklendi: kullanıcı görüntü üzerine sırayla tıklayarak şeridin gerçek
// hattını takip eden keyfi bir çokgen çizebilir (bkz. backend/camera_reader.py::
// _kutu_polygon_icinde_mi).

function _roiOnizlemeGuncelle() {
  const kutu = document.getElementById("roiKutuOnizleme");
  const x1 = parseFloat(document.getElementById("roiX1").value) || 0;
  const y1 = parseFloat(document.getElementById("roiY1").value) || 0;
  const x2 = parseFloat(document.getElementById("roiX2").value);
  const y2 = parseFloat(document.getElementById("roiY2").value);
  const x2Guvenli = isNaN(x2) ? 100 : x2;
  const y2Guvenli = isNaN(y2) ? 100 : y2;
  kutu.style.left = `${Math.max(0, Math.min(100, x1))}%`;
  kutu.style.top = `${Math.max(0, Math.min(100, y1))}%`;
  kutu.style.width = `${Math.max(0, Math.min(100, x2Guvenli) - Math.max(0, Math.min(100, x1)))}%`;
  kutu.style.height = `${Math.max(0, Math.min(100, y2Guvenli) - Math.max(0, Math.min(100, y1)))}%`;
}

["roiX1", "roiY1", "roiX2", "roiY2"].forEach(id => {
  document.getElementById(id)?.addEventListener("input", _roiOnizlemeGuncelle);
});

// Serbest çizim (polygon) noktaları -- {x, y} yüzde (0-100) çiftleri, sırayla.
let _roiPoligonNoktalari = [];

function roiModuDegisti() {
  const poligonSecili = document.getElementById("roiModPoligon")?.checked === true;
  document.getElementById("roiKareAlanlari").classList.toggle("d-none", poligonSecili);
  document.getElementById("roiPoligonAlanlari").classList.toggle("d-none", !poligonSecili);
  document.getElementById("roiKutuOnizleme").classList.toggle("d-none", poligonSecili);
  document.getElementById("roiPoligonSvg").classList.toggle("d-none", !poligonSecili);
  document.getElementById("roiSonuc").textContent = "";
  if (poligonSecili) _roiPoligonOnizlemeGuncelle();
}

function roiPoligonTiklandi(event) {
  if (document.getElementById("roiModPoligon")?.checked !== true) return;
  const svg = event.currentTarget;
  const dikdortgen = svg.getBoundingClientRect();
  const x = ((event.clientX - dikdortgen.left) / dikdortgen.width) * 100;
  const y = ((event.clientY - dikdortgen.top) / dikdortgen.height) * 100;
  _roiPoligonNoktalari.push({
    x: Math.round(Math.max(0, Math.min(100, x)) * 10) / 10,
    y: Math.round(Math.max(0, Math.min(100, y)) * 10) / 10,
  });
  _roiPoligonOnizlemeGuncelle();
}

function roiPoligonSonNoktayiSil() {
  _roiPoligonNoktalari.pop();
  _roiPoligonOnizlemeGuncelle();
}

function roiPoligonTemizle() {
  _roiPoligonNoktalari = [];
  _roiPoligonOnizlemeGuncelle();
}

const _ROI_SVG_ISIM_ALANI = "http://www.w3.org/2000/svg";

function _roiPoligonOnizlemeGuncelle() {
  const svg = document.getElementById("roiPoligonSvg");
  if (!svg) return;
  while (svg.firstChild) svg.removeChild(svg.firstChild);

  const noktaSayisi = document.getElementById("roiPoligonNoktaSayisi");
  if (noktaSayisi) {
    noktaSayisi.textContent = _roiPoligonNoktalari.length === 0
      ? "0 nokta"
      : `${_roiPoligonNoktalari.length} nokta${_roiPoligonNoktalari.length < 3 ? " (en az 3 gerekli)" : ""}`;
  }
  if (_roiPoligonNoktalari.length === 0) return;

  const noktaMetni = _roiPoligonNoktalari.map(n => `${n.x},${n.y}`).join(" ");
  if (_roiPoligonNoktalari.length >= 3) {
    const cokgen = document.createElementNS(_ROI_SVG_ISIM_ALANI, "polygon");
    cokgen.setAttribute("points", noktaMetni);
    cokgen.setAttribute("fill", "rgba(255, 193, 7, 0.25)");
    cokgen.setAttribute("stroke", "#ffc107");
    cokgen.setAttribute("stroke-width", "0.6");
    cokgen.setAttribute("vector-effect", "non-scaling-stroke");
    svg.appendChild(cokgen);
  } else {
    const cizgi = document.createElementNS(_ROI_SVG_ISIM_ALANI, "polyline");
    cizgi.setAttribute("points", noktaMetni);
    cizgi.setAttribute("fill", "none");
    cizgi.setAttribute("stroke", "#ffc107");
    cizgi.setAttribute("stroke-width", "0.6");
    cizgi.setAttribute("vector-effect", "non-scaling-stroke");
    svg.appendChild(cizgi);
  }
  _roiPoligonNoktalari.forEach((n, i) => {
    const daire = document.createElementNS(_ROI_SVG_ISIM_ALANI, "circle");
    daire.setAttribute("cx", n.x);
    daire.setAttribute("cy", n.y);
    daire.setAttribute("r", "1.2");
    daire.setAttribute("fill", i === 0 ? "#dc3545" : "#ffc107");
    daire.setAttribute("stroke", "#212529");
    daire.setAttribute("stroke-width", "0.3");
    daire.setAttribute("vector-effect", "non-scaling-stroke");
    svg.appendChild(daire);
  });
}

async function kameraRoiAc(id) {
  const kamera = _kameralarCache.find(k => k.id === id);
  if (!kamera) return;
  document.getElementById("roiKameraId").value = id;
  document.getElementById("roiKameraAdi").textContent = kamera.ad;
  const poligonMi = kamera.roi && kamera.roi.tip === "polygon";
  document.getElementById("roiModKare").checked = !poligonMi;
  document.getElementById("roiModPoligon").checked = poligonMi;
  document.getElementById("roiX1").value = (kamera.roi && !poligonMi) ? Math.round(kamera.roi.x1) : "";
  document.getElementById("roiY1").value = (kamera.roi && !poligonMi) ? Math.round(kamera.roi.y1) : "";
  document.getElementById("roiX2").value = (kamera.roi && !poligonMi) ? Math.round(kamera.roi.x2) : "";
  document.getElementById("roiY2").value = (kamera.roi && !poligonMi) ? Math.round(kamera.roi.y2) : "";
  _roiPoligonNoktalari = poligonMi ? kamera.roi.noktalar.map(n => ({ x: n.x, y: n.y })) : [];
  document.getElementById("roiYonFiltresi").value = kamera.yon_filtresi || "kapali";
  document.getElementById("roiSonuc").textContent = "";
  _roiOnizlemeGuncelle();
  roiModuDegisti();
  bootstrap.Modal.getOrCreateInstance(document.getElementById("kameraRoiModal")).show();
  // Anlık kare, diğer korumalı görseller gibi (bkz. korumaliGorselAta) token'lı
  // fetch + blob URL ile yüklenir -- ama o yardımcı fonksiyon sabit olarak
  // `/goruntuler/<dosya adı>` yoluna göre çalışıyor, burada ise doğrudan
  // `/kameralar/{id}/goruntu` uç noktasından ANLIK bir kare çekiliyor, bu
  // yüzden aynı desen (token + blob URL + eski blob'u serbest bırakma) burada
  // ayrıca uygulanıyor.
  const imgEl = document.getElementById("roiOnizlemeGorsel");
  try {
    const token = sessionStorage.getItem("pts_token");
    const yanit = await fetch(`/kameralar/${id}/goruntu`, { headers: { Authorization: `Bearer ${token}` } });
    if (yanit.ok) {
      const blob = await yanit.blob();
      const eskiUrl = _korumaliGorselBlobURLleri.get(imgEl);
      if (eskiUrl) URL.revokeObjectURL(eskiUrl);
      const url = URL.createObjectURL(blob);
      _korumaliGorselBlobURLleri.set(imgEl, url);
      imgEl.src = url;
    } else {
      document.getElementById("roiSonuc").textContent = "Kameradan anlık görüntü alınamadı (kamera durmuş olabilir) -- yine de yüzdeleri elle girip kaydedebilirsiniz.";
    }
  } catch (e) {
    document.getElementById("roiSonuc").textContent = "Kameradan anlık görüntü alınamadı -- yine de yüzdeleri elle girip kaydedebilirsiniz.";
  }
}

async function kameraRoiKaydet() {
  const id = document.getElementById("roiKameraId").value;
  const sonuc = document.getElementById("roiSonuc");
  const poligonMi = document.getElementById("roiModPoligon")?.checked === true;

  const yonFiltresi = document.getElementById("roiYonFiltresi").value;
  const kareBos = ["roiX1", "roiY1", "roiX2", "roiY2"].every(a => document.getElementById(a).value === "");
  let govde;
  if ((poligonMi && _roiPoligonNoktalari.length === 0) || (!poligonMi && kareBos)) {
    // Alan çizilmedi: yalnızca hareket yönü ayarı kaydedilir, mevcut alan korunur.
    govde = {};
  } else if (poligonMi) {
    if (_roiPoligonNoktalari.length < 3) {
      sonuc.className = "small mt-2 text-danger";
      sonuc.textContent = "Serbest çizim için en az 3 nokta işaretlemelisiniz. Sınırı tamamen kaldırmak için 'Sınırı Kaldır' butonunu kullanın.";
      return;
    }
    govde = { polygon: _roiPoligonNoktalari };
  } else {
    const x1 = document.getElementById("roiX1").value;
    const y1 = document.getElementById("roiY1").value;
    const x2 = document.getElementById("roiX2").value;
    const y2 = document.getElementById("roiY2").value;
    if (x1 === "" || y1 === "" || x2 === "" || y2 === "") {
      sonuc.className = "small mt-2 text-danger";
      sonuc.textContent = "Dört değer de (Sol/Üst/Sağ/Alt) girilmeli. Sınırı tamamen kaldırmak için 'Sınırı Kaldır' butonunu kullanın.";
      return;
    }
    govde = { x1: Number(x1), y1: Number(y1), x2: Number(x2), y2: Number(y2) };
  }
  govde.yon_filtresi = yonFiltresi;

  try {
    await apiCagir(`/kameralar/${id}/roi`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(govde),
    });
    bootstrap.Modal.getInstance(document.getElementById("kameraRoiModal"))?.hide();
    toastGoster("Tespit alanı kaydedildi, pipeline yeniden başlatılıyor.", "basari");
    kameralariYukle();
  } catch (err) {
    sonuc.className = "small mt-2 text-danger"; sonuc.textContent = err.message;
  }
}

async function kameraRoiKaldir() {
  const id = document.getElementById("roiKameraId").value;
  const sonuc = document.getElementById("roiSonuc");
  try {
    await apiCagir(`/kameralar/${id}/roi`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ temizle: true }),
    });
    bootstrap.Modal.getInstance(document.getElementById("kameraRoiModal"))?.hide();
    toastGoster("Tespit alanı sınırı kaldırıldı.", "basari");
    kameralariYukle();
  } catch (err) {
    sonuc.className = "small mt-2 text-danger"; sonuc.textContent = err.message;
  }
}

// ---------------------- BAĞIMSIZ ZİYARETÇİ GİRİŞİ ----------------------
// Herhangi bir kamera tespitine bağlı olmadan (kağıt üstünde/telefonla önceden
// haber verilmiş bir ziyaretçi için) elle plaka girip hangi bariyerin
// açılacağını seçebileceğiniz form. Üç adımı tek düğmede birleştirir: (1)
// POST /kayitlar ile manuel bir geçiş kaydı oluşturur, (2) PATCH /kayitlar/{id}
// ile durumu "ziyaretci_onayli" yapıp (varsa) kişiye bağlar, (3) POST
// /bariyer/{id}/ac ile seçilen noktanın bariyerini fiilen açar. Hiçbiri için
// yeni bir backend uç noktası GEREKMEDİ (bkz. README'deki 2026-09-17
// "Ziyaretçi Girişi" notu).
async function ziyaretciBilgileriAc() {
  document.getElementById("zbPlaka").value = "";
  document.getElementById("zbNot").value = "";
  document.getElementById("zbSonuc").textContent = "";
  const kisiSecim = document.getElementById("zbKisiSecim");
  const noktaSecim = document.getElementById("zbNokta");
  kisiSecim.innerHTML = '<option value="">Kişiye bağlamadan devam et</option>';
  noktaSecim.innerHTML = '<option value="">Nokta seçiniz...</option>';
  try {
    const [kisiler, noktalar] = await Promise.all([
      apiCagir("/kisiler").catch(() => []),
      apiCagir("/noktalar").catch(() => []),
    ]);
    kisiSecim.innerHTML += kisiler.map(k =>
      `<option value="${k.id}">${escapeHtml(k.ad_soyad)} (${escapeHtml(k.plaka_no)}${k.daire_departman ? " · " + escapeHtml(k.daire_departman) : ""})</option>`
    ).join("");
    aramaliSecimEkle(kisiSecim);
    const bariyerliNoktalar = noktalar.filter(n => n.aktif && n.bariyer_id);
    noktaSecim.innerHTML += bariyerliNoktalar.map(n =>
      `<option value="${n.id}" data-bariyer-id="${n.bariyer_id}" data-yon="${n.yon}" data-kamera-id="${n.kamera_id || ""}">${escapeHtml(n.ad)} (${n.yon === "giris" ? "Giriş" : "Çıkış"})</option>`
    ).join("");
    if (bariyerliNoktalar.length === 0) {
      document.getElementById("zbSonuc").className = "small text-warning";
      document.getElementById("zbSonuc").textContent = "Bariyere bağlı hiçbir erişim noktası tanımlı değil (Site / Erişim Noktası'ndan bağlayın).";
    }
  } catch (err) {
    document.getElementById("zbSonuc").className = "small text-danger";
    document.getElementById("zbSonuc").textContent = err.message;
  }
  bootstrap.Modal.getOrCreateInstance(document.getElementById("ziyaretciBilgileriModal")).show();
}

// Bu formda plaka önceden bilinmediği (görevli elle yazdığı) için modal
// açılışında değil, plaka alanından çıkıldığında (blur) "son kullanılan not"
// önerisi denenir -- yalnızca not kutusu hâlâ boşsa doldurulur.
document.getElementById("zbPlaka")?.addEventListener("blur", async () => {
  const notEl = document.getElementById("zbNot");
  const plaka = document.getElementById("zbPlaka").value.trim();
  if (!plaka || !notEl || notEl.value) return;
  const oneri = await sonNotOnerisiGetir(plaka);
  if (oneri && !notEl.value) notEl.value = oneri;
});

async function ziyaretciBilgileriKaydet() {
  const sonuc = document.getElementById("zbSonuc");
  const plaka = document.getElementById("zbPlaka").value.trim();
  const noktaSecim = document.getElementById("zbNokta");
  const secilenSecenek = noktaSecim.selectedOptions[0];
  if (!plaka) { sonuc.className = "small text-danger"; sonuc.textContent = "Plaka gerekli."; return; }
  if (!noktaSecim.value) { sonuc.className = "small text-danger"; sonuc.textContent = "Açılacak bariyer/erişim noktası seçilmeli."; return; }

  const bariyerId = secilenSecenek.dataset.bariyerId;
  const yon = secilenSecenek.dataset.yon || "giris";
  const kameraId = secilenSecenek.dataset.kameraId || "PANEL-ZIYARETCI";
  const kisiId = document.getElementById("zbKisiSecim").value;
  const notMetni = document.getElementById("zbNot").value.trim();

  const btn = document.getElementById("zbKaydetBtn");
  btn.disabled = true;
  sonuc.className = "small"; sonuc.textContent = "İşleniyor...";
  try {
    const kayit = await apiCagir("/kayitlar", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ plaka_no: plaka, kamera_id: kameraId, yon, not_metni: notMetni || null }),
    });
    const govde = { yetki_durumu: "ziyaretci_onayli" };
    if (kisiId) govde.kisi_id = Number(kisiId);
    await apiCagir(`/kayitlar/${kayit.id}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    const r = await apiCagir(`/bariyer/${bariyerId}/ac`, { method: "POST" });
    toastGoster(`Ziyaretçi girişi kaydedildi, bariyer açıldı: ${plaka}`, "basari");
    sonuc.className = "small text-success";
    sonuc.textContent = r.mesaj;
    panelYenile();
    sonGecislerYukle(false);
    kayitlariYukle(false);
    setTimeout(() => bootstrap.Modal.getInstance(document.getElementById("ziyaretciBilgileriModal"))?.hide(), 900);
  } catch (err) {
    sonuc.className = "small text-danger";
    sonuc.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
}

// Kamera başına açık MJPEG canlı akış bağlantısını (AbortController) tutar.
// Eskiden burada 3 saniyede bir tek kare çekilirdi (kesikli/adım adım görünüm);
// artık her kamera için TEK bir bağlantı açık kalır ve pipeline'ın ürettiği HER
// yeni kare anında gelir (bkz. _kameraAkisiBaslat, backend: /kameralar/{id}/akis).
let _kameraAkisAbortlar = {};
let _kameraPlakaInterval = null;

// 2026-09-21: GERÇEK ÜRETİMDE BULUNAN HATA -- "LOJMAN A Vardiyası" ile
// "yönetici" hesapları AYNI tarayıcıda iki farklı sekmede açıkken, ikinci
// sekmedeki kamera karoları hiç görüntü almıyordu (karo HTML'si geliyor ama
// görüntü siyah/donmuş kalıyordu). Kök neden: tarayıcılar aynı origin'e
// (host:port) HTTP/1.1 üzerinden en fazla ~6 eşzamanlı bağlantı açmaya izin
// verir ve bu sınır TARAYICI SEKMELERİ ARASINDA PAYLAŞILIR (sekmeye özel
// değil). PTS düz HTTP üzerinden çalışıyor (bkz. calistir.bat), her kamera
// karosu `_kameraAkisiBaslat` ile SÜRESİZ açık bir MJPEG bağlantısı tutuyor,
// buna bir de gerçek zamanlı olaylar için süresiz SSE bağlantısı ekleniyor
// (bkz. aşağıda `sseBaglantisiniBaslat`) -- iki sekme birlikte kamera sayısı
// arttıkça bu ~6 bağlantı sınırını kolayca aşabiliyor, sınırı aşan bağlantılar
// tarayıcı tarafından SESSİZCE kuyrukta bekletiliyor (ne hata, ne de zaman
// aşımı -- sonsuza dek "bağlantı bekleniyor" durumunda kalıyor).
//
// Kalıcı/doğru çözüm (çoklu kamera + çoklu eşzamanlı izleyici) tüm kare
// akışını tek bir bağlantıda çoğullamak (ör. websocket) olurdu; bu daha büyük
// bir mimari değişiklik. Bunun yerine, daha küçük ve daha güvenli bir önlemle
// asıl israfı ortadan kaldırıyoruz: bir tarayıcı SEKMESİ arka plana
// alındığında (kullanıcı başka bir sekmeye/uygulamaya geçtiğinde), o sekmenin
// tuttuğu TÜM kamera akış bağlantılarını bırakıyoruz (Page Visibility API,
// bkz. aşağıdaki `visibilitychange` dinleyicisi); sekme tekrar öne geldiğinde
// en son bilinen canlı kamera listesiyle yeniden açıyoruz. Böylece arka
// plandaki bir sekme, önde olan sekmenin bağlantı payını sonsuza dek işgal
// etmiyor. Bu, gerçek üretim kullanım deseninde (her nöbet noktası kendi
// bilgisayarında/tarayıcısında) zaten hiç tetiklenmez; yalnızca aynı
// tarayıcıda birden fazla hesabın sekmelerde açık tutulduğu senaryoları
// (ör. test/denetim amaçlı) düzeltir.
let _sonCanliKameralar = [];

function _tumKameraAkislariniDurdur() {
  const eskiler = _kameraAkisAbortlar;
  _kameraAkisAbortlar = {};
  Object.values(eskiler).forEach(ctrl => { try { ctrl.abort(); } catch {} });
}

function _bayt_dizisi_bul(buf, dizi, baslangic = 0) {
  disForEach: for (let i = baslangic; i <= buf.length - dizi.length; i++) {
    for (let j = 0; j < dizi.length; j++) if (buf[i + j] !== dizi[j]) continue disForEach;
    return i;
  }
  return -1;
}

function _kameraAkisiBaslat(kameraId) {
  const ctrl = new AbortController();
  _kameraAkisAbortlar[kameraId] = ctrl;
  const token = sessionStorage.getItem("pts_token");
  const CRLFCRLF = [13, 10, 13, 10];
  let sonUrl = null;

  fetch(`/kameralar/${kameraId}/akis`, { headers: { Authorization: `Bearer ${token}` }, signal: ctrl.signal })
    .then(async (r) => {
      if (!r.ok || !r.body) throw new Error("Akış kurulamadı");
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = new Uint8Array(0);
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const birlesik = new Uint8Array(buf.length + value.length);
        birlesik.set(buf, 0); birlesik.set(value, buf.length);
        buf = birlesik;

        // Arabellekte tamamlanmış kare(ler) varsa hepsini ardarda işle
        // (Content-Length her zaman gönderildiği için ikili veri içinde sınır
        // dizisini aramaya HİÇ gerek yok — bu, bir JPEG'in tesadüfen sınıra
        // benzeyen baytlar içermesinden kaynaklanabilecek bozulmayı önler).
        while (true) {
          const baslikSonu = _bayt_dizisi_bul(buf, CRLFCRLF);
          if (baslikSonu === -1) break;
          const baslikMetni = dec.decode(buf.slice(0, baslikSonu));
          const eslesme = baslikMetni.match(/Content-Length:\s*(\d+)/i);
          if (!eslesme) { buf = new Uint8Array(0); break; }
          const uzunluk = parseInt(eslesme[1], 10);
          const govdeBas = baslikSonu + 4;
          const govdeBit = govdeBas + uzunluk;
          if (buf.length < govdeBit + 2) break; // kare henüz tam gelmedi
          const jpegBaytlari = buf.slice(govdeBas, govdeBit);
          const el = document.getElementById(`frame-${kameraId}`);
          if (el) {
            let img = el.querySelector("img.camera-frame-img");
            if (!img) {
              el.innerHTML = `<img class="camera-frame-img">`;
              el.style.padding = "0";
              img = el.querySelector("img");
            }
            const yeniUrl = URL.createObjectURL(new Blob([jpegBaytlari], { type: "image/jpeg" }));
            img.src = yeniUrl;
            if (sonUrl) URL.revokeObjectURL(sonUrl);
            sonUrl = yeniUrl;
          }
          buf = buf.slice(govdeBit + 2);
        }
      }
    })
    .catch(() => {})
    .finally(() => {
      // Kasıtlı olarak durdurulmadıysak (kontrolcü hâlâ bizim başlattığımızsa)
      // bağlantı koptuğunda (ağ sorunu, pipeline yeniden başlıyor vb.) kısa bir
      // bekleyle yeniden bağlan.
      if (_kameraAkisAbortlar[kameraId] === ctrl) {
        setTimeout(() => { if (_kameraAkisAbortlar[kameraId] === ctrl) _kameraAkisiBaslat(kameraId); }, 2000);
      }
    });
}

// Akış başlatma/durdurma mantığının kendisi (kameraDuvariniGuncelle'dan
// çıkarıldı, bkz. yukarıdaki 2026-09-21 kök neden notu) -- hem normal karo
// yenilemesinde HEM DE sekme visibilitychange ile öne geldiğinde, karo
// HTML'sini yeniden kurmadan sadece bağlantıları (ve plaka anketini) açıp
// kapatabilmek için ayrı bir fonksiyon. `canliKameralar` boş dizi verilirse
// (sekme arka plandayken) sadece mevcut akışları durdurur, hiçbir şey açmaz.
function _canliAkislariBaslat(canliKameralar) {
  _tumKameraAkislariniDurdur();
  if (_kameraPlakaInterval) { clearInterval(_kameraPlakaInterval); _kameraPlakaInterval = null; }
  if (!canliKameralar.length) return;

  canliKameralar.forEach(k => _kameraAkisiBaslat(k.id));

  // 2026-10-14 kullanıcı isteği: canlı görüntülerin altında yeşil "PLAKA %XX"
  // yazısı çıkmasın. Eskiden burada her kamera için 2 sn'de bir
  // /kameralar/{id}/son-plaka sorgulanıp karonun üzerine o yazı basılıyordu;
  // sorgu da yazı da kaldırıldı (okunan plakalar zaten Son Geçişler ve anlık
  // bildirimlerde görünüyor).
}

// Sekme arka plana alınıp öne geldiğinde akışları durdurup yeniden başlatır
// (bkz. yukarıdaki 2026-09-21 kök neden notu). `_sonCanliKameralar`, en son
// `kameraDuvariniGuncelle` çağrısında hesaplanan canlı kamera listesidir --
// sekme arka planda kalırken bir kamera eklenip/silinmiş olsa bile, sekme
// öne geldiğinde zaten bir sonraki `kameralariYukle()` çağrısı listeyi
// tazeleyecektir (ör. Kamera Yönetimi'nde bir işlem yapılınca).
// 2026-10-12 (kullanıcı: Kameralar sekmesinde sağlık/okuma kalitesi ekranları
// çok geç geliyor): 4 kamera akışı + SSE, tarayıcının sunucu başına ~6 bağlantı
// sınırının 5'ini SÜREKLİ tutuyordu -- Canlı sekmesinden başka bir PTS sekmesine
// geçildiğinde de (yukarıdaki önlem yalnızca TARAYICI sekmesi arka plana
// alınınca devreye giriyordu). Diğer tüm istekler kalan tek bağlantıda sıraya
// giriyordu. Akışlar artık yalnızca Canlı sekmesi ekrandayken açık.
function _canliAkisAcilabilirMi() {
  return !document.hidden && !!document.getElementById("canli-sekme")?.classList.contains("active");
}

document.addEventListener("visibilitychange", () => {
  _canliAkislariBaslat(_canliAkisAcilabilirMi() ? _sonCanliKameralar : []);
});

(function () {
  const dugme = document.querySelector('[data-bs-target="#canli-sekme"]');
  if (!dugme) return;
  dugme.addEventListener("shown.bs.tab", () => _canliAkislariBaslat(_canliAkisAcilabilirMi() ? _sonCanliKameralar : []));
  dugme.addEventListener("hidden.bs.tab", () => _canliAkislariBaslat([]));
})();

function kameraDuvariniGuncelle(kameralar) {
  const duvar = document.getElementById("kameraDuvari");
  const sayacBtn = document.getElementById("kameraSayacBtn");
  if (!duvar) return;
  if (sayacBtn) sayacBtn.innerHTML = `<i class="bi bi-grid-2x2"></i> ${kameralar.length} Kamera`;
  if (!kameralar.length) {
    duvar.innerHTML = `<div class="camera-tile camera-simulated"><div class="camera-label"><span><i class="bi bi-camera-video-fill me-1"></i>KAMERA TANIMLI DEĞİL</span><span class="camera-status">Simülasyon</span></div><div class="camera-empty"><i class="bi bi-camera-video"></i><strong>Henüz kamera eklenmedi</strong><small>Kamera Yönetimi ekranından RTSP kamera ekleyin</small></div></div>`;
    _sonCanliKameralar = [];
    _canliAkislariBaslat([]);
    return;
  }
  duvar.innerHTML = kameralar.map(k => {
    const statusClass = !k.pipeline_calisiyor ? "camera-simulated" : (k.donmus ? "camera-frozen" : "camera-live");
    const statusText = !k.pipeline_calisiyor
      ? (k.kutuphaneler_mevcut ? "Bağlanmıyor" : "Simülasyon")
      : (k.baglaniyor ? "Bağlanıyor…" : k.donmus ? "Görüntü Donmuş" : "Canlı");
    const donmusUyarisi = (k.pipeline_calisiyor && k.donmus)
      ? `<div class="camera-frozen-banner"><i class="bi bi-exclamation-triangle-fill"></i> Görüntü ${k.son_kare_yasi_sn != null ? Math.round(k.son_kare_yasi_sn) + " sn" : ""} önceden beri güncellenmiyor — sistem otomatik yeniden bağlanmayı deniyor</div>`
      : "";
    return `<div class="camera-tile ${statusClass}" id="tile-${k.id}"><div class="camera-label"><span><i class="bi bi-camera-video-fill me-1"></i>${escapeHtml(k.ad).toUpperCase()}</span><span class="camera-status">${statusText}</span></div>${donmusUyarisi}<div class="camera-empty" id="frame-${k.id}"><i class="bi bi-camera-video"></i><strong>${k.yon === "giris" ? "Giriş" : "Çıkış"} kamerası</strong><small>${k.pipeline_calisiyor ? "Görüntü yükleniyor..." : (k.kutuphaneler_mevcut ? "Pipeline başlatılamadı" : "opencv + fast-alpr gerekli")}</small></div></div>`;
  }).join("");

  // Pipeline çalışan kameralar için canlı MJPEG akışını başlat (bkz. yukarıdaki
  // _kameraAkisiBaslat) — artık periyodik "anlık görüntü" çekmiyoruz, tek bir
  // bağlantı üzerinden her yeni kare geldiği an ekrana yansıyor.
  //
  // 2026-09-21: akışlar burada KOŞULSUZ başlatılmıyor -- sekme şu an arka
  // plandaysa (document.hidden) hiç açılmıyor; en son bilinen listeyi
  // `_sonCanliKameralar`'da tutup gerçek başlatma/durdurma kararını
  // `_canliAkislariBaslat`'a bırakıyoruz (bkz. yukarıdaki kök neden notu ve
  // visibilitychange dinleyicisi).
  const canliKameralar = kameralar.filter(k => k.pipeline_calisiyor);
  _sonCanliKameralar = canliKameralar;
  _canliAkislariBaslat(_canliAkisAcilabilirMi() ? canliKameralar : []);
}

document.getElementById("kameraForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("kameraSonuc");
  // DÜZELTME (2026-09-25, sistem taraması): bu form (ve aşağıdaki benzer
  // ~12 form), kamera adı değiştirme/bariyer ekleme gibi YAKIN ZAMANDA
  // eklenen formlarda uygulanan "gönderirken düğmeyi kilitle" korumasından
  // yoksundu -- bir dokunmatik ekranda (bu tür kiosk tarzı bir bariyer
  // terminalinde beklenen bir durum) hızlı çift dokunma, ilk yanıt daha
  // dönmeden AYNI isteği iki kez gönderebiliyordu (ör. burada iki kamera
  // kaydı oluşabilirdi).
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir("/kameralar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ad: document.getElementById("kameraAd").value, rtsp_url: document.getElementById("kameraRtsp").value, yon: document.getElementById("kameraYon").value }) });
    sonuc.className = "small mt-3 text-success"; sonuc.textContent = "Kamera kaydedildi."; e.target.reset(); kameralariYukle();
  } catch (err) {
    sonuc.className = "small mt-3 text-danger"; sonuc.textContent = err.message;
  } finally {
    if (btn) btn.disabled = false;
  }
});

async function kameraSil(id) {
  if (!(await onayAl("Bu kamerayı silmek istediğinize emin misiniz?"))) return;
  try {
    await apiCagir(`/kameralar/${id}`, { method: "DELETE" });
    kameralariYukle();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}
async function kameraYenidenBaslat(id) {
  try {
    const sonuc = await apiCagir(`/kameralar/${id}/yeniden-baslat`, { method: "POST" });
    if (sonuc.basarili) {
      toastGoster("Pipeline yeniden başlatıldı.", "basari");
    } else if (!sonuc.kutuphaneler_mevcut) {
      toastGoster('Gerekli kütüphaneler kurulu değil: pip install "fast-alpr[onnx]" opencv-python requests', "hata");
    } else {
      toastGoster("Pipeline başlatılamadı. Log dosyasını kontrol edin.", "hata");
    }
    kameralariYukle();
  } catch (err) { toastGoster(err.message, "hata"); }
}
document.getElementById("lisansForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("lisansSonuc");
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir("/lisans/aktive-et", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ anahtar: document.getElementById("lisansAnahtari").value }) });
    sonuc.className = "small mt-2 text-success"; sonuc.textContent = "Lisans başarıyla aktive edildi."; lisansYukle();
  } catch (err) {
    sonuc.className = "small mt-2 text-danger"; sonuc.textContent = err.message;
  } finally {
    if (btn) btn.disabled = false;
  }
});

// ---------------------- KAYITLAR (sayfalama destekli) ----------------------

let _kayitlarSayfa = 0;
const _kayitlarLimit = 50;
// DÜZELTME (2026-09-25, sistem taraması): "Son Geçişler" panelinde
// 2026-09-24'te tam olarak AYNI hata sınıfı (eski/bayat bir yanıtın daha
// yeni bir yanıtın üzerine yazması) için eklenen istek-sıralama korumasının
// (bkz. sonGecislerYukle'deki _sonGecislerIstekNo) BURADA -- asıl Kayıtlar
// sekmesinde -- eksik olduğu tespit edildi. kayitlariYukle SSE otomatik
// yenilemesi, sayfa değiştirme ve kayıt düzenleme kaydetme akışlarından
// eşzamanlı/üst üste çağrılabiliyor; önceden ne bir istek numarası ne de
// bir try/catch vardı -- bir istek başarısız olursa tablo eski sayfada
// takılı kalırken sayaç zaten yeni sayfaya geçmiş olabiliyordu, ya da geç
// gelen bayat bir yanıt daha yeni bir sayfanın üzerine yazabiliyordu.
let _kayitlarIstekNo = 0;

// Otomatik arka plan yenilemesi (bkz. _canliBolumleriTazeleDebounce ve
// aşağıdaki 15 sn'lik yedek polling) kullanıcı tam o anda Kayıtlar filtre
// alanlarından birine yazı yazıyorken tabloyu ELİNİN ALTINDAN değiştirip
// yarım kalan aramasını bozmasın diye bu durumu tespit eder.
function _kayitlarFiltresiDuzenleniyorMu() {
  const aktif = document.activeElement;
  return !!aktif && [
    "filtrePlaka", "filtreBaslangic", "filtreBaslangicSaat", "filtreBitis", "filtreBitisSaat", "filtreDurum", "filtreDogrulama",
    "filtreNizamiye",
  ].includes(aktif.id);
}

// Bir tarih (<input type="date">) ve opsiyonel bir saat (<input type="time">)
// alanını backend'in beklediği TEK bir ISO 8601 dizgesine birleştirir.
// 2026-09-21 kullanıcı talebi: "kayıt filtreleme kısmına saat seçme özelliği
// de ekler misin, sadece tarih var, belirli saat aralıklarıyla da kayıt
// almam gerekiyor" -- saat alanı BOŞ bırakılırsa (eski/varsayılan davranış)
// yalnızca tarih gönderilir ("YYYY-MM-DD"), backend bunu "o günün tamamı"
// olarak yorumlamaya devam eder (bkz. main.py::_bitis_tarih_filtresi_sinirini_hesapla
// -- ayrım tam olarak dizgede "T" olup olmamasına göre yapılıyor, bu yüzden
// burada saat verildiğinde MUTLAKA "T" ayırıcılı tam ISO biçimi üretilmeli).
function _tarihSaatDegeriOlustur(tarihId, saatId) {
  const tarih = document.getElementById(tarihId).value;
  if (!tarih) return "";
  const saat = document.getElementById(saatId).value;
  return saat ? `${tarih}T${saat}:00` : tarih;
}

// 2026-09-22 kullanıcı talebi: "Kayıtlar ekranından plaka yazarak arama
// yaptığımda ve o plaka ile işim bittiği zaman panel ekranına geçiş
// yapıyorum. Tekrar Kayıtlar ekranına döndüğümde en son aradığım plaka
// ekranda gözüküyor" -- Bootstrap'ın tab-pane'leri sayfa yüklendiğinden beri
// DOM'da KALICI tuttuğu için (sekme değişince yalnızca gizleniyor, hiçbir
// zaman yeniden oluşturulmuyor), `filtrePlaka` alanı kullanıcı elle
// temizleyene kadar bir önceki aramayı göstermeye devam ediyordu.
//
// Kullanıcının Kayıtlar'dan başka bir sekmeye geçmesini "bu aramayla işim
// bitti" sinyali olarak yorumluyoruz: sekmeden AYRILDIĞI anda (Bootstrap'ın
// `hidden.bs.tab` olayı -- hem üst menüdeki `data-bs-toggle="tab"`
// düğmelerinden HEM DE `sekmeAc()` üzerinden `bootstrap.Tab...show()` ile
// tetiklenen tüm geçişlerde, ör. Panel'deki hızlı erişim/nizamiye kartları,
// güvenilir biçimde tetiklenir) plaka VE tarih aralığı alanlarını temizleyip
// listeyi filtresiz olarak yeniden yüklüyoruz -- böylece Kayıtlar'a her
// döndüğünde temiz bir liste bulur.
//
// 2026-09-23 kullanıcı geri bildirimi (birebir): "kayıtlar ekranında tarih
// filtreleyip kayıt aldığımda başka ekrana geçip tekrar kayıtlar ekranına
// geçiş yapınca en son filtrelediğim tarih sabit kalıyor ... filtrelemeyi
// sıfırlamanı istiyorum" -- ve hemen ardından aynı oturumda: "vardiya ve
// yetki durumu da sıfırlansın". Yani plaka, tarih aralığı (filtreBaslangic/
// filtreBaslangicSaat/filtreBitis/filtreBitisSaat), yetki durumu
// (filtreDurum) VE vardiya (filtreVardiyaAdi) -- Kayıtlar ekranındaki TÜM
// filtre alanları -- artık sekmeden ayrılınca sıfırlanıyor. (Önceki bir
// sürümde yetki durumu/vardiya "bir vardiya boyunca sadece yetkisiz
// geçişleri açık tutmak" gibi kalıcı bir tercih olabileceği varsayımıyla
// BİLİNÇLİ olarak dokunulmadan bırakılmıştı; kullanıcı bu varsayımın kendisi
// için geçerli olmadığını belirtti.)
(function () {
  const kayitlarSekmeDugmesi = document.querySelector('[data-bs-target="#kayitlar-sekme"]');
  if (!kayitlarSekmeDugmesi) return;
  kayitlarSekmeDugmesi.addEventListener("hidden.bs.tab", () => {
    const metinAlanIdleri = ["filtrePlaka", "filtreBaslangic", "filtreBaslangicSaat", "filtreBitis", "filtreBitisSaat", "filtreDurum", "filtreVardiyaAdi", "filtreDogrulama", "filtreNizamiye"];
    const doluAlanVarMi = metinAlanIdleri.some(id => document.getElementById(id)?.value);
    if (!doluAlanVarMi) return;
    metinAlanIdleri.forEach(id => { const el = document.getElementById(id); if (el) el.value = ""; });
    kayitSuzgecDurumuGuncelle();
    kayitlariYukle();
  });
})();

// 2026-09-23 kullanıcı geri bildirimi: "son geçişler de başka sayfaya
// geçiyorum geri döndüğümde en son baktığım sayfada kalıyor görüntü" --
// yukarıdaki Kayıtlar sekmesindeki AYNI davranış sınıfının bir başka örneği:
// sekmeden ayrılınca sayfa numarası (_sonGecislerSayfa) sıfırlanmıyordu, bu
// yüzden ör. 3. sayfadayken başka bir sekmeye geçip geri dönünce hâlâ 3.
// sayfadaydı -- yeni gelen geçişleri görmek için elle "Önceki"ye basmak
// gerekiyordu, "Son Geçişler" adının vaat ettiğinin tam tersi bir deneyim.
// Aynı `hidden.bs.tab` deseni kullanılıyor (hem üst nav-tabs hem sidebar
// üzerinden gelen geçişlerde güvenilir biçimde tetiklenir).
(function () {
  const panelSekmeDugmesi = document.querySelector('[data-bs-target="#panel-sekme"]');
  if (!panelSekmeDugmesi) return;
  panelSekmeDugmesi.addEventListener("hidden.bs.tab", () => {
    if (_sonGecislerSayfa === 0) return;  // zaten 1. sayfadaysa gereksiz bir yeniden yükleme yapma
    sonGecislerYukle();  // varsayılan sifirla=true -- 1. sayfaya döner
  });
})();

// ---------------------- İÇERİDEKİ ARAÇLAR (2026-10-12) ----------------------
// Şu an içeride olan araçlar (bkz. main.py::_iceride_durumu_hesapla). Sekme
// açıkken dakikada bir kendiliğinden yenilenir; filtreler (arama/kapı/sadece
// ziyaretçi) sunucuya gitmeden son veride uygulanır.
let _icerideVeri = null;
let _icerideZamanlayici = null;

function _icerideSureMetni(dk) {
  const gun = Math.floor(dk / 1440), saat = Math.floor((dk % 1440) / 60), dakika = dk % 60;
  if (gun) return `${gun} gün ${saat} sa`;
  if (saat) return `${saat} sa ${dakika} dk`;
  return `${dakika} dk`;
}

function _icerideGirisMetni(iso) {
  const t = new Date(iso);
  const saat = t.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });
  const bugun = new Date();
  if (t.toDateString() === bugun.toDateString()) return saat;
  const dun = new Date(bugun);
  dun.setDate(bugun.getDate() - 1);
  if (t.toDateString() === dun.toDateString()) return `dün ${saat}`;
  return `${t.toLocaleDateString("tr-TR")} ${saat}`;
}

async function icerideAraclariYukle() {
  try {
    _icerideVeri = await apiCagir("/araclar/iceridedurum");
  } catch (e) {
    _yuklemeHatasi("İçerideki araçlar", e);
    return;
  }
  const kapiSecimi = document.getElementById("icerideKapi");
  const onceki = kapiSecimi.value;
  const kapilar = [...new Set([..._icerideVeri.araclar, ..._icerideVeri.onaysiz].map(a => a.kamera_id))].sort();
  kapiSecimi.innerHTML = '<option value="">Tüm kapılar</option>' +
    kapilar.map(k => `<option value="${escapeHtml(k)}">${escapeHtml(k)}</option>`).join("");
  kapiSecimi.value = kapilar.includes(onceki) ? onceki : "";
  icerideCiz();
}

function icerideCiz() {
  const v = _icerideVeri;
  if (!v) return;
  const sadeceZiyaretci = document.getElementById("icerideSadeceZiyaretci").checked;
  const kapi = document.getElementById("icerideKapi").value;
  const ara = document.getElementById("icerideAra").value.trim().toLocaleUpperCase("tr-TR");
  const araBosluksuz = ara.replace(/\s+/g, "");
  const uygun = a => (!kapi || a.kamera_id === kapi) &&
    (!ara || a.plaka_no.replace(/\s+/g, "").includes(araBosluksuz) || (a.kim || "").toLocaleUpperCase("tr-TR").includes(ara));
  const satirAc = a => `role="button" tabindex="0" onclick="olayDetayAc(${Number(a.kayit_id)})" ` +
    `onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();olayDetayAc(${Number(a.kayit_id)})}"`;
  const notHucre = a => a.not_metni ? escapeHtml(a.not_metni) : '<span class="text-muted">-</span>';

  const araclar = v.araclar.filter(a => uygun(a) && (!sadeceZiyaretci || a.ziyaretci));
  document.getElementById("icerideToplam").textContent = v.iceride_sayisi;
  document.getElementById("icerideOzet").textContent =
    `${v.ziyaretci_sayisi} ziyaretçi` + (v.uyarili_sayisi ? ` · ${v.uyarili_sayisi} uzun süredir içeride` : "") +
    ` · güncelleme ${new Date().toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" })}`;
  document.getElementById("icerideTablo").innerHTML = araclar.length ? araclar.map(a => {
    const sinif = a.uyari === "gece" ? "table-danger" : a.uyari === "uzun" ? "table-warning" : "";
    const uyariIkonu = a.uyari === "gece" ? ' <i class="bi bi-moon-stars-fill text-danger" title="Gece yarısını geçti"></i>'
      : a.uyari === "uzun" ? ' <i class="bi bi-exclamation-triangle-fill text-warning" title="Uzun süredir içeride"></i>' : "";
    return `<tr class="${sinif}" ${satirAc(a)}>
      <td class="fw-bold text-nowrap">${escapeHtml(a.plaka_no)}</td>
      <td>${a.kim ? escapeHtml(a.kim) : '<span class="text-muted">-</span>'}</td>
      <td>${tipRozeti(a.tip_kodu)}</td>
      <td class="text-nowrap">${escapeHtml(a.kamera_id)}</td>
      <td class="text-nowrap">${escapeHtml(_icerideGirisMetni(a.giris_saati))}</td>
      <td class="text-nowrap">${escapeHtml(_icerideSureMetni(a.sure_dk))}${uyariIkonu}</td>
      <td>${notHucre(a)}</td></tr>`;
  }).join("") : `<tr><td colspan="7" class="text-muted text-center py-3">${v.araclar.length ? "Filtreye uyan araç yok" : "İçeride araç yok"}</td></tr>`;
  document.getElementById("icerideAciklama").textContent = v.uyari_saat
    ? `Turuncu: ${v.uyari_saat} saatten uzun içerideki ziyaretçi · Kırmızı: gece yarısını geçmiş ziyaretçi · Satıra tıklayınca kayıt detayı açılır.`
    : "Satıra tıklayınca kayıt detayı açılır.";

  const onaysiz = v.onaysiz.filter(uygun);
  document.getElementById("icerideOnaysizSayi").textContent = v.onaysiz.length;
  document.getElementById("icerideOnaysizTablo").innerHTML = onaysiz.length ? onaysiz.map(a => `<tr ${satirAc(a)}>
      <td class="fw-bold text-nowrap">${escapeHtml(a.plaka_no)}</td>
      <td>${durumRozeti(a.yetki_durumu, a.tip_kodu, a.departman)}</td>
      <td class="text-nowrap">${escapeHtml(a.kamera_id)}</td>
      <td class="text-nowrap">${escapeHtml(_icerideGirisMetni(a.giris_saati))}</td>
      <td>${notHucre(a)}</td></tr>`).join("")
    : '<tr><td colspan="5" class="text-muted text-center py-3">Onaylanmamış giriş yok</td></tr>';
}

// ---------------------- İÇERİYİ TEMİZLE (2026-10-26) ----------------------
// Çıkışı kameraya okunmayan araçlar günlerce "içeride" kalıyordu. Görevli
// burada seçip "çıktı" sayar (bkz. main.py::araclar_iceriden_cikar); kayıtlar
// silinmez, son 7 günde çıkarılanlar geri alınabilir.
let _itVeri = null;
const _itSecili = new Set();

async function icerideTemizleAc() {
  _itSecili.clear();
  document.getElementById("itAra").value = "";
  bootstrap.Modal.getOrCreateInstance(document.getElementById("icerideTemizleModal")).show();
  await icerideTemizleYukle();
  // Açılışta süre filtresine uyanların hepsi seçili gelir.
  _itUygunlar().forEach(a => _itSecili.add(a.kayit_id));
  icerideTemizleCiz();
}

async function icerideTemizleYukle() {
  try {
    _itVeri = await apiCagir("/araclar/iceridedurum");
  } catch (e) {
    _yuklemeHatasi("İçerideki araçlar", e);
    return;
  }
  const kapiSecimi = document.getElementById("itKapi");
  const onceki = kapiSecimi.value;
  const kapilar = [...new Set(_itVeri.araclar.map(a => a.kamera_id))].sort();
  kapiSecimi.innerHTML = '<option value="">Tüm kapılar</option>' +
    kapilar.map(k => `<option value="${escapeHtml(k)}">${escapeHtml(k)}</option>`).join("");
  kapiSecimi.value = kapilar.includes(onceki) ? onceki : "";
  icerideTemizleCiz();
}

function _itUygunlar() {
  if (!_itVeri) return [];
  const sureDk = Number(document.getElementById("itSure").value) * 60;
  const kapi = document.getElementById("itKapi").value;
  const ara = document.getElementById("itAra").value.trim().toLocaleUpperCase("tr-TR");
  const araBosluksuz = ara.replace(/\s+/g, "");
  return _itVeri.araclar.filter(a => a.sure_dk >= sureDk && (!kapi || a.kamera_id === kapi) &&
    (!ara || a.plaka_no.replace(/\s+/g, "").includes(araBosluksuz) || (a.kim || "").toLocaleUpperCase("tr-TR").includes(ara)));
}

function icerideTemizleCiz() {
  if (!_itVeri) return;
  const liste = _itUygunlar();
  const gorunen = new Set(liste.map(a => a.kayit_id));
  [..._itSecili].forEach(id => { if (!gorunen.has(id)) _itSecili.delete(id); });
  document.getElementById("itTablo").innerHTML = liste.length ? liste.map(a => `<tr>
      <td><input type="checkbox" class="form-check-input" ${_itSecili.has(a.kayit_id) ? "checked" : ""} onchange="icerideTemizleSec(${Number(a.kayit_id)}, this.checked)" aria-label="${escapeHtml(a.plaka_no)} seç"></td>
      <td class="fw-bold text-nowrap">${escapeHtml(a.plaka_no)}</td>
      <td class="small">${a.kim ? escapeHtml(a.kim) : '<span class="text-muted">-</span>'}</td>
      <td class="small text-nowrap">${escapeHtml(a.kamera_id)}</td>
      <td class="small text-nowrap">${escapeHtml(_icerideGirisMetni(a.giris_saati))}</td>
      <td class="small text-nowrap">${escapeHtml(_icerideSureMetni(a.sure_dk))}</td></tr>`).join("")
    : '<tr><td colspan="6" class="text-muted text-center py-3">Bu süreden uzun içeride görünen araç yok</td></tr>';
  document.getElementById("itHepsi").checked = liste.length > 0 && liste.every(a => _itSecili.has(a.kayit_id));
  document.getElementById("itSeciliSayi").textContent = `${_itSecili.size} araç seçili`;
  document.getElementById("itCikarBtn").disabled = _itSecili.size === 0;

  const geri = _itVeri.elle_cikarilan || [];
  document.getElementById("itGeriSayi").textContent = geri.length;
  document.getElementById("itGeriTablo").innerHTML = geri.length ? geri.map(a => `<tr>
      <td class="fw-bold text-nowrap">${escapeHtml(a.plaka_no)}</td>
      <td class="small">${a.kim ? escapeHtml(a.kim) : ""}</td>
      <td class="small text-muted">${escapeHtml(tarihFormatla(a.elle_cikis_zamani))} · ${escapeHtml(a.elle_cikis_yapan || "")}</td>
      <td class="text-end"><button type="button" class="btn btn-sm btn-outline-secondary" onclick="icerideTemizleGeriAl(${Number(a.kayit_id)})"><i class="bi bi-arrow-counterclockwise"></i> Geri al</button></td></tr>`).join("")
    : '<tr><td class="text-muted small">Yok</td></tr>';
}

function icerideTemizleSec(id, secili) {
  if (secili) _itSecili.add(id); else _itSecili.delete(id);
  icerideTemizleCiz();
}

function icerideTemizleHepsi(secili) {
  _itUygunlar().forEach(a => { if (secili) _itSecili.add(a.kayit_id); else _itSecili.delete(a.kayit_id); });
  icerideTemizleCiz();
}

function _icerideListeleriniYenile() {
  if (typeof icerideAraclariYukle === "function" && _icerideVeri) icerideAraclariYukle();
  if (typeof _kapiIcerideYukle === "function" && document.body.classList.contains("kapi-modu")) _kapiIcerideYukle();
}

async function icerideTemizleUygula() {
  const idler = [..._itSecili];
  if (!idler.length) return;
  if (!(await onayAl(`${idler.length} araç içeriden çıkarılacak (çıkış yaptı sayılacak). Geçiş kayıtları silinmez. Devam edilsin mi?`))) return;
  const btn = document.getElementById("itCikarBtn");
  btn.disabled = true;
  try {
    const r = await apiCagir("/araclar/iceriden-cikar", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kayit_idleri: idler }),
    });
    toastGoster(`${r.cikarilan} araç içeriden çıkarıldı`, "basari");
    _itSecili.clear();
    await icerideTemizleYukle();
    _icerideListeleriniYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  } finally {
    btn.disabled = _itSecili.size === 0;
  }
}

async function icerideTemizleGeriAl(id) {
  try {
    await apiCagir("/araclar/iceriden-cikar/geri-al", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kayit_idleri: [id] }),
    });
    toastGoster("Araç yeniden içeride sayılıyor", "basari");
    await icerideTemizleYukle();
    _icerideListeleriniYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

(function () {
  const dugme = document.querySelector('[data-bs-target="#iceride-sekme"]');
  if (!dugme) return;
  dugme.addEventListener("shown.bs.tab", () => {
    icerideAraclariYukle();
    clearInterval(_icerideZamanlayici);
    _icerideZamanlayici = setInterval(icerideAraclariYukle, 60000);
  });
  dugme.addEventListener("hidden.bs.tab", () => {
    clearInterval(_icerideZamanlayici);
    _icerideZamanlayici = null;
  });
})();

// ---------------------- NÖBET DEFTERİ (2026-10-12) ----------------------
// Vardiya devir-teslim notları (bkz. main.py "NÖBET DEFTERİ"). Güvenlik ve
// operatör hesapları girişte okunmamış açık notları kapatılamayan bir pencerede
// görür; "Okudum" denince okuma kaydedilir. Menüdeki kırmızı rozet okunmamış
// not sayısını gösterir (2 dakikada bir tazelenir).
const _NOBET_KAPI_ANAHTARI = "pts_nobet_kapi";
let _nobetRozetZamanlayici = null;
let _nobetAraZamanlayici = null;
let _nobetModalNotIdleri = [];

function _nobetKapiHatirla(kapi) {
  try { localStorage.setItem(_NOBET_KAPI_ANAHTARI, kapi); } catch (e) { /* özel pencere vb. */ }
}

function _nobetKapiOku() {
  try { return localStorage.getItem(_NOBET_KAPI_ANAHTARI) || ""; } catch (e) { return ""; }
}

function _nobetMetinHtml(metin) {
  return `<div style="white-space: pre-wrap">${escapeHtml(metin)}</div>`;
}

function _nobetBaslikHtml(n) {
  return `<span class="badge bg-secondary me-1">${escapeHtml(n.kapi)}</span>` +
    `<strong>${escapeHtml(n.olusturan_adi)}</strong>` +
    (n.vardiya_adi ? ` <span class="text-muted">(${escapeHtml(n.vardiya_adi)} vardiyası)</span>` : "") +
    ` <span class="text-muted">· ${escapeHtml(tarihFormatla(n.olusturma_zamani))}</span>`;
}

async function nobetRozetGuncelle() {
  let okunmamis;
  try {
    okunmamis = await apiCagir("/nobet-defteri/okunmamis");
  } catch (e) {
    _yuklemeHatasi("Nöbet defteri", e);
    return null;
  }
  document.querySelectorAll(".nobet-rozet").forEach(el => {
    el.textContent = okunmamis.length;
    el.classList.toggle("d-none", okunmamis.length === 0);
  });
  return okunmamis;
}

async function nobetOkunmamislariGoster() {
  if (mevcutRol !== "güvenlik" && mevcutRol !== "operatör") return;
  const okunmamis = await nobetRozetGuncelle();
  if (!okunmamis || !okunmamis.length || !window.bootstrap) return;
  _nobetModalNotIdleri = okunmamis.map(n => n.id);
  document.getElementById("nobetModalSayi").textContent = okunmamis.length;
  document.getElementById("nobetModalIcerik").innerHTML = okunmamis.map(n => `
    <div class="border rounded p-2 mb-2">
      <div class="small mb-1">${_nobetBaslikHtml(n)}</div>
      ${_nobetMetinHtml(n.metin)}
    </div>`).join("");
  bootstrap.Modal.getOrCreateInstance(document.getElementById("nobetOkunmamisModal")).show();
}

async function nobetModalOkudum() {
  const dugme = document.getElementById("nobetOkudumDugmesi");
  dugme.disabled = true;
  try {
    await apiCagir("/nobet-defteri/okudum", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ not_idleri: _nobetModalNotIdleri }) });
    bootstrap.Modal.getOrCreateInstance(document.getElementById("nobetOkunmamisModal")).hide();
    nobetRozetGuncelle();
    if (document.getElementById("nobet-sekme").classList.contains("active")) nobetNotlariYukle();
  } catch (e) {
    toastGoster("Okundu kaydedilemedi: " + e.message, "hata");
  } finally {
    dugme.disabled = false;
  }
}

async function nobetKapilariniYukle() {
  let kapilar = [];
  try { kapilar = await apiCagir("/nobet-defteri/kapilar"); } catch (e) { _yuklemeHatasi("Nöbet defteri kapıları", e); }
  document.getElementById("nobetKapiListesi").innerHTML = kapilar.map(k => `<option value="${escapeHtml(k)}">`).join("");
  const filtre = document.getElementById("nobetFiltreKapi");
  const onceki = filtre.value;
  filtre.innerHTML = '<option value="">Tüm kapılar</option>' + kapilar.map(k => `<option value="${escapeHtml(k)}">${escapeHtml(k)}</option>`).join("");
  filtre.value = kapilar.includes(onceki) ? onceki : "";
  const kapiAlani = document.getElementById("nobetKapi");
  if (!kapiAlani.value) kapiAlani.value = _nobetKapiOku();
}

async function nobetNotlariYukle() {
  const params = new URLSearchParams({ durum: document.querySelector('input[name="nobetDurum"]:checked').value });
  const kapi = document.getElementById("nobetFiltreKapi").value;
  const ara = document.getElementById("nobetAra").value.trim();
  if (kapi) params.set("kapi", kapi);
  if (ara) params.set("ara", ara);
  let notlar;
  try {
    notlar = await apiCagir(`/nobet-defteri?${params}`);
  } catch (e) {
    _yuklemeHatasi("Nöbet defteri", e);
    return;
  }
  const yazabilir = mevcutRol !== "izleyici";
  document.getElementById("nobetListe").innerHTML = notlar.length ? notlar.map(n => {
    const okuyanlar = n.okuyanlar.length
      ? "Okuyanlar: " + n.okuyanlar.map(o => `${escapeHtml(o.kullanici_adi)} (${escapeHtml(tarihFormatla(o.okuma_zamani))})`).join(", ")
      : "Henüz okuyan yok";
    const kapanis = n.kapali
      ? `<div class="small text-success mt-1"><i class="bi bi-check-circle"></i> ${escapeHtml(n.kapatan_adi || "")} kapattı · ${escapeHtml(tarihFormatla(n.kapanma_zamani))}${n.kapanis_notu ? ": " + escapeHtml(n.kapanis_notu) : ""}</div>`
      : yazabilir ? `<div class="mt-1 nobet-kapat-alani">
          <button type="button" class="btn btn-sm btn-outline-success" onclick="nobetKapatmaAlaniAc(${Number(n.id)})"><i class="bi bi-check2"></i> Kapat (çözüldü)</button>
          <div class="input-group input-group-sm mt-1 d-none" id="nobetKapat${Number(n.id)}">
            <input type="text" class="form-control" maxlength="500" placeholder="Kapanış notu (isteğe bağlı), örn. tamir edildi">
            <button type="button" class="btn btn-success" onclick="nobetNotuKapat(${Number(n.id)})">Onayla</button>
          </div></div>` : "";
    const okunmadi = !n.okundu && !n.kapali ? ' <span class="badge bg-danger">okunmadı</span>' : "";
    return `<div class="border rounded p-2 mb-2 ${n.kapali ? "bg-light" : ""}">
      <div class="small mb-1">${_nobetBaslikHtml(n)}${okunmadi}</div>
      ${_nobetMetinHtml(n.metin)}
      <div class="small text-muted mt-1">${okuyanlar}</div>
      ${kapanis}
    </div>`;
  }).join("") : '<span class="text-muted">Not yok.</span>';
  nobetKayanGuncelle();
}

function nobetKapatmaAlaniAc(id) {
  const alan = document.getElementById(`nobetKapat${id}`);
  alan.classList.remove("d-none");
  alan.querySelector("input").focus();
}

async function nobetNotuKapat(id) {
  const kapanisNotu = document.querySelector(`#nobetKapat${id} input`).value.trim();
  try {
    await apiCagir(`/nobet-defteri/${id}/kapat`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kapanis_notu: kapanisNotu || null }) });
    toastGoster("Not kapatıldı", "basari");
    nobetNotlariYukle();
    nobetRozetGuncelle();
  } catch (e) {
    toastGoster("Not kapatılamadı: " + e.message, "hata");
  }
}

async function nobetZiyaretcileriYukle() {
  const el = document.getElementById("nobetZiyaretciler");
  if (!el) return;
  try {
    const veri = await apiCagir("/araclar/iceridedurum");
    const ziyaretciler = veri.araclar.filter(a => a.ziyaretci);
    document.getElementById("nobetZiyaretciSayi").textContent = ziyaretciler.length;
    el.innerHTML = ziyaretciler.length ? ziyaretciler.map(a =>
      `<div class="${a.uyari ? "text-danger fw-bold" : ""}">${escapeHtml(a.plaka_no)}` +
      `${a.kim ? " · " + escapeHtml(a.kim) : ""} · ${escapeHtml(_icerideSureMetni(a.sure_dk))}</div>`).join("")
      : '<span class="text-muted">İçeride ziyaretçi yok.</span>';
  } catch (e) {
    _yuklemeHatasi("İçerideki ziyaretçiler", e);
  }
}

document.getElementById("nobetNotForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const metin = document.getElementById("nobetMetin").value.trim();
  const kapi = document.getElementById("nobetKapi").value.trim() || "Genel";
  if (!metin) return;
  try {
    await apiCagir("/nobet-defteri", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ metin, kapi }) });
    _nobetKapiHatirla(kapi);
    document.getElementById("nobetMetin").value = "";
    toastGoster("Not kaydedildi", "basari");
    nobetKapilariniYukle();
    nobetNotlariYukle();
  } catch (err) {
    toastGoster("Not kaydedilemedi: " + err.message, "hata");
  }
});

document.getElementById("nobetAra").addEventListener("input", () => {
  clearTimeout(_nobetAraZamanlayici);
  _nobetAraZamanlayici = setTimeout(nobetNotlariYukle, 300);
});

(function () {
  const dugme = document.querySelector('[data-bs-target="#nobet-sekme"]');
  if (!dugme) return;
  dugme.addEventListener("shown.bs.tab", () => {
    nobetKapilariniYukle();
    nobetNotlariYukle();
    // 2026-11-03 (kullanıcı isteği): "İçeride kalan ziyaretçiler" kartı Nöbet Defteri'nden
    // kaldırıldı; aynı liste İçerideki Araçlar ekranında ve Kontrol Merkezi'nde var.
  });
})();

function _nobetDefteriniBaslat() {
  nobetOkunmamislariGoster();
  nobetKayanGuncelle();
  okunamayanlariYukle();
  clearInterval(_okunamayanZamanlayici);
  _okunamayanZamanlayici = setInterval(okunamayanlariYukle, 20000);
  clearInterval(_nobetRozetZamanlayici);
  _nobetRozetZamanlayici = setInterval(() => { nobetRozetGuncelle(); nobetKayanGuncelle(); }, 60000);
}

// ---------------------- NÖBET DEFTERİ KAYAN YAZI (2026-10-26) ----------------------
// Açık (kapatılmamış) nöbet notları her ekranın üstünde kayan bir şeritte
// görünür; klasik panelde ve Kapı Modunda. Okunmamış notlar "YENİ" ile işaretli.
// Şeride tıklayınca Nöbet Defteri açılır; "x" ile gizlenen şerit yeni bir not
// gelene kadar (bu oturumda) kapalı kalır. Not yoksa şerit hiç görünmez.
const _NOBET_KAYAN_GIZLI = "pts_nobet_kayan_gizli";
let _nobetKayanSonId = 0;

async function nobetKayanGuncelle() {
  let notlar, beklenenler;
  try {
    [notlar, beklenenler] = await Promise.all([
      apiCagir("/nobet-defteri?durum=acik&limit=30"),
      apiCagir("/beklenen-ziyaretciler").catch(() => []),
    ]);
  } catch (e) {
    return; // şerit yardımcı bir gösterge; hata toast'u basmaya değmez
  }
  // Ön kayıtlı ve bugün henüz gelmemiş ziyaretçiler de şeritte (2026-10-26).
  beklenenler = beklenenler.filter(b => b.durum === "bekleniyor");
  const enBuyuk = liste => liste.reduce((m, x) => Math.max(m, x.id), 0);
  _nobetKayanSonId = `${enBuyuk(notlar)}-${enBuyuk(beklenenler)}`;
  let gizliImza = "";
  try { gizliImza = sessionStorage.getItem(_NOBET_KAYAN_GIZLI) || ""; } catch (e) { /* yok say */ }
  const goster = (notlar.length + beklenenler.length) > 0 && _nobetKayanSonId !== gizliImza;
  const beklenenMetni = beklenenler.map(b =>
    `<span class="nk-not"><span class="nk-beklenen">BEKLENEN</span>${escapeHtml(b.plaka_no)}` +
    `${b.misafir_adi ? " — " + escapeHtml(b.misafir_adi) : ""}` +
    `${b.ev_sahibi ? ` <span class="nk-kim">(${escapeHtml(b.ev_sahibi)})</span>` : ""}` +
    `${b.beklenen_saat ? ` <span class="nk-kim">· ${escapeHtml(b.beklenen_saat)}</span>` : ""}</span>`);
  const metin = [...beklenenMetni, ...notlar.map(n =>
    `<span class="nk-not">${n.okundu ? "" : '<span class="nk-yeni">YENİ</span>'}` +
    `<span class="nk-kapi">${escapeHtml(n.kapi)}</span>${escapeHtml(n.metin.replace(/\s+/g, " "))}` +
    ` <span class="nk-kim">— ${escapeHtml(n.olusturan_adi)}, ${escapeHtml(tarihFormatla(n.olusturma_zamani))}</span></span>`,
  )].join('<span class="nk-ayrac">✦</span>');
  // Kayma hızı metin uzunluğundan bağımsız kalsın (~ saniyede 8 karakter).
  const sure = Math.max(18, Math.round((notlar.reduce((t, n) => t + n.metin.length + 40, 0) + beklenenler.length * 60) / 8));
  document.querySelectorAll(".nobet-kayan").forEach(serit => {
    serit.classList.toggle("d-none", !goster);
    if (!goster) return;
    serit.querySelector(".nk-sayi").textContent = notlar.length + beklenenler.length;
    const kayan = serit.querySelector(".nk-metin");
    if (kayan.dataset.icerik !== metin) {  // aynı içerikte animasyon baştan başlamasın
      kayan.innerHTML = metin;
      kayan.dataset.icerik = metin;
      kayan.style.animationDuration = `${sure}s`;
    }
  });
}

function nobetKayanAc() {
  if (document.body.classList.contains("kapi-modu")) {
    if (typeof kapiSekme === "function") kapiSekme("nobet");
    return;
  }
  if (_ekranIzinli("nobet")) sekmeAc("#nobet-sekme");
}

function nobetKayanGizle(e) {
  e?.stopPropagation();
  try { sessionStorage.setItem(_NOBET_KAYAN_GIZLI, String(_nobetKayanSonId)); } catch (err) { /* yok say */ }
  document.querySelectorAll(".nobet-kayan").forEach(serit => serit.classList.add("d-none"));
}

// ---------------------- BEKLENEN ZİYARETÇİLER (ön kayıt, 2026-10-26) ----------------------
// Bkz. main.py "BEKLENEN ZİYARETÇİ". Nöbet Defteri sekmesinde (Kapı Modunda da
// aynı sekme açılır) liste ve ekleme formu.
const _BEKLENEN_DURUM = {
  bekleniyor: '<span class="badge bg-warning text-dark">Bekleniyor</span>',
  ileri_tarih: '<span class="badge bg-light text-dark border">İleri tarih</span>',
  geldi: '<span class="badge bg-success">Geldi</span>',
  gelmedi: '<span class="badge bg-secondary">Gelmedi</span>',
  iptal: '<span class="badge bg-dark">İptal</span>',
};

function _yerelTarihMetni(t) {
  const d = new Date(t);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

async function beklenenleriYukle() {
  const kapsam = document.querySelector('input[name="beklenenKapsam"]:checked')?.value || "guncel";
  const tbody = document.getElementById("beklenenTablo");
  let liste;
  try {
    liste = await apiCagir(`/beklenen-ziyaretciler?kapsam=${kapsam}`);
  } catch (e) {
    _yuklemeHatasi("Beklenen ziyaretçiler", e);
    return;
  }
  document.getElementById("beklenenSayi").textContent = liste.filter(b => b.durum === "bekleniyor").length;
  const operatorMu = rolYeterli("operatör");
  tbody.innerHTML = liste.length ? liste.map(b => {
    const bas = new Date(b.baslangic).toLocaleDateString("tr-TR");
    const bit = new Date(b.bitis).toLocaleDateString("tr-TR");
    const tarih = (bas === bit ? bas : `${bas} – ${bit}`) + (b.beklenen_saat ? ` · ${escapeHtml(b.beklenen_saat)}` : "");
    const geldi = b.ilk_gelis_zamani
      ? `<div class="small text-muted">${escapeHtml(tarihFormatla(b.ilk_gelis_zamani))} · ${escapeHtml(b.ilk_gelis_kamera || "")}</div>` : "";
    const iptalEdilebilir = operatorMu && ["bekleniyor", "ileri_tarih"].includes(b.durum);
    return `<tr>
      <td class="fw-bold text-nowrap">${b.ilk_gelis_kayit_id
        ? `<a href="#" onclick="olayDetayAc(${Number(b.ilk_gelis_kayit_id)});return false">${escapeHtml(b.plaka_no)}</a>` : escapeHtml(b.plaka_no)}</td>
      <td>${b.misafir_adi ? escapeHtml(b.misafir_adi) : '<span class="text-muted">-</span>'}${b.aciklama ? `<div class="small text-muted">${escapeHtml(b.aciklama)}</div>` : ""}</td>
      <td class="small">${b.ev_sahibi ? escapeHtml(b.ev_sahibi) : '<span class="text-muted">-</span>'}${b.davet ? ' <span class="badge bg-info text-dark" title="Ev sahibi kendisi davet etti">davet</span>' : ""}</td>
      <td class="small text-nowrap">${tarih}<div class="text-muted">${escapeHtml(b.olusturan_adi)}</div></td>
      <td>${_BEKLENEN_DURUM[b.durum] || escapeHtml(b.durum)}${geldi}</td>
      <td class="text-end">${iptalEdilebilir ? `<button type="button" class="btn btn-sm btn-outline-danger" onclick="beklenenIptal(${Number(b.id)})" title="Ön kaydı iptal et"><i class="bi bi-x-lg"></i></button>` : ""}</td>
    </tr>`;
  }).join("") : `<tr><td colspan="6" class="text-muted text-center py-3">${kapsam === "guncel" ? "Beklenen ziyaretçi yok" : "Son 30 günde kayıt yok"}</td></tr>`;
}

async function beklenenIptal(id) {
  if (!(await onayAl("Bu ön kayıt iptal edilsin mi? Araç gelirse artık otomatik onaylanmaz."))) return;
  try {
    await apiCagir(`/beklenen-ziyaretciler/${id}/iptal`, { method: "POST" });
    beklenenleriYukle();
    nobetKayanGuncelle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

document.getElementById("beklenenForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const tarih = document.getElementById("bkTarih").value;
  const gun = Math.max(1, Math.min(31, Number(document.getElementById("bkGun").value) || 1));
  const govde = {
    plaka_no: document.getElementById("bkPlaka").value,
    misafir_adi: document.getElementById("bkMisafir").value,
    ev_sahibi: document.getElementById("bkEvSahibi").value,
    aciklama: document.getElementById("bkAciklama").value,
    beklenen_saat: document.getElementById("bkSaat").value || null,
    tarih,
  };
  if (gun > 1) {
    const bitis = new Date(`${tarih}T12:00:00`);
    bitis.setDate(bitis.getDate() + gun - 1);
    govde.bitis_tarihi = _yerelTarihMetni(bitis);
  }
  const btn = e.target.querySelector('button[type="submit"]');
  btn.disabled = true;
  try {
    const b = await apiCagir("/beklenen-ziyaretciler", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    toastGoster(b.tanimli_arac ? `${b.plaka_no} zaten tanımlı (yetkili) bir araç; ön kayıt yine de eklendi.` : `${b.plaka_no} için ön kayıt eklendi`,
      b.tanimli_arac ? "bilgi" : "basari");
    ["bkPlaka", "bkMisafir", "bkEvSahibi", "bkAciklama", "bkSaat"].forEach(id => { document.getElementById(id).value = ""; });
    document.getElementById("bkGun").value = 1;
    beklenenleriYukle();
    nobetKayanGuncelle();
  } catch (err) {
    toastGoster("Ön kayıt eklenemedi: " + err.message, "hata");
  } finally {
    btn.disabled = false;
  }
});

(function () {
  const tarih = document.getElementById("bkTarih");
  if (tarih && !tarih.value) tarih.value = _yerelTarihMetni(new Date());
  const dugme = document.querySelector('[data-bs-target="#nobet-sekme"]');
  dugme?.addEventListener("shown.bs.tab", beklenenleriYukle);
})();

// ---------------------- RESMİ ARAÇ GÖREV TAKİBİ (2026-10-30) ----------------------
// Lisans modülü "resmi_arac" (varsayılan kapalı): uç 403 dönerse sekme hiç
// görünmez. Bkz. main.py "RESMİ ARAÇ GÖREV TAKİBİ".
let _resmiModulAcik = false;
let _resmiAraclar = [];
const _GOREV_DURUM_RENK = {
  bekliyor: "secondary", "görevde": "primary", "tamamlandı": "success", gecikti: "danger",
  "geç döndü": "warning", "kullanılmadı": "light", iptal: "light",
};

async function resmiModulHazirla() {
  try {
    _resmiAraclar = await apiCagir("/resmi-araclar");
    _resmiModulAcik = true;
  } catch (e) {
    _resmiModulAcik = false;
  }
  document.querySelectorAll(".resmi-modul").forEach(el => el.classList.toggle("d-none", !_resmiModulAcik));
  // Kapı Modu bu yanıttan önce açılmış olabilir: uyarı alanını ve sekme rozetini şimdi doldur.
  if (_resmiModulAcik) {
    klonUyarilariYukle();
    if (typeof kapiResmiYukle === "function" && document.body.classList.contains("kapi-modu")) kapiResmiYukle();
  }
}

function _gorevRozet(g) {
  const renk = _GOREV_DURUM_RENK[g.durum] || "secondary";
  return `<span class="badge text-bg-${renk}${renk === "light" ? " border" : ""}">${escapeHtml(g.durum)}</span>`;
}

function _kisaZaman(iso) {
  return iso ? new Date(iso).toLocaleString("tr-TR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
}

async function resmiAraclariYukle() {
  const tablo = document.getElementById("resmiAracTablo");
  try {
    _resmiAraclar = await apiCagir("/resmi-araclar");
  } catch (e) {
    tablo.innerHTML = `<tr><td colspan="5" class="text-danger small p-3">${escapeHtml(e.message)}</td></tr>`;
    return;
  }
  const duzenle = rolYeterli("operatör");
  tablo.innerHTML = _resmiAraclar.length ? _resmiAraclar.map(a => {
    const konum = a.konum === "disarida" ? '<span class="badge text-bg-warning">Dışarıda</span>'
      : a.konum === "iceride" ? '<span class="badge text-bg-success">İçeride</span>' : '<span class="text-muted small">-</span>';
    const g = a.gorevler.find(x => ["görevde", "gecikti"].includes(x.durum)) || a.gorevler.find(x => x.durum === "bekliyor");
    const gorev = g ? `${_gorevRozet(g)} <span class="small">${escapeHtml(g.gorevli)} · ${_kisaZaman(g.baslangic)}–${_kisaZaman(g.bitis)}</span>`
      : '<span class="text-muted small">Görev emri yok</span>';
    return `<tr class="${a.aktif ? "" : "text-muted"}">
      <td class="fw-bold text-nowrap">${escapeHtml(a.plaka_no)}</td>
      <td>${escapeHtml(a.ad)}${a.birim ? `<div class="small text-muted">${escapeHtml(a.birim)}</div>` : ""}${a.aktif ? "" : ' <span class="badge text-bg-light border">pasif</span>'}</td>
      <td>${konum}${a.son_gecis ? `<div class="small text-muted">${_kisaZaman(a.son_gecis)}</div>` : ""}</td>
      <td>${gorev}</td>
      <td class="text-end text-nowrap">${a.gorevsiz_cikis_kayit_id && rolYeterli("güvenlik") ? `<button class="btn btn-sm btn-primary me-1" data-kayit="${Number(a.gorevsiz_cikis_kayit_id)}"
          data-plaka="${escapeHtml(a.plaka_no)}" data-zaman="${escapeHtml(a.son_gecis)}" title="Kameranın kaydettiği çıkışa görev bilgisi gir"
          onclick="gorevModalAc({ kayitId: Number(this.dataset.kayit), plaka: this.dataset.plaka, cikis: this.dataset.zaman })">Çıkışı işle</button>` : ""}${duzenle ? `<button class="btn btn-sm btn-outline-secondary" onclick="resmiAracModalAc(${Number(a.id)})" title="Aracı düzenle" aria-label="Aracı düzenle"><i class="bi bi-pencil"></i></button>` : ""}</td>
    </tr>`;
  }).join("") : '<tr><td colspan="5" class="text-muted small p-3">Henüz resmi araç yok. "Araç ekle" ile kurumun araçlarını girin.</td></tr>';
  _aracSecenekleri("geArac", document.getElementById("geAra").value);
}

function resmiAracModalAc(id) {
  const a = _resmiAraclar.find(x => x.id === id) || { plaka_no: "", ad: "", birim: "", aciklama: "", aktif: true };
  document.getElementById("raId").value = id || "";
  document.getElementById("raPlaka").value = a.plaka_no;
  document.getElementById("raAd").value = a.ad;
  document.getElementById("raBirim").value = a.birim || "";
  document.getElementById("raAciklama").value = a.aciklama || "";
  document.getElementById("raAktif").checked = a.aktif;
  document.getElementById("resmiAracModalBaslik").textContent = id ? "Resmi aracı düzenle" : "Resmi araç ekle";
  document.getElementById("raKaldir").classList.toggle("d-none", !id);
  bootstrap.Modal.getOrCreateInstance(document.getElementById("resmiAracModal")).show();
}

document.getElementById("resmiAracForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("raId").value;
  const govde = {
    plaka_no: document.getElementById("raPlaka").value, ad: document.getElementById("raAd").value,
    birim: document.getElementById("raBirim").value, aciklama: document.getElementById("raAciklama").value,
    aktif: document.getElementById("raAktif").checked,
  };
  try {
    await apiCagir(id ? `/resmi-araclar/${id}` : "/resmi-araclar", {
      method: id ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    bootstrap.Modal.getInstance(document.getElementById("resmiAracModal"))?.hide();
    toastGoster(`${govde.plaka_no.toLocaleUpperCase("tr-TR")} kaydedildi`, "basari");
    resmiAraclariYukle();
  } catch (err) {
    toastGoster("Kaydedilemedi: " + err.message, "hata");
  }
});

async function resmiAracKaldir() {
  const id = document.getElementById("raId").value;
  const plaka = document.getElementById("raPlaka").value;
  if (!id || !(await onayAl(`${plaka} resmi araç listesinden kaldırılacak. Kişiler'deki kaydı ve geçiş kayıtları etkilenmez.`,
    { baslik: "Listeden kaldırılsın mı?", onayMetni: "Kaldır" }))) return;
  try {
    await apiCagir(`/resmi-araclar/${id}`, { method: "DELETE" });
    bootstrap.Modal.getInstance(document.getElementById("resmiAracModal"))?.hide();
    toastGoster(`${plaka} listeden kaldırıldı`, "basari");
    resmiAraclariYukle();
  } catch (err) {
    toastGoster(err.message, "hata");
  }
}

async function gorevEmirleriniYukle() {
  const tablo = document.getElementById("gorevEmriTablo");
  let liste;
  try {
    liste = await apiCagir(`/gorev-emirleri?kapsam=${document.getElementById("gorevKapsam").value}`);
  } catch (e) {
    tablo.innerHTML = `<tr><td colspan="6" class="text-danger small p-3">${escapeHtml(e.message)}</td></tr>`;
    return;
  }
  const iptal = rolYeterli("operatör");
  _gorevListesi = liste;
  tablo.innerHTML = liste.length ? liste.map(g => `<tr>
      <td class="text-nowrap"><b>${escapeHtml(g.plaka_no || "")}</b><div class="small text-muted">${escapeHtml(g.arac_adi || "")}</div></td>
      <td>${escapeHtml(g.gorevli)}${g.guzergah ? `<div class="small text-muted">${escapeHtml(g.guzergah)}</div>` : ""}</td>
      <td class="small text-nowrap">${_kisaZaman(g.baslangic)}<br>${_kisaZaman(g.bitis)}</td>
      <td class="small text-nowrap">${g.cikis_zamani ? "↑ " + _kisaZaman(g.cikis_zamani) : "-"}<br>${g.donus_zamani ? "↓ " + _kisaZaman(g.donus_zamani) : ""}</td>
      <td>${_gorevRozet(g)}${g.sonradan_giren ? `<div class="small text-muted" title="Kamera çıkışı gördükten sonra girildi">sonradan: ${escapeHtml(g.sonradan_giren)}</div>` : ""}</td>
      <td class="text-end text-nowrap">${g.durum !== "iptal" && rolYeterli("güvenlik") ? `<button class="btn btn-sm btn-outline-secondary me-1" onclick="gorevModalAc({ gorevId: ${Number(g.id)} })" title="Düzenle" aria-label="Düzenle"><i class="bi bi-pencil"></i></button>` : ""}${iptal && g.durum === "bekliyor" ? `<button class="btn btn-sm btn-outline-danger" onclick="gorevEmriIptal(${Number(g.id)})">İptal</button>` : ""}</td>
    </tr>`).join("") : '<tr><td colspan="6" class="text-muted small p-3">Görev emri yok.</td></tr>';
}

async function gorevEmriIptal(id) {
  if (!(await onayAl("Görev emri iptal edilecek. Araç bu görevle çıkarsa görevsiz sayılır.",
    { baslik: "Görev emri iptal edilsin mi?", onayMetni: "Evet, iptal et" }))) return;
  try {
    await apiCagir(`/gorev-emirleri/${id}/iptal`, { method: "POST" });
    gorevEmirleriniYukle();
    resmiAraclariYukle();
  } catch (err) { toastGoster(err.message, "hata"); }
}

function _yerelZamanMetni(d) {
  return `${_yerelTarihMetni(d)}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

document.getElementById("gorevEmriForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector('button[type="submit"]');
  btn.disabled = true;
  try {
    const g = await apiCagir("/gorev-emirleri", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        resmi_arac_id: Number(document.getElementById("geArac").value),
        gorevli: document.getElementById("geGorevli").value, guzergah: document.getElementById("geGuzergah").value,
        aciklama: document.getElementById("geAciklama").value,
        baslangic: document.getElementById("geBaslangic").value, bitis: document.getElementById("geBitis").value,
      }),
    });
    toastGoster(`${g.plaka_no} için görev emri #${g.id} kaydedildi`, "basari");
    ["geGorevli", "geGuzergah", "geAciklama"].forEach(id => { document.getElementById(id).value = ""; });
    gorevEmirleriniYukle();
    resmiAraclariYukle();
  } catch (err) {
    toastGoster("Görev emri kaydedilemedi: " + err.message, "hata");
  } finally {
    btn.disabled = false;
  }
});

// Görev formlarındaki araç arama kutusu: seçim listesini plakaya / araç adına göre süzer.
function _aracSecenekleri(secim, aranan = "") {
  const sade = m => (m || "").toLocaleUpperCase("tr-TR").replace(/[^0-9A-ZÇĞİÖŞÜ]/g, "");
  const a = sade(aranan);
  const liste = _resmiAraclar.filter(x => x.aktif && (!a || sade(x.plaka_no).includes(a) || sade(x.ad).includes(a)));
  const el = document.getElementById(secim);
  const onceki = el.value;
  el.innerHTML = liste.map(x => `<option value="${Number(x.id)}">${escapeHtml(x.plaka_no)} — ${escapeHtml(x.ad)}</option>`).join("");
  if (liste.some(x => String(x.id) === onceki)) el.value = onceki;
  const sonuc = document.getElementById(secim.replace("Arac", "AraSonuc"));
  if (sonuc) {
    sonuc.classList.toggle("d-none", !a);
    sonuc.classList.toggle("text-danger", a && !liste.length);
    sonuc.textContent = !a ? "" : liste.length ? `${liste.length} araç bulundu` : "Bu aramayla resmi araç yok";
  }
}

document.querySelectorAll(".arac-ara").forEach(girdi => {
  girdi.addEventListener("input", () => _aracSecenekleri(girdi.dataset.secim, girdi.value));
  // Enter formu göndermesin; tek sonuç varsa zaten seçilidir.
  girdi.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); document.getElementById(girdi.dataset.secim).focus(); } });
});

// Toplu ekleme: Kişiler'deki kurum kayıtları ve plaka serileri -> önizleme -> onay.
let _resmiAdaylar = [];

function resmiTopluAc() {
  bootstrap.Modal.getOrCreateInstance(document.getElementById("resmiTopluModal")).show();
  setTimeout(() => document.getElementById("rtKurum").focus(), 300);
}

function _rtSayac() {
  const n = document.querySelectorAll("#rtTablo input.rt-sec:checked").length;
  const btn = document.getElementById("rtEkle");
  btn.disabled = !n;
  btn.textContent = n ? `Seçilen ${n} aracı ekle` : "Seçilenleri ekle";
}

document.getElementById("resmiTopluAraForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const tablo = document.getElementById("rtTablo");
  const params = new URLSearchParams({ kurum: document.getElementById("rtKurum").value, plaka: document.getElementById("rtSeri").value });
  try {
    _resmiAdaylar = await apiCagir(`/resmi-araclar/adaylar?${params}`);
  } catch (err) {
    tablo.innerHTML = `<tr><td colspan="5" class="text-danger small p-3">${escapeHtml(err.message)}</td></tr>`;
    return;
  }
  const yeni = _resmiAdaylar.filter(a => !a.zaten_kayitli).length;
  document.getElementById("rtOzet").textContent =
    `${_resmiAdaylar.length} plaka bulundu: ${yeni} yeni, ${_resmiAdaylar.length - yeni} zaten resmi araç. Araç adlarını eklemeden önce düzeltebilirsiniz.`;
  tablo.innerHTML = _resmiAdaylar.length ? _resmiAdaylar.map((a, i) => `<tr class="${a.zaten_kayitli ? "text-muted" : ""}">
      <td><input type="checkbox" class="form-check-input rt-sec" data-i="${i}" ${a.zaten_kayitli ? "disabled" : "checked"} aria-label="Seç"></td>
      <td class="fw-bold text-nowrap">${escapeHtml(a.plaka_no)}</td>
      <td>${a.zaten_kayitli ? escapeHtml(a.ad) + ' <span class="badge text-bg-light border">kayıtlı</span>'
        : `<input type="text" class="form-control form-control-sm rt-ad" data-i="${i}" maxlength="100" value="${escapeHtml(a.ad)}">`}</td>
      <td class="small">${escapeHtml(a.birim || "")}</td>
      <td class="small text-muted">${escapeHtml(a.neden)}</td></tr>`).join("")
    : '<tr><td colspan="5" class="text-muted small p-3">Eşleşen plaka yok.</td></tr>';
  document.getElementById("rtHepsi").checked = true;
  _rtSayac();
});

document.getElementById("rtTablo")?.addEventListener("change", e => { if (e.target.classList.contains("rt-sec")) _rtSayac(); });
document.getElementById("rtHepsi")?.addEventListener("change", e => {
  document.querySelectorAll("#rtTablo input.rt-sec:not(:disabled)").forEach(c => { c.checked = e.target.checked; });
  _rtSayac();
});

async function resmiTopluEkle() {
  const araclar = [...document.querySelectorAll("#rtTablo input.rt-sec:checked")].map(c => {
    const a = _resmiAdaylar[Number(c.dataset.i)];
    const ad = document.querySelector(`#rtTablo input.rt-ad[data-i="${c.dataset.i}"]`)?.value.trim() || a.ad;
    return { plaka_no: a.plaka_no, ad, birim: a.birim };
  });
  if (!araclar.length) return;
  if (!(await onayAl(`Seçilen ${araclar.length} araç resmi araç olarak eklenecek. Bu araçların her çıkışında görev emri aranır; görevsiz çıkışta kapıya uyarı düşer.`,
    { baslik: "Resmi araçlar eklensin mi?", onayMetni: `${araclar.length} aracı ekle`, guvenli: true }))) return;
  const btn = document.getElementById("rtEkle");
  btn.disabled = true;
  try {
    const r = await apiCagir("/resmi-araclar/toplu", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ araclar }),
    });
    toastGoster(`${r.eklenen} resmi araç eklendi${r.atlanan ? `, ${r.atlanan} zaten kayıtlıydı` : ""}`, "basari");
    document.getElementById("resmiTopluAraForm").requestSubmit();
    resmiAraclariYukle();
  } catch (err) {
    toastGoster("Eklenemedi: " + err.message, "hata");
    btn.disabled = false;
  }
}

// Resmi araç çıkışı penceresi: { kayitId, plaka, cikis } kameranın kaydettiği
// çıkışa görev bilgisi; { gorevId } var olan görevi düzenler; boş: yeni görev.
let _gorevListesi = [];

async function gorevModalAc(secenek = {}) {
  const $ = id => document.getElementById(id);
  let gorev = secenek.gorevId ? _gorevListesi.find(g => g.id === secenek.gorevId) : null;
  if (secenek.gorevId && !gorev) {
    try { gorev = (await apiCagir("/gorev-emirleri")).find(g => g.id === secenek.gorevId); } catch (e) { /* aşağıda */ }
    if (!gorev) { toastGoster("Görev bulunamadı", "hata"); return; }
  }
  const yeni = !gorev && !secenek.kayitId;
  if (yeni) {
    try { _resmiAraclar = await apiCagir("/resmi-araclar"); } catch (e) { toastGoster(e.message, "hata"); return; }
    $("gmAra").value = "";
    _aracSecenekleri("gmArac");
    if (secenek.aracId) $("gmArac").value = String(secenek.aracId);
  }
  $("gmAracAlani").classList.toggle("d-none", !yeni);
  $("gmBaslangicAlani").classList.toggle("d-none", !yeni);
  $("gmArac").required = $("gmBaslangic").required = yeni;
  $("gmKayit").value = secenek.kayitId || "";
  $("gmGorev").value = gorev ? gorev.id : "";
  const bilgi = $("gmCikisBilgi");
  if (gorev) {
    bilgi.innerHTML = `<b>${escapeHtml(gorev.plaka_no || "")}</b> · görev #${Number(gorev.id)}` +
      (gorev.cikis_zamani ? ` · çıkış ${escapeHtml(_kisaZaman(gorev.cikis_zamani))}` : "");
  } else if (secenek.kayitId) {
    bilgi.innerHTML = `<b>${escapeHtml(secenek.plaka || "")}</b> kameradan çıkış olarak kaydedildi` +
      (secenek.cikis ? ` (${escapeHtml(_kisaZaman(secenek.cikis))})` : "") + ". Görev bilgisini girin.";
  }
  bilgi.classList.toggle("d-none", yeni);
  const simdi = new Date();
  $("gmBaslangic").value = _yerelZamanMetni(simdi);
  $("gmBitis").value = gorev ? _yerelZamanMetni(new Date(gorev.bitis)) : _yerelZamanMetni(new Date(simdi.getTime() + 3 * 3600 * 1000));
  $("gmGorevli").value = gorev ? gorev.gorevli : "";
  $("gmGuzergah").value = gorev ? (gorev.guzergah || "") : "";
  $("gmAciklama").value = gorev ? (gorev.aciklama || "") : "";
  $("gorevModalBaslik").textContent = gorev ? "Görevi düzenle" : secenek.kayitId ? "Resmi araç çıkışını işle" : "Resmi araç çıkışı";
  bootstrap.Modal.getOrCreateInstance($("gorevModal")).show();
  setTimeout(() => $("gmGorevli").focus(), 300);
}

document.getElementById("gorevModalForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const $ = id => document.getElementById(id);
  const gorevId = $("gmGorev").value, kayitId = $("gmKayit").value;
  const govde = { gorevli: $("gmGorevli").value, guzergah: $("gmGuzergah").value, aciklama: $("gmAciklama").value, bitis: $("gmBitis").value };
  if (!gorevId) {
    if (kayitId) govde.kayit_id = Number(kayitId);
    else Object.assign(govde, { resmi_arac_id: Number($("gmArac").value), baslangic: $("gmBaslangic").value });
  }
  const btn = e.target.querySelector('button[type="submit"]');
  btn.disabled = true;
  try {
    const g = await apiCagir(gorevId ? `/gorev-emirleri/${gorevId}` : "/gorev-emirleri", {
      method: gorevId ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    bootstrap.Modal.getInstance($("gorevModal"))?.hide();
    toastGoster(`${g.plaka_no} görevi kaydedildi (${g.gorevli})`, "basari");
    klonUyarilariYukle();
    if (typeof kapiResmiYukle === "function" && document.body.classList.contains("kapi-modu")) kapiResmiYukle();
    if (document.getElementById("resmi-sekme")?.classList.contains("active")) {
      resmiAraclariYukle();
      gorevEmirleriniYukle();
    }
  } catch (err) {
    toastGoster("Kaydedilemedi: " + err.message, "hata");
  } finally {
    btn.disabled = false;
  }
});

function _resmiRaporAy() {
  const el = document.getElementById("resmiRaporAy");
  if (!el.value) el.value = _yerelTarihMetni(new Date()).slice(0, 7);
  return el.value;
}

function _sureMetni(dk) {
  return dk ? `${Math.floor(dk / 60)} sa ${dk % 60} dk` : "-";
}

async function resmiRaporYukle() {
  const tablo = document.getElementById("resmiRaporTablo");
  try {
    const r = await apiCagir(`/resmi-araclar/rapor?ay=${_resmiRaporAy()}`);
    const hucre = (n, kotu) => `<td class="text-end${kotu && n ? " text-danger fw-bold" : ""}">${n}</td>`;
    tablo.innerHTML = r.ozet.length ? r.ozet.map(o => `<tr>
        <td><b>${escapeHtml(o.plaka_no)}</b> <span class="small text-muted">${escapeHtml(o.ad)}</span></td>
        ${hucre(o.cikis)}<td class="text-end">${o.gorevli}${o.sonradan ? `<div class="small text-muted" title="Kamera çıkışı gördükten sonra girildi">${o.sonradan} sonradan</div>` : ""}</td>${hucre(o.gorevsiz, true)}${hucre(o.mesai_disi, true)}${hucre(o.gec_donus, true)}
        <td class="text-end text-nowrap">${_sureMetni(o.disarida_dk)}</td></tr>`).join("")
      + `<tr><td colspan="7" class="small text-muted">Mesai ${escapeHtml(r.mesai)} · görev payı ${r.tolerans_dk} dk · tek tek çıkışlar Excel'in "Döküm" sayfasında</td></tr>`
      : '<tr><td colspan="7" class="text-muted small p-3">Resmi araç yok.</td></tr>';
  } catch (err) {
    tablo.innerHTML = `<tr><td colspan="7" class="text-danger small p-3">${escapeHtml(err.message)}</td></tr>`;
  }
}

function resmiRaporIndir() {
  window.open(indirmeUrlOlustur("/resmi-araclar/rapor", new URLSearchParams({ ay: _resmiRaporAy(), bicim: "xlsx" })), "_blank");
}

async function resmiMesaiYukle() {
  if (!rolYeterli("yonetici")) return;
  try {
    const a = await apiCagir("/sistem/ayarlar");
    document.getElementById("rmBas").value = a.resmi_mesai_baslangic || "08:00";
    document.getElementById("rmBit").value = a.resmi_mesai_bitis || "18:00";
    document.getElementById("rmPay").value = a.resmi_gorev_tolerans_dk ?? 30;
    const secili = String(a.resmi_mesai_gunleri ?? "").split(",");
    document.getElementById("rmGunler").innerHTML = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"].map((ad, i) => `
      <div class="form-check form-check-inline m-0"><input class="form-check-input" type="checkbox" id="rmGun${i}" value="${i}" ${secili.includes(String(i)) ? "checked" : ""}>
        <label class="form-check-label small" for="rmGun${i}">${ad}</label></div>`).join("");
  } catch (e) { /* yetki yoksa kart zaten gizli */ }
}

document.getElementById("resmiMesaiForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const ayarlar = await apiCagir("/sistem/ayarlar");
    await apiCagir("/sistem/ayarlar", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...ayarlar,
        resmi_mesai_baslangic: document.getElementById("rmBas").value,
        resmi_mesai_bitis: document.getElementById("rmBit").value,
        resmi_mesai_gunleri: [...document.querySelectorAll("#rmGunler input:checked")].map(x => x.value).join(","),
        resmi_gorev_tolerans_dk: Number(document.getElementById("rmPay").value),
      }),
    });
    toastGoster("Mesai saatleri kaydedildi", "basari");
  } catch (err) {
    toastGoster("Kaydedilemedi: " + err.message, "hata");
  }
});

(function () {
  const dugmeler = document.querySelectorAll('[data-bs-target="#resmi-sekme"]');
  dugmeler.forEach(d => d.addEventListener("shown.bs.tab", () => {
    const simdi = new Date();
    const bas = document.getElementById("geBaslangic"), bit = document.getElementById("geBitis");
    if (!bas.value) bas.value = _yerelZamanMetni(simdi);
    if (!bit.value) bit.value = _yerelZamanMetni(new Date(simdi.getTime() + 4 * 3600 * 1000));
    resmiAraclariYukle();
    gorevEmirleriniYukle();
    resmiRaporYukle();
    resmiMesaiYukle();
  }));
})();

// ---------------------- GECE MUTABAKATI / SESSİZ KAMERA (2026-10-31) ----------------------
async function mutabakatYukle() {
  const tablo = document.getElementById("mutabakatTablo");
  if (!tablo) return;
  let liste;
  try { liste = await apiCagir("/kamera-mutabakati?gun=14"); } catch (e) { tablo.innerHTML = `<tr><td colspan="7" class="text-danger small p-3">${escapeHtml(e.message)}</td></tr>`; return; }
  tablo.innerHTML = liste.length ? liste.map(m => {
    const renk = m.oran === null ? "" : m.oran >= 97 ? "text-success" : m.oran >= 90 ? "text-warning-emphasis" : "text-danger";
    return m.hata ? `<tr><td class="text-nowrap">${escapeHtml(new Date(m.gun).toLocaleDateString("tr-TR"))}</td><td>${escapeHtml(m.kamera)}</td>
        <td colspan="5" class="small text-danger">${escapeHtml(m.hata)}</td></tr>`
      : `<tr><td class="text-nowrap">${escapeHtml(new Date(m.gun).toLocaleDateString("tr-TR"))}</td><td>${escapeHtml(m.kamera)}</td>
        <td class="text-end">${m.kamera_gecis}</td><td class="text-end">${m.pts_yakalanan}</td>
        <td class="text-end fw-bold ${renk}">${m.oran === null ? "—" : "%" + m.oran.toFixed(1)}</td>
        <td class="text-end">${m.eklenen}</td><td class="text-end text-muted">${m.eksik_okuma}</td></tr>`;
  }).join("") : '<tr><td colspan="7" class="text-muted small p-3">Henüz karşılaştırma yok. Her gece kendiliğinden yapılır; "Kameranın kendi plaka okuması" açık kamera gerekir.</td></tr>';
}

async function mutabakatCalistir() {
  try {
    await apiCagir("/kamera-mutabakati/calistir", { method: "POST" });
    toastGoster("Dünün karşılaştırması başladı; kamera başına birkaç saniye-dakika sürer.", "bilgi");
    setTimeout(mutabakatYukle, 15000);
  } catch (e) { toastGoster(e.message, "hata"); }
}

async function mutabakatAyarYukle() {
  if (!rolYeterli("yonetici")) return;
  try {
    const a = await apiCagir("/sistem/ayarlar");
    document.getElementById("mutabakatSaat").value = a.gece_mutabakati_saat || "";
    document.getElementById("sessizKameraDk").value = a.sessiz_kamera_dk ?? 60;
  } catch (e) { /* yetki yok */ }
}

document.getElementById("mutabakatAyarForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const a = await apiCagir("/sistem/ayarlar");
    await apiCagir("/sistem/ayarlar", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      ...a, gece_mutabakati_saat: document.getElementById("mutabakatSaat").value,
      sessiz_kamera_dk: Number(document.getElementById("sessizKameraDk").value || 0) }) });
    toastGoster("Kaydedildi", "basari");
  } catch (err) { toastGoster("Kaydedilemedi: " + err.message, "hata"); }
});

document.querySelector('[data-bs-target="#kamera-sekme"]')?.addEventListener("shown.bs.tab", () => { mutabakatYukle(); mutabakatAyarYukle(); });

// ---------------------- SIK GELEN TANIMSIZ ARAÇLAR (2026-10-31) ----------------------
let _kisiOnerileri = [];

async function kisiOnerileriYukle() {
  const tablo = document.getElementById("kisiOneriTablo");
  if (!tablo || !rolYeterli("operatör")) return;
  try { _kisiOnerileri = await apiCagir("/kisi-onerileri"); } catch (e) { tablo.innerHTML = `<tr><td class="text-danger small p-3">${escapeHtml(e.message)}</td></tr>`; return; }
  tablo.innerHTML = _kisiOnerileri.length ? _kisiOnerileri.map((o, i) => `<tr>
      <td><b class="text-nowrap">${escapeHtml(o.plaka_no)}</b>
        <div class="small text-muted">${o.gun_sayisi} gün · ${o.giris_sayisi} giriş · son ${escapeHtml(tarihFormatla(o.son_gecis))}</div>
        ${o.misafir_adi || o.en_sik_not ? `<div class="small">${escapeHtml([o.misafir_adi, o.en_sik_not].filter(Boolean).join(" · "))}</div>` : ""}</td>
      <td class="text-end text-nowrap"><button class="btn btn-sm btn-primary" onclick="kisiOnerisiTanimla(${i})">Tanımla</button>
        <button class="btn btn-sm btn-outline-secondary" onclick="kisiOnerisiYoksay(${i})" title="Bu aracı önerme">Gösterme</button></td></tr>`).join("")
    : '<tr><td class="text-muted small p-3">Şu an öneri yok.</td></tr>';
  document.getElementById("kisiOneriKart")?.classList.toggle("oneri-yok", !_kisiOnerileri.length);
}

// Ekleme paneli (2026-11-02): Kişiler ve Kara Liste'de form varsayılan kapalı, liste tam genişlikte.
function eklePaneliAc(sekme) {
  const pane = document.querySelector(sekme);
  if (!pane) return;
  pane.classList.remove("ekle-kapali");
  const ilk = pane.querySelector(".ekle-kolon input:not([type=hidden]), .ekle-kolon select");
  pane.querySelector(".ekle-kolon")?.scrollIntoView({ behavior: "smooth", block: "start" });
  setTimeout(() => ilk?.focus(), 300);
}
function eklePaneliKapat(sekme) {
  document.querySelector(sekme)?.classList.add("ekle-kapali");
}

function kisiOnerisiTanimla(i) {
  const o = _kisiOnerileri[i];
  if (!o) return;
  document.getElementById("kisiPlaka").value = o.plaka_no;
  document.getElementById("kisiAdSoyad").value = o.misafir_adi || o.en_sik_not || "";
  const not = document.getElementById("kisiOtomatikNot");
  if (not && !not.value && o.en_sik_not) not.value = o.en_sik_not.slice(0, 100);
  eklePaneliAc("#kisiler-sekme");
  setTimeout(() => document.getElementById("kisiAdSoyad").focus(), 400);
  toastGoster(`${o.plaka_no}: kişi tipini seçip adı kontrol edin, sonra Kaydet.`, "bilgi");
}

async function kisiOnerisiYoksay(i) {
  const o = _kisiOnerileri[i];
  if (!o) return;
  try {
    await apiCagir("/kisi-onerileri/yoksay", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ plaka_no: o.plaka_no }) });
    kisiOnerileriYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

document.querySelector('[data-bs-target="#kisiler-sekme"]')?.addEventListener("shown.bs.tab", kisiOnerileriYukle);

// ---------------------- TELEGRAM SORGU + GÜNLÜK RAPOR (2026-10-31) ----------------------
async function telegramSorguYukle() {
  const el = document.getElementById("telegramSorguAktif");
  if (!el || !rolYeterli("yonetici")) return;
  try { el.checked = !!(await apiCagir("/sistem/ayarlar")).telegram_sorgu_aktif; } catch (e) { /* yetki yok */ }
}

async function telegramSorguKaydet(el) {
  try {
    const a = await apiCagir("/sistem/ayarlar");
    await apiCagir("/sistem/ayarlar", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...a, telegram_sorgu_aktif: el.checked }) });
    toastGoster(el.checked ? "Telegram sorgusu açıldı (yarım dakika içinde devreye girer)" : "Telegram sorgusu kapatıldı", "basari");
  } catch (e) { el.checked = !el.checked; toastGoster(e.message, "hata"); }
}

function gunlukRaporIndir(girdiId) {
  const el = document.getElementById(girdiId);
  if (!el.value) { const d = new Date(); d.setDate(d.getDate() - 1); el.value = _yerelTarihMetni(d); }
  window.open(indirmeUrlOlustur("/raporlar/gunluk.pdf", new URLSearchParams({ gun: el.value })), "_blank");
}

document.querySelector('[data-bs-target="#bildirim-sekme"]')?.addEventListener("shown.bs.tab", telegramSorguYukle);

// ---------------------- SUNUCU KESİNTİSİ (2026-10-30) ----------------------
function _dahuaGecmisVarsayilan() {
  const bit = new Date(), bas = new Date(bit.getTime() - 24 * 3600 * 1000);
  const yaz = d => `${_yerelTarihMetni(d)}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  document.getElementById("dahuaGecmisBas").value = yaz(bas);
  document.getElementById("dahuaGecmisBit").value = yaz(bit);
  document.getElementById("dahuaGecmisSonuc").innerHTML = "";
  document.getElementById("dahuaGecmisAktarBtn").disabled = true;
}

async function dahuaGecmis(aktar) {
  const el = document.getElementById("dahuaGecmisSonuc");
  const govde = { baslangic: document.getElementById("dahuaGecmisBas").value, bitis: document.getElementById("dahuaGecmisBit").value, aktar,
    saat: document.getElementById("dahuaGecmisSaat").value };
  if (aktar && !(await onayAl("Kameranın bu aralıktaki, sistemde olmayan geçişleri gerçek saatleriyle eklenecek. Bariyer açılmaz; kara listedeki araçlar için alarm üretilir.",
    { baslik: "Geçişler aktarılsın mı?", onayMetni: "Aktar", guvenli: true }))) return;
  el.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Kamera sorgulanıyor…';
  try {
    const r = await apiCagir(`/kameralar/${encodeURIComponent(_kameraDahuaId)}/dahua-gecmis`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    const ham = (r.ham || []).map(h => `<div class="text-muted">${escapeHtml(h.yontem)} · HTTP ${h.http ?? "—"}</div><pre class="bg-light p-2 mb-1" style="white-space:pre-wrap">${escapeHtml(h.ornek || "")}</pre>`).join("");
    const liste = (r.onizleme || []).map(o => `<tr class="${o.zaten_var || o.eksik_okuma ? "text-muted" : ""}"><td class="fw-bold">${escapeHtml(o.plaka_no)}</td>
      <td>${escapeHtml(tarihFormatla(o.zaman))}</td><td>${o.eksik_okuma ? '<span class="text-warning-emphasis">eksik okuma, aktarılmaz</span>'
        : o.zaten_var ? "sistemde var" : '<span class="text-success">aktarılacak</span>'}${o.fotograf ? ' · <i class="bi bi-image"></i>' : ""}</td></tr>`).join("");
    const saat = r.saat_yorumu ? `<div class="text-muted">Kamera kayıt saati: ${escapeHtml(r.saat_yorumu)}</div>` : "";
    const eksik = r.eksik_okuma ? ` ${r.eksik_okuma} tanesi plaka biçimine uymayan eksik okuma (aktarılmaz).` : "";
    el.innerHTML = r.basarili ? `
      <div class="alert ${aktar ? "alert-success" : "alert-info"} py-2 mb-2">
        Kamerada <b>${r.bulunan}</b> geçiş bulundu (${escapeHtml(r.yontem || "")}).
        ${aktar ? `<b>${r.aktarilan}</b> geçiş eklendi${r.kara_liste ? `, <b>${r.kara_liste}</b> kara liste alarmı` : ""}; ${r.zaten_vardi} tanesi zaten sistemdeydi.${eksik}`
               : `<b>${r.aktarilan}</b> tanesi sistemde yok ve aktarılabilir; ${r.zaten_vardi} tanesi zaten var.${eksik}`}${saat}</div>
      ${liste ? `<div class="table-responsive" style="max-height:260px"><table class="table table-sm mb-2"><tbody>${liste}</tbody></table></div>` : ""}
      ${ham ? `<details><summary>Kameranın ham yanıtı (teşhis)</summary>${ham}</details>` : ""}`
      : `<div class="alert alert-danger py-2 mb-2">${escapeHtml(r.hata || "Kamera kayıtları alınamadı")}</div>${ham ? `<details open><summary>Kameranın ham yanıtı (teşhis)</summary>${ham}</details>` : ""}`;
    document.getElementById("dahuaGecmisAktarBtn").disabled = aktar || !r.basarili || !r.aktarilan;
    if (aktar) sunucuKesintileriYukle();
  } catch (e) {
    el.innerHTML = `<div class="alert alert-danger py-2">${escapeHtml(e.message)}</div>`;
  }
}

async function sunucuKesintileriYukle() {
  const tablo = document.getElementById("sunucuKesintiTablo");
  if (!tablo) return;
  let liste;
  try { liste = await apiCagir("/sunucu-kesintileri"); } catch (e) { tablo.innerHTML = `<tr><td colspan="5" class="text-danger small p-3">${escapeHtml(e.message)}</td></tr>`; return; }
  const durumlar = { bekliyor: ["Kameralar sorgulanıyor", "secondary"], tamamlandi: ["Tamamlandı", "success"],
    kismi: ["Bazı kameralardan alınamadı", "warning"], kamera_yok: ["Kameradan alınamaz (Dahua okuması kapalı)", "light"] };
  tablo.innerHTML = liste.length ? liste.map(k => {
    const [ad, renk] = durumlar[k.durum] || [k.durum, "secondary"];
    const ayrinti = (k.ayrinti || []).map(a => `${escapeHtml(a.kamera)}: ${a.basarili ? `${a.aktarilan} aktarıldı` : escapeHtml(a.hata || "alınamadı")}`).join("<br>");
    return `<tr><td class="text-nowrap">${escapeHtml(tarihFormatla(k.baslangic))} – ${escapeHtml(tarihFormatla(k.bitis))}</td>
      <td class="text-nowrap">${escapeHtml(k.sure)}</td>
      <td><b>${k.aktarilan}</b>${k.kara_liste ? ` <span class="badge text-bg-danger">${k.kara_liste} kara liste</span>` : ""}${ayrinti ? `<div class="small text-muted">${ayrinti}</div>` : ""}</td>
      <td><span class="badge text-bg-${renk}${renk === "light" ? " border" : ""}">${escapeHtml(ad)}</span></td>
      <td class="text-end">${rolYeterli("yonetici") && k.durum !== "bekliyor" ? `<button class="btn btn-sm btn-outline-primary" onclick="sunucuKesintisiYenidenDene(${Number(k.id)})">Yeniden dene</button>` : ""}</td></tr>`;
  }).join("") : '<tr><td colspan="5" class="text-muted small p-3">Kayıtlı kesinti yok.</td></tr>';
}

async function sunucuKesintisiYenidenDene(id) {
  try {
    await apiCagir(`/sunucu-kesintileri/${id}/yeniden-dene`, { method: "POST" });
    toastGoster("Kameralar yeniden sorgulanıyor; birkaç dakika içinde sonuç burada görünür.", "bilgi");
    sunucuKesintileriYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

document.querySelector('[data-bs-target="#kamera-sekme"]')?.addEventListener("shown.bs.tab", sunucuKesintileriYukle);

// ---------------------- KAPI KUTUSU (2026-10-28) ----------------------
// Okunamayan geçişler (kutunun sensörü araç gördü, kamera plakayı okumadı):
// İçerideki Araçlar sekmesinin ve Kapı Modu ana ekranının üstünde, görevli
// plakayı fotoğraftan yazar ya da "araç değil" der (bkz. main.py "KAPI KUTUSU").
let _okunamayanZamanlayici = null;

async function okunamayanlariYukle() {
  klonUyarilariYukle();
  const alanlar = document.querySelectorAll(".okunamayan-alan:not([data-klon])");
  if (!alanlar.length) return;
  let liste;
  try {
    liste = await apiCagir("/kapi-kutusu/okunamayanlar");
  } catch (e) {
    return; // yardımcı gösterge; sessiz geç
  }
  const islem = rolYeterli("operatör");
  const yonAdi = y => (y === "cikis" ? "Çıkış" : "Giriş");
  const html = liste.length ? `
    <div class="okunamayan-baslik"><i class="bi bi-exclamation-octagon-fill"></i> Okunamayan geçiş: ${liste.length}
      <span class="small fw-normal">Sensör aracı gördü ama kamera plakayı okuyamadı. Fotoğraftan plakayı yazın.</span></div>
    <div class="okunamayan-liste">${liste.map(o => `
      <div class="okunamayan-satir" data-okunamayan-id="${Number(o.id)}">
        ${o.goruntu_yolu ? `<img class="okunamayan-gorsel thumb" data-goruntu-yolu="${escapeHtml(o.goruntu_yolu)}" alt="Geçiş anı">`
          : '<div class="okunamayan-gorsel bos"><i class="bi bi-camera-video-off"></i></div>'}
        <div class="okunamayan-bilgi"><b>${escapeHtml(o.kamera_id)}</b> · ${yonAdi(o.yon)}
          <div class="small text-muted">${escapeHtml(tarihFormatla(o.zaman))}${o.kutu ? " · " + escapeHtml(o.kutu) : ""}</div></div>
        ${islem ? `<form class="okunamayan-form" onsubmit="okunamayanCoz(event, ${Number(o.id)})">
          <input type="text" class="form-control form-control-sm text-uppercase" maxlength="15" placeholder="Plaka" required aria-label="Plaka">
          <button class="btn btn-sm btn-primary" type="submit">Kaydet</button>
          <button class="btn btn-sm btn-outline-secondary" type="button" onclick="okunamayanYokSay(${Number(o.id)})" title="Yaya, bisiklet ya da sensör hatası">Araç değil</button>
        </form>` : ""}
      </div>`).join("")}</div>` : "";
  alanlar.forEach(alan => {
    // Görevli plaka yazarken listeyi yeniden çizip yazdığını silme.
    if (alan.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
    alan.innerHTML = html;
    alan.classList.toggle("d-none", !liste.length);
    korumaliGorselleriYukle(alan);
  });
}

// KLON PLAKA (2026-10-30): Kapı Modunda görevliye açık klon plaka şüpheleri
// (bkz. main.py::_klon_plaka_suphesi). "Kontrol ettim" alarmı okundu yapar.
async function klonUyarilariYukle() {
  if (!document.body.classList.contains("kapi-modu")) return;
  _kapiAlarmAlani("kapiKlonAlani", "klon_plaka", '<i class="bi bi-shield-exclamation"></i> Klon plaka şüphesi',
    "Aynı plaka kısa sürede iki ayrı kapıda okundu. Aracı ve sürücüyü kontrol edin.");
  // SUNUCU KESİNTİSİ (2026-10-30): sunucu kapalı kaldıysa görevli bilsin.
  _kapiAlarmAlani("kapiKesintiAlani", "sunucu_kesintisi", '<i class="bi bi-power"></i> Sunucu kapalı kaldı',
    "Bu sürede geçişler canlı kaydedilemedi; kameranın hafızasından alınabilenler sisteme eklenir. Kimin kapattığını amirinize bildirin.");
  // LED PANEL (2026-12, kullanıcı isteği): panele yazılamıyorsa görevli görsün ve yöneticiye haber versin.
  _kapiAlarmAlani("kapiLedAlani", "led_panel", '<i class="bi bi-hdd-network"></i> LED panel bağlantı hatası',
    "Kapıdaki LED panelde araç bilgisi görünmüyor. Sistem yöneticisine hemen haber verin; gelen araçları bu ekrandan kontrol edin.");
  _kapiAlarmAlani("kapiSessizAlani", "sessiz_kamera", '<i class="bi bi-camera-video-off"></i> Kamera plaka okumuyor',
    "Görüntü geliyor ama kamera bir süredir plaka okumuyor. Geçen araçları elle kontrol edin ve teknik birime haber verin.");
  // RESMİ ARAÇ (2026-10-30): görev emirsiz çıkış, mesai dışı hareket, geç dönüş.
  if (_resmiModulAcik) {
    _kapiAlarmAlani("kapiResmiAlani", "resmi_arac", '<i class="bi bi-briefcase-fill"></i> Resmi araç uyarısı',
      "Görev emri olmadan ya da mesai dışında hareket eden resmi araç. Sürücüden görev belgesini isteyin.",
      a => a.kayit_id && a.mesaj.startsWith("GÖREVSİZ ÇIKIŞ")
        ? `<button type="button" class="btn btn-sm btn-primary" data-kayit="${Number(a.kayit_id)}" data-plaka="${escapeHtml(a.plaka_no)}"
             data-zaman="${escapeHtml(a.tarih_saat)}" onclick="gorevModalAc({ kayitId: Number(this.dataset.kayit), plaka: this.dataset.plaka, cikis: this.dataset.zaman })">Görev bilgisi gir</button>` : "")
      .then(_gorevsizCikisPenceresiAc);
  }
}

async function _kapiAlarmAlani(alanId, tip, baslik, aciklama, ekDugme = () => "") {
  const alan = document.getElementById(alanId);
  if (!alan) return;
  let liste;
  try {
    liste = await apiCagir(`/alarmlar?sadece_acik=true&alarm_tipi=${tip}&limit=10`);
  } catch (e) {
    return;
  }
  // Sesli uyarı (2026-10-31): ilk yüklemeden SONRA gelen yeni alarm için Kapı Modu'nda ses.
  const gorulen = _kapiAlarmAlani.gorulen || (_kapiAlarmAlani.gorulen = {});
  const yeni = gorulen[tip] && liste.some(a => !gorulen[tip].has(a.id));
  gorulen[tip] = new Set([...(gorulen[tip] || []), ...liste.map(a => a.id)]);
  if (yeni && typeof kapiUyariVer === "function") kapiUyariVer();
  const islem = rolYeterli("operatör");
  alan.classList.toggle("d-none", !liste.length);
  alan.innerHTML = liste.length ? `
    <div class="okunamayan-baslik">${baslik}: ${liste.length}
      <span class="small fw-normal">${escapeHtml(aciklama)}</span></div>
    <div class="okunamayan-liste">${liste.map(a => `
      <div class="okunamayan-satir">
        <div class="okunamayan-bilgi">${a.plaka_no && a.plaka_no !== "-" ? `<b>${escapeHtml(a.plaka_no)}</b>` : ""}
          <div class="small">${escapeHtml(a.mesaj)}</div></div>
        <div class="d-flex gap-2">${ekDugme(a)}
        ${islem ? `<button type="button" class="btn btn-sm btn-outline-danger" onclick="klonKontrolEdildi(${Number(a.id)})">Kontrol ettim</button>` : ""}</div>
      </div>`).join("")}</div>` : "";
  return liste;
}

// Görev emri olmadan çıkan resmi araç (2026-10-30, kullanıcı isteği): Kapı
// Modu'nda görev penceresi kendiliğinden açılır. Her çıkış için bir kez
// (Vazgeç denirse tekrar açılmaz, uyarıdaki düğme kalır); yalnız son 10 dakikanın
// çıkışları ve başka bir pencere açık değilken.
const _GOREVSIZ_ACILANLAR_ANAHTAR = "pts_gorevsiz_acilan";
function _gorevsizAcilanlar() {
  try { return new Set(JSON.parse(sessionStorage.getItem(_GOREVSIZ_ACILANLAR_ANAHTAR) || "[]")); } catch (e) { return new Set(); }
}

function _gorevsizCikisPenceresiAc(liste) {
  if (!Array.isArray(liste) || !rolYeterli("güvenlik") || document.querySelector(".modal.show")) return;
  const acilanlar = _gorevsizAcilanlar();
  const sinir = Date.now() - 10 * 60 * 1000;
  const a = liste.find(x => x.kayit_id && x.mesaj.startsWith("GÖREVSİZ ÇIKIŞ") && !acilanlar.has(x.id)
    && new Date(x.tarih_saat).getTime() >= sinir);
  if (!a) return;
  acilanlar.add(a.id);
  try { sessionStorage.setItem(_GOREVSIZ_ACILANLAR_ANAHTAR, JSON.stringify([...acilanlar].slice(-200))); } catch (e) { /* yoksay */ }
  gorevModalAc({ kayitId: a.kayit_id, plaka: a.plaka_no, cikis: a.tarih_saat });
}

async function klonKontrolEdildi(id) {
  try {
    await apiCagir(`/alarmlar/${id}/okundu`, { method: "PATCH" });
    klonUyarilariYukle();
  } catch (err) { toastGoster(err.message, "hata"); }
}

async function okunamayanCoz(e, id) {
  e.preventDefault();
  const girdi = e.target.querySelector("input");
  const btn = e.target.querySelector('button[type="submit"]');
  btn.disabled = true;
  try {
    const r = await apiCagir(`/kapi-kutusu/okunamayanlar/${id}/coz`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ plaka_no: girdi.value }),
    });
    toastGoster(`Geçiş kaydedildi (${girdi.value.toLocaleUpperCase("tr-TR")})`, r.yetki_durumu === "kara_liste" ? "hata" : "basari");
    girdi.blur();
    await okunamayanlariYukle();
    if (typeof _icerideListeleriniYenile === "function") _icerideListeleriniYenile();
  } catch (err) {
    toastGoster(err.message, "hata");
    btn.disabled = false;
  }
}

async function okunamayanYokSay(id) {
  try {
    await apiCagir(`/kapi-kutusu/okunamayanlar/${id}/yok-say`, { method: "POST" });
    okunamayanlariYukle();
  } catch (err) { toastGoster(err.message, "hata"); }
}

// Kutu yönetimi (yönetici, Bariyer sekmesi)
let _kapiKutulari = [];

function _kutuBariyerAdresi(k) {
  return `http://${k.son_ip || "<kutu-ip>"}/ac?anahtar=${k.anahtar}`;
}

async function kapiKutulariniYukle() {
  const tbody = document.getElementById("kapiKutusuTablo");
  if (!tbody || !rolYeterli("yonetici")) return;
  try {
    _kapiKutulari = await apiCagir("/kapi-kutulari");
  } catch (e) {
    _yuklemeHatasi("Kapı kutuları", e);
    return;
  }
  tbody.innerHTML = _kapiKutulari.length ? _kapiKutulari.map(k => {
    const durum = !k.aktif ? '<span class="badge bg-secondary">Pasif</span>'
      : k.cevrimici ? '<span class="badge bg-success">Çevrimiçi</span>'
      : `<span class="badge bg-danger">Çevrimdışı</span>`;
    const girisler = k.girisler.length ? k.girisler.map(g =>
      `<div class="small">${Number(g.giris)} → ${escapeHtml(g.kamera)} (${g.yon === "cikis" ? "çıkış" : "giriş"})</div>`).join("")
      : '<span class="small text-muted">Eşleme yok</span>';
    return `<tr>
      <td class="fw-semibold">${escapeHtml(k.ad)}</td>
      <td>${durum}<div class="small text-muted">${k.son_gorulme ? escapeHtml(tarihFormatla(k.son_gorulme)) : "hiç bağlanmadı"}${k.son_ip ? " · " + escapeHtml(k.son_ip) : ""}${k.surum ? " · v" + escapeHtml(k.surum) : ""}</div></td>
      <td>${girisler}</td>
      <td class="text-end text-nowrap"><button type="button" class="btn btn-sm btn-outline-primary" onclick="kapiKutusuDuzenleAc(${Number(k.id)})"><i class="bi bi-pencil"></i> Düzenle</button></td>
    </tr>`;
  }).join("") : '<tr><td colspan="4" class="text-muted text-center py-3">Henüz kutu yok</td></tr>';
}

async function kapiKutusuDuzenleAc(id) {
  const k = id ? _kapiKutulari.find(x => x.id === id) : null;
  document.getElementById("kkId").value = k ? k.id : "";
  document.getElementById("kkBaslik").textContent = k ? k.ad : "Yeni kapı kutusu";
  document.getElementById("kkAd").value = k ? k.ad : "";
  document.getElementById("kkAktif").checked = k ? k.aktif : true;
  document.getElementById("kkSonuc").textContent = "";
  const kameralar = (await _kameraListesiniGetir()).map(c => c.ad || c.id);
  const esleme = {};
  (k ? k.girisler : []).forEach(g => { esleme[g.giris] = g; });
  document.getElementById("kkGirisler").innerHTML = [1, 2, 3, 4, 5, 6, 7, 8].map(n => {
    const g = esleme[n];
    const secenek = ['<option value="">— kullanılmıyor —</option>',
      ...[...new Set([...kameralar, ...(g ? [g.kamera] : [])])].map(ad =>
        `<option value="${escapeHtml(ad)}"${g && g.kamera === ad ? " selected" : ""}>${escapeHtml(ad)}</option>`)].join("");
    return `<div class="row g-2 align-items-center mb-1">
      <div class="col-2 small fw-semibold">Giriş ${n}</div>
      <div class="col-6"><select class="form-select form-select-sm" data-kk-kamera="${n}" aria-label="Giriş ${n} kamerası">${secenek}</select></div>
      <div class="col-4"><select class="form-select form-select-sm" data-kk-yon="${n}" aria-label="Giriş ${n} yönü">
        <option value="giris"${g && g.yon === "giris" ? " selected" : ""}>Giriş şeridi</option>
        <option value="cikis"${g && g.yon === "cikis" ? " selected" : ""}>Çıkış şeridi</option></select></div>
    </div>`;
  }).join("");
  _kapiKutusuAnahtariGoster(k);
  bootstrap.Modal.getOrCreateInstance(document.getElementById("kapiKutusuModal")).show();
}

function _kapiKutusuAnahtariGoster(k) {
  const alan = document.getElementById("kkAnahtarAlani");
  alan.classList.toggle("d-none", !k);
  if (!k) return;
  alan.innerHTML = `<div class="fw-semibold mb-1">Kutunun web sayfasına (http://${escapeHtml(k.son_ip || "<kutu-ip>")}/) yazılacaklar</div>
    <div>PTS adresi: <code>${escapeHtml(location.origin)}</code></div>
    <div>Kutu anahtarı: <code>${escapeHtml(k.anahtar)}</code></div>
    <div class="mt-2 fw-semibold">Bariyer adresi <span class="fw-normal text-muted">(Bariyer ekle → HTTP modu → URL)</span></div>
    <div><code>${escapeHtml(_kutuBariyerAdresi(k))}</code></div>
    <button type="button" class="btn btn-sm btn-outline-danger mt-2" onclick="kapiKutusuAnahtarYenile(${Number(k.id)})">Anahtarı yenile</button>
    <span class="text-muted ms-1">(yalnız anahtar başkasının eline geçtiyse; sonra kutuya ve bariyer adresine yeni anahtar yazılmalı)</span>`;
}

async function kapiKutusuKaydet() {
  const id = document.getElementById("kkId").value;
  const girisler = [];
  document.querySelectorAll("[data-kk-kamera]").forEach(sec => {
    if (!sec.value) return;
    const n = Number(sec.dataset.kkKamera);
    girisler.push({ giris: n, kamera: sec.value, yon: document.querySelector(`[data-kk-yon="${n}"]`).value });
  });
  const govde = { ad: document.getElementById("kkAd").value, aktif: document.getElementById("kkAktif").checked, girisler };
  const sonuc = document.getElementById("kkSonuc");
  try {
    const k = await apiCagir(id ? `/kapi-kutulari/${id}` : "/kapi-kutulari", {
      method: id ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    await kapiKutulariniYukle();
    document.getElementById("kkId").value = k.id;
    document.getElementById("kkBaslik").textContent = k.ad;
    _kapiKutusuAnahtariGoster(k);
    sonuc.className = "small mt-2 text-success";
    sonuc.textContent = id ? "Kaydedildi." : "Kutu eklendi. Aşağıdaki bilgileri kutunun sayfasına yazın.";
  } catch (err) {
    sonuc.className = "small mt-2 text-danger";
    sonuc.textContent = err.message;
  }
}

async function kapiKutusuAnahtarYenile(id) {
  if (!(await onayAl("Yeni anahtar üretilsin mi? Eski anahtarla çalışan kutu ve bariyer adresi yeni anahtar yazılana kadar çalışmaz."))) return;
  try {
    const k = await apiCagir(`/kapi-kutulari/${id}/anahtar-yenile`, { method: "POST" });
    await kapiKutulariniYukle();
    _kapiKutusuAnahtariGoster(k);
  } catch (err) { toastGoster(err.message, "hata"); }
}

(function () {
  const dugme = document.querySelector('[data-bs-target="#bariyer-sekme"]');
  dugme?.addEventListener("shown.bs.tab", kapiKutulariniYukle);
})();

// ---------------------- KAÇIRILAN GEÇİŞLER (2026-10-26) ----------------------
// Kontrol Merkezi kartı: nizamiye bazında kameraların kaçırdığı giriş/çıkışlar
// (bkz. main.py::kacirilan_gecisler).
function _kacirilanOran(sayi, oran) {
  if (!sayi) return '<span class="text-muted">0</span>';
  return `<b>${sayi}</b>${oran !== null && oran !== undefined ? ` <span class="text-muted">(%${oran})</span>` : ""}`;
}

function _kacirilanDegerlendirme(k) {
  const enKotu = Math.max(k.cikis_kacirma_orani || 0, k.giris_kacirma_orani || 0);
  const hangi = (k.cikis_kacirma_orani || 0) >= (k.giris_kacirma_orani || 0)
    ? `çıkış kamerası${k.cikis_kameralari.length ? ` (${k.cikis_kameralari.join(", ")})` : ""}`
    : `giriş kamerası${k.giris_kameralari.length ? ` (${k.giris_kameralari.join(", ")})` : ""}`;
  if (enKotu >= 10) return `<span class="badge bg-danger">Kontrol edin</span> <span class="small">${escapeHtml(hangi)}</span>`;
  if (enKotu >= 3) return `<span class="badge bg-warning text-dark">İzleyin</span> <span class="small">${escapeHtml(hangi)}</span>`;
  return '<span class="badge bg-success">İyi</span>';
}

async function kacirilanGecisleriYukle() {
  const tbody = document.getElementById("kacirilanTablo");
  if (!tbody) return;
  const gun = document.getElementById("kacirilanGun").value;
  let v;
  try {
    v = await apiCagir(`/analiz/kacirilan-gecisler?gun=${gun}`);
  } catch (e) {
    _yuklemeHatasi("Kaçırılan geçişler", e);
    return;
  }
  document.getElementById("kacirilanOzet").textContent =
    `${v.toplam_kacirilan_cikis} kaçırılan çıkış · ${v.toplam_kacirilan_giris} kaçırılan giriş`;
  tbody.innerHTML = v.kapilar.length ? v.kapilar.map(k => `<tr>
      <td class="fw-semibold">${escapeHtml(k.kapi)}</td>
      <td class="text-end">${k.giris}</td><td class="text-end">${k.cikis}</td>
      <td class="text-end">${_kacirilanOran(k.kacirilan_cikis, k.cikis_kacirma_orani)}${k.elle_cikarilan ? `<div class="small text-muted">${k.elle_cikarilan} elle çıkarıldı</div>` : ""}</td>
      <td class="text-end">${_kacirilanOran(k.kacirilan_giris, k.giris_kacirma_orani)}</td>
      <td>${_kacirilanDegerlendirme(k)}</td></tr>`).join("")
    : '<tr><td colspan="6" class="text-muted text-center py-3">Bu aralıkta geçiş yok</td></tr>';
  document.getElementById("kacirilanOrnekSayi").textContent = v.ornekler.length;
  document.getElementById("kacirilanOrnekler").innerHTML = v.ornekler.map(o => `<tr role="button" onclick="olayDetayAc(${Number(o.kayit_id)})">
      <td class="fw-bold text-nowrap">${escapeHtml(o.plaka_no)}</td>
      <td>${o.tur === "cikis" ? '<span class="badge bg-danger-subtle text-danger-emphasis">Çıkış kaçtı</span>' : '<span class="badge bg-primary-subtle text-primary-emphasis">Giriş kaçtı</span>'}${o.elle ? ' <span class="badge bg-light text-dark border">elle çıkarıldı</span>' : ""}</td>
      <td class="text-nowrap">${escapeHtml(o.kamera_id)}</td>
      <td class="text-nowrap">${escapeHtml(tarihFormatla(o.ilk_zaman))}${o.sonraki_zaman ? ` → ${escapeHtml(tarihFormatla(o.sonraki_zaman))}` : ""}</td></tr>`).join("")
    || '<tr><td class="text-muted">Yok</td></tr>';
}

(function () {
  const dugme = document.querySelector('[data-bs-target="#kontrol-sekme"]');
  dugme?.addEventListener("shown.bs.tab", kacirilanGecisleriYukle);
})();

// ---------------------- VARDİYA ÇİZELGESİ (2026-10-12) ----------------------
// Lojman A/B/C/D vardiyaları Bölge Müdürlüğü çizelgesinden (bkz.
// backend/vardiya_cizelgesi.py). Üst çubuktaki rozet şu an nöbette olan
// vardiyayı gösterir (dakikada bir); yönetici Sistem sekmesinden ay listesini
// girer ve çizelgeye göre etiketlenecek kameraları seçer.
let _cizelgeRozetZamanlayici = null;

async function cizelgeRozetGuncelle() {
  const rozet = document.getElementById("cizelgeVardiyaRozet");
  try {
    const v = await apiCagir("/vardiya-cizelgesi/simdi");
    if (!v.simdi || !v.kameralar.length) { rozet.classList.add("d-none"); return; }
    rozet.textContent = `Lojman: ${v.simdi.vardiya_adi} vardiyası (${v.simdi.dilim})`;
    rozet.classList.remove("d-none");
  } catch (e) {
    rozet.classList.add("d-none");
  }
}

function _cizelgeBaslat() {
  cizelgeRozetGuncelle();
  clearInterval(_cizelgeRozetZamanlayici);
  _cizelgeRozetZamanlayici = setInterval(cizelgeRozetGuncelle, 60000);
  const ay = document.getElementById("cizelgeAy");
  if (ay && !ay.value) {
    const b = new Date();
    ay.value = `${b.getFullYear()}-${String(b.getMonth() + 1).padStart(2, "0")}`;
  }
  if (mevcutRol === "yonetici") cizelgeYukle();
}

async function cizelgeYukle() {
  const [yil, ay] = (document.getElementById("cizelgeAy").value || "").split("-").map(Number);
  if (!yil || !ay) return;
  let v, kameralar = [], ayarlar = {};
  try {
    [v, kameralar, ayarlar] = await Promise.all([
      apiCagir(`/vardiya-cizelgesi?yil=${yil}&ay=${ay}`),
      apiCagir("/kameralar").catch(() => []),
      apiCagir("/sistem/ayarlar").catch(() => ({})),
    ]);
  } catch (e) {
    _yuklemeHatasi("Vardiya çizelgesi", e);
    return;
  }
  document.getElementById("cizelgeSimdi").textContent = v.simdi
    ? `Şu an: ${v.simdi.vardiya_adi} vardiyası (${v.simdi.dilim})` : "";
  const bugun = new Date().toISOString().slice(0, 10);
  const gunNo = g => Number(g.gun.slice(8, 10));
  const hucre = (g, alan) => {
    const harf = escapeHtml(g[alan] || "-");
    const stil = g.kaynak === "otomatik" ? ' class="text-muted fst-italic"' : "";
    return `<td${stil}${g.gun === bugun ? ' style="outline: 2px solid #0d6efd"' : ""}>${harf}</td>`;
  };
  const satir = (etiket, alan) => `<tr><th class="text-nowrap text-start">${etiket}</th>${v.gunler.map(g => hucre(g, alan)).join("")}</tr>`;
  document.getElementById("cizelgeTablo").innerHTML =
    `<tr><th></th>${v.gunler.map(g => `<th>${gunNo(g)}</th>`).join("")}</tr>` +
    satir("07:00-15:00", "sabah") + satir("15:00-23:00", "aksam") + satir("23:00-07:00", "gece") + satir("Hafta tatili", "tatil");
  document.getElementById("cizelgeSabah").value = v.gunler.map(g => g.sabah || "").join("");
  document.getElementById("cizelgeAksam").value = v.gunler.map(g => g.aksam || "").join("");
  document.getElementById("cizelgeGece").value = v.gunler.map(g => g.gece || "").join("");
  const secili = new Set(v.kameralar);
  const ayarli = Array.isArray(ayarlar.vardiya_cizelgesi_kameralar);
  document.getElementById("cizelgeKameralar").innerHTML = kameralar.length ? kameralar.map(k => `
    <div class="form-check form-check-inline">
      <input class="form-check-input" type="checkbox" value="${escapeHtml(k.id)}" id="cizelgeKam_${escapeHtml(k.id)}" ${secili.has(k.ad) ? "checked" : ""}>
      <label class="form-check-label" for="cizelgeKam_${escapeHtml(k.id)}">${escapeHtml(k.ad)}</label>
    </div>`).join("") + (ayarli ? "" : '<div class="text-muted">Henüz seçilmedi: adında "Lojman" geçen kameralar kullanılıyor.</div>')
    : '<span class="text-muted">Tanımlı kamera yok.</span>';
}

async function cizelgeKaydet() {
  const [yil, ay] = document.getElementById("cizelgeAy").value.split("-").map(Number);
  const govde = {
    sabah: document.getElementById("cizelgeSabah").value,
    aksam: document.getElementById("cizelgeAksam").value,
    gece: document.getElementById("cizelgeGece").value,
  };
  try {
    await apiCagir(`/vardiya-cizelgesi/${yil}/${ay}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde) });
    toastGoster("Vardiya çizelgesi kaydedildi", "basari");
    cizelgeYukle();
    cizelgeRozetGuncelle();
  } catch (e) {
    toastGoster("Çizelge kaydedilemedi: " + e.message, "hata");
  }
}

async function cizelgeKameralariKaydet() {
  const idler = [...document.querySelectorAll("#cizelgeKameralar input:checked")].map(i => i.value);
  try {
    await apiCagir("/sistem/ayarlar", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ vardiya_cizelgesi_kameralar: idler }) });
    toastGoster("Çizelge kameraları kaydedildi", "basari");
    cizelgeYukle();
    cizelgeRozetGuncelle();
  } catch (e) {
    toastGoster("Kameralar kaydedilemedi: " + e.message, "hata");
  }
}

function filtreParametreleri() {
  const params = new URLSearchParams();
  const plaka = document.getElementById("filtrePlaka").value.trim();
  const baslangic = _tarihSaatDegeriOlustur("filtreBaslangic", "filtreBaslangicSaat");
  const bitis = _tarihSaatDegeriOlustur("filtreBitis", "filtreBitisSaat");
  const durum = document.getElementById("filtreDurum").value;
  // "Vardiya Grupları" (2026-09-21) -- bkz. main.py::kayitlari_listele. Bu
  // filtre `disaAktar`'da da (Excel/PDF, AYNI `filtreParametreleri` çağrısı)
  // otomatik olarak kullanılır.
  const vardiyaAdi = document.getElementById("filtreVardiyaAdi")?.value || "";
  if (plaka) params.set("plaka", plaka);
  if (baslangic) params.set("baslangic", baslangic);
  if (bitis) params.set("bitis", bitis);
  if (durum) params.set("yetki_durumu", durum);
  if (vardiyaAdi) params.set("vardiya_adi", vardiyaAdi);
  // "Doğrulama" filtresi (2026-09-25) -- rapora (disaAktar) da uygulanır.
  const dogrulama = document.getElementById("filtreDogrulama")?.value || "";
  if (dogrulama) params.set("dogrulama", dogrulama);
  // "Nizamiye" (Lojman / Nizamiye) seçimi (2026-10-14) -- PDF/Excel'e de uygulanır.
  const nizamiye = document.getElementById("filtreNizamiye")?.value || "";
  if (nizamiye) params.set("nizamiye", nizamiye);
  params.set("limit", _kayitlarLimit);
  params.set("offset", _kayitlarSayfa * _kayitlarLimit);
  return params;
}

// "Nizamiye" seçiminin seçenekleri kameralardan gelir (Lojman, Nizamiye ...).
async function nizamiyeSecenekleriniYukle() {
  const sec = document.getElementById("filtreNizamiye");
  if (!sec) return;
  try {
    const liste = await apiCagir("/kayitlar/nizamiyeler");
    const secili = sec.value;
    sec.innerHTML = '<option value="">Tümü</option>' + liste.map(n =>
      `<option value="${escapeHtml(n.deger)}">${escapeHtml(n.ad)}</option>`).join("");
    if (liste.some(n => n.deger === secili)) sec.value = secili;
  } catch (e) {
    _yuklemeHatasi("Nizamiye listesi", e);
  }
}

async function kayitlariYukle(sifirla = true) {
  if (sifirla) _kayitlarSayfa = 0;
  const istekNo = ++_kayitlarIstekNo;
  const sayfa = _kayitlarSayfa; // bu isteğin ait olduğu sayfa -- await sonrası tekrar okunmaz
  const params = filtreParametreleri();
  // NOT (2026-09-21): sayfa-bilgisi çağrısı, /kayitlar ile AYNI filtre
  // parametrelerini (özellikle yeni saat-birleştirmeli baslangic/bitis'i)
  // kullanmalı -- önceden bu iki çağrı filtre alanlarını BİRBİRİNDEN
  // BAĞIMSIZ, ayrı ayrı okuyordu (bkz. eski kod); bu "tek gerçek kaynak"
  // ihlali, saat filtresi eklenirken biri güncellenip diğeri unutulursa
  // tablo ile toplam sayaç/sayfalama arasında SESSİZCE tutarsızlık
  // doğurabilirdi. Artık `params`'tan limit/offset çıkarılıp AYNEN yeniden
  // kullanılıyor.
  const sayfaBilgisiParams = new URLSearchParams(params);
  sayfaBilgisiParams.delete("offset");
  try {
    const [kayitlar, sayfaBilgisi] = await Promise.all([
      apiCagir(`/kayitlar?${params.toString()}`),
      apiCagir(`/kayitlar/sayfa-bilgisi?${sayfaBilgisiParams.toString()}`),
    ]);
    // Araya (bu istek başladıktan SONRA) başka bir kayitlariYukle çağrısı
    // girdiyse (ör. kullanıcı hızlıca "Sonraki"ye tekrar bastı, bir SSE
    // olayı arka planda yeniden yükleme tetikledi, ya da bir kayıt
    // düzenleme kaydetme akışı da yeniden yüklüyorsa) -- bu artık BAYAT bir
    // yanıt: DOM'a hiç dokunma, en son (daha yeni) çağrının kendi yanıtı
    // ekranı zaten güncelleyecek/güncelledi (bkz. sonGecislerYukle'deki
    // AYNI desen).
    if (istekNo !== _kayitlarIstekNo) return;

    _kayitCacheBirlestir(kayitlar);
    const el = document.getElementById("kayitlarSayac");
    if (el) el.textContent = `${sayfaBilgisi.toplam} kayıt · Sayfa ${sayfa + 1}/${sayfaBilgisi.sayfa_sayisi}`;
    const tbody = document.getElementById("kayitlarTablo");
    // Sade tablo (2026-11-02): kayıt no, yinelenen kişi/tip rozeti çıkarıldı; zaman tek hücrede;
    // sayfadaki hiçbir satırda değeri olmayan Sürücü/Vardiya sütunları gizlenir; satıra
    // tıklayınca ayrıntı açılır.
    const tablo = document.getElementById("kayitTablosu");
    tablo?.classList.toggle("kt-surucu-yok", !kayitlar.some(k => k.surucu_adi));
    tablo?.classList.toggle("kt-vardiya-yok", !kayitlar.some(k => k.vardiya_adi));
    const yonetici = rolYeterli("yonetici"), operator = rolYeterli("operatör");
    tbody.innerHTML = kayitlar.map(k => {
      const z = new Date(k.tarih_saat);
      const saat = z.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });
      const gun = z.toLocaleDateString("tr-TR", { day: "2-digit", month: "2-digit", year: "numeric" });
      const yon = k.yon === "giris"
        ? '<span class="kt-yon giris"><i class="bi bi-box-arrow-in-right"></i> Giriş</span>'
        : '<span class="kt-yon cikis"><i class="bi bi-box-arrow-right"></i> Çıkış</span>';
      return `
      <tr class="kt-satir" data-kayit-id="${k.id}" tabindex="0">
        <td class="kt-gorsel">${k.goruntu_yolu ? `<img class="thumb" data-goruntu-yolu="${escapeHtml(k.goruntu_yolu)}" role="button" tabindex="0" alt="Geçiş görseli, büyütmek için tıklayın veya Enter'a basın">` : '<span class="kt-gorsel-yok"><i class="bi bi-image"></i></span>'}</td>
        <td><button class="plate-link kt-plaka" data-plaka-analiz="${escapeHtml(k.plaka_no)}" title="Bu plakanın tüm geçişleri">${escapeHtml(k.plaka_no)}</button></td>
        <td class="kt-zaman"><b>${saat}</b><span>${gun}</span></td>
        <td class="kt-nokta"><span>${escapeHtml(k.kamera_id || "-")}</span>${yon}</td>
        <td class="kt-kisi">${kayitIsimGoster(k)}${k.arac_renk ? `<span class="kt-renk">${escapeHtml(k.arac_renk)}</span>` : ""}</td>
        <td>${durumRozeti(k.yetki_durumu, k.kisi_tip_anlik, k.kisi_departman)}</td>
        <td class="kt-surucu small">${k.surucu_adi ? escapeHtml(k.surucu_adi) : '<span class="text-muted">-</span>'}</td>
        <td class="kt-vardiya">${k.vardiya_adi ? `<span class="badge bg-info text-dark">${escapeHtml(k.vardiya_adi)}</span>` : '<span class="text-muted small">-</span>'}</td>
        ${yonetici ? `<td>${dogrulamaRozeti(k.dogrulama_kare_sayisi, k.farkli_okuma_sayisi, k.kamera_okumasi, k.sonradan_aktarildi)}</td>` : ""}
        <td class="kt-islem">
          ${operator ? `<button class="btn-ikon" onclick="kayitDuzenleAc(${k.id})" title="Kaydı düzenle" aria-label="Kaydı düzenle"><i class="bi bi-pencil"></i></button>` : ""}
          <button class="btn-ikon" onclick="kayitPdfIndir(${k.id})" title="PDF indir" aria-label="PDF indir"><i class="bi bi-file-earmark-pdf"></i></button>
          ${yonetici ? `<button class="btn-ikon tehlike" onclick="kayitSil(${k.id})" title="Kaydı sil" aria-label="Kaydı sil"><i class="bi bi-trash"></i></button>` : ""}
        </td>
      </tr>`;
    }).join("") || `<tr><td colspan="10" class="text-center text-muted py-5"><i class="bi bi-search d-block fs-3 mb-2"></i>Bu süzgeçlere uyan kayıt yok</td></tr>`;
    korumaliGorselleriYukle(tbody);

    // Sayfalama kontrolleri
    const sayfaEl = document.getElementById("sayfalama");
    if (sayfaEl) {
      const onceki = sayfa > 0;
      const sonraki = sayfa < sayfaBilgisi.sayfa_sayisi - 1;
      sayfaEl.innerHTML = `
        <div class="d-flex gap-2">
          <button class="btn btn-sm btn-outline-secondary" ${!onceki ? "disabled" : ""} onclick="sayfaDegistir(-1)"><i class="bi bi-chevron-left"></i> Önceki</button>
          <button class="btn btn-sm btn-outline-secondary" ${!sonraki ? "disabled" : ""} onclick="sayfaDegistir(1)">Sonraki <i class="bi bi-chevron-right"></i></button>
        </div>
        <span class="small text-muted">${sayfa * _kayitlarLimit + 1}–${Math.min((sayfa + 1) * _kayitlarLimit, sayfaBilgisi.toplam)} / ${sayfaBilgisi.toplam}</span>`;
    }
  } catch (e) {
    if (istekNo !== _kayitlarIstekNo) return; // bayat bir isteğin hatası -- yok say
    console.error("Kayıtlar yüklenemedi:", e);
    toastGoster("Kayıtlar yüklenemedi: " + e.message, "hata");
  }
}

// Kayıt arama yardımcıları (2026-11-02)
function _tarihGirdisi(d) {
  const p = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}
function kayitDonemSec(donem) {
  const bugun = new Date();
  let bas = null, bit = null;
  if (donem === "bugun") { bas = bit = bugun; }
  else if (donem === "dun") { bas = bit = new Date(bugun.getFullYear(), bugun.getMonth(), bugun.getDate() - 1); }
  else if (donem === "7" || donem === "30") { bas = new Date(bugun.getFullYear(), bugun.getMonth(), bugun.getDate() - Number(donem) + 1); bit = bugun; }
  document.getElementById("filtreBaslangic").value = bas ? _tarihGirdisi(bas) : "";
  document.getElementById("filtreBitis").value = bit ? _tarihGirdisi(bit) : "";
  document.getElementById("filtreBaslangicSaat").value = "";
  document.getElementById("filtreBitisSaat").value = "";
  kayitSuzgecDurumuGuncelle();
  kayitlariYukle();
}
function kayitSuzgecDurumuGuncelle() {
  const bas = document.getElementById("filtreBaslangic")?.value, bit = document.getElementById("filtreBitis")?.value;
  const saatsiz = !document.getElementById("filtreBaslangicSaat")?.value && !document.getElementById("filtreBitisSaat")?.value;
  const bugun = new Date(), g = n => _tarihGirdisi(new Date(bugun.getFullYear(), bugun.getMonth(), bugun.getDate() - n));
  const donemler = { bugun: [g(0), g(0)], dun: [g(1), g(1)], 7: [g(6), g(0)], 30: [g(29), g(0)] };
  let secili = null;
  for (const [ad, [b, t]] of Object.entries(donemler)) if (saatsiz && bas === b && bit === t) secili = ad;
  document.querySelectorAll(".ka-donem [data-donem]").forEach(d => d.classList.toggle("active", d.dataset.donem === secili));
  // Süzgeçler'deki dolu alan sayısı (dönem düğmesiyle seçilen tarih sayılmaz)
  const alanlar = ["filtreDurum", "filtreVardiyaAdi", "filtreNizamiye", "filtreDogrulama", "filtreBaslangicSaat", "filtreBitisSaat"];
  let sayi = alanlar.filter(id => document.getElementById(id)?.value).length;
  if (!secili && (bas || bit)) sayi += 1;
  const rozet = document.getElementById("kaSuzgecSayi");
  if (rozet) { rozet.textContent = sayi; rozet.classList.toggle("d-none", !sayi); }
}
function kayitSuzgecleriniTemizle() {
  ["filtreBaslangic", "filtreBaslangicSaat", "filtreBitis", "filtreBitisSaat", "filtreDurum", "filtreVardiyaAdi", "filtreNizamiye", "filtreDogrulama"]
    .forEach(id => { const el = document.getElementById(id); if (el) el.value = ""; });
  kayitSuzgecDurumuGuncelle();
  kayitlariYukle();
}
document.querySelectorAll(".ka-donem [data-donem]").forEach(d => d.addEventListener("click", () =>
  kayitDonemSec(d.classList.contains("active") ? null : d.dataset.donem)));
document.getElementById("kaSuzgecler")?.addEventListener("change", kayitSuzgecDurumuGuncelle);
document.getElementById("filtrePlaka")?.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); kayitlariYukle(); } });
document.getElementById("kayitlarTablo")?.addEventListener("click", e => {
  if (e.target.closest("button, a, img, input")) return;
  const satir = e.target.closest("tr[data-kayit-id]");
  if (satir) olayDetayAc(Number(satir.dataset.kayitId));
});
document.getElementById("kayitlarTablo")?.addEventListener("keydown", e => {
  if (e.key !== "Enter" || e.target.tagName !== "TR") return;
  olayDetayAc(Number(e.target.dataset.kayitId));
});

function sayfaDegistir(delta) {
  _kayitlarSayfa = Math.max(0, _kayitlarSayfa + delta);
  kayitlariYukle(false);
}

// 2026-09-25 (kullanıcı: "pdf ve excel indirirken ... her an çökecekmiş gibi
// yavaş"): eskiden rapor `window.open` ile yeni bir sekmede açılıyordu --
// hazırlanırken hiçbir geri bildirim yoktu (boş bir sekme), kullanıcı
// "takıldı" sanıp düğmeye tekrar bastığında sunucuda İKİNCİ bir rapor
// aynı anda üretilmeye başlıyordu. Artık: istek fetch ile yapılıyor, rapor
// hazırlanırken bir bildirim gösteriliyor ve düğmeler devre dışı kalıyor;
// hazır olunca dosya doğrudan indiriliyor. Sayfalama parametreleri
// (limit/offset) rapora gönderilmiyor -- rapor ekrandaki sayfayla değil,
// filtreye uyan TÜM kayıtlarla (üst sınıra kadar) üretilir.
let _disaAktarmaSuruyor = false;

// Content-Disposition'dan dosya adı. Türkçe karakterli adlar (ör. "21.10.2026 kayıt.xlsx",
// 2026-10-22) RFC 5987 biçiminde gelir: filename*=utf-8''...
function _indirmeDosyaAdi(cevap, varsayilan) {
  const baslik = cevap.headers.get("Content-Disposition") || "";
  const utf = baslik.match(/filename\*=(?:utf-8|UTF-8)''([^;]+)/);
  if (utf) {
    try { return decodeURIComponent(utf[1].trim()); } catch { /* düz ada düş */ }
  }
  const duz = baslik.match(/filename="?([^";]+)"?/i);
  return duz ? duz[1] : varsayilan;
}

async function disaAktar(tur) {
  if (_disaAktarmaSuruyor) {
    toastGoster("Bir rapor zaten hazırlanıyor, lütfen bekleyin.", "bilgi");
    return;
  }
  const params = filtreParametreleri();
  params.delete("limit");
  params.delete("offset");
  const dugmeler = document.querySelectorAll('button[onclick^="disaAktar("]');
  _disaAktarmaSuruyor = true;
  dugmeler.forEach(b => { b.disabled = true; });
  toastGoster(`${tur === "pdf" ? "PDF" : "Excel"} raporu hazırlanıyor… Kayıt sayısına göre birkaç saniye sürebilir.`, "bilgi");
  const token = sessionStorage.getItem("pts_token");
  try {
    const sorgu = params.toString();
    const cevap = await fetch(API + `/disa-aktar/${tur}/kayitlar${sorgu ? "?" + sorgu : ""}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (cevap.status === 401) { _oturumSuresiDoldu(); return; }
    if (!cevap.ok) {
      const hata = await cevap.json().catch(() => ({ detail: "Rapor oluşturulamadı" }));
      throw new Error(hata.detail || "Rapor oluşturulamadı");
    }
    const blob = await cevap.blob();
    let dosyaAdi = tur === "pdf" ? "pts_kayitlari.pdf" : "pts_kayitlari.xlsx";
    dosyaAdi = _indirmeDosyaAdi(cevap, dosyaAdi);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = dosyaAdi;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    toastGoster("Rapor indirildi.", "basari");
  } catch (e) {
    toastGoster("Rapor indirilemedi: " + (e.message || e), "hata");
  } finally {
    _disaAktarmaSuruyor = false;
    dugmeler.forEach(b => { b.disabled = false; });
  }
}

function kayitPdfIndir(id) {
  // 2026-09-22 KRİTİK HATA DÜZELTMESİ: bu düğme yalnızca Kayıtlar ekranının
  // ANA tablosunda var, yani ekrandaki "Vardiya" filtresi (#filtreVardiyaAdi)
  // o an aktifse, bu kayıt kullanıcıya TAM OLARAK o filtre sayesinde
  // görünüyordur (bkz. backend/main.py::kayit_detay_pdf_indir'in
  // `vardiya_adi` parametresinin docstring'i) -- bu değer buraya da
  // iletilmezse, kendi vardiyası DIŞINDA bir vardiyayı filtreleyen bir
  // güvenlik kullanıcısı listede gördüğü bir kaydı indirmeye çalışınca
  // "Bu kayıt vardiyanıza ait değil" (403) hatası alıyordu.
  const params = new URLSearchParams();
  const vardiyaAdi = document.getElementById("filtreVardiyaAdi")?.value;
  if (vardiyaAdi) params.set("vardiya_adi", vardiyaAdi);
  window.open(indirmeUrlOlustur(`/disa-aktar/pdf/kayit/${id}`, params), "_blank");
}

// Bir geçiş kaydını (plaka, yön, durum, kişi eşleştirmesi, not) panelden tam
// düzenleyebilmek için (bkz. main.py::kayit_duzenle). Örn. OCR'ın "39 SU 877"yi
// tek bir karede "04 SD 377" olarak yanlış okuyup kaydettiği bir vakada,
// operatör plakayı düzeltebilir ya da kaydı doğrulayabilir/not düşebilir.
// KÖK NEDEN DÜZELTMESİ (2026-09-22 kullanıcı geri bildirimi -- ekran
// görüntüleriyle: "BİR DE BU EKRAN ŞİMDİ NOT VE İSİM EKLEDİM EKRANI KAPATIP
// AÇMADAN GÜNCELLENMİYOR BUNA DA Bİ ÇARE BULALIM"):
//
// "Kaydı Düzenle" (kayitDuzenleForm) veya "Ziyaretçi Girişi" onayı (bkz.
// _ziyaretciGirisiKutusunuAyarla) sonrasında PATCH /kayitlar/{id}'nin yanıtı
// önceden yalnızca panelYenile()/kayitlariYukle(false) gibi TAM LİSTE
// yenilemelerine bırakılıyordu. Sorun: panelYenile() `/kayitlar?limit=10`
// çağırıp sonKayitlarCache'i TAMAMEN DEĞİŞTİRİYOR (bkz. panelYenile), ve bu
// iki fonksiyon (panelYenile, kayitlariYukle) birbirini AWAIT ETMEDEN eş
// zamanlı çalıştığı için hangisinin ağ isteğinin daha SON tamamlanacağı bir
// YARIŞ DURUMU (race condition) -- düzenlenen kayıt panelYenile'nin çektiği
// "son 10" listesinde değilse (ör. daha eski bir kayıt), o kaydın az önce
// kaydedilen değişikliği sonKayitlarCache'ten SİLİNEBİLİYORDU. Sonuç:
// kullanıcı aynı kaydı (aynı olay/satır) tekrar açtığında (olayDetayAc/
// kayitDuzenleAc, ikisi de sonKayitlarCache'ten okur) ESKİ veriyi görüyordu
// -- yalnızca SAYFAYI TAMAMEN YENİLEDİĞİNDE (ki bu da aslında aynı yarışı
// yeniden oynatıyor, arada bir "şans eseri" düzeliyordu) güncel veriyi
// görebiliyordu.
//
// Kalıcı ve YARIŞTAN BAĞIMSIZ çözüm: PATCH'in kendi yanıtı (backend artık
// bkz. main.py::kayit_duzenle'nin sonundaki kisi_adi/vardiya_adi ekleme
// notu -- liste uç noktalarıyla TUTARLI, TAM bir KayitCevap döner) HER ZAMAN
// otoriter kabul edilip sonKayitlarCache'teki karşılığı DERHAL (herhangi bir
// ağ isteğinin tamamlanmasını beklemeden) güncellenir -- sonraki
// panelYenile()/kayitlariYukle(false) çağrıları yalnızca YENİ gelen kayıtları
// veya listedeki BAŞKA değişiklikleri yakalamak için hâlâ çalıştırılır, ama
// artık bu tek kaydın verisini SİLME riski taşımazlar.
// KÖK NEDEN DÜZELTMESİ, DEVAM (2026-09-22 -- bir önceki düzeltmenin
// EKSİK olduğu bulundu): panelYenile() önceden `sonKayitlarCache = kayitlar;`
// ile önbelleği TAMAMEN DEĞİŞTİRİYORDU (yalnızca `/kayitlar?limit=10`'daki
// SON 10 kayıtla). Bu, _kayitCacheYerindeGuncelle'nin az önce yazdığı
// güncel veriyi de siliyordu -- çünkü panelYenile HER SSE olayında (bkz.
// _canliBolumleriTazeleDebounce) otomatik olarak tekrar çalışıyor. Yani:
// eski bir kaydı düzenleyip kaydettiniz, ekran doğru göründü, AMA bariyerden
// bir sonraki araç geçer geçmez (birkaç saniye içinde) o düzeltme yeniden
// "kayboluyordu" -- ilk düzeltme sorunu yalnızca GEÇİCİ OLARAK gizlemişti.
// Çözüm: kayitlariYukle()'nin zaten kullandığı AYNI "birleştir, değiştirme"
// deseni tek bir ortak yardımcıya taşındı ve panelYenile de artık BUNU
// kullanıyor. Sınırsız büyümeyi önlemek için en fazla 500 kayıt tutulur
// (bkz. _sseKayitAl'daki AYNI sınır, satır ~2397) -- limit aşılırsa en eski
// kayıtlar (tarih_saat'e göre) atılır.
function _kayitCacheBirlestir(yeniKayitlar) {
  sonKayitlarCache = [...sonKayitlarCache.filter(k => !yeniKayitlar.find(n => n.id === k.id)), ...yeniKayitlar];
  if (sonKayitlarCache.length > 500) {
    sonKayitlarCache.sort((a, b) => new Date(b.tarih_saat) - new Date(a.tarih_saat));
    sonKayitlarCache.length = 500;
  }
}

function _kayitCacheYerindeGuncelle(guncelKayit) {
  if (!guncelKayit || guncelKayit.id == null) return;
  const idx = sonKayitlarCache.findIndex(k => k.id === guncelKayit.id);
  if (idx === -1) {
    // Kayıt daha önce hiç önbellekte değildi (ör. çok eski bir kayıt) --
    // yine de eklenir ki bu id ile tekrar açılan bir modal boş dönmesin.
    sonKayitlarCache.unshift(guncelKayit);
  } else {
    sonKayitlarCache[idx] = { ...sonKayitlarCache[idx], ...guncelKayit };
  }
}

// Hızlı Not Şablonları (2026-09-26, kullanıcı isteği: "son geçişlerdeki araç
// görselleri, açılan not ekleme ekranı -- bunlarda başka ne yapılabilir"):
// operatörlerin aynı birkaç notu (görevli onayı, ziyaretçi, bakım/teslimat,
// OCR hatası) tekrar tekrar elle yazdığı gözlemine dayanıyor -- bkz. aynı
// tarihli "PTS Panel Yeniden Tasarım Örnekleri" tasarım canvas'ındaki
// "Olay Detayı + Hızlı Not" mockup'ı. Yeni bir şablon eklemek için SADECE bu
// diziye bir satır eklemek yeterli; #duzenleNotSablonlari (index.html) ve
// yukarıdaki data-not-sablon-index tık delegasyonu bu diziyi kaynak alır.
const NOT_SABLONLARI = [
  { etiket: "Görevli Onayı", metin: "Görevli tarafından elle içeri alındı." },
  { etiket: "Ziyaretçi", metin: "Ziyaretçi girişi, kimlik kontrolü yapıldı." },
  { etiket: "Bakım / Teslimat", metin: "Bakım/teslimat aracı, görevli onayıyla içeri alındı." },
  { etiket: "Yanlış Okuma (OCR)", metin: "Plaka OCR tarafından hatalı okunmuş, elle düzeltildi." },
];
(function () {
  const kutu = document.getElementById("duzenleNotSablonlari");
  if (!kutu) return;
  kutu.innerHTML = NOT_SABLONLARI.map((s, i) =>
    `<button type="button" class="btn btn-sm btn-outline-secondary" data-not-sablon-index="${i}">${escapeHtml(s.etiket)}</button>`
  ).join("");
})();

// 2026-09-27 kullanıcı geri bildirimi ("board5 te olan ekleme yerini de
// göremedim kafam karıştı"): panelin üstündeki büyük plaka başlığı + renkli
// durum rozeti (bkz. index.html::duzenleKayitPlakaBaslik/RozetideDurumRozeti)
// kullanıcı Plaka'yı düzeltir ya da Durum'u değiştirirse CANLI güncellensin
// diye -- programatik `.value =` ataması 'input'/'change' olayını TETİKLEMEZ,
// bu yüzden kayitDuzenleAc() panel açılırken bu ikisini bir kere de doğrudan
// çağırır (bkz. aşağısı).
function _duzenlePlakaBaslikGuncelle() {
  const baslik = document.getElementById("duzenleKayitPlakaBaslik");
  const rozet = document.getElementById("duzenleKayitPlakaRozeti");
  const deger = document.getElementById("duzenleKayitPlaka")?.value?.trim() || "-";
  if (baslik) baslik.textContent = deger;
  if (rozet) rozet.textContent = deger;
}
function _duzenleDurumRozetiGuncelle() {
  const el = document.getElementById("duzenleKayitDurumRozeti");
  const durum = document.getElementById("duzenleKayitDurum")?.value;
  if (el) el.innerHTML = durum ? durumRozeti(durum) : "";
}
document.getElementById("duzenleKayitPlaka")?.addEventListener("input", _duzenlePlakaBaslikGuncelle);
document.getElementById("duzenleKayitDurum")?.addEventListener("change", _duzenleDurumRozetiGuncelle);

async function kayitDuzenleAc(id) {
  const kayit = sonKayitlarCache.find(k => k.id === id);
  if (!kayit) return;
  document.getElementById("duzenleKayitId").value = id;
  document.getElementById("duzenleKayitPlaka").value = kayit.plaka_no;
  document.getElementById("duzenleKayitYon").value = kayit.yon;
  document.getElementById("duzenleKayitDurum").value = kayit.yetki_durumu;
  // Yukarıdaki iki `.value =` ataması olay tetiklemediği için başlık/rozet
  // burada elle senkronize edilir (bkz. _duzenlePlakaBaslikGuncelle/
  // _duzenleDurumRozetiGuncelle'nin tanımındaki not).
  _duzenlePlakaBaslikGuncelle();
  _duzenleDurumRozetiGuncelle();
  document.getElementById("duzenleKayitNot").value = kayit.not_metni || "";
  if (!kayit.not_metni) {
    // Bu kaydın kendi notu yoksa, aynı plakanın bugün için "son kullanılan
    // not" önerisini asenkron olarak dener (bkz. sonNotOnerisiGetir).
    sonNotOnerisiGetir(kayit.plaka_no).then(oneri => {
      const notEl = document.getElementById("duzenleKayitNot");
      if (oneri && notEl && !notEl.value) notEl.value = oneri;
    });
  }
  document.getElementById("duzenleKayitSonuc").textContent = "";
  // 2026-09-26 kullanıcı isteği: bu ekran artık görselin KENDİSİNİ de
  // gösteriyor (bkz. index.html::duzenle-gorsel-wrap) -- aynen
  // olayDetayAc()'daki #olayModalGorsel/#olayModalGorselYok anahtarlama
  // deseninin BİREBİR aynısı, bilinçli olarak (bkz. o fonksiyondaki yorum).
  const gorsel = document.getElementById("duzenleKayitGorsel");
  const gorselYok = document.getElementById("duzenleKayitGorselYok");
  if (kayit.goruntu_yolu) { korumaliGorselAta(gorsel, kayit.goruntu_yolu); gorsel.classList.remove("d-none"); gorselYok.classList.add("d-none"); } else { gorsel.removeAttribute("src"); gorsel.classList.add("d-none"); gorselYok.classList.remove("d-none"); }
  const denetim = document.getElementById("duzenleKayitDenetim");
  // 2026-09-26: eskiden yalnızca "son düzenleyen" (varsa) gösteriliyordu --
  // kaydın NE ZAMAN oluşturulduğu bu ekranda hiç görünmüyordu. Artık ilk
  // satır her zaman oluşturulma zamanı/kamerası, ikinci satır (varsa) son
  // düzenleme bilgisi.
  const denetimSatirlari = [`Oluşturuldu: ${tarihFormatla(kayit.tarih_saat)} · ${escapeHtml(kayit.kamera_id || "-")}`];
  if (kayit.duzenleyen) {
    denetimSatirlari.push(`Son düzenleyen: ${escapeHtml(kayit.duzenleyen)} · ${tarihFormatla(kayit.duzenleme_tarihi)}`);
  } else if (kayit.manuel_giris) {
    denetimSatirlari.push("Bu kayıt manuel olarak eklendi.");
  }
  denetim.innerHTML = denetimSatirlari.join("<br>");

  // 2026-09-27 kullanıcı isteği ("kişi eşleştirmesi istemiyorum"): bu panel
  // eskiden burada bir "Kişi eşleştirmesi" <select>'i doldurup (bkz. eski
  // #duzenleKayitKisi, /kisiler çağrısı) gösteriyordu -- artık HİÇ
  // gösterilmiyor/doldurulmuyor (bkz. index.html'deki aynı tarihli yorum ve
  // aşağıdaki submit handler'ın artık kisi_id/kisi_id_temizle GÖNDERMEDİĞİ).

  // 2026-09-27: bu artık bir Bootstrap Modal DEĞİL, bir Offcanvas (bkz.
  // index.html::kayitDuzenleModal'ın üstündeki 2026-09-27 tarihli yorum).
  bootstrap.Offcanvas.getOrCreateInstance(document.getElementById("kayitDuzenleModal")).show();
}

document.getElementById("kayitDuzenleForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("duzenleKayitId").value;
  const sonuc = document.getElementById("duzenleKayitSonuc");
  // 2026-09-27 kullanıcı isteği ("kişi eşleştirmesi istemiyorum"): govde
  // artık kisi_id/kisi_id_temizle İÇERMİYOR -- bu panelden kişi eşleştirmesi
  // eklenmiyor/kaldırılmıyor, kaydın mevcut eşleşmesi (varsa) ne ise öyle
  // kalıyor (main.py::kayit_duzenle, bu iki alan gönderilmezse dokunmuyor).
  const govde = {
    plaka_no: document.getElementById("duzenleKayitPlaka").value,
    yon: document.getElementById("duzenleKayitYon").value,
    yetki_durumu: document.getElementById("duzenleKayitDurum").value,
    not_metni: document.getElementById("duzenleKayitNot").value || null,
  };
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    const guncelKayit = await apiCagir(`/kayitlar/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde) });
    bootstrap.Offcanvas.getInstance(document.getElementById("kayitDuzenleModal"))?.hide();
    // 2026-09-22 KRİTİK HATA DÜZELTMESİ: "bu ekran şimdi not ve isim
    // ekledim ekranı kapatıp açmadan güncellenmiyor" -- bkz. aşağıdaki
    // _kayitCacheYerindeGuncelle'nin docstring'i.
    _kayitCacheYerindeGuncelle(guncelKayit);
    kayitlariYukle(false);
    panelYenile();
    sonGecislerYukle(false);
    analizAcikSeAyniPlakayiYenile();
  } catch (err) {
    sonuc.className = "small text-danger"; sonuc.textContent = err.message;
  } finally {
    if (btn) btn.disabled = false;
  }
});

async function kayitSil(id) {
  if (!(await onayAl("Bu geçiş kaydını kalıcı olarak silmek istediğinize emin misiniz? Bu işlem geri alınamaz."))) return;
  try {
    await apiCagir(`/kayitlar/${id}`, { method: "DELETE" });
    // 2026-09-22: silinen kayıt, bir sonraki TAM liste yenilemesine kadar
    // (panelYenile()/kayitlariYukle() birer MERGE yaptığı için -- bkz.
    // _kayitCacheBirlestir -- kendi fetch sonucunda artık hiç dönmeyecek
    // olsa bile eski önbellek girdisini SİLMEZLER) sonKayitlarCache'te
    // hayalet olarak kalıyordu; bu da o id'ye tıklayan (ör. eski bir toast,
    // ikinci bir sekme) bir kullanıcıya artık var olmayan bir kaydı
    // gösterebiliyordu. Silme başarılı olur olmaz doğrudan çıkarılır.
    sonKayitlarCache = sonKayitlarCache.filter(k => k.id !== Number(id));
    kayitlariYukle(false);
    panelYenile();
    sonGecislerYukle(false);
    analizAcikSeAyniPlakayiYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

// Kayıt düzenleme/silme, hem "Kayıtlar" tablosundan hem de "Plaka Analizi"
// modalinin kendi içinden (aynı düzenle/sil butonları tekrar kullanılarak)
// tetiklenebiliyor. İkinci durumda, işlem bitince analiz modalindeki liste
// ve istatistiklerin bayatlamaması için modal hâlâ açıksa aynı plaka için
// yeniden yüklenir.
function analizAcikSeAyniPlakayiYenile() {
  const modalEl = document.getElementById("plakaAnalizModal");
  const gosterilenPlaka = document.getElementById("analizPlaka")?.textContent;
  if (modalEl && modalEl.classList.contains("show") && gosterilenPlaka) {
    plakaAnalizAc(gosterilenPlaka);
  }
}

// ---------------------- KİŞİLER ----------------------

let aktifTipFiltre = "";

// 2026-10-22: alt işverende departman alanı görev seçimi olur (listeden seçilir,
// listede olmayan da yazılabilir).
function _altIsverenGorevListesi() {
  for (const [tipId, girdiId] of [["kisiTip", "kisiDaire"], ["duzenleTip", "duzenleDaire"]]) {
    const tip = document.getElementById(tipId)?.value;
    const girdi = document.getElementById(girdiId);
    if (!girdi) continue;
    if (tip === "alt_isveren") girdi.setAttribute("list", "altIsverenGorevleri");
    else girdi.removeAttribute("list");
  }
}

function ziyaretciAlanGoster() {
  const tip = document.getElementById("kisiTip").value;
  document.getElementById("ziyaretciBitisAlani").classList.toggle("d-none", tip !== "ziyaretci");
  document.getElementById("daireEtiket").textContent = tip === "personel" || tip === "vip" ? "Departman / Ünvan" : tip === "alt_isveren" ? "Görev / Firma" : "Daire No";
  _altIsverenGorevListesi(tip);
}

document.getElementById("kisilerTablo")?.addEventListener("click", e => {
  if (e.target.closest("button, a, input, label")) return;
  const satir = e.target.closest("tr[data-kisi-id]");
  if (satir) kisiDuzenleAc(Number(satir.dataset.kisiId));
});

function kisiTipFiltrele(tip, btn) {
  aktifTipFiltre = tip;
  document.querySelectorAll(".tip-filtre").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  kisileriYukle();
}

// 2026-10-05 (Kişiler ekranı arama kutusu): aranan metin sunucuya `arama`
// olarak gider (ad, ana+ek plakalar, telefon, daire; Türkçe harf/boşluk
// duyarsız). Hızlı yazarken her tuşta istek atmamak için 300 ms bekletilir;
// yavaş dönen eski bir cevap yeni aramanın sonucunu ezmesin diye istek sıra
// numarası kullanılır (bkz. sonGecislerYukle'deki aynı desen).
let _kisiAramaZamanlayici = null;
let _kisiListeIstekNo = 0;

function _kisiAramaMetni() {
  return (document.getElementById("kisiArama")?.value || "").trim();
}

document.getElementById("kisiArama")?.addEventListener("input", () => {
  clearTimeout(_kisiAramaZamanlayici);
  _kisiAramaZamanlayici = setTimeout(kisileriYukle, 300);
});

// 2026-10-05 kullanıcı isteği: "kişiler sayfasından çıktığımda son aramış
// olduğum kişi arama sütununda duruyor, otomatik sıfırlasın" -- Kişiler
// sekmesinden başka bir sekmeye geçilince arama kutusu temizlenir ve liste
// tam haline döner (böylece sekmeye geri dönüldüğünde eski bir filtre
// yüzünden "kişiler kayıp" izlenimi oluşmaz). `hidden.bs.tab`, ayrılınan
// sekmenin düğmesinde tetiklenir (üst sekme çubuğu ve kenar çubuğu aynı
// Bootstrap sekme mekanizmasını kullandığı için ikisi de kapsanır).
document.addEventListener("hidden.bs.tab", (e) => {
  if (e.target?.dataset?.bsTarget !== "#kisiler-sekme") return;
  const kutu = document.getElementById("kisiArama");
  const aramaVardi = !!(kutu && kutu.value);
  // Toplu işlem seçimi de sekmeden çıkınca bırakılır: geri dönüldüğünde
  // unutulmuş işaretli kişiler yüzünden yanlışlıkla toplu işlem yapılmasın.
  const secimVardi = _kisiSecimi.size > 0;
  if (!aramaVardi && !secimVardi) return;
  if (aramaVardi) kutu.value = "";
  _kisiSecimi.clear();
  clearTimeout(_kisiAramaZamanlayici);
  kisileriYukle();
});

// ------------------------------------------------------------------
// Kişiler: satır seçimi ve toplu işlemler (2026-10-05, kullanıcı isteği)
// ------------------------------------------------------------------
// Seçim YALNIZCA şu an listelenen (arama/tip filtresine uyan) kişilerle
// sınırlıdır: liste her yenilendiğinde ekranda artık görünmeyen kişiler
// seçimden çıkarılır -- görünmeyen birine toplu işlem uygulanamaz.
const _kisiSecimi = new Set();
let _kisiListeIdleri = [];

function _kisiTopluCubuguGuncelle() {
  const n = _kisiSecimi.size;
  document.getElementById("kisiTopluCubuk")?.classList.toggle("d-none", n === 0 || !rolYeterli("operatör"));
  const sayi = document.getElementById("kisiSeciliSayisi");
  if (sayi) sayi.textContent = String(n);
  const tumu = document.getElementById("kisiTumunuSec");
  if (tumu) {
    const toplam = _kisiListeIdleri.length;
    tumu.checked = toplam > 0 && n === toplam;
    tumu.indeterminate = n > 0 && n < toplam;
  }
}

function kisiSecimDegistir(id, secili) {
  if (secili) _kisiSecimi.add(id); else _kisiSecimi.delete(id);
  document.querySelector(`#kisilerTablo tr[data-kisi-id="${Number(id)}"]`)?.classList.toggle("table-active", !!secili);
  _kisiTopluCubuguGuncelle();
}

function kisiTumunuSecDegistir(secili) {
  _kisiListeIdleri.forEach(id => { if (secili) _kisiSecimi.add(id); else _kisiSecimi.delete(id); });
  document.querySelectorAll("#kisilerTablo .kisi-sec").forEach(cb => {
    cb.checked = !!secili;
    cb.closest("tr")?.classList.toggle("table-active", !!secili);
  });
  _kisiTopluCubuguGuncelle();
}

function kisiSecimiTemizleVeYenile() {
  _kisiSecimi.clear();
  kisileriYukle();
}

function kisiTopluTipSecildi(secim) {
  const tip = secim.value;
  secim.value = "";
  if (tip) kisiTopluIslem("tip", tip);
}

async function kisiTopluIslem(islem, tip) {
  const idler = [..._kisiSecimi];
  if (!idler.length) return;
  const tipEtiketi = { abone: "Abone", personel: "Personel", ziyaretci: "Ziyaretçi", vip: "Bölge Müdürü", alt_isveren: "Alt İşveren" };
  let mesaj = `${idler.length} kişi `;
  mesaj += {
    aktif: "AKTİF yapılacak.",
    pasif: "PASİF yapılacak. Pasif kişilerin araçları artık yetkili sayılmaz.",
    tip: `"${tipEtiketi[tip] || tip}" tipine çevrilecek.`,
    sil: "KALICI OLARAK SİLİNECEK.\n\nGeçiş kayıtları silinmez (yalnızca kişi bağlantısı kopar); ek araçlar kişiyle birlikte silinir. Bu işlem geri alınamaz.",
  }[islem];
  const onay = await onayAl(mesaj, {
    baslik: islem === "sil" ? "Seçilenleri sil" : "Toplu işlem",
    onayMetni: "Evet, uygula",
    guvenli: islem === "aktif" || islem === "tip",
  });
  if (!onay) return;
  try {
    const govde = { ids: idler, islem };
    if (islem === "tip") govde.tip = tip;
    const r = await apiCagir("/kisiler/toplu-islem", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(govde),
    });
    const fiil = { aktif: "aktif yapıldı", pasif: "pasif yapıldı", tip: "tipi değiştirildi", sil: "silindi" }[islem];
    let m = `${r.islenen} kişi ${fiil}.`;
    if (r.bulunamayan) m += ` (${r.bulunamayan} kişi zaten yoktu.)`;
    toastGoster(m, "basari");
    _kisiSecimi.clear();
    kisileriYukle();
    panelYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

// Kişileri silip yeniden yükledikten sonra eski geçiş kayıtlarının kişisiz
// kalması sorununa çözüm (bkz. backend/main.py::_gecmis_kayitlari_yeniden_bagla).
// Önce önizleme (hiçbir şey yazılmaz), onaydan sonra uygulanır.
async function gecmisKayitlariYenidenBagla() {
  try {
    const on = await apiCagir("/kisiler/gecmis-kayitlari-yeniden-bagla", { method: "POST" });
    if (!on.baglanan_kayit && !on.yetkisiz_aday) {
      let m = "Yeniden bağlanacak eski kayıt bulunamadı (hepsi zaten bağlı ya da plakası hiçbir kişiyle eşleşmiyor).";
      if (on.eslesmeyen_yetkili) m += ` Hiçbir kişiyle eşleşmeyen ${on.eslesmeyen_yetkili} eski yetkili kayıt var.`;
      toastGoster(m, "bilgi");
      return;
    }
    const satirlar = [];
    if (on.baglanan_kayit) satirlar.push(`• ${on.baglanan_kayit} eski kayıt ${on.etkilenen_kisi} kişiye bağlanacak (yetki etiketleri DEĞİŞMEZ).`);
    if (on.yetkisiz_aday) satirlar.push(`• ${on.yetkisiz_aday} eski "yetkisiz" kayıt, kişinin şimdiki izinlerine göre yeniden değerlendirilecek.`);
    if (on.eslesmeyen_yetkili) satirlar.push(`• ${on.eslesmeyen_yetkili} eski yetkili kayıt hiçbir kişiyle eşleşmiyor, olduğu gibi kalacak.`);
    // 2026-10-22: kimin kayıtları bağlanacak -- kişi başına döküm (en çok kayıttan aza).
    if ((on.ayrinti || []).length) {
      satirlar.push("", "Kişi kişi (kayıt sayısı -- plakalar):");
      for (const a of on.ayrinti) {
        const ek = a.yetkisiz ? `, ${a.yetkisiz} yetkisiz yeniden değerlendirilecek` : "";
        satirlar.push(`${a.ad_soyad} [${tipEtiketiMetni(a.tip)}]: ${a.baglanacak} kayıt${ek} -- ${a.plakalar.join(", ")}`);
      }
    }
    const onay = await onayAl(satirlar.join("\n"), {
      baslik: "Eski geçiş kayıtlarını yeniden bağla",
      onayMetni: "Evet, bağla",
      guvenli: true,
    });
    if (!onay) return;
    const r = await apiCagir("/kisiler/gecmis-kayitlari-yeniden-bagla?uygula=true", { method: "POST" });
    let m = `${r.baglanan_kayit} eski kayıt ${r.etkilenen_kisi} kişiye bağlandı.`;
    if (r.yetkisiz_duzeltilen) m += ` ${r.yetkisiz_duzeltilen} yetkisiz kayıt düzeltildi.`;
    toastGoster(m, "basari");
    kisileriYukle();
    panelYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

// Kişiler sekme sayıları (2026-11-02)
async function kisiSayilariYukle() {
  try {
    const d = await apiCagir("/kisi-sayilari");
    document.querySelectorAll(".kisi-sekmeler .ks-sayi").forEach(el => {
      const n = el.dataset.sayi === "toplam" ? d.toplam : (d.tipler[el.dataset.sayi] || 0);
      el.textContent = n;
      el.closest("button").classList.toggle("ks-bos", !n && el.dataset.sayi !== "toplam");
    });
    const uyari = document.getElementById("kisiBitecekUyari");
    if (uyari) {
      uyari.innerHTML = `<i class="bi bi-hourglass-split"></i> ${d.bitecek} kişinin izni bitiyor`;
      uyari.classList.toggle("d-none", !d.bitecek);
    }
  } catch (e) { /* sayılar olmadan da liste çalışır */ }
}

function _gecenSureKisa(iso) {
  if (!iso) return "";
  const gun = Math.floor((Date.now() - new Date(iso)) / 86400000);
  if (gun <= 0) return "bugün " + new Date(iso).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });
  if (gun === 1) return "dün";
  if (gun < 30) return `${gun} gün önce`;
  return new Date(iso).toLocaleDateString("tr-TR");
}

async function kisileriYukle() {
  kisiSayilariYukle();
  const params = new URLSearchParams();
  if (aktifTipFiltre) params.set("tip", aktifTipFiltre);
  const durumFiltre = document.getElementById("kisiDurumFiltre")?.value || "";
  if (durumFiltre === "aktif" || durumFiltre === "bitecek") params.set("aktif", "true");
  if (durumFiltre === "pasif") params.set("aktif", "false");
  const aramaMetni = _kisiAramaMetni();
  if (aramaMetni) params.set("arama", aramaMetni);
  const istekNo = ++_kisiListeIstekNo;
  let kisiler;
  try {
    kisiler = await apiCagir(`/kisiler?${params.toString()}`);
  } catch (e) {
    if (istekNo !== _kisiListeIstekNo) return;
    _yuklemeHatasi("Kişi listesi", e);
    return;
  }
  if (istekNo !== _kisiListeIstekNo) return;
  if (durumFiltre === "bitecek") {
    const sinir = Date.now() + 7 * 86400000;
    kisiler = kisiler.filter(k => k.bitis_tarihi && new Date(k.bitis_tarihi) >= Date.now() && new Date(k.bitis_tarihi) <= sinir);
  }
  const tbody = document.getElementById("kisilerTablo");
  // 2026-09-22 kullanıcı isteği: "aracın sisteme kayıtlara ilk giriş tarihi
  // eklensin. son güncel geçiş tarihi ve saati eklensin. Not ekleyen
  // Personel ... bilgisi yazılsın ... yetkisiz araç olduğunda kırmızı ile
  // belirtilsin". Bu üç alan (ilk_gecis/son_gecis/son_not_*) ve
  // son_yetki_durumu backend/main.py::_kisilerin_gecis_ozetini_ekle
  // tarafından hesaplanıp GET /kisiler yanıtına eklendi -- burada sadece
  // gösteriliyor, ayrı bir istek YAPILMIYOR.
  const operatorMu = rolYeterli("operatör");
  document.getElementById("kisiSecimBasligi")?.classList.toggle("d-none", !operatorMu);
  _kisiListeIdleri = kisiler.map(k => k.id);
  const gorunenler = new Set(_kisiListeIdleri);
  [..._kisiSecimi].forEach(id => { if (!gorunenler.has(id)) _kisiSecimi.delete(id); });
  tbody.innerHTML = kisiler.map(k => {
    const secili = _kisiSecimi.has(k.id);
    const plakaKirmizi = k.son_yetki_durumu === "yetkisiz";
    const sonNot = k.son_not_metni
      ? `${escapeHtml(k.son_not_metni)}${k.son_not_ekleyen ? ` <span class="text-muted small">(${escapeHtml(k.son_not_ekleyen)})</span>` : ""}`
      : '<span class="text-muted small">-</span>';
    // 2026-09-23 kullanıcı isteği: "birden fazla aracı olanların araçlarını
    // kişiye tıklayınca sıralı bir şekilde görecek şekilde düzenle" -- bu
    // rozet, listede kaç ek plakası olduğunu tek bakışta gösterir (önceden
    // hiçbir gösterge yoktu); tam sıralı listeye tıklanınca (kisiDuzenleAc)
    // Düzenle penceresindeki #duzenleEkPlakalarListe'den ulaşılır.
    // 2026-10-05 (Kişi Kartı, kullanıcı isteği: "birden fazla plaka olanlar
    // olacağı için plakanın altında gözükmesin, diğer plakalar kişiye
    // tıklanınca görülsün"): listede YALNIZCA ana plaka gösterilir; ek araçlar
    // satırı uzatmaz. Ek araç varsa plakanın yanında tek satırlık küçük "+N"
    // rozeti çıkar; ad soyada veya rozete tıklayınca Kişi Kartı'ndaki Araç
    // Listesi açılır.
    const ekSayisi = (k.ek_plakalar || []).length;
    const ekRozeti = ekSayisi > 0
      ? ` <button type="button" class="badge ek-plaka-rozeti border-0" onclick="kisiDuzenleAc(${k.id})" title="${ekSayisi} ek araç daha var -- görmek için tıklayın">+${ekSayisi}</button>`
      : "";
    // Satır (2026-11-02): kişi + birim/telefon tek hücrede, son geçiş göreli; izin süresi durumda.
    const altBilgi = [k.daire_departman, k.telefon].filter(Boolean).map(escapeHtml).join(" · ");
    let durum = k.aktif ? '<span class="kisi-durum aktif">Aktif</span>' : '<span class="kisi-durum pasif">Pasif</span>';
    if (k.aktif && k.bitis_tarihi) {
      const kalan = Math.ceil((new Date(k.bitis_tarihi) - Date.now()) / 86400000);
      durum = kalan < 0 ? '<span class="kisi-durum bitti">İzni bitti</span>'
        : `<span class="kisi-durum${kalan <= 7 ? " bitiyor" : " aktif"}" title="İzin bitişi ${new Date(k.bitis_tarihi).toLocaleDateString("tr-TR")}">${kalan <= 7 ? `${kalan} gün kaldı` : "Aktif"}</span>`;
    }
    if (k.totp_aktif) durum += ' <span class="badge bg-dark" title="İki adımlı doğrulama açık"><i class="bi bi-shield-lock-fill"></i> 2FA</span>';
    return `
    <tr data-kisi-id="${k.id}" class="kisi-satir${secili ? " table-active" : ""}">
      ${operatorMu ? `<td class="kisi-sec-hucre"><input type="checkbox" class="form-check-input kisi-sec" ${secili ? "checked" : ""} onchange="kisiSecimDegistir(${k.id}, this.checked)" aria-label="${escapeHtml(k.ad_soyad)} kişisini seç"></td>` : ""}
      <td class="kisi-hucre"><button type="button" class="kisi-ad-link" onclick="kisiDuzenleAc(${k.id})" title="Kişi Kartını aç (tüm araçlar, bilgiler)">${escapeHtml(k.ad_soyad)}</button>${altBilgi ? `<span class="kisi-alt">${altBilgi}</span>` : ""}</td>
      <td class="fw-bold kisi-plaka-hucre"><button class="plate-link${plakaKirmizi ? " plate-link-yetkisiz" : ""}" data-plaka-analiz="${escapeHtml(k.plaka_no)}" title="${plakaKirmizi ? "Son geçişi YETKİSİZ olarak işaretlendi -- " : ""}Geçiş geçmişini ve görsellerini gör">${escapeHtml(k.plaka_no)}</button>${ekRozeti}</td>
      <td>${tipRozeti(k.tip)}</td>
      <td>${durum}</td>
      <td class="kisi-son" title="${k.ilk_gecis ? `İlk geçiş: ${tarihFormatla(k.ilk_gecis)}` : ""}${k.son_gecis ? ` · Son geçiş: ${tarihFormatla(k.son_gecis)}` : ""}">${k.son_gecis ? _gecenSureKisa(k.son_gecis) : '<span class="text-muted">hiç</span>'}</td>
      <td class="kisi-not">${sonNot}</td>
      <td class="kt-islem">
        ${rolYeterli("operatör") ? `
        <button class="btn-ikon" onclick="kisiDuzenleAc(${k.id})" title="Kişi kartı / düzenle" aria-label="Düzenle"><i class="bi bi-pencil"></i></button>
        <button class="btn-ikon" onclick="kisiDurumDegistir(${k.id}, ${!k.aktif})" title="${k.aktif ? "Pasif yap" : "Aktif yap"}" aria-label="Aktif/Pasif"><i class="bi ${k.aktif ? "bi-toggle2-on" : "bi-toggle2-off"}"></i></button>
        <button class="btn-ikon" onclick="kisiGecmisKayitlariGuncelle(${k.id})" title="Bu kişinin plakasına ait, kaydedilmeden ÖNCEKİ eski 'yetkisiz' geçişleri yeniden değerlendirir" aria-label="Eski geçişleri yeniden değerlendir"><i class="bi bi-clock-history"></i></button>
        <button class="btn-ikon tehlike" onclick="kisiSil(${k.id})" title="Sil" aria-label="Sil"><i class="bi bi-trash"></i></button>
        ` : ""}
      </td>
    </tr>
  `;
  }).join("") || `<tr><td colspan="8" class="text-center text-muted py-5"><i class="bi bi-people d-block fs-3 mb-2"></i>${aramaMetni ? `"${escapeHtml(aramaMetni)}" için kişi bulunamadı` : "Bu süzgece uyan kişi yok"}</td></tr>`;
  _kisiTopluCubuguGuncelle();
}

document.getElementById("kisiForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const secilenGunler = [...document.querySelectorAll("#kisiGunler input:checked")].map(c => c.value);
  const gövde = {
    ad_soyad: document.getElementById("kisiAdSoyad").value,
    plaka_no: document.getElementById("kisiPlaka").value,
    tip: document.getElementById("kisiTip").value,
    telefon: document.getElementById("kisiTelefon").value || null,
    daire_departman: document.getElementById("kisiDaire").value || null,
    aciklama: document.getElementById("kisiAciklama").value || null,
    otomatik_not: document.getElementById("kisiOtomatikNot").value.trim() || null,
    bitis_tarihi: document.getElementById("kisiBitisTarihi").value || null,
    giris_saati_baslangic: document.getElementById("kisiSaatBaslangic").value || null,
    giris_saati_bitis: document.getElementById("kisiSaatBitis").value || null,
    izin_verilen_gunler: secilenGunler.length ? secilenGunler.join(",") : null,
  };
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    const yeniKisi = await apiCagir("/kisiler", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(gövde) });
    // 2026-10-05: "Ek Araçlar" alanı -- kişi oluşturulduktan sonra her ek plaka
    // ayrı eklenir; biri reddedilirse (ör. başka kişide kayıtlı) kişi YİNE DE
    // kaydedilmiş olur ve hata açıkça gösterilir (sessizce yutulmaz).
    const ekHatalar = [];
    let ekEklenen = 0;
    for (const plaka of _kartPlakalariAyir(document.getElementById("kisiEkPlakalar").value)) {
      try {
        await apiCagir(`/kisiler/${yeniKisi.id}/plakalar`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ plaka_no: plaka }) });
        ekEklenen++;
      } catch (ekHata) {
        ekHatalar.push(`${plaka}: ${ekHata.message}`);
      }
    }
    document.getElementById("kisiForm").reset();
    ziyaretciAlanGoster();
    kisileriYukle(); panelYenile();
    toastGoster(ekEklenen ? `Kişi ve ${ekEklenen} ek araç kaydedildi.` : "Kişi kaydedildi.", "basari");
    if (ekHatalar.length) {
      toastGoster("Kişi kaydedildi ama şu ek araçlar eklenemedi (Kişi Kartı'ndan tekrar ekleyebilirsiniz): " + ekHatalar.join("; "), "hata");
    }
  } catch (err) {
    toastGoster(err.message, "hata");
  } finally {
    if (btn) btn.disabled = false;
  }
});

async function kisiDurumDegistir(id, yeniDurum) {
  try {
    await apiCagir(`/kisiler/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ aktif: yeniDurum }),
    });
    kisileriYukle();
    panelYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

async function kisiSil(id) {
  if (!(await onayAl("Bu kişiyi silmek istediğinize emin misiniz?"))) return;
  try {
    await apiCagir(`/kisiler/${id}`, { method: "DELETE" });
    kisileriYukle();
    panelYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

// 2026-09-18: kullanıcı bildirimi -- bir araç personel/abone olarak
// kaydedildikten SONRA yeni kamera tespitleri doğru şekilde "yetkili"
// gösteriliyor, ama kayıttan ÖNCEKİ eski tespitler "yetkisiz" olarak kalıyor
// (bu, o an henüz kişi tanımlı olmadığı için beklenen bir davranış). Bu kişi
// eklendiğinde/düzenlendiğinde arka planda ZATEN otomatik düzeltiliyor
// (bkz. backend/main.py::_gecmis_kayitlari_kisiye_bagla) -- bu düğme, bu
// özellik eklenmeden ÖNCE kaydedilmiş kişiler için elle tetiklemeyi sağlar.
async function kisiGecmisKayitlariGuncelle(id) {
  try {
    const sonuc = await apiCagir(`/kisiler/${id}/gecmis-kayitlari-guncelle`, { method: "POST" });
    if (sonuc.guncellenen_kayit_sayisi > 0) {
      toastGoster(`${sonuc.guncellenen_kayit_sayisi} adet geçmiş kayıt bu kişiyle güncellendi (artık "Personel" görünecek).`, "basari");
      panelYenile();
    } else {
      toastGoster("Bu kişiye ait güncellenecek geçmiş kayıt bulunamadı (zaten hepsi güncel ya da eşleşen kayıt yok).", "bilgi");
    }
  } catch (err) {
    toastGoster(err.message, "hata");
  }
}

function kisilerExcelIndir() {
  const params = new URLSearchParams();
  if (aktifTipFiltre) params.set("tip", aktifTipFiltre);
  if (_kisiAramaMetni()) params.set("arama", _kisiAramaMetni());
  window.open(indirmeUrlOlustur("/disa-aktar/excel/kisiler", params), "_blank");
}

function kisiIceAktarmaSablonuIndir() {
  window.open(indirmeUrlOlustur("/kisiler/toplu-import/sablon"), "_blank");
}

function duzenleZiyaretciAlanGoster() {
  const tip = document.getElementById("duzenleTip").value;
  document.getElementById("duzenleZiyaretciBitisAlani").classList.toggle("d-none", tip !== "ziyaretci");
  document.getElementById("duzenleDaireEtiket").textContent = tip === "personel" || tip === "vip" ? "Departman / Ünvan" : tip === "alt_isveren" ? "Görev / Firma" : "Daire No";
  _altIsverenGorevListesi(tip);
}

// ================================================================
// KİŞİ KARTI (2026-10-05, kullanıcı isteği: "kişiler kısmını [abonelik
// yönetim ekranındaki] gibi ama benim arayüzüme uygun düzenle, birden fazla
// aracı olanlar için kolay müdahale ekranı olsun")
// ================================================================
// Eski küçük "Kişiyi Düzenle" penceresi yerine geniş bir kart: solda kişi
// bilgileri, sağda "Araç Listesi" (ana + ek TÜM araçlar tek tabloda; açıklama/
// plaka düzenleme, aktif-pasif, ana yap, silme, çoklu ekleme) ve "Saat/Gün
// Kısıtlaması" sekmeleri. Araç işlemleri ANINDA sunucuya kaydedilir (modalı
// kapatmadan, kişi formunu Kaydet'e basmadan); kişi bilgileri ve kısıtlama
// alttaki Kaydet ile gönderilir.
let _kartKisi = { id: null, plaka_no: "", ek_plakalar: [], duzenlenenPlakaId: null };

function _kartAnaPlakaYansit() {
  const hucre = document.getElementById("kartAnaPlakaHucre");
  if (hucre) hucre.textContent = document.getElementById("duzenlePlaka").value.trim() || "—";
}

async function kisiDuzenleAc(id) {
  let kisi;
  try {
    kisi = await apiCagir(`/kisiler/${id}`);
  } catch (e) {
    toastGoster("Kişi bilgisi açılamadı: " + e.message, "hata");
    return;
  }
  document.getElementById("duzenleId").value = kisi.id;
  document.getElementById("duzenleTip").value = kisi.tip;
  document.getElementById("duzenleAdSoyad").value = kisi.ad_soyad;
  document.getElementById("duzenlePlaka").value = kisi.plaka_no;
  document.getElementById("duzenleTelefon").value = kisi.telefon || "";
  document.getElementById("duzenleDaire").value = kisi.daire_departman || "";
  document.getElementById("duzenleAciklama").value = kisi.aciklama || "";
  document.getElementById("duzenleOtomatikNot").value = kisi.otomatik_not || "";
  document.getElementById("duzenleBitisTarihi").value = kisi.bitis_tarihi ? kisi.bitis_tarihi.slice(0, 16) : "";
  document.getElementById("duzenleSaatBaslangic").value = kisi.giris_saati_baslangic || "";
  document.getElementById("duzenleSaatBitis").value = kisi.giris_saati_bitis || "";
  const izinliGunler = (kisi.izin_verilen_gunler || "").split(",").map(g => g.trim()).filter(Boolean);
  document.querySelectorAll("#duzenleGunler input").forEach(c => { c.checked = izinliGunler.includes(c.value); });
  document.getElementById("duzenleSonuc").textContent = "";
  document.getElementById("duzenleYeniEkPlaka").value = "";
  document.getElementById("duzenleYeniEkAciklama").value = "";
  document.getElementById("duzenleEkPlakaSonuc").textContent = "";
  document.getElementById("kartBaslikAd").textContent = "· " + kisi.ad_soyad;
  const ist = [];
  if (kisi.ilk_gecis) ist.push(`İlk geçiş: ${tarihFormatla(kisi.ilk_gecis)}`);
  if (kisi.son_gecis) ist.push(`Son geçiş: ${tarihFormatla(kisi.son_gecis)}`);
  document.getElementById("kartIstatistik").textContent = ist.join(" · ");
  _kartKisi = { id: kisi.id, plaka_no: kisi.plaka_no, ek_plakalar: kisi.ek_plakalar || [], duzenlenenPlakaId: null };
  _kartAraclariCiz();
  duzenleZiyaretciAlanGoster();
  // Her açılışta ilk sekme (Araç Listesi) açık olsun.
  const ilkSekme = document.querySelector('#kisiDuzenleModal .kart-sekmeler .nav-link');
  if (ilkSekme && window.bootstrap) bootstrap.Tab.getOrCreateInstance(ilkSekme).show();
  bootstrap.Modal.getOrCreateInstance(document.getElementById("kisiDuzenleModal")).show();
}

async function kartGecisleriYukle() {
  const tbody = document.getElementById("kartGecisTablo");
  if (!tbody || !_kartKisi) return;
  tbody.innerHTML = '<tr><td colspan="4" class="text-muted small p-3">Yükleniyor…</td></tr>';
  const plakalar = [_kartKisi.plaka_no, ...(_kartKisi.ek_plakalar || []).map(p => p.plaka_no)].filter(Boolean);
  try {
    const listeler = await Promise.all(plakalar.slice(0, 6).map(p => apiCagir(`/kayitlar?plaka=${encodeURIComponent(p)}&limit=15`)));
    const kayitlar = listeler.flat().sort((a, b) => new Date(b.tarih_saat) - new Date(a.tarih_saat)).slice(0, 15);
    _kayitCacheBirlestir(kayitlar);
    tbody.innerHTML = kayitlar.map(k => `<tr role="button" tabindex="0" data-kart-kayit="${k.id}">
        <td class="text-nowrap">${escapeHtml(tarihFormatla(k.tarih_saat))}</td>
        <td class="fw-semibold text-nowrap">${escapeHtml(k.plaka_no)}</td>
        <td class="small">${escapeHtml(k.kamera_id || "-")} · ${k.yon === "giris" ? "Giriş" : "Çıkış"}</td>
        <td>${durumRozeti(k.yetki_durumu, k.kisi_tip_anlik, k.kisi_departman)}</td></tr>`).join("")
      || '<tr><td colspan="4" class="text-muted small p-3">Bu kişinin araçları için geçiş kaydı yok.</td></tr>';
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="4" class="text-danger small p-3">${escapeHtml(e.message)}</td></tr>`;
  }
}
document.getElementById("kartGecisSekme")?.addEventListener("shown.bs.tab", kartGecisleriYukle);
document.getElementById("kartGecisTablo")?.addEventListener("click", e => {
  const satir = e.target.closest("tr[data-kart-kayit]");
  if (!satir) return;
  // İki pencere üst üste açılmasın: önce kişi kartı kapanır, sonra geçiş ayrıntısı açılır.
  const kart = document.getElementById("kisiDuzenleModal");
  kart.addEventListener("hidden.bs.modal", () => olayDetayAc(Number(satir.dataset.kartKayit)), { once: true });
  bootstrap.Modal.getInstance(kart)?.hide();
});

function _kartAraclariCiz() {
  const tbody = document.getElementById("kartAracTablosu");
  if (!tbody) return;
  const yazabilir = rolYeterli("operatör");
  const ekler = _kartKisi.ek_plakalar || [];
  document.getElementById("kartAracSayisi").textContent = String(1 + ekler.length);
  const anaPlaka = document.getElementById("duzenlePlaka").value.trim() || _kartKisi.plaka_no;
  let html = `<tr class="table-light">
      <td>1</td>
      <td class="fw-bold" id="kartAnaPlakaHucre">${escapeHtml(anaPlaka)}</td>
      <td class="text-muted small">Ana araç</td>
      <td class="text-center"><span class="badge bg-success">Ana</span></td>
      <td class="text-end text-nowrap"><span class="text-muted small" title="Ana plakayı soldaki \"Ana Plaka\" alanından değiştirebilirsiniz">soldan düzenle</span></td>
    </tr>`;
  html += ekler.map((p, i) => {
    const sira = i + 2;
    if (yazabilir && _kartKisi.duzenlenenPlakaId === p.id) {
      return `<tr class="kart-arac-duzenleniyor">
        <td>${sira}</td>
        <td><input type="text" class="form-control form-control-sm" id="kartPlakaDuzenlePlaka" value="${escapeHtml(p.plaka_no)}" maxlength="15" autocomplete="off" onkeydown="if(event.key==='Enter'){event.preventDefault();kartPlakaKaydet(${p.id})}else if(event.key==='Escape'){event.preventDefault();kartPlakaDuzenleIptal()}"></td>
        <td><input type="text" class="form-control form-control-sm" id="kartPlakaDuzenleAciklama" value="${escapeHtml(p.aciklama || "")}" maxlength="100" autocomplete="off" onkeydown="if(event.key==='Enter'){event.preventDefault();kartPlakaKaydet(${p.id})}else if(event.key==='Escape'){event.preventDefault();kartPlakaDuzenleIptal()}"></td>
        <td></td>
        <td class="text-end text-nowrap">
          <button type="button" class="btn btn-sm btn-success" title="Kaydet" aria-label="Kaydet" onclick="kartPlakaKaydet(${p.id})"><i class="bi bi-check-lg"></i></button>
          <button type="button" class="btn btn-sm btn-outline-secondary" title="Vazgeç" aria-label="Vazgeç" onclick="kartPlakaDuzenleIptal()"><i class="bi bi-x-lg"></i></button>
        </td></tr>`;
    }
    const durum = yazabilir
      ? `<div class="form-check form-switch d-inline-block mb-0"><input class="form-check-input" type="checkbox" role="switch" ${p.aktif ? "checked" : ""} aria-label="Araç aktif" onchange="kartPlakaAktifDegistir(${p.id}, this.checked)"></div><span class="small ms-1 ${p.aktif ? "text-success" : "text-muted"}">${p.aktif ? "Aktif" : "Pasif"}</span>`
      : (p.aktif ? '<span class="badge bg-success">Aktif</span>' : '<span class="badge bg-secondary">Pasif</span>');
    const islem = yazabilir ? `
        <button type="button" class="btn btn-sm btn-outline-primary" title="Plakayı / açıklamayı düzenle" aria-label="Düzenle" onclick="kartPlakaDuzenle(${p.id})"><i class="bi bi-pencil"></i></button>
        <button type="button" class="btn btn-sm btn-outline-success" title="Bu aracı ANA araç yap" aria-label="Ana yap" onclick="kartPlakaAnaYap(${p.id})"><i class="bi bi-star"></i></button>
        <button type="button" class="btn btn-sm btn-outline-danger" title="Bu aracı kaldır" aria-label="Kaldır" onclick="kisiEkPlakaSil(${_kartKisi.id}, ${p.id})"><i class="bi bi-trash"></i></button>`
      : "";
    return `<tr class="${p.aktif ? "" : "kart-arac-pasif"}">
      <td>${sira}</td>
      <td class="fw-bold kart-arac-plaka">${escapeHtml(p.plaka_no)}</td>
      <td>${p.aciklama ? escapeHtml(p.aciklama) : '<span class="text-muted">-</span>'}</td>
      <td class="text-center text-nowrap">${durum}</td>
      <td class="text-end text-nowrap">${islem}</td>
    </tr>`;
  }).join("");
  if (!ekler.length) {
    html += `<tr><td colspan="5" class="text-center text-muted small py-2">Bu kişinin yalnızca ana aracı var. Aşağıdan ek araç ekleyebilirsiniz.</td></tr>`;
  }
  tbody.innerHTML = html;
}

// Sunucudaki güncel kişiyi çekip araç tablosunu ve listeyi tazeler; kişi
// formundaki (henüz kaydedilmemiş) alanlara DOKUNMAZ (ana plaka yalnızca
// `anaPlakayiFormaYaz` true ise -- "ana yap" sonrası -- güncellenir).
async function _kartKisiyiYenile(anaPlakayiFormaYaz = false) {
  const guncel = await apiCagir(`/kisiler/${_kartKisi.id}`);
  _kartKisi.plaka_no = guncel.plaka_no;
  _kartKisi.ek_plakalar = guncel.ek_plakalar || [];
  if (anaPlakayiFormaYaz) document.getElementById("duzenlePlaka").value = guncel.plaka_no;
  _kartAraclariCiz();
  kisileriYukle();
}

function _kartPlakalariAyir(metin) {
  // "34 ABC 1, 06 XYZ 2\n35 DEF 3" -> ["34 ABC 1", "06 XYZ 2", "35 DEF 3"]
  return String(metin || "").split(/[,;\n]+/).map(x => x.trim()).filter(Boolean);
}

async function kisiEkPlakaEkle() {
  const kisiId = document.getElementById("duzenleId").value;
  const girdi = document.getElementById("duzenleYeniEkPlaka");
  const aciklamaGirdi = document.getElementById("duzenleYeniEkAciklama");
  const sonuc = document.getElementById("duzenleEkPlakaSonuc");
  const btn = document.getElementById("duzenleEkPlakaEkleBtn");
  const plakalar = _kartPlakalariAyir(girdi.value);
  if (!plakalar.length) return;
  // Açıklama yalnızca TEK plaka eklenirken anlamlıdır (aynı açıklamayı
  // toplu eklenen birçok araca yazmak yanıltıcı olurdu).
  const aciklama = plakalar.length === 1 ? (aciklamaGirdi.value.trim() || null) : null;
  if (btn) btn.disabled = true;
  const eklenen = [], hatalar = [];
  for (const plaka of plakalar) {
    try {
      await apiCagir(`/kisiler/${kisiId}/plakalar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plaka_no: plaka, aciklama }),
      });
      eklenen.push(plaka);
    } catch (err) {
      hatalar.push(`${plaka}: ${err.message}`);
    }
  }
  try {
    if (eklenen.length) await _kartKisiyiYenile();
  } catch (err) {
    hatalar.push("Liste yenilenemedi: " + err.message);
  }
  // Hatalı plakalar kutuda KALIR (kullanıcı düzeltip tekrar deneyebilsin),
  // başarıyla eklenenler kutudan çıkarılır.
  girdi.value = plakalar.filter(p => !eklenen.includes(p)).join(", ");
  if (!hatalar.length) aciklamaGirdi.value = "";
  const parcalar = [];
  if (eklenen.length) parcalar.push(`<span class="text-success">${eklenen.length} araç eklendi.</span>`);
  hatalar.forEach(h => parcalar.push(`<span class="text-danger">${escapeHtml(h)}</span>`));
  sonuc.className = "small mt-1";
  sonuc.innerHTML = parcalar.join("<br>");
  if (btn) btn.disabled = false;
}

document.getElementById("duzenleYeniEkPlaka")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); kisiEkPlakaEkle(); }
});
document.getElementById("duzenleYeniEkAciklama")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); kisiEkPlakaEkle(); }
});

async function kisiEkPlakaSil(kisiId, plakaId) {
  if (!(await onayAl("Bu aracı (plakayı) kaldırmak istediğinize emin misiniz?"))) return;
  try {
    await apiCagir(`/kisiler/${kisiId}/plakalar/${plakaId}`, { method: "DELETE" });
    await _kartKisiyiYenile();
  } catch (err) {
    toastGoster(err.message, "hata");
  }
}

function kartPlakaDuzenle(plakaId) {
  _kartKisi.duzenlenenPlakaId = plakaId;
  _kartAraclariCiz();
  document.getElementById("kartPlakaDuzenlePlaka")?.focus();
}

function kartPlakaDuzenleIptal() {
  _kartKisi.duzenlenenPlakaId = null;
  _kartAraclariCiz();
}

async function kartPlakaKaydet(plakaId) {
  const plaka = document.getElementById("kartPlakaDuzenlePlaka").value.trim();
  const aciklama = document.getElementById("kartPlakaDuzenleAciklama").value.trim();
  if (!plaka) { toastGoster("Plaka boş olamaz.", "hata"); return; }
  try {
    await apiCagir(`/kisiler/${_kartKisi.id}/plakalar/${plakaId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      // Açıklama boşaltılırsa null gider (alan temizlenir).
      body: JSON.stringify({ plaka_no: plaka, aciklama: aciklama || null }),
    });
    _kartKisi.duzenlenenPlakaId = null;
    await _kartKisiyiYenile();
  } catch (err) {
    toastGoster(err.message, "hata");
  }
}

async function kartPlakaAktifDegistir(plakaId, aktif) {
  try {
    await apiCagir(`/kisiler/${_kartKisi.id}/plakalar/${plakaId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ aktif }),
    });
    await _kartKisiyiYenile();
  } catch (err) {
    toastGoster(err.message, "hata");
    // Başarısızsa anahtar yanlış konumda kalmasın.
    try { await _kartKisiyiYenile(); } catch (_) { _kartAraclariCiz(); }
  }
}

async function kartPlakaAnaYap(plakaId) {
  const p = (_kartKisi.ek_plakalar || []).find(x => x.id === plakaId);
  if (!p) return;
  const eskiAna = _kartKisi.plaka_no;
  const aciklamaUyarisi = p.aciklama
    ? ` ("${p.aciklama}" açıklaması, ana plakanın açıklaması tutulmadığı için silinecek.)`
    : "";
  if (!(await onayAl(`${p.plaka_no} ana araç olsun, ${eskiAna} ek araç listesine geçsin mi?${aciklamaUyarisi}`))) return;
  try {
    await apiCagir(`/kisiler/${_kartKisi.id}/plakalar/${plakaId}/ana-yap`, { method: "POST" });
    await _kartKisiyiYenile(true);
    toastGoster(`Ana araç: ${p.plaka_no}`, "basari");
  } catch (err) {
    toastGoster(err.message, "hata");
  }
}

document.getElementById("kisiDuzenleForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("duzenleId").value;
  const sonuc = document.getElementById("duzenleSonuc");
  const secilenGunler = [...document.querySelectorAll("#duzenleGunler input:checked")].map(c => c.value);
  const gövde = {
    ad_soyad: document.getElementById("duzenleAdSoyad").value,
    plaka_no: document.getElementById("duzenlePlaka").value,
    tip: document.getElementById("duzenleTip").value,
    telefon: document.getElementById("duzenleTelefon").value || null,
    daire_departman: document.getElementById("duzenleDaire").value || null,
    aciklama: document.getElementById("duzenleAciklama").value || null,
    otomatik_not: document.getElementById("duzenleOtomatikNot").value.trim() || null,
    bitis_tarihi: document.getElementById("duzenleBitisTarihi").value || null,
    giris_saati_baslangic: document.getElementById("duzenleSaatBaslangic").value || null,
    giris_saati_bitis: document.getElementById("duzenleSaatBitis").value || null,
    izin_verilen_gunler: secilenGunler.length ? secilenGunler.join(",") : null,
  };
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir(`/kisiler/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(gövde),
    });
    bootstrap.Modal.getInstance(document.getElementById("kisiDuzenleModal")).hide();
    kisileriYukle();
    panelYenile();
    toastGoster("Kişi güncellendi.", "basari");
  } catch (err) {
    sonuc.className = "small text-danger"; sonuc.textContent = err.message;
  } finally {
    if (btn) btn.disabled = false;
  }
});

// ---------------------- LED PANEL ----------------------

function ledModDegisti() {
  const mod = document.getElementById("ledMod").value;
  document.getElementById("ledSerialAlani").classList.toggle("d-none", mod !== "serial");
  document.getElementById("ledTcpAlani").classList.toggle("d-none", mod !== "tcp");
  document.getElementById("ledHuiduAlani").classList.toggle("d-none", mod !== "huidu");
}

// Huidu panelleri (2026-10-12): her panel kendi IP'si ve yalnızca seçili
// kameralardan gelen araçlarla (ör. NİZAMİYE paneli: nizamiye giriş/çıkış).
let _ledKameralari = [];

function ledHuiduPanelEkle(panel = {}) {
  const seciliKameralar = new Set(panel.kameralar || []);
  const kart = document.createElement("div");
  kart.className = "border rounded p-2 mb-2 led-huidu-panel";
  const kameraKutulari = _ledKameralari.length
    ? _ledKameralari.map(k => `
        <div class="form-check form-check-inline">
          <input class="form-check-input" type="checkbox" value="${escapeHtml(k.id)}" ${seciliKameralar.has(k.id) ? "checked" : ""}>
          <label class="form-check-label small">${escapeHtml(k.ad)}</label>
        </div>`).join("")
    : '<span class="small text-muted">Tanımlı kamera yok (tüm kameralar)</span>';
  kart.innerHTML = `
    <div class="row g-2 mb-1">
      <div class="col-4"><input type="text" class="form-control form-control-sm led-panel-ad" placeholder="Ad (ör. NİZAMİYE)"></div>
      <div class="col-5"><input type="text" class="form-control form-control-sm led-panel-host" placeholder="IP (ör. 172.17.1.224)"></div>
      <div class="col-2"><input type="number" class="form-control form-control-sm led-panel-port" placeholder="6101"></div>
      <div class="col-1 text-end"><button type="button" class="btn btn-sm btn-outline-danger" title="Paneli kaldır"><i class="bi bi-trash"></i></button></div>
    </div>
    <div class="led-panel-kameralar">${kameraKutulari}</div>`;
  kart.querySelector(".led-panel-ad").value = panel.ad || "";
  kart.querySelector(".led-panel-host").value = panel.host || "";
  kart.querySelector(".led-panel-port").value = panel.port || 6101;
  kart.querySelector("button").addEventListener("click", () => kart.remove());
  // Kayıtlı ama artık cameras.json'da olmayan kamera id'leri sessizce silinmesin.
  kart.dataset.bilinmeyenKameralar = JSON.stringify(
    [...seciliKameralar].filter(id => !_ledKameralari.some(k => k.id === id))
  );
  document.getElementById("ledHuiduPanelListesi").appendChild(kart);
}

function _ledHuiduPanelleriniTopla() {
  return [...document.querySelectorAll("#ledHuiduPanelListesi .led-huidu-panel")]
    .map(kart => ({
      ad: kart.querySelector(".led-panel-ad").value.trim(),
      host: kart.querySelector(".led-panel-host").value.trim(),
      port: parseInt(kart.querySelector(".led-panel-port").value) || 6101,
      kameralar: [
        ...[...kart.querySelectorAll(".led-panel-kameralar input:checked")].map(i => i.value),
        ...JSON.parse(kart.dataset.bilinmeyenKameralar || "[]"),
      ],
    }))
    .filter(p => p.host);
}

// ---------------------- LED PANEL KONTROLÜ (2026-12) ----------------------
let _ledPanelSon = [];
const _LED_DURUM = { cakisma: ["danger", "IP çakışması"], adres_yok: ["danger", "Adreste yok"], port_kapali: ["warning text-dark", "Yanıt vermiyor"] };
function _ledPanelDurumCiz(v) {
  const kart = document.getElementById("ledPanelDurumKart");
  if (!kart) return;
  kart.classList.toggle("d-none", !v.huidu);
  if (!v.huidu) return;
  const zaman = (iso) => iso ? new Date(iso).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" }) : "—";
  _ledPanelSon = v.paneller || [];
  document.getElementById("ledPanelDurumTablo").innerHTML = _ledPanelSon.map((p, i) => {
    // Elle kontrol alarm üretmez ama sorun bulduysa ve yazılamıyorsa rozet onu göstersin.
    const sorun = p.aktif_sorun || (p.ardisik_hata && _LED_DURUM[p.son_teshis?.durum] ? p.son_teshis.durum : null);
    const [renk, etiket] = sorun ? _LED_DURUM[sorun] || ["danger", "Sorun"]
      : p.ardisik_hata ? ["warning text-dark", `${p.ardisik_hata} hata`]
      : p.ayar_sorunu ? ["warning text-dark", "Ağ ayarı bozuk"] : p.son_basarili ? ["success", "Bağlı"] : ["secondary", "Bilinmiyor"];
    const t = p.son_teshis;
    // Kartın kendi bildirdiği ağ ayarı (HD2018'deki gibi); bozuksa sarı ve neden.
    const a = p.kart_ayari;
    const ayar = a ? `<div class="${p.ayar_sorunu ? "text-warning-emphasis fw-semibold" : "text-muted"}">IP ${escapeHtml(a.ip)} · maske ${escapeHtml(a.maske)} · ağ geçidi ${escapeHtml(a.ag_gecidi)}</div>
        ${p.ayar_sorunu ? `<div class="text-warning-emphasis"><i class="bi bi-exclamation-triangle"></i> ${escapeHtml(p.ayar_sorunu)}</div>` : ""}`
      : `<div class="text-muted">${p.kart_ayari_okunamadi ? "Ağ ayarı okunamadı (kart aramaya yanıt vermedi)" : "Ağ ayarı henüz okunmadı"}</div>`;
    // Ağ ayarını yaz (HD2018 > Ayarlar gibi): yalnız yönetici; sağlam ayar bilinmiyorsa kapalı.
    const sd = p.son_duzeltme;
    const duzeltme = (sd ? `<div class="${sd.durum === "basarili" ? "text-success" : "text-danger"}">${sd.neden === "otomatik" ? "Otomatik yazım" : "Ayar yazımı"} ${zaman(sd.zaman)}: ${escapeHtml(sd.mesaj)}</div>` : "")
      + (rolYeterli("yonetici") && a ? `<button type="button" class="btn btn-sm ${p.ayar_sorunu ? "btn-warning" : "btn-outline-secondary"} mt-1 led-ag-yaz" ${p.saglam_ayar && !p.duzeltiliyor ? "" : "disabled"}
          title="${p.saglam_ayar ? "" : "Kartın sağlam ayarı henüz okunmadı"}"
          onclick="ledAgAyariYaz(${i})">
          ${p.duzeltiliyor ? '<span class="spinner-border spinner-border-sm me-1"></span>Yazılıyor…' : '<i class="bi bi-pencil-square me-1"></i>Ağ ayarını yaz'}</button>` : "");
    return `<tr><td class="fw-semibold">${escapeHtml(p.ad || "—")}</td><td><code>${escapeHtml(p.host)}:${p.port}</code></td>
      <td><span class="badge bg-${renk}">${etiket}</span></td><td>${zaman(p.son_basarili)}</td>
      <td class="small"><div><code>${escapeHtml(p.kart_id || p.kimlik || "—")}</code></div><div class="text-muted">${escapeHtml(p.mac || "MAC henüz okunmadı")}</div>${ayar}${duzeltme}</td>
      <td class="small">${t ? `${zaman(t.zaman)}<div class="text-muted">${escapeHtml(t.mesaj)}</div>` : '<span class="text-muted">—</span>'}</td></tr>`;
  }).join("") || '<tr><td colspan="6" class="text-center text-muted py-3">Tanımlı panel yok</td></tr>';
}
async function ledPanelDurumuYukle() {
  try { _ledPanelDurumCiz(await apiCagir("/led/panel-durumu")); } catch (e) { /* LED modülü kapalı olabilir */ }
}
async function ledPanelKontrolEt() {
  const btn = document.getElementById("ledPanelKontrolBtn");
  btn.disabled = true; btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Kontrol ediliyor…';
  try { _ledPanelDurumCiz(await apiCagir("/led/panel-durumu/kontrol", { method: "POST" })); toastGoster("LED panelleri kontrol edildi", "basari"); }
  catch (e) { toastGoster(e.message, "hata"); }
  finally { btn.disabled = false; btn.innerHTML = '<i class="bi bi-arrow-repeat me-1"></i>Şimdi kontrol et'; }
}
async function ledAgAyariYaz(i) {
  const p = _ledPanelSon[i];
  if (!p || !p.saglam_ayar) return;
  if (!(await onayAl(`${p.ad || p.host} kartına şu ağ ayarı yazılsın mı? IP ${p.host}, maske ${p.saglam_ayar.maske}, ağ geçidi ${p.saglam_ayar.ag_gecidi}. `
    + "HD2018 > Ayarlar ile aynı komuttur; kart birkaç saniye ağdan çıkabilir. PTS sonra ayarı yeniden okuyup doğrular (10-30 sn)."))) return;
  toastGoster("Kartın ağ ayarı yazılıyor…", "bilgi");
  try {
    const v = await apiCagir("/led/panel-durumu/ag-ayari-yaz", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ host: p.host, port: p.port }),
    });
    _ledPanelDurumCiz(v);
    toastGoster(v.sonuc.mesaj, v.sonuc.durum === "basarili" ? "basari" : "hata");
  } catch (e) { toastGoster(e.message, "hata"); }
}
document.addEventListener("shown.bs.tab", (e) => {
  if (e.target?.dataset?.bsTarget === "#led-sekme") ledPanelDurumuYukle();
});

async function ledAyarlariYukle() {
  let ayarlar;
  try {
    ayarlar = await apiCagir("/led/ayarlar");
  } catch (e) {
    _yuklemeHatasi("LED ayarları", e);
    return;
  }
  document.getElementById("ledMod").value = ayarlar.led_mod;
  document.getElementById("ledSerialPort").value = ayarlar.serial_port;
  document.getElementById("ledBaudrate").value = ayarlar.serial_baudrate;
  document.getElementById("ledTcpHost").value = ayarlar.tcp_host;
  document.getElementById("ledTcpPort").value = ayarlar.tcp_port;
  try {
    _ledKameralari = await apiCagir("/kameralar");
  } catch (e) {
    _ledKameralari = [];
  }
  const paneller = (ayarlar.huidu_paneller || []).length
    ? ayarlar.huidu_paneller
    : [{ ad: "", host: ayarlar.huidu_host, port: ayarlar.huidu_port, kameralar: [] }];
  document.getElementById("ledHuiduPanelListesi").innerHTML = "";
  paneller.forEach(ledHuiduPanelEkle);
  document.getElementById("ledHuiduIkiBolge").checked = !!ayarlar.huidu_iki_bolge;
  document.getElementById("ledHuiduAgOtomatik").checked = !!ayarlar.huidu_ag_otomatik_duzelt;
  document.getElementById("ledHuiduGenislik").value = ayarlar.huidu_genislik;
  document.getElementById("ledHuiduBeklemeYazisi").value = ayarlar.huidu_bekleme_yazisi ?? "";
  document.getElementById("ledHuiduBeklemeYazisi2").value = ayarlar.huidu_bekleme_yazisi_2 ?? "";
  document.getElementById("ledHuiduMesajSuresi").value = ayarlar.huidu_mesaj_suresi;
  document.getElementById("ledHuiduYenileme").value = ayarlar.huidu_yenileme_sn ?? 10;
  ledModDegisti();
}

document.getElementById("ledForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const gövde = {
    led_mod: document.getElementById("ledMod").value,
    serial_port: document.getElementById("ledSerialPort").value,
    serial_baudrate: parseInt(document.getElementById("ledBaudrate").value) || 9600,
    tcp_host: document.getElementById("ledTcpHost").value,
    tcp_port: parseInt(document.getElementById("ledTcpPort").value) || 5000,
    huidu_paneller: _ledHuiduPanelleriniTopla(),
    huidu_iki_bolge: document.getElementById("ledHuiduIkiBolge").checked,
    huidu_ag_otomatik_duzelt: document.getElementById("ledHuiduAgOtomatik").checked,
    huidu_genislik: parseInt(document.getElementById("ledHuiduGenislik").value) || 64,
    huidu_bekleme_yazisi: document.getElementById("ledHuiduBeklemeYazisi").value.trim(),
    huidu_bekleme_yazisi_2: document.getElementById("ledHuiduBeklemeYazisi2").value.trim(),
    huidu_mesaj_suresi: Math.max(0, parseInt(document.getElementById("ledHuiduMesajSuresi").value) || 0),
    huidu_yenileme_sn: Math.max(0, parseInt(document.getElementById("ledHuiduYenileme").value) || 0),
  };
  // Eski tek-panel alanları ilk panelle aynı tutulur (panel listesi boşalırsa yedek).
  if (gövde.huidu_paneller.length) {
    gövde.huidu_host = gövde.huidu_paneller[0].host;
    gövde.huidu_port = gövde.huidu_paneller[0].port;
  }
  // DÜZELTME (2026-09-25, sistem taraması): bu form önceden hiç try/catch
  // içermiyordu -- PUT /led/ayarlar başarısız olursa (ör. geçersiz port),
  // gerçek hata mesajı hiçbir yere yazılmadan kayboluyordu; yalnızca
  // uygulamanın genel "Beklenmeyen bir arayüz hatası oluştu" toast'ı
  // görünüyordu, operatör asıl nedeni hiç göremiyordu. Ayrıca alert() de
  // (bkz. dosyanın başındaki toplu not) toastGoster'a taşındı.
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir("/led/ayarlar", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(gövde),
    });
    toastGoster("LED ayarları kaydedildi.", "basari");
  } catch (err) {
    toastGoster(err.message, "hata");
  } finally {
    if (btn) btn.disabled = false;
  }
});

async function ledTestGonder() {
  const mesaj = document.getElementById("ledTestMesaj").value;
  const sonucEl = document.getElementById("ledTestSonuc");
  try {
    const sonuc = await apiCagir(`/led/test?mesaj=${encodeURIComponent(mesaj)}`, { method: "POST" });
    sonucEl.innerHTML = sonuc.basarili
      ? `<div class="alert alert-success mb-0">Mesaj gönderildi: "${escapeHtml(sonuc.mesaj)}"</div>`
      : `<div class="alert alert-danger mb-0">Mesaj gönderilemedi. Ayarları ve bağlantıyı kontrol edin.</div>`;
  } catch (err) {
    // DÜZELTME (2026-09-25): bu fonksiyon da hiç try/catch içermiyordu --
    // istek başarısız olursa (ör. sunucuya hiç ulaşılamazsa) sonuç kutusu
    // hiç güncellenmiyor, işlemin sessizce hiçbir şey yapmadığı izlenimi
    // veriyordu.
    sonucEl.innerHTML = `<div class="alert alert-danger mb-0">${escapeHtml(err.message)}</div>`;
  }
}

// ---------------------- TEST KAYDI EKLE ----------------------

document.getElementById("testKayitForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const gövde = {
    plaka_no: document.getElementById("testPlaka").value,
    kamera_id: document.getElementById("testKamera").value,
    yon: document.getElementById("testYon").value,
  };
  // DÜZELTME (2026-09-25): diğer formlarla aynı çifte-gönderim koruması --
  // buton hızlıca iki kez tıklanırsa iki test kaydı oluşuyordu.
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    const kayit = await apiCagir("/kayitlar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(gövde),
    });
    document.getElementById("testSonuc").innerHTML = `
      <div class="alert alert-info">
        Kayıt oluşturuldu: <b>${escapeHtml(kayit.plaka_no)}</b> — Durum: ${durumRozeti(kayit.yetki_durumu, kayit.kisi_tip_anlik, kayit.kisi_departman)}
      </div>`;
    document.getElementById("testKayitForm").reset();
    panelYenile();
    sonGecislerYukle(false);
  } catch (err) {
    toastGoster("Hata: " + err.message, "hata");
  } finally {
    if (btn) btn.disabled = false;
  }
});

// ---------------------- BAŞLANGIÇ ----------------------

// 2026-09-25: bkz. dosyanın SSE bölümündeki _sseSonVeriZamani/_sseController
// notu -- "yenile desem de düzelmiyor, sayfayı f5 yapınca düzeldi" kök
// nedeninin düzeltmesi. Eskiden bu yedek polling YALNIZCA `!_sseAktif`
// şartına bakıyordu; ama `_sseAktif`, bağlantı FİİLEN ölse bile (zombi
// `reader.read()`) sonsuza dek `true` kalabiliyordu -- bu durumda ne gerçek
// zamanlı olaylar geliyordu ne de bu "yedek" polling hiç devreye giriyordu,
// sayfa kullanıcı elle F5 yapana kadar tamamen donuyordu. Artık her turda
// SSE'nin gerçekten canlı mı yoksa "görünüşte bağlı ama durgun" mu olduğu da
// ayrıca kontrol ediliyor; durgunsa bağlantı zorla kapatılıyor (bu, mevcut
// `.finally()` bloğunu tetikleyip normal yeniden bağlanma mantığını devreye
// sokar) VE bu turda yenileme de -- yeniden bağlanmayı beklemeden -- hemen
// çalıştırılıyor. Test edilebilirlik için (gerçek 15 sn'yi beklemeden)
// isimli, dışa açık bir fonksiyona çıkarıldı -- bkz.
// tests/test_frontend_rbac.py veya benzeri statik testler.
// 2026-09-25 (sistem taraması): "Panel yenileme aralığı (sn)" ayarı
// (`panel_yenileme_sn`) Ayarlar ekranında gösterilip kaydedilebiliyordu ama
// HİÇBİR YERDE kullanılmıyordu -- yedek polling aralığı burada 15 sn olarak
// sabit kodlanmıştı, ayarı değiştirmek hiçbir şeyi değiştirmiyordu (ölü
// ayar). Artık yedek yenileme (SSE koptuğunda/durgunlaştığında devreye giren
// Panel/Son Geçişler/Kayıtlar yenilemesi) bu ayara uyuyor. Zombi-SSE
// KONTROLÜ ise ayardan bağımsız olarak en geç 15 sn'de bir çalışmaya devam
// ediyor -- aksi halde ayar örn. 600 sn yapılırsa donmuş bir bağlantının
// fark edilmesi de 10 dakikaya çıkardı.
const _CANLI_KONTROL_MAKS_ARALIK_MS = 15000;
let _panelYenilemeAraligiMs = 15000;
let _sonYedekYenilemeZamani = 0;
let _canliKontrolZamanlayici = null;

function _panelYenilemeAraliginiUygula(sn) {
  const n = Number(sn);
  if (!Number.isFinite(n)) return;
  _panelYenilemeAraligiMs = Math.min(3600, Math.max(2, Math.round(n))) * 1000;
  if (_canliKontrolZamanlayici) clearInterval(_canliKontrolZamanlayici);
  _canliKontrolZamanlayici = setInterval(
    _canliYenilemeVeZombiSseKontrolu,
    Math.min(_panelYenilemeAraligiMs, _CANLI_KONTROL_MAKS_ARALIK_MS)
  );
}

function _canliYenilemeVeZombiSseKontrolu() {
  if (!sessionStorage.getItem("pts_token")) return;
  const sseDurgun = _sseAktif && _sseSonVeriZamani && (Date.now() - _sseSonVeriZamani > SSE_DURGUNLUK_ESIGI_MS);
  if (sseDurgun) {
    console.warn("SSE bağlantısı durgun görünüyor (uzun süredir veri yok), zorla yeniden bağlanılıyor.");
    try { _sseController?.abort(); } catch { }
  }
  // Durgun SSE tespit edildiği turda, ayar ne olursa olsun HEMEN yenile
  // (kullanıcı donmuş ekranı daha fazla beklememeli); yalnızca SSE hiç bağlı
  // değilken yapılan rutin yedek yenileme ayardaki aralığa uyar.
  const aralikDoldu = Date.now() - _sonYedekYenilemeZamani >= _panelYenilemeAraligiMs - 250;
  if (sseDurgun || (!_sseAktif && aralikDoldu)) {
    _sonYedekYenilemeZamani = Date.now();
    panelYenile();
    sonGecislerYukle(false);
    if (!_kayitlarFiltresiDuzenleniyorMu()) kayitlariYukle(false);
  }
}

authBaslat().then(() => {
  ziyaretciAlanGoster();
  // SSE bağlıysa VE gerçekten canlıysa (gerçek zamanlı olaylar zaten
  // Panel+Kayıtlar'ı tazeliyor, bkz. _sseKayitAl -> _canliBolumleriTazeleDebounce)
  // bu yedek polling'e gerek yok; SSE bağlı DEĞİLSE (bağlantı koptu/henüz
  // kurulmadıysa) YA DA yukarıdaki fonksiyonun tespit ettiği gibi durgunsa,
  // `panel_yenileme_sn` aralığında Panel/Kayıtlar/Son Geçişler otomatik
  // olarak yeniden yüklenir.
  // Varsayılanla başla; gerçek ayar, personel girişi tamamlanınca
  // uygulamaVerileriniYukle() -> _panelYenilemeAyariniYukle() ile okunur
  // (kayıtlı oturumla açılışta da, giriş formundan girişte de aynı yol).
  if (!_canliKontrolZamanlayici) _panelYenilemeAraliginiUygula(15);
});

async function _panelYenilemeAyariniYukle() {
  try {
    const ayarlar = await apiCagir("/sistem/ayarlar");
    if (ayarlar && ayarlar.panel_yenileme_sn != null) _panelYenilemeAraliginiUygula(ayarlar.panel_yenileme_sn);
  } catch (e) {
    console.warn("Panel yenileme aralığı okunamadı, varsayılan kullanılıyor:", e);
  }
}

// ================================================================
// TOAST BİLDİRİMLER
// ================================================================

// `tikla` (opsiyonel): verilirse toast'un gövdesi TIKLANABİLİR olur -- örn.
// bir geçiş bildirimine tıklanınca doğrudan o kaydın not/onay ekranını
// açmak için (bkz. _sseKayitAl, kullanıcı isteği: "bildirim geldiğinde son
// geçişler de olduğu gibi direkt olarak onun üstüne tıklayıp not ve onay
// ekranının açılmasını istiyorum", 2026-09-20). Kapatma (X) butonu, olay
// kabarcıklanmasını (bubbling) durdurarak tıklama işleyicisini TETİKLEMEZ.
function toastGoster(mesaj, tip = "bilgi", tikla = null) {
  const renkler = { bilgi: "bg-primary", basari: "bg-success", uyari: "bg-warning text-dark", hata: "bg-danger", kara: "bg-dark" };
  const id = "toast_" + Date.now();
  const govdeSinifi = "toast-body fw-semibold" + (tikla ? " toast-tiklanabilir" : "");
  const html = `<div id="${id}" class="toast align-items-center text-white ${renkler[tip] || "bg-primary"} border-0" role="alert" aria-live="assertive" data-bs-delay="5000">
    <div class="d-flex"><div class="${govdeSinifi}"${tikla ? ' style="cursor:pointer" title="Detayları görmek için tıklayın"' : ""}>${escapeHtml(mesaj)}</div>
    <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div></div>`;
  const kont = document.getElementById("toastKonteyneri");
  kont.insertAdjacentHTML("beforeend", html);
  const el = document.getElementById(id);
  const toastOrnegi = bootstrap.Toast.getOrCreateInstance(el);
  if (tikla) {
    el.querySelector(".toast-body").addEventListener("click", () => {
      tikla();
      toastOrnegi.hide();
    });
  }
  toastOrnegi.show();
  el.addEventListener("hidden.bs.toast", () => el.remove());
}

// ================================================================
// SSE — GERÇEK ZAMANLI PLAKA BİLDİRİMLERİ
// ================================================================

let _sseAktif = false;
let _sseYenidenBaglaSayaci = 0;
// 2026-09-25 kullanıcı geri bildirimi: "sistem hiç kapanmadan aktif bir
// şekilde çalışmaya devam etti fakat son geçişler ekranı akşam saatlerinde
// kalmış güncellenmemiş... yenile desem de düzelmiyor... sayfayı f5 yapınca
// düzeldi." KÖK NEDEN: tarayıcı sekmesi uzun süre açık kalırsa (özellikle
// bilgisayar uykuya girip çıktıktan veya kısa bir ağ kesintisinden sonra),
// aşağıdaki `_sseBaslatFetch`'in `reader.read()` çağrısı bazı tarayıcı/işletim
// sistemi senaryolarında ASLA sonuçlanmadan (ne hata verir ne tamamlanır)
// sonsuza dek askıda kalabiliyor -- alttaki TCP bağlantısı fiilen ölü ama
// tarayıcı bunu fark etmiyor. Bu durumda `_sseAktif` sonsuza dek `true`
// kalıyor: ne `.finally()` bloğu (yeniden bağlanma) çalışıyor, ne de
// aşağıdaki 15 sn'lik yedek polling (`!_sseAktif` şartına bağlı olduğu için)
// devreye giriyor -- sonuç: Panel/Kayıtlar/Son Geçişler'in TÜMÜ, kullanıcı
// sayfayı elle F5 ile yenileyene kadar donmuş kalıyor (uygulama içi "Yenile"
// düğmeleri de dahil -- onlar da AYNI zombi ağ yığınına düşen `fetch()`
// çağrıları kullanıyor). `_sseSonVeriZamani`, akıştan HERHANGİ bir veri
// (gerçek bir olay VEYA sunucunun 25 sn'de bir gönderdiği kalp atışı yorum
// satırı, bkz. main.py::sse_baglantisi) alındığında güncellenir;
// `_sseController`, o an aktif fetch'in AbortController'ıdır -- bu ikisi
// birlikte, aşağıdaki periyodik kontrolün "bağlantı GÖRÜNÜŞTE açık ama
// fiilen ölü" durumunu tespit edip ZORLA kapatabilmesini sağlar (bkz.
// _canliYenilemeVeZombiSseKontrolu).
let _sseSonVeriZamani = 0;
let _sseController = null;
const SSE_DURGUNLUK_ESIGI_MS = 70000; // sunucu en geç 25 sn'de bir veri gönderir; 70 sn'lik pay birkaç kaçırılan kalp atışına tolerans tanır

function sseBaslat() {
  const token = sessionStorage.getItem("pts_token");
  if (!token || _sseAktif) return;

  // NOT: Tarayıcının yerleşik EventSource API'si Authorization header'ı
  // desteklemez, bu yüzden burada KULLANILMIYOR — token'ı gerçekten taşıyan
  // ve akışı işleyen tek mekanizma aşağıdaki fetch tabanlı _sseBaslatFetch().
  // (Önceden burada kimliksiz bir `new EventSource(...)` de oluşturuluyordu;
  // backend'e header'sız gerçek bir istek atıp her seferinde 401 ile
  // reddediliyordu ve hiçbir yerde kullanılmıyordu — konsolu kirleten ölü
  // koddu, kaldırıldı.)
  _sseBaslatFetch(token);
}

function _sseBaslatFetch(token) {
  if (_sseAktif) return;
  _sseAktif = true;
  _sseSonVeriZamani = Date.now();
  _sseYenidenBaglaSayaci++;
  const baglanmaZamani = Date.now();

  const ctrl = new AbortController();
  _sseController = ctrl;
  fetch("/olaylar/sse", { headers: { Authorization: `Bearer ${token}` }, signal: ctrl.signal })
    .then(async (r) => {
      if (r.status === 401) {
        // Oturum süresi doldu -- yeniden bağlanmayı sonsuza dek denemek
        // yerine kullanıcıyı giriş ekranına yönlendir (bkz. _oturumSuresiDoldu).
        _oturumSuresiDoldu();
        throw new Error("Oturum süresi doldu");
      }
      if (!r.ok || !r.body) throw new Error("SSE bağlantısı kurulamadı");
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let tampon = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        // Gelen HER parça (gerçek bir olay ya da yalnızca kalp atışı yorum
        // satırı olsun) bağlantının hâlâ canlı olduğunun kanıtıdır -- bkz.
        // yukarıdaki _sseSonVeriZamani'nin docstring'i.
        _sseSonVeriZamani = Date.now();
        tampon += dec.decode(value, { stream: true });
        const satirlar = tampon.split("\n");
        tampon = satirlar.pop();
        let olay = "", veri = "";
        for (const satir of satirlar) {
          if (satir.startsWith("event: ")) olay = satir.slice(7).trim();
          else if (satir.startsWith("data: ")) veri = satir.slice(6).trim();
          else if (satir === "" && veri) {
            try {
              const nesne = JSON.parse(veri);
              if (olay === "kayit") _sseKayitAl(nesne);
            } catch { }
            olay = ""; veri = "";
          }
        }
      }
    })
    .catch(() => { })
    .finally(() => {
      _sseAktif = false;
      _sseController = null;
      // calistir.bat/calistir.sh'deki AYNI "en az 60 sn sorunsuz çalıştıysa
      // deneme sayacını sıfırla" mantığı: bağlantı yeterince uzun süre
      // sağlıklı kaldıysa bu KALICI bir sorun değildi (geçici bir ağ
      // kesintisiydi) -- sayaç sıfırlanır. Aksi halde, sistemin ömrü
      // boyunca yaşanmış TEK bir geçici kesinti bile üstel geri çekilmeyi
      // kalıcı olarak 5 dakikalık tavana kilitler; sonraki (bambaşka,
      // ilgisiz) bir kesintide bile yeniden bağlanmak gereksiz yere 5
      // dakikaya kadar sürer.
      if (Date.now() - baglanmaZamani >= 60000) {
        _sseYenidenBaglaSayaci = 0;
      }
      // Yeniden bağlan (max 5 dk bekleme)
      const bekleme = Math.min(2000 * Math.pow(1.5, _sseYenidenBaglaSayaci - 1), 300000);
      setTimeout(() => { if (sessionStorage.getItem("pts_token")) _sseBaslatFetch(sessionStorage.getItem("pts_token")); }, bekleme);
    });
}

function _sseKayitAl(kayit) {
  _sonListeDegisimi = Date.now();
  sonKayitlarCache.unshift(kayit);
  if (sonKayitlarCache.length > 500) sonKayitlarCache.pop();
  const kapiModu = document.body.classList.contains("kapi-modu");
  if (kapiModu && typeof kapiYeniKayit === "function") kapiYeniKayit(kayit);

  const tip = kayit.yetki_durumu === "yetkili" ? "basari"
    : kayit.yetki_durumu === "kara_liste" ? "kara"
    : "uyari";
  const yon = kayit.yon === "giris" ? "Giriş" : "Çıkış";
  // 2026-09-20 kullanıcı isteği (birebir): "bildirim geldiğinde son geçişler
  // de olduğu gibi direkt olarak onun üstüne tıklayıp not ve onay ekranının
  // açılmasını istiyorum" -- "Son Geçişler" panelindeki satırların davranışı
  // (olayDetayAc(id)) burada da aynen uygulanıyor.
  // Kapı Modu'nda yeni geçiş zaten büyük kartta görünür; ayrıca bildirim balonu çıkmaz.
  if (!kapiModu) toastGoster(`${kayit.plaka_no} · ${yon} · ${kayit.kamera_id}`, tip, () => olayDetayAc(kayit.id));

  // Panel'deki canlı olay listesini anlık güncelle (sıfır gecikmeli ilk his)
  const canliOlaylar = document.getElementById("canliOlaylar");
  if (canliOlaylar) {
    // _canliOlayHtml: panelYenile() ile BİREBİR aynı satır biçimi (bkz. o
    // fonksiyonun tanımındaki 2026-09-24/2026-09-27 tarihli notlar).
    canliOlaylar.insertAdjacentHTML("afterbegin", _canliOlayHtml(kayit));
    korumaliGorselleriYukle(canliOlaylar);
    // 8'den fazla satır varsa sonuncuları kaldır
    const satirlar = canliOlaylar.querySelectorAll(".event-button");
    if (satirlar.length > 8) satirlar[satirlar.length - 1].remove();
  }

  // Yenileme zamanını güncelle
  const el = document.getElementById("canliYenileme");
  if (el) el.textContent = new Date().toLocaleTimeString("tr-TR");

  // Kullanıcı hiçbir şey yapmadan Panel VE Kayıtlar bölümlerinin kendiliğinden
  // tazelenmesi isteniyor (araç girişi/çıkışı olduğunda) -- yukarıdaki anlık
  // DOM yaması sadece "canlı olaylar" listesini ve toast'u günceller; panel
  // sayaçları (toplam/bugünkü/yetkisiz/araç içeride/kara liste vb.) ve
  // Kayıtlar sekmesindeki tam tablo bundan etkilenmez. Bu yüzden her SSE
  // olayında ikisini de arka planda tam olarak yeniden yüklüyoruz.
  _canliBolumleriTazeleDebounce();
}

// Aynı anda birden fazla araç geçtiğinde (art arda gelen SSE olaylarında)
// panel+kayıtlar'ı her olay için ayrı ayrı değil, kısa bir pencerede TEK
// seferde tazelemek için debounce edilir -- gereksiz API isteği yığılmasını
// önler.
let _canliYenilemeZamanlayici = null;
function _canliBolumleriTazeleDebounce() {
  if (_canliYenilemeZamanlayici) return;
  _canliYenilemeZamanlayici = setTimeout(async () => {
    _canliYenilemeZamanlayici = null;
    try { await panelYenile(); } catch (e) { console.error("Panel otomatik yenileme hatası:", e); }
    try { await sonGecislerYukle(false); } catch (e) { console.error("Son Geçişler otomatik yenileme hatası:", e); }
    if (!_kayitlarFiltresiDuzenleniyorMu()) {
      try { await kayitlariYukle(false); } catch (e) { console.error("Kayıtlar otomatik yenileme hatası:", e); }
    }
    _sonListeDegisimi = Date.now();
  }, 400);
}

// ================================================================
// DASHBOARD GRAFİKLERİ (Chart.js)
// ================================================================

let _gunlukGrafik = null;
let _yetkiPie = null;
let _saatlikGrafik = null;

async function grafikYukle() {
  const gun = document.getElementById("grafikGunSec")?.value || 7;
  try {
    const veri = await apiCagir(`/kayitlar/grafik?gun=${gun}`);
    _gunlukGrafigCiz(veri.gunluk);
    _yetkiPieCiz(veri.yetki_dagilimi);
    _saatlikGrafigCiz(veri.saatlik);
    _sorunluPlakalariCiz(veri.en_sik_sorunlu_plakalar);
  } catch (e) { _yuklemeHatasi("Grafik", e); }
}

// 2026-09-26 kullanıcı isteği ("görsel istatistik panosu"): saat 0-23 için
// geçiş yoğunluğu -- ör. "gece yarısından sonra çok geçiş var mı" ya da
// "vardiya değişim saatinde yoğunluk artıyor mu" gibi soruların panelde tek
// bakışta cevaplanması için (önceden yalnızca günlük toplamlar vardı).
function _saatlikGrafigCiz(saatlik) {
  if (_saatlikGrafik) _saatlikGrafik.destroy();
  const ctx = document.getElementById("saatlikGrafik");
  if (!ctx || !Array.isArray(saatlik)) return;
  const etiketler = Array.from({ length: 24 }, (_, s) => `${String(s).padStart(2, "0")}:00`);
  _saatlikGrafik = new Chart(ctx, {
    type: "bar",
    data: {
      labels: etiketler,
      datasets: [{ label: "Geçiş sayısı", data: saatlik, backgroundColor: "#6ea8fe55", borderColor: "#6ea8fe", borderWidth: 1 }],
    },
    options: {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
    },
  });
}

// Aynı kullanıcı isteği: "hangi plakalar tekrar tekrar yetkisiz/kara liste
// denemesi yapıyor" sorusu önceden yalnızca plaka plaka aratılarak
// (plakaAnalizAc) bulunabiliyordu -- artık dashboard'da doğrudan görünür,
// tıklanınca aynı analiz ekranı açılır (mevcut fonksiyon yeniden kullanıldı).
function _sorunluPlakalariCiz(liste) {
  const el = document.getElementById("sorunluPlakaTablo");
  if (!el) return;
  if (!Array.isArray(liste) || liste.length === 0) {
    el.innerHTML = '<tr><td class="text-muted p-3">Seçili aralıkta tekrarlı yetkisiz/engellenen plaka yok.</td></tr>';
    return;
  }
  el.innerHTML = liste.map(p => `
    <tr style="cursor:pointer" onclick="plakaAnalizAc('${p.plaka_no.replace(/'/g, "\\'")}')">
      <td class="fw-bold">${p.plaka_no}</td>
      <td class="text-end text-danger">${p.sayi} kez</td>
    </tr>`).join("");
}

function _gunlukGrafigCiz(gunluk) {
  const etiketler = Object.keys(gunluk).sort();
  const toplam = etiketler.map(g => gunluk[g].toplam);
  const yetkili = etiketler.map(g => gunluk[g].yetkili);
  const yetkisiz = etiketler.map(g => gunluk[g].yetkisiz + (gunluk[g].kara_liste || 0));

  if (_gunlukGrafik) _gunlukGrafik.destroy();
  const ctx = document.getElementById("gunlukGrafik");
  if (!ctx) return;
  _gunlukGrafik = new Chart(ctx, {
    type: "bar",
    data: {
      labels: etiketler.map(g => g.slice(5)),
      datasets: [
        { label: "Toplam", data: toplam, backgroundColor: "#6ea8fe55", borderColor: "#6ea8fe", borderWidth: 1 },
        { label: "Personel", data: yetkili, backgroundColor: "#75b79855", borderColor: "#75b798", borderWidth: 1 },
        { label: "Ziyaretçi/Engel", data: yetkisiz, backgroundColor: "#ea868f55", borderColor: "#ea868f", borderWidth: 1 },
      ],
    },
    options: { responsive: true, plugins: { legend: { position: "top" } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
  });
}

function _yetkiPieCiz(dagilim) {
  if (_yetkiPie) _yetkiPie.destroy();
  const ctx = document.getElementById("yetkiPie");
  if (!ctx) return;
  _yetkiPie = new Chart(ctx, {
    type: "doughnut",
    data: {
      labels: ["Personel", "Ziyaretçi", "Kara Liste", "Süresi Dolmuş"],
      datasets: [{ data: [dagilim.yetkili, dagilim.yetkisiz, dagilim.kara_liste, dagilim.suresi_dolmus], backgroundColor: ["#75b798", "#ea868f", "#343a40", "#ffc107"] }],
    },
    options: { responsive: true, plugins: { legend: { position: "bottom" } } },
  });
}

// ================================================================
// PLAKA ANALİZİ
// ================================================================

async function plakaAnalizAc(plaka) {
  document.getElementById("analizPlaka").textContent = plaka;
  document.getElementById("analizIcerik").innerHTML = '<div class="text-center py-4"><div class="spinner-border"></div></div>';
  bootstrap.Modal.getOrCreateInstance(document.getElementById("plakaAnalizModal")).show();
  try {
    const v = await apiCagir(`/kayitlar/analiz/${encodeURIComponent(plaka)}`);
    // "Kayıtlar" tablosundaki düzenle/sil butonları (kayitDuzenleAc/kayitSil)
    // aynen bu ekranda da tekrar kullanılıyor; onlar sonKayitlarCache üzerinden
    // çalıştığı için burada gösterilen kayıtlar da önbelleğe eklenir/güncellenir.
    sonKayitlarCache = [...sonKayitlarCache.filter(k => !v.son_kayitlar.find(n => n.id === k.id)), ...v.son_kayitlar];
    const karaRozet = v.kara_listesinde
      ? `<span class="badge bg-danger ms-2">KARA LİSTEDE</span>`
      : `<span class="badge bg-success ms-2">Temiz</span>`;
    const kisiBlok = v.kisi
      ? `<div class="alert alert-success py-2 mb-3"><b>${escapeHtml(v.kisi.ad_soyad)}</b> · ${escapeHtml(v.kisi.tip)} ${v.kisi.telefon ? " · " + escapeHtml(v.kisi.telefon) : ""}</div>`
      : `<div class="alert alert-warning py-2 mb-3">Sistemde kayıtlı kişi yok</div>`;
    const satirlar = v.son_kayitlar.map(k => `
      <tr>
        <td>${k.goruntu_yolu ? `<img class="thumb" data-goruntu-yolu="${escapeHtml(k.goruntu_yolu)}" role="button" tabindex="0" alt="Geçiş görseli, büyütmek için tıklayın veya Enter'a basın">` : '<span class="text-muted small">-</span>'}</td>
        <td>${tarihFormatla(k.tarih_saat)}</td>
        <td>${k.yon === "giris" ? "Giriş" : "Çıkış"}</td>
        <td>${escapeHtml(k.kamera_id)}</td>
        <td>${durumRozeti(k.yetki_durumu, k.kisi_tip_anlik, k.kisi_departman)}</td>
        <td class="small">${kayitIsimGoster(k)}</td>
        <td>${k.vardiya_adi ? `<span class="badge bg-info text-dark">${escapeHtml(k.vardiya_adi)}</span>` : '<span class="text-muted small">-</span>'}</td>
        <td>${dogrulamaRozeti(k.dogrulama_kare_sayisi, k.farkli_okuma_sayisi, k.kamera_okumasi, k.sonradan_aktarildi)}</td>
        <td class="small">${k.manuel_giris ? '<span class="badge bg-secondary d-block mb-1">Manuel</span>' : ""}${k.not_metni ? escapeHtml(k.not_metni) : (k.manuel_giris ? "" : '<span class="text-muted">-</span>')}</td>
        <td class="text-nowrap">
          ${rolYeterli("operatör") ? `<button class="btn btn-sm btn-outline-primary" onclick="kayitDuzenleAc(${k.id})" title="Kaydı düzenle" aria-label="Kaydı düzenle"><i class="bi bi-pencil"></i></button>` : ""}
          ${rolYeterli("yonetici") ? `<button class="btn btn-sm btn-outline-secondary ms-1" onclick="kayitSil(${k.id})" title="Kaydı sil" aria-label="Kaydı sil"><i class="bi bi-trash"></i></button>` : ""}
        </td>
      </tr>`).join("");
    document.getElementById("analizIcerik").innerHTML = `
      <div class="d-flex gap-3 mb-3 flex-wrap">
        <div class="stat-card card flex-fill text-center py-2"><div class="text-muted small">Toplam Geçiş</div><div class="fs-3 fw-bold">${v.toplam_gecis}</div></div>
        <div class="stat-card card flex-fill text-center py-2"><div class="text-muted small">Son Geçiş</div><div class="small">${v.son_gecis ? tarihFormatla(v.son_gecis) : "—"}</div></div>
        <div class="stat-card card flex-fill text-center py-2"><div class="text-muted small">Kara Liste</div>${karaRozet}</div>
      </div>
      ${kisiBlok}
      ${v.kara_sebep ? `<div class="alert alert-danger py-2 mb-3">Engel sebebi: ${escapeHtml(v.kara_sebep)}</div>` : ""}
      <div class="table-responsive">
        <table class="table table-sm align-middle">
          <thead class="table-light"><tr><th>Görsel</th><th>Tarih/Saat</th><th>Yön</th><th>Kamera</th><th>Durum</th><th>İsim</th><th>Vardiya</th><th title="Bu okuma kaç farklı karede doğrulandı">Doğrulama</th><th>Not</th><th></th></tr></thead>
          <tbody>${satirlar || "<tr><td colspan='10' class='text-center text-muted'>Kayıt yok</td></tr>"}</tbody>
        </table>
      </div>
      <div class="d-flex gap-2 mt-2 flex-wrap">
        ${!v.kara_listesinde ? `<button class="btn btn-sm btn-danger" data-kara-ekle="${escapeHtml(v.plaka_no)}">Kara Listeye Ekle</button>` : ""}
        ${rolYeterli("operatör") ? `<button class="btn btn-sm btn-outline-primary" type="button" data-bs-toggle="collapse" data-bs-target="#analizManuelForm">+ Manuel Kayıt Ekle</button>` : ""}
      </div>
      ${rolYeterli("operatör") ? `
      <div class="collapse mt-2" id="analizManuelForm">
        <form id="analizManuelKayitForm" class="card card-body py-2">
          <div class="row g-2 align-items-end">
            <div class="col-auto">
              <label class="form-label small mb-0">Yön</label>
              <select id="analizManuelYon" class="form-select form-select-sm">
                <option value="giris">Giriş</option>
                <option value="cikis">Çıkış</option>
              </select>
            </div>
            <div class="col">
              <label class="form-label small mb-0">Not</label>
              <input type="text" id="analizManuelNot" class="form-control form-control-sm" value="${escapeHtml(v.son_not_onerisi || "")}" placeholder="örn. teslimat aracı, güvenlik onayıyla alındı" maxlength="500">
            </div>
            <div class="col-auto">
              <button type="submit" class="btn btn-sm btn-primary">Kaydı Ekle</button>
            </div>
          </div>
          <div id="analizManuelSonuc" class="small mt-1"></div>
        </form>
      </div>` : ""}`;
    korumaliGorselleriYukle(document.getElementById("analizIcerik"));
    document.getElementById("analizManuelKayitForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const sonuc = document.getElementById("analizManuelSonuc");
      try {
        // Bu ekrandan eklenen kayıtlar, görevlinin bir aracı elle içeri/dışarı
        // aldığı durumlar için: gerçek kamera pipeline'ından gelmediği kamera_id
        // ile ayırt edilsin ve manuel_giris=True bayrağıyla panelde "Manuel"
        // etiketiyle işaretlensin diye backend/main.py::kayit_ekle_manuel
        // çağrılıyor (görsel yok, güven skoru yok -- test kaydı formuyla aynı uç).
        await apiCagir("/kayitlar", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            plaka_no: v.plaka_no,
            kamera_id: "PANEL-MANUEL",
            yon: document.getElementById("analizManuelYon").value,
            not_metni: document.getElementById("analizManuelNot").value || null,
          }),
        });
        panelYenile();
        sonGecislerYukle(false);
        kayitlariYukle(false);
        plakaAnalizAc(v.plaka_no);
      } catch (err) {
        sonuc.className = "small text-danger mt-1"; sonuc.textContent = err.message;
      }
    });
  } catch (e) {
    document.getElementById("analizIcerik").innerHTML = `<div class="alert alert-danger">${escapeHtml(e.message)}</div>`;
  }
}

// ================================================================
// KARA LİSTE
// ================================================================

async function karaListesiYukle() {
  try {
    const liste = await apiCagir("/kara-listesi");
    const el = document.getElementById("karaListeTablo");
    if (!el) return;
    el.innerHTML = liste.map(k => `<tr>
      <td class="fw-bold"><button class="plate-link" data-plaka-analiz="${escapeHtml(k.plaka_no)}">${escapeHtml(k.plaka_no)}</button></td>
      <td>${escapeHtml(k.sebep) || "<span class='text-muted'>-</span>"}</td>
      <td>${escapeHtml(k.ekleyen) || "-"}</td>
      <td class="small text-muted">${tarihFormatla(k.olusturma_tarihi)}</td>
      <td>${rolYeterli("operatör") ? `<button class="btn btn-sm btn-outline-success" onclick="karaListedenCikar(${k.id})" title="Listeden çıkar"><i class="bi bi-check-circle"></i></button>` : '<span class="text-muted small">-</span>'}</td>
    </tr>`).join("") || `<tr><td colspan="5" class="text-center text-muted py-3">Kara listede kayıt yok</td></tr>`;
  } catch (e) { _yuklemeHatasi("Kara liste", e); }
}

document.getElementById("karaListeForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("karaListeSonuc");
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir("/kara-listesi", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ plaka_no: document.getElementById("karaPlaka").value, sebep: document.getElementById("karaSebep").value || null }) });
    sonuc.className = "small mt-2 text-success"; sonuc.textContent = "Araç kara listeye eklendi.";
    e.target.reset(); karaListesiYukle(); panelYenile();
  } catch (err) { sonuc.className = "small mt-2 text-danger"; sonuc.textContent = err.message; }
  finally { if (btn) btn.disabled = false; }
});

async function karaListedenCikar(id) {
  if (!(await onayAl("Bu aracı kara listeden çıkarmak istiyor musunuz?"))) return;
  try {
    await apiCagir(`/kara-listesi/${id}`, { method: "DELETE" });
    karaListesiYukle(); panelYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

function karaListeyeEkleModal(plaka) {
  bootstrap.Modal.getInstance(document.getElementById("plakaAnalizModal"))?.hide();
  document.getElementById("karaPlaka").value = plaka;
  sekmeAc("#karaliste-sekme");
  eklePaneliAc("#karaliste-sekme");
}

// ================================================================
// BARİYER KONTROLÜ
// ================================================================

function bariyerModDegisti() {
  const mod = document.getElementById("bariyerMod").value;
  document.getElementById("bariyerHttpAlani").classList.toggle("d-none", mod !== "http");
}

let _bariyerlerCache = [];

async function bariyerleriYukle() {
  try {
    const bariyerler = await apiCagir("/bariyer/ayarlar");
    _bariyerlerCache = bariyerler;
    const el = document.getElementById("bariyerTablo");
    if (!el) return;
    el.innerHTML = bariyerler.map(b => `<tr>
      <td><strong>${escapeHtml(b.ad)}</strong></td>
      <td><span class="badge bg-secondary">${escapeHtml(b.mod)}</span></td>
      <td class="text-muted small text-truncate" style="max-width:150px">${escapeHtml(b.http_url || "-")}</td>
      <td>${b.auto_ac
        ? '<span class="badge bg-success">Açık</span>'
        : '<span class="badge bg-secondary">Kapalı</span>'}</td>
      <td>
        ${rolYeterli("operatör") ? `
        <button class="btn btn-sm btn-success" onclick="bariyerAc(${b.id})" title="Bariyeri aç"><i class="bi bi-unlock-fill"></i> Aç</button>
        <button class="btn btn-sm btn-outline-secondary ms-1" onclick="bariyerDuzenleAc(${b.id})" title="Ayarları düzenle"><i class="bi bi-pencil-square"></i></button>
        <button class="btn btn-sm btn-outline-danger ms-1" onclick="bariyerSil(${b.id})"><i class="bi bi-trash"></i></button>
        ` : '<span class="text-muted small">-</span>'}
      </td>
    </tr>`).join("") || `<tr><td colspan="5" class="text-center text-muted py-3">Bariyer tanımlanmadı</td></tr>`;
  } catch (e) { _yuklemeHatasi("Bariyer listesi", e); }
}

document.getElementById("bariyerForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("bariyerSonuc");
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;  // çift gönderimi önle (bkz. kameraAdDuzenle'deki aynı desen)
  try {
    await apiCagir("/bariyer/ayarlar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      ad: document.getElementById("bariyerAd").value,
      mod: document.getElementById("bariyerMod").value,
      http_url: document.getElementById("bariyerUrl").value || null,
      http_metot: document.getElementById("bariyerMetot").value,
      http_govde: document.getElementById("bariyerGovde").value || null,
      auto_ac: document.getElementById("bariyerAutoAc").checked,
    })});
    sonuc.className = "small mt-2 text-success"; sonuc.textContent = "Bariyer kaydedildi.";
    e.target.reset(); bariyerleriYukle();
  } catch (err) {
    sonuc.className = "small mt-2 text-danger"; sonuc.textContent = err.message;
  } finally {
    if (btn) btn.disabled = false;
  }
});

// DÜZELTME (2026-09-25, sistem taraması): bariyer_ekle'nin isteğin "auto_ac"
// alanını hiç okumaması (bkz. main.py'deki docstring) yüzünden, panelde
// "Yetkili araç girişinde otomatik aç" kutusunu işaretlemenin ÖNCEDEN HİÇBİR
// ETKİSİ yoktu -- yeni eklenen bariyer her zaman auto_ac=False ile
// oluşuyordu. Backend artık bu alanı okuyor VE var olan bir bariyeri
// silmeden düzenleyebilmek için PATCH /bariyer/ayarlar/{id} eklendi; bu
// düzenleme penceresi o uç noktayı kullanır.
function bariyerDuzenleModDegisti() {
  const mod = document.getElementById("bariyerDuzenleMod").value;
  document.getElementById("bariyerDuzenleHttpAlani").classList.toggle("d-none", mod !== "http");
}

let _bariyerDuzenleId = null;

function bariyerDuzenleAc(id) {
  const bariyer = (_bariyerlerCache || []).find(b => b.id === id);
  if (!bariyer) return;
  _bariyerDuzenleId = id;
  document.getElementById("bariyerDuzenleAd").value = bariyer.ad || "";
  document.getElementById("bariyerDuzenleMod").value = bariyer.mod === "http" ? "http" : "simulate";
  document.getElementById("bariyerDuzenleUrl").value = bariyer.http_url || "";
  document.getElementById("bariyerDuzenleMetot").value = bariyer.http_metot || "GET";
  document.getElementById("bariyerDuzenleGovde").value = bariyer.http_govde || "";
  document.getElementById("bariyerDuzenleAutoAc").checked = !!bariyer.auto_ac;
  bariyerDuzenleModDegisti();
  document.getElementById("bariyerDuzenleSonuc").textContent = "";
  bootstrap.Modal.getOrCreateInstance(document.getElementById("bariyerDuzenleModal")).show();
}

document.getElementById("bariyerDuzenleKaydetBtn")?.addEventListener("click", async () => {
  const sonuc = document.getElementById("bariyerDuzenleSonuc");
  const btn = document.getElementById("bariyerDuzenleKaydetBtn");
  btn.disabled = true;
  sonuc.className = "small mt-2";
  sonuc.textContent = "Kaydediliyor...";
  try {
    const mod = document.getElementById("bariyerDuzenleMod").value;
    await apiCagir(`/bariyer/ayarlar/${_bariyerDuzenleId}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ad: document.getElementById("bariyerDuzenleAd").value,
        mod,
        http_url: mod === "http" ? (document.getElementById("bariyerDuzenleUrl").value || null) : null,
        http_metot: document.getElementById("bariyerDuzenleMetot").value,
        http_govde: document.getElementById("bariyerDuzenleGovde").value || null,
        auto_ac: document.getElementById("bariyerDuzenleAutoAc").checked,
      }),
    });
    toastGoster("Bariyer ayarları güncellendi.", "basari");
    bootstrap.Modal.getInstance(document.getElementById("bariyerDuzenleModal"))?.hide();
    bariyerleriYukle();
  } catch (err) {
    sonuc.className = "small mt-2 text-danger";
    sonuc.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
});

// DÜZELTME (2026-09-25): bu buton fiziksel bariyer donanımına açma komutu
// gönderiyor -- hızlı art arda iki tıklama, aynı bariyere iki ayrı "aç"
// komutu göndermek anlamına gelebilir. Aynı bariyer için istek devam
// ederken yeni bir isteğin gitmesini engelliyoruz (id başına, böylece
// farklı bariyerler birbirini bloklamaz).
const _bariyerAcimaDevamEden = new Set();

async function bariyerAc(id) {
  if (_bariyerAcimaDevamEden.has(id)) return;
  _bariyerAcimaDevamEden.add(id);
  try {
    const r = await apiCagir(`/bariyer/${id}/ac`, { method: "POST" });
    toastGoster(r.mesaj, "basari");
  } catch (e) { toastGoster(e.message, "hata"); }
  finally { _bariyerAcimaDevamEden.delete(id); }
}

async function bariyerSil(id) {
  if (!(await onayAl("Bu bariyer kaydını silmek istiyor musunuz? Bu bariyere bağlı erişim noktaları varsa bariyersiz kalır."))) return;
  try {
    const r = await apiCagir(`/bariyer/ayarlar/${id}`, { method: "DELETE" });
    toastGoster(r?.mesaj || "Bariyer silindi", "basari");
    bariyerleriYukle();
    // Erişim noktası tablosu bariyer adını gösteriyor -- bağlantısı
    // kaldırılan noktalar da hemen güncel görünsün.
    if (r?.baglantisi_kaldirilan_nokta_sayisi) noktalariYukle();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

// ================================================================
// SİTE / ERİŞİM NOKTASI YÖNETİMİ
// ================================================================

let _siteCache = [];

async function siteleriYukle() {
  try {
    const siteler = await apiCagir("/siteler");
    _siteCache = siteler;
    const tbody = document.getElementById("sitelerTablo");
    if (tbody) {
      tbody.innerHTML = siteler.map(s => `<tr>
        <td><strong>${escapeHtml(s.ad)}</strong></td>
        <td class="text-muted small">${escapeHtml(s.aciklama) || "-"}</td>
        <td>${rolYeterli("yonetici") ? `<button class="btn btn-sm btn-outline-danger" onclick="siteSil(${s.id})" title="Sil"><i class="bi bi-trash"></i></button>` : '<span class="text-muted small">-</span>'}</td>
      </tr>`).join("") || `<tr><td colspan="3" class="text-center text-muted py-3">Henüz site tanımlanmadı</td></tr>`;
    }
    const secim = document.getElementById("noktaSiteId");
    if (secim) {
      const oncekiDeger = secim.value;
      secim.innerHTML = siteler.map(s => `<option value="${s.id}">${escapeHtml(s.ad)}</option>`).join("") || '<option value="">- Önce bir site ekleyin -</option>';
      if (oncekiDeger && siteler.some(s => String(s.id) === oncekiDeger)) secim.value = oncekiDeger;
    }
  } catch (e) { _yuklemeHatasi("Site listesi", e); }
}

document.getElementById("siteForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("siteSonuc");
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir("/siteler", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      ad: document.getElementById("siteAd").value,
      aciklama: document.getElementById("siteAciklama").value || null,
    })});
    sonuc.className = "small mt-3 text-success"; sonuc.textContent = "Site kaydedildi.";
    e.target.reset(); siteleriYukle();
  } catch (err) { sonuc.className = "small mt-3 text-danger"; sonuc.textContent = err.message; }
  finally { if (btn) btn.disabled = false; }
});

async function siteSil(id) {
  if (!(await onayAl("Bu siteyi ve bağlı tüm erişim noktalarını silmek istiyor musunuz?"))) return;
  try {
    await apiCagir(`/siteler/${id}`, { method: "DELETE" });
    siteleriYukle(); noktalariYukle();
  } catch (err) { toastGoster(err.message, "hata"); }
}

async function _kameraSecenekleriniDoldur() {
  const secim = document.getElementById("noktaKameraId");
  if (!secim) return;
  try {
    const kameralar = await apiCagir("/kameralar");
    const oncekiDeger = secim.value;
    secim.innerHTML = '<option value="">- Yok -</option>' + kameralar.map(k => `<option value="${k.id}">${escapeHtml(k.ad)}</option>`).join("");
    secim.value = oncekiDeger;
  } catch (e) { _yuklemeHatasi("Kamera seçenekleri", e); }
}

async function _bariyerSecenekleriniDoldur() {
  const secim = document.getElementById("noktaBariyerId");
  if (!secim) return;
  try {
    const bariyerler = await apiCagir("/bariyer/ayarlar");
    const oncekiDeger = secim.value;
    secim.innerHTML = '<option value="">- Yok -</option>' + bariyerler.map(b => `<option value="${b.id}">${escapeHtml(b.ad)}</option>`).join("");
    secim.value = oncekiDeger;
  } catch (e) { _yuklemeHatasi("Bariyer seçenekleri", e); }
}

async function noktalariYukle() {
  try {
    const [noktalar, kameralar, bariyerler] = await Promise.all([
      apiCagir("/noktalar"),
      apiCagir("/kameralar").catch(() => []),
      apiCagir("/bariyer/ayarlar").catch(() => []),
    ]);
    const tbody = document.getElementById("noktalarTablo");
    if (tbody) {
      tbody.innerHTML = noktalar.map(n => {
        const site = _siteCache.find(s => s.id === n.site_id);
        const kamera = kameralar.find(k => k.id === n.kamera_id);
        const bariyer = bariyerler.find(b => b.id === n.bariyer_id);
        return `<tr>
          <td>${site ? escapeHtml(site.ad) : "-"}</td>
          <td><strong>${escapeHtml(n.ad)}</strong></td>
          <td>${n.yon === "giris" ? "Giriş" : "Çıkış"}</td>
          <td>${kamera ? escapeHtml(kamera.ad) : '<span class="text-muted">Bağlı değil</span>'}</td>
          <td>${bariyer ? escapeHtml(bariyer.ad) : '<span class="text-muted">Bağlı değil</span>'}</td>
          <td>${rolYeterli("yonetici") ? `<button class="btn btn-sm btn-outline-danger" onclick="noktaSil(${n.id})" title="Sil"><i class="bi bi-trash"></i></button>` : '<span class="text-muted small">-</span>'}</td>
        </tr>`;
      }).join("") || `<tr><td colspan="6" class="text-center text-muted py-3">Henüz erişim noktası tanımlanmadı</td></tr>`;
    }
    await _kameraSecenekleriniDoldur();
    await _bariyerSecenekleriniDoldur();
  } catch (e) { _yuklemeHatasi("Erişim noktaları", e); }
}

document.getElementById("noktaForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("noktaSonuc");
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir("/noktalar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      site_id: Number(document.getElementById("noktaSiteId").value),
      ad: document.getElementById("noktaAd").value,
      yon: document.getElementById("noktaYon").value,
      kamera_id: document.getElementById("noktaKameraId").value || null,
      bariyer_id: document.getElementById("noktaBariyerId").value ? Number(document.getElementById("noktaBariyerId").value) : null,
      aciklama: document.getElementById("noktaAciklama").value || null,
    })});
    sonuc.className = "small mt-3 text-success"; sonuc.textContent = "Erişim noktası kaydedildi.";
    e.target.reset(); noktalariYukle();
  } catch (err) { sonuc.className = "small mt-3 text-danger"; sonuc.textContent = err.message; }
  finally { if (btn) btn.disabled = false; }
});

async function noktaSil(id) {
  if (!(await onayAl("Bu erişim noktasını silmek istiyor musunuz?"))) return;
  try {
    await apiCagir(`/noktalar/${id}`, { method: "DELETE" });
    noktalariYukle();
  } catch (err) { toastGoster(err.message, "hata"); }
}

// ================================================================
// KULLANICI YÖNETİMİ
// ================================================================

// "Nizamiye Bazlı Kamera Erişimi" (2026-09-21) -- kullanıcı listesi ve
// düzenleme modalı arasında paylaşılan, o oturumda bir kez yüklenen kamera
// listesi önbelleği (bkz. _kameraListesiniGetir).
let _kullanicilarCache = [];
let _kameraListesiCache = null;

async function _kameraListesiniGetir() {
  if (_kameraListesiCache) return _kameraListesiCache;
  try {
    _kameraListesiCache = await apiCagir("/kameralar");
  } catch (e) {
    _kameraListesiCache = [];
  }
  return _kameraListesiCache;
}

// Bir kamera checkbox listesi HTML'i üretir -- `seciliIdler` null ise
// hepsi işaretlenir (yeni kullanıcı formunda "Tüm Kameralar" işaretini
// kaldırınca varsayılan budur), aksi halde yalnızca o id'ler işaretlenir.
function _kameraCheckboxListesiHtml(kameralar, seciliIdler, girdiAdi) {
  if (!kameralar.length) return '<div class="text-muted small">Tanımlı kamera bulunamadı.</div>';
  return kameralar.map(k => {
    const isaretli = seciliIdler === null || seciliIdler.includes(k.id);
    return `<div class="form-check">
      <input class="form-check-input" type="checkbox" name="${girdiAdi}" value="${escapeHtml(k.id)}" id="${girdiAdi}-${escapeHtml(k.id)}" ${isaretli ? "checked" : ""}>
      <label class="form-check-label small" for="${girdiAdi}-${escapeHtml(k.id)}">${escapeHtml(k.ad || k.id)}</label>
    </div>`;
  }).join("");
}

function _isaretliKameraIdleriniAl(girdiAdi) {
  return Array.from(document.querySelectorAll(`input[name="${girdiAdi}"]:checked`)).map(el => el.value);
}

// "Görebileceği ekranlar" listesi; `secililer` null ise hepsi işaretli.
function _ekranCheckboxListesiHtml(secililer, girdiAdi) {
  return Object.entries(EKRAN_ADLARI).map(([ekran, ad]) => `<div class="form-check form-check-inline" style="min-width: 46%;">
      <input class="form-check-input" type="checkbox" name="${girdiAdi}" value="${ekran}" id="${girdiAdi}-${ekran}" ${secililer === null || secililer.includes(ekran) ? "checked" : ""}>
      <label class="form-check-label small" for="${girdiAdi}-${ekran}">${ad}</label>
    </div>`).join("");
}

function ekranListesiGoster(onekId) {
  const tumu = document.getElementById(onekId + "TumEkranlar").checked;
  const alan = document.getElementById(onekId + "EkranListesi");
  alan.classList.toggle("d-none", tumu);
  if (!tumu && !alan.dataset.dolduruldu) {
    alan.innerHTML = _ekranCheckboxListesiHtml([], onekId + "Ekran");
    alan.dataset.dolduruldu = "1";
  }
}

async function yeniKullaniciKameraListesiGoster() {
  const tumKameralar = document.getElementById("yeniKullaniciTumKameralar").checked;
  const alan = document.getElementById("yeniKullaniciKameraListesi");
  alan.classList.toggle("d-none", tumKameralar);
  if (tumKameralar) return;
  const kameralar = await _kameraListesiniGetir();
  alan.innerHTML = _kameraCheckboxListesiHtml(kameralar, [], "yeniKullaniciKamera");
}

async function kullanicilariYukle() {
  try {
    const [kullanicilar, kisiler] = await Promise.all([
      apiCagir("/kullanicilar"),
      apiCagir("/kisiler").catch(() => []),
    ]);
    _kullanicilarCache = kullanicilar;
    const el = document.getElementById("kullanicilarTablo");
    if (!el) return;
    const roller = { yonetici: "bg-danger", "operatör": "bg-warning text-dark", "güvenlik": "bg-primary", izleyici: "bg-secondary", sakin: "bg-info text-dark" };
    el.innerHTML = kullanicilar.map(k => {
      const bagliKisi = k.kisi_id ? kisiler.find(ki => ki.id === k.kisi_id) : null;
      const kameraEtiketi = k.kamera_erisim_listesi === null || k.kamera_erisim_listesi === undefined
        ? '<span class="badge bg-light text-dark border">Tümü</span>'
        : `<span class="badge bg-warning text-dark" title="Yalnızca ${k.kamera_erisim_listesi.length} kamera">${k.kamera_erisim_listesi.length} kamera</span>`;
      // "Vardiya Grupları" (2026-09-21) -- bkz. main.py::_kullanicinin_vardiya_pencereleri.
      const vardiyaEtiketi = k.vardiya_adi
        ? `<span class="badge bg-info text-dark">${escapeHtml(k.vardiya_adi)} Vardiyası</span>`
        : '<span class="text-muted small">-</span>';
      const ekranEtiketi = Array.isArray(k.ekran_listesi) && k.ekran_listesi.length
        ? ` <span class="badge bg-light text-dark border" title="${escapeHtml(k.ekran_listesi.map(e => EKRAN_ADLARI[e] || e).join(", "))}">${k.ekran_listesi.length} ekran</span>`
        : "";
      return `<tr>
      <td><strong>${escapeHtml(k.kullanici_adi)}</strong></td>
      <td><span class="badge ${roller[k.rol] || "bg-secondary"}">${escapeHtml(k.rol)}</span>${ekranEtiketi}</td>
      <td class="small">${bagliKisi ? escapeHtml(bagliKisi.ad_soyad) : (k.kisi_id ? `#${k.kisi_id} (silinmiş)` : "-")}</td>
      <td>${kameraEtiketi}</td>
      <td>${vardiyaEtiketi}</td>
      <td class="small text-muted">${k.son_giris ? tarihFormatla(k.son_giris) : "—"}</td>
      <td>${k.aktif ? '<span class="badge bg-success">Aktif</span>' : '<span class="badge bg-secondary">Pasif</span>'}</td>
      <td>
        ${rolYeterli("yonetici") ? `
        <button class="btn btn-sm btn-outline-primary" onclick="kullaniciDuzenleAc(${k.id})" title="Düzenle"><i class="bi bi-pencil"></i></button>
        <button class="btn btn-sm btn-outline-secondary ms-1" onclick="kullaniciDurumDegistir(${k.id}, ${!k.aktif})" title="${k.aktif ? "Pasif yap" : "Aktif yap"}"><i class="bi bi-toggle2-on"></i></button>
        <button class="btn btn-sm btn-outline-danger ms-1" onclick="kullaniciSil(${k.id})" title="Sil"><i class="bi bi-trash"></i></button>
        ${k.totp_aktif && k.kullanici_adi !== document.getElementById("oturumKullanici").textContent ? `<button class="btn btn-sm btn-outline-dark ms-1" onclick="ikiAdimSifirla(${k.id})" title="İki adımlı doğrulamayı sıfırla (telefon kaybolduysa)"><i class="bi bi-shield-x"></i></button>` : ""}
        ` : '<span class="text-muted small">-</span>'}
      </td>
    </tr>`;
    }).join("") || `<tr><td colspan="8" class="text-center text-muted py-3">Kullanıcı bulunamadı</td></tr>`;
    ikiAdimKartiYukle();
  } catch (e) {
    const el = document.getElementById("kullanicilarTablo");
    if (el) el.innerHTML = `<tr><td colspan="8" class="text-center text-muted py-3">Bu sekmeyi sadece yönetici görebilir</td></tr>`;
  }
}

// ================================================================
// İKİ ADIMLI DOĞRULAMA (2026-10-23) -- bkz. main.py /auth/iki-adim/*.
// ================================================================
async function ikiAdimKartiYukle() {
  const el = document.getElementById("ikiAdimKart");
  if (!el || !rolYeterli("yonetici")) return;
  let ben;
  try { ben = await apiCagir("/auth/me"); } catch (e) { el.textContent = e.message; return; }
  if (ben.totp_aktif) {
    el.innerHTML = `<p class="small mb-2"><span class="badge bg-success"><i class="bi bi-check-circle"></i> Açık</span>
      Girişte parolaya ek olarak telefondaki 6 haneli kod isteniyor.</p>
      <div class="mb-2"><input type="password" class="form-control form-control-sm" id="ikiAdimKapatParola" placeholder="Parolanız" autocomplete="current-password"></div>
      <div class="mb-2"><input class="form-control form-control-sm" id="ikiAdimKapatKod" placeholder="Güncel 6 haneli kod" inputmode="numeric" maxlength="6"></div>
      <button class="btn btn-sm btn-outline-danger w-100" onclick="ikiAdimKapat()"><i class="bi bi-shield-x"></i> Kapat</button>`;
  } else {
    el.innerHTML = `<p class="small text-muted mb-2">Parolanız ele geçirilse bile telefonunuz olmadan girilemesin.
      Telefona Google Authenticator ya da Microsoft Authenticator kurun, sonra başlatın.</p>
      <button class="btn btn-sm btn-primary w-100" onclick="ikiAdimKurulumBaslat()"><i class="bi bi-qr-code"></i> Kurulumu başlat</button>`;
  }
}

async function ikiAdimKurulumBaslat() {
  const el = document.getElementById("ikiAdimKart");
  let k;
  try { k = await apiCagir("/auth/iki-adim/kurulum", { method: "POST" }); } catch (e) { toastGoster(e.message, "hata"); return; }
  let qrHtml = "";
  if (typeof qrcode === "function") {
    const qr = qrcode(0, "M");
    qr.addData(k.uri);
    qr.make();
    qrHtml = `<div class="text-center bg-white p-2 rounded mb-2">${qr.createSvgTag({ cellSize: 4, margin: 2 })}</div>`;
  }
  el.innerHTML = `<ol class="small ps-3 mb-2">
      <li>Doğrulama uygulamasında "+" → "QR kodu tara" deyip aşağıdaki kodu okutun.</li>
      <li>Uygulamada görünen 6 haneli kodu yazıp "Etkinleştir"e basın.</li></ol>
    ${qrHtml}
    <div class="small text-muted mb-2">QR okutulamıyorsa anahtarı elle girin:<br><code class="user-select-all">${escapeHtml(k.gizli.replace(/(.{4})/g, "$1 ").trim())}</code></div>
    <div class="input-group input-group-sm">
      <input class="form-control" id="ikiAdimKod" placeholder="6 haneli kod" inputmode="numeric" maxlength="6" autocomplete="one-time-code">
      <button class="btn btn-success" onclick="ikiAdimEtkinlestir()"><i class="bi bi-shield-check"></i> Etkinleştir</button>
    </div>`;
  document.getElementById("ikiAdimKod").focus();
}

async function ikiAdimEtkinlestir() {
  const kod = document.getElementById("ikiAdimKod").value;
  try {
    await apiCagir("/auth/iki-adim/etkinlestir", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kod }) });
    toastGoster("İki adımlı doğrulama açıldı. Bir sonraki girişte kod istenecek.", "basari");
    kullanicilariYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

async function ikiAdimKapat() {
  const parola = document.getElementById("ikiAdimKapatParola").value;
  const kod = document.getElementById("ikiAdimKapatKod").value;
  try {
    await apiCagir("/auth/iki-adim/kapat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ parola, kod }) });
    toastGoster("İki adımlı doğrulama kapatıldı.", "basari");
    kullanicilariYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

async function ikiAdimSifirla(id) {
  const ad = (_kullanicilarCache.find(k => k.id === id) || {}).kullanici_adi || `#${id}`;
  if (!(await onayAl(`"${ad}" hesabının iki adımlı doğrulaması kapatılsın mı? (Telefonu kaybolduysa kullanın; kişi tekrar kurabilir.)`))) return;
  try {
    await apiCagir(`/kullanicilar/${id}/iki-adim-sifirla`, { method: "POST" });
    toastGoster(`${ad}: iki adımlı doğrulama sıfırlandı.`, "basari");
    kullanicilariYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

// ================================================================
// DENETİM KAYITLARI (2026-09-20) -- bkz. backend/main.py::_denetim_kaydet,
// GET /denetim-kayitlari. Kullanıcı rolü/aktiflik değiştirme, parola
// sıfırlama, kullanıcı/kamera silme, lisans aktivasyonu ve sistem ayarları
// değişikliğinin kalıcı, filtrelenebilir izi. Yalnızca yönetici görebilir.
// ================================================================

let _denetimEylemListesiYuklendiMi = false;

async function _denetimEylemListesiniDoldur() {
  if (_denetimEylemListesiYuklendiMi) return;
  const secim = document.getElementById("denetimFiltreEylem");
  if (!secim) return;
  try {
    const r = await apiCagir("/denetim-kayitlari/eylem-listesi");
    secim.innerHTML = '<option value="">Tümü</option>' + r.eylemler.map(
      e => `<option value="${escapeHtml(e)}">${escapeHtml(e)}</option>`
    ).join("");
    _denetimEylemListesiYuklendiMi = true;
  } catch (e) { _yuklemeHatasi("Denetim eylem listesi", e); }
}

async function denetimKayitlariniYukle() {
  const tbody = document.getElementById("denetimKayitlariTablo");
  if (!tbody) return;
  await _denetimEylemListesiniDoldur();
  const params = new URLSearchParams();
  const kullaniciAdi = document.getElementById("denetimFiltreKullanici").value.trim();
  const eylem = document.getElementById("denetimFiltreEylem").value;
  const baslangic = document.getElementById("denetimFiltreBaslangic").value;
  const bitis = document.getElementById("denetimFiltreBitis").value;
  if (kullaniciAdi) params.set("kullanici_adi", kullaniciAdi);
  if (eylem) params.set("eylem", eylem);
  if (baslangic) params.set("baslangic", baslangic);
  if (bitis) params.set("bitis", bitis);
  try {
    const kayitlar = await apiCagir(`/denetim-kayitlari?${params.toString()}`);
    tbody.innerHTML = kayitlar.map(k => `
      <tr>
        <td class="text-nowrap small">${tarihFormatla(k.zaman)}</td>
        <td><strong>${escapeHtml(k.kullanici_adi)}</strong></td>
        <td><span class="badge bg-secondary">${escapeHtml(k.eylem)}</span></td>
        <td class="small">${escapeHtml(k.aciklama)}</td>
      </tr>`).join("") || `<tr><td colspan="4" class="text-center text-muted py-3">Kayıt bulunamadı</td></tr>`;
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="4" class="text-center text-muted py-3">Bu sekmeyi sadece yönetici görebilir</td></tr>`;
  }
}

// rol="sakin" seçilince "Bağlı Kişi" alanını gösterir ve o anki kişi listesini
// doldurur -- bir sakin hesabı mutlaka bir Kişi kaydına bağlı olmalı (bkz.
// main.py::_sakin_kisi_id_dogrula, 400 döner aksi halde).
async function yeniKullaniciRolDegisti() {
  const alan = document.getElementById("yeniKullaniciKisiAlani");
  const sakinSecildi = document.getElementById("yeniRol").value === "sakin";
  alan.classList.toggle("d-none", !sakinSecildi);
  if (!sakinSecildi) return;
  const secim = document.getElementById("yeniKullaniciKisi");
  try {
    const kisiler = await apiCagir("/kisiler");
    secim.innerHTML = '<option value="">Kişi seçiniz...</option>' + kisiler.map(k =>
      `<option value="${k.id}">${escapeHtml(k.ad_soyad)} (${escapeHtml(k.plaka_no)}${k.daire_departman ? " · " + escapeHtml(k.daire_departman) : ""})</option>`
    ).join("");
  } catch { /* kişi listesi alınamazsa boş bırak, gönderimde 400 ile fark edilir */ }
  aramaliSecimEkle(secim);
}

document.getElementById("kullaniciForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("kullaniciSonuc");
  const rol = document.getElementById("yeniRol").value;
  if (rol === "sakin" && !document.getElementById("yeniKullaniciKisi").value) {
    sonuc.className = "small mt-2 text-danger";
    sonuc.textContent = "'Sakin' rolü için bağlı kişi seçilmeli.";
    return;
  }
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    const govde = {
      kullanici_adi: document.getElementById("yeniKullanici").value,
      parola: document.getElementById("yeniParola").value,
      rol,
    };
    if (rol === "sakin") govde.kisi_id = Number(document.getElementById("yeniKullaniciKisi").value);
    // "Vardiya Grupları" (2026-09-21): boş seçim ("Yok") -> null (bağımsız hesap).
    govde.vardiya_adi = document.getElementById("yeniKullaniciVardiyaAdi").value || null;
    // "Nizamiye Bazlı Kamera Erişimi" (2026-09-21): "Tüm Kameralar" işaretliyse
    // alan HİÇ gönderilmez (backend'de None = kısıtlama yok, varsayılan);
    // işaret kaldırılmışsa SEÇİLİ kameraların id listesi gönderilir (boş
    // seçim = hiçbir kameraya erişim yok).
    if (!document.getElementById("yeniKullaniciTumKameralar").checked) {
      govde.kamera_erisim_listesi = _isaretliKameraIdleriniAl("yeniKullaniciKamera");
    }
    if (!document.getElementById("ykTumEkranlar").checked) {
      govde.ekran_listesi = _isaretliKameraIdleriniAl("ykEkran");
      if (!govde.ekran_listesi.length) throw new Error("En az bir ekran seçin ya da 'Rolünün tüm ekranları' kutusunu işaretleyin.");
    }
    await apiCagir("/kullanicilar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde) });
    sonuc.className = "small mt-2 text-success"; sonuc.textContent = "Kullanıcı oluşturuldu.";
    e.target.reset();
    document.getElementById("yeniKullaniciKisiAlani").classList.add("d-none");
    document.getElementById("yeniKullaniciKameraListesi").classList.add("d-none");
    document.getElementById("ykEkranListesi").classList.add("d-none");
    kullanicilariYukle();
  } catch (err) { sonuc.className = "small mt-2 text-danger"; sonuc.textContent = err.message; }
  finally { if (btn) btn.disabled = false; }
});

async function kullaniciDurumDegistir(id, yeniDurum) {
  try {
    await apiCagir(`/kullanicilar/${id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ aktif: yeniDurum }) });
    kullanicilariYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

// ================================================================
// KULLANICI DÜZENLEME (2026-09-21) -- rol/parola/kamera erişimi. Önceden bu
// sekmede bir kullanıcıyı OLUŞTURDUKTAN SONRA rolünü ya da (yeni eklenen)
// kamera erişim kısıtlamasını değiştirmenin hiçbir yolu yoktu.
// ================================================================

async function kullaniciDuzenleKameraListesiGoster() {
  const tumKameralar = document.getElementById("kdTumKameralar").checked;
  const alan = document.getElementById("kdKameraListesi");
  alan.classList.toggle("d-none", tumKameralar);
  if (tumKameralar) return;
  const kameralar = await _kameraListesiniGetir();
  // Liste zaten doldurulmuşsa (kullaniciDuzenleAc'te) yeniden ÜZERİNE YAZMA --
  // yalnızca ilk kez (henüz boşken) doldur, aksi halde kullanıcının az önce
  // yaptığı seçimleri sıfırlardı.
  if (!alan.dataset.dolduruldu) {
    alan.innerHTML = _kameraCheckboxListesiHtml(kameralar, [], "kdKamera");
    alan.dataset.dolduruldu = "1";
  }
}

async function kullaniciDuzenleAc(id) {
  const k = _kullanicilarCache.find(k2 => k2.id === id);
  if (!k) return;
  document.getElementById("kdId").value = k.id;
  document.getElementById("kdKullaniciAdi").value = k.kullanici_adi;
  document.getElementById("kdRol").value = k.rol;
  document.getElementById("kdParola").value = "";
  document.getElementById("kdVardiyaAdi").value = k.vardiya_adi || "";
  document.getElementById("kdSonuc").textContent = "";

  const kisitliMi = k.kamera_erisim_listesi !== null && k.kamera_erisim_listesi !== undefined;
  document.getElementById("kdTumKameralar").checked = !kisitliMi;
  const kameraListesiAlani = document.getElementById("kdKameraListesi");
  kameraListesiAlani.classList.toggle("d-none", !kisitliMi);
  delete kameraListesiAlani.dataset.dolduruldu;
  if (kisitliMi) {
    const kameralar = await _kameraListesiniGetir();
    kameraListesiAlani.innerHTML = _kameraCheckboxListesiHtml(kameralar, k.kamera_erisim_listesi, "kdKamera");
    kameraListesiAlani.dataset.dolduruldu = "1";
  }
  const ekranKisitli = Array.isArray(k.ekran_listesi) && k.ekran_listesi.length > 0;
  document.getElementById("kdTumEkranlar").checked = !ekranKisitli;
  const ekranAlani = document.getElementById("kdEkranListesi");
  ekranAlani.classList.toggle("d-none", !ekranKisitli);
  ekranAlani.innerHTML = _ekranCheckboxListesiHtml(ekranKisitli ? k.ekran_listesi : [], "kdEkran");
  ekranAlani.dataset.dolduruldu = "1";
  bootstrap.Modal.getOrCreateInstance(document.getElementById("kullaniciDuzenleModal")).show();
}

document.getElementById("kullaniciDuzenleForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("kdId").value;
  const sonuc = document.getElementById("kdSonuc");
  const govde = { rol: document.getElementById("kdRol").value };
  const parola = document.getElementById("kdParola").value;
  if (parola) govde.parola = parola;
  // "Vardiya Grupları" (2026-09-21): boş seçim ("Yok") gönderilirse backend
  // atamayı KALDIRIR (bkz. main.py::kullanici_guncelle) -- diğer alanların
  // "None = değiştirme" kuralından FARKLI olarak burada her zaman gönderilir,
  // çünkü bu seçim kutusu her zaman güncel bir değer taşır.
  govde.vardiya_adi = document.getElementById("kdVardiyaAdi").value || "";
  if (document.getElementById("kdTumKameralar").checked) {
    govde.kamera_erisimi_temizle = true;
  } else {
    govde.kamera_erisim_listesi = _isaretliKameraIdleriniAl("kdKamera");
  }
  // [] = kısıtlamayı kaldır (rolün tüm ekranları).
  govde.ekran_listesi = document.getElementById("kdTumEkranlar").checked ? [] : _isaretliKameraIdleriniAl("kdEkran");
  if (!document.getElementById("kdTumEkranlar").checked && !govde.ekran_listesi.length) {
    sonuc.className = "small text-danger"; sonuc.textContent = "En az bir ekran seçin.";
    return;
  }
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir(`/kullanicilar/${id}`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    bootstrap.Modal.getInstance(document.getElementById("kullaniciDuzenleModal"))?.hide();
    kullanicilariYukle();
  } catch (err) { sonuc.className = "small text-danger"; sonuc.textContent = err.message; }
  finally { if (btn) btn.disabled = false; }
});

async function kullaniciSil(id) {
  if (!(await onayAl("Bu kullanıcıyı silmek istediğinize emin misiniz? Hesabın vardiya oturumları da silinir; o oturumlara dayanan eski kayıtların Vardiya etiketi kalkar."))) return;
  try {
    await apiCagir(`/kullanicilar/${id}`, { method: "DELETE" });
    kullanicilariYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

// ================================================================
// VARDİYA OTURUMLARI (2026-09-20) -- ÖZ-HİZMET sistem: Güvenlik Personeli
// hesapları KENDİ vardiyasını kendi başlatıp bitirir (giriş/çıkış tabanlı,
// bkz. backend/main.py::/vardiya-oturumlari, ::giris_yap, ::cikis_yap,
// README'deki "Öz-Hizmet Vardiya Oturumları" notu). Önceki elle/gün-bazlı
// "Vardiya Planlama" (vardiyalariYukle/vardiyaSil, POST/DELETE /vardiyalar)
// bununla DEĞİŞTİRİLDİ -- burada yalnızca İZLEME ve açık kalmış bir oturumu
// SONLANDIRMA var, elle "oluştur" YOK.
// ================================================================

async function vardiyaOturumlariniYukle() {
  const tabloEl = document.getElementById("vardiyaOturumlariTablo");
  if (!tabloEl) return;
  try {
    const [oturumlar, kullanicilar] = await Promise.all([
      apiCagir("/vardiya-oturumlari"),
      apiCagir("/kullanicilar"),
    ]);
    const kullaniciAdi = Object.fromEntries(kullanicilar.map(k => [k.id, k.kullanici_adi]));
    // "Vardiya Grupları" (2026-09-21): bu tablodan hangi oturumun hangi
    // ADLANDIRILMIŞ vardiyaya (ör. "A") ait olduğunu da görebilmek için.
    const kullaniciVardiyaAdi = Object.fromEntries(kullanicilar.map(k => [k.id, k.vardiya_adi]));
    tabloEl.innerHTML = oturumlar.map(o => `
      <tr>
        <td>${escapeHtml(kullaniciAdi[o.kullanici_id] || `#${o.kullanici_id} (silinmiş)`)}</td>
        <td>${kullaniciVardiyaAdi[o.kullanici_id] ? `<span class="badge bg-info text-dark">${escapeHtml(kullaniciVardiyaAdi[o.kullanici_id])}</span>` : '<span class="text-muted small">-</span>'}</td>
        <td>${tarihFormatla(o.giris_zamani)}</td>
        <td>${o.cikis_zamani ? tarihFormatla(o.cikis_zamani) : "-"}</td>
        <td>${o.cikis_zamani ? '<span class="badge bg-secondary">kapandı</span>' : '<span class="badge bg-success">devam ediyor</span>'}</td>
        <td>${o.cikis_zamani ? "" : `<button class="btn btn-sm btn-outline-danger" onclick="vardiyaOturumunuSonlandir(${o.id})" title="Sonlandır"><i class="bi bi-stop-circle"></i> Sonlandır</button>`}</td>
      </tr>
    `).join("") || `<tr><td colspan="6" class="text-center text-muted py-3">Henüz vardiya oturumu yok</td></tr>`;
  } catch (e) {
    tabloEl.innerHTML = `<tr><td colspan="6" class="text-center text-muted py-3">Bu bölümü sadece yönetici görebilir</td></tr>`;
  }
}

async function vardiyaOturumunuSonlandir(id) {
  if (!(await onayAl("Bu vardiya oturumunu şimdi sonlandırmak istediğinize emin misiniz?"))) return;
  try {
    await apiCagir(`/vardiya-oturumlari/${id}/sonlandir`, { method: "POST" });
    vardiyaOturumlariniYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

// ================================================================
// HESAP GÜVENLİĞİ: AKTİF OTURUMLAR (2026-09-26, kullanıcı isteği) -- bkz.
// backend/models.py::OturumTokeni'nin docstring'indeki kök neden notu.
// Kimlik doğrulama önceden TAMAMEN DURUMSUZDU: bir token'ın imzası
// geçerliyse (süresi -8 saat- dolmadıysa) onu iptal etmenin HİÇBİR yolu
// yoktu. Bu ekran, o hesaplarla şu an hangi cihazlardan oturum açılmış
// olduğunu gösterir ve tek tek "Kapat" ile uzaktan sonlandırmayı sağlar.
// ================================================================

async function oturumlariYukle() {
  const tabloEl = document.getElementById("oturumlarTablo");
  if (!tabloEl) return;
  try {
    const [oturumlar, kullanicilar] = await Promise.all([
      apiCagir("/kullanicilar/oturumlar"),
      apiCagir("/kullanicilar"),
    ]);
    const kullaniciAdi = Object.fromEntries(kullanicilar.map(k => [k.id, k.kullanici_adi]));
    tabloEl.innerHTML = oturumlar.map(o => `
      <tr class="${o.bu_oturum ? "table-info" : ""}">
        <td>${escapeHtml(kullaniciAdi[o.kullanici_id] || `#${o.kullanici_id} (silinmiş)`)}
          ${o.bu_oturum ? '<span class="badge bg-info text-dark ms-1">bu oturum</span>' : ""}</td>
        <td>${escapeHtml(o.ip_adresi || "-")}</td>
        <td>${o.olusturma_tarihi ? tarihFormatla(o.olusturma_tarihi) : "-"}</td>
        <td>${o.son_kullanim_tarihi ? tarihFormatla(o.son_kullanim_tarihi) : "-"}</td>
        <td>${o.bitis_tarihi ? tarihFormatla(o.bitis_tarihi) : "-"}</td>
        <td><button class="btn btn-sm btn-outline-danger" onclick="oturumuKapat(${o.id})" title="Kapat"><i class="bi bi-x-circle"></i> Kapat</button></td>
      </tr>
    `).join("") || `<tr><td colspan="6" class="text-center text-muted py-3">Aktif oturum yok</td></tr>`;
  } catch (e) {
    tabloEl.innerHTML = `<tr><td colspan="6" class="text-center text-muted py-3">Bu bölümü sadece yönetici görebilir</td></tr>`;
  }
}

async function oturumuKapat(id) {
  if (!(await onayAl("Bu oturumu şimdi kapatmak istediğinize emin misiniz? İlgili cihaz/tarayıcı bir sonraki istekte oturumdan düşecek."))) return;
  try {
    await apiCagir(`/kullanicilar/oturumlar/${id}`, { method: "DELETE" });
    oturumlariYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

// ================================================================
// SİSTEM SAĞLIĞI & LOGLAR
// ================================================================

async function sistemSagliginiYukle() {
  try {
    const s = await apiCagir("/sistem/saglik");
    const el = document.getElementById("sistemSaglikPaneli");
    if (!el) return;
    const ikon = (ok) => ok ? '<i class="bi bi-check-circle-fill text-success"></i>' : '<i class="bi bi-x-circle-fill text-danger"></i>';
    // PTS_SQL_YEDEK_KLASORU ayarlanmamışsa "yedek.izleniyor" false döner ve bu
    // satır hiç gösterilmez (davranış eklenmeden önceki gibi kalır — bkz.
    // main.py::_son_yedek_bilgisini_al). Ayarlıysa, SQL Server Agent bakım
    // planının GERÇEKTEN çalışıp çalışmadığını (önceden hiç izlenmiyordu)
    // panelde görünür kılar.
    const yedekSatiri = s.yedek?.izleniyor
      ? `<div class="info-row">${ikon(!s.yedek.yedek_gecikmis)} <span>SQL Yedek</span><strong>${s.yedek.son_yedek_zamani ? tarihFormatla(s.yedek.son_yedek_zamani) : "Hiç yedek yok"}</strong></div>`
      : "";
    // PTS_GORSEL_IZLEME_DIZINI ayarlanmamışsa "gorsel_izleme.aktif" false döner
    // ve bu satır hiç gösterilmez (bkz. main.py::_klasor_izlemeyi_baslat_gerekirse,
    // camera_reader.py::KlasorIzleyici).
    const gorselIzlemeSatiri = s.gorsel_izleme?.aktif
      ? `<div class="info-row"><i class="bi bi-folder-check text-primary"></i> <span>Klasör İzleme</span><strong title="${escapeHtml(s.gorsel_izleme.klasor)}">Aktif</strong></div>`
      : "";
    // Motor henüz hiçbir kamera/klasör izleyici tarafından oluşturulmadıysa
    // (uygulama yeni açıldı, henüz bir pipeline başlamadı) anpr_dedektor_esigi
    // null döner ve bu satır hiç gösterilmez. NOT: bu, panelin "Sistem
    // Ayarları" bölümündeki "Min. plaka tanıma güveni" alanından TAMAMEN
    // FARKLI bir eşiktir (bkz. anpr_engine.py) — PTS_ANPR_DETECTOR_ESIGI ortam
    // değişkeni ile ayarlanır; kaynağı burada gösterilerek "ayarım kabul
    // edildi mi?" sorusuna log dosyasına inmeden cevap verilebilir.
    const dedektorEsigiSatiri = s.anpr_dedektor_esigi
      ? `<div class="info-row"><i class="bi bi-bullseye text-primary"></i> <span>Dedektör Eşiği</span><strong title="${escapeHtml(s.anpr_dedektor_esigi.kaynak)}">${s.anpr_dedektor_esigi.esik.toFixed(2)}</strong></div>`
      : "";
    // "model" alanı yoksa (eski bir yedekten dönülmüş/uyumsuz bir versiyon
    // ihtimaline karşı) bu satır sessizce gösterilmez.
    const dedektorModeliSatiri = s.anpr_dedektor_esigi?.model
      ? `<div class="info-row"><i class="bi bi-aspect-ratio text-primary"></i> <span>Dedektör Modeli</span><strong title="${escapeHtml(s.anpr_dedektor_esigi.model_kaynagi || "")}">${escapeHtml(s.anpr_dedektor_esigi.model)}</strong></div>`
      : "";
    _guvenlikUyarilariniGoster(s.guvenlik_uyarilari);
    el.innerHTML = `
      <div class="info-row">${ikon(s.durum === "cevrimici")} <span>Uygulama</span><strong>${s.durum}</strong></div>
      <div class="info-row">${ikon(s.veritabani === "ok")} <span>Veritabanı</span><strong>${s.veritabani}</strong></div>
      <div class="info-row"><i class="bi bi-camera-video text-primary"></i> <span>Aktif Pipeline</span><strong>${s.aktif_pipeline}</strong></div>
      <div class="info-row"><i class="bi bi-wifi text-primary"></i> <span>SSE İstemci</span><strong>${s.sse_istemci}</strong></div>
      <div class="info-row">${ikon(s.kutuphaneler_mevcut)} <span>ANPR Kütüp.</span><strong>${s.kutuphaneler_mevcut ? "Kurulu" : "Kurulu değil"}</strong></div>
      ${yedekSatiri}
      ${gorselIzlemeSatiri}
      ${dedektorEsigiSatiri}
      ${dedektorModeliSatiri}
      <div class="info-row"><i class="bi bi-code text-muted"></i> <span>Sürüm</span><strong>PTS v${s.surum}</strong></div>
      <div class="text-muted small mt-2">${new Date(s.zaman).toLocaleString("tr-TR")}</div>`;
  } catch (e) { _yuklemeHatasi("Sistem sağlığı", e); }
}

// "Güvenlik uyarıları" banner'ı (2026-09-20): yalnızca yönetici görür --
// bu ortam değişkenlerini değiştirebilecek TEK rol odur; operatör/izleyici
// için gösterilmesi eyleme geçemeyecekleri bir bilgi kirliliği olurdu.
function _guvenlikUyarilariniGoster(uyarilar) {
  const alan = document.getElementById("guvenlikUyarilariAlani");
  const liste = document.getElementById("guvenlikUyarilariListesi");
  if (!alan || !liste) return;
  if (mevcutRol !== "yonetici" || !uyarilar) {
    alan.classList.add("d-none");
    return;
  }
  const maddeler = [];
  if (!uyarilar.lisans_secret_ayarli_mi) {
    maddeler.push("PTS_LICENSE_SECRET ayarlanmamış — lisanslar herkese açık, kaynak kodda sabit bir geliştirme anahtarıyla imzalanıyor. Kaynağa erişimi olan biri geçerli bir lisans üretebilir.");
  }
  if (!uyarilar.kamera_anahtari_ayarli_mi) {
    maddeler.push("PTS_KAMERA_ANAHTARI ayarlanmamış — /kayitlar/otomatik uç noktası tamamen kimliksiz (yalnızca hız sınırlaması var). Kameralar güvenilmeyen bir ağdaysa bu değişkeni ayarlayın.");
  }
  if (uyarilar.cors_tum_originlere_acik) {
    maddeler.push("PTS_CORS_ORIGINS='*' — tüm origin'lerden çapraz kaynak isteklerine izin veriliyor, üretimde önerilmez.");
  }
  // arvento_anahtari_ayarli_mi alanı yalnızca entegrasyon GERÇEKTEN
  // kullanılıyorsa (en az bir Arvento olayı alındıysa) gönderilir -- bkz.
  // main.py::_guvenlik_uyarilarini_topla. Bu yüzden `=== false` ile kontrol
  // edilir (undefined/olmayan alan hiçbir uyarı üretmez).
  if (uyarilar.arvento_anahtari_ayarli_mi === false) {
    maddeler.push("PTS_ARVENTO_ANAHTARI ayarlanmamış — /entegrasyonlar/arvento/webhook uç noktası tamamen kimliksiz (yalnızca hız sınırlaması var). Arvento güvenilmeyen bir ağdan/internetten istek gönderiyorsa bu değişkeni ayarlayın.");
  }
  if (maddeler.length === 0) {
    alan.classList.add("d-none");
    return;
  }
  liste.innerHTML = maddeler.map(m => `<li>${escapeHtml(m)}</li>`).join("");
  alan.classList.remove("d-none");
}

async function loglariYukle() {
  try {
    const r = await apiCagir("/sistem/loglar?satir=300");
    const el = document.getElementById("logKonteyneri");
    if (!el) return;
    el.textContent = r.satirlar.join("\n");
    el.scrollTop = el.scrollHeight;
  } catch (e) { _yuklemeHatasi("Sistem logları", e); }
}

// Toplu doğruluk testi (bkz. camera_reader.py::toplu_dogruluk_testi,
// main.py::/sistem/dogruluk-testi) — canlı sisteme hiç dokunmadan, etiketli
// bir fotoğraf klasörü üzerinde farklı eşik/model/kontrast ayarlarının
// GERÇEK doğruluk oranını karşılaştırmak için kullanılır.
// ---------------------- OKUMA KALİTESİ (2026-09-25) ----------------------
// Kamera başına okuma kalitesi -- bkz. main.py::kamera_okuma_kalitesi ve
// backend/okuma_kalitesi.py (eşikler/öneriler orada).
let _okumaKalitesiIstekNo = 0;
async function okumaKalitesiYukle() {
  const tbody = document.getElementById("okumaKalitesiTablo");
  if (!tbody || !rolYeterli("operatör")) return;
  const gun = document.getElementById("okumaKalitesiGun")?.value || 7;
  const istekNo = ++_okumaKalitesiIstekNo;
  try {
    const v = await apiCagir(`/kameralar/okuma-kalitesi?gun=${encodeURIComponent(gun)}`);
    if (istekNo !== _okumaKalitesiIstekNo) return;
    const durumlar = {
      iyi: ["success", "İyi"], dikkat: ["warning text-dark", "Dikkat"], zayif: ["danger", "Zayıf"],
      kayit_yok: ["secondary", "Kayıt yok"], yetersiz_veri: ["light text-dark border", "Yetersiz veri"],
    };
    const yuzde = (o, kotu, orta) => {
      if (o == null) return '<span class="text-muted">—</span>';
      const sinif = o >= kotu ? "text-danger fw-semibold" : o >= orta ? "text-warning fw-semibold" : "";
      return `<span class="${sinif}">%${(o * 100).toFixed(1)}</span>`;
    };
    tbody.innerHTML = v.kameralar.map(k => {
      const [renk, etiket] = durumlar[k.durum] || ["secondary", k.durum];
      const ek = k.tanimli === false ? ' <span class="badge bg-light text-muted border" title="Bu adla tanımlı bir kamera yok (silinmiş/yeniden adlandırılmış ya da harici kaynak)">tanımsız</span>'
        : k.aktif === false ? ' <span class="badge bg-light text-muted border">pasif</span>' : "";
      const oneriler = (k.oneriler || []).map(o => `<li>${escapeHtml(o)}</li>`).join("");
      return `<tr>
        <td class="fw-semibold">${escapeHtml(k.kamera || "—")}${ek}</td>
        <td><span class="badge bg-${renk}">${escapeHtml(etiket)}</span></td>
        <td class="text-end">${k.toplam}</td>
        <td class="text-end">${yuzde(k.tek_kare_orani, 0.25, 0.10)}</td>
        <td class="text-end">${yuzde(k.kararsiz_okuma_orani, 0.30, 0.15)}</td>
        <td class="text-end">${yuzde(k.ocr_duzeltme_orani, 0.25, 0.10)}</td>
        <td class="text-end">${k.ortalama_kare != null ? k.ortalama_kare : "—"}</td>
        <td class="small">${oneriler ? `<ul class="mb-0 ps-3">${oneriler}</ul>` : '<span class="text-muted">—</span>'}</td>
      </tr>`;
    }).join("") || '<tr><td colspan="8" class="text-center text-muted py-3">Tanımlı kamera yok</td></tr>';
  } catch (e) {
    if (istekNo !== _okumaKalitesiIstekNo) return;
    tbody.innerHTML = `<tr><td colspan="8" class="text-center text-danger py-3">Okuma kalitesi alınamadı: ${escapeHtml(e.message)}</td></tr>`;
  }
}

// ---------------------- KAMERA AYAR DENETİMİ (2026-11-06) ----------------------
function _kameraDenetimCiz(v) {
  const tbody = document.getElementById("kameraDenetimTablo");
  if (!tbody) return;
  const zaman = document.getElementById("kameraDenetimZaman");
  const motorUyari = document.getElementById("kameraDenetimMotor");
  if (motorUyari) {
    motorUyari.classList.toggle("d-none", !v.motor?.sorun);
    motorUyari.innerHTML = v.motor?.sorun ? `<i class="bi bi-gpu-card me-1"></i>${escapeHtml(v.motor.sorun)}` : "";
  }
  if (zaman) zaman.textContent = v.zaman ? `Son kontrol: ${new Date(v.zaman).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" })}` : "Henüz kontrol yapılmadı";
  const tire = '<span class="text-muted">—</span>';
  const iyi = (t) => `<span class="text-success"><i class="bi bi-check-circle me-1"></i>${t}</span>`;
  const kotu = (t) => `<span class="text-danger fw-semibold"><i class="bi bi-exclamation-circle me-1"></i>${t}</span>`;
  tbody.innerHTML = (v.kameralar || []).map(k => {
    const b = k.bilgi, kod = new Set((k.sorunlar || []).map(s => s.kod));
    let saat = tire, ntp = tire, yon = tire, kac = tire;
    if (b?.ulasildi) {
      if (b.saat_farki_sn != null) { const f = Math.abs(b.saat_farki_sn); const t = f < 120 ? `${b.saat_farki_sn > 0 ? "+" : "−"}${f} sn` : `${b.saat_farki_sn > 0 ? "+" : "−"}${Math.round(f / 60)} dk`; saat = kod.has("saat") ? kotu(t) : iyi(t); }
      if (b.ntp_acik != null) ntp = b.ntp_acik ? iyi("Açık") : kotu("Kapalı");
      if (b.yonler) yon = kod.has("yon") ? kotu("Tek yön") : iyi("İki yön");
    }
    if (k.mutabakat && !k.mutabakat.hata && k.mutabakat.kamera_gecis) {
      const t = `${k.mutabakat.eklenen} / ${k.mutabakat.kamera_gecis}`;
      kac = kod.has("kacirma") ? kotu(t) : iyi(t);
    }
    const sorunlar = (k.sorunlar || []).map(s => `<li><b>${escapeHtml(s.mesaj)}</b><br><span class="text-muted">${escapeHtml(s.oneri)}</span></li>`).join("");
    const not = !k.dahua ? '<span class="text-muted">Kameranın kendi plaka okuması kapalı; denetlenemiyor</span>'
      : sorunlar ? `<ul class="mb-0 ps-3">${sorunlar}</ul>` : iyi("Sorun yok");
    return `<tr><td class="fw-semibold">${escapeHtml(k.ad || "—")}</td><td>${saat}</td><td>${ntp}</td><td>${yon}</td><td>${kac}</td><td class="small">${not}</td></tr>`;
  }).join("") || '<tr><td colspan="6" class="text-center text-muted py-3">Henüz kontrol yapılmadı. "Şimdi kontrol et" ile başlatın.</td></tr>';
}
async function kameraDenetimiYukle() {
  if (!document.getElementById("kameraDenetimTablo") || !rolYeterli("izleyici")) return;
  try { _kameraDenetimCiz(await apiCagir("/kamera-ayar-denetimi")); }
  catch (e) { document.getElementById("kameraDenetimTablo").innerHTML = `<tr><td colspan="6" class="text-center text-danger py-3">${escapeHtml(e.message)}</td></tr>`; }
}
async function kameraDenetimiCalistir() {
  const btn = document.getElementById("kameraDenetimBtn");
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Kontrol ediliyor…'; }
  try { _kameraDenetimCiz(await apiCagir("/kamera-ayar-denetimi/calistir", { method: "POST" })); toastGoster("Kamera denetimi tamamlandı", "basari"); }
  catch (e) { toastGoster(e.message, "hata"); }
  finally { if (btn) { btn.disabled = false; btn.innerHTML = '<i class="bi bi-arrow-repeat me-1"></i>Şimdi kontrol et'; } }
}

document.addEventListener("shown.bs.tab", (e) => {
  if (e.target?.dataset?.bsTarget === "#kamera-sekme") { kameraDenetimiYukle(); okumaKalitesiYukle(); dahuaKarsilastirmaYukle(); }
});

// ------------------ KAMERA KARŞILAŞTIRMA (Dahua Katkısı, 2026-09-25) ------------------
// Kullanıcı isteği: "Bu akşamki geçişleri takip etmek için yeni yaptığım
// dahua eklemesiyle hangisi daha verimli çalışmış tespit edebilmem için bir
// grafik" -- bkz. main.py::kamera_dahua_karsilastirma. Çubuk grafik + altında
// aynı veriyi taşıyan bir tablo (grafik tek başına ekran okuyucularla/tam
// sayı ile karşılaştırma için yetersiz kalır, bkz. bu depodaki diğer
// grafiklerin -- ör. Toplu Doğruluk Testi -- yanına da hep bir tablo/liste
// eklenmiş olması geleneği).
let _dahuaKarsilastirmaGrafik = null;
let _dahuaKarsilastirmaIstekNo = 0;

async function dahuaKarsilastirmaYukle() {
  const grafikEl = document.getElementById("dahuaKarsilastirmaGrafik");
  const tbody = document.getElementById("dahuaKarsilastirmaTablo");
  if (!grafikEl || !tbody || !rolYeterli("operatör")) return;
  const saat = document.getElementById("dahuaKarsilastirmaSaat")?.value || 12;
  const istekNo = ++_dahuaKarsilastirmaIstekNo;
  try {
    const v = await apiCagir(`/kameralar/dahua-karsilastirma?saat=${encodeURIComponent(saat)}`);
    if (istekNo !== _dahuaKarsilastirmaIstekNo) return;
    const bosEl = document.getElementById("dahuaKarsilastirmaBos");
    const toplamVar = v.kameralar.some(k => k.toplam > 0);
    if (bosEl) bosEl.classList.toggle("d-none", toplamVar);
    grafikEl.classList.toggle("d-none", !toplamVar);

    const etiketler = v.kameralar.map(k => k.kamera + (k.dahua_aktif ? " (Dahua)" : ""));
    const toplam = v.kameralar.map(k => k.toplam);
    const dahuaKatkili = v.kameralar.map(k => k.harici_katkili_kayit || 0);

    if (_dahuaKarsilastirmaGrafik) _dahuaKarsilastirmaGrafik.destroy();
    if (toplamVar) {
      _dahuaKarsilastirmaGrafik = new Chart(grafikEl, {
        type: "bar",
        data: {
          labels: etiketler,
          datasets: [
            { label: "Toplam Geçiş", data: toplam, backgroundColor: "#6ea8fe55", borderColor: "#6ea8fe", borderWidth: 1 },
            { label: "Dahua Katkılı Kayıt", data: dahuaKatkili, backgroundColor: "#75b79855", borderColor: "#75b798", borderWidth: 1 },
          ],
        },
        options: { responsive: true, plugins: { legend: { position: "top" } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
      });
    }

    const yuzde = (o) => o == null ? '<span class="text-muted">—</span>' : `%${(o * 100).toFixed(1)}`;
    tbody.innerHTML = v.kameralar.map(k => {
      const dahuaRozet = k.dahua_aktif
        ? '<span class="badge bg-success">Açık</span>'
        : '<span class="badge bg-light text-muted border">Kapalı</span>';
      const ek = k.tanimli === false ? ' <span class="badge bg-light text-muted border" title="Bu adla tanımlı bir kamera yok">tanımsız</span>' : "";
      return `<tr>
        <td class="fw-semibold">${escapeHtml(k.kamera || "—")}${ek}</td>
        <td>${dahuaRozet}</td>
        <td class="text-end">${k.toplam}</td>
        <td class="text-end">${k.harici_katkili_kayit || 0}${k.harici_katki_orani != null ? ` <span class="text-muted small">(${yuzde(k.harici_katki_orani)})</span>` : ""}</td>
        <td class="text-end">${k.ortalama_guven != null ? yuzde(k.ortalama_guven) : "—"}</td>
        <td class="text-end">${yuzde(k.tek_kare_orani)}</td>
      </tr>`;
    }).join("") || '<tr><td colspan="6" class="text-center text-muted py-3">Tanımlı kamera yok</td></tr>';
  } catch (e) {
    if (istekNo !== _dahuaKarsilastirmaIstekNo) return;
    tbody.innerHTML = `<tr><td colspan="6" class="text-center text-danger py-3">Karşılaştırma alınamadı: ${escapeHtml(e.message)}</td></tr>`;
  }
}

// 2026-09-25: model karşılaştırma -- seçilebilir modelleri ve canlı sistemin
// kullandığı modeli yükler (bkz. main.py::/sistem/anpr-modelleri).
let _anprModelleriYuklendi = false;
async function anprModelleriniYukle() {
  if (_anprModelleriYuklendi || !rolYeterli("operatör")) return;
  const dedSec = document.getElementById("dogrulukTestiDedektor");
  const ocrSec = document.getElementById("dogrulukTestiOcr");
  if (!dedSec || !ocrSec) return;
  try {
    const m = await apiCagir("/sistem/anpr-modelleri");
    const secenekler = (liste, canli) => '<option value="">Canlı sistemdeki model' + (canli ? ` (${escapeHtml(canli)})` : "") + "</option>"
      + liste.map(x => `<option value="${escapeHtml(x.ad)}" title="${escapeHtml(x.aciklama)}">${escapeHtml(x.ad)}${x.ad === canli ? " — canlıda" : ""}</option>`).join("");
    dedSec.innerHTML = secenekler(m.dedektor_modelleri, m.canli_dedektor_modeli);
    ocrSec.innerHTML = secenekler(m.ocr_modelleri, m.canli_ocr_modeli);
    _anprModelleriYuklendi = true;
  } catch (e) {
    _yuklemeHatasi("ANPR model listesi", e);
  }
}

// Bu oturumda çalıştırılan testlerin özeti -- farklı model/eşik/kontrast
// denemelerini yan yana karşılaştırabilmek için (yalnızca bellekte).
const _dogrulukTestiGecmisi = [];
function _dogrulukTestiKarsilastirmasiniGoster() {
  const el = document.getElementById("dogrulukTestiKarsilastirma");
  if (!el || _dogrulukTestiGecmisi.length < 2) { if (el) el.innerHTML = ""; return; }
  const enIyi = Math.max(..._dogrulukTestiGecmisi.map(g => g.oran ?? -1));
  el.innerHTML = `
    <div class="small fw-semibold mb-1">Bu oturumdaki denemeler (karşılaştırma)</div>
    <div class="table-responsive"><table class="table table-sm mb-0">
      <thead><tr><th class="small">Dedektör</th><th class="small">OCR</th><th class="small">Eşik</th><th class="small">Kontrast</th><th class="small">Doğruluk</th><th class="small">Süre/foto</th></tr></thead>
      <tbody>${_dogrulukTestiGecmisi.map(g => `<tr${g.oran === enIyi ? ' class="table-success"' : ""}>
        <td class="small">${escapeHtml(g.dedektor || "—")}</td>
        <td class="small">${escapeHtml(g.ocr || "—")}</td>
        <td class="small">${g.esik ?? "ayar"}</td>
        <td class="small">${g.kontrast ? "Açık" : "Kapalı"}</td>
        <td class="small fw-semibold">${g.oran != null ? "%" + (g.oran * 100).toFixed(1) : "—"}</td>
        <td class="small">${g.sure != null ? g.sure + " ms" : "—"}</td>
      </tr>`).join("")}</tbody>
    </table></div>
    <div class="small text-muted mt-1">Seçtiğiniz modeli canlıya almak için sunucudaki <code>.env</code> dosyasına
      <code>PTS_ANPR_DETECTOR_MODEL=...</code> / <code>PTS_ANPR_OCR_MODEL=...</code> yazıp PTS'i yeniden başlatın.
      Çok daha yavaş bir model, çok kameralı kurulumda araç başına okunan kare sayısını düşürebilir.</div>`;
}

async function dogrulukTestiCalistir(olay) {
  olay.preventDefault();
  const buton = document.getElementById("dogrulukTestiButon");
  const sonucEl = document.getElementById("dogrulukTestiSonuc");
  const klasor = document.getElementById("dogrulukTestiKlasor").value.trim();
  const esikHam = document.getElementById("dogrulukTestiEsik").value.trim();
  const kontrast = document.getElementById("dogrulukTestiKontrast").checked;
  const dedektorModeli = document.getElementById("dogrulukTestiDedektor")?.value || "";
  const ocrModeli = document.getElementById("dogrulukTestiOcr")?.value || "";
  if (!klasor) return;

  buton.disabled = true;
  buton.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Çalışıyor…';
  sonucEl.innerHTML = '<div class="text-muted small">Fotoğraflar işleniyor, klasör büyükse (ya da farklı bir model ilk kez yükleniyorsa) biraz sürebilir…</div>';
  try {
    const govde = { klasor, kontrast_iyilestir: kontrast };
    if (esikHam) govde.min_guven_skoru = parseFloat(esikHam.replace(",", "."));
    if (dedektorModeli) govde.dedektor_modeli = dedektorModeli;
    if (ocrModeli) govde.ocr_modeli = ocrModeli;
    const r = await apiCagir("/sistem/dogruluk-testi", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde),
    });
    const oranYuzde = r.dogruluk_orani != null ? `%${(r.dogruluk_orani * 100).toFixed(1)}` : "—";
    // "tespit_edilemedi" (dedektör hiçbir aday bulamadı) ile "gorsel_okunamadi"
    // (dosya hiç açılamadı) ve "hata" (motor çağrısı sırasında istisna) BİLEREK
    // ayrı rozetlerle gösterilir -- hepsi aynı gri rozette birleştirilirse
    // "model değiştirince de hâlâ 0 tespit" gibi bir sonucun aslında "dosyalar
    // hiç okunamıyor" anlamına gelebileceği fark edilmez (bkz. camera_reader.py).
    const rozetler = {
      dogru: "success", yanlis: "danger", esik_altinda: "warning",
      tespit_edilemedi: "secondary", gorsel_okunamadi: "dark", hata: "danger",
      etiketlenemedi: "light",
    };
    const detaySatirlari = r.detaylar.map(d => {
      const rozetRenk = rozetler[d.sonuc] || "secondary";
      const notSatiri = d.hata_mesaji ? ` title="${escapeHtml(d.hata_mesaji)}"` : "";
      return `<tr>
        <td class="small">${escapeHtml(d.dosya)}</td>
        <td class="small">${escapeHtml(d.gercek_plaka || "—")}</td>
        <td class="small">${escapeHtml(d.okunan_plaka || "—")}</td>
        <td class="small">${d.guven != null ? d.guven.toFixed(2) : "—"}</td>
        <td class="small">${escapeHtml(d.kare_boyutu || "—")}</td>
        <td${notSatiri}><span class="badge bg-${rozetRenk} text-${["light"].includes(rozetRenk) ? "dark" : "white"}">${escapeHtml(d.sonuc)}</span></td>
      </tr>`;
    }).join("");
    _dogrulukTestiGecmisi.push({
      dedektor: r.dedektor_modeli, ocr: r.ocr_modeli, esik: govde.min_guven_skoru ?? null,
      kontrast, oran: r.dogruluk_orani, sure: r.ortalama_sure_ms,
    });
    _dogrulukTestiKarsilastirmasiniGoster();
    sonucEl.innerHTML = `
      <div class="alert alert-info py-2 px-3 mb-2">
        <strong>Doğruluk oranı: ${oranYuzde}</strong>
        (${r.dogru}/${r.toplam - r.etiketlenemedi} etiketli dosya doğru okundu)
        <div class="small mt-1">Dedektör: <code>${escapeHtml(r.dedektor_modeli || "—")}</code> ·
          OCR: <code>${escapeHtml(r.ocr_modeli || "—")}</code> ·
          Fotoğraf başına: ${r.ortalama_sure_ms != null ? r.ortalama_sure_ms + " ms" : "—"}
          ${r.canli_motor_mu === false ? '<span class="badge bg-secondary ms-1" title="Canlı sistem değiştirilmedi; ayrı bir test motoru (CPU) kullanıldı">ayrı test motoru</span>' : ""}</div>
      </div>
      <div class="small text-muted mb-2">
        Doğru: ${r.dogru} · Yanlış: ${r.yanlis} · Eşik altında: ${r.esik_altinda} ·
        Tespit edilemedi: ${r.tespit_edilemedi} · Görsel okunamadı: ${r.gorsel_okunamadi ?? 0} ·
        Hata: ${r.hata ?? 0} · Etiketlenemedi: ${r.etiketlenemedi}
      </div>
      <div class="table-responsive" style="max-height:320px;overflow-y:auto">
        <table class="table table-sm table-borderless mb-0">
          <thead><tr><th class="small">Dosya</th><th class="small">Gerçek</th><th class="small">Okunan</th><th class="small">Güven</th><th class="small">Kare</th><th class="small">Sonuç</th></tr></thead>
          <tbody>${detaySatirlari}</tbody>
        </table>
      </div>`;
  } catch (err) {
    sonucEl.innerHTML = `<div class="alert alert-danger py-2 px-3 small mb-0">${escapeHtml(err.message)}</div>`;
  } finally {
    buton.disabled = false;
    buton.innerHTML = '<i class="bi bi-play-fill"></i> Testi Çalıştır';
  }
}

// Sistem sekmesi açıldığında logları ve sağlık bilgisini otomatik yükle
// ---------------------- PERFORMANS (2026-11-09) ----------------------
let _pfGrafik = null;
const _PF_KUTULAR = [
  ["veritabani_ms", "Veritabanı", "bi-database", v => `${v} ms`],
  ["havuz_kullanim", "Bağlantı havuzu", "bi-diagram-2", (v, o) => `${o.havuz_dolu ?? "-"} / ${o.havuz_kapasite ?? "-"}`],
  ["istek_p95_ms", "Sayfa yanıtı (%95)", "bi-speedometer", v => `${v} ms`],
  ["dongu_ms", "İç gecikme", "bi-hourglass-split", v => `${v} ms`],
  ["akis_sayisi", "Açık canlı akış", "bi-camera-video", v => `${v}`],
  ["kayit_hatasi", "Kayıt gönderim hatası", "bi-exclamation-octagon", v => `${v} (son dk)`],
  ["islemci_sistem", "İşlemci", "bi-cpu", (v, o) => `%${Math.round(v)}` + (o.islemci_pts != null ? ` · PTS %${Math.round(o.islemci_pts)}` : "")],
  ["bellek_mb", "Bellek (PTS)", "bi-memory", v => `${v} MB`],
];
function _pfDurum(kod, v, esikler) {
  if (v == null) return "notr";
  const e = kod === "kayit_hatasi" ? 1 : esikler?.[kod];
  if (e == null) return "notr";
  return v > e ? "sorun" : v > e * 0.6 ? "uyari" : "iyi";
}
function _pfCiz(d) {
  const izgara = document.getElementById("pfIzgara");
  if (!izgara) return;
  const o = d.son, sorunlar = d.sorunlar || [];
  const rozet = document.getElementById("pfRozet");
  rozet.textContent = !o ? "Ölçülüyor" : sorunlar.length ? "Sorun var" : "Normal";
  rozet.className = `badge ms-1 ${!o ? "bg-secondary" : sorunlar.length ? "bg-danger" : "bg-success"}`;
  document.getElementById("pfZaman").textContent = o ? `Son ölçüm ${new Date(o.zaman).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" })}` : "";
  const sk = document.getElementById("pfSorunlar");
  sk.classList.toggle("d-none", !sorunlar.length);
  sk.innerHTML = sorunlar.map(s => `<div><i class="bi bi-exclamation-triangle-fill me-1"></i>${escapeHtml(s.mesaj)}</div>`).join("");
  if (!o) return;
  izgara.innerHTML = _PF_KUTULAR.map(([kod, ad, ikon, bicim]) => {
    const v = o[kod];
    return `<div class="pf-kutu ${_pfDurum(kod, v, d.esikler)}"><i class="bi ${ikon}"></i><span><small>${ad}</small><b>${v == null ? "—" : escapeHtml(bicim(v, o))}</b></span></div>`;
  }).join("");
  const ctx = document.getElementById("pfGrafik");
  if (!ctx || typeof Chart === "undefined") return;
  if (_pfGrafik) _pfGrafik.destroy();
  const g = d.gecmis || [];
  _pfGrafik = new Chart(ctx, {
    type: "line",
    data: {
      labels: g.map(x => new Date(x.zaman).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" })),
      datasets: [
        { label: "Sayfa yanıtı (ms)", data: g.map(x => x.istek_p95_ms), borderColor: "#3b6fd4", backgroundColor: "#3b6fd422", pointRadius: 0, tension: .2, yAxisID: "ms" },
        { label: "Veritabanı (ms)", data: g.map(x => x.veritabani_ms), borderColor: "#c0392b", pointRadius: 0, tension: .2, yAxisID: "ms" },
        { label: "İşlemci (%)", data: g.map(x => x.islemci_sistem), borderColor: "#8a94a6", borderDash: [4, 3], pointRadius: 0, tension: .2, yAxisID: "yuzde" },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
      scales: { ms: { beginAtZero: true, position: "left", title: { display: true, text: "ms" } },
                yuzde: { beginAtZero: true, max: 100, position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "%" } },
                x: { ticks: { maxTicksLimit: 12 } } },
    },
  });
}
async function performansYukle() {
  if (!rolYeterli("yonetici")) return;
  try { _pfCiz(await apiCagir("/performans")); } catch (e) { /* PTS yeniden başlarken düşebilir */ }
}
document.addEventListener("shown.bs.tab", (e) => {
  if (e.target?.dataset?.bsTarget === "#sistem-sekme") performansYukle();
});

document.querySelector('[data-bs-target="#sistem-sekme"]')?.addEventListener("click", () => {
  sistemSagliginiYukle(); loglariYukle(); sistemAyarlariYukle(); diskBilgisiYukle(); anprModelleriniYukle();
  bildirimAyarlariYukle(); merkezIzlemeYukle();
});

// ================================================================
// MERKEZİ İZLEME (2026-10-31): sağlık özetinin bakım firmasının merkezine
// gönderilmesi -- bkz. main.py "MERKEZİ İZLEME", backend/merkez_istemci.py.
// ================================================================
function _merkezDurumCiz(d) {
  const rozet = document.getElementById("merkezRozet");
  if (!rozet) return;
  const hata = d.aktif && d.son_hata;
  rozet.className = `badge text-bg-${!d.aktif ? "secondary" : hata ? "danger" : d.son_basarili ? "success" : "warning"}`;
  rozet.textContent = !d.aktif ? "Kapalı" : hata ? "Gönderilemiyor" : d.son_basarili ? "Bağlı" : "Bekliyor";
  document.getElementById("merkezAktif").checked = d.aktif;
  document.getElementById("merkezUrl").value = d.url || "";
  const anahtar = document.getElementById("merkezAnahtar");
  anahtar.value = "";
  anahtar.placeholder = d.anahtar_var ? `Kayıtlı (${d.anahtar_maskeli}) — değiştirmek için yazın` : "Merkez panelinden alınan anahtar";
  const aralik = document.getElementById("merkezAralik");
  if (![...aralik.options].some(o => o.value === String(d.aralik_sn))) aralik.add(new Option(`${d.aralik_sn} sn`, d.aralik_sn));
  aralik.value = String(d.aralik_sn);
  const satirlar = [];
  if (d.son_basarili) satirlar.push(`Son başarılı gönderim: ${escapeHtml(tarihFormatla(d.son_basarili))}`);
  if (hata) satirlar.push(`<span class="text-danger">Son deneme başarısız: ${escapeHtml(d.son_hata)}${d.ardisik_hata > 1 ? ` (${d.ardisik_hata} kez üst üste)` : ""}</span>`);
  document.getElementById("merkezDurum").innerHTML = satirlar.join("<br>");
}

async function merkezIzlemeYukle() {
  if (!document.getElementById("merkezForm") || !rolYeterli("yonetici")) return;
  try { _merkezDurumCiz(await apiCagir("/merkez-izleme")); }
  catch (e) { document.getElementById("merkezDurum").innerHTML = `<span class="text-danger">${escapeHtml(e.message)}</span>`; }
}

document.getElementById("merkezForm")?.addEventListener("submit", async (olay) => {
  olay.preventDefault();
  const govde = {
    aktif: document.getElementById("merkezAktif").checked,
    url: document.getElementById("merkezUrl").value.trim(),
    anahtar: document.getElementById("merkezAnahtar").value.trim() || null,
    aralik_sn: Number(document.getElementById("merkezAralik").value),
  };
  try {
    const d = await apiCagir("/merkez-izleme", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde) });
    _merkezDurumCiz(d);
    if (!d.aktif) toastGoster("Merkezi izleme kapatıldı.", "bilgi");
    else if (d.son_hata) toastGoster(`Kaydedildi ama gönderilemedi: ${d.son_hata}`, "hata");
    else toastGoster("Kaydedildi; sağlık özeti merkeze gönderildi.", "basari");
  } catch (e) { toastGoster(e.message, "hata"); }
});

async function merkezOzetGoster() {
  const kutu = document.getElementById("merkezOzet");
  if (!kutu.classList.contains("d-none")) { kutu.classList.add("d-none"); return; }
  try {
    kutu.textContent = JSON.stringify(await apiCagir("/merkez-izleme/ozet"), null, 2);
    kutu.classList.remove("d-none");
  } catch (e) { toastGoster(e.message, "hata"); }
}

// ================================================================
// BİLDİRİM AYARLARI (Webhook / Telegram) -- bu ekran daha önce yalnızca
// webhook destekliyordu ("Yeni Webhook Ekle"); 2026-09-26 kullanıcı isteği
// ("Telegram ile anlık dış bildirim") ile Telegram desteği ve eksik
// tetikleyici seçenekleri (şüpheli araç/bariyer hatası/disk hatası)
// eklendi -- bkz. main.py::_bildirim_tetikle, backend/telegram_bildirim.py.
// ================================================================

function bildirimTipDegisti() {
  const tip = document.getElementById("bildirimTip").value;
  const webhookMu = tip === "webhook";
  document.getElementById("bildirimWebhookAlani").classList.toggle("d-none", !webhookMu);
  const hedefGirdi = document.getElementById("bildirimHedef");
  const etiket = document.getElementById("bildirimHedefEtiket");
  if (webhookMu) {
    etiket.textContent = "Hedef URL";
    hedefGirdi.placeholder = "https://ornek.com/webhook";
  } else if (tip === "push") {
    // "push" tipinde hedef bir adres DEĞİL, hangi role gönderileceğini
    // belirten bir filtredir (bkz. backend/expo_push.py'nin başındaki
    // mimari not) -- serbest metin girdisi olarak kalıyor (yeni bir
    // dropdown eklemek yerine, backend zaten geçersiz bir değeri 400 ile
    // açıkça reddediyor, bkz. main.py::bildirim_ayari_ekle).
    etiket.textContent = "Hedef rol (hepsi / yonetici / operatör / güvenlik / izleyici)";
    hedefGirdi.placeholder = "hepsi";
  } else if (tip === "email") {
    etiket.textContent = "E-posta adresi";
    hedefGirdi.placeholder = "mudur@kurum.gov.tr";
  } else {
    etiket.textContent = "Telegram chat_id";
    hedefGirdi.placeholder = "123456789";
  }
}

let _bildirimAyarCache = [];

async function bildirimAyarlariYukle() {
  const el = document.getElementById("bildirimAyarTablo");
  if (!el || !rolYeterli("yonetici")) return;
  try {
    const ayarlar = await apiCagir("/bildirim/ayarlar");
    _bildirimAyarCache = ayarlar;
    const tetikleyiciEtiketleri = {
      hepsi: "Hepsi", yetkisiz: "Yetkisiz araç", kara_liste: "Kara liste",
      suresi_dolmus: "Süresi dolmuş", supheli_arac: "Şüpheli araç", klon_plaka: "Klon plaka şüphesi",
      resmi_arac: "Resmi araç uyarısı", sunucu_kesintisi: "Sunucu kapalı kaldı", sessiz_kamera: "Sessiz kamera", kamera_ayari: "Kamera ayarı", anpr_motoru: "Plaka motoru (ekran kartı)", yazilim_guncellemesi: "Yazılım güncellemesi", performans: "Performans sorunu", led_panel: "LED paneline yazılamıyor", led_ayar: "LED kartının ağ ayarı bozuk", arac_uyusmazligi: "Plaka-araç uyuşmazlığı", bariyer_hatasi: "Bariyer hatası", kamera_arizasi: "Kamera arızası",
      disk_hatasi: "Disk hatası", yedek_bozuk: "Otomatik yedek bozuk", yedek_hatasi: "Otomatik yedek alınamadı",
      disk_doluyor: "Disk doluluk erken uyarısı", sertifika_bitiyor: "HTTPS sertifikası bitiyor", gunluk_ozet: "Günlük özet (her sabah)",
    };
    el.innerHTML = ayarlar.map(a => `<tr>
      <td><strong>${escapeHtml(a.ad)}</strong></td>
      <td><span class="badge ${a.tip === "telegram" ? "bg-info text-dark" : a.tip === "push" ? "bg-primary" : "bg-secondary"}">${escapeHtml(a.tip)}</span></td>
      <td class="text-muted small text-truncate" style="max-width:150px" title="${escapeHtml(a.hedef)}">${escapeHtml(a.hedef)}</td>
      <td class="small">${escapeHtml(tetikleyiciEtiketleri[a.tetikleyici] || a.tetikleyici)}</td>
      <td>
        <div class="form-check form-switch mb-0">
          <input class="form-check-input" type="checkbox" role="switch" ${a.aktif ? "checked" : ""}
                 onchange="bildirimAktifToggle(${a.id})" aria-label="Aktif/Pasif">
        </div>
      </td>
      <td>
        <button class="btn btn-sm btn-outline-secondary" onclick="bildirimTestGonder(${a.id})" title="Test bildirimi gönder"><i class="bi bi-send"></i></button>
        <button class="btn btn-sm btn-outline-danger ms-1" onclick="bildirimSil(${a.id})"><i class="bi bi-trash"></i></button>
      </td>
    </tr>`).join("") || `<tr><td colspan="6" class="text-center text-muted py-3">Bildirim ayarı tanımlanmadı</td></tr>`;
  } catch (e) { _yuklemeHatasi("Bildirim ayarları", e); }
}

document.getElementById("bildirimForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const sonuc = document.getElementById("bildirimSonuc");
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await apiCagir("/bildirim/ayarlar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      ad: document.getElementById("bildirimAd").value,
      tip: document.getElementById("bildirimTip").value,
      hedef: document.getElementById("bildirimHedef").value,
      http_metot: document.getElementById("bildirimMetot").value,
      tetikleyici: document.getElementById("bildirimTetikleyici").value,
    })});
    sonuc.className = "small mt-2 text-success"; sonuc.textContent = "Bildirim ayarı kaydedildi.";
    e.target.reset(); bildirimTipDegisti(); bildirimAyarlariYukle();
  } catch (err) {
    sonuc.className = "small mt-2 text-danger"; sonuc.textContent = err.message;
  } finally {
    if (btn) btn.disabled = false;
  }
});

async function bildirimAktifToggle(id) {
  try {
    await apiCagir(`/bildirim/ayarlar/${id}/aktif`, { method: "PATCH" });
    bildirimAyarlariYukle();
  } catch (e) { toastGoster(e.message, "hata"); bildirimAyarlariYukle(); }
}

async function bildirimTestGonder(id) {
  try {
    const r = await apiCagir(`/bildirim/test/${id}`, { method: "POST" });
    if (r.basarili) {
      toastGoster(`Test bildirimi gönderildi (${r.tip})`, "basari");
    } else {
      toastGoster(`Test bildirimi başarısız: ${r.hata || "bilinmeyen hata"}`, "hata");
    }
  } catch (e) { toastGoster(e.message, "hata"); }
}

async function bildirimSil(id) {
  if (!(await onayAl("Bu bildirim ayarını silmek istiyor musunuz?"))) return;
  try {
    await apiCagir(`/bildirim/ayarlar/${id}`, { method: "DELETE" });
    toastGoster("Bildirim ayarı silindi", "basari");
    bildirimAyarlariYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}

// Denetim Kayıtları sekmesi açıldığında otomatik yükle (bkz. yukarıdaki
// denetimKayitlariniYukle -- aynı sistem-sekme deseni).
document.querySelector('[data-bs-target="#denetim-sekme"]')?.addEventListener("click", denetimKayitlariniYukle);

// ---------------------- YAZILIM GÜNCELLEMELERİ (2026-11-06) ----------------------
let _yazilimVeri = null, _yazilimIzleyici = null;
const _tarihSaat = (iso) => iso ? new Date(iso).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" }) : "—";
function _yazilimTabloCiz() {
  const tbody = document.getElementById("yazilimTablo");
  if (!tbody) return;
  const t = _yazilimVeri?.tarama;
  if (!t) { tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-3">Henüz taranmadı</td></tr>'; return; }
  const suzgec = document.getElementById("yazilimSuzgec")?.value || "onemli";
  const satirlar = t.paketler.filter(p => suzgec === "hepsi" || (p.aciklar || []).length || (suzgec === "onemli" && p.guncel_degil) || p.hata);
  tbody.innerHTML = satirlar.map(p => {
    const aciklar = p.aciklar || [];
    const acik = aciklar.length
      ? `<span class="badge bg-danger" title="${escapeHtml(aciklar.map(a => a.id + (a.ozet ? ": " + a.ozet : "")).join("\n"))}">${aciklar.length} açık</span>`
      : p.hata ? '<span class="text-muted">sorgulanamadı</span>' : '<span class="text-success"><i class="bi bi-check-circle"></i></span>';
    const not = p.tutulan ? `<span class="text-muted">${escapeHtml(p.tutulma_nedeni || "Otomatik güncellenmez")}</span>`
      : p.yeniden_baslatma === false && aciklar.length ? "Kurulum aracı (PTS yeniden başlatılmadan güncellenir)"
      : aciklar.length && !p.onerilen ? '<span class="text-warning">Henüz düzeltilmiş sürüm yok</span>'
      : aciklar.length ? "Güvenlik güncellemesi" : p.guncel_degil ? '<span class="text-muted">Yeni sürüm var (gerekmedikçe güncellenmez)</span>' : "";
    return `<tr><td class="fw-semibold">${escapeHtml(p.ad)}</td><td>${escapeHtml(p.surum)}</td>
      <td>${p.onerilen ? `<b>${escapeHtml(p.onerilen)}</b>` : "—"}</td><td>${escapeHtml(p.en_yeni || "—")}</td><td>${acik}</td><td class="small">${not}</td></tr>`;
  }).join("") || '<tr><td colspan="6" class="text-center text-muted py-3">Gösterilecek kütüphane yok</td></tr>';
}
function _yazilimCiz(v) {
  _yazilimVeri = v;
  const t = v.tarama, ikon = document.getElementById("yazilimDurumIkon");
  const baslik = document.getElementById("yazilimDurumBaslik"), alt = document.getElementById("yazilimDurumAlt");
  if (!baslik) return;
  const rozet = document.getElementById("yazilimAcikRozet");
  if (rozet) { const _n = (t?.acik_paket || 0) - (t?.tutulan_acik_paket || 0); rozet.textContent = _n || ""; rozet.classList.toggle("d-none", !_n); }
  if (!t) {
    ikon.innerHTML = '<i class="bi bi-shield"></i>'; ikon.className = "fs-2 text-muted";
    baslik.textContent = "Henüz taranmadı";
  } else if (t.acik_paket && t.acik_paket === t.tutulan_acik_paket) {
    // Açıklar yalnız sabitlenmiş kütüphanelerde: yöneticinin yapacağı bir şey yok.
    ikon.innerHTML = '<i class="bi bi-shield-exclamation"></i>'; ikon.className = "fs-2 text-warning";
    baslik.textContent = `Açıklar yalnız sabitlenmiş ${t.acik_paket} kütüphanede`;
  } else if (t.acik_paket) {
    ikon.innerHTML = '<i class="bi bi-shield-exclamation"></i>'; ikon.className = "fs-2 text-danger";
    baslik.textContent = `${t.acik_paket} kütüphanede ${t.acik_sayisi} bilinen güvenlik açığı`;
  } else {
    ikon.innerHTML = '<i class="bi bi-shield-check"></i>'; ikon.className = "fs-2 text-success";
    baslik.textContent = "Bilinen güvenlik açığı yok";
  }
  if (t) alt.textContent = `Son tarama: ${_tarihSaat(t.zaman)} · ${t.paketler.length} kütüphane` + (t.hata ? ` · ${t.hata} tanesi sorgulanamadı (internet bağlantısı?)` : "");
  document.getElementById("yazilimSiklik").value = v.siklik || "haftalik";
  const planKutu = document.getElementById("yazilimPlan");
  planKutu.classList.toggle("d-none", !v.plan.length);
  document.getElementById("yazilimPlanListe").innerHTML = v.plan.map(p => `<li>${escapeHtml(p.ad)} ${escapeHtml(p.eski)} → <b>${escapeHtml(p.yeni)}</b>` +
    (p.yeniden_baslatma === false ? ' <span class="text-muted">(yeniden başlatma gerekmez)</span>' : "") + "</li>").join("");
  document.getElementById("yazilimUygulaBtn").disabled = v.suruyor || v.uygulama_kapali;
  document.getElementById("yazilimUygulaBtn").title = v.uygulama_kapali ? "Bu kurulumda (demo) güncelleme uygulanamaz" : "";
  const d = v.durum, kart = document.getElementById("yazilimIslemKart");
  kart.classList.toggle("d-none", !d);
  document.getElementById("yazilimGeriAlBtn").classList.toggle("d-none", !v.yedek_var || v.suruyor);
  if (d) {
    const sonuc = v.suruyor ? '<span class="badge bg-info text-dark"><span class="spinner-border spinner-border-sm me-1"></span>Sürüyor</span>'
      : d.basarili === false ? '<span class="badge bg-danger">Başarısız</span>' : d.basarili ? '<span class="badge bg-success">Tamamlandı</span>' : '<span class="badge bg-secondary">—</span>';
    document.getElementById("yazilimIslem").innerHTML = `<div class="mb-2">${sonuc} <b>${d.islem === "geri_al" ? "Geri alma" : "Güncelleme"}</b>
      · ${_tarihSaat(d.baslangic)}${d.mesaj ? ` · ${escapeHtml(d.mesaj)}` : ""}</div>
      <ul class="mb-1">${(d.adimlar || []).map(a => `<li>${escapeHtml(a)}</li>`).join("")}</ul>
      ${d.izleme ? `<div class="text-muted"><i class="bi bi-activity me-1"></i>${escapeHtml(d.izleme)}</div>` : ""}`;
  }
  clearTimeout(_yazilimIzleyici);
  if (v.suruyor) _yazilimIzleyici = setTimeout(yazilimGuncellemeleriYukle, 10000);
  _yazilimTabloCiz();
}
async function yazilimGuncellemeleriYukle() {
  if (!rolYeterli("yonetici")) return;
  try { _yazilimCiz(await apiCagir("/yazilim-guncellemeleri")); }
  catch (e) {
    // Güncelleme sırasında PTS yeniden başlarken istek düşebilir: biraz sonra yeniden dene.
    if (_yazilimVeri?.suruyor) { clearTimeout(_yazilimIzleyici); _yazilimIzleyici = setTimeout(yazilimGuncellemeleriYukle, 10000); }
    else toastGoster(e.message, "hata");
  }
}
async function yazilimTara() {
  const btn = document.getElementById("yazilimTaraBtn");
  btn.disabled = true; btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Taranıyor…';
  try { _yazilimCiz(await apiCagir("/yazilim-guncellemeleri/tara", { method: "POST" })); toastGoster("Tarama tamamlandı", "basari"); }
  catch (e) { toastGoster(e.message, "hata"); }
  finally { btn.disabled = false; btn.innerHTML = '<i class="bi bi-search me-1"></i>Şimdi tara'; }
}
async function yazilimSiklikKaydet() {
  try {
    _yazilimCiz(await apiCagir("/yazilim-guncellemeleri/ayar", { method: "PUT", body: JSON.stringify({ siklik: document.getElementById("yazilimSiklik").value }) }));
    toastGoster("Otomatik tarama ayarı kaydedildi", "basari");
  } catch (e) { toastGoster(e.message, "hata"); }
}
function _yazilimElleKomut(r) {
  const kutu = document.getElementById("yazilimElleKomut");
  kutu.classList.toggle("d-none", r.basladi);
  if (!r.basladi) kutu.innerHTML = `<b>Otomatik başlatılamadı.</b> ${escapeHtml(r.aciklama || "")}<br>Sunucuda, <b>Yönetici</b> PowerShell'de çalıştırın:
    <code class="d-block mt-1 user-select-all">${escapeHtml(r.komut)}</code>`;
}
async function yazilimUygula() {
  const plan = _yazilimVeri?.plan || [];
  if (!plan.length) return;
  const liste = plan.map(p => `${p.ad} ${p.eski} → ${p.yeni}`).join(", ");
  const yenidenBaslar = plan.some(p => p.yeniden_baslatma !== false);
  if (!(await onayAl(`${liste}. ` + (yenidenBaslar
    ? "PTS yaklaşık 1 dakika yeniden başlayacak (kameralar ve paneller kısa süre kesilir); sonra 3 dakika izlenecek, sorun olursa eski sürümlere dönülecek. Yoğun olmayan bir saatte yapın."
    : "Yalnız kurulum aracı güncellenecek; PTS yeniden başlatılmayacak, kameralar ve paneller etkilenmez."),
    { baslik: "Güvenlik güncellemeleri uygulansın mı?", onayMetni: "Uygula", guvenli: true }))) return;
  try {
    const r = await apiCagir("/yazilim-guncellemeleri/uygula", { method: "POST" });
    _yazilimElleKomut(r);
    if (r.basladi) toastGoster("Güncelleme başladı; bu sayfa durumu kendiliğinden gösterecek", "basari");
    yazilimGuncellemeleriYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}
async function yazilimGeriAl() {
  if (!(await onayAl("Son güncellemeden önceki kütüphane sürümlerine dönülecek ve PTS yeniden başlatılacak.",
    { baslik: "Eski sürümlere geri alınsın mı?", onayMetni: "Geri al" }))) return;
  try {
    const r = await apiCagir("/yazilim-guncellemeleri/geri-al", { method: "POST" });
    _yazilimElleKomut(r);
    yazilimGuncellemeleriYukle();
  } catch (e) { toastGoster(e.message, "hata"); }
}
document.addEventListener("shown.bs.tab", (e) => {
  if (e.target?.dataset?.bsTarget === "#guncelleme-sekme") yazilimGuncellemeleriYukle();
});

// ================================================================
// KAMERA DUVARI — TAM EKRAN
// ================================================================

function kameraDuvariFullscreen() {
  const duvar = document.getElementById("kameraDuvari");
  if (!duvar) return;
  if (!document.fullscreenElement) {
    duvar.requestFullscreen().catch(err => console.warn("Fullscreen reddedildi:", err));
  } else {
    document.exitFullscreen();
  }
}

document.addEventListener("fullscreenchange", () => {
  const btn = document.getElementById("fullscreenBtn");
  if (!btn) return;
  btn.innerHTML = document.fullscreenElement
    ? '<i class="bi bi-fullscreen-exit"></i> Küçült'
    : '<i class="bi bi-arrows-fullscreen"></i> Tam ekran';
});

// Çift tıkla tek kamera tam ekran
document.addEventListener("dblclick", (e) => {
  const tile = e.target.closest(".camera-tile");
  if (!tile) return;
  if (!document.fullscreenElement) {
    tile.requestFullscreen().catch(() => {});
  } else {
    document.exitFullscreen();
  }
});

// ================================================================
// TÜMÜNÜ OKUNDU
// ================================================================

async function alarmHepsiniOku() {
  try {
    const r = await apiCagir("/alarmlar/tumu-okundu", { method: "POST" });
    toastGoster(`${r.guncellenen} alarm okundu işaretlendi`, "basari");
    panelYenile();
  } catch (e) {
    toastGoster(e.message, "hata");
  }
}

// ================================================================
// SİSTEM AYARLARI
// ================================================================

async function sistemAyarlariYukle() {
  try {
    const ayarlar = await apiCagir("/sistem/ayarlar");
    const el = document.getElementById("sistemAyarlariPaneli");
    if (!el) return;
    // SADE GÖRÜNÜM (2026-10-31, kullanıcı isteği): kısa etiket + birim; uzun açıklama
    // yalnız ⓘ'ye basınca açılır. Ayar anahtarları ve alan id'leri değişmedi.
    const satirlar = [
      { key: "min_tanima_guveni", grup: "okuma", label: "Kare okuma güveni", birim: "0–1", step: "0.05", oran: true,
        yardim: "Kameradan gelen tek bir karedeki okumanın oylamaya katılması için gereken en düşük güven." },
      { key: "otomatik_kayit_min_guven_skoru", grup: "okuma", label: "Kayıt güven eşiği", birim: "0–1", step: "0.01", oran: true,
        yardim: "Okuma tamamlandıktan sonra geçişin kaydedilmesi için gereken güven. Hatalı okumaların kayıtları şişirmesini önler (varsayılan 0,97)." },
      { key: "otomatik_kayit_min_guven_skoru_bilinen_arac", grup: "okuma", label: "Kayıtlı araç eşiği", birim: "0–1", step: "0.01", oran: true,
        yardim: "Kayıtlı (personel/abone) bir plakayla eşleşen okuma, genel eşiğin altında kalsa da bu eşiği geçerse kaydedilir (varsayılan 0,80). Kayıtlı aracın kötü ışıkta girişte kaydedilmemesini önler." },
      { key: "tekrar_gecikme_sn", grup: "tekrar", label: "Aynı kamerada tekrar", birim: "sn",
        yardim: "Bariyer önünde bekleyen araç bu süre içinde aynı kamerada yeniden kaydedilmez." },
      { key: "capraz_kamera_tekrar_penceresi_sn", grup: "tekrar", label: "Kameralar arası tekrar", birim: "sn",
        yardim: "Giriş ve çıkış kameraları aynı yolu görüyorsa tek geçiş iki kayıt oluşturabilir; bu süre içinde diğer kameradan gelen aynı plaka yeni kayıt sayılmaz. 0 = kapalı." },
      { key: "supheli_esik", grup: "tekrar", label: "Şüpheli araç eşiği", birim: "red/saat",
        yardim: "Bir saat içinde bu kadar kez geri çevrilen araç şüpheli sayılır ve alarm verilir." },
      { key: "klon_sure_dk", grup: "tekrar", label: "Klon plaka süresi", birim: "dk",
        yardim: "Aynı plaka bu süre içinde iki ayrı kapıdan aynı yönde geçerse klon plaka alarmı verilir. 0 = kapalı." },
      { key: "iceride_ziyaretci_uyari_saat", grup: "iceride", label: "Ziyaretçi içeride uyarısı", birim: "saat",
        yardim: "Ziyaretçi bu kadar saattir içerideyse uyarı verilir. 0 = kapalı." },
      { key: "iceride_takip_gun", grup: "iceride", label: "İçeride sayılma süresi", birim: "gün",
        yardim: "Son geçişi bundan eski olan araç 'içeride' listesinde sayılmaz (çıkışı okunmamış araçlar sonsuza kadar içeride görünmesin)." },
      { key: "goruntu_saklama_gun", grup: "saklama", label: "Görüntü saklama", birim: "gün",
        yardim: "Bu süreden eski araç fotoğrafları silinir; geçiş kaydı kalır." },
      { key: "kayit_anonimlestirme_gun", grup: "saklama", label: "KVKK kayıt silme", birim: "gün",
        yardim: "Bu süreden eski geçişlerin plaka, kişi, not ve görüntü bilgisi kalıcı olarak silinir; geri alınamaz. 0 = kapalı, en az 30." },
      { key: "otomatik_yedek_saklama_gun", grup: "yedek", label: "Yedek saklama", birim: "gün",
        yardim: "Bu süreden eski otomatik yedekler silinir. 0 = süresiz sakla. (SQL Server'da yedekler 14 gün döngüsel saklanır.)" },
      { key: "disk_uyari_esik_yuzde", grup: "genel", label: "Disk uyarı eşiği", birim: "%",
        yardim: "Veritabanı, görüntü ya da yedek diski bu doluluğa ulaşınca disk dolmadan önce alarm ve bildirim verilir (50–99)." },
      { key: "panel_yenileme_sn", grup: "genel", label: "Panel yenileme", birim: "sn",
        yardim: "Panelin verileri kendiliğinden yenileme aralığı." },
    ];
    const kutular = {
      alarm_otomatik_okundu: { grup: "tekrar", label: "Araç yeniden geçince eski alarmları okundu say",
        yardim: "Yetkisiz/süresi dolmuş alarmları için geçerlidir; kara liste ve şüpheli araç alarmları okunmadan kalır.",
        acik: ayarlar.alarm_otomatik_okundu !== false },
      bildirim_her_geciste_foto: { grup: "tekrar", label: "Bildirimlerde her geçişe fotoğraf ekle",
        yardim: "Kapalıyken Telegram ve e-postaya fotoğraf yalnız alarmlarda (kara liste, tanımsız araç, klon plaka…) gider. Açıkken tanımlı araçların olağan geçişleri de fotoğraflı gider; çok geçişli kapılarda mesaj sayısı ve veri kullanımı artar.",
        acik: !!ayarlar.bildirim_her_geciste_foto },
      bilinen_plaka_duzeltme_aktif: { grup: "okuma", label: "Kayıtlı plakaya göre tek harf düzeltmesi",
        yardim: "Okunan plaka kayıtlı bir plakadan yalnız bir karakter farklıysa kayıtlı plakaya düzeltilir.",
        acik: !!ayarlar.bilinen_plaka_duzeltme_aktif },
      otomatik_yedek_aktif: { grup: "yedek", label: "Günlük otomatik yedek", acik: !!ayarlar.otomatik_yedek_aktif,
        yardim: "Veritabanı çalışırken bile tutarlı bir kopyası günde bir alınır. Afete karşı yedek klasörünü ayrı bir diske yönlendirin." },
      disk_izleme_aktif: { grup: "genel", label: "Disk doluluğunu izle", acik: !!ayarlar.disk_izleme_aktif,
        yardim: "Diskler 30 dakikada bir kontrol edilir; eşik aşılınca alarm ve bildirim verilir." },
    };
    const gruplar = [
      ["okuma", "bi-eye", "Plaka okuma"], ["tekrar", "bi-bell", "Tekrar ve alarmlar"], ["iceride", "bi-box-arrow-in-right", "İçerideki araçlar"],
      ["saklama", "bi-shield-lock", "Saklama ve KVKK"], ["yedek", "bi-hdd-stack", "Yedekleme"], ["genel", "bi-sliders", "Disk ve panel"],
    ];
    const yardimDugme = (id, metin) => metin ? `<button type="button" class="ayar-bilgi" aria-label="Açıklama" aria-expanded="false"
      onclick="const y=document.getElementById('${id}_yardim');y.hidden=!y.hidden;this.setAttribute('aria-expanded',!y.hidden)"><i class="bi bi-info-circle"></i></button>` : "";
    const yardimMetni = (id, metin) => metin ? `<div class="ayar-yardim" id="${id}_yardim" hidden>${escapeHtml(metin)}</div>` : "";
    const sayiSatiri = s => `<div class="ayar-satir">
        <label for="ayar_${s.key}">${escapeHtml(s.label)}</label>${yardimDugme(`ayar_${s.key}`, s.yardim)}
        <div class="input-group input-group-sm ayar-deger">
          <input type="number" ${s.oran ? `step="${s.step}" min="0" max="1"` : 'min="0"'} class="form-control" id="ayar_${s.key}" value="${escapeHtml(String(ayarlar[s.key] ?? ""))}">
          <span class="input-group-text">${escapeHtml(s.birim)}</span></div>
      </div>${yardimMetni(`ayar_${s.key}`, s.yardim)}`;
    const kutuSatiri = ([key, k]) => `<div class="ayar-satir">
        <div class="form-check form-switch mb-0"><input type="checkbox" class="form-check-input" role="switch" id="ayar_${key}" ${k.acik ? "checked" : ""}>
          <label class="form-check-label" for="ayar_${key}">${escapeHtml(k.label)}</label></div>${yardimDugme(`ayar_${key}`, k.yardim)}
      </div>${yardimMetni(`ayar_${key}`, k.yardim)}`;
    const grupHtml = ([ad, ikon, baslik]) => {
      let icerik = Object.entries(kutular).filter(([, k]) => k.grup === ad).map(kutuSatiri).join("")
        + satirlar.filter(s => s.grup === ad).map(sayiSatiri).join("");
      if (ad === "yedek") {
        icerik += `<div id="sqliteYedekKlasoruAlani" class="mt-2"><label class="form-label small text-muted mb-1" for="ayar_otomatik_yedek_klasoru">Yedek klasörü</label>
            <input type="text" class="form-control form-control-sm" id="ayar_otomatik_yedek_klasoru" value="${escapeHtml(String(ayarlar.otomatik_yedek_klasoru ?? ""))}"></div>
          <div id="mssqlYedekKlasoruAlani" class="mt-2 d-none"><label class="form-label small text-muted mb-1" for="ayar_mssql_yedek_klasoru">SQL Server yedek klasörü</label>
            <input type="text" class="form-control form-control-sm" id="ayar_mssql_yedek_klasoru" placeholder="Boş = SQL Server'ın varsayılanı (önerilir)" value="${escapeHtml(String(ayarlar.mssql_yedek_klasoru ?? ""))}"></div>
          <div id="otomatikYedekDurumu" class="small mt-2"></div>`;
      }
      return `<div class="col-md-6 col-xl-4"><section class="ayar-grup"><h6><i class="bi ${ikon}"></i>${baslik}</h6>${icerik}</section></div>`;
    };
    el.innerHTML = `<form id="sistemAyarlariForm" data-rol-min="yonetici">
      <div class="row g-3">${gruplar.map(grupHtml).join("")}</div>
      <div class="d-flex align-items-center justify-content-end gap-3 mt-3 pt-3 border-top">
        ${rolYeterli("yonetici") ? '<span class="small text-muted me-auto"><i class="bi bi-info-circle"></i> simgesine basarak ayarın açıklamasını görebilirsiniz.</span>'
          : '<span class="small text-muted me-auto"><i class="bi bi-lock-fill"></i> Bu ayarları sadece yönetici değiştirebilir.</span>'}
        <button type="submit" class="btn btn-sm btn-primary px-4"><i class="bi bi-save"></i> Kaydet</button></div></form>`;
    document.getElementById("sistemAyarlariForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const guncel = {};
      satirlar.forEach(s => { guncel[s.key] = Number(document.getElementById(`ayar_${s.key}`).value); });
      guncel.bilinen_plaka_duzeltme_aktif = document.getElementById("ayar_bilinen_plaka_duzeltme_aktif").checked;
      guncel.alarm_otomatik_okundu = document.getElementById("ayar_alarm_otomatik_okundu").checked;
      guncel.bildirim_her_geciste_foto = document.getElementById("ayar_bildirim_her_geciste_foto").checked;
      guncel.otomatik_yedek_aktif = document.getElementById("ayar_otomatik_yedek_aktif").checked;
      guncel.otomatik_yedek_klasoru = document.getElementById("ayar_otomatik_yedek_klasoru").value;
      guncel.mssql_yedek_klasoru = document.getElementById("ayar_mssql_yedek_klasoru").value;
      guncel.disk_izleme_aktif = document.getElementById("ayar_disk_izleme_aktif").checked;
      const kvkkGun = guncel.kayit_anonimlestirme_gun;
      if (kvkkGun > 0 && kvkkGun !== Number(ayarlar.kayit_anonimlestirme_gun || 0) &&
          !(await onayAl(`${kvkkGun} günden eski TÜM geçişlerin plaka, kişi, not ve görüntü bilgisi kalıcı olarak silinecek. Bu işlem geri alınamaz.`,
            { baslik: "Eski kayıtlar silinsin mi?", onayMetni: "Evet, sil" }))) return;
      // DÜZELTME (2026-09-25): bu gönderim işleyicisinde try/catch YOKTU --
      // backend'in yeni ayar doğrulaması (Patch #100) geçersiz bir değeri
      // (ör. panel yenileme 1 sn) 400 ile reddettiğinde kullanıcı yalnızca
      // genel "yakalanmamış hata" bildirimini görüyordu, HANGİ alanın neden
      // reddedildiğini değil. Ayrıca çifte gönderim koruması eklendi.
      const btn = ev.target.querySelector('button[type="submit"]');
      if (btn) btn.disabled = true;
      try {
        await apiCagir("/sistem/ayarlar", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(guncel) });
        toastGoster("Sistem ayarları kaydedildi", "basari");
        // Yeni yenileme aralığı sayfa yeniden yüklenmeden hemen geçerli olsun.
        _panelYenilemeAraliginiUygula(guncel.panel_yenileme_sn);
        otomatikYedekDurumunuYukle();
      } catch (err) {
        toastGoster("Ayarlar kaydedilemedi: " + err.message, "hata");
      } finally {
        if (btn) btn.disabled = false;
      }
    });
    rolBazliArayuzuUygula();
    if (rolYeterli("yonetici")) otomatikYedekDurumunuYukle();
  } catch (e) { _yuklemeHatasi("Sistem ayarları", e); }
}

// DÜZELTME (2026-09-25): otomatik yedekleme arka planda sessizce çalıştığı
// için, bir yöneticinin "gerçekten çalışıyor mu" sorusuna panelden cevap
// bulabilmesi gerekir -- bkz. main.py::otomatik_yedekleri_listele.
//
// DÜZELTME (2026-09-26, kullanıcı isteği: "yedek dosyasının gerçekten sağlam
// olduğunu otomatik doğrulama"): yalnızca "yedek alındı" değil, artık
// "bütünlüğü doğrulandı mı" bilgisi de gösteriliyor -- bkz.
// main.py::_yedek_dosyasi_saglam_mi. Bu özellikten ÖNCE alınmış eski
// yedekler `saglam: null` döner ("Henüz doğrulanmadı"); "Şimdi Doğrula"
// düğmesiyle istendiğinde kontrol edilebilir.
async function otomatikYedekDurumunuYukle() {
  const el = document.getElementById("otomatikYedekDurumu");
  if (!el) return;
  try {
    const veri = await apiCagir("/sistem/yedek/otomatik-liste");
    // SQL Server kurulumu (2026-10-05, kullanıcı geri bildirimi: panel "ilk
    // yedek en geç 6 saat içinde alınır" diyordu ama SQL Server'da hiç otomatik
    // yedek alınmıyordu): ayrı, açıklayıcı bir görünüm -- bkz.
    // _mssqlYedekDurumunuCiz.
    document.getElementById("mssqlYedekKlasoruAlani")?.classList.toggle("d-none", veri.mod !== "mssql");
    document.getElementById("sqliteYedekKlasoruAlani")?.classList.toggle("d-none", veri.mod === "mssql");
    if (veri.mod === "mssql") { _mssqlYedekDurumunuCiz(el, veri); return; }
    if (!veri.yedekler.length) {
      el.className = "small mt-2 text-muted";
      el.textContent = "Henüz otomatik yedek alınmadı. İlk yedek en geç 6 saat içinde alınır.";
      return;
    }
    const son = veri.yedekler[0];
    const boyutMb = (son.boyut_bayt / (1024 * 1024)).toFixed(1);
    let saglamlikRozeti;
    if (son.saglam === true) {
      saglamlikRozeti = '<span class="badge bg-success">Bütünlük doğrulandı ✓</span>';
    } else if (son.saglam === false) {
      saglamlikRozeti = '<span class="badge bg-danger">BOZUK — geri yüklenemeyebilir!</span>';
    } else {
      saglamlikRozeti = '<span class="badge bg-secondary">Henüz doğrulanmadı</span>';
    }
    el.className = "small mt-2 text-muted";
    el.innerHTML = `Son yedek: <strong>${new Date(son.tarih_saat).toLocaleString("tr-TR")}</strong> · ${boyutMb} MB · ${veri.yedekler.length} yedek
      <span class="text-break d-block">Klasör: ${escapeHtml(veri.klasor)}</span>
      ${saglamlikRozeti}
      ${rolYeterli("yonetici") ? `<button type="button" class="btn btn-sm btn-outline-secondary ms-2 py-0" onclick="otomatikYedekDogrula('${encodeURIComponent(son.dosya_adi)}')"><i class="bi bi-shield-check"></i> Şimdi Doğrula</button>` : ""}`;
  } catch (e) {
    _yuklemeHatasi("Otomatik yedek durumu", e);
  }
}

function _mssqlYedekDurumunuCiz(el, veri) {
  // Sade görünüm (2026-10-31): son yedek tek satır; önceki yedekler ve klasör "Ayrıntı"da.
  const boyutMb = (b) => (b / (1024 * 1024)).toFixed(1);
  const son = veri.yedekler[0];
  const parcalar = [];
  if (veri.hata) parcalar.push(`<div class="text-danger"><i class="bi bi-x-octagon-fill"></i> ${escapeHtml(veri.hata)}</div>`);
  if (veri.uyari) parcalar.push(`<div class="text-danger fw-bold"><i class="bi bi-exclamation-triangle-fill"></i> ${escapeHtml(veri.uyari)}</div>`);
  parcalar.push(son
    ? `<div><i class="bi bi-check-circle text-success"></i> Son yedek: <strong>${new Date(son.tarih_saat).toLocaleString("tr-TR")}</strong> · ${boyutMb(son.boyut_bayt)} MB</div>`
    : '<div class="text-muted">Henüz yedek yok.</div>');
  const eski = veri.yedekler.slice(1, 4).map(y => `<li>${new Date(y.tarih_saat).toLocaleString("tr-TR")} · ${escapeHtml(y.dosya_adi)}</li>`).join("");
  parcalar.push(`<details class="mt-1 text-muted"><summary>Ayrıntı</summary>
    ${son ? `<div class="text-break">Dosya: ${escapeHtml(son.yol)}</div>` : ""}
    ${eski ? `<div>Önceki yedekler:</div><ul class="mb-1 ps-3">${eski}</ul>` : ""}
    <div class="text-break">Klasör (SQL Server makinesinde): ${escapeHtml(veri.klasor || "belirlenemedi")}</div>
    <div>Otomatik yedek son yedek 20 saatten eskiyse günde en fazla bir kez alınır, 14 gün saklanır. SSMS'ten elle alınan yedekler de listelenir.</div></details>`);
  if (rolYeterli("yonetici")) {
    parcalar.push(`<div class="mt-2 d-flex gap-2 flex-wrap">
      <button type="button" class="btn btn-sm btn-outline-primary py-0" onclick="veritabaniIndir()" id="mssqlSimdiYedekBtn"><i class="bi bi-hdd-fill"></i> Şimdi Yedekle</button>
      ${son ? `<button type="button" class="btn btn-sm btn-outline-secondary py-0" onclick="otomatikYedekDogrula('${encodeURIComponent(son.dosya_adi)}')"><i class="bi bi-shield-check"></i> Son Yedeği Doğrula</button>` : ""}
    </div>`);
  }
  el.className = "small mt-2";
  el.innerHTML = parcalar.join("");
}

async function otomatikYedekDogrula(dosyaAdiKodlu) {
  const dosyaAdi = decodeURIComponent(dosyaAdiKodlu);
  try {
    const r = await apiCagir(`/sistem/yedek/otomatik-liste/${encodeURIComponent(dosyaAdi)}/dogrula`, { method: "POST" });
    if (r.saglam === null || r.saglam === undefined) {
      toastGoster(`Yedek doğrulanamadı (bozuk olduğu anlamına gelmez): ${r.hata || "bilinmeyen neden"}`, "uyari");
    } else {
      toastGoster(r.saglam ? "Yedek dosyası sağlam (bütünlük doğrulandı) ✓" : `Yedek dosyası BOZUK: ${r.hata}`, r.saglam ? "basari" : "hata");
    }
  } catch (e) {
    toastGoster(e.message, "hata");
  } finally {
    otomatikYedekDurumunuYukle();
  }
}

// ================================================================
// DİSK YÖNETİMİ
// ================================================================

async function diskBilgisiYukle() {
  try {
    const d = await apiCagir("/sistem/disk-kullanimi");
    const el = document.getElementById("diskBilgisi");
    if (!el) return;
    // DÜZELTME (2026-09-26, kullanıcı isteği: "diskin gerçekten dolmasına
    // karşı erken uyarı"): görüntü klasörünün baytıyla birlikte, izlenen
    // her diskin GERÇEK doluluk yüzdesi de gösteriliyor -- eşiği aşan bir
    // disk kırmızı rozetle öne çıkar (arka planda zaten alarm/bildirim
    // üretiliyor, bkz. main.py::_disk_izleme_dongu; bu yalnızca panelden de
    // görülebilmesi için).
    const diskSatirlari = (d.diskler || []).map(disk => {
      if (disk.kullanim_yuzdesi === null || disk.kullanim_yuzdesi === undefined) {
        return `<div>${escapeHtml(disk.etiket)}: <span class="text-muted">okunamadı</span></div>`;
      }
      const uyari = disk.kullanim_yuzdesi >= d.uyari_esigi_yuzde;
      const rozetSinif = uyari ? "text-danger fw-bold" : "text-muted";
      return `<div>${escapeHtml(disk.etiket)}: <span class="${rozetSinif}">%${disk.kullanim_yuzdesi}${uyari ? " ⚠ DOLUYOR" : ""}</span></div>`;
    }).join("");
    el.innerHTML = `<span class="fw-bold">${d.goruntu_mb} MB</span> — ${d.goruntu_sayisi} görüntü dosyası${diskSatirlari ? `<div class="mt-1">${diskSatirlari}</div>` : ""}`;
  } catch (e) {
    // DÜZELTME (2026-09-25): bu catch bloğu tamamen boştu -- istek
    // başarısız olduğunda disk bilgisi alanı eski (belki hiç
    // doldurulmamış) haliyle sessizce kalıyor, hatanın hiçbir izi
    // konsolda bile görünmüyordu. En azından konsola loglayıp alanda
    // "bilinmiyor" göster.
    console.error("Disk bilgisi yüklenemedi:", e);
    const el = document.getElementById("diskBilgisi");
    if (el) el.innerHTML = `<span class="text-muted">Disk bilgisi alınamadı</span>`;
  }
}

async function goruntuleriTemizle() {
  const gun = document.getElementById("temizleGun")?.value || 30;
  if (!(await onayAl(`${gun} günden eski görüntüler silinecek. Emin misiniz?`))) return;
  try {
    const r = await apiCagir(`/sistem/goruntu-temizle?gun=${gun}`, { method: "POST" });
    toastGoster(`${r.silinen_goruntu} görüntü silindi`, "basari");
  } catch (e) {
    toastGoster("Görüntüler temizlenemedi: " + e.message, "hata");
  }
  diskBilgisiYukle();
}

// "Güven eşiği" filtresi (2026-09-17) devreye alınmadan ÖNCE zaten kaydedilmiş,
// düşük güvenli OTOMATİK tespit kayıtlarını geriye dönük temizler (bkz.
// main.py::dusuk_guven_kayitlarini_temizle). Yeni tespitler zaten kayıt
// oluşturulmadan elenir -- bu düğme yalnızca eski birikmiş kayıtlar içindir.
async function dusukGuvenliKayitlariTemizle() {
  if (!(await onayAl("Sistem Ayarları'ndaki eşiğin ALTINDA kalan, elle girilmemiş tüm otomatik tespit kayıtları (ve görselleri) kalıcı olarak silinecek. Emin misiniz?"))) return;
  try {
    const r = await apiCagir("/sistem/dusuk-guven-temizle", { method: "POST" });
    toastGoster(`${r.silinen_kayit} kayıt, ${r.silinen_goruntu} görüntü silindi (eşik: %${Math.round(r.esik * 100)})`, "basari");
    diskBilgisiYukle();
  } catch (err) {
    toastGoster(err.message, "hata");
  }
}

async function veritabaniIndir() {
  // NOT: window.open(...) burada KULLANILAMAZ — yeni sekme açılışı taze bir
  // üst düzey (top-level) gezinme başlatır ve apiCagir()'ın sessionStorage'daki
  // token'dan enjekte ettiği "Authorization: Bearer ..." başlığını taşımaz.
  // Bu yüzden backend "Bearer token gerekli" hatası veriyordu. Doğru yöntem:
  // token'ı elle ekleyerek fetch ile indirip, gelen dosyayı blob olarak
  // tarayıcıya indirtmek.
  const token = sessionStorage.getItem("pts_token");
  const simdiBtn = document.getElementById("mssqlSimdiYedekBtn");
  if (simdiBtn) simdiBtn.disabled = true;
  try {
    const cevap = await fetch(API + "/sistem/yedek", {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!cevap.ok) {
      const hata = await cevap.json().catch(() => ({ detail: "Yedek alınamadı" }));
      throw new Error(hata.detail || "Yedek alınamadı");
    }
    // SQL Server kurulumunda sunucu dosya DEĞİL, yedeğin SQL Server makinesinde
    // nereye yazıldığını anlatan JSON döner (bkz. main.py::veritabani_yedek).
    if ((cevap.headers.get("Content-Type") || "").includes("application/json")) {
      const r = await cevap.json();
      const dogrulama = r.saglam === true ? "doğrulandı ✓" : r.saglam === false ? `DOĞRULAMA BAŞARISIZ: ${r.dogrulama_hatasi}` : "doğrulanamadı (yetki)";
      toastGoster(`SQL Server yedeği alındı (${dogrulama}): ${r.yol}`, r.saglam === false ? "hata" : "basari");
      otomatikYedekDurumunuYukle();
      return;
    }
    const blob = await cevap.blob();
    let dosyaAdi = "pts_yedek.db";
    const icerikBaslik = cevap.headers.get("Content-Disposition") || "";
    const eslesme = icerikBaslik.match(/filename="?([^";]+)"?/i);
    if (eslesme) dosyaAdi = eslesme[1];
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = dosyaAdi;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (e) {
    toastGoster(e.message || "Veritabanı yedeği indirilemedi", "hata");
  } finally {
    if (simdiBtn) simdiBtn.disabled = false;
  }
}


// ================================================================
// KAMERA SAĞLIK KONTROLÜ
// ================================================================

let _kameraSaglikCache = {};

async function tumKameralarSaglikKontrol() {
  toastGoster("Kameralar kontrol ediliyor…", "bilgi");
  try {
    const sonuclar = await apiCagir("/kameralar/saglik/tumu");
    _kameraSaglikCache = {};
    sonuclar.forEach(s => { _kameraSaglikCache[s.id] = s; });
    kameralariYukle(); // tabloyu saglik bilgisiyle yenile
    toastGoster(`${sonuclar.filter(s => s.tcp_erisim).length}/${sonuclar.length} kamera erişilebilir`, "basari");
  } catch (e) { toastGoster(e.message, "hata"); }
}

// ================================================================
// TOPLU EXCEL İÇE AKTARMA
// ================================================================

async function topluImport(input) {
  if (!input.files?.length) return;
  const dosya = input.files[0];
  const formData = new FormData();
  formData.append("dosya", dosya);
  try {
    toastGoster("İçe aktarma başladı…", "bilgi");
    const token = sessionStorage.getItem("pts_token");
    const mod = document.getElementById("topluImportMod")?.value || "atla";
    const cevap = await fetch(`/kisiler/toplu-import?mod=${encodeURIComponent(mod)}`, {
      method: "POST",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: formData,
    });
    if (!cevap.ok) {
      const hata = await cevap.json().catch(() => ({ detail: "Bilinmeyen hata" }));
      throw new Error(hata.detail);
    }
    const sonuc = await cevap.json();
    input.value = "";
    // 2026-10-05: mevcut plakalar artık sessizce ikinci kez eklenmez -- sonuç
    // mesajı eklenen / güncellenen / atlanan sayılarını ayrı ayrı gösterir.
    const parcalar = [`${sonuc.eklendi} kişi eklendi`];
    if (sonuc.guncellendi) parcalar.push(`${sonuc.guncellendi} kişi güncellendi`);
    if (sonuc.degismeyen) parcalar.push(`${sonuc.degismeyen} kişide değişiklik yoktu`);
    if (sonuc.atlandi) parcalar.push(`${sonuc.atlandi} satır atlandı (plaka zaten kayıtlı)`);
    let mesaj = parcalar.join(", ") + ".";
    if (sonuc.hatalar?.length) mesaj += ` ${sonuc.hatalar.length} satırda hata.`;
    toastGoster(mesaj, (sonuc.eklendi + (sonuc.guncellendi || 0)) > 0 ? "basari" : "uyari");
    if (sonuc.atlanan?.length) {
      console.info("Atlanan satırlar:", sonuc.atlanan);
      toastGoster("Atlananlar: " + sonuc.atlanan.slice(0, 3).join(" | ") + (sonuc.atlandi > 3 ? " ..." : ""), "bilgi");
    }
    if (sonuc.hatalar?.length) {
      console.warn("İçe aktarma hataları:", sonuc.hatalar);
      // DÜZELTME (2026-09-25): alert() burada da aynı sorunu taşıyordu --
      // ayrıca sayfanın adresini gösteren tarayıcı penceresi kapatılana kadar
      // arkadaki toplu içe aktarma sonucu görünmüyordu. Ayrıntılar zaten
      // console.warn ile loglanıyor; toast ile de ilk birkaçını özetleyelim.
      toastGoster(
        "Bazı satırlarda hata: " + sonuc.hatalar.slice(0, 5).join(" | "),
        "uyari"
      );
    }
    kisileriYukle(); panelYenile();
  } catch (err) {
    input.value = "";
    toastGoster(err.message, "hata");
  }
}



// ================================================================
// GENEL ARAMA (2026-11-03): üst çubuktan ya da Ctrl+K / "/" ile; plaka ya da isim
// parçası yazınca kara liste, içeride mi, kişiler ve son geçişler tek pencerede.
// Sunucu: main.py::genel_arama (GET /ara).
// ================================================================
let _gaZamanlayici = null, _gaIstekNo = 0, _gaSecili = -1;
function genelAramaAc(on = "") {
  if (!sessionStorage.getItem("pts_token") || mevcutRol === "sakin") return;
  const modal = bootstrap.Modal.getOrCreateInstance(document.getElementById("genelAramaModal"));
  const girdi = document.getElementById("genelAramaGirdi");
  girdi.value = on;
  modal.show();
  if (on) _genelAramaYap();
}
// Odak, pencere tamamen açıldıktan sonra verilir (açılış animasyonu odağı pencereye alıyor).
document.getElementById("genelAramaModal")?.addEventListener("shown.bs.modal", () => {
  const girdi = document.getElementById("genelAramaGirdi");
  girdi.focus(); girdi.select();
});
function _gaSatirlar() { return [...document.querySelectorAll("#genelAramaSonuc [data-ga]")]; }
function _gaSec(i) {
  const satirlar = _gaSatirlar();
  if (!satirlar.length) { _gaSecili = -1; return; }
  _gaSecili = (i + satirlar.length) % satirlar.length;
  satirlar.forEach((s, j) => s.classList.toggle("secili", j === _gaSecili));
  satirlar[_gaSecili].scrollIntoView({ block: "nearest" });
}
async function _genelAramaYap() {
  const q = document.getElementById("genelAramaGirdi").value.trim();
  const kutu = document.getElementById("genelAramaSonuc");
  if (q.length < 2) {
    kutu.innerHTML = '<div class="ga-ipucu">Plakanın bir kısmını ya da kişinin adını yazın. <b>Enter</b> plakanın tüm geçmişini açar.</div>';
    _gaSecili = -1;
    return;
  }
  const no = ++_gaIstekNo;
  let d;
  try { d = await apiCagir(`/ara?q=${encodeURIComponent(q)}`); } catch (e) { kutu.innerHTML = `<div class="ga-ipucu text-danger">${escapeHtml(e.message)}</div>`; return; }
  if (no !== _gaIstekNo) return;
  const icerde = new Set(d.iceride.map(p => p.replace(/\s/g, "")));
  const icerdeMi = p => icerde.has((p || "").replace(/\s/g, ""));
  const bolum = (baslik, html) => html ? `<div class="ga-bolum">${baslik}</div>${html}` : "";
  let html = "";
  html += bolum("Kara liste", d.kara_liste.map(k => `<button type="button" class="ga-satir kritik" data-ga="analiz" data-plaka="${escapeHtml(k.plaka_no)}">
      <i class="bi bi-slash-circle"></i><span><b>${escapeHtml(k.plaka_no)}</b><small>${escapeHtml(k.sebep || "Kara listede")}</small></span>
      <span class="ga-etiket kritik">KARA LİSTE</span></button>`).join(""));
  html += bolum("Kişiler", d.kisiler.map(k => `<button type="button" class="ga-satir" data-ga="kisi" data-id="${k.id}">
      <i class="bi bi-person"></i><span><b>${escapeHtml(k.ad_soyad)}</b><small>${escapeHtml(k.plaka_no)}${k.ek_plaka_sayisi ? ` +${k.ek_plaka_sayisi} araç` : ""}${k.daire_departman ? " · " + escapeHtml(k.daire_departman) : ""}</small></span>
      ${icerdeMi(k.plaka_no) ? '<span class="ga-etiket iyi">İÇERİDE</span>' : ""}${!k.aktif ? '<span class="ga-etiket">PASİF</span>' : ""}${tipRozeti(k.tip)}</button>`).join(""));
  html += bolum("Son geçişler", d.gecisler.map(k => `<button type="button" class="ga-satir" data-ga="gecis" data-id="${k.id}">
      <i class="bi ${k.yon === "giris" ? "bi-box-arrow-in-right" : "bi-box-arrow-right"}"></i>
      <span><b>${escapeHtml(k.plaka_no)}</b><small>${escapeHtml(tarihFormatla(k.tarih_saat))} · ${escapeHtml(k.kamera_id || "")} · ${k.yon === "giris" ? "Giriş" : "Çıkış"}</small></span>
      ${durumRozeti(k.yetki_durumu, k.kisi_tip_anlik)}</button>`).join(""));
  html += `<button type="button" class="ga-satir ga-tum" data-ga="analiz" data-plaka="${escapeHtml(q)}"><i class="bi bi-clock-history"></i>
      <span><b>"${escapeHtml(q)}" plakasının tüm geçmişi</b><small>Görselleriyle birlikte · Enter</small></span></button>`;
  if (!d.kara_liste.length && !d.kisiler.length && !d.gecisler.length) html = '<div class="ga-ipucu">Eşleşen kişi ya da geçiş yok.</div>' + html;
  kutu.innerHTML = html;
  _gaSecili = -1;
}
function _gaCalistir(satir) {
  const modalEl = document.getElementById("genelAramaModal");
  const tur = satir.dataset.ga, id = Number(satir.dataset.id), plaka = satir.dataset.plaka;
  modalEl.addEventListener("hidden.bs.modal", () => {
    if (tur === "kisi") kisiDuzenleAc(id);
    else if (tur === "gecis") olayDetayAc(id);
    else if (tur === "analiz") plakaAnalizAc(plaka);
  }, { once: true });
  bootstrap.Modal.getInstance(modalEl)?.hide();
}
document.getElementById("genelAramaGirdi")?.addEventListener("input", () => {
  clearTimeout(_gaZamanlayici);
  _gaZamanlayici = setTimeout(_genelAramaYap, 250);
});
document.getElementById("genelAramaGirdi")?.addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); _gaSec(_gaSecili + 1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); _gaSec(_gaSecili - 1); }
  else if (e.key === "Enter") {
    e.preventDefault();
    const satirlar = _gaSatirlar();
    const q = e.target.value.trim();
    if (_gaSecili >= 0 && satirlar[_gaSecili]) _gaCalistir(satirlar[_gaSecili]);
    else if (q.length >= 2) _gaCalistir({ dataset: { ga: "analiz", plaka: q } });
  }
});
document.getElementById("genelAramaSonuc")?.addEventListener("click", (e) => {
  const satir = e.target.closest("[data-ga]");
  if (satir) _gaCalistir(satir);
});
document.addEventListener("keydown", (e) => {
  const yaziyor = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); genelAramaAc(); }
  else if (e.key === "/" && !yaziyor && !document.querySelector(".modal.show")) { e.preventDefault(); genelAramaAc(); }
});
