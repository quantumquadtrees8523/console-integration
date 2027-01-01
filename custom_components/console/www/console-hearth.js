// Hearth: the look Console's own cards share (owner, 2026-11-29: the design picked for Console's screens,
// built as Home Assistant cards). Warm paper, a serif for headings, one ember accent; a day look and an
// evening look that follow Home Assistant's light and dark mode.
//
// What's here: the colour tokens, the two typefaces (served from this box, never a CDN), the shared
// pieces every card draws with (a surface, a slider, a switch, a pill), and the base class the cards
// stand on. Cards show what Home Assistant says and act through its services. No house logic lives here.

const HERE = new URL("./", import.meta.url).href;

// Typefaces have to be declared on the page itself: a @font-face inside a shadow root is ignored.
export function fonts() {
  if (document.getElementById("console-hearth-fonts")) return;
  const style = document.createElement("style");
  style.id = "console-hearth-fonts";
  style.textContent = `
    @font-face { font-family: "Fraunces"; font-style: normal; font-weight: 100 900; font-display: swap; src: url("${HERE}fonts/fraunces-latin-opsz-normal.woff2") format("woff2-variations"); }
    @font-face { font-family: "Fraunces"; font-style: italic; font-weight: 100 900; font-display: swap; src: url("${HERE}fonts/fraunces-latin-opsz-italic.woff2") format("woff2-variations"); }
    @font-face { font-family: "Figtree"; font-style: normal; font-weight: 300 900; font-display: swap; src: url("${HERE}fonts/figtree-latin-wght-normal.woff2") format("woff2-variations"); }`;
  document.head.appendChild(style);
}

export const TOKENS = `
  :host {
    --h-bg: #f8f3e9; --h-fg: #2b1f16; --h-card: #fefbf5; --h-primary: #3a2a1f; --h-primary-fg: #f9f4ec;
    --h-secondary: #ede5d9; --h-muted: #efe8df; --h-muted-fg: #74665b; --h-accent: #f6dcc7; --h-danger: #c13e2e;
    --h-border: #dfd6cb; --h-ember: #d97230; --h-ember-fg: #fffbf4; --h-ember-soft: #ffe2c6;
    --h-sage: #678b6d; --h-sage-soft: #d7ebda; --h-dusk: #4f6486; --h-dusk-soft: #dde5f2; --h-glow: #ffc573; --h-off: #d6d0c9;
    --h-shadow: 0 1px 0 rgba(255,255,255,.6) inset, 0 10px 30px -18px rgba(58,42,31,.35);
    --h-lift: 0 20px 50px -24px rgba(58,42,31,.45);
    --h-sans: "Figtree", var(--ha-font-family-body, ui-sans-serif), system-ui, sans-serif;
    --h-display: "Fraunces", ui-serif, Georgia, serif;
    --h-radius: 22px;
    display: block; color: var(--h-fg); font-family: var(--h-sans); font-size: 15px; line-height: 1.45;
    -webkit-tap-highlight-color: transparent;
  }
  :host([dark]) {
    --h-bg: #1c1410; --h-fg: #f0eae0; --h-card: #271e19; --h-primary: #f0eae0; --h-primary-fg: #201914;
    --h-secondary: #322923; --h-muted: #2f2722; --h-muted-fg: #a79d91; --h-accent: #3f2f24; --h-danger: #e45e4d;
    --h-border: #3c332e; --h-ember: #e78a45; --h-ember-fg: #1d140d; --h-ember-soft: #492e1b;
    --h-sage: #7fab88; --h-sage-soft: #233226; --h-dusk: #8fa6cb; --h-dusk-soft: #252e3d; --h-glow: #eeb154; --h-off: #443b36;
    --h-shadow: 0 10px 30px -18px rgba(0,0,0,.6);
    --h-lift: 0 20px 50px -24px rgba(0,0,0,.7);
  }
`;

export const BASE = `
  * { box-sizing: border-box; }
  [hidden] { display: none !important; }
  .surface { background: var(--h-card); border: 1px solid var(--h-border); border-radius: var(--h-radius); box-shadow: var(--h-shadow); padding: 18px 20px; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 0 0 12px; }
  h1, h2 { font-family: var(--h-display); font-weight: 400; letter-spacing: -0.01em; margin: 0; font-optical-sizing: auto; }
  h2 { font-size: 21px; line-height: 1.2; }
  .label { margin: 0 0 8px; font-size: 11.5px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--h-muted-fg); }
  .soft { color: var(--h-muted-fg); }
  .small { font-size: 13px; }
  .name { display: block; font-size: 14.5px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { display: block; font-size: 12.5px; color: var(--h-muted-fg); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  button { font: inherit; color: inherit; cursor: pointer; }
  button[disabled] { cursor: default; opacity: .5; }
  .link { border: 0; background: none; padding: 4px 2px; font-size: 14px; color: var(--h-muted-fg); border-radius: 8px; }
  .link:hover { color: var(--h-fg); }
  .pill { border: 0; border-radius: 999px; background: var(--h-secondary); padding: 7px 14px; font-size: 14px; font-weight: 500; }
  .pill:hover { background: var(--h-accent); }
  .pill.strong { background: var(--h-primary); color: var(--h-primary-fg); }
  .pill.danger { background: var(--h-danger); color: #fff; }
  .round { flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 50%; border: 0; background: var(--h-secondary); }
  .round:hover { background: var(--h-accent); }
  .round.strong { background: var(--h-primary); color: var(--h-primary-fg); }
  .round.small { width: 32px; height: 32px; background: none; color: var(--h-muted-fg); }
  .round.small:hover { background: var(--h-secondary); color: var(--h-fg); }
  .badge { flex: none; display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--h-muted); color: var(--h-muted-fg); }
  .badge.hot { background: var(--h-ember-soft); color: var(--h-fg); }
  ha-icon { --mdc-icon-size: 18px; display: inline-flex; }
  .round ha-icon { --mdc-icon-size: 20px; }
  :focus-visible { outline: 2px solid var(--h-ember); outline-offset: 2px; }
  .missing { padding: 10px 12px; border-radius: 14px; border: 1px dashed var(--h-border); color: var(--h-muted-fg); font-size: 13px; overflow-wrap: anywhere; }
  .empty { color: var(--h-muted-fg); font-size: 14px; margin: 0; }

  /* A switch: a real button with role="switch", so it reads and works without a pointer. */
  .switch { flex: none; position: relative; width: 44px; height: 26px; border-radius: 999px; border: 0; padding: 0; background: var(--h-off); transition: background .15s; }
  .switch::after { content: ""; position: absolute; top: 3px; left: 3px; width: 20px; height: 20px; border-radius: 50%; background: var(--h-card); box-shadow: 0 1px 3px rgba(0,0,0,.25); transition: transform .15s; }
  .switch[aria-checked="true"] { background: var(--h-primary); }
  .switch[aria-checked="true"]::after { transform: translateX(18px); }

  /* A slider: the browser's own range input, so keys and screen readers work; --v is how full it is. */
  input[type=range] { -webkit-appearance: none; appearance: none; width: 100%; height: 22px; margin: 0; background: none; cursor: pointer; display: block; }
  input[type=range]::-webkit-slider-runnable-track { height: 5px; border-radius: 3px; background: linear-gradient(to right, var(--h-primary) var(--v, 50%), var(--h-off) var(--v, 50%)); }
  input[type=range]::-moz-range-track { height: 5px; border-radius: 3px; background: var(--h-off); }
  input[type=range]::-moz-range-progress { height: 5px; border-radius: 3px; background: var(--h-primary); }
  input[type=range]::-webkit-slider-thumb { -webkit-appearance: none; width: 16px; height: 16px; margin-top: -5.5px; border-radius: 50%; background: var(--h-card); border: 2px solid var(--h-primary); }
  input[type=range]::-moz-range-thumb { width: 12px; height: 12px; border-radius: 50%; background: var(--h-card); border: 2px solid var(--h-primary); }

  .seg { display: flex; gap: 2px; padding: 3px; border-radius: 999px; background: var(--h-muted); }
  .seg button { border: 0; background: none; border-radius: 999px; padding: 5px 12px; font-size: 13.5px; color: var(--h-muted-fg); }
  .seg button[aria-pressed="true"] { background: var(--h-card); color: var(--h-fg); font-weight: 500; box-shadow: var(--h-shadow); }

  @keyframes h-rise { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
  .rise { animation: h-rise .3s cubic-bezier(.2,.7,.2,1) both; }
  @media (prefers-reduced-motion: reduce) { .rise { animation: none; } .switch, .switch::after { transition: none; } }
`;

// For Console's whole pages (settings, Music Assistant), each a tab of Home (console-tabs.js): the same paper, ink and ember, given
// to them through the names Home Assistant's own styles use, so a page written for any theme wears it.
export const PAGE = TOKENS + `
  :host {
    --primary-text-color: var(--h-fg); --secondary-text-color: var(--h-muted-fg); --primary-background-color: var(--h-bg);
    --secondary-background-color: var(--h-muted); --card-background-color: var(--h-card); --divider-color: var(--h-border);
    --primary-color: var(--h-ember); --text-primary-color: var(--h-ember-fg); --error-color: var(--h-danger);
    --warning-color: var(--h-glow); --success-color: var(--h-sage); --ha-card-border-radius: var(--h-radius);
    --app-header-background-color: var(--h-bg); --app-header-text-color: var(--h-fg);
  }
`;
export const PAGE_AFTER = `
  :host { font-family: var(--h-sans); }
  header, h2 { font-family: var(--h-display); font-weight: 400; letter-spacing: -0.01em; }
  header { font-size: 24px; }
  section { box-shadow: var(--h-shadow); }
  nav { border-bottom: 1px solid var(--h-border); }
  nav button.on { border-color: var(--h-ember); }
`;
// A page opened at its old address (/console, /console-music: links in chats and alerts) goes on to its tab, with
// whatever was after the #. `tab` is there only while Home has that tab (dashboard.point).
export const toTab = (panel) => {
  const tab = panel && panel.config && panel.config.tab;
  if (!tab) return false;
  setTimeout(() => {
    history.replaceState(null, "", tab + location.hash);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: true } }));
  }, 0);
  return true;
};
// Call from a page's `set hass`: the evening look when Home Assistant is in dark mode.
export const follow = (element, hass) => {
  fonts();
  const dark = Boolean(hass && hass.themes && hass.themes.darkMode);
  if (dark !== element.hasAttribute("dark")) element.toggleAttribute("dark", dark);
};

export const esc = (text) => String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const icon = (name) => `<ha-icon icon="mdi:${esc(name)}" aria-hidden="true"></ha-icon>`;
export const unreachable = (st) => !st || st.state === "unavailable" || st.state === "unknown";
export const nameOf = (st, id) => (st && st.attributes.friendly_name) || id;
// "Kitchen Pendant" under the heading Kitchen reads as "Pendant".
export const shortName = (name, room) => {
  if (room && name.toLowerCase().startsWith(room.toLowerCase() + " ") && name.length > room.length + 1) return name.slice(room.length + 1);
  return name;
};
export const ids = (list) => (Array.isArray(list) ? list.filter((x) => typeof x === "string" && x.includes(".")) : []);
// Rooms as the dashboard writes them: [{name, entities: [...]}]; a bare list of entities is one unnamed room.
export const rooms = (config) => {
  if (Array.isArray(config.rooms)) return config.rooms.filter((r) => r && typeof r === "object").map((r) => ({ name: String(r.name || ""), entities: ids(r.entities) })).filter((r) => r.entities.length);
  const list = ids(config.entities);
  return list.length ? [{ name: "", entities: list }] : [];
};

const and = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);
const first = (name) => { const word = String(name || "").trim().split(/\s+/)[0]; return word ? word[0].toUpperCase() + word.slice(1) : ""; };
export const hello = (hour) => (hour < 5 ? "Hello" : hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening");
export const firstName = first;
// A word that ends what Console is doing, typed or said while it works.
export const halts = (text) => /^\W*(?:(?:no|ok|okay|hey|please|console)\W+)*(?:stop|cancel|never ?mind|forget it|enough|wait)(?:\W+(?:that|it|please|now|console))*\W*$/i.test(text || "")
  || ["ఆపు", "ఆపండి", "रुको", "रुकिए", "para", "detente", "arrête", "stopp"].includes(String(text || "").toLowerCase().replace(/[\s.!?।]+/g, ""));
// How the house is, in a line: who's home, how many lights are on, whether the doors are locked.
export function houseLine(states, { people, lights, locks }) {
  const of = (list) => ids(list).map((id) => states[id]).filter(Boolean), parts = [];
  const known = of(people), home = known.filter((p) => p.state === "home").map((p) => first(nameOf(p, p.entity_id)));
  if (known.length) parts.push(home.length ? `${and(home)} ${home.length > 1 ? "are" : "is"} home` : "Nobody's home");
  const all = of(lights), on = all.filter((l) => l.state === "on").length;
  if (all.length) parts.push(on ? `${on} ${on === 1 ? "light" : "lights"} on` : "All lights off");
  const doors = of(locks).filter((l) => !unreachable(l)), open = doors.filter((l) => l.state !== "locked").length;
  if (doors.length === 1) parts.push(`${nameOf(doors[0], doors[0].entity_id)} ${open ? "unlocked" : "locked"}`);
  else if (doors.length) parts.push(open ? `${open} ${open === 1 ? "door" : "doors"} unlocked` : "Doors locked");
  return parts.join(" · ");
}

// What every Hearth card does the same way: keep the config, redraw only when one of its own things
// changed, hold still while a slider is being dragged, keep the keyboard's place across a redraw, and
// send clicks to `act(name, element)`.
export class HearthCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null; this._hass = null; this._seen = null; this._held = false; this._late = false;
    const root = this.shadowRoot;
    root.addEventListener("click", (event) => {
      const at = event.target.closest("[data-act]");
      if (at && !at.disabled && at.tagName !== "INPUT") this.act(at.dataset.act, at, event);
    });
    root.addEventListener("pointerdown", (event) => { if (event.target.matches("input[type=range]")) this._held = true; });
    root.addEventListener("input", (event) => {
      const at = event.target;
      if (!at.matches("input[type=range]")) return;
      at.style.setProperty("--v", `${((at.value - at.min) / (at.max - at.min)) * 100}%`);
      this.sliding(at.dataset.act, at);
    });
    root.addEventListener("change", (event) => {
      const at = event.target;
      if (!at.matches("input[type=range]")) return;
      this._held = false;
      this.act(at.dataset.act, at, event);
      if (this._late) this.draw();
    });
    const release = () => { if (this._held) { this._held = false; if (this._late) this.draw(); } };
    root.addEventListener("pointerup", release);
    root.addEventListener("pointercancel", release);
  }

  setConfig(config) {
    if (!config || typeof config !== "object") throw new Error("This card needs a config.");
    this._config = this.check(config);
    this._seen = null;
    fonts();
    this.draw();
  }

  set hass(hass) {
    this._hass = hass;
    const dark = Boolean(hass && hass.themes && hass.themes.darkMode);
    if (dark !== this.hasAttribute("dark")) this.toggleAttribute("dark", dark);
    if (!this._config) return;
    const now = this.watched().map((id) => hass.states[id]);
    now.push(hass.user && hass.user.name, hass.config && hass.config.unit_system && hass.config.unit_system.temperature);
    if (this._seen && now.length === this._seen.length && now.every((s, i) => s === this._seen[i])) return;
    this._seen = now;
    this.draw();
  }
  get hass() { return this._hass; }

  connectedCallback() { fonts(); }

  // For a card to fill in.
  check(config) { return config; }
  watched() { return []; }
  render() { return ""; }
  act() {}
  sliding() {}
  styles() { return ""; }

  st(id) { return this._hass ? this._hass.states[id] : undefined; }
  call(domain, service, data) {
    if (!this._hass) return Promise.resolve();
    return Promise.resolve(this._hass.callService(domain, service, data)).catch((error) => { this.said(error && error.message ? error.message : "That didn't work."); });
  }
  // One line under the card when something went wrong, and gone a few seconds later.
  said(text) {
    this._said = text;
    this.draw();
    clearTimeout(this._saidTimer);
    this._saidTimer = setTimeout(() => { this._said = ""; this.draw(); }, 5000);
  }

  draw() {
    if (!this._config) return;
    if (this._held) { this._late = true; return; }
    this._late = false;
    const root = this.shadowRoot;
    const focused = root.activeElement && root.activeElement.dataset ? root.activeElement.dataset.k : null;
    const body = this._hass ? this.render() : `<div class="surface"><p class="empty">Loading…</p></div>`;
    const said = this._said ? `<p class="missing" role="status" style="margin:8px 0 0">${esc(this._said)}</p>` : "";
    root.innerHTML = `<style>${TOKENS}${BASE}${this.styles()}</style>${body}${said}`;
    if (focused) {
      const again = root.querySelector(`[data-k="${CSS.escape(focused)}"]`);
      if (again) again.focus({ preventScroll: true });
    }
  }
}

// Home Assistant swaps in its own element registry while it starts. A card that registered before the
// swap is gone afterwards, and the dashboard shows "Configuration error" in its place (the chat card met
// this first). So: register, then look again a few times and register again if the card was dropped.
export function register(tag, cls, name, description) {
  const define = () => {
    if (customElements.get(tag)) return;
    try { customElements.define(tag, class extends cls {}); } catch (e) { /* another copy got there first */ }
  };
  define();
  for (const wait of [300, 1000, 2500, 6000, 15000]) setTimeout(define, wait);
  window.addEventListener("load", define);
  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === tag)) window.customCards.push({ type: tag, name, description, preview: false });
}
