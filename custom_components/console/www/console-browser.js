// The bar at the side of the chat that shows Console at work in a web browser (browse.py): watch it, stop it, take it over
// (owner, 2026-12-29: "a side bar that the user can expand to see the work in the browser the agent is doing").
//
// It's there by itself from the moment Console opens a browser until that closes. Closed, it's one narrow strip that says
// where Console is, with Stop; open, it has the live picture, the steps so far, and Take over. Beside the chat where there's
// room, above the box to type in on a phone. How it was left (open or closed) is how it comes back next time.
//
// The live picture is Browser Use's own page in a frame, and whoever holds its address holds the browser. So it's asked
// from the box each time, given only to the person whose browser it is, and kept nowhere. While Console works, the frame
// is behind glass (`inert`): a click or a key does nothing until the box has said the agent stopped and it's theirs.
//
// Who has it: "working" (Console), "yours" (taken over) or "waiting" (Console asked the person for something, so it's
// theirs too). In between, while the box is told: "taking", "giving" and "stopping".
const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
const button = (cls, text, tap) => { const b = el("button", cls, text); b.type = "button"; b.addEventListener("click", tap); return b; };
const THEIRS = ["yours", "waiting"];
const SAYS = {
  working: "Console is using it.",
  taking: "Stopping Console…",
  yours: "It's yours. Console isn't looking.",
  giving: "Giving it back…",
  waiting: "It's yours. Answer in the chat when you're done.",
  stopping: "Stopping…",
};
const LEFT = "console-side-bar";   // whether this person last left it open, on this device
const MOST_STEPS = 30;   // of what it did, the newest

export const SCREEN_STYLE = `
  .web { display: flex; flex-direction: column; gap: 8px; flex: none; box-sizing: border-box; height: min(62vh, 640px); max-height: 74%; padding: 8px 16px; }
  .web.yours { height: min(66vh, 680px); max-height: 80%; } .web.waiting { height: min(48vh, 540px); max-height: 54%; }   /* room to work in; room for what is asked */
  .web.closed { height: auto; max-height: none; }
  .web p { margin: 0; flex: 1; min-width: 0; font-size: 13px; line-height: 18px; color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; }
  .web .line { display: flex; align-items: center; gap: 8px; }
  .web .dot { flex: none; width: 10px; height: 10px; border-radius: 50%; background: var(--primary-color); }
  .web:is(.working, .taking, .giving, .stopping) .dot { animation: web-works 1.4s ease-in-out infinite; }
  @keyframes web-works { 50% { opacity: .25; } }
  @media (prefers-reduced-motion: reduce) { .web .dot { animation: none !important; } }
  .web .glass { flex: 1; min-height: 0; border: 1px solid var(--divider-color); border-radius: 14px; overflow: hidden; background: #fff; }
  .web:is(.yours, .waiting) .glass { border-color: var(--primary-color); box-shadow: 0 0 0 1px var(--primary-color); }
  .web iframe { display: block; width: 100%; height: 100%; border: 0; } .web .glass[inert] iframe { pointer-events: none; }
  .web ol { flex: none; margin: 0; padding: 0; list-style: none; max-height: 66px; overflow-y: auto; font-size: 13px; line-height: 22px; color: var(--secondary-text-color); }
  .web li { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } .web li:last-child { color: var(--primary-text-color); font-weight: 600; } .web li.failed { text-decoration: line-through; }
  .web button { font: inherit; font-size: 14px; font-weight: 600; min-height: 44px; padding: 0 16px; border-radius: 22px; border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); cursor: pointer; }
  .web button.main { border: 0; background: var(--primary-color); color: var(--text-primary-color, #fff); } .web button[disabled] { opacity: .5; cursor: default; }
  .web input { flex: 1 1 160px; min-width: 0; min-height: 44px; box-sizing: border-box; font: inherit; font-size: 16px; padding: 0 16px; border-radius: 22px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  .web a { font-size: 13px; color: var(--primary-color); }
  .web.closed :is(.glass, ol, .foot, .more) { display: none; }
  @media (min-width: 1100px) {   /* beside the chat, where there's room */
    ha-card.with-web { padding-inline-end: 58%; } ha-card.with-web.web-closed { padding-inline-end: 112px; }
    ha-card > .web { position: absolute; top: 8px; bottom: 12px; inset-inline-end: 12px; width: calc(58% - 24px); max-width: none; height: auto; max-height: none; padding: 0; margin: 0; }
    ha-card > .web.closed { width: 88px; padding: 12px 6px; border: 1px solid var(--divider-color); border-radius: 18px; }
    ha-card > .web.closed .head { flex-direction: column; flex: 1; min-height: 0; } ha-card > .web.closed .head p { flex: 0 1 auto; text-align: center; overflow-wrap: anywhere; }
    ha-card > .web.closed button { padding: 0 10px; width: 100%; } ha-card > .web.closed .show { order: -1; }
  }
`;

export class Screen {
  // host: the card it's drawn in, above its box to type in. ws: asks the box. failed: says that something didn't work.
  constructor({ host, ws, failed }) { Object.assign(this, { host, ws, failed, id: null, state: "", steps: [] }); }

  // Whether it's still open at the box, and whose it is: null when it has closed.
  async look(id) {
    try { const view = await this.ws({ type: "console/browser/view", browser: id }); return view && view.open && new URL(view.live_url).protocol === "https:" ? view : null; } catch (e) { return null; }
  }

  // Console opened one, or goes on in it, or it changed hands. `open`: the person is needed there, so it opens by itself.
  async show(id, state, open = false) {
    if (this.id === id) { this.latest = state; this.set(state); if (open) this.fold(false, false); return true; }
    this.close();
    this.id = id; this.steps = []; this.latest = null;
    const view = await this.look(id);
    if (this.id !== id) return false;   // closed, or another one came, meanwhile
    if (!view) { this.id = null; return false; }
    this._draw();
    this._heard(view);
    this.set(this.latest || view.state);   // it may have changed hands while the box was asked
    this.fold(!open && !THEIRS.includes(this.state) && !this._left(), false);
    return true;
  }

  _draw() {
    this.node = el("div", "web"); this.node.setAttribute("role", "region"); this.node.setAttribute("aria-label", "What Console is doing in the web browser");
    this.where = el("p"); this.says = el("p"); this.says.setAttribute("role", "status");
    this.glass = el("div", "glass"); this.list = el("ol"); this.list.setAttribute("aria-label", "What it did"); this.foot = el("div", "line foot");
    this.head = el("div", "line head"); this.end = button("", "Stop", () => this.stop()); this.end.setAttribute("aria-label", "Stop Console and close the browser");
    this.toggle = button("show", "", () => this.fold(!this.folded));
    const dot = el("span", "dot"); dot.setAttribute("aria-hidden", "true");
    this.head.append(dot, this.where, this.end, this.toggle);
    this.node.append(this.head, this.glass, this.list, this.foot);
    this.host.querySelector("form:not(.rbox)").before(this.node);
    this.host.classList.add("with-web");
    this.clock = setInterval(() => this._again(), 10000);
    for (const step of this.steps) this._line(step);
  }

  _left() { try { return localStorage.getItem(LEFT) === "open"; } catch (e) { return false; } }

  // Put away to its strip, or opened. The live picture is loaded only while it can be seen.
  fold(folded, keep = true) {
    if (!this.node) return;
    this.folded = folded;
    if (keep) { try { localStorage.setItem(LEFT, folded ? "closed" : "open"); } catch (e) { /* private browsing: it starts closed */ } }
    this.node.classList.toggle("closed", folded); this.host.classList.toggle("web-closed", folded);
    this.toggle.textContent = folded ? "Watch" : "Hide"; this.toggle.setAttribute("aria-expanded", String(!folded));
    if (folded) { this.glass.replaceChildren(); this.shown = null; } else this._frame(THEIRS.includes(this.state));
    this._time();
  }

  // One thing Console did or is doing, as the chat hears it. `key`: the same thing for every event about it.
  step(key, event) {
    let step = this.steps.find((one) => one.key === key);
    if (!step) {
      if (!event.title) return;
      step = { key, title: event.title };
      this.steps.push(step);
      if (this.list) this._line(step);
      if (this.steps.length > MOST_STEPS) { const old = this.steps.shift(); if (old.row) old.row.remove(); }
    }
    if (event.state === "failed") { step.failed = true; if (step.row) step.row.classList.add("failed"); }
    if (this.node) this._time();
  }

  _line(step) { step.row = el("li", step.failed ? "failed" : "", step.title); this.list.append(step.row); this.list.scrollTop = this.list.scrollHeight; }

  _heard(view) { this.site = view.site; this.ends = Date.now() + view.seconds * 1000; this.url = view.live_url; }

  // Where it is by now, and for how long. Gone at the box: gone here.
  async _again() {
    const id = this.id, view = await this.look(id);
    if (this.id !== id) return;
    if (!view) { this.close(); return; }
    this._heard(view);
    if (["working", ...THEIRS].includes(this.state)) this.set(view.state);
    this._time();
  }

  _time() {
    const left = Math.max(1, Math.round((this.ends - Date.now()) / 60000)), last = this.steps[this.steps.length - 1];
    if (this.folded) this.where.textContent = THEIRS.includes(this.state) ? "The browser is yours" : last ? last.title : this.site || "Using a browser";
    else this.where.textContent = `${this.site || "The web browser"} · closes by itself in about ${left} min`;
  }

  _frame(theirs) {
    if (this.folded || !this.url) return;
    const url = new URL(this.url);
    if (theirs) url.searchParams.set("fit", "1");   // the page takes this size while it's theirs; while Console works, watching changes nothing for it
    if (this.shown === url.href) return;
    this.shown = url.href;
    const frame = document.createElement("iframe");
    frame.title = this.site ? `The web browser, on ${this.site}` : "The web browser";
    frame.allow = "autoplay; clipboard-read; clipboard-write"; frame.referrerPolicy = "no-referrer";
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
    frame.src = url.href;
    this.glass.replaceChildren(frame);
  }

  set(state) {
    if (!this.node || state === this.state) return;
    this.state = state;
    const theirs = THEIRS.includes(state);
    this.node.className = `web ${state}${this.folded ? " closed" : ""}`;
    this.glass.inert = !theirs;
    this._frame(theirs);
    this._time();
    this.end.disabled = state === "stopping";
    this.says.textContent = SAYS[state] || "";
    this.foot.replaceChildren(this.says);
    if (this.more) { this.more.remove(); this.more = null; }
    if (theirs) {   // on its own it answers to clicks, whoever is using it: only for when it's theirs
      const alone = el("a", "", "Open it on its own"); alone.target = "_blank"; alone.rel = "noopener noreferrer";
      const url = new URL(this.url); url.searchParams.set("fit", "1"); alone.href = url.href;
      this.foot.append(alone);
    }
    if (state === "yours") {
      const note = el("input"); note.placeholder = "A note for Console"; note.maxLength = 500; note.setAttribute("aria-label", note.placeholder);
      note.addEventListener("keydown", (event) => { event.stopPropagation(); if (event.key === "Enter" && !event.isComposing) this.drive(false, note.value); });
      const line = el("div", "line more"); line.append(note, button("main", "Give it back", () => this.drive(false, note.value)));
      this.foot.after(line); this.more = line;
    } else if (state !== "waiting") {
      const take = button("main", "Take over", () => this.drive(true)); take.disabled = state !== "working";
      this.foot.append(take);
    }
  }

  // Ask the box for it, or give it back. It's theirs, or Console's, once the box says so (`set`, from the chat's own events).
  async drive(mine, note = "") {
    const id = this.id, was = this.state;
    this.set(mine ? "taking" : "giving");
    try {
      const view = await this.ws({ type: "console/browser/drive", browser: id, mine, note: note.trim() });
      if (!view.open && this.id === id) this.close();
    } catch (e) { if (this.id === id) { this.set(was); this.failed("That didn't go through. Check the connection and try again."); } }
  }

  // End what Console is doing in it, whoever has it now. The chat's reply says what was already done.
  async stop() {
    const id = this.id, was = this.state;
    this.set("stopping");
    try { await this.ws({ type: "console/browser/stop", browser: id }); if (this.id === id && THEIRS.includes(was)) this.close(); }
    catch (e) { if (this.id === id) { this.set(was); this.failed("Stop didn't go through. Check the connection and try again."); } }
  }

  close() {
    if (!this.id) return;
    clearInterval(this.clock);
    if (this.node) this.node.remove();
    this.host.classList.remove("with-web", "web-closed");
    Object.assign(this, { id: null, state: "", shown: null, more: null, node: null, list: null, url: null, site: "", steps: [] });
  }
}
