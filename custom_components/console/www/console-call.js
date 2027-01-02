// A voice call with Console's agent, over the chat card (console-chat-card.js). It listens, sends each
// thing the person says as a message in one chat, and reads the reply aloud. The house turns speech into
// words and back (voice.py). The microphone is on only from the tap that starts a call until it ends.
//
// On Console's main screen there is nothing to start (owner, 2027-01-01: "the audio should be default listening"): the
// same call runs beside the chat (`ambient`), with no screen of its own, and listens until the person mutes it. Muted
// means the microphone is let go of, not just ignored. Every call glows at the edges of the screen (Edges): one colour
// for what it hears, another for what it says.
//
// How a request turned out is heard before there are words for it: a sound of its own for done, didn't work and
// needs something from you. They are files (sounds/, made by scripts/make_sounds.py), fetched when the call starts,
// and so is the word "Done": nothing is asked of a model for them. When the answer will take a while, Console says so
// first in a few words of its own ("Let me check."), so nobody is left in silence. Someone can go on talking while Console works:
// each thing said is a request of its own beside the others (overlap.py), and the replies are spoken one at a time.
// When the person has taught Console their voice (console-voice.js), the box checks whose voice it is before it
// listens to the words: other people and the television are left alone, and don't stop a reply or hold one back.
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
const WAIT_MS = 8000;         // a reply waits this long for somebody who is speaking
const SOUNDS = ["done", "failed", "asks"];
const DONE = "Done.";
const HANG_UP_MS = 60000;     // nobody has said anything for this long
const WHOSE = 50;             // enough voice to tell whose it is: 1 s
const HELP_AFTER = 2;         // this many in a row left alone, and the way round it is offered

// When someone starts and stops speaking, from the loudness of each frame. `over`: the reply is playing,
// so it takes more, and for longer, or the call would hear itself.
export class Ear {
  constructor(quiet = QUIET) { this.quiet = quiet; this.floor = 0.004; this.reset(); }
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
    if (this.still < this.quiet && this.kept.length < LONGEST) return null;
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

// The edges of the screen while there is sound: "in" is somebody speaking, "out" is Console. It follows how loud it is, and
// comes up at once but goes down slowly: a glow that breathes, never one that flickers (no more than three flashes a second
// is the limit for people who get seizures from them). Two colours that are also told apart by people who mix up red and
// green, and two shapes: a line for in, a wide glow for out. It lies over the page and takes no taps.
// "idle" is a slow, faint breath in the colour of in: nobody is talking, and it's listening (owner, 2027-01-01: "gentle
// pulse even during silence"). It's there only while somebody would be heard, and is gone in a puff when they wouldn't.
const FADES = 0.94;           // what is left of the glow after each 20 ms of quiet
export class Edges {
  constructor() {
    this.node = document.createElement("div"); this.node.setAttribute("aria-hidden", "true"); this.node.className = "console-edges";
    this.node.attachShadow({ mode: "open" }).innerHTML = `<style>
      :host { position: fixed; inset: 0; z-index: 2147483000; pointer-events: none; }
      div { position: absolute; inset: 0; opacity: 0; transition: opacity .2s linear; }
      .idle::after { content: ""; position: absolute; inset: 0; opacity: .3; box-shadow: inset 0 0 34px 5px #e78a45; animation: breathe 4s ease-in-out infinite; }
      @keyframes breathe { 0%, 100% { opacity: .2; } 50% { opacity: .5; } }
      @media (prefers-reduced-motion: reduce) { .idle::after { animation: none; opacity: .45; } }
      .in { box-shadow: inset 0 0 0 4px #e78a45, inset 0 0 26px 4px #e78a4599; } .out { box-shadow: inset 0 0 48px 8px #4f86f7cc; }</style>
      <div class="idle"></div><div class="in"></div><div class="out"></div>`;
    this.sides = { idle: this.node.shadowRoot.querySelector(".idle"), in: this.node.shadowRoot.querySelector(".in"), out: this.node.shadowRoot.querySelector(".out") };
    this.calm = matchMedia("(prefers-reduced-motion: reduce)"); this.kind = ""; this.level = 0;
    document.body.appendChild(this.node);
  }
  show(kind, level = 0) {
    const was = this.kind;
    if (!kind && !was) return;
    if (kind !== was) { if (was) this.sides[was].style.opacity = 0; this.kind = kind; this.level = 0; this.shown = -1; this.at = performance.now(); }
    if (!kind) return;
    const now = performance.now();
    this.level = Math.max(Math.min(1, level), this.level * FADES ** ((now - this.at) / 20)); this.at = now;
    const glow = kind === "idle" ? 1 : this.calm.matches ? 0.7 : 0.4 + 0.6 * this.level;
    if (Math.abs(glow - this.shown) > 0.02) { this.shown = glow; this.sides[kind].style.opacity = glow.toFixed(2); }
  }
  // Gone at once, outwards, like a breath on glass.
  poof() {
    const side = this.sides[this.kind];
    if (!side) return;
    this.show("");
    if (this.calm.matches) return;
    side.animate([{ opacity: 1, transform: "scale(1)", filter: "blur(0)" }, { opacity: 1, transform: "scale(.985)", filter: "blur(0)", offset: 0.25 }, { opacity: 0, transform: "scale(1.08)", filter: "blur(16px)" }], { duration: 420, easing: "ease-out" });
  }
  remove() { this.node.remove(); }
}

export const STYLE = `
  :host([ambient]) { display: none !important; }
  :host { position: absolute; inset: 0; z-index: 5; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px; padding: 20px; box-sizing: border-box;
          background: var(--card-background-color, #fff); color: var(--primary-text-color); text-align: center; }
  .orb { width: 112px; height: 112px; border-radius: 50%; background: var(--primary-color); transform: scale(calc(1 + var(--level, 0) * .35)); transition: transform .08s linear, opacity .3s; }
  .orb.thinking { animation: wait 1.2s ease-in-out infinite; } .orb.muted { opacity: .3; }
  @keyframes wait { 0%, 100% { opacity: .45; } 50% { opacity: 1; } }
  @media (prefers-reduced-motion: reduce) { .orb { transform: none; } .orb.thinking { animation: none; opacity: .6; } }
  .state { font-size: 18px; font-weight: 600; } .words { font-size: 15px; line-height: 21px; max-width: 34em; min-height: 42px; max-height: 35%; overflow-y: auto; color: var(--secondary-text-color); }
  .jobs { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; max-width: 34em; } .jobs[hidden] { display: none; }
  .jobs button { height: 44px; padding: 0 16px; font-size: 14px; max-width: 16em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .buttons { display: flex; gap: 12px; }
  button { font: inherit; font-weight: 600; height: 48px; padding: 0 22px; border-radius: 24px; border: 0; cursor: pointer; background: var(--secondary-background-color); color: var(--primary-text-color); }
  button.small { height: 40px; padding: 0 16px; background: none; font-size: 14px; color: var(--secondary-text-color); text-decoration: underline; text-underline-offset: 3px; }
  button.end { background: var(--error-color, #db4437); color: #fff; } [hidden] { display: none; }
  button:focus-visible { outline: 3px solid var(--primary-color); outline-offset: 2px; }
`;

// The microphone, from the tap that opens it until `close`: each 20 ms goes to `heard`. A call, speaking into
// the box and teaching it your voice (console-voice.js) all listen through it. Its refusals are sentences for the person.
export class Mic {
  constructor({ audio, fetch, heard, ended, asks = true }) { Object.assign(this, { audio, fetch, heard, ended, asks }); this.closed = false; }
  async open() {
    if (this.asks) {   // whether the house can turn speech into words now
      const may = await this.fetch("/api/console/voice/hear"), got = await may.json().catch(() => ({}));
      if (!may.ok) throw new Error(got.message || "I can't listen right now.");
      this.known = Boolean(got.known);   // this person's voice is saved: only they are listened to
    }
    if (this.closed) return;
    if (!navigator.mediaDevices || !window.AudioWorkletNode) throw new Error("This page can't use the microphone. Open the house at its https address.");
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
    catch (error) { throw error.name === "NotAllowedError" || error.name === "NotFoundError" ? Object.assign(new Error("I need the microphone. Allow it for this site or app, then try again."), { refused: true }) : error; }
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

// One recording to the house, and what it answered. Throws a sentence for the person.
export async function sent(fetch, path, frames) {
  const answer = await fetch(`/api/console/voice/${path}`, { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wav(frames) });
  const got = await answer.json().catch(() => ({}));
  if (!answer.ok) throw new Error(got.message || "I didn't catch that.");
  return got;
}

// One recording, as words, and how long it was on its way to the box and back. `who` is there when it wasn't the
// person whose account this is (voices.py): "other", or "unsure" when there was too little to tell by. Then there are
// no words: the house didn't listen to them.
async function hear(fetch, frames, language, anyone = false) {
  const began = performance.now();
  const heard = await sent(fetch, anyone ? "hear?anyone=1" : "hear", frames);
  const text = tidy(heard.text || "", language);
  return { text: /[\p{L}\p{N}]/u.test(text) ? text : "", who: heard.who, way: heard.ms === undefined ? undefined : Math.max(0, Math.round(performance.now() - began - heard.ms)) };
}
// What the words come out as when there weren't any: a door, a cough or music, to the model that turns speech into words.
// A microphone that is always on hears plenty of them, and none needs an answer.
const NOTHING_SAID = /^(?:you|bye|thank you|thanks|thank you (?:so|very) much|thanks for watching|thank you for watching)[\s.!]*$/i;
const LEFT = { other: "That didn't sound like you, so I left it.", unsure: "I couldn't tell if that was you. Say a bit more." };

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
      try {
        const { text, who } = await hear(this.fetch, frames, this.language);
        if (text) this.wrote(text);
        this.why = who ? LEFT[who] : "";
      } catch (error) { this.why = error.message; }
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

// `ask(text, { progress, first, outcome })` sends one message and resolves to the reply, telling meanwhile what is being
// done, what to say `first` when the reply will take a while, and how it turned out ("done", "failed", "asks"), and putting a `halt` there that stops that one alone; `halt()` stops what is being answered (the reply then says what was already
// done), and `fetch(path, options)` is signed in. `ambient`: with no screen of its own, never hanging up, and opened and
// closed by `listen`; `changed()` is told when what it's doing changes, and `trouble(text)` what went wrong ("": nothing).
export class Call {
  constructor({ host, audio, ask, halt, fetch, language, ended, learn, ambient = false, changed = () => {}, trouble = () => {} }) {
    Object.assign(this, { host, audio, ask, halt, fetch, language, ended, learn, ambient, changed, trouble });
    this.edges = new Edges();
    this.anyone = false; this.left = 0; this.doubt = null;
    this.ear = new Ear(); this.muted = false; this.over = false; this.heard = Date.now();
    this.jobs = new Set(); this.line = Promise.resolve(); this.sounds = {}; this.quietUntil = 0;
    this.node = document.createElement("div");
    this.node.attachShadow({ mode: "open" }).innerHTML = `<style>${STYLE}</style><div class="orb" aria-hidden="true"></div>
      <div class="state" role="status">Connecting…</div><div class="words"></div><div class="jobs" hidden></div>
      <button class="all small" type="button" hidden>Hear everyone on this call</button>
      <button class="me small" type="button" hidden>Only listen to me</button>
      <div class="buttons"><button class="mute" type="button" aria-pressed="false">Mute</button><button class="halt" type="button" hidden>Stop</button><button class="end" type="button">End call</button></div>`;
    if (ambient) this.node.setAttribute("ambient", "");
    else { this.node.setAttribute("role", "dialog"); this.node.setAttribute("aria-label", "Voice call with Console"); }
    this.$ = (query) => this.node.shadowRoot.querySelector(query);
    this.$(".end").addEventListener("click", () => this.end());
    this.$(".mute").addEventListener("click", () => this.mute());
    this.$(".halt").addEventListener("click", () => this.stop());
    this.$(".me").addEventListener("click", () => { this.end(); this.learn(); });
    this.$(".all").addEventListener("click", () => { this.anyone = true; this.$(".all").hidden = true; this.$(".end").focus(); this.heard = Date.now(); this._draw("I'll listen to everyone until this call ends."); });
    host.appendChild(this.node);
    if (ambient) { this.muted = true; this.state = "listening"; this._ready(); } else this.$(".end").focus();
  }

  // Whether it can hear somebody now: a browser may hold the sound back until the page has been touched.
  get live() { return Boolean(this.mic && this.mic.stream && !this.muted && !this.over && this.audio.state === "running"); }

  // An ambient call opens the microphone, or lets go of it. What is being said or answered goes on either way.
  async listen(yes) {
    if (this.over || yes === Boolean(this.mic)) return;
    this.muted = !yes; this.ear.reset(); this.cut = false; this.doubt = null; this.guess = null; this._loud(1);
    if (!yes) { this.mic.close(); this.mic = null; this.rest(); this.changed(); return; }
    const mic = this.mic = new Mic({ audio: this.audio, fetch: this.fetch, heard: (samples) => this._frame(samples), ended: () => { if (this.mic === mic) this.listen(false); } });
    try { await mic.open(); } catch (error) { mic.close(); if (this.mic !== mic) return; this.mic = null; this.muted = true; throw error; }
    this.rest(); this.changed();
  }

  // The edges when there's no sound: breathing while somebody would be heard, and nothing otherwise.
  rest() {
    if (this.over || this._sounding()) return;
    if (this.live) this.edges.show("idle"); else this.edges.poof();
  }

  async start() {
    try {
      this.mic = new Mic({ audio: this.audio, fetch: this.fetch, heard: (samples) => this._frame(samples), ended: () => this.end() });
      await this.mic.open();
      if (this.over) return;
      try { this.awake = await navigator.wakeLock.request("screen"); } catch (e) { /* the screen may sleep */ }
      if (this.over) { if (this.awake) this.awake.release(); return; }
      this.$(".me").hidden = this.mic.known || !this.learn;   // somewhere to teach it your voice, right where you'd want it
      this.clock = setInterval(() => { if (this.state === "listening" && Date.now() - this.heard > HANG_UP_MS * (this.ear.speaking ? 1.5 : 1)) this.end(); }, 2000);
      this._ready();
      this._draw("");
    } catch (error) {
      this._show("stopped", "I can't listen yet", error.message);
      this._quiet();
      this.$(".mute").hidden = this.$(".me").hidden = true; this.$(".end").textContent = "Close";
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

  // What the call is doing, from what is going on: speaking, else working on something, else listening.
  _draw(words) {
    if (this.over || this.state === "stopped") return;
    this._several();
    if (this.saying) this._show("speaking", "Speaking", words);
    else if (this.jobs.size) this._show("thinking", this.step || "One moment", words);
    else { this.heard = Date.now(); this.step = ""; this._show("listening", this.muted ? "Muted" : "Listening", words); }
    this.changed();
  }

  // Several at once: each can be stopped alone, by its words.
  _several() {
    const asking = [...this.jobs].filter((job) => job.asking), row = this.$(".jobs");
    row.hidden = asking.length < 2;
    row.replaceChildren(...(row.hidden ? [] : asking).map((job) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = `✕ ${job.words}`; b.setAttribute("aria-label", `Stop: ${job.words}`);
      b.addEventListener("click", () => { b.disabled = true; if (job.on.halt) job.on.halt(); });
      return b;
    }));
  }

  // The sounds, and the word "Done" as Console says it, before they're needed. Without them the words still come.
  _ready() {
    const keep = (name, sound) => sound.then((buffer) => { this.sounds[name] = buffer; }).catch(() => {});
    for (const name of SOUNDS) keep(name, window.fetch(new URL(`./sounds/${name}.wav`, import.meta.url)).then((answer) => answer.arrayBuffer()).then((bytes) => this.audio.decodeAudioData(bytes)));
    if (/^en\b/i.test(this.language || "en")) keep(DONE, this._load(DONE).then((sound) => { if (!(sound instanceof AudioBuffer)) throw new Error("no sound"); return sound; }));
  }

  _chime(name) {
    const sound = this.sounds[name];
    if (!sound || this.over) return;
    const source = this.audio.createBufferSource();
    source.buffer = sound; source.connect(this._out()); source.start();
    this.quietUntil = performance.now() + sound.duration * 1000 + 100;   // so it isn't taken for somebody speaking
    this._glow();
  }

  // Everything Console says goes through here, so how loud it is can be seen.
  _out() {
    if (!this.meter) { this.meter = this.audio.createAnalyser(); this.meter.fftSize = 512; this.meter.connect(this.audio.destination); }
    return this.meter;
  }

  _sounding() { return !this.over && (Boolean(this.saying) || performance.now() < this.quietUntil); }

  // The edges while Console is heard. A phone's own voice can't be measured: then they stay lit.
  _glow() {
    if (this.glowing) return;
    this.glowing = true;
    const wave = new Float32Array(512);
    const look = () => {
      if (!this._sounding()) { this.glowing = false; this.rest(); return; }
      let sum = 0;
      if (this.meter) { this.meter.getFloatTimeDomainData(wave); for (const s of wave) sum += s * s; }
      this.edges.show("out", window.speechSynthesis && speechSynthesis.speaking ? 0.5 : Math.sqrt(sum / wave.length) * 5);
      requestAnimationFrame(look);
    };
    look();
  }

  _frame(samples) {
    if (this.over || this.muted || this.state === "stopped") return;
    const what = this.ear.frame(samples, Boolean(this.saying) || performance.now() < this.quietUntil);
    if (this.state === "listening") this.node.style.setProperty("--level", this.ear.level);
    if (!this._sounding()) this.edges.show(this.ear.speaking ? "in" : "idle", this.ear.level);
    if (this.doubt || (this.saying && !this.saying.silent && this._picky())) { this._over(what); return; }
    if (what === "start") {
      if (!this._picky()) this.heard = Date.now();   // the television doesn't keep a call open
      if (this.saying) { this.cut = true; this.saying.silent = true; this._hush(); }   // they speak over it
    } else if (what === "nothing") this.cut = false;
    else if (what && what.maybe) {   // a pause: they may be done, so it's heard already while the call makes sure
      this.guess = hear(this.fetch, what.maybe, this.language, this.anyone);
      this.guess.catch(() => {});
    } else if (what && what.said) this._answer(what.said, what.still);
  }

  // Whether only this person is listened to: they taught Console their voice, and haven't let everyone in on this call.
  _picky() { return Boolean(this.mic && this.mic.known) && !this.anyone; }
  _isMe(frames) { return sent(this.fetch, "whose", frames).then(({ who }) => who === "you" || who === "anyone", () => false); }

  // Someone spoke over the reply, and it may not be the person. The reply gets quieter while the house tells whose
  // voice it is, then stops for them, or carries on for anybody else.
  _over(what) {
    if (what === "start") { this.doubt = { next: WHOSE }; this.guess = null; this._loud(0.25); return; }
    const doubt = this.doubt;
    if (!doubt) return;
    if (what === "nothing") { this.doubt = null; this._loud(1); return; }
    if (what && what.said) doubt.said = what;
    if (doubt.asking || !(doubt.said || this.ear.voiced >= doubt.next)) return;
    const whole = doubt.said;
    doubt.asking = true;
    this._isMe(whole ? whole.said : this.ear.kept.slice(-150)).then((me) => {
      if (this.over || this.doubt !== doubt) return;
      this._loud(1); doubt.asking = false;
      if (!me && !whole) { doubt.next = this.ear.voiced + WHOSE; return; }   // still talking: the person may join in
      this.doubt = null;
      if (!me) return;
      this.heard = Date.now(); this.cut = true;
      if (this.saying) { this.saying.silent = true; this._hush(); }
      if (doubt.said) this._answer(doubt.said.said, doubt.said.still);
    });
  }

  _loud(to) { if (this.volume) this.volume.gain.setTargetAtTime(to, this.audio.currentTime, 0.05); }

  // Everything: what is being said, what is waiting to be said, and what is still being answered.
  stop() {
    const asking = [...this.jobs].some((job) => job.asking);
    for (const job of this.jobs) if (!job.asking) job.silent = true;
    if (this.saying) { this.saying.silent = true; this._hush(); }
    if (asking) this.halt();
    this._draw();
  }

  // One thing somebody said, from its sound to the end of the reply. Several can be under way.
  // `still`: the quiet frames at its end. The guess holds unless they went on after it was sent.
  async _answer(frames, still = 0) {
    const cut = this.cut, guess = still >= PAUSE ? this.guess : null; this.cut = false; this.guess = null;
    const busy = Boolean(cut) || [...this.jobs].some((job) => job.asking), job = {};
    this.jobs.add(job); this._draw();
    const took = { quiet_ms: still * 20 }, began = performance.now() - took.quiet_ms, lap = (from) => Math.round(performance.now() - from);
    const before = this.heard;
    let trouble, left;
    const outcome = (how) => {
      if (this.over || job.silent || job.how === how) return;
      job.how = how;
      const ring = () => {
        if (this.over || job.silent || job.how !== how) return;
        this._chime(how);
        if (took.sound_ms === undefined && this.sounds[how]) took.sound_ms = lap(began);
      };
      if (this.first) this.first.then(ring); else ring();   // Console's own few words end before the sound
    };
    try {
      const listen = () => hear(this.fetch, frames, this.language, this.anyone);
      let got = await (guess ? guess.catch(listen) : listen());
      if (guess && got.who === "unsure") got = await listen();   // the whole of it may be enough to tell by
      const { text: heard, way, who } = got;
      if (this.over || job.silent) return;
      if (who) { left = LEFT[who]; this.left += 1; this.$(".all").hidden = this.left < HELP_AFTER; return; }
      if (!heard || (this.ambient && NOTHING_SAID.test(heard))) return;
      this.trouble("");
      this.left = 0; this.$(".all").hidden = true;
      if (busy && halts(heard)) { this.jobs.delete(job); this.stop(); return; }
      took.hear_ms = lap(began);   // from their last word
      if (way !== undefined) took.way_ms = way;
      const asked = performance.now();
      job.asking = true; job.words = heard;
      job.on = { outcome, first: (words) => { this._first(job, words, () => { took.first_words_ms = lap(began); }).catch(() => {}); }, progress: (step) => { this.step = step; if (!this.over && this.state === "thinking") this.$(".state").textContent = step; } };
      this._draw(heard);
      let reply;
      try { reply = await this.ask(heard, job.on); } finally { job.asking = false; if (!this.over) this._several(); }
      took.reply_ms = lap(asked);
      const speaking = performance.now(), before = this.line;
      await (this.line = before.then(() => this._speak(job, reply, () => {
        took.say_ms = lap(speaking); took.total_ms = lap(began);   // what they waited: numbers only, for the house's own timings
        Promise.resolve(this.fetch("/api/console/voice/timing", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(took) })).catch(() => {});
      })).catch((error) => { trouble = error; }));
    } catch (error) { trouble = error; outcome("failed"); } finally {
      this.jobs.delete(job);
      if (trouble && !job.silent && !this.over) this.trouble(trouble.message || "That didn't work. Say it again.");
      const quiet = left && !this.jobs.size && !this.saying;   // while something is going on, what's on the screen is about that
      this._draw(trouble && !job.silent ? trouble.message || "That didn't work. Say it again." : quiet ? left : undefined);
      if (left) this.heard = before;
    }
  }

  async _load(text) {
    const answer = await this.fetch("/api/console/voice/say", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    if (!answer.ok) throw new Error("no sound");
    if ((answer.headers.get("Content-Type") || "").includes("json")) {   // a language Console's voice doesn't speak
      const voice = ownVoice((await answer.json()).own_voice);
      if (!voice) throw new Error("no voice");
      return Object.assign(new SpeechSynthesisUtterance(text), { voice, lang: voice.lang });
    }
    return this.audio.decodeAudioData(await answer.arrayBuffer());
  }

  _play(sound) {
    return new Promise((resolve) => {
      this._glow();
      if (!(sound instanceof AudioBuffer)) { sound.onend = sound.onerror = resolve; speechSynthesis.speak(sound); return; }
      const source = this.playing = this.audio.createBufferSource();
      if (!this.volume) { this.volume = this.audio.createGain(); this.volume.connect(this._out()); }
      source.buffer = sound; source.connect(this.volume); source.onended = resolve; source.start();
    });
  }

  // Console's first words on something that will take a while. They are for the wait and nothing else: once there is an
  // answer or it's known how it went, or while somebody is talking, they aren't said.
  async _first(job, words, began) {
    const wanted = () => !this.over && !job.silent && job.asking && !job.how && !this.ear.speaking;
    if (!wanted()) return;
    if (!this.saying) this._draw(words);
    const sound = await this._load(words);
    const say = async () => {
      if (!wanted()) return;
      const first = this.saying = {};   // of its own: talking over it ends these words, not what was asked
      this.ear.reset(); this._draw(words); began();
      try { await (this.first = this._play(sound)); if (!first.silent) this.ear.reset(); } finally {
        this.first = null;
        if (this.saying === first) { this.saying = null; this.playing = null; }
        this._draw();
      }
    };
    await (this.line = this.line.then(say).catch(() => {}));
  }

  // Say a reply. One that is only "it's done" is the word, which is here already; what was done is on the screen.
  async _speak(job, reply, began = () => {}) {
    const mine = () => !this.over && !job.silent, short = job.how === "done";
    const parts = short ? [DONE] : pieces(reply), words = short ? reply : parts.join(" ");
    const fetched = (text) => { const sound = text && this._load(text); if (sound) sound.catch(() => {}); return sound; };
    let next = short ? this.sounds[DONE] : fetched(parts[0]);
    const pause = (ms = 50) => new Promise((go) => setTimeout(go, ms));
    if (short && !next) { began(); this._draw(words); return; }   // the sound has said it
    try {
      for (let i = 0; i < parts.length; i++) {
        let sound;
        try { sound = await next; } catch (error) { throw new Error(words); }   // it can still be read
        next = fetched(parts[i + 1]);
        if (i === 0) {
          for (const until = performance.now() + WAIT_MS; mine() && this.ear.speaking && performance.now() < until;) {
            if (!this._picky() || this.ear.voiced < WHOSE) { await pause(); continue; }
            if (!(await this._isMe(this.ear.kept.slice(-150)))) break;   // somebody else is speaking: no need to wait for them
            await pause(500);
          }
          while (mine() && performance.now() < this.quietUntil - 100) await pause();   // the sound first, then the words
        }
        if (!mine()) return;
        if (i === 0) { this.saying = job; if (!this.ear.speaking) this.ear.reset(); else if (this._picky()) this.doubt = { next: this.ear.voiced + WHOSE }; this._draw(words); }
        const played = this._play(sound);
        if (i === 0) began();
        await played;
        if (!mine()) return;
      }
      this.ear.reset();
    } finally { if (this.saying === job) { this.saying = null; this.playing = null; } }
  }

  _hush() { if (window.speechSynthesis) speechSynthesis.cancel(); if (this.playing) { try { this.playing.stop(); } catch (e) { /* it had ended */ } this.playing = null; } }

  mute() {
    this.muted = !this.muted; this.ear.reset(); this.heard = Date.now();
    if (this.mic) this.mic.on(!this.muted);
    this.cut = false; this.doubt = null; this._loud(1); this.rest();
    const button = this.$(".mute"); button.textContent = this.muted ? "Unmute" : "Mute"; button.setAttribute("aria-pressed", String(this.muted));
    this._draw();
  }

  _quiet() {
    this._hush(); clearInterval(this.clock);
    if (this.mic) this.mic.close();
    if (this.awake) this.awake.release().catch(() => {});
    if (this.audio.state !== "closed") this.audio.close().catch(() => {});
  }

  end() {
    if (this.over) return;
    this.over = true; this._quiet(); this.edges.remove(); this.node.remove(); this.ended();
  }
}
