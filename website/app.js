const $ = id => document.getElementById(id);
const RATE = 16000, MAX_MINUTES = 30;
const KINDS = ["Decision", "Task", "Condition", "Question"];
let keywords = [], defaults = [], original = null, filtered = null, approved = false, savedId = "", dirty = false, audio = null, recorder = null, worker = null, timer = 0, busy = false, lines = [], draft = null, aiReady = false, asking = false;

// The same normalization as the desktop app (dictionary/normalizer.py).
const LETTERS = { "ي": "ی", "ى": "ی", "ك": "ک", "ه": "ہ", "ـ": "" };
const normalize = word => word.normalize("NFKC").replace(/[يىكهـ]/g, c => LETTERS[c])
  .replace(/\p{Mn}/gu, "").toLowerCase();
const tokens = text => [...text.matchAll(/[\p{L}\p{N}_\p{Mn}]+/gu)]
  .map(m => ({ text: normalize(m[0]), start: m.index, end: m.index + m[0].length })).filter(t => t.text);

function findKeywords(text) {
  const words = tokens(text), found = [];
  for (let i = 0; i < words.length;) {
    let best = null;
    for (const k of keywords) for (const phrase of k.phrases)
      if (phrase.length > (best?.size || 0) && phrase.every((w, j) => words[i + j]?.text === w))
        best = { name: k.name, category: k.category, size: phrase.length };
    if (best) found.push({ ...best, start: words[i].start, end: words[i + best.size - 1].end });
    i += best ? best.size : 1;
  }
  return found;
}

function say(text, error = false) { $("status").textContent = text; $("status").classList.toggle("error", error); }
const clock = s => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function refresh() {
  const recording = recorder?.state === "recording";
  $("go").disabled = busy || recording || !audio;
  $("record").disabled = $("file").disabled = $("demo").disabled = busy;
  $("file").disabled = $("demo").disabled = busy || recording;
  $("record").textContent = recording ? "Stop recording" : "Record";
  $("bar").hidden = !busy;
}

async function useAudio(blob, name) {
  audio = null; refresh(); say("Reading the audio...");
  try {
    const context = new OfflineAudioContext(1, 1, RATE);
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    if (decoded.duration > MAX_MINUTES * 60) throw new Error(`Use a file shorter than ${MAX_MINUTES} minutes here.`);
    const mono = new Float32Array(decoded.length);
    for (let c = 0; c < decoded.numberOfChannels; c++)
      decoded.getChannelData(c).forEach((v, i) => { mono[i] += v / decoded.numberOfChannels; });
    let loudest = 0;
    for (let i = 0; i < mono.length; i += 1600) {
      let sum = 0; const block = mono.subarray(i, i + 1600);
      for (const v of block) sum += v * v;
      loudest = Math.max(loudest, Math.sqrt(sum / block.length));
    }
    if (loudest < 10 ** (-50 / 20)) throw new Error("Almost no sound was found. Check your microphone and try again.");
    original = mono; filtered = await highpass(mono); audio = $("filter").checked ? filtered : original; draw();
    URL.revokeObjectURL($("player").src);
    $("player").src = URL.createObjectURL(blob); $("player").hidden = false;
    say(`Ready: ${name}, ${clock(decoded.duration)}. Press "Write the text".`);
  } catch (error) {
    say(error.name === "EncodingError" ? "This browser cannot read that file. Try MP3, WAV or M4A." : error.message, true);
  }
  refresh();
}

// Fourth-order Butterworth high-pass at 80 Hz, built from two second-order sections.
async function highpass(samples) {
  const context = new OfflineAudioContext(1, samples.length, RATE);
  const buffer = context.createBuffer(1, samples.length, RATE); buffer.copyToChannel(samples, 0);
  const source = context.createBufferSource(); source.buffer = buffer;
  let node = source;
  for (const q of [0.5412, 1.3066]) {
    const filter = context.createBiquadFilter(); filter.type = "highpass"; filter.frequency.value = 80;
    filter.Q.value = 20 * Math.log10(q);  // Web Audio takes the high-pass Q in decibels.
    node = node.connect(filter);
  }
  node.connect(context.destination); source.start();
  return (await context.startRendering()).getChannelData(0).slice();
}

// Average power spectrum in dB from Hann-windowed 1024-point FFTs.
function spectrum(samples) {
  const N = 1024, power = new Float64Array(N / 2), step = Math.max(N, Math.floor(samples.length / 200));
  let count = 0;
  for (let at = 0; at + N <= samples.length; at += step, count++) {
    const re = new Float64Array(N), im = new Float64Array(N);
    for (let i = 0, j = 0; i < N; i++) {
      re[j] = samples[at + i] * (0.5 - 0.5 * Math.cos(2 * Math.PI * i / N));
      let bit = N >> 1; while (j & bit) { j ^= bit; bit >>= 1; } j |= bit;
    }
    for (let size = 2; size <= N; size *= 2) for (let k = 0; k < size / 2; k++) {
      const c = Math.cos(2 * Math.PI * k / size), s = -Math.sin(2 * Math.PI * k / size);
      for (let a = k; a < N; a += size) {
        const b = a + size / 2, x = re[b] * c - im[b] * s, y = re[b] * s + im[b] * c;
        re[b] = re[a] - x; im[b] = im[a] - y; re[a] += x; im[a] += y;
      }
    }
    for (let i = 0; i < N / 2; i++) power[i] += re[i] ** 2 + im[i] ** 2;
  }
  return power.map(p => 10 * Math.log10(p / Math.max(count, 1) + 1e-12));
}

function draw() {
  $("graphs").hidden = false;
  const set = [[original, "#94a3b8"], [filtered, "#4f46e5"]];
  const pen = id => { const c = $(id), g = c.getContext("2d"); g.clearRect(0, 0, c.width, c.height); return [g, c.width, c.height]; };
  const [w, W, H] = pen("wave");
  for (const [samples, color] of set) {
    w.strokeStyle = color; w.beginPath(); const step = samples.length / W;
    for (let x = 0; x < W; x++) {
      let peak = 0; for (let i = Math.floor(x * step); i < (x + 1) * step && i < samples.length; i++) peak = Math.max(peak, Math.abs(samples[i]));
      w.moveTo(x, H / 2 - peak * H / 2); w.lineTo(x, H / 2 + peak * H / 2 + 1);
    }
    w.stroke();
  }
  const [f, FW, FH] = pen("freq"), curves = set.map(([samples]) => spectrum(samples)), top = Math.max(...curves[0]);
  const X = hz => Math.log10(hz / 20) / Math.log10(400) * FW;
  f.font = "20px Segoe UI, sans-serif"; f.fillStyle = "#5d6480"; f.strokeStyle = "#dfe2ee";
  for (const hz of [80, 250, 1000, 4000]) { f.beginPath(); f.moveTo(X(hz), 0); f.lineTo(X(hz), FH - 26); f.stroke(); f.fillText(hz < 1000 ? `${hz} Hz` : `${hz / 1000} kHz`, X(hz) - 24, FH - 4); }
  curves.forEach((curve, n) => {
    f.strokeStyle = set[n][1]; f.lineWidth = 3; f.beginPath();
    curve.forEach((db, i) => { const hz = i * RATE / 1024; if (hz >= 20) f.lineTo(X(hz), Math.min(1, (top - db) / 80) * (FH - 30)); });
    f.stroke(); f.lineWidth = 1;
  });
}
$("filter").onchange = () => { if (original) audio = $("filter").checked ? filtered : original; };

$("record").onclick = async () => {
  if (recorder?.state === "recording") { recorder.stop(); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const parts = [], started = Date.now();
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = e => parts.push(e.data);
    recorder.onstop = () => {
      clearInterval(timer); stream.getTracks().forEach(t => t.stop());
      useAudio(new Blob(parts, { type: recorder.mimeType }), "your recording");
    };
    recorder.start(); audio = null;
    say("Recording 00:00");
    timer = setInterval(() => {
      const seconds = (Date.now() - started) / 1000;
      say(`Recording ${clock(seconds)}`);
      if (seconds >= MAX_MINUTES * 60) recorder.stop();
    }, 500);
  } catch (error) {
    say(error.name === "NotAllowedError" ? "Allow the microphone in your browser, then try again."
      : "No microphone was found.", true);
  }
  refresh();
};
$("file").onchange = () => { const f = $("file").files[0]; if (f) useAudio(f, f.name); };
$("demo").onclick = async () => {
  try {
    const response = await fetch("demo/demo_meeting_clean.mp3");
    if (!response.ok) throw new Error();
    $("language").value = "english";
    await useAudio(await response.blob(), "demo meeting");
  } catch { say("The demo could not be loaded. Check the internet.", true); }
};

$("go").onclick = () => {
  if (dirty && !confirm("Replace the current text and minutes?")) return;
  busy = true; refresh(); $("bar").removeAttribute("value"); say("Starting...");
  worker ??= new Worker("app-worker.js", { type: "module" });
  const finish = (text, error) => { busy = false; say(text, error); refresh(); };
  const fail = () => { worker?.terminate(); worker = null;
    finish("The speech model could not run. Check the internet, or try Chrome or Edge on a computer.", true); };
  worker.onerror = fail;
  worker.onmessage = ({ data }) => {
    if (data.type === "download") {
      $("bar").max = data.total; $("bar").value = data.loaded;
      say(`Getting the speech model: ${Math.round(data.loaded / 1e6)} of ${Math.round(data.total / 1e6)} MB (first time only)`);
    } else if (data.type === "working") {
      $("bar").max = data.total;
      if (data.done) $("bar").value = data.done; else $("bar").removeAttribute("value");
      say(`Writing the text: part ${data.done + 1} of ${data.total}. Keep this page open.`);
    } else if (data.type === "done") {
      lines = data.chunks.map(c => ({ ...c, kind: "" })).filter(l => l.text);
      draft = null; savedId = ""; dirty = lines.length > 0; show(); finish(lines.length ? "Done. Check the text, because it can contain mistakes." : "No speech was found.", !lines.length);
    } else { console.error(data.message); fail(); }
  };
  worker.postMessage({ audio, model: $("model").value, language: $("language").value });
};

function paint(element, text) {
  element.replaceChildren(); let at = 0;
  for (const k of findKeywords(text)) {
    const mark = document.createElement("mark"); mark.textContent = text.slice(k.start, k.end); mark.title = `${k.name} (${k.category})`;
    element.append(text.slice(at, k.start), mark); at = k.end;
  }
  element.append(text.slice(at));
}

function show() {
  $("noText").hidden = lines.length > 0;
  $("lines").replaceChildren(...lines.map((line, index) => {
    const row = document.createElement("li");
    const play = document.createElement("button"); play.type = "button"; play.className = "time"; play.textContent = clock(line.start);
    play.setAttribute("aria-label", `Play from ${clock(line.start)}`);
    play.onclick = () => { $("player").currentTime = line.start; $("player").play(); };
    const text = document.createElement("div"); text.className = "text"; text.dir = "auto"; text.contentEditable = "plaintext-only";
    text.setAttribute("role", "textbox"); text.setAttribute("aria-label", `Line ${index + 1}`); paint(text, line.text);
    text.onblur = () => { const now = text.textContent.trim(); if (now !== line.text) { line.text = now; dirty = true; } paint(text, line.text); minutes(); };
    const kind = document.createElement("select"); kind.setAttribute("aria-label", `Add line ${index + 1} to the minutes`);
    kind.append(new Option("Add to minutes", ""), ...KINDS.map(k => new Option(k, k))); kind.value = line.kind;
    kind.onchange = () => { line.kind = kind.value; dirty = true; minutes(); };
    row.append(play, text, kind); return row;
  }));
  minutes();
}

// Minutes are the lines the user picked plus the AI draft, if there is one.
const HEADINGS = { Summary: "Summary", Discussion: "Discussion points", Decision: "Decisions", Task: "Tasks",
  Condition: "Conditions", Suggestion: "Suggestions", Question: "Open questions" };
const times = item => item.starts.length ? ` (${[...new Set(item.starts.map(clock))].join(", ")})` : "";
const blocks = () => Object.keys(HEADINGS).map(kind => [kind, [
  ...(draft?.items ?? []).filter(d => d.kind === kind && d.text),
  ...lines.filter(l => l.kind === kind && l.text).map(l => ({ text: l.text, starts: [l.start] })),
]]).filter(([, list]) => list.length);
const contents = () => JSON.stringify([$("title").value, blocks().map(([kind, list]) => [kind, list.map(x => x.text + times(x))])]);

function draftRow(item) {
  const li = document.createElement("li"), text = document.createElement("span"), remove = document.createElement("button");
  text.textContent = item.text; text.className = "text"; text.dir = "auto"; text.contentEditable = "plaintext-only";
  text.setAttribute("role", "textbox"); text.setAttribute("aria-label", `${item.kind}, written by AI`);
  text.onblur = () => { const now = text.textContent.trim(); if (now !== item.text) { item.text = now; dirty = true; check(); } };
  remove.type = "button"; remove.className = "small noprint"; remove.textContent = "Remove"; remove.setAttribute("aria-label", `Remove: ${item.text}`);
  remove.onclick = () => { draft.items = draft.items.filter(d => d !== item); dirty = true; minutes(); };
  li.append(text, times(item) + " ", remove);
  for (const warning of item.warnings) {
    const p = document.createElement("p"); p.className = "warning noprint"; p.textContent = `Check: ${warning}`; li.append(p);
  }
  return li;
}

function minutes() {
  const all = blocks();
  $("minutes").replaceChildren(...all.map(([kind, list]) => {
    const block = document.createElement("div"), title = document.createElement("h3"), ul = document.createElement("ul");
    title.textContent = HEADINGS[kind];
    ul.append(...list.map(x => { if (x.kind) return draftRow(x);
      const li = document.createElement("li"); li.dir = "auto"; li.textContent = x.text + times(x); return li; }));
    block.append(title, ul); return block;
  }));
  $("empty").hidden = all.length > 0;
  $("drafted").hidden = !draft?.items.length;
  $("drafted").textContent = draft ? `Drafted by AI (${draft.model}). Check every line against the recording.` : "";
  $("omissions").replaceChildren(...(draft?.omissions ?? []).map(text => { const li = document.createElement("li"); li.textContent = text; return li; }));
  check();
}

function check() {
  if (contents() !== approvedText) approved = false;
  $("ask").disabled = asking || !aiReady || !lines.length;
  share(blocks().length > 0);
}

// The server holds the Claude key. The access code stops visitors from spending its credits.
const askSay = (text, error = false) => { $("askNote").textContent = text; $("askNote").classList.toggle("error", error); };
$("askForm").onsubmit = async event => {
  event.preventDefault();
  const sent = lines.filter(l => l.text), source = lines;
  if (asking || !sent.length) return;
  if (!confirm("Send the text of this meeting to Claude, a cloud AI service by Anthropic? The audio is not sent. Continue only if everyone in the meeting agreed.")) return;
  if (draft && !confirm("Replace the current AI draft and your changes to it?")) return;
  asking = true; check(); askSay("Claude is writing the minutes. This can take a few minutes. Keep this page open.");
  try {
    const response = await fetch("/api/minutes", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Access-Code": encodeURIComponent($("code").value.trim()) },
      body: JSON.stringify({ consent: true, lines: sent.map(({ start, text }) => ({ start, text })), keywords: keywords.map(({ name, aliases, category }) => ({ name, aliases, category })) }),
    });
    const data = await response.json().catch(() => ({ error: "The server took too long or failed. Try again." }));
    if (!response.ok) throw new Error(data.error || "The server failed. Try again.");
    if (lines !== source) throw new Error("You opened another meeting, so the AI draft was not used.");
    const at = text => text.replace(/^Segment (\d+)/, (all, id) => sent[id - 1] ? `The line at ${clock(sent[id - 1].start)}` : all);
    draft = { model: data.model, omissions: data.omissions.map(at),
      items: data.items.map(d => ({ kind: d.kind, text: d.text, warnings: d.warnings, starts: d.evidence.filter(id => sent[id - 1]).map(id => sent[id - 1].start) })) };
    dirty = true; askSay("Draft ready. Click a line to correct it. AI can make mistakes.");
  } catch (error) {
    askSay(error instanceof TypeError ? "The server could not be reached. Check the internet." : error.message, true);
  }
  asking = false; minutes();
};
async function checkAi() {
  try { const response = await fetch("/api/minutes"); aiReady = response.ok && (await response.json()).ready === true; } catch { aiReady = false; }
  $("askFields").hidden = !aiReady;
  askSay(aiReady ? "" : "AI minutes are not available on this website yet. You can still choose lines yourself."); check();
}

// Any change to the title or the minutes cancels the approval.
let approvedText = "";
function share(ready) {
  $("print").disabled = $("approve").disabled = !ready; $("approve").disabled ||= approved;
  $("copy").disabled = $("email").disabled = $("whatsapp").disabled = !approved;
  $("save").disabled = $("keep").disabled = !lines.length;
  $("approval").textContent = approved ? "Approved. You can share these minutes now."
    : ready ? "Not approved. Check every line, then approve to unlock sharing." : "";
}
$("approve").onclick = () => {
  approvedText = contents();
  approved = true; minutes();
};
$("title").oninput = () => { dirty = lines.length > 0; minutes(); };
const minutesText = () => [$("title").value || "Meeting minutes", ...blocks().flatMap(([kind, list]) => ["", HEADINGS[kind], ...list.map(x => `- ${x.text}${times(x)}`)])].join("\n");
const tooLong = url => { if (url.length < 1900) return false;
  note("These minutes are too long for a link. Use Copy, or save a PDF and attach it."); return true; };
function note(text) { $("shareNote").textContent = text; }
$("copy").onclick = async () => { try { await navigator.clipboard.writeText(minutesText()); note("Copied."); } catch { note("The browser did not allow copying."); } };
$("email").onclick = () => {
  const url = `mailto:?subject=${encodeURIComponent($("title").value || "Meeting minutes")}&body=${encodeURIComponent(minutesText().replaceAll("\n", "\r\n"))}`;
  if (!tooLong(url)) { note("Your email program opens with a draft. You choose the people and press send."); location.href = url; }
};
$("whatsapp").onclick = () => {
  const url = `https://wa.me/?text=${encodeURIComponent(minutesText())}`;
  if (!tooLong(url) && confirm("This gives the minutes to WhatsApp. You then choose a contact and press send. Continue?")) window.open(url, "_blank", "noopener");
};

// Saved meetings and the keyword list stay in this browser.
function read(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } }
function write(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch { return false; } }
function meetings() {
  const all = read("meetings", []); $("noMeetings").hidden = all.length > 0;
  $("meetings").replaceChildren(...all.map(m => {
    const row = document.createElement("li"), name = document.createElement("span"), open = document.createElement("button"), remove = document.createElement("button");
    name.textContent = `${m.title || "Meeting"}, ${new Date(m.date).toLocaleString()}`; open.textContent = "Open"; remove.textContent = "Delete";
    for (const b of [open, remove]) { b.type = "button"; b.className = "small"; b.setAttribute("aria-label", `${b.textContent} ${m.title || "meeting"}`); }
    open.onclick = () => {
      if (busy || (dirty && !confirm("Open this meeting and lose unsaved changes?"))) return;
      lines = m.lines; draft = m.draft ?? null; savedId = m.id; $("title").value = m.title; dirty = false; $("player").removeAttribute("src"); $("player").hidden = true;
      audio = original = filtered = null; $("graphs").hidden = true; refresh(); show(); say("Saved meeting opened. Its audio was not saved."); $("check").scrollIntoView();
    };
    remove.onclick = () => { if (!confirm(`Delete "${m.title || "Meeting"}" from this browser?`)) return;
      write("meetings", read("meetings", []).filter(x => x.id !== m.id)); if (savedId === m.id) { savedId = ""; dirty = lines.length > 0; } meetings(); };
    row.append(name, open, remove); return row;
  }));
}
$("keep").onclick = () => {
  savedId ||= crypto.randomUUID();
  const entry = { id: savedId, title: $("title").value.trim(), date: new Date().toISOString(), draft, lines: lines.map(({ start, text, kind }) => ({ start, text, kind })) };
  if (write("meetings", [entry, ...read("meetings", []).filter(m => m.id !== savedId)])) { dirty = false; note("Saved in this browser, without the audio."); meetings(); }
  else note("This browser could not save the meeting. Use Save as text file.");
};

function setKeywords(list, store) {
  keywords = list.map(k => ({ ...k, phrases: [k.name, ...k.aliases].map(a => tokens(a).map(t => t.text)).filter(p => p.length) }));
  if (store && !write("keywords", list)) alert("This browser could not save the keyword list.");
  $("words").replaceChildren(...list.map((k, i) => {
    const row = document.createElement("li"), name = document.createElement("span"), remove = document.createElement("button");
    name.textContent = [...new Set([k.name, ...k.aliases])].join(", "); name.dir = "auto"; remove.textContent = "Remove"; remove.type = "button"; remove.className = "small";
    remove.setAttribute("aria-label", `Remove ${k.name}`); remove.onclick = () => setKeywords(list.filter((_, j) => j !== i), true);
    row.append(name, remove); return row;
  }));
  $("wordCount").textContent = list.length; if (lines.length) show();
}
$("addWord").onsubmit = event => {
  event.preventDefault(); const name = $("word").value.trim(); if (!tokens(name).length) return;
  const aliases = $("spellings").value.split(/[,،]/).map(a => a.trim()).filter(Boolean), list = keywords.map(({ phrases, ...k }) => k);
  setKeywords([{ name, aliases, category: $("category").value }, ...list.filter(k => normalize(k.name) !== normalize(name))], true); event.target.reset(); $("word").focus();
};
$("resetWords").onclick = () => { if (defaults.length && confirm("Replace your list with the original one?")) { localStorage.removeItem("keywords"); setKeywords(defaults, false); } };

$("save").onclick = () => {
  const chosen = blocks().flatMap(([kind, list]) => list.map(x => `${kind}: ${x.text}${times(x)}`));
  const text = [$("title").value || "Meeting", "", ...(chosen.length ? ["MINUTES", ...chosen, ""] : []), "TRANSCRIPT",
    ...lines.map(l => `[${clock(l.start)}] ${l.text}`)].join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/plain;charset=utf-8" }));
  link.download = "meeting.txt"; link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
$("print").onclick = () => { $("printTitle").textContent = $("title").value || "Meeting minutes"; window.print(); };
window.addEventListener("beforeunload", e => { if (busy || recorder?.state === "recording" || dirty) e.preventDefault(); });
fetch("keywords.json").then(r => r.json()).then(list => { defaults = list; setKeywords(read("keywords", list), false); })
  .catch(() => setKeywords(read("keywords", []), false));
meetings(); minutes(); refresh(); checkAi();
