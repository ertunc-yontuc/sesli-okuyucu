/* Kullanım rehberi: girişte açılır, kısayolları sesle anlatır.
   Tarayıcılar sayfa açılır açılmaz ses çalınmasına çoğunlukla izin vermez; bu yüzden anlatım
   ilk tuşla ya da dokunuşla başlar. Sesler önceden kaydedilmiştir (static/rehber/*.mp3). */
"use strict";

const guide = {
  open: false,
  mode: null,       // null | "tour" (baştan sona) | "single" (tek tuşun açıklaması)
  atEntry: false,
  steps: null,      // [{ label, text, el, file, keys }]
  previous: null,   // rehberden önce okunan sayfa
  returnTo: null,
};

const onTouch = () => matchMedia("(hover: none) and (pointer: coarse)").matches;

/** Ekranda görünen satırlardan (klavye ya da dokunma) anlatım adımlarını kurar. */
function guideSteps() {
  const kind = onTouch() ? ".rh-dokunma" : ".rh-klavye";
  const nodes = [...$("rehber").querySelectorAll(`${kind}[data-ses], ${kind} [data-ses]`)];
  const steps = nodes.map((node) => {
    const step = {
      label: "Rehber",
      text: node.dataset.ses,
      el: node.matches(".rh-satir") ? node : null,
      file: `/static/rehber/${node.dataset.id}.mp3`,
      keys: (node.dataset.tus || "").split(" ").filter(Boolean),
      id: node.dataset.id,
    };
    // Adımlar arasında bekleme olmasın diye kayıtlar önden alınır; alınamazsa metni cihaz okur
    fetch(step.file).then((res) => (res.ok ? res.blob() : Promise.reject()))
      .then((blob) => { step.file = URL.createObjectURL(blob); }, () => { step.file = null; });
    return step;
  });
  const last = steps.findIndex((s) => s.id.endsWith("son"));
  steps.push(...steps.splice(last, 1)); // kapanış cümlesi en sonda
  return steps;
}

function openGuide({ atEntry = false } = {}) {
  if (guide.open) return;
  if (listen.open) closeListening();
  if ($("kisayol-dialog").open) $("kisayol-dialog").close();
  guide.previous = { segments: player.segments, index: player.index };
  playerStop();
  guide.open = true;
  guide.atEntry = atEntry;
  guide.mode = null;
  guide.returnTo = document.activeElement;
  $("rehber").hidden = false;
  $("rehber-gosterme").checked = Boolean(settings.guideOff);
  document.body.classList.add("guiding");
  for (const el of document.body.children) {
    if (el !== $("rehber") && !["SCRIPT", "DIALOG"].includes(el.tagName)) el.inert = true;
  }
  guide.steps = guide.steps || guideSteps();
  updateGuide();
  $("rehber-baslat").focus();
  if (atEntry) tryAutoStart(); else startTour();
}

/** Tarayıcı izin veriyorsa anlatım kendiliğinden başlar, vermiyorsa ilk tuşu bekler. */
async function tryAutoStart() {
  const probe = new Audio(guide.steps[0].file);
  try {
    await probe.play();
    probe.pause();
    if (guide.open && !guide.mode) startTour(true);
  } catch { /* izin yok: Enter beklenir */ }
}

function startTour(fileFirst = false) {
  guide.mode = "tour";
  for (const step of guide.steps) step.fileFirst = fileFirst;
  playSegments(guide.steps);
}

function explain(step) {
  guide.mode = "single";
  playSegments([step]);
}

function guideToggle() {
  if (guide.mode === "tour" && player.state !== "idle") playerToggle(); else startTour();
}

function closeGuide() {
  if (!guide.open) return;
  playerStop();
  guide.open = false;
  $("rehber").hidden = true;
  document.body.classList.remove("guiding");
  for (const el of document.body.children) el.inert = false;
  player.segments = guide.previous.segments; // yarım kalan sayfa oynatıcıya geri gelir
  player.index = guide.previous.index;
  updatePlayer();
  if (guide.atEntry && onTouch()) {
    setStatus("Bir site adresi ya da konu yazıp Oku düğmesine dokunun."); // odak verilmez: klavye açılmasın
  } else if (guide.atEntry) {
    $("url").focus();
    setStatus("Bir site adresi ya da konu yazıp Enter tuşuna basın. Rehberi yeniden açmak için Esc, sonra R tuşuna basın.");
  } else if (guide.returnTo && guide.returnTo.isConnected) {
    guide.returnTo.focus();
  }
}

function updateGuide() {
  if (!guide.open) return;
  const touring = guide.mode === "tour";
  const playing = player.state === "playing";
  $("rehber-ikon").setAttribute("href", touring && playing ? "#i-pause" : "#i-play");
  $("rehber-yazi").textContent = !touring ? "Sesli anlat"
    : playing ? "Duraklat" : player.state === "paused" ? "Devam et" : player.finished ? "Baştan dinle" : "Sesli anlat";
  const step = guide.mode && player.state !== "idle" ? player.segments[player.index] : null;
  $("rehber-altyazi").textContent = step ? step.text.replaceAll("Eskeyp", "Escape").replaceAll("Breyl", "Braille") : "";
  const done = !touring ? 0 : player.finished ? 1 : player.state === "idle" ? 0 : (player.index + 1) / guide.steps.length;
  $("rehber-ilerleme").style.width = `${done * 100}%`;
}
document.addEventListener("oynatici", updateGuide);

// Rehber açıkken tuşlar siteyi değil rehberi yönetir
window.addEventListener("keydown", (e) => {
  if (!guide.open || e.ctrlKey || e.altKey || e.metaKey || e.key === "Tab" || /^F\d+$/.test(e.key)) return;
  e.stopImmediatePropagation();
  const onCheckbox = e.target === $("rehber-gosterme");
  if (e.key === "Escape") { e.preventDefault(); closeGuide(); return; }
  if (e.key === "Enter") {
    if (e.target.closest && e.target.closest("#rehber button")) return; // düğme kendi işini yapar
    e.preventDefault();
    if (!e.repeat) guideToggle();
    return;
  }
  if (e.code === "Space" && onCheckbox) return;
  const key = e.code === "Space" ? "space" : e.key.toLowerCase();
  const step = guide.steps.find((s) => s.keys.includes(key));
  if (!step) return;
  e.preventDefault();
  if (e.repeat) return;
  if (key === "space" && !guide.mode) { startTour(); return; }
  // Anlatım sürerken oynatma tuşları gerçekten çalışır, böylece denenerek öğrenilir
  const live = { p: playerToggle, arrowright: playerNext, arrowleft: playerPrev, "+": () => changeRate(1), "-": () => changeRate(-1) }[key];
  if (live && guide.mode === "tour" && player.state !== "idle") live(); else explain(step);
}, true);
window.addEventListener("keyup", (e) => {
  if (guide.open && e.code === "Space" && e.target !== $("rehber-gosterme")) e.preventDefault(); // boşluk düğmeye basmasın
}, true);

$("rehber-baslat").addEventListener("click", guideToggle);
$("rehber-gec").addEventListener("click", closeGuide);
$("rehber-btn").addEventListener("click", () => openGuide());
$("rehber-gosterme").addEventListener("change", (e) => {
  settings.guideOff = e.target.checked;
  saveSettings();
});
$("rehber-liste").addEventListener("click", (e) => {
  const row = e.target.closest(".rh-satir");
  if (row) explain(guide.steps.find((s) => s.el === row));
});

// Eklentiden ya da bağlantıdan bir sayfayla gelindiyse rehber araya girmez
if (!settings.guideOff && !new URLSearchParams(location.search).has("url")) openGuide({ atEntry: true });
