"use strict";

/* =========================================================
   Yardımcılar
   ========================================================= */
const $ = (id) => document.getElementById(id);
const REDUCED_MOTION = matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Küçük DOM oluşturucu: h("p", {class: "x", text: "..."}, çocuklar...) */
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) if (child != null) node.append(child);
  return node;
}

function icon(name) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "ic");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(NS, "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}

function hostOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}

/** Her siteye sabit bir rozet rengi (t0–t5) seçer. */
function toneFor(text) {
  let hash = 0;
  for (const ch of text || "") hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return "t" + (hash % 6);
}

function initialOf(host) {
  return (host || "?").replace(/^(tr|en|m)\./, "").charAt(0).toLocaleUpperCase("tr-TR");
}

function splitParagraphs(text) {
  return (text || "").split(/\n+/).map((s) => s.trim()).filter(Boolean);
}

function timeAgo(t) {
  const s = (Date.now() - t) / 1000;
  if (s < 60) return "az önce";
  if (s < 3600) return `${Math.floor(s / 60)} dk önce`;
  if (s < 86400) return `${Math.floor(s / 3600)} saat önce`;
  return `${Math.floor(s / 86400)} gün önce`;
}

function setStatus(text) {
  $("durum").textContent = text;
}

function postJSON(path, body) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function request(path, options) {
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new Error("Sunucuya ulaşılamadı. Uygulamanın siyah penceresinin açık olduğundan emin olun.");
  }
  let data = null;
  try { data = await res.json(); } catch { /* boş yanıt */ }
  if (!res.ok) {
    const detail = data && data.detail;
    throw new Error(typeof detail === "string" ? detail : `Sunucu hatası (${res.status}).`);
  }
  return data;
}

/* =========================================================
   Durum ve ayarlar
   ========================================================= */
const state = {
  services: {},     // /api/durum yanıtı
  page: null,       // son analiz edilen sayfa
  segments: null,   // { all, summary, images } okuma bölümleri
  history: [],      // soru-cevap geçmişi
  requestId: 0,
  retry: null,      // "Tekrar dene" düğmesinin işi
  recording: false,
  processing: false,
  asking: false,
};

const THEMES = [
  { id: "dark", name: "Koyu", icon: "moon" },
  { id: "light", name: "Açık", icon: "sun" },
  { id: "contrast", name: "Yüksek kontrast", icon: "contrast" },
];
const SCALES = [0.9, 1, 1.125, 1.25, 1.4, 1.6];
const RATES = [0.75, 1, 1.25, 1.5, 1.75, 2];

const settings = (() => {
  const defaults = { theme: null, scale: 1, rate: 1, voice: null };
  try { return { ...defaults, ...JSON.parse(localStorage.getItem("swo-ayar") || "{}") }; }
  catch { return defaults; }
})();

function saveSettings() {
  try { localStorage.setItem("swo-ayar", JSON.stringify(settings)); } catch { /* gizli mod */ }
}

function currentTheme() {
  return THEMES.find((t) => t.id === document.documentElement.dataset.theme) || THEMES[0];
}

function updateThemeButton() {
  const theme = currentTheme();
  const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
  $("tema-ikon").setAttribute("href", "#i-" + theme.icon);
  const label = `Tema: ${theme.name}. ${next.name} temaya geçmek için basın.`;
  $("tema-btn").setAttribute("aria-label", label);
  $("tema-btn").title = label;
}

function cycleTheme() {
  const theme = currentTheme();
  const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
  document.documentElement.dataset.theme = next.id;
  settings.theme = next.id;
  saveSettings();
  updateThemeButton();
  setStatus(`${next.name} tema seçildi.`);
}

function changeScale(direction) {
  const index = SCALES.indexOf(Number(settings.scale));
  const nextIndex = Math.max(0, Math.min(SCALES.length - 1, (index < 0 ? 1 : index) + direction));
  settings.scale = SCALES[nextIndex];
  document.documentElement.style.setProperty("--scale", settings.scale);
  saveSettings();
  setStatus(`Yazı boyutu yüzde ${Math.round(settings.scale * 100)}.`);
}

/* =========================================================
   Tarayıcı sesi (doğal ses kullanılamadığında): bilgisayardaki en doğal
   Türkçe ses seçilir; çevrim içi ve "natural" sesler öne alınır.
   ========================================================= */
let browserVoice = null;
let onlineVoiceOffUntil = 0; // çevrim içi ses hata verirse bir süre yedek sese geçilir

const isNatural = (v) => /natural|neural/i.test(v.name);

function turkishVoices() {
  if (!("speechSynthesis" in window)) return [];
  return speechSynthesis.getVoices().filter((v) => /^tr([-_]|$)/i.test(v.lang));
}

function pickBrowserVoice() {
  const online = Date.now() > onlineVoiceOffUntil;
  const score = (v) =>
    (v.name === settings.voice ? 10 : 0) + (isNatural(v) ? 4 : 0) + (/online|google/i.test(v.name) ? 2 : 0) + (v.localService ? 0 : 1);
  const usable = turkishVoices().filter((v) => online || v.localService);
  browserVoice = usable.sort((a, b) => score(b) - score(a))[0] || null;
}

/** Tarayıcıda doğal bir Türkçe ses var mı? (Edge'de Emel ve Ahmet) Varsa sunucunun sesinden önce gelir. */
function useNaturalBrowserVoice() {
  return settings.voice !== "sunucu" && Boolean(browserVoice) && isNatural(browserVoice);
}

/** Oynatıcıdaki ses kutusunu bu cihazda gerçekten kullanılabilen seslerle doldurur. */
function updateVoiceList() {
  const names = { emel: "Kadın sesi (Emel)", ahmet: "Erkek sesi (Ahmet)" };
  const options = turkishVoices().filter(isNatural).map((v) => {
    const key = Object.keys(names).find((name) => v.name.toLowerCase().includes(name));
    return { value: v.name, text: key ? names[key] : v.name };
  });
  if (state.services.voice) options.push({ value: "sunucu", text: "Yerel ses" });
  if (modelVoiceOffered()) {
    const progress = naturalVoice.state === "loading" ? ` hazırlanıyor %${naturalVoice.progress}` : naturalVoice.state === "off" ? " (75 MB indir)" : "";
    options.push({ value: "dogal", text: "Doğal ses" + progress }, { value: "cihaz", text: "Cihazın sesi" });
  }
  const select = $("ses-sec");
  // Seçenekler aynıysa yalnızca yazıları değişir; açık olan kutu kapanmaz
  if ([...select.options].map((o) => o.value).join() === options.map((o) => o.value).join()) {
    options.forEach((o, i) => { if (select.options[i].text !== o.text) select.options[i].text = o.text; });
  } else {
    select.replaceChildren(...options.map((o) => h("option", { value: o.value, text: o.text })));
  }
  select.value = useNaturalBrowserVoice() ? browserVoice.name
    : modelVoiceOffered() ? (settings.voice === "cihaz" || naturalVoice.state === "off" ? "cihaz" : "dogal") : "sunucu";
  select.hidden = options.length < 2; // seçenek yoksa kutu da görünmez
  // Bu tarayıcıda doğal ses çalışmıyorsa Windows'ta sayfayı Edge'de açma düğmesi çıkar
  $("edge-btn").hidden = modelVoiceOffered() || !/Windows NT/.test(navigator.userAgent) || /Edg\//.test(navigator.userAgent) ||
    turkishVoices().some(isNatural);
}

/** Doğal ses bu tarayıcının içinde üretilebilir mi? (Edge'in kendi doğal sesi ya da sunucu sesi varsa gerekmez) */
function modelVoiceOffered() {
  return Boolean(state.services.browser_voice) && naturalVoice.supported() && !turkishVoices().some(isNatural) &&
    !["failed", "slow"].includes(naturalVoice.state);
}

function useModelVoice() {
  return naturalVoice.state === "ready" && settings.voice !== "cihaz" && modelVoiceOffered();
}

/** Bilgisayarda doğal ses kendiliğinden hazırlanır. Telefonda ve veri tasarrufunda yalnızca seçilirse iner. */
function prepareModelVoice() {
  if (!modelVoiceOffered() || settings.voice === "cihaz" || /Edg\//.test(navigator.userAgent)) return;
  const phone = /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent) || (navigator.connection && navigator.connection.saveData);
  if (!phone || settings.voice === "dogal") naturalVoice.prepare();
}

naturalVoice.onchange = () => {
  updateVoiceList();
  // Okuma sürerken hazır olursa sıradaki bölüm doğal sesle okunur
  const next = player.segments[player.index + 1];
  if (player.state === "playing" && useModelVoice() && next && !next.file) audioUrlFor(next.text);
};

/** Okunan sayfayı Edge'de açacak adres. Yüklenen belgelerin adresi olmadığı için ana sayfa açılır. */
function edgeAddress() {
  const page = state.page && !state.page.url.startsWith("belge:") ? state.page.url : "";
  return "microsoft-edge:" + location.origin + "/" + (page ? `?url=${encodeURIComponent(page)}&oku=1` : "");
}

function openInEdge() {
  playerStop(); // iki tarayıcı aynı anda okumasın
  setStatus("Sayfa Edge'de açılıyor. Tarayıcı izin isterse onaylayın, sonra Enter tuşuyla dinleyin.");
  location.href = edgeAddress();
}

function changeVoice(value) {
  settings.voice = value;
  saveSettings();
  onlineVoiceOffUntil = 0;
  pickBrowserVoice();
  if (value === "dogal") naturalVoice.prepare();
  updateVoiceList();
  if (value === "dogal" && naturalVoice.state !== "ready") return; // inene kadar okuma kesilmesin
  if (player.state === "playing") runFrom(player.index); // bölüm yeni sesle baştan okunur
}

function refreshVoices() {
  pickBrowserVoice();
  updateVoiceList();
}

if ("speechSynthesis" in window) {
  pickBrowserVoice();
  speechSynthesis.addEventListener("voiceschanged", refreshVoices);
}

/* =========================================================
   Oynatıcı: bölümleri sırayla okur (doğal ses, yoksa tarayıcı sesi)
   ========================================================= */
const player = {
  segments: [],     // [{ label, text, el }]
  index: 0,
  state: "idle",    // idle | playing | paused
  finished: false,
  token: 0,         // her yeni okuma eskisini geçersiz kılar
  audio: null,
  finishCurrent: null,
  urls: new Map(),  // metin -> Promise<blob url>
  rate: RATES.includes(Number(settings.rate)) ? Number(settings.rate) : 1,
  current: null,    // vurgulanan öğe
  clock: null,      // okunan yerin takibi (dinleme modu için)
};

/** Sesli soru sunucuda mı anlaşılacak? Değilse tarayıcının ses tanıması kullanılır. */
function useServerListening() {
  return Boolean(state.services.listen);
}

/** Sunucunun doğal sesi kullanılabilir mi? Kota dolarsa bir süre tarayıcı sesine geçilir. */
let serverVoiceOffUntil = 0;
function useServerVoice() {
  return Boolean(state.services.voice) && Date.now() > serverVoiceOffUntil && !useNaturalBrowserVoice();
}

/** Bölüm ses dosyası olarak mı okunacak? (sunucunun ya da tarayıcıdaki modelin sesi) */
function useAudioFile(segment) {
  if (segment.file) return segment.fileFirst || !useNaturalBrowserVoice(); // rehberin hazır kaydı
  return useModelVoice() || (useServerVoice() && !(segment.quick && state.services.voice_quota));
}

function requestAudio(text) {
  if (useModelVoice()) return naturalVoice.speak(text);
  return fetch("/api/seslendir", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  }).then((res) => {
    if (res.status === 429) serverVoiceOffUntil = Date.now() + 10 * 60 * 1000;
    return res.ok ? res.blob() : null;
  });
}

function audioUrlFor(text) {
  if (!player.urls.has(text)) {
    const promise = requestAudio(text)
      .then((blob) => (blob ? URL.createObjectURL(blob) : null))
      .catch(() => null);
    player.urls.set(text, promise);
  }
  return player.urls.get(text);
}

function releaseAudioUrls() {
  for (const promise of player.urls.values()) promise.then((url) => url && URL.revokeObjectURL(url));
  player.urls.clear();
  naturalVoice.clear();
}

/** Çalan sesi keser ve bekleyen okuma sözünü sonlandırır. */
function cutCurrent() {
  if (player.audio) {
    player.audio.pause();
    player.audio = null;
  }
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  const finish = player.finishCurrent;
  player.finishCurrent = null;
  if (finish) finish();
}

function speakSegment(segment, token) {
  return new Promise(async (resolve) => {
    player.finishCurrent = resolve;
    if (useAudioFile(segment)) {
      const pending = segment.file ? Promise.resolve(segment.file) : audioUrlFor(segment.text);
      naturalVoice.hurry(segment.text);
      const url = await pending;
      if (token !== player.token) return resolve();
      if (url) {
        const audio = new Audio(url);
        audio.playbackRate = player.rate;
        audio.onended = audio.onerror = () => resolve();
        player.audio = audio;
        player.clock = { text: segment.text, audio };
        audio.play().catch(() => resolve());
        return;
      }
      // Doğal ses hata verirse tarayıcı sesiyle devam et
    }
    if (!("speechSynthesis" in window)) return resolve();
    const utterance = new SpeechSynthesisUtterance(segment.text);
    utterance.lang = "tr-TR";
    if (browserVoice) utterance.voice = browserVoice;
    utterance.rate = player.rate;
    utterance.onend = () => resolve();
    // İnternet kesilirse ya da çevrim içi ses başlamazsa bölüm yedek sesle okunur
    const online = browserVoice && !browserVoice.localService;
    let failed = false;
    const fallBack = () => {
      if (failed || token !== player.token) return resolve();
      failed = true;
      onlineVoiceOffUntil = Date.now() + 5 * 60 * 1000;
      pickBrowserVoice();
      player.finishCurrent = null;
      speechSynthesis.cancel();
      speakSegment(segment, token).then(resolve);
    };
    const waiting = online ? setTimeout(fallBack, 6000) : 0;
    utterance.onerror = (e) => {
      clearTimeout(waiting);
      if (failed) return;
      if (online && !["interrupted", "canceled"].includes(e.error)) fallBack(); else resolve();
    };
    const clock = player.clock = { text: segment.text, start: 0, char: 0, heard: false };
    utterance.onstart = () => { clearTimeout(waiting); clock.start = performance.now(); };
    utterance.onboundary = (e) => {
      if (e.name !== "word") return;
      clock.char = e.charIndex;
      clock.heard = true;
    };
    speechSynthesis.speak(utterance);
  });
}

function highlight(segment) {
  if (player.current) player.current.classList.remove("reading");
  player.current = segment && segment.el ? segment.el : null;
  if (player.current) {
    player.current.classList.add("reading");
    player.current.scrollIntoView({ block: "nearest", behavior: REDUCED_MOTION ? "auto" : "smooth" });
  }
}

async function runFrom(index) {
  cutCurrent();
  pickBrowserVoice();
  const token = ++player.token;
  player.index = Math.max(0, Math.min(index, player.segments.length - 1));
  player.state = "playing";
  player.finished = false;

  while (player.index < player.segments.length) {
    const segment = player.segments[player.index];
    highlight(segment);
    updatePlayer();
    // Sıradaki bölümü şimdiden hazırlat: doğal ses birkaç saniyede üretildiği için bekleme kısalır
    const next = player.segments[player.index + 1];
    if (next && !next.file && useAudioFile(next)) audioUrlFor(next.text);
    await speakSegment(segment, token);
    if (token !== player.token) return; // başka bir okuma başladı / durduruldu / duraklatıldı
    player.index++;
  }
  player.state = "idle";
  player.finished = true;
  player.index = 0;
  highlight(null);
  updatePlayer();
}

/** Yeni bir okuma listesi yükleyip çalmaya başlar. */
function playSegments(segments, start = 0) {
  segments = (segments || []).filter((s) => s && s.text);
  if (!segments.length) return;
  cutCurrent();
  releaseAudioUrls();
  player.segments = segments;
  runFrom(start);
}

/** Kısa bir sesli bildirim. */
function say(text) {
  // Ses servisi kotalıysa kısa bildirimler onu harcamasın diye tarayıcı sesiyle okunur
  playSegments([{ label: "Bilgi", text, quick: true }]);
}

function playerStop() {
  player.token++;
  cutCurrent();
  player.state = "idle";
  player.finished = false;
  player.index = 0;
  highlight(null);
  updatePlayer();
}

function playerToggle() {
  if (!player.segments.length) return;
  if (player.state === "playing") {
    if (player.audio) {
      player.audio.pause(); // doğal ses kaldığı yerden devam edebilir
    } else {
      // Tarayıcı sesi güvenilir duraklatılamadığı için bölüm baştan okunur
      player.token++;
      cutCurrent();
    }
    player.state = "paused";
    updatePlayer();
  } else if (player.state === "paused" && player.audio) {
    player.audio.play();
    player.state = "playing";
    updatePlayer();
  } else {
    runFrom(player.index);
  }
}

function playerNext() {
  if (player.segments.length && player.index < player.segments.length - 1) runFrom(player.index + 1);
}

function playerPrev() {
  if (player.segments.length) runFrom(player.index - 1);
}

function changeRate(direction) {
  const index = RATES.indexOf(player.rate);
  const next = direction === 0
    ? RATES[(index + 1) % RATES.length]
    : RATES[Math.max(0, Math.min(RATES.length - 1, index + direction))];
  player.rate = next;
  settings.rate = next;
  saveSettings();
  if (player.audio) player.audio.playbackRate = next;
  updateRateButton();
  setStatus(`Okuma hızı ${next.toLocaleString("tr-TR")} kat.`);
}

function updateRateButton() {
  const label = player.rate.toLocaleString("tr-TR");
  $("hiz-btn").textContent = `${label}×`;
  $("hiz-btn").setAttribute("aria-label", `Okuma hızı ${label} kat. Değiştirmek için basın.`);
}

function updatePlayer() {
  const total = player.segments.length;
  const bar = $("oynatici");
  bar.hidden = total === 0;
  const playing = total > 0 && player.state === "playing";
  document.body.classList.toggle("speaking", playing); // logo okurken hızlanır
  if (!total) return;

  bar.classList.toggle("playing", playing);
  $("oynat-ikon").setAttribute("href", playing ? "#i-pause" : "#i-play");
  $("oynat-btn").setAttribute("aria-label",
    playing ? "Duraklat" : player.state === "paused" ? "Devam et" : "Oynat");

  const segment = player.segments[player.index];
  const labels = { playing: "Şimdi okunuyor", paused: "Duraklatıldı", idle: player.finished ? "Okuma tamamlandı" : "Durduruldu" };
  $("simdi-etiket").textContent = labels[player.state];
  $("parca-no").textContent = total > 1 ? `· ${segment.label} · ${player.index + 1}/${total}` : `· ${segment.label}`;
  $("simdi-okunan").textContent = player.finished ? "Tekrar dinlemek için oynat düğmesine basın." : segment.text;

  const done = player.finished ? total : player.index + (player.state === "idle" ? 0 : 1);
  $("ilerleme-cubuk").style.width = `${(done / total) * 100}%`;
  $("onceki-btn").disabled = total < 2;
  $("sonraki-btn").disabled = total < 2 || player.index >= total - 1;
  document.dispatchEvent(new Event("oynatici"));
}

/* =========================================================
   Görünümler
   ========================================================= */
const VIEWS = ["karsilama", "yukleniyor", "hata", "sonuc"];

function showView(id) {
  for (const view of VIEWS) $(view).hidden = view !== id;
  document.body.classList.toggle("compact", id !== "karsilama");
  // Kenar çubuğundaki menü
  const home = id === "karsilama";
  $("nav-ana").toggleAttribute("aria-current", home);
  if (home) $("nav-ana").setAttribute("aria-current", "page");
  $("nav-sayfa").toggleAttribute("aria-current", !home);
  if (!home) {
    $("nav-sayfa").setAttribute("aria-current", "page");
    $("nav-sayfa").disabled = false;
    pageView = id;
  }
  fitSidePanel();
}

/** Ana sayfaya dönerken açık sonucu unutmaz; "Okunan Sayfa" ile geri gelinir. */
let pageView = "sonuc";
function showPageView() {
  if (!$("nav-sayfa").disabled) showView(pageView);
}

let loadingTimer = 0;
function startLoadingTimer() {
  const started = Date.now();
  $("yukleme-sure").textContent = "0";
  clearInterval(loadingTimer);
  loadingTimer = setInterval(() => {
    $("yukleme-sure").textContent = String(Math.floor((Date.now() - started) / 1000));
  }, 1000);
}

function setBusy(busy) {
  const btn = $("analiz-btn");
  btn.disabled = busy;
  btn.classList.toggle("busy", busy);
  btn.querySelector(".btn-label").textContent = busy ? "Okunuyor" : "Oku";
  if (!busy) clearInterval(loadingTimer);
}

/* =========================================================
   Sayfa analizi
   ========================================================= */
async function analyze(rawUrl) {
  const url = (rawUrl || "").trim();
  if (!url) {
    say("Lütfen bir site adresi ya da merak ettiğiniz bir konu yazın.");
    $("url").focus();
    return;
  }
  state.retry = () => analyze(url);
  $("url").value = url;
  await openPage("Sayfa taranıyor, lütfen bekleyin.", () => postJSON("/api/analiz", { url }));
}

/** Bilgisayardan seçilen PDF'i sunucuya gönderip okutur. */
async function openPdf(file) {
  if (!file) return;
  if (file.size > 10 * 1024 * 1024) {
    setStatus("PDF çok büyük. En fazla 10 megabayt olabilir.");
    say("PDF çok büyük. En fazla 10 megabayt olabilir.");
    return;
  }
  state.retry = () => openPdf(file);
  await openPage("Belge okunuyor, lütfen bekleyin.", () => request("/api/pdf", {
    method: "POST",
    headers: { "Content-Type": "application/pdf", "X-Dosya-Adi": encodeURIComponent(file.name) },
    body: file,
  }));
}

/** Tarayıcı, kullanıcı sayfaya dokunmadan ses çalınmasına izin vermez. */
function canPlay() {
  return !navigator.userActivation || navigator.userActivation.hasBeenActive;
}

async function openPage(waitText, load) {
  const id = ++state.requestId;
  setBusy(true);
  showView("yukleniyor");
  startLoadingTimer();
  setStatus(waitText);
  if (canPlay()) say(waitText);

  try {
    const page = await load();
    if (id !== state.requestId) return;
    state.page = page;
    state.history = [];
    const isPdf = page.url.startsWith("belge:");
    $("url").value = isPdf ? "" : page.url;
    if (!isPdf) addToHistory(page); // yüklenen belgeler geçmişe yazılmaz
    renderResults(page);
    showView("sonuc");
    const imageInfo = isPdf ? "PDF belgesi" : page.images.length ? `${page.images.length} görsel betimlendi` : "görsel bulunamadı";
    const found = page.search ? `“${page.search.query}” araması için ${page.search.source}'deki sayfa açıldı. ` : "";
    const fallback = state.services.ai && !page.smart_summary
      ? " Ayrıntılı özet zamanında hazırlanamadığı için kısa özet gösteriliyor." : "";
    setStatus(`${found}Sayfa hazır: ${page.title}. ${imageInfo}.${fallback} Soru sormak için Boşluk tuşunu basılı tutun.`);
    if (canPlay()) {
      playSegments(state.segments.all);
    } else { // eklentiden açıldı: ilk tuş basışı okumayı başlatsın
      setStatus(`Sayfa hazır: ${page.title}. Dinlemek için Enter tuşuna basın.`);
      $("tumunu-oku").focus();
    }
  } catch (err) {
    if (id !== state.requestId) return;
    $("hata-mesaj").textContent = err.message;
    showView("hata");
    setStatus("Sayfa okunamadı.");
    if (canPlay()) say("Sayfa okunamadı. " + err.message);
  } finally {
    if (id === state.requestId) setBusy(false);
  }
}

function renderResults(page) {
  const isPdf = page.url.startsWith("belge:");
  const host = isPdf ? "PDF belgesi" : hostOf(page.url);
  $("kaynak-link").hidden = isPdf; // yüklenen belgenin açılacak adresi yok
  $("sayfa-host").textContent = host;
  $("sayfa-baslik").textContent = page.title;
  $("kaynak-link").href = page.url;
  $("sayfa-kapak").className = "page-badge " + toneFor(host);
  $("sayfa-harf").textContent = initialOf(host);

  const badge = $("onbellek");
  badge.className = "badge" + (page.cached ? " cached" : "");
  badge.replaceChildren(
    icon(page.cached ? "bolt" : "clock"),
    page.cached ? "Önbellekten · anında" : "Yeni tarandı · 3 saat saklanacak",
  );

  // Özet paragrafları
  const paragraphs = splitParagraphs(page.summary);
  $("sayfa-meta").textContent =
    `${paragraphs.length} paragraf özet · ${page.images.length ? `${page.images.length} görsel` : "görsel yok"}`;
  // Konu yazılıp Vikipedi'de arandıysa, okumaya hangi sayfanın açıldığını söyleyerek başla
  const titleText = page.search
    ? `“${page.search.query}” araması için ${page.search.source}'de bulunan sayfa: ${page.title}.`
    : `Sayfa: ${page.title}.`;
  const titleSeg = { label: "Başlık", text: titleText, el: $("sayfa-baslik") };
  const paragraphEls = paragraphs.map((text) => h("p", { text, title: "Buradan itibaren dinle" }));
  $("ozet").replaceChildren(...paragraphEls);
  const summarySegs = [
    titleSeg,
    ...paragraphs.map((text, i) => ({ label: "Özet", text, el: paragraphEls[i] })),
  ];

  // Görseller
  const cards = page.images.map((img, i) => {
    const media = h("div", { class: "shot-media" },
      h("img", {
        referrerpolicy: "no-referrer", // bazı siteler başka siteden gelen görsel isteklerini engeller
        loading: "lazy",
        alt: "", // betimleme hemen altında yazılı; ekran okuyucu iki kez okumasın
        src: img.src,
        onerror: (e) => e.target.replaceWith(h("div", { class: "img-fallback" }, icon("image"))),
        onload: (e) => { // takip pikseli gibi boş görseller
          if (e.target.naturalWidth <= 2) e.target.replaceWith(h("div", { class: "img-fallback" }, icon("image")));
        },
      }),
      h("span", { class: "shot-num", text: `Görsel ${i + 1}` }));
    const listen = h("button", {
      type: "button",
      class: "icon-btn small",
      "aria-label": `Görsel ${i + 1} betimlemesini dinle`,
      onclick: () => playSegments(state.segments.all, summarySegs.length + 1 + i),
    }, icon("volume"));
    return h("li", { class: "shot" }, media,
      h("div", { class: "shot-body" }, h("p", { text: img.description }), listen));
  });
  $("gorseller").replaceChildren(...(cards.length ? cards
    : [h("li", { class: "empty", text: "Bu sayfada betimlenecek görsel bulunamadı." })]));
  $("gorsel-sayi").textContent = String(page.images.length);

  const imageSegs = [
    { label: "Görseller", text: page.images.length ? `Sayfada ${page.images.length} görsel var.` : "Sayfada betimlenecek görsel bulunamadı.", el: null },
    ...page.images.map((img, i) => ({ label: `Görsel ${i + 1}`, text: `Görsel ${i + 1}. ${img.description}`, el: cards[i] })),
  ];

  state.segments = {
    summary: summarySegs,
    images: imageSegs,
    all: [
      ...summarySegs,
      ...imageSegs,
      { label: "Bitti", text: "Okuma bitti. Soru sormak için Boşluk tuşunu basılı tutup konuşun.", el: null },
    ],
  };

  // Paragrafa tıklayınca oradan itibaren oku
  paragraphEls.forEach((el, i) => el.addEventListener("click", () => playSegments(state.segments.all, i + 1)));

  renderChatEmpty();
  renderSuggestions(page);
}

/* =========================================================
   Soru-cevap
   ========================================================= */
function renderChatEmpty() {
  document.querySelector(".assistant-panel").classList.remove("has-chat");
  $("sohbet").replaceChildren(h("li", { class: "chat-empty" },
    "Sorularınız ve cevaplar burada görünecek."));
}

function renderSuggestions(page) {
  const questions = ["Bu sayfa ne anlatıyor?", "En önemli bilgiler neler?"];
  if (page.images.length) questions.push("Görsellerde ne var?");
  $("oneriler").hidden = false;
  $("oneriler").replaceChildren(...questions.map((q) =>
    h("button", { type: "button", class: "chip", onclick: () => ask(q) }, q)));
}

function addBubble(role, text) {
  $("sohbet").querySelector(".chat-empty")?.remove();
  $("oneriler").hidden = true; // ilk sorudan sonra yer sohbete kalsın
  document.querySelector(".assistant-panel").classList.add("has-chat");
  const who = { user: "Siz", assistant: "Asistan", error: "Hata" }[role];
  const li = h("li", { class: `bubble ${role}` }, h("span", { class: "who", text: who }), h("p", { text }));
  if (role === "assistant") {
    li.append(h("button", {
      type: "button",
      class: "icon-btn small",
      "aria-label": "Cevabı tekrar dinle",
      onclick: () => playSegments([{ label: "Cevap", text, el: li }]),
    }, icon("volume")));
  }
  $("sohbet").append(li);
  scrollChat();
  return li;
}

/** Sohbeti sayfayı kaydırmadan kendi içinde en alta kaydırır. */
function scrollChat() {
  const chat = $("sohbet");
  chat.scrollTop = chat.scrollHeight;
}

async function ask(question) {
  question = (question || "").trim();
  if (!state.page) {
    say("Önce bir site adresi girin.");
    $("url").focus();
    return;
  }
  if (!question) {
    say("Sizi duyamadım, lütfen tekrar deneyin.");
    return;
  }
  if (state.asking) return; // önceki soru hâlâ yanıtlanıyor
  state.asking = true;
  setMicState("processing");
  addBubble("user", question);
  const pending = h("li", { class: "bubble pending", "aria-label": "Yanıt hazırlanıyor" },
    h("span", { class: "typing" }, h("i"), h("i"), h("i")));
  $("sohbet").append(pending);
  scrollChat();
  setStatus("Yanıt hazırlanıyor…");

  try {
    const data = await postJSON("/api/sor", { url: state.page.url, question, history: state.history });
    pending.remove();
    state.history.push({ role: "user", content: question }, { role: "assistant", content: data.answer });
    const li = addBubble("assistant", data.answer);
    setStatus("Cevap: " + data.answer);
    playSegments([{ label: "Cevap", text: data.answer, el: li }]);
  } catch (err) {
    pending.remove();
    addBubble("error", err.message);
    setStatus("Soru yanıtlanamadı.");
    say("Soru yanıtlanamadı. " + err.message);
  } finally {
    state.asking = false;
    setMicState("idle");
  }
}

/* =========================================================
   Mikrofon
   Sunucuda ses tanıma varsa 16 kHz WAV kaydedip sunucuya gönderir,
   yoksa tarayıcının konuşma tanımasını (Chrome/Edge) kullanır.
   ========================================================= */
const rec = {
  stream: null, ctx: null, node: null, analyser: null, raf: 0,
  chunks: [], rate: 48000, recognition: null, finalText: "", interimText: "",
};
const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

const MIC_TEXT = {
  idle: ["Basılı tutup konuşun", "Basılı tutun ya da <kbd>Boşluk</kbd> tuşunu basılı tutun"],
  recording: ["Dinleniyor, bırakınca gönderilir", "Dinleniyor… bırakınca gönderilir"],
  processing: ["Yanıt hazırlanıyor", "Yanıt hazırlanıyor…"],
};

function setMicState(mode) {
  const btn = $("konus-btn");
  btn.classList.toggle("recording", mode === "recording");
  btn.classList.toggle("processing", mode === "processing");
  btn.setAttribute("aria-label", MIC_TEXT[mode][0]);
  $("konus-ipucu").innerHTML = MIC_TEXT[mode][1];
  state.processing = mode === "processing";
  if (mode !== "recording") btn.style.setProperty("--level", 0);
}

let beepCtx;
function beep(freq, ms = 110) {
  try {
    beepCtx = beepCtx || new AudioContext();
    const osc = beepCtx.createOscillator();
    const gain = beepCtx.createGain();
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.12, beepCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, beepCtx.currentTime + ms / 1000);
    osc.connect(gain).connect(beepCtx.destination);
    osc.start();
    osc.stop(beepCtx.currentTime + ms / 1000);
  } catch { /* ses kartı yok */ }
}

async function startRecording() {
  if (state.recording || state.processing) return;
  if (!state.page) {
    say("Önce bir site adresi girin.");
    return;
  }
  if (!useServerListening() && !SpeechRec) {
    say("Bu tarayıcı sesli soruyu desteklemiyor. Chrome veya Edge kullanın ya da sorunuzu yazın.");
    return;
  }
  state.recording = true;
  playerStop(); // mikrofon kendi sesimizi duymasın
  setMicState("recording");
  $("ara-metin").textContent = "";
  beep(880);

  try {
    rec.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    state.recording = false;
    setMicState("idle");
    say("Mikrofona erişilemedi. Tarayıcının mikrofon iznini kontrol edin.");
    return;
  }
  if (!state.recording) { // tuş, izin beklenirken bırakıldı
    releaseMic();
    return;
  }

  rec.ctx = new AudioContext();
  const source = rec.ctx.createMediaStreamSource(rec.stream);
  rec.analyser = rec.ctx.createAnalyser();
  rec.analyser.fftSize = 512;
  source.connect(rec.analyser);
  meterLoop();

  if (useServerListening()) {
    rec.rate = rec.ctx.sampleRate;
    rec.chunks = [];
    rec.node = rec.ctx.createScriptProcessor(4096, 1, 1);
    rec.node.onaudioprocess = (e) => rec.chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    source.connect(rec.node);
    rec.node.connect(rec.ctx.destination);
  } else {
    startBrowserRecognition();
  }
}

function meterLoop() {
  const data = new Uint8Array(rec.analyser.fftSize);
  const btn = $("konus-btn");
  const tick = () => {
    if (!rec.analyser) return;
    rec.analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (const v of data) { const x = (v - 128) / 128; sum += x * x; }
    btn.style.setProperty("--level", Math.min(1, Math.sqrt(sum / data.length) * 5).toFixed(3));
    rec.raf = requestAnimationFrame(tick);
  };
  tick();
}

function releaseMic() {
  cancelAnimationFrame(rec.raf);
  rec.analyser = null;
  if (rec.node) { rec.node.disconnect(); rec.node.onaudioprocess = null; rec.node = null; }
  if (rec.stream) { rec.stream.getTracks().forEach((t) => t.stop()); rec.stream = null; }
  if (rec.ctx) { rec.ctx.close(); rec.ctx = null; }
}

async function stopRecording() {
  if (!state.recording) return;
  state.recording = false;
  beep(520);
  const wasActive = Boolean(rec.ctx);
  const chunks = rec.chunks;
  const rate = rec.rate;
  releaseMic();

  if (!wasActive) {
    setMicState("idle");
    return;
  }
  if (!useServerListening()) {
    finishBrowserRecognition();
    return;
  }

  const samples = mergeChunks(chunks);
  if (samples.length < rate * 0.4) {
    setMicState("idle");
    say("Çok kısa oldu. Tuşu basılı tutarak konuşun.");
    return;
  }

  setMicState("processing");
  setStatus("Sesiniz yazıya çevriliyor…");
  try {
    const wav = encodeWav(downsample(samples, rate, 16000), 16000);
    const res = await fetch("/api/dinle", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wav });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail);
    if (!data.text) {
      setMicState("idle");
      say("Sizi anlayamadım, lütfen tekrar deneyin.");
      return;
    }
    $("ara-metin").textContent = "";
    await ask(data.text);
  } catch {
    setMicState("idle");
    setStatus("Ses yazıya çevrilemedi.");
    say("Sesiniz anlaşılamadı, lütfen tekrar deneyin.");
  }
}

function startBrowserRecognition() {
  rec.finalText = "";
  rec.interimText = "";
  const recognition = new SpeechRec();
  recognition.lang = "tr-TR";
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      if (e.results[i].isFinal) rec.finalText += e.results[i][0].transcript + " ";
      else interim += e.results[i][0].transcript;
    }
    rec.interimText = interim;
    $("ara-metin").textContent = (rec.finalText + interim).trim();
  };
  recognition.onerror = (e) => {
    if (e.error === "not-allowed") say("Mikrofona erişilemedi. Tarayıcının mikrofon iznini kontrol edin.");
  };
  rec.recognition = recognition;
  recognition.start();
}

function finishBrowserRecognition() {
  const recognition = rec.recognition;
  rec.recognition = null;
  if (!recognition) {
    setMicState("idle");
    return;
  }
  setMicState("processing");
  recognition.onend = () => {
    const text = (rec.finalText + rec.interimText).trim();
    $("ara-metin").textContent = "";
    setMicState("idle");
    ask(text);
  };
  recognition.stop();
}

function mergeChunks(chunks) {
  const out = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
  let offset = 0;
  for (const c of chunks) { out.set(c, offset); offset += c.length; }
  return out;
}

function downsample(data, from, to) {
  if (from === to) return data;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(data.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(Math.floor((i + 1) * ratio), data.length);
    let sum = 0;
    for (let j = start; j < end; j++) sum += data[j];
    out[i] = sum / (end - start || 1);
  }
  return out;
}

function encodeWav(samples, rate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buffer);
  const str = (o, s) => [...s].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE");
  str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([v], { type: "audio/wav" });
}

/* =========================================================
   Örnekler ve geçmiş
   ========================================================= */
const EXAMPLES = [
  { source: "Vikipedi", title: "Yapay zekâ", url: "https://tr.wikipedia.org/wiki/Yapay_zek%C3%A2", tone: "t1" },
  { source: "BBC Türkçe", title: "Günün haberleri", url: "https://www.bbc.com/turkce", tone: "t3" },
  { source: "Vikipedi", title: "Ankara", url: "https://tr.wikipedia.org/wiki/Ankara", tone: "t0" },
  { source: "Python.org", title: "Python hakkında", url: "https://www.python.org/about/", tone: "t2" },
];
const HISTORY_KEY = "swo-gecmis";

function renderExamples() {
  $("ornekler").replaceChildren(...EXAMPLES.map((ex) => h("li", {},
    h("button", {
      type: "button",
      class: "example",
      "aria-label": `${ex.title}, ${ex.source}. Dinlemek için basın.`,
      onclick: () => analyze(ex.url),
    },
      h("span", { class: `ex-badge ${ex.tone}`, "aria-hidden": "true", text: ex.title.charAt(0) }),
      h("span", { class: "ex-text" },
        h("span", { class: "ex-title", text: ex.title }),
        h("span", { class: "ex-sub", text: `${ex.source} · ${hostOf(ex.url)}` })),
      h("span", { class: "ex-go", "aria-hidden": "true" }, icon("play"))))));
}

function readHistory() {
  try { return JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]"); } catch { return []; }
}

function writeHistory(list) {
  try { localStorage.setItem(HISTORY_KEY, JSON.stringify(list)); } catch { /* gizli mod */ }
}

function addToHistory(page) {
  const list = readHistory().filter((item) => item.url !== page.url);
  list.unshift({ url: page.url, title: page.title, t: Date.now() });
  writeHistory(list.slice(0, 6));
  renderHistory();
}

function renderHistory() {
  const list = readHistory();
  $("gecmis-kutu").hidden = list.length === 0;
  $("gecmis").replaceChildren(...list.map((item) => {
    const host = hostOf(item.url);
    return h("li", {},
      h("button", { type: "button", class: "history-item", onclick: () => analyze(item.url) },
        h("span", { class: `history-art ${toneFor(host)}`, "aria-hidden": "true", text: initialOf(host) }),
        h("span", { class: "history-text" },
          h("span", { class: "history-title", text: item.title }),
          h("span", { class: "history-meta", text: `${host} · ${timeAgo(item.t)}` }))));
  }));
}

/* =========================================================
   Klavye ve olaylar
   ========================================================= */
function isTyping() {
  const el = document.activeElement;
  if (!el) return false;
  return el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT" ||
    (el.tagName === "INPUT" && !["button", "submit", "checkbox", "radio"].includes(el.type));
}

function openShortcuts() {
  const dialog = $("kisayol-dialog");
  if (!dialog.open) dialog.showModal();
}

const SHORTCUTS = {
  p: playerToggle,
  arrowright: playerNext,
  arrowleft: playerPrev,
  o: () => state.segments && playSegments(state.segments.all),
  t: () => state.segments && playSegments(state.segments.summary),
  g: () => state.segments && playSegments(state.segments.images),
  u: () => { $("url").focus(); $("url").select(); },
  s: () => state.page && $("soru").focus(),
  y: () => $("pdf-dosya").click(),
  "+": () => changeRate(1),
  "-": () => changeRate(-1),
  "?": openShortcuts,
  r: () => openGuide(),
};

document.addEventListener("keydown", (e) => {
  if ($("kisayol-dialog").open) return; // pencere kendi tuşlarını yönetir
  if (e.key === "Escape") {
    playerStop();
    setStatus("Okuma durduruldu.");
    if (isTyping()) document.activeElement.blur();
    return;
  }
  if (isTyping() || e.ctrlKey || e.altKey || e.metaKey) return;

  if (e.code === "Space") {
    e.preventDefault(); // sayfanın kaymasını ve odaktaki düğmenin tıklanmasını engelle
    if (!e.repeat) startRecording();
    return;
  }
  const key = e.key.toLowerCase();
  if (key.startsWith("arrow") && !player.segments.length) return; // okunacak bir şey yoksa sayfa kaysın
  const action = SHORTCUTS[key];
  if (action) {
    e.preventDefault();
    action();
  }
});

document.addEventListener("keyup", (e) => {
  if (e.code === "Space" && state.recording) {
    e.preventDefault();
    stopRecording();
  }
});

// Pencere değiştirilirse (Alt+Tab) kaydı bitir
window.addEventListener("blur", () => state.recording && stopRecording());

// Mikrofon düğmesi: fare ve dokunmatikte basılı tut, klavyede Enter ile aç/kapat
const talk = $("konus-btn");
talk.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  e.preventDefault();
  talk.setPointerCapture(e.pointerId);
  startRecording();
});
talk.addEventListener("pointerup", stopRecording);
talk.addEventListener("pointercancel", stopRecording);
talk.addEventListener("contextmenu", (e) => e.preventDefault());
talk.addEventListener("click", (e) => {
  if (e.detail === 0) (state.recording ? stopRecording : startRecording)();
});

$("url-form").addEventListener("submit", (e) => {
  e.preventDefault();
  $("url").blur(); // Boşluk kısayolu hemen çalışsın
  analyze($("url").value);
});

$("soru-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const question = $("soru").value;
  $("soru").value = "";
  ask(question);
});

$("pdf-btn").addEventListener("click", () => $("pdf-dosya").click());
$("pdf-dosya").addEventListener("change", (e) => {
  const file = e.target.files[0];
  e.target.value = ""; // aynı dosya yeniden seçilebilsin
  $("pdf-btn").blur();
  openPdf(file);
});

$("nav-ana").addEventListener("click", () => showView("karsilama"));
$("nav-sayfa").addEventListener("click", showPageView);
$("tumunu-oku").addEventListener("click", () => state.segments && playSegments(state.segments.all));
$("ozet-oku").addEventListener("click", () => state.segments && playSegments(state.segments.summary));
$("gorsel-oku").addEventListener("click", () => state.segments && playSegments(state.segments.images));
$("tekrar-dene").addEventListener("click", () => state.retry && state.retry());

$("edge-btn").addEventListener("click", openInEdge);
$("ses-sec").addEventListener("change", (e) => changeVoice(e.target.value));
$("oynat-btn").addEventListener("click", playerToggle);
$("onceki-btn").addEventListener("click", playerPrev);
$("sonraki-btn").addEventListener("click", playerNext);
$("durdur-btn").addEventListener("click", playerStop);
$("hiz-btn").addEventListener("click", () => changeRate(0));

$("tema-btn").addEventListener("click", cycleTheme);
$("yazi-buyut").addEventListener("click", () => changeScale(1));
$("yazi-kucult").addEventListener("click", () => changeScale(-1));
$("kisayol-btn").addEventListener("click", openShortcuts);
$("kisayol-alt").addEventListener("click", openShortcuts);
$("kisayol-kapat").addEventListener("click", () => $("kisayol-dialog").close());
$("kisayol-dialog").addEventListener("click", (e) => {
  if (e.target === e.currentTarget) e.currentTarget.close(); // dışına tıklayınca kapat
});
$("gecmis-temizle").addEventListener("click", () => {
  writeHistory([]);
  renderHistory();
  setStatus("Geçmiş temizlendi.");
});

/* Asistan paneli, ekranın görünen kısmına ve alttaki oynatıcının üstüne sığsın */
const WIDE = matchMedia("(min-width: 1100px)");
let fitQueued = false;
function fitSidePanel() {
  if (fitQueued) return;
  fitQueued = true;
  requestAnimationFrame(() => {
    fitQueued = false;
    const side = document.querySelector(".col-side");
    if (!WIDE.matches || $("sonuc").hidden) return;
    const stickyTop = parseFloat(getComputedStyle(side).top) || 0;
    const top = Math.max(side.getBoundingClientRect().top, stickyTop);
    const bar = $("oynatici");
    const bottomGap = bar.hidden ? 24 : innerHeight - bar.getBoundingClientRect().top + 16;
    side.style.setProperty("--side-max", `${Math.max(320, innerHeight - top - bottomGap)}px`);
  });
}
addEventListener("scroll", fitSidePanel, { passive: true });
addEventListener("resize", fitSidePanel);
new ResizeObserver(fitSidePanel).observe($("oynatici"));
new MutationObserver(fitSidePanel).observe($("oynatici"), { attributes: true, attributeFilter: ["hidden"] });
new MutationObserver(fitSidePanel).observe($("sonuc"), { attributes: true, attributeFilter: ["hidden"] });

/* =========================================================
   Başlangıç
   ========================================================= */
(async function init() {
  updateThemeButton();
  updateRateButton();
  renderExamples();
  renderHistory();
  showView("karsilama");

  try {
    const res = await fetch("/api/durum");
    state.services = await res.json();
    updateVoiceList();
    setTimeout(prepareModelVoice, 1500); // tarayıcının ses listesi ve sayfa önce yüklensin
  } catch {
    say("Sunucuya ulaşılamadı. Uygulamayı yeniden başlatın.");
  }

  const params = new URLSearchParams(location.search);
  const preset = params.get("url");
  if (preset) $("url").value = preset;
  if (preset && params.has("oku")) { // tarayıcı eklentisinden gelindi
    history.replaceState(null, "", "/");
    analyze(preset);
    return;
  }
  $("url").focus();
  setStatus("Bir site adresi ya da konu yazıp Enter tuşuna basın. Kısayollar için soru işareti tuşuna basın.");
})();
