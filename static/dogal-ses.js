/* Doğal ses: Türkçe ses modeli ziyaretçinin tarayıcısında çalışır.
   Edge dışındaki tarayıcılarda (Chrome, Firefox) cihazın robotik sesinin yerine kullanılır. */
"use strict";

const naturalVoice = {
  state: "off",       // off | loading | ready | failed | slow
  progress: 0,        // indirme yüzdesi (10'ar 10'ar)
  onchange: null,
  worker: null,
  queue: [],          // [{ text, resolve }]
  busy: null,         // o an seslendirilen iş

  supported() {
    return typeof Worker === "function" && typeof WebAssembly === "object" && window.isSecureContext;
  },

  set(state) {
    this.state = state;
    if (this.onchange) this.onchange();
  },

  /** Modeli indirip hazırlar (ilk seferde yaklaşık 75 MB, sonra tarayıcıda saklı kalır). */
  prepare() {
    if (this.state !== "off" && this.state !== "failed") return;
    this.progress = 0;
    this.worker = new Worker("/static/ses/isci.js");
    this.worker.onmessage = ({ data }) => this.receive(data);
    this.worker.onerror = () => this.stop("failed");
    this.set("loading");
    const cores = navigator.hardwareConcurrency || 2;
    this.worker.postMessage({ type: "prepare", threads: window.crossOriginIsolated ? Math.max(1, Math.min(4, cores - 1)) : 1 });
  },

  receive(data) {
    if (data.type === "progress") {
      const step = Math.floor(data.ratio * 10) * 10;
      if (step !== this.progress) { this.progress = step; this.set("loading"); }
    } else if (data.type === "ready") {
      if (data.load > 0.85) this.stop("slow"); else this.set("ready");
    } else if (data.type === "error" && data.stage === "prepare") {
      this.stop("failed");
    } else {
      const job = this.busy;
      this.busy = null;
      if (job) job.resolve(data.type === "audio" ? new Blob([data.buffer], { type: "audio/wav" }) : null);
      this.next();
    }
  },

  stop(state) {
    if (this.worker) this.worker.terminate();
    this.worker = null;
    if (this.busy) this.busy.resolve(null);
    this.busy = null;
    this.clear();
    this.set(state);
  },

  next() {
    if (this.busy || !this.queue.length) return;
    this.busy = this.queue.shift();
    this.worker.postMessage({ type: "speak", text: this.busy.text });
  },

  /** Metnin ses dosyasını üretir. Olmazsa null döner ve cihazın sesi kullanılır. */
  speak(text) {
    return new Promise((resolve) => {
      this.queue.push({ text, resolve });
      this.next();
    });
  },

  /** Şimdi okunacak bölüm, önceden hazırlanan bölümlerin önüne geçer. */
  hurry(text) {
    const at = this.queue.findIndex((job) => job.text === text);
    if (at > 0) this.queue.unshift(...this.queue.splice(at, 1));
  },

  clear() {
    for (const job of this.queue.splice(0)) job.resolve(null);
  },
};
