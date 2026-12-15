"use strict";
const $ = (s) => document.querySelector(s);
const cfg = {
  mute: localStorage.getItem("mute") === "1",
  google: localStorage.getItem("google") === "1",
  gl: localStorage.getItem("gl") || "hi-IN",
};
const MAX_SECONDS = 25, RATE = 16000;
const logEl = $("#log"), stateEl = $("#state"), talk = $("#talk");
let busy = false, rec = null;

function setState(t) { stateEl.textContent = t; }
function add(kind, text) {
  const hint = logEl.querySelector(".hint"); if (hint) hint.remove();
  const d = document.createElement("div"); d.className = "msg " + kind; d.textContent = text;
  logEl.appendChild(d); logEl.scrollTop = logEl.scrollHeight;
  while (logEl.children.length > 40) logEl.firstChild.remove();
}

async function post(path, body, type) {
  const r = await fetch(path, { method: "POST", credentials: "same-origin", headers: { "X-Vini-App": "1", "Content-Type": type }, body });
  const ct = r.headers.get("content-type") || "";
  if (!r.ok || !ct.includes("json")) throw new Error(r.status === 403 || !ct.includes("json") ? "signin" : "server");
  return r.json();
}

function voiceFor(lang) {
  const want = lang === "hi" ? "hi" : "en";
  const vs = speechSynthesis.getVoices();
  return vs.find((v) => v.lang.toLowerCase().startsWith(want + "-in")) || vs.find((v) => v.lang.toLowerCase().startsWith(want)) || null;
}
function speak(text, lang) {
  if (cfg.mute || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang === "hi" ? "hi-IN" : "en-IN";
  const v = voiceFor(lang); if (v) u.voice = v;
  speechSynthesis.speak(u);
}

function show(res) {
  if (res.heard) add("me", res.heard);
  add("vini", res.reply);
  speak(res.reply, res.lang);
}
function fail(e) {
  add("err", e.message === "signin" ? "Please sign in again: reload this page." : "Vini could not be reached. Is the Mac on?");
  setState("Ready");
}

async function run(fn) {
  if (busy) return;
  busy = true; talk.classList.add("busy"); setState("Thinking…");
  try { show(await fn()); setState("Ready"); } catch (e) { fail(e); }
  busy = false; talk.classList.remove("busy");
}

// ---- recording: raw 16 kHz mono WAV, understood on the Mac (nothing goes to Google unless you switch it on)
function toWav(samples, inRate) {
  if (inRate !== RATE) {
    const ratio = inRate / RATE, n = Math.floor(samples.length / ratio), out = new Float32Array(n);
    for (let i = 0; i < n; i++) { const p = i * ratio, i0 = Math.floor(p), i1 = Math.min(i0 + 1, samples.length - 1); out[i] = samples[i0] + (samples[i1] - samples[i0]) * (p - i0); }
    samples = out;
  }
  const buf = new ArrayBuffer(44 + samples.length * 2), v = new DataView(buf);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
  v.setUint16(22, 1, true); v.setUint32(24, RATE, true); v.setUint32(28, RATE * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, samples[i])) * 32767, true);
  return new Blob([buf], { type: "audio/wav" });
}

async function startRec() {
  if (busy || rec) return;
  if (cfg.google) return startGoogle();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    const ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: RATE });
    const src = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1), chunks = [];
    proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    src.connect(proc); proc.connect(ctx.destination);
    rec = { stream, ctx, proc, src, chunks, t0: Date.now(), timer: setTimeout(stopRec, MAX_SECONDS * 1000), released: rec === "stop" };
    talk.classList.add("rec"); setState("Listening…");
    if (rec.released) stopRec();
  } catch (e) { rec = null; add("err", "I need the microphone: allow it for this app in Android settings."); }
}

function stopRec() {
  if (!rec) return;
  const r = rec; rec = null; clearTimeout(r.timer);
  talk.classList.remove("rec");
  r.proc.disconnect(); r.src.disconnect(); r.stream.getTracks().forEach((t) => t.stop());
  const rate = r.ctx.sampleRate; r.ctx.close();
  const n = r.chunks.reduce((a, c) => a + c.length, 0);
  if (Date.now() - r.t0 < 400 || n < rate * 0.4) { setState("Hold the button while you speak"); return; }
  const all = new Float32Array(n); let o = 0; for (const c of r.chunks) { all.set(c, o); o += c.length; }
  const blob = toWav(all, rate);
  run(() => post("/api/audio", blob, "audio/wav"));
}

function startGoogle() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { add("err", "Google speech is not available in this browser."); return; }
  const r = new SR(); r.lang = cfg.gl; r.interimResults = false; r.maxAlternatives = 1;
  rec = { google: r }; talk.classList.add("rec"); setState("Listening…");
  r.onresult = (e) => { const t = e.results[0][0].transcript; rec = null; talk.classList.remove("rec"); run(() => post("/api/say", JSON.stringify({ text: t }), "application/json")); };
  r.onerror = () => { rec = null; talk.classList.remove("rec"); setState("Ready"); };
  r.onend = () => { if (rec && rec.google === r) { rec = null; talk.classList.remove("rec"); setState("Ready"); } };
  r.start();
}
function stopAny() { if (rec && rec.google) { rec.google.stop(); } else if (rec) stopRec(); }

talk.addEventListener("pointerdown", (e) => { e.preventDefault(); talk.setPointerCapture(e.pointerId); startRec(); });
["pointerup", "pointercancel"].forEach((ev) => talk.addEventListener(ev, (e) => { e.preventDefault(); stopAny(); }));
talk.addEventListener("contextmenu", (e) => e.preventDefault());
talk.addEventListener("keydown", (e) => { if (e.code === "Space" && !e.repeat) { e.preventDefault(); startRec(); } });
talk.addEventListener("keyup", (e) => { if (e.code === "Space") { e.preventDefault(); stopAny(); } });

// ---- typed text and quick buttons
$("#typed").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = $("#text").value.trim(); if (!t) return;
  $("#text").value = "";
  run(() => post("/api/say", JSON.stringify({ text: t }), "application/json"));
});
document.querySelectorAll("#quick button").forEach((b) => b.addEventListener("click", () => {
  run(() => post("/api/say", JSON.stringify({ quick: b.dataset.q }), "application/json"));
}));

// ---- settings
const dlg = $("#settings");
function paintSettings() { $("#set-mute").checked = cfg.mute; $("#set-google").checked = cfg.google; $("#set-gl").value = cfg.gl; $("#gl-row").hidden = !cfg.google; }
$("#gear").addEventListener("click", () => { paintSettings(); dlg.showModal(); });
$("#close-settings").addEventListener("click", () => dlg.close());
$("#set-mute").addEventListener("change", (e) => { cfg.mute = e.target.checked; localStorage.setItem("mute", cfg.mute ? "1" : "0"); if (cfg.mute) speechSynthesis.cancel(); });
$("#set-google").addEventListener("change", (e) => { cfg.google = e.target.checked; localStorage.setItem("google", cfg.google ? "1" : "0"); paintSettings(); });
$("#set-gl").addEventListener("change", (e) => { cfg.gl = e.target.value; localStorage.setItem("gl", cfg.gl); });

// ---- app-icon shortcuts (/?q=lights_off): only the fixed quick buttons can be triggered this way
const q = new URLSearchParams(location.search).get("q");
if (q && document.querySelector(`#quick [data-q="${CSS.escape(q)}"]`)) {
  history.replaceState(null, "", "/");
  run(() => post("/api/say", JSON.stringify({ quick: q }), "application/json"));
}
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
if ("speechSynthesis" in window) speechSynthesis.getVoices();
