// The web browser Console is using for this person (browse.py), shown in the chat: watch it work, take it over, give it back.
//
// The live picture is Browser Use's own page in a frame, and whoever holds its address holds the browser. So it's asked
// from the box each time, given only to the person whose browser it is, and kept nowhere. While Console works, the frame
// is behind glass (`inert`): a click or a key does nothing until the box has said the agent stopped and it's theirs.
//
// Who has it: "working" (Console), "yours" (taken over) or "waiting" (Console asked the person for something, so it's
// theirs too). In between, while the box is told: "taking" and "giving".
const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
const button = (cls, text, tap) => { const b = el("button", cls, text); b.type = "button"; b.addEventListener("click", tap); return b; };
const THEIRS = ["yours", "waiting"];
const SAYS = {
  working: "Console is using it.",
  taking: "Stopping Console…",
  yours: "It's yours. Console isn't looking.",
  giving: "Giving it back…",
  waiting: "It's yours. Answer in the chat when you're done.",
};

export const SCREEN_STYLE = `
  .web { display: flex; flex-direction: column; gap: 8px; flex: none; box-sizing: border-box; height: min(54vh, 560px); max-height: 66%; padding: 8px 16px; }
  .web.yours { height: min(64vh, 640px); max-height: 78%; } .web.waiting { height: min(44vh, 520px); max-height: 52%; }   /* room to work in; room for what is asked */
  .web p { margin: 0; flex: 1; min-width: 0; font-size: 13px; line-height: 18px; color: var(--secondary-text-color); }
  .web .line { display: flex; align-items: center; gap: 8px; }
  .web .glass { flex: 1; min-height: 0; border: 1px solid var(--divider-color); border-radius: 14px; overflow: hidden; background: #fff; }
  .web:is(.yours, .waiting) .glass { border-color: var(--primary-color); box-shadow: 0 0 0 1px var(--primary-color); }
  .web iframe { display: block; width: 100%; height: 100%; border: 0; } .web .glass[inert] iframe { pointer-events: none; }
  .web button, .watch { font: inherit; font-size: 14px; font-weight: 600; min-height: 44px; padding: 0 18px; border-radius: 22px; border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); cursor: pointer; }
  .web button.main { border: 0; background: var(--primary-color); color: var(--text-primary-color, #fff); } .web button[disabled] { opacity: .5; cursor: default; }
  .web input { flex: 1 1 160px; min-width: 0; min-height: 44px; box-sizing: border-box; font: inherit; font-size: 16px; padding: 0 16px; border-radius: 22px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  .web a { font-size: 13px; color: var(--primary-color); }
  .watch { display: inline-flex; align-items: center; gap: 8px; align-self: flex-start; margin-top: 8px; } .watch[hidden] { display: none; }
  .watch svg { width: 18px; height: 18px; fill: currentColor; }
  ha-card[data-view]:not([data-view=chat]) > .web { display: none; }
  @media (min-width: 1100px) {   /* beside the chat, where there's room */
    ha-card[data-view=chat].with-web { padding-inline-end: 58%; }
    ha-card[data-view=chat] > .web { position: absolute; top: 8px; bottom: 12px; inset-inline-end: 12px; width: calc(58% - 24px); max-width: none; height: auto; max-height: none; padding: 0; margin: 0; }
  }
`;
const ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm0 5v9h16V9z"/></svg>`;

export class Screen {
  // host: the card it's drawn in, above its box to type in. ws: asks the box. failed: says that something didn't work.
  constructor({ host, ws, failed }) { Object.assign(this, { host, ws, failed, id: null, state: "", buttons: new Set() }); }

  // The button in the chat that shows it, or puts it away.
  button(id) {
    const b = button("watch", "", () => { if (this.id === id) this.close(); else this.open(id); });
    b.innerHTML = `${ICON}<span></span>`;
    b.browser = id;
    this.buttons.add(b);
    this._label();
    return b;
  }

  _label() {
    for (const b of this.buttons) {
      const on = this.id === b.browser;
      b.querySelector("span").textContent = on ? "Hide the browser" : "Watch the browser";
      b.setAttribute("aria-expanded", String(on));
    }
  }

  forget(b) { this.buttons.delete(b); b.remove(); }

  // Whether it's still open at the box, and whose it is: null when it has closed.
  async look(id) {
    try { const view = await this.ws({ type: "console/browser/view", browser: id }); return view && view.open && new URL(view.live_url).protocol === "https:" ? view : null; } catch (e) { return null; }
  }

  async open(id) {
    const view = await this.look(id);
    if (!view) { if (this.id === id) this.close(); return false; }
    if (this.id !== id) {
      this.close();
      this.id = id;
      this.node = el("div", "web"); this.node.setAttribute("role", "region"); this.node.setAttribute("aria-label", "The web browser");
      this.where = el("p"); this.says = el("p"); this.says.setAttribute("role", "status");
      this.glass = el("div", "glass"); this.foot = el("div", "line");
      const top = el("div", "line"); top.append(this.where, button("", "Hide", () => this.close()));
      this.node.append(top, this.glass, this.foot);
      this.host.querySelector("form:not(.rbox)").before(this.node);
      this.host.classList.add("with-web");
      this.clock = setInterval(() => this._again(), 10000);
      this._label();
    }
    this.site = view.site; this.ends = Date.now() + view.seconds * 1000; this.url = view.live_url;
    this.set(view.state);
    return true;
  }

  // Where it is by now, and for how long. Gone at the box: gone here.
  async _again() {
    const id = this.id, view = await this.look(id);
    if (this.id !== id) return;
    if (!view) { this.close(); return; }
    this.site = view.site; this.ends = Date.now() + view.seconds * 1000;
    this._time();
  }

  _time() { const left = Math.max(1, Math.round((this.ends - Date.now()) / 60000)); this.where.textContent = `${this.site || "The web browser"} · closes by itself in about ${left} min`; }

  _frame(theirs) {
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
    if (!this.id || state === this.state) return;
    this.state = state;
    const theirs = THEIRS.includes(state);
    this.node.className = `web ${state}`;
    this.glass.inert = !theirs;
    this._frame(theirs);
    this._time();
    this.says.textContent = SAYS[state] || "";
    this.foot.replaceChildren(this.says);
    if (this.more) { this.more.remove(); this.more = null; }
    if (theirs) {   // on its own it answers to clicks, whoever is using it: only for when it's theirs
      const alone = el("a", "", "Open it on its own"); alone.href = this.shown; alone.target = "_blank"; alone.rel = "noopener noreferrer";
      this.foot.append(alone);
    }
    if (state === "yours") {
      const note = el("input"); note.placeholder = "A note for Console"; note.maxLength = 500; note.setAttribute("aria-label", note.placeholder);
      note.addEventListener("keydown", (event) => { event.stopPropagation(); if (event.key === "Enter" && !event.isComposing) this.drive(false, note.value); });
      const line = el("div", "line"); line.append(note, button("main", "Give it back", () => this.drive(false, note.value)));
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

  close() {
    if (!this.id) return;
    clearInterval(this.clock);
    this.node.remove();
    this.host.classList.remove("with-web");
    this.id = null; this.state = ""; this.shown = null; this.more = null;
    this._label();
  }
}
