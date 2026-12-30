"use strict";

/* =========================================================
   Dinleme modu: okunan metin tam ekranda büyük harflerle akar, o an okunan
   kelime Braille hücreleriyle yazılır. "Görmeden dene" ekranı karartır.
   app.js'teki player, state, settings ve h() kullanılır.
   ========================================================= */

/* ---------- Türkçe Braille ---------- */
const BRAILLE = {
  a: "⠁", b: "⠃", c: "⠉", ç: "⠡", d: "⠙", e: "⠑", f: "⠋", g: "⠛", ğ: "⠣", h: "⠓", ı: "⠔", i: "⠊", j: "⠚",
  k: "⠅", l: "⠇", m: "⠍", n: "⠝", o: "⠕", ö: "⠪", p: "⠏", q: "⠟", r: "⠗", s: "⠎", ş: "⠩", t: "⠞", u: "⠥",
  ü: "⠳", v: "⠧", w: "⠺", x: "⠭", y: "⠽", z: "⠵", ".": "⠲", ",": "⠂", "'": "⠄",
};
const HATS = { â: "a", î: "i", û: "u" };
const DIGITS = "jabcdefghi"; // 0 = j, 1 = a, 2 = b ...

/** Kelimeyi [{ cell, caption }] listesine çevirir. Rakamların önüne sayı, büyük harfin önüne büyük harf işareti gelir. */
function toBraille(word) {
  const cells = [];
  let inNumber = false;
  for (const char of word.replace(/[’‘]/g, "'")) {
    if (/\d/.test(char)) {
      if (!inNumber) cells.push({ cell: "⠼", caption: "sayı" });
      inNumber = true;
      cells.push({ cell: BRAILLE[DIGITS[char]], caption: char });
      continue;
    }
    inNumber = false;
    const lower = char.toLocaleLowerCase("tr");
    const base = HATS[lower] || lower;
    if (!BRAILLE[base]) continue; // karşılığı olmayan işaretler gösterilmez
    if (lower !== char) cells.push({ cell: "⠠", caption: "büyük" });
    if (HATS[lower]) cells.push({ cell: "⠈", caption: "şapka" });
    cells.push({ cell: BRAILLE[base], caption: char });
  }
  return cells;
}

function brailleCell({ cell, caption }, order) {
  const bits = cell.codePointAt(0) - 0x2800;
  const dots = [0, 3, 1, 4, 2, 5].map((bit) => h("i", { class: bits & (1 << bit) ? "on" : null }));
  const node = h("span", { class: "bh" }, h("span", { class: "bh-dots" }, dots), h("small", { text: caption }));
  node.style.setProperty("--order", order);
  return node;
}

/* ---------- Metni kelimelere ve ekrana sığan satırlara bölme ---------- */
function splitWords(text) {
  const words = [];
  let line = 0, count = 0, total = 0;
  for (const match of text.matchAll(/\S+/g)) {
    const word = match[0];
    const pause = /[.!?…]["”')]*$/.test(word) ? 9 : /[,;:]$/.test(word) ? 4 : 1;
    words.push({ word, char: match.index, line, start: total });
    total += word.length + pause; // okunma süresi yaklaşık olarak harf sayısı kadardır
    count++;
    if ((pause === 9 && count > 2) || (pause === 4 && count > 7) || count >= 13) { line++; count = 0; }
  }
  return { words, total };
}

const listen = {
  open: false, dark: false, darkSince: 0, raf: 0,
  text: null, split: null, wordIndex: -1, line: -1,
  level: 0, phase: 0, last: 0, returnTo: null,
};

/** O an okunan kelimenin sırası. Ses dosyasında süreden, tarayıcı sesinde kelime bildirimlerinden bulunur. */
function spokenWord() {
  const { words, total } = listen.split;
  const clock = player.clock;
  if (!clock || clock.text !== listen.text) return 0;
  let index = 0;
  if (clock.audio || !clock.heard) {
    const ratio = clock.audio
      ? (clock.audio.duration ? clock.audio.currentTime / clock.audio.duration : 0)
      : (clock.start ? ((performance.now() - clock.start) / 1000) * 14 * player.rate / total : 0);
    while (index + 1 < words.length && words[index + 1].start <= ratio * total) index++;
  } else {
    while (index + 1 < words.length && words[index + 1].char <= clock.char) index++;
  }
  return index;
}

function showWord(index) {
  if (index === listen.wordIndex) return;
  listen.wordIndex = index;
  const { words } = listen.split;
  const current = words[index];
  if (current.line !== listen.line) {
    listen.line = current.line;
    $("dm-metin").replaceChildren(...words.flatMap((w, i) =>
      w.line === current.line ? [h("span", { class: "dm-kelime", "data-i": i, text: w.word }), " "] : []));
  }
  for (const node of $("dm-metin").children) {
    const i = Number(node.dataset.i);
    node.classList.toggle("done", i < index);
    node.classList.toggle("now", i === index);
  }
  const cells = toBraille(current.word);
  if (!cells.length) return;
  $("dm-braille").style.setProperty("--n", Math.max(cells.length, 7));
  $("dm-braille").replaceChildren(...cells.map(brailleCell));
}

/* ---------- Ses dalgaları ---------- */
function motionOff() {
  return REDUCED_MOTION || settings.still === true;
}

function drawWaves(now) {
  const canvas = $("dm-dalga");
  const size = canvas.clientWidth;
  const ratio = Math.min(devicePixelRatio || 1, 2);
  if (canvas.width !== Math.round(size * ratio)) canvas.width = canvas.height = Math.round(size * ratio);
  const ctx = canvas.getContext("2d");
  const step = Math.min(now - listen.last, 60) / 1000;
  listen.last = now;
  const still = motionOff();
  const playing = player.state === "playing";
  // Okurken hece ritmine benzer bir hareket, dururken hafif bir nefes
  const target = still ? 0.35 : playing ? 0.45 + 0.55 * Math.abs(Math.sin(now / 170) * Math.sin(now / 610)) : 0.12;
  listen.level += (target - listen.level) * Math.min(1, step * 9);
  if (!still) listen.phase += step * (playing ? 1.7 : 0.4);

  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, size, size);
  ctx.translate(size / 2, size / 2);
  ctx.strokeStyle = getComputedStyle(canvas).color;
  for (let ring = 0; ring < 4; ring++) {
    const radius = size * (0.25 + ring * 0.055);
    const height = size * 0.034 * listen.level * (1 + ring * 0.35);
    ctx.globalAlpha = 0.85 - ring * 0.2;
    ctx.lineWidth = 3 - ring * 0.5;
    ctx.beginPath();
    for (let i = 0; i <= 180; i++) {
      const angle = (i / 180) * Math.PI * 2;
      const wave = Math.sin(angle * (5 + ring) + listen.phase * (2 + ring * 0.4)) +
        0.6 * Math.sin(angle * (9 - ring) - listen.phase * 3);
      const r = radius + height * wave;
      ctx.lineTo(Math.cos(angle) * r, Math.sin(angle) * r);
    }
    ctx.closePath();
    ctx.stroke();
  }
}

function listenFrame(now) {
  if (!listen.open) return;
  listen.raf = requestAnimationFrame(listenFrame);
  if (listen.dark) return; // ekran karanlık: çizilecek bir şey yok
  drawWaves(now);
  if (player.state === "playing" && listen.split && listen.split.words.length) showWord(spokenWord());
}

/* ---------- Oynatıcıyla eşleme ---------- */
function syncListening() {
  if (!listen.open) return;
  const segment = player.segments[player.index];
  const playing = player.state === "playing";
  $("dm-oynat-ikon").setAttribute("href", playing ? "#i-pause" : "#i-play");
  $("dm-oynat").setAttribute("aria-label", playing ? "Duraklat" : "Oynat");
  $("dm-onceki").disabled = $("onceki-btn").disabled;
  $("dm-sonraki").disabled = $("sonraki-btn").disabled;
  const total = player.segments.length;
  $("dm-bolum").textContent = !segment ? "" : player.finished ? "Okuma tamamlandı"
    : segment.label + (total > 1 ? ` · ${player.index + 1}/${total}` : "");
  $("dm-ilerleme").style.width = $("ilerleme-cubuk").style.width;
  if (!segment || segment.text === listen.text) return;
  listen.text = segment.text;
  listen.split = splitWords(segment.text);
  listen.wordIndex = listen.line = -1;
  if (listen.split.words.length) showWord(0);
}
document.addEventListener("oynatici", syncListening);

function updateStillButton() {
  $("dm-hareket").hidden = REDUCED_MOTION; // sistemde zaten kapalı
  $("dm-hareket").setAttribute("aria-pressed", String(settings.still === true));
  $("dinleme").classList.toggle("still", motionOff());
}

/* ---------- Açma ve kapama ---------- */
function setOthersInert(inert) {
  for (const el of document.body.children) {
    if (el !== $("dinleme") && !["SCRIPT", "DIALOG"].includes(el.tagName)) el.inert = inert;
  }
}

function openListening({ play = true } = {}) {
  if (listen.open) return true;
  if (!state.segments) {
    setStatus("Dinleme modu için önce bir sayfa ya da belge açın.");
    say("Önce bir sayfa ya da belge açın.");
    return false;
  }
  listen.open = true;
  listen.returnTo = document.activeElement;
  listen.text = null;
  listen.last = performance.now();
  $("dm-baslik").textContent = state.page.title;
  $("dm-not").textContent = "";
  $("dinleme").hidden = false;
  document.body.classList.add("listening");
  setOthersInert(true);
  updateStillButton();
  $("dm-oynat").focus();
  document.documentElement.requestFullscreen?.().catch(() => { /* izin yoksa pencere içinde kalır */ });
  if (play && player.state !== "playing") playSegments(state.segments.all);
  syncListening();
  listen.raf = requestAnimationFrame(listenFrame);
  return true;
}

function closeListening() {
  if (!listen.open) return;
  if (listen.dark) lightsOn();
  listen.open = false;
  cancelAnimationFrame(listen.raf);
  $("dinleme").hidden = true;
  document.body.classList.remove("listening");
  setOthersInert(false);
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  if (listen.returnTo && listen.returnTo.isConnected) listen.returnTo.focus();
}

/* ---------- Görmeden dene ---------- */
function lightsOff() {
  if (!openListening({ play: false }) || listen.dark) return;
  listen.dark = true;
  listen.darkSince = Date.now();
  $("karanlik").hidden = false;
  $("karanlik").focus();
  playSegments([
    { label: "Görmeden dene", quick: true, text: "Ekran karardı. Şimdi sayfayı yalnızca sesle takip edin. " +
      "Soru sormak için Boşluk tuşunu basılı tutup konuşun. Ekranı açmak için Escape tuşuna basın ya da ekrana dokunun." },
    ...state.segments.all,
  ]);
}

function lightsOn() {
  if (!listen.dark) return;
  listen.dark = false;
  $("karanlik").hidden = true;
  const seconds = Math.round((Date.now() - listen.darkSince) / 1000);
  const minutes = Math.floor(seconds / 60);
  const time = (minutes ? `${minutes} dakika ` : "") + `${seconds % 60} saniye`;
  $("dm-not").textContent = `${time} boyunca yalnızca dinlediniz. Görme engelli biri interneti her gün böyle kullanıyor.`;
  $("dm-oynat").focus();
}

/* ---------- Olaylar ---------- */
SHORTCUTS.d = () => (listen.open ? closeListening() : openListening());
SHORTCUTS.k = () => (listen.dark ? lightsOn() : lightsOff());

// Esc önce karanlığı, sonra dinleme modunu kapatır; okumayı durdurmaz
let steppedBackAt = 0;
function stepBack() {
  steppedBackAt = Date.now();
  if (listen.dark) lightsOn(); else closeListening();
}
window.addEventListener("keydown", (e) => {
  if (!listen.open || $("kisayol-dialog").open) return;
  if (e.key === "Escape") {
    e.preventDefault();
    e.stopPropagation();
    stepBack();
  } else if (["u", "s", "y"].includes(e.key.toLowerCase())) {
    e.stopPropagation(); // arkadaki kutulara gidilmesin
  } else if (e.key === "Tab" && listen.dark) {
    e.preventDefault(); // karanlıkta görünmeyen düğmelere geçilmesin
  }
}, true);
// Tam ekranda Esc tuşunu tarayıcı kendisi yakalar; tuş yerine bu olay gelir
document.addEventListener("fullscreenchange", () => {
  if (!document.fullscreenElement && listen.open && Date.now() - steppedBackAt > 400) stepBack();
});

$("dinleme-btn").addEventListener("click", () => openListening());
$("gormeden-btn").addEventListener("click", lightsOff);
$("dm-gormeden").addEventListener("click", lightsOff);
$("dm-kapat").addEventListener("click", closeListening);
$("karanlik").addEventListener("click", lightsOn);
$("dm-oynat").addEventListener("click", playerToggle);
$("dm-onceki").addEventListener("click", playerPrev);
$("dm-sonraki").addEventListener("click", playerNext);
$("dm-hareket").addEventListener("click", () => {
  settings.still = !settings.still;
  saveSettings();
  updateStillButton();
});

// Mikrofon ve hata bildirimleri bu ekranda da görünsün ve ekran okuyucuya ulaşsın
new MutationObserver(() => {
  if (listen.open) $("dm-not").textContent = $("durum").textContent;
}).observe($("durum"), { childList: true, characterData: true, subtree: true });
