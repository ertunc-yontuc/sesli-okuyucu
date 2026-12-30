/* Doğal sesi ziyaretçinin tarayıcısında üreten işçi. Ayrı çalıştığı için sayfa donmaz. */
"use strict";
importScripts("ort.wasm.min.js");

const MODEL = "https://huggingface.co/rhasspy/piper-voices/resolve/b35e8d70c72a6e090b48d2886a80bce91d8a9593/tr/tr_TR/dfki/medium/tr_TR-dfki-medium.onnx";
const MODEL_SIZE = 63221984;
const STORE = "dogal-ses-1";
const SAMPLE_RATE = 22050;
let session = null;

/** Modeli indirir; bir kez inince tarayıcıda saklanır ve bir daha indirilmez. */
async function loadModel() {
  let store = null;
  try {
    store = await caches.open(STORE);
    const saved = await store.match(MODEL);
    if (saved) {
      const data = await saved.arrayBuffer();
      if (data.byteLength === MODEL_SIZE) return data;
      await store.delete(MODEL);
    }
  } catch { store = null; /* gizli mod: saklamadan devam */ }

  const res = await fetch(MODEL);
  if (!res.ok) throw new Error("model " + res.status);
  const data = new Uint8Array(MODEL_SIZE);
  const reader = res.body.getReader();
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (size + value.length > MODEL_SIZE) throw new Error("model boyutu");
    data.set(value, size);
    size += value.length;
    postMessage({ type: "progress", ratio: size / MODEL_SIZE });
  }
  if (size !== MODEL_SIZE) throw new Error("model eksik indi");
  if (store) await store.put(MODEL, new Response(data)).catch(() => {});
  return data.buffer;
}

async function synthesize(text) {
  const res = await fetch("/api/fonem", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) throw new Error("fonem " + res.status);
  const { sentences } = await res.json();
  const parts = [];
  for (const ids of sentences) {
    const out = await session.run({
      input: new ort.Tensor("int64", BigInt64Array.from(ids, BigInt), [1, ids.length]),
      input_lengths: new ort.Tensor("int64", BigInt64Array.of(BigInt(ids.length)), [1]),
      scales: new ort.Tensor("float32", Float32Array.of(0.5, 1, 0.333), [3]),
    });
    parts.push(out.output.data);
  }
  return toWav(parts);
}

/** Cümlelerin seslerini aynı yüksekliğe getirip tek WAV dosyası yapar. */
function toWav(parts) {
  const length = parts.reduce((sum, p) => sum + p.length, 0);
  const buffer = new ArrayBuffer(44 + length * 2);
  const view = new DataView(buffer);
  const word = (at, s) => { for (let i = 0; i < s.length; i++) view.setUint8(at + i, s.charCodeAt(i)); };
  word(0, "RIFF"); view.setUint32(4, 36 + length * 2, true); word(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, SAMPLE_RATE, true); view.setUint32(28, SAMPLE_RATE * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  word(36, "data"); view.setUint32(40, length * 2, true);
  const samples = new Int16Array(buffer, 44);
  let at = 0;
  for (const part of parts) {
    let peak = 1e-8;
    for (const x of part) peak = Math.max(peak, Math.abs(x));
    for (const x of part) samples[at++] = (x / peak) * 32767;
  }
  return { buffer, seconds: length / SAMPLE_RATE };
}

onmessage = async ({ data }) => {
  try {
    if (data.type === "prepare") {
      ort.env.wasm.numThreads = data.threads;
      ort.env.wasm.wasmPaths = new URL(".", self.location.href).href;
      session = await ort.InferenceSession.create(new Uint8Array(await loadModel()));
      // Isınma ve hız ölçümü: ses, okunma süresinden belirgin biçimde kısa sürede üretilebilmeli
      await synthesize("Merhaba.");
      const start = performance.now();
      const { seconds } = await synthesize("Doğal ses hazır, sayfalar artık bu sesle okunacak.");
      postMessage({ type: "ready", load: (performance.now() - start) / 1000 / seconds });
    } else {
      const { buffer } = await synthesize(data.text);
      postMessage({ type: "audio", buffer }, [buffer]);
    }
  } catch (err) {
    postMessage({ type: "error", stage: data.type, message: String(err && err.message || err) });
  }
};
