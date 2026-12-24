// Teaching Console your voice (voices.py): a few lines read aloud, once, in the app you're signed in to. The box keeps
// numbers for what the voice is like, never the sound. It looks and listens like a call, because it is one side of one.
import { Ear, Mic, sent, STYLE } from "./console-call.js";

const DONE_AFTER = 60;        // 1.2 s of quiet ends a line: people breathe at a comma

export class Lesson {
  constructor({ host, fetch, ended }) {
    Object.assign(this, { host, fetch, ended }); this.over = false; this.line = 0; this.first = true; this.tries = 0;
    this.node = document.createElement("div");
    this.node.attachShadow({ mode: "open" }).innerHTML = `<style>${STYLE}
      :host { position: fixed; z-index: 10; }
      .orb { width: 84px; height: 84px; } .read { font-size: 24px; line-height: 34px; max-width: 22em; text-wrap: balance; } .words { min-height: 0; max-height: none; }
      button.go { background: var(--primary-color); color: var(--text-primary-color, #fff); }</style>
      <div class="orb muted" aria-hidden="true"></div><div class="state" role="status">Teach Console your voice</div>
      <div class="read" hidden></div>
      <div class="words">Read a few short lines aloud, the way you'd normally talk. After that, talking to Console on your account only works for you: other people, and the television, are left alone.
        <br><br>What your voice is like stays on this box as numbers. The recording doesn't, and neither goes anywhere else.</div>
      <div class="buttons"><button class="end" type="button" style="background:var(--secondary-background-color);color:inherit">Not now</button><button class="go" type="button">Start</button></div>`;
    this.node.setAttribute("role", "dialog"); this.node.setAttribute("aria-label", "Teach Console your voice");
    this.$ = (query) => this.node.shadowRoot.querySelector(query);
    this.$(".end").addEventListener("click", () => this.end());
    this.$(".go").addEventListener("click", () => this._start());
    this.node.addEventListener("keydown", (event) => { if (event.key === "Escape") this.end(); });
    host.appendChild(this.node); this.$(".go").focus();
  }

  async _start() {
    const Audio = window.AudioContext || window.webkitAudioContext;
    this.audio = new Audio();   // made in the tap itself, or a phone won't listen
    this.audio.resume().catch(() => {});
    this.$(".go").hidden = true; this.$(".end").textContent = "Stop"; this.$(".end").focus();
    this._say("Connecting…", "");
    try {
      const mine = await (await this.fetch("/api/console/voice/mine")).json();
      if (!mine.available) throw new Error("This Home Assistant can't compare voices: a part it needs isn't installed.");
      this.lines = mine.lines;
      this.mic = new Mic({ audio: this.audio, fetch: this.fetch, asks: false, heard: (samples) => this._frame(samples), ended: () => this.end() });
      await this.mic.open();
      if (!this.over) this._next();
    } catch (error) { if (!this.over) this._stopped(error.message); }
  }

  _say(state, words) { this.$(".state").textContent = state; this.$(".words").textContent = words; }

  _next(words = "") {
    this.ear = new Ear(DONE_AFTER); this.waiting = false;
    this.$(".orb").className = "orb"; this.$(".read").hidden = false; this.$(".read").textContent = `“${this.lines[this.line]}”`;
    this._say(`Read this aloud · ${this.line + 1} of ${this.lines.length}`, words);
  }

  _frame(samples) {
    if (this.over || !this.ear || this.waiting) return;
    const what = this.ear.frame(samples);
    this.node.style.setProperty("--level", this.ear.level);
    if (what && what.said) this._learn(what.said);
  }

  async _learn(frames) {
    this.waiting = true; this.$(".orb").className = "orb thinking"; this.node.style.setProperty("--level", 0);
    try {
      const got = await sent(this.fetch, this.first ? "mine?first=1" : "mine", frames);
      if (this.over) return;
      if (got.again) { this._next(got.again); return; }
      this.first = false; this.line = got.line;
      if (!got.saved) { this._next(); return; }
      this.saved = true; this._quiet();
      this.$(".read").hidden = true; this.$(".orb").className = "orb";
      this._say("Got it", "Console knows your voice. When you talk to it on your account, it listens to you and leaves everyone else alone.");
      this.$(".end").textContent = "Done";
    } catch (error) { if (!this.over) this._stopped(error.message); }
  }

  _stopped(why) { this._quiet(); this.$(".read").hidden = true; this.$(".orb").className = "orb muted"; this._say("That didn't work", why); this.$(".end").textContent = "Close"; }

  _quiet() { if (this.mic) this.mic.close(); if (this.audio && this.audio.state !== "closed") this.audio.close().catch(() => {}); }

  end() { if (this.over) return; this.over = true; this._quiet(); this.node.remove(); this.ended(Boolean(this.saved)); }
}
