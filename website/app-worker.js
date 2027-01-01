// Runs Whisper inside the browser, so audio is never uploaded.
import { pipeline } from "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.4.0";

const RATE = 16000, BLOCK = 1600;
let loaded = "", transcriber = null;

// Whisper reads at most 30 seconds. Cutting in the quietest moment between 15 and 28
// seconds avoids overlapping parts, which can repeat a sentence with wrong words.
function split(audio) {
  const parts = [];
  for (let start = 0; start < audio.length;) {
    let end = audio.length;
    if (end - start > 28 * RATE) {
      let quietest = Infinity;
      for (let at = start + 15 * RATE; at < start + 28 * RATE; at += BLOCK) {
        let energy = 0;
        for (let i = at - BLOCK; i < at + 2 * BLOCK; i++) energy += (audio[i] || 0) ** 2;
        if (energy <= quietest) { quietest = energy; end = at + BLOCK / 2; }
      }
    }
    parts.push([start, end]);
    start = end;
  }
  return parts;
}

// Parts without sound are skipped, because Whisper can invent words for silence.
function hasSound(part) {
  for (let i = 0; i < part.length; i += BLOCK) {
    const block = part.subarray(i, i + BLOCK);
    if (Math.sqrt(block.reduce((sum, v) => sum + v * v, 0) / block.length) > 10 ** (-50 / 20)) return true;
  }
  return false;
}

self.onmessage = async ({ data }) => {
  try {
    if (loaded !== data.model) {
      const files = {};
      transcriber = null;
      transcriber = await pipeline("automatic-speech-recognition", data.model, {
        device: "wasm", dtype: "q8",
        progress_callback: p => {
          if (p.status !== "progress" || !p.file || !p.total) return;
          files[p.file] = [p.loaded, p.total];
          const sum = i => Object.values(files).reduce((total, f) => total + f[i], 0);
          self.postMessage({ type: "download", loaded: sum(0), total: sum(1) });
        },
      });
      loaded = data.model;
    }
    const parts = split(data.audio), chunks = [];
    for (const [index, [start, end]] of parts.entries()) {
      self.postMessage({ type: "working", done: index, total: parts.length });
      const part = data.audio.slice(start, end);
      if (!hasSound(part)) continue;
      const result = await transcriber(part, {
        language: data.language, task: "transcribe", return_timestamps: true,
      });
      for (const c of result.chunks)
        chunks.push({ start: start / RATE + (c.timestamp[0] ?? 0), text: c.text.trim() });
    }
    self.postMessage({ type: "done", chunks });
  } catch (error) {
    self.postMessage({ type: "error", message: String(error?.message || error) });
  }
};
