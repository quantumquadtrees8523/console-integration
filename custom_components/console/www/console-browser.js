// The bar at the side of the chat that shows Console at work in a web browser (browse.py) or on the house's own phone
// (phone.py): watch it, stop it, take it over (owner, 2026-12-29: "a side bar that the user can expand to see the work in
// the browser the agent is doing"; 2026-12-31: "this android use should be shown in chat"; 2027-01-01: "the panels are not
// showing. let's spend some time making this both functional and pretty").
//
// It opens by itself the moment Console starts, unless this person put it away last time, on this device. A short job is
// over in seconds, so it stays afterwards with the last picture and what was done, until it's closed or the next message.
// Beside the chat where there's room, above the box to type in on a phone.
//
// While Console works it shows pictures, asked of the box one after another over web requests and never the websocket. On
// the phone each tap, swipe and word goes back the same way, because a word may be a password. A web browser the person
// takes over is Browser Use's own page in a frame, and whoever holds its address holds the browser: it's asked from the
// box each time, given only to the person whose browser it is, and framed only while it's theirs (or, behind glass, when
// the box has no pictures of it). Pictures live in this page's memory and go when the bar closes.
//
// Its class names all begin with "w-": it's drawn inside the chat card, whose own rules once hid its picture.
//
// Who has it: "working" (Console), "yours" (taken over) or "waiting" (Console asked the person for something, so it's
// theirs too). In between, while the box is told: "taking", "giving" and "stopping". After it has closed: "done".
const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
const button = (cls, text, tap) => { const b = el("button", cls, text); b.type = "button"; b.addEventListener("click", tap); return b; };
const THEIRS = ["yours", "waiting"];
const SAYS = {
  working: "Console is using it",
  taking: "Stopping Console…",
  yours: "It's yours. Console isn't looking",
  giving: "Giving it back…",
  waiting: "It's yours. Answer in the chat when you're done",
  stopping: "Stopping…",
  done: "Finished",
};
const LOOK_MS = { working: 900, yours: 600 };   // between one picture and the next
const KEEPS = "Keep a password I type in the house's keys";
const LEFT = "console-watching";   // whether this person last left it open, on this device
const MOST_STEPS = 30;   // of what it did, the newest
const ROOM = "(min-width: 1100px)";   // where it goes beside the chat
const SHAPE = { web: 1280 / 860, phone: 9 / 16 };   // until the first picture says
const draw = (path) => { const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); const line = document.createElementNS(svg.namespaceURI, "path"); line.setAttribute("d", path); svg.append(line); return svg; };
const ICON = {
  web: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18", phone: "M8 2.5h8a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2M11 18.5h2",
  lock: "M7 11V8a5 5 0 0 1 10 0v3M6 11h12v9H6z", back: "M15 5l-8 7 8 7z", home: "M12 5.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13", delete: "M9 5h11v14H9l-6-7zM12 9.5l5 5M17 9.5l-5 5", up: "M6 15l6-6 6 6", down: "M6 9l6 6 6-6", close: "M6 6l12 12M18 6L6 18",
};
const symbol = (cls, name, icon, tap) => { const b = button(cls, "", tap); b.append(draw(ICON[icon])); b.setAttribute("aria-label", name); b.title = name; return b; };

export const SCREEN_STYLE = `
  .web { --w-ring: color-mix(in srgb, var(--primary-color) 55%, var(--divider-color)); --w-body: #1b1512; display: flex; flex-direction: column; gap: 10px; flex: none; box-sizing: border-box; max-height: 78%; margin: 6px auto 0; padding: 12px;
         border: 1px solid var(--divider-color); border-radius: 24px; background: var(--card-background-color); box-shadow: var(--h-lift, 0 20px 50px -24px rgba(58,42,31,.45)); animation: w-in .35s cubic-bezier(.2,.7,.2,1) both; }
  ha-card[data-view] > .web { width: calc(100% - 24px); max-width: 696px; }
  @keyframes w-in { from { opacity: 0; transform: translateY(12px); } }
  .web p { margin: 0; } .web svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; flex: none; }
  .web button { font: inherit; font-size: 14px; font-weight: 600; min-height: 44px; padding: 0 18px; border-radius: 22px; border: 0; background: var(--secondary-background-color); color: var(--primary-text-color); cursor: pointer; white-space: nowrap; transition: background .15s, transform .1s; }
  .web button:hover { background: color-mix(in srgb, var(--primary-text-color) 11%, var(--secondary-background-color)); } .web button:active { transform: scale(.97); } .web button[disabled] { opacity: .5; cursor: default; transform: none; }
  .web button:focus-visible, .web input:focus-visible, .web a:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .web button.w-main { background: var(--primary-color); color: var(--text-primary-color, #fff); } .web button.w-main:hover { background: color-mix(in srgb, var(--primary-text-color) 12%, var(--primary-color)); }
  .web button.w-round { display: grid; place-items: center; width: 44px; padding: 0; background: none; color: var(--secondary-text-color); } .web button.w-round:hover { background: var(--secondary-background-color); color: var(--primary-text-color); }

  .w-head { display: flex; align-items: center; gap: 10px; min-height: 44px; flex: none; }
  .w-badge { position: relative; flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 13px; color: var(--primary-color); background: color-mix(in srgb, var(--primary-color) 15%, transparent); }
  .w-badge::after { content: ""; position: absolute; right: -2px; bottom: -2px; width: 10px; height: 10px; border-radius: 50%; border: 2.5px solid var(--card-background-color); background: var(--primary-color); }
  .web:is(.working, .taking, .giving, .stopping) .w-badge::after { animation: w-works 1.4s ease-in-out infinite; } .web.done .w-badge::after { background: var(--success-color, #678b6d); }
  @keyframes w-works { 50% { transform: scale(.55); opacity: .5; } }
  .w-words { flex: 1; min-width: 0; } .w-words p { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .w-where { font-size: 15px; font-weight: 600; line-height: 20px; color: var(--primary-text-color); } .w-now { font-size: 13px; line-height: 18px; color: var(--secondary-text-color); } .web:is(.yours, .waiting):not(.closed) .w-now { white-space: normal; }

  .w-stage { position: relative; display: flex; flex-direction: column; align-items: center; min-height: 0; gap: 8px; }
  .w-glass { position: relative; box-sizing: border-box; overflow: hidden; background: #fff; transition: box-shadow .3s; }
  .web.on-web .w-stage { gap: 0; border-radius: 16px; overflow: hidden; border: 1px solid var(--divider-color); transition: box-shadow .3s, border-color .3s; }
  .web.on-web .w-glass { width: 100%; aspect-ratio: var(--w-shape); flex: 0 1 auto; min-height: 0; }
  .w-bar { display: flex; align-items: center; gap: 6px; width: 100%; box-sizing: border-box; padding: 7px 12px; background: var(--secondary-background-color); border-bottom: 1px solid var(--divider-color); }
  .w-bar i { width: 9px; height: 9px; border-radius: 50%; background: color-mix(in srgb, var(--primary-text-color) 18%, transparent); }
  .w-site { display: flex; align-items: center; justify-content: center; gap: 5px; flex: 1; min-width: 0; margin: 0 39px 0 12px; padding: 3px 12px; border-radius: 10px; background: var(--card-background-color); font-size: 12.5px; line-height: 18px; color: var(--secondary-text-color); }
  .w-site span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .web .w-site svg { width: 12px; height: 12px; stroke-width: 2.2; }
  .web.on-web:is(.yours, .waiting) .w-stage { border-color: var(--primary-color); box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary-color) 22%, transparent); }
  .web.on-web:is(.yours, .waiting) .w-stage { flex: 1 1 auto; } .web.on-web:is(.yours, .waiting) .w-glass { flex: 1 1 auto; aspect-ratio: auto; }
  .w-glass img { display: block; width: 100%; height: 100%; object-fit: contain; object-position: top; user-select: none; -webkit-user-select: none; } .w-glass img:not([src]) { visibility: hidden; }
  .w-glass iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; background: #fff; } .w-glass[inert] iframe { pointer-events: none; }
  .w-glass.w-empty { background: linear-gradient(100deg, var(--secondary-background-color) 35%, color-mix(in srgb, var(--card-background-color) 75%, var(--secondary-background-color)) 50%, var(--secondary-background-color) 65%) 0 0 / 300% 100%; animation: w-waits 1.6s linear infinite; }
  @keyframes w-waits { from { background-position: 120% 0; } to { background-position: -30% 0; } }

  /* The phone: a body around its picture, which keeps the phone's own shape whatever the room, so a tap lands where it's meant. */
  .web.on-phone .w-hold { container-type: size; display: grid; place-items: center; box-sizing: border-box; width: 100%; height: min(38vh, 400px); padding: 8px; }
  .web.on-phone:is(.yours, .waiting) .w-stage { flex: 1 1 auto; width: 100%; }
  .web.on-phone:is(.yours, .waiting) .w-hold { height: auto; flex: 1 1 auto; min-height: 0; }
  .web.on-phone .w-glass { width: min(100cqw, calc(100cqh * var(--w-shape))); aspect-ratio: var(--w-shape); border-radius: 20px; box-shadow: 0 0 0 7px var(--w-body), 0 0 0 8px color-mix(in srgb, #fff 22%, var(--w-body)), 0 18px 34px -16px rgba(0,0,0,.5); }
  .web.on-phone:is(.yours, .waiting) .w-glass { box-shadow: 0 0 0 7px var(--w-body), 0 0 0 10px var(--primary-color), 0 18px 34px -16px rgba(0,0,0,.5); } .web.on-phone:is(.yours, .waiting) .w-glass img { touch-action: none; }
  .w-tap { position: absolute; width: 44px; height: 44px; margin: -22px; border-radius: 50%; pointer-events: none; background: color-mix(in srgb, var(--primary-color) 45%, transparent); animation: w-tap .5s ease-out forwards; }
  @keyframes w-tap { from { transform: scale(.3); } to { transform: scale(1.3); opacity: 0; } }
  .w-nav { display: flex; gap: 26px; flex: none; } .web .w-nav button { min-height: 44px; width: 52px; }

  .web ol { flex: none; margin: 0; padding: 0 4px; list-style: none; max-height: 72px; overflow-y: auto; scrollbar-width: none; font-size: 13.5px; line-height: 24px; color: var(--secondary-text-color); } .web ol:empty { display: none; }
  .web li { position: relative; padding-inline-start: 22px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .web li::before { content: ""; position: absolute; inset-inline-start: 4px; top: 9px; width: 6px; height: 6px; border-radius: 50%; background: color-mix(in srgb, var(--primary-text-color) 28%, transparent); }
  .web li:last-child { color: var(--primary-text-color); font-weight: 600; } .web li:last-child::before { background: var(--primary-color); box-shadow: 0 0 0 4px color-mix(in srgb, var(--primary-color) 22%, transparent); } .web li.w-failed { text-decoration: line-through; }
  .web.done li:last-child::before { background: var(--success-color, #678b6d); box-shadow: 0 0 0 4px color-mix(in srgb, var(--success-color, #678b6d) 22%, transparent); }
  .w-foot, .w-line { display: flex; align-items: center; gap: 8px; flex: none; } .w-foot:empty { display: none; } .w-foot .w-main { flex: 1; } .w-foot a { margin-inline: auto 4px; font-size: 13px; color: var(--secondary-text-color); }
  .web input { flex: 1 1 120px; min-width: 0; min-height: 44px; box-sizing: border-box; font: inherit; font-size: 16px; padding: 0 16px; border-radius: 22px; border: 1px solid var(--divider-color); background: var(--primary-background-color, var(--card-background-color)); color: var(--primary-text-color); }
  .web label { display: flex; align-items: center; gap: 8px; min-height: 32px; padding: 0 4px; font-size: 13px; color: var(--secondary-text-color); flex: none; } .web label input { flex: none; width: 18px; min-height: 18px; height: 18px; margin: 0; accent-color: var(--primary-color); }
  .web:is(.yours, .waiting) ol { display: none; }   /* the room is for what they do */
  .web.on-web:is(.yours, .waiting) { height: min(66vh, 680px); } .web.on-phone:is(.yours, .waiting) { height: min(80vh, 860px); max-height: 84%; }
  ha-card > .web:is(.yours, .waiting):not(.closed) { flex: 0 1 auto; min-height: 0; }   /* never so tall that the box to type in goes off the screen */
  .web.on-web.waiting { height: min(48vh, 540px); max-height: 56%; }   /* room for what is asked */
  .web.closed, .web.on-phone.closed, .web.on-web.closed { height: auto; max-height: none; padding: 8px 10px; border-radius: 20px; } .web.closed :is(.w-stage, ol, .w-foot, .w-line, label) { display: none; }
  .w-thumb { flex: none; width: 52px; height: 40px; border-radius: 10px; object-fit: cover; object-position: top; border: 1px solid var(--divider-color); } .web.done.closed .w-badge { display: none; } .web:not(.closed) .w-thumb { display: none; }

  @media ${ROOM} {   /* beside the chat, where there's room */
    ha-card.with-web { padding-inline-end: 56%; } ha-card.with-web.with-phone { padding-inline-end: 430px; } ha-card.with-web.web-closed { padding-inline-end: 132px; }
    ha-card[data-view] > .web, ha-card > .web { position: absolute; top: 12px; inset-inline-end: 16px; width: calc(56% - 32px); max-width: none; max-height: calc(100% - 28px); margin: 0; padding: 16px; gap: 14px; }
    ha-card > .web.on-phone { width: 400px; } .web.on-phone .w-hold { height: min(56vh, 600px); flex: 0 1 auto; }
    ha-card > .web:is(.yours, .waiting):not(.closed) { height: calc(100% - 28px); max-height: none; }
    .web ol { flex: 0 1 auto; max-height: 216px; }
    ha-card > .web.closed { width: 104px; padding: 14px 8px; border-radius: 24px; }
    .web.closed .w-head { flex-direction: column; } .web.closed .w-words { flex: none; width: 100%; text-align: center; } .web.closed .w-words p { white-space: normal; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 4; } .web.closed .w-where { font-size: 13px; line-height: 18px; }
    .web.closed .w-head button:not(.w-round) { width: 100%; padding: 0 6px; } .web.closed .w-thumb { width: 84px; height: 60px; }
  }
  @media (prefers-reduced-motion: reduce) { .web, .web *, .web *::after { animation: none !important; transition: none !important; } }
`;

export class Screen {
  // host: the card it's drawn in, above its box to type in. ws: asks the box. failed: says that something didn't work.
  // ask: a web request to the box, for the pictures and what's done on the phone's.
  constructor({ host, ws, ask, failed }) { Object.assign(this, { host, ws, ask, failed, id: null, state: "", steps: [] }); }

  // Whether it's still open at the box, and whose it is: null when it has closed.
  async look(id) {
    try { const view = await this.ws({ type: "console/browser/view", browser: id }); return view && view.open && (view.phone || view.pictures || new URL(view.live_url).protocol === "https:") ? view : null; } catch (e) { return null; }
  }

  // Console opened one, or goes on in it, or it changed hands. `open`: the person is needed there, so it opens by itself.
  async show(id, state, open = false) {
    if (this.id === id) {
      if (this.phone && state === "waiting") { const view = await this.look(id); if (this.id !== id) return false; if (view) this._heard(view); }
      this.latest = state; this.set(state); if (open) this.fold(false, false);
      return true;
    }
    this.close();
    this.id = id; this.steps = []; this.latest = null;
    const view = await this.look(id);
    if (this.id !== id) return false;   // closed, or another one came, meanwhile
    if (!view) { this.id = null; return false; }
    this.phone = !!view.phone; this.folded = true;   // nothing is asked for before it's opened
    this._draw();
    this._heard(view);
    this.set(this.latest || view.state);   // it may have changed hands while the box was asked
    this.fold(!open && !THEIRS.includes(this.state) && this._away(), false);
    return true;
  }

  _draw() {
    const kind = this.phone ? "phone" : "web";
    this.node = el("div", "web"); this.node.setAttribute("role", "region"); this.node.setAttribute("aria-label", this.phone ? "What Console is doing on the house's phone" : "What Console is doing in the web browser");
    this.node.style.setProperty("--w-shape", SHAPE[kind]);
    this.where = el("p", "w-where"); this.says = el("p", "w-now"); this.says.setAttribute("role", "status");
    const badge = el("span", "w-badge"), words = el("div", "w-words"); badge.append(draw(ICON[kind])); words.append(this.where, this.says);
    this.end = button("", "Stop", () => this.stop()); this.end.setAttribute("aria-label", this.phone ? "Stop Console and put the phone down" : "Stop Console and close the browser");
    this.toggle = symbol("w-round", "Hide", "down", () => this.fold(!this.folded));
    this.head = el("div", "w-head"); this.head.append(badge, words, this.end, this.toggle);
    this.image = el("img"); this.image.alt = this.phone ? "The phone's screen" : "The web page"; this.image.draggable = false;
    this.glass = el("div", "w-glass w-empty"); this.glass.append(this.image); this.stage = el("div", "w-stage");
    if (this.phone) { this._touches(this.image); const hold = el("div", "w-hold"); hold.append(this.glass); this.stage.append(hold); }
    else { const bar = el("div", "w-bar"), site = el("span", "w-site"); this.address = el("span"); site.append(draw(ICON.lock), this.address); bar.append(el("i"), el("i"), el("i"), site); this.stage.append(bar, this.glass); }
    this.list = el("ol"); this.list.setAttribute("aria-label", "What it did"); this.foot = el("div", "w-foot");
    this.node.append(this.head, this.stage, this.list, this.foot);
    this.host.querySelector("form:not(.rbox)").before(this.node);
    this.host.classList.add("with-web"); this.host.classList.toggle("with-phone", this.phone);
    this.clock = setInterval(() => this._again(), 10000);
    for (const step of this.steps) this._line(step);
  }

  _away() { try { return localStorage.getItem(LEFT) === "away"; } catch (e) { return false; } }

  // Put away to its strip, or opened. Pictures are asked for only while they can be seen.
  fold(folded, keep = true) {
    if (!this.node) return;
    this.folded = folded;
    if (keep) { try { localStorage.setItem(LEFT, folded ? "away" : "open"); } catch (e) { /* private browsing: it opens by itself */ } }
    this.node.classList.toggle("closed", folded); this.host.classList.toggle("web-closed", folded);
    const name = folded ? (this.state === "done" ? "See it" : "Watch") : "Hide";
    this.toggle.replaceChildren(draw(ICON[folded ? "up" : "down"])); this.toggle.setAttribute("aria-label", name); this.toggle.title = name; this.toggle.setAttribute("aria-expanded", String(!folded));
    if (folded) { this.shown = null; this._unframe(); } else this._frame(THEIRS.includes(this.state));
    this._time();
  }

  _unframe() { if (this.framed) { this.framed.remove(); this.framed = null; } }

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
    if (event.state === "failed") { step.failed = true; if (step.row) step.row.classList.add("w-failed"); }
    if (this.node) this._time();
  }

  _line(step) { step.row = el("li", step.failed ? "w-failed" : "", step.title); this.list.append(step.row); this.list.scrollTop = this.list.scrollHeight; }

  _heard(view) { this.site = view.site; this.ends = Date.now() + view.seconds * 1000; this.url = view.live_url; this.theirs = !!view.theirs; this.pictured = !!(view.phone || view.pictures); }

  // Where it is by now, and for how long. Gone at the box: over here too.
  async _again() {
    const id = this.id, view = await this.look(id);
    if (this.id !== id) return;
    if (!view) { this.finish(); return; }
    this._heard(view);
    if (["working", ...THEIRS].includes(this.state)) this.set(view.state);
    this._time();
  }

  // The two lines at the top: what it's in, and what it's doing or whose it is.
  _time() {
    const last = this.steps[this.steps.length - 1], left = Math.max(1, Math.round((this.ends - Date.now()) / 60000));
    this.where.textContent = this.state === "done" ? (this.site ? `Finished in ${this.site}` : "Finished") : this.site || (this.phone ? "The house's phone" : "The web browser");
    if (this.address) this.address.textContent = this.site || "Opening…";
    const asked = this.phone && this.state === "waiting" && !this.theirs;   // it only has a question: the phone isn't theirs
    const says = asked ? "Answer in the chat" : this.state === "working" && last ? last.title : this.state === "done" ? `${this.steps.length} step${this.steps.length === 1 ? "" : "s"}` : SAYS[this.state] || "";
    const words = this.state === "yours" ? `${says} · about ${left} min left` : says;
    if (this.says.textContent !== words) this.says.textContent = words;
  }

  // One picture after another, for as long as somebody can see it and the box gives them.
  async _pictures() {
    const shown = this.shown = {}, id = this.id, path = `/api/console/${this.phone ? "phone" : "browser"}/${id}/picture`;
    while (this.shown === shown) {
      if (!document.hidden) {
        try {
          const answer = await this.ask(path, { method: "POST" });
          if (this.id !== id) return;
          if (answer.status === 410) { if (this.shown === shown) this._again(); return; }
          if (answer.status === 200) await this._picture(await answer.blob(), id);
        } catch (e) { /* the next one may come */ }
      }
      if (this.shown !== shown) return;
      await new Promise((done) => { this.hurry = done; setTimeout(done, THEIRS.includes(this.state) ? LOOK_MS.yours : LOOK_MS.working); });
    }
  }

  async _picture(blob, id) {
    const next = URL.createObjectURL(blob), was = this.image.src;
    const ready = el("img"); ready.src = next;
    try { await ready.decode(); } catch (e) { URL.revokeObjectURL(next); return; }   // half a picture: the one before stays
    if (this.id !== id) { URL.revokeObjectURL(next); return; }
    this.node.style.setProperty("--w-shape", ready.naturalWidth / ready.naturalHeight);
    this.dots = [ready.naturalWidth, ready.naturalHeight];   // a tap is told in these
    this.image.src = next; this.seen = true; this.glass.classList.remove("w-empty");
    if (was) URL.revokeObjectURL(was);
  }

  // A tap or a swipe on the picture, in the phone's own dots.
  _touches(image) {
    let from = null;
    const at = (event) => { const box = image.getBoundingClientRect(), dot = (v, start, size, dots) => Math.min(dots - 1, Math.max(0, Math.round((v - start) / size * dots))); return { x: dot(event.clientX, box.left, box.width, this.dots[0]), y: dot(event.clientY, box.top, box.height, this.dots[1]) }; };
    image.addEventListener("pointerdown", (event) => { event.preventDefault(); if (!this.dots) return; from = at(event); try { image.setPointerCapture(event.pointerId); } catch (e) { /* it's gone already */ } });
    image.addEventListener("pointercancel", () => { from = null; });
    image.addEventListener("pointerup", (event) => {
      if (!from) return;
      const to = at(event), start = from; from = null;
      const spot = el("span", "w-tap"), box = image.getBoundingClientRect(); spot.style.left = `${event.clientX - box.left}px`; spot.style.top = `${event.clientY - box.top}px`;
      spot.addEventListener("animationend", () => spot.remove()); this.glass.append(spot);
      this.touch(Math.hypot(to.x - start.x, to.y - start.y) < this.dots[0] * 0.03 ? start : { ...start, to_x: to.x, to_y: to.y });
    });
  }

  // One thing the person did on the phone. True when it got there.
  async touch(what) {
    const id = this.id;
    try {
      const answer = await this.ask(`/api/console/phone/${id}/touch`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ do: what, keep: !this.keeper || this.keeper.checked }) });
      const got = answer.ok ? await answer.json() : { says: "That didn't reach the phone. Try again." };
      if (this.id !== id) return false;
      if (got.gone) { this.finish(); return false; }
      if (!got.ok) { this.failed(got.says); return false; }
      if (this.hurry) this.hurry();
      return true;
    } catch (e) { if (this.id === id) this.failed("That didn't reach the phone. Check the connection and try again."); return false; }
  }

  // What a hand can't do on a picture: typing, and the phone's own buttons. What's typed is hidden, as it may be a password.
  _typing() {
    const line = el("div", "w-line"), text = el("input"); text.type = "password"; text.placeholder = "Type on the phone"; text.maxLength = 500; text.setAttribute("aria-label", text.placeholder);
    for (const [name, value] of [["autocomplete", "off"], ["autocapitalize", "none"], ["spellcheck", "false"], ["data-lpignore", "true"], ["data-1p-ignore", ""]]) text.setAttribute(name, value);
    const send = async () => { const said = text.value; if (!said) return; text.value = ""; if (!(await this.touch({ text: said })) && !text.value) text.value = said; };
    text.addEventListener("keydown", (event) => { event.stopPropagation(); if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); send(); } });
    line.append(text, button("", "Send", send));
    const nav = el("div", "w-nav");
    nav.append(...[["Back", "back"], ["Home", "home"], ["Delete", "delete"]].map(([name, key]) => symbol("w-round", name, key, () => this.touch({ key }))));
    const keep = el("label"); this.keeper = el("input"); this.keeper.type = "checkbox"; this.keeper.checked = true;
    this.keeper.addEventListener("change", () => this.touch({}));   // unticked: the box lets go of what was typed so far
    keep.append(this.keeper, el("span", "", KEEPS));
    this.stage.append(nav); this.foot.before(line, keep); this.hands = [nav, line, keep];
  }

  // What fills the glass: pictures, or the browser itself while it's theirs.
  _frame(theirs) {
    if (this.folded || this.state === "done") return;
    if (this.phone || (!theirs && this.pictured)) { this._unframe(); if (!this.shown) this._pictures(); return; }
    this.shown = null;
    if (!this.url) return;
    const url = new URL(this.url);
    if (theirs) url.searchParams.set("fit", "1");   // the page takes this size while it's theirs; while Console works, watching changes nothing for it
    if (this.framed && this.framed.src === url.href) return;
    this._unframe();
    const frame = this.framed = document.createElement("iframe");
    frame.title = this.site ? `The web browser, on ${this.site}` : "The web browser";
    frame.allow = "autoplay; clipboard-read; clipboard-write"; frame.referrerPolicy = "no-referrer";
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
    frame.src = url.href;
    this.glass.append(frame);
  }

  set(state) {
    if (!this.node || state === this.state) return;
    this.state = state;
    const theirs = THEIRS.includes(state), asked = this.phone && state === "waiting" && !this.theirs;
    this.node.className = `web ${state} on-${this.phone ? "phone" : "web"}${this.folded ? " closed" : ""}`;
    this.glass.inert = !theirs || asked;
    this._frame(theirs);
    this._time();
    this.end.hidden = state === "done"; this.end.disabled = state === "stopping";
    for (const one of this.hands || []) one.remove();
    this.hands = this.keeper = null;
    if (this.phone && theirs && !asked) this._typing();
    this.foot.replaceChildren();
    if (this.more) { this.more.remove(); this.more = null; }
    if (theirs && !this.phone) {   // on its own it answers to clicks, whoever is using it: only for when it's theirs
      const alone = el("a", "", "Open it on its own"); alone.target = "_blank"; alone.rel = "noopener noreferrer";
      const url = new URL(this.url); url.searchParams.set("fit", "1"); alone.href = url.href;
      this.foot.append(alone);
    }
    if (state === "yours") {
      const note = el("input"); note.placeholder = "A note for Console"; note.maxLength = 500; note.setAttribute("aria-label", note.placeholder);
      note.addEventListener("keydown", (event) => { event.stopPropagation(); if (event.key === "Enter" && !event.isComposing) this.drive(false, note.value); });
      const line = el("div", "w-line"); line.append(note, button("w-main", "Give it back", () => this.drive(false, note.value)));
      this.foot.after(line); this.more = line;
    } else if (state !== "waiting" && state !== "done") {
      const take = button("w-main", "Take over", () => this.drive(true)); take.disabled = state !== "working";
      this.foot.append(take);
    }
  }

  // It's over at the box. What was last seen and done stays here to look at: a job can be done before anyone has looked.
  finish() {
    if (!this.id || this.state === "done") return;
    if (!this.seen || THEIRS.includes(this.state)) { this.close(); return; }   // nothing to look at, or only from before they had it
    clearInterval(this.clock); this.shown = null; this._unframe();
    this.set("done");
    const thumb = el("img", "w-thumb"); thumb.alt = ""; thumb.src = this.image.src;
    this.head.prepend(thumb);
    this.head.append(symbol("w-round", "Close", "close", () => this.close()));
    this.fold(this.folded || !matchMedia(ROOM).matches, false);   // on a phone the answer needs the room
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
    if (this.node) { this.node.remove(); if (this.image.src) URL.revokeObjectURL(this.image.src); }
    this.host.classList.remove("with-web", "web-closed", "with-phone");
    Object.assign(this, { id: null, state: "", shown: null, seen: false, dots: null, framed: null, image: null, address: null, more: null, hands: null, keeper: null, phone: false, theirs: false, node: null, list: null, url: null, site: "", steps: [] });
  }
}
