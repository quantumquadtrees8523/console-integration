// A voice call with Console's agent, over the chat card (console-chat-card.js). It listens, sends each
// thing the person says as a message in one chat, and reads the reply aloud. The house turns speech into
// words and back (voice.py). The microphone is on only from the tap that starts a call until it ends.
// Speaking into the box you type in (Dictation) uses the same ear and the same half of voice.py.
import { halts } from "./console-hearth.js";

const RATE = 16000;
const FRAME = 320;            // 20 ms at 16 kHz
const BEFORE = 15;            // frames kept from before the person was heard to speak: 300 ms
const QUIET = 40;             // this much silence ends what they were saying: 800 ms
const PAUSE = 15;             // after this much, what they said so far is sent, in case that was all of it: 300 ms
const SHORTEST = 10;          // less voice than this is a knock or a cough: 200 ms
const LONGEST = 2250;         // 45 s
const OVER = 15;              // speaking over the reply takes this much voice: 300 ms
const SHORT = 150;            // "stop" is short: anything longer said while it works isn't for it: 3 s
const HANG_UP_MS = 60000;     // nobody has said anything for this long

// When someone starts and stops speaking, from the loudness of each frame. `over`: the reply is playing,
// so it takes more, and for longer, or the call would hear itself.
export class Ear {
  constructor() { this.floor = 0.004; this.reset(); }
  reset() { this.kept = []; this.speaking = false; this.voiced = 0; this.still = 0; }
  frame(samples, over = false) {
    let sum = 0;
    for (const s of samples) sum += s * s;
    const loud = Math.sqrt(sum / samples.length);
    const bar = Math.max(0.012, this.floor * 3) * (over ? 2.5 : 1);
    const voice = loud > bar;
    if (!voice && !over) this.floor = this.floor * 0.97 + loud * 0.03;
    this.level = Math.min(1, loud * 8);
    this.kept.push(samples);
    if (!this.speaking) {
      this.voiced = voice ? this.voiced + 1 : Math.max(0, this.voiced - 1);
      const need = over ? OVER : 3;
      if (this.kept.length > BEFORE + need) this.kept.shift();
      if (this.voiced < need) return null;
      this.speaking = true; this.still = 0;
      return "start";
    }
    if (voice) { this.voiced += 1; this.still = 0; } else this.still += 1;
    if (this.still === PAUSE && this.voiced >= SHORTEST) return { maybe: this.kept.slice() };
    if (this.still < QUIET && this.kept.length < LONGEST) return null;
    const said = this.voiced >= SHORTEST ? this.kept : null, still = this.still;
    this.reset();
    return said ? { said, still } : "nothing";
  }
}

export function wav(frames) {
  const length = frames.reduce((n, f) => n + f.length, 0), out = new DataView(new ArrayBuffer(44 + length * 2));
  const word = (at, text) => { for (let i = 0; i < 4; i++) out.setUint8(at + i, text.charCodeAt(i)); };
  word(0, "RIFF"); out.setUint32(4, 36 + length * 2, true); word(8, "WAVE"); word(12, "fmt ");
  out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, 1, true); out.setUint32(24, RATE, true);
  out.setUint32(28, RATE * 2, true); out.setUint16(32, 2, true); out.setUint16(34, 16, true); word(36, "data"); out.setUint32(40, length * 2, true);
  let at = 44;
  for (const f of frames) for (const s of f) { out.setInt16(at, Math.max(-1, Math.min(1, s)) * 32767, true); at += 2; }
  return new Blob([out], { type: "audio/wav" });
}

// A reply as it should sound, in pieces short enough that the first is heard soon.
export function pieces(reply) {
  const plain = String(reply || "")
    .replace(/```[\s\S]*?```/g, " ").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/https?:\/\/\S+/g, "")
    .replace(/^\s*(?:[-*•>]|#+|\d+\.)\s+/gm, "").replace(/[*_`#|]+/g, "")
    .replace(/[\p{Extended_Pictographic}\u{FE0F}\u{200D}]/gu, "");
  const out = [];
  for (const line of plain.split(/\n+/)) {
    for (const part of line.match(/.+?(?:[.!?।](?=\s|$)|$)/g) || []) {
      let text = part.trim();
      while (text.length > 400) { const cut = text.lastIndexOf(" ", 400); out.push(text.slice(0, cut > 0 ? cut : 400)); text = text.slice(cut > 0 ? cut : 400).trim(); }
      if (!/[\p{L}\p{N}]/u.test(text)) continue;
      const last = out.length - 1;
      if (last > 0 && out[last].length + text.length < 200) out[last] += ` ${text}`; else out.push(text);
    }
  }
  return out;
}

const TAP = `registerProcessor("console-ear", class extends AudioWorkletProcessor {
  constructor() { super(); this.step = sampleRate / ${RATE}; this.at = 0; this.sum = 0; this.n = 0; this.out = new Float32Array(${FRAME}); this.i = 0; }
  process(inputs) {
    const input = inputs[0][0];
    if (input) for (const s of input) {
      this.sum += s; this.n += 1; this.at += 1;
      if (this.at < this.step) continue;
      this.at -= this.step; this.out[this.i++] = this.sum / this.n; this.sum = 0; this.n = 0;
      if (this.i === ${FRAME}) { this.port.postMessage(this.out); this.out = new Float32Array(${FRAME}); this.i = 0; }
    }
    return true;
  }
});`;

const STYLE = `
  :host { position: absolute; inset: 0; z-index: 5; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px; padding: 20px; box-sizing: border-box;
          background: var(--card-background-color, #fff); color: var(--primary-text-color); text-align: center; }
  .orb { width: 112px; height: 112px; border-radius: 50%; background: var(--primary-color); transform: scale(calc(1 + var(--level, 0) * .35)); transition: transform .08s linear, opacity .3s; }
  .orb.thinking { animation: wait 1.2s ease-in-out infinite; } .orb.muted { opacity: .3; }
  @keyframes wait { 0%, 100% { opacity: .45; } 50% { opacity: 1; } }
  @media (prefers-reduced-motion: reduce) { .orb { transform: none; } .orb.thinking { animation: none; opacity: .6; } }
  .state { font-size: 18px; font-weight: 600; } .words { font-size: 15px; line-height: 21px; max-width: 34em; min-height: 42px; max-height: 35%; overflow-y: auto; color: var(--secondary-text-color); }
  .buttons { display: flex; gap: 12px; }
  button { font: inherit; font-weight: 600; height: 48px; padding: 0 22px; border-radius: 24px; border: 0; cursor: pointer; background: var(--secondary-background-color); color: var(--primary-text-color); }
  button.end { background: var(--error-color, #db4437); color: #fff; }
  button:focus-visible { outline: 3px solid var(--primary-color); outline-offset: 2px; }
`;

// The microphone, from the tap that opens it until `close`: each 20 ms goes to `heard`. A call and speaking
// into the box both listen through it. Its refusals are sentences for the person.
export class Mic {
  constructor({ audio, fetch, heard, ended }) { Object.assign(this, { audio, fetch, heard, ended }); this.closed = false; }
  async open() {
    const may = await this.fetch("/api/console/voice/hear");
    if (!may.ok) throw new Error((await may.json().catch(() => ({}))).message || "I can't listen right now.");
    if (this.closed) return;
    if (!navigator.mediaDevices || !window.AudioWorkletNode) throw new Error("This page can't use the microphone. Open the house at its https address.");
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
    catch (error) { throw error.name === "NotAllowedError" || error.name === "NotFoundError" ? new Error("I need the microphone. Allow it for this site or app, then try again.") : error; }
    if (this.closed) { stream.getTracks().forEach((track) => track.stop()); return; }
    this.stream = stream;
    const url = URL.createObjectURL(new Blob([TAP], { type: "text/javascript" }));
    await this.audio.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    if (this.closed) return;
    const tap = new AudioWorkletNode(this.audio, "console-ear", { numberOfOutputs: 1 });
    tap.port.onmessage = ({ data }) => { if (!this.closed) this.heard(data); };
    this.audio.createMediaStreamSource(stream).connect(tap).connect(this.audio.destination);   // silent: it writes nothing out
    stream.getTracks()[0].addEventListener("ended", () => { if (!this.closed) this.ended(); });
  }
  on(yes) { if (this.stream) this.stream.getAudioTracks().forEach((track) => { track.enabled = yes; }); }
  close() {
    this.closed = true;
    if (this.stream) this.stream.getTracks().forEach((track) => track.stop());
  }
}

// One recording, as words, and how long it was on its way to the box and back. Throws a sentence for the person.
async function hear(fetch, frames, language) {
  const sent = performance.now();
  const answer = await fetch("/api/console/voice/hear", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wav(frames) });
  const heard = await answer.json().catch(() => ({}));
  if (!answer.ok) throw new Error(heard.message || "I didn't catch that.");
  const text = tidy(heard.text || "", language);
  return { text: /[\p{L}\p{N}]/u.test(text) ? text : "", way: heard.ms === undefined ? undefined : Math.max(0, Math.round(performance.now() - sent - heard.ms)) };
}
export const words = async (fetch, frames, language) => (await hear(fetch, frames, language)).text;

// What was said, as it would be written: without the ums. English only: "um" is a word in German and Portuguese.
export const tidy = (text, language) => {
  if (!/^en\b/i.test(language || "en")) return text;
  const out = text.replace(/(?:^|,?\s+)(?:u+m+|u+h+|e+r+m+)\b[,.…]*(?=\s|$)/gi, "").trim();
  return out ? out[0].toUpperCase() + out.slice(1) : "";
};

// Speaking instead of typing: what's said is written into the box, a phrase at each pause, to read over and
// send. It stops at a tap, or after a few seconds of quiet.
const ENOUGH_MS = 4000;       // quiet for this long: they're done
const NOTHING_MS = 10000;     // and this long when they never started
export class Dictation {
  constructor({ audio, fetch, language, wrote, level, ended }) {
    Object.assign(this, { audio, fetch, language, wrote, level, ended });
    this.ear = new Ear(); this.last = Date.now(); this.said = false; this.writing = Promise.resolve(); this.over = false; this.why = "";
    this.mic = new Mic({ audio, fetch, heard: (samples) => this._frame(samples), ended: () => this.stop() });
  }
  async start() {
    try { await this.mic.open(); this.last = Date.now(); }
    catch (error) { this.why = error.message; this.stop(); }
  }
  _frame(samples) {
    if (this.over) return;
    const what = this.ear.frame(samples);
    this.level(this.ear.level);
    if (what === "start" || this.ear.speaking) this.last = Date.now();
    else if (what && what.said) this._write(what.said);
    if (Date.now() - this.last > (this.said ? ENOUGH_MS : NOTHING_MS)) this.stop();
  }
  _write(frames) {
    this.said = true; this.last = Date.now();
    this.writing = this.writing.then(async () => {   // one after another, so the phrases stay in order
      try { const text = await words(this.fetch, frames, this.language); if (text) this.wrote(text); } catch (error) { this.why = error.message; }
    });
  }
  // Ends listening; resolves when the last words are in the box.
  stop() {
    if (!this.over) {
      this.over = true;
      if (this.ear.speaking && this.ear.voiced >= SHORTEST) this._write(this.ear.kept);
      this.mic.close();
      if (this.audio.state !== "closed") this.audio.close().catch(() => {});
      this.done = this.writing.then(() => this.ended(this.why));
    }
    return this.done;
  }
}

// A voice this phone or computer has for a language, on the device itself: one that sends the words away isn't used.
function ownVoice(language) {
  const all = window.speechSynthesis && window.SpeechSynthesisUtterance ? speechSynthesis.getVoices() : [];
  return language ? all.find((voice) => voice.localService && voice.lang.toLowerCase().split(/[-_]/)[0] === language) : undefined;
}

// `ask(text, progress)` sends one message and resolves to the reply, `halt()` stops the one being answered (its reply
// then says what was already done), and `fetch(path, options)` is signed in.
export class Call {
  constructor({ host, audio, ask, halt, fetch, language, ended }) {
    Object.assign(this, { host, audio, ask, halt, fetch, language, ended });
    this.ear = new Ear(); this.muted = false; this.over = false; this.turn = 0; this.heard = Date.now();
    this.node = document.createElement("div");
    this.node.attachShadow({ mode: "open" }).innerHTML = `<style>${STYLE}</style><div class="orb" aria-hidden="true"></div>
      <div class="state" role="status">Connecting…</div><div class="words"></div>
      <div class="buttons"><button class="mute" type="button" aria-pressed="false">Mute</button><button class="halt" type="button" hidden>Stop</button><button class="end" type="button">End call</button></div>`;
    this.node.setAttribute("role", "dialog"); this.node.setAttribute("aria-label", "Voice call with Console");
    this.$ = (query) => this.node.shadowRoot.querySelector(query);
    this.$(".end").addEventListener("click", () => this.end());
    this.$(".mute").addEventListener("click", () => this.mute());
    this.$(".halt").addEventListener("click", () => this.stop());
    host.appendChild(this.node); this.$(".end").focus();
  }

  async start() {
    try {
      this.mic = new Mic({ audio: this.audio, fetch: this.fetch, heard: (samples) => this._frame(samples), ended: () => this.end() });
      await this.mic.open();
      if (this.over) return;
      try { this.awake = await navigator.wakeLock.request("screen"); } catch (e) { /* the screen may sleep */ }
      if (this.over) { if (this.awake) this.awake.release(); return; }
      this.clock = setInterval(() => { if (this.state === "listening" && Date.now() - this.heard > HANG_UP_MS) this.end(); }, 2000);
      this._listen();
    } catch (error) {
      this._show("stopped", "I can't listen yet", error.message);
      this._quiet();
      this.$(".mute").hidden = true; this.$(".end").textContent = "Close";
    }
  }

  _show(state, title, words) {
    this.state = state;
    this.$(".state").textContent = title;
    if (words !== undefined) this.$(".words").textContent = words;
    this.$(".orb").className = `orb ${this.muted ? "muted" : state}`;
    if (state !== "listening") this.node.style.setProperty("--level", 0);
    this.$(".halt").hidden = state !== "thinking" && state !== "speaking";
  }

  _listen(words) { this.heard = Date.now(); this._show("listening", this.muted ? "Muted" : "Listening", words); }

  _frame(samples) {
    if (this.over || this.muted || this.state === "stopped") return;
    const what = this.ear.frame(samples, this.state !== "listening");
    if (this.state === "thinking") { if (what && what.said) this._overheard(what.said); return; }
    if (this.state === "listening") this.node.style.setProperty("--level", this.ear.level);
    if (what === "start") { this.heard = Date.now(); if (this.state === "speaking") { this.cut = true; this.turn += 1; this._hush(); this._listen(""); } }
    else if (what && what.maybe) {   // a pause: they may be done, so it's heard already while the call makes sure
      this.guess = this.state === "listening" ? hear(this.fetch, what.maybe, this.language) : null;
      if (this.guess) this.guess.catch(() => {});
    } else if (what && what.said) this._answer(what.said, what.still);
  }

  // Said while it works: "stop" stops it, and nothing else is for Console.
  async _overheard(frames) {
    if (!this.asking || frames.length > SHORT) return;
    const turn = this.turn;
    try { if (halts(await words(this.fetch, frames, this.language)) && turn === this.turn) this.stop(); } catch (error) { /* it goes on */ }
  }

  stop() {
    if (this.state === "speaking") { this.turn += 1; this._hush(); this._listen(); }
    else if (this.state === "thinking" && this.asking) this.halt();
    else if (this.state === "thinking") { this.turn += 1; this._listen(""); }   // nothing was asked yet
  }

  // `still`: the quiet frames at its end. The guess holds unless they went on after it was sent.
  async _answer(frames, still = 0) {
    const cut = this.cut, guess = still >= PAUSE ? this.guess : null; this.cut = false; this.guess = null;
    const turn = ++this.turn, mine = () => !this.over && turn === this.turn;
    this._show("thinking", "One moment");
    const took = { quiet_ms: still * 20 }, began = performance.now() - took.quiet_ms, lap = (from) => Math.round(performance.now() - from);
    try {
      const { text: heard, way } = await (guess ? guess.catch(() => hear(this.fetch, frames, this.language)) : hear(this.fetch, frames, this.language));
      if (!mine()) return;
      if (!heard || (cut && halts(heard))) { this._listen(); return; }   // "stop", over the reply: it has
      took.hear_ms = lap(began);   // from their last word
      if (way !== undefined) took.way_ms = way;
      const asked = performance.now();
      this._show("thinking", "One moment", heard);
      this.ear.reset(); this.asking = true;
      let reply;
      try { reply = await this.ask(heard, (step) => { if (mine()) this.$(".state").textContent = step; }); } finally { this.asking = false; }
      took.reply_ms = lap(asked);
      const speaking = performance.now();
      if (mine()) await this._speak(reply, mine, () => {
        took.say_ms = lap(speaking); took.total_ms = lap(began);   // what they waited: numbers only, for the house's own timings
        Promise.resolve(this.fetch("/api/console/voice/timing", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(took) })).catch(() => {});
      });
      if (mine()) this._listen();
    } catch (error) { if (mine()) this._listen(error.message || "That didn't work. Say it again."); }
  }

  async _speak(reply, mine, began = () => {}) {
    const parts = pieces(reply), load = async (text) => {
      const answer = await this.fetch("/api/console/voice/say", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
      if (!answer.ok) throw new Error(parts.join(" "));   // it can still be read
      if ((answer.headers.get("Content-Type") || "").includes("json")) {   // a language Console's voice doesn't speak
        const voice = ownVoice((await answer.json()).own_voice);
        if (!voice) throw new Error(parts.join(" "));
        return Object.assign(new SpeechSynthesisUtterance(text), { voice, lang: voice.lang });
      }
      return this.audio.decodeAudioData(await answer.arrayBuffer());
    };
    const fetched = (text) => { const sound = text && load(text); if (sound) sound.catch(() => {}); return sound; };
    let next = fetched(parts[0]);
    for (let i = 0; i < parts.length; i++) {
      const sound = await next;
      if (!mine()) return;
      next = fetched(parts[i + 1]);
      if (i === 0) { this.ear.reset(); this._show("speaking", "Speaking", parts.join(" ")); }
      if (sound instanceof AudioBuffer === false) {
        if (i === 0) began();
        await new Promise((resolve) => { sound.onend = sound.onerror = resolve; speechSynthesis.speak(sound); });
        if (!mine()) return;
        continue;
      }
      await new Promise((resolve) => {
        const source = this.playing = this.audio.createBufferSource();
        source.buffer = sound; source.connect(this.audio.destination); source.onended = resolve; source.start();
        if (i === 0) began();
      });
      if (!mine()) return;
    }
    this.playing = null; this.ear.reset();
  }

  _hush() { if (window.speechSynthesis) speechSynthesis.cancel(); if (this.playing) { try { this.playing.stop(); } catch (e) { /* it had ended */ } this.playing = null; } }

  mute() {
    this.muted = !this.muted; this.ear.reset(); this.heard = Date.now();
    if (this.mic) this.mic.on(!this.muted);
    const button = this.$(".mute"); button.textContent = this.muted ? "Unmute" : "Mute"; button.setAttribute("aria-pressed", String(this.muted));
    if (this.state === "listening") this._listen(); else this._show(this.state, this.$(".state").textContent);
  }

  _quiet() {
    this._hush(); clearInterval(this.clock);
    if (this.mic) this.mic.close();
    if (this.awake) this.awake.release().catch(() => {});
    if (this.audio.state !== "closed") this.audio.close().catch(() => {});
  }

  end() {
    if (this.over) return;
    this.over = true; this._quiet(); this.node.remove(); this.ended();
  }
}
