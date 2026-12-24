// Everything there is to add, to browse, and Console doing the setup itself (owner, 2026-12-23: "browse
// integrations in an eye catching and pretty way", "the agent should take it away and only yield control to
// the human when it cannot do anything").
//
// The page: what this house already found, a few shelves of what homes have, and everything by name. Add
// opens one sheet and Console starts; the sheet shows what it does, and asks only for what needs a person.
// The box does the work (installer.py). What's typed here goes to Home Assistant's own setup over plain HTTP,
// and is forgotten here as soon as it's sent.
import { BASE, TOKENS, esc, follow, icon, register } from "./console-hearth.js";

const go = (path) => { history.pushState(null, "", path); window.dispatchEvent(new CustomEvent("location-changed", { bubbles: true, composed: true })); };
const MORE = 60;   // how many of a long list are drawn at a time
const letter = (name) => (String(name).match(/[\p{L}\p{N}]/u) || ["•"])[0].toUpperCase();
const plain = (text) => String(text).toLowerCase().normalize("NFD").replace(/[^a-z0-9]/g, "");

const STYLE = `
  :host { min-height: calc(100vh - var(--header-height, 56px)); }
  .page { max-width: 1080px; margin: 0 auto; padding: 20px 20px 64px; }
  .hero { text-align: center; padding: clamp(16px, 5vh, 48px) 0 8px; }
  .hero h1 { font-size: clamp(32px, 7vw, 52px); line-height: 1.08; } .hero h1 em { color: var(--h-ember); }
  .hero p { margin: 12px auto 0; max-width: 30em; font-size: 17px; color: var(--h-muted-fg); }
  .find { position: sticky; top: calc(var(--header-height, 56px) + env(safe-area-inset-top, 0px) + 8px); z-index: 2; max-width: 560px; margin: 24px auto 8px; display: flex; align-items: center; gap: 10px; height: 56px; padding: 0 20px; border-radius: 28px; background: var(--h-card); border: 1px solid var(--h-border); box-shadow: var(--h-lift); color: var(--h-muted-fg); }
  .find:focus-within { border-color: var(--h-ember); }
  .find input { flex: 1; min-width: 0; border: 0; background: none; outline: none; font: inherit; font-size: 17px; color: var(--h-fg); } .find input::placeholder { color: var(--h-muted-fg); }
  .shelf { margin-top: 32px; } .shelf h2 { font-size: 24px; margin: 0 0 12px; }
  .row { display: flex; gap: 14px; overflow-x: auto; scroll-snap-type: x proximity; padding: 4px 20px 18px; margin: 0 -20px; scrollbar-width: none; } .row::-webkit-scrollbar { display: none; }
  .row > .tile { flex: 0 0 156px; scroll-snap-align: start; scroll-margin-left: 20px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 14px; margin-top: 20px; }

  .tile { --tint: var(--h-ember); position: relative; display: flex; flex-direction: column; min-height: 194px; padding: 16px 14px 14px; border-radius: 24px; border: 1px solid var(--h-border); box-shadow: var(--h-shadow); cursor: pointer; overflow: hidden; text-align: start; transition: transform .18s cubic-bezier(.2,.7,.2,1), box-shadow .18s;
          background: radial-gradient(140% 90% at 30% -12%, color-mix(in srgb, var(--tint) 58%, transparent), transparent 74%), var(--h-card); }
  .tile:hover { transform: translateY(-3px); box-shadow: var(--h-lift); } .tile:active { transform: scale(.98); }
  .logo { flex: none; position: relative; display: grid; place-items: center; width: 64px; height: 64px; border-radius: 18px; background: #fff; box-shadow: 0 6px 18px -8px color-mix(in srgb, var(--tint) 70%, #0006); overflow: hidden; font: 400 28px var(--h-display); color: #3a2a1f; }
  .logo img { position: absolute; inset: 0; width: 100%; height: 100%; padding: 8px; object-fit: contain; background: #fff; opacity: 0; transition: opacity .25s; } .logo img.in { opacity: 1; }
  .tile .t { margin: 14px 0 0; font-size: 15.5px; font-weight: 600; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; background: none; border: 0; padding: 0; color: inherit; text-align: start; }
  .tile .t::after { content: ""; position: absolute; inset: 0; border-radius: 24px; } .tile .t:focus-visible { outline: none; } .tile .t:focus-visible::after { outline: 2px solid var(--h-ember); outline-offset: -3px; }
  .tile .h { margin: 3px 0 12px; font-size: 12.5px; color: var(--h-muted-fg); }
  .tile .add { position: relative; z-index: 1; margin-top: auto; align-self: stretch; min-height: 40px; border: 0; border-radius: 20px; font-weight: 600; font-size: 14.5px; background: var(--h-primary); color: var(--h-primary-fg); } .tile .add:hover { background: var(--h-ember); color: var(--h-ember-fg); }
  .tile .have { margin-top: auto; min-height: 40px; display: flex; align-items: center; justify-content: center; gap: 6px; font-size: 14px; font-weight: 500; color: var(--h-sage); }
  .found .tile { flex-basis: 236px; min-height: 0; border-color: color-mix(in srgb, var(--h-ember) 55%, var(--h-border)); }
  .none { text-align: center; padding: 40px 20px; color: var(--h-muted-fg); } .none .pill, .all .pill { min-height: 44px; padding: 0 22px; margin-top: 14px; }
  .all { text-align: center; margin-top: 28px; }

  dialog { border: 0; padding: 0; color: inherit; background: var(--h-card); width: min(480px, 100vw); max-height: min(88vh, 760px); border-radius: 28px; box-shadow: 0 40px 90px -30px #000a; overflow: hidden auto; font: inherit; }
  dialog::backdrop { background: #1a120caa; backdrop-filter: blur(6px); }
  dialog[open] { animation: h-rise .28s cubic-bezier(.2,.7,.2,1) both; }
  @media (max-width: 560px) { dialog { margin: auto auto 0; max-width: 100vw; width: 100vw; max-height: 92vh; border-radius: 28px 28px 0 0; } .sheet { padding-bottom: calc(28px + env(safe-area-inset-bottom, 0px)) !important; } }
  .sheet { --tint: var(--h-ember); padding: 28px 24px; text-align: center; background: radial-gradient(110% 280px at 50% -40px, color-mix(in srgb, var(--tint) 50%, transparent), transparent 80%); }
  .sheet .logo { width: 88px; height: 88px; border-radius: 24px; margin: 4px auto 0; font-size: 38px; } .sheet .logo img { padding: 11px; }
  .sheet h2 { font-size: 28px; margin: 16px 0 0; } .sheet .lead { margin: 8px auto 0; max-width: 25em; color: var(--h-muted-fg); font-size: 16px; white-space: pre-line; overflow-wrap: anywhere; }
  .close { position: absolute; z-index: 1; top: 14px; right: 14px; width: 44px; height: 44px; }
  .go { display: flex; align-items: center; justify-content: center; width: 100%; min-height: 52px; margin-top: 22px; padding: 0 20px; border: 0; border-radius: 26px; background: var(--h-ember); color: var(--h-ember-fg); font-size: 17px; font-weight: 600; text-decoration: none; }
  .go.quiet { background: var(--h-secondary); color: var(--h-fg); margin-top: 10px; font-weight: 500; } .go:active { transform: scale(.985); }
  .sheet .link { min-height: 44px; margin-top: 8px; padding: 0 12px; }
  .did { list-style: none; margin: 22px auto 0; padding: 0; display: grid; gap: 10px; text-align: start; max-width: 22em; font-size: 15.5px; }
  .did li { display: grid; grid-template-columns: 22px 1fr; gap: 10px; align-items: start; animation: h-rise .3s both; } .did ha-icon { color: var(--h-sage); --mdc-icon-size: 20px; margin-top: 1px; }
  .spin { width: 16px; height: 16px; margin: 3px; border-radius: 50%; border: 2.5px solid var(--h-ember-soft); border-top-color: var(--h-ember); animation: turn .8s linear infinite; } @keyframes turn { to { transform: rotate(1turn); } }
  .turn { margin-top: 22px; padding: 20px 18px 18px; border-radius: 22px; background: var(--h-bg); border: 1px solid var(--h-border); text-align: start; animation: h-rise .3s both; }
  .turn .label { color: var(--h-ember); margin: 0 0 6px; } .turn h3 { margin: 0; font: 400 21px/1.25 var(--h-display); } .turn p { margin: 8px 0 0; font-size: 15.5px; white-space: pre-line; overflow-wrap: anywhere; }
  .turn .bad { color: var(--h-danger); font-weight: 500; } .turn .safe { display: flex; gap: 8px; font-size: 13px; color: var(--h-muted-fg); } .turn .safe ha-icon { --mdc-icon-size: 16px; margin-top: 1px; }
  .turn .go { margin-top: 16px; }
  .f { display: block; margin-top: 16px; font-size: 14px; font-weight: 600; } .f small { display: block; font-weight: 400; font-size: 13px; color: var(--h-muted-fg); margin-top: 5px; } .f small.bad { color: var(--h-danger); }
  .f input:not([type=checkbox]), .f select { display: block; width: 100%; min-height: 50px; margin-top: 6px; padding: 0 16px; border-radius: 16px; border: 1px solid var(--h-border); background: var(--h-card); color: var(--h-fg); font: inherit; font-size: 16px; font-weight: 400; outline: none; }
  .f input:focus, .f select:focus { border-color: var(--h-ember); } .f.check { display: flex; align-items: center; gap: 12px; min-height: 44px; } .f.check input { width: 22px; height: 22px; accent-color: var(--h-ember); }
  .pick { display: grid; gap: 10px; margin-top: 16px; } .pick button { min-height: 52px; border-radius: 18px; border: 1px solid var(--h-border); background: var(--h-card); font-size: 16px; font-weight: 500; padding: 8px 16px; } .pick button:hover { border-color: var(--h-ember); }
  .tick { width: 88px; height: 88px; border-radius: 50%; margin: 4px auto 0; display: grid; place-items: center; background: var(--h-sage-soft); color: var(--h-sage); animation: pop .45s cubic-bezier(.2,1.6,.4,1) both; } .tick ha-icon { --mdc-icon-size: 46px; } .tick.wait { background: var(--h-ember-soft); color: var(--h-ember); } @keyframes pop { from { transform: scale(.5); opacity: 0; } }
  .new { margin-top: 20px; text-align: start; display: grid; gap: 8px; } .new div { display: flex; align-items: center; gap: 12px; justify-content: space-between; min-height: 48px; padding: 4px 6px 4px 16px; border-radius: 18px; background: var(--h-bg); border: 1px solid var(--h-border); font-weight: 500; }
  .new span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .new select { flex: none; max-width: 50%; min-height: 40px; border: 0; border-radius: 14px; background: var(--h-secondary); color: var(--h-fg); font: inherit; font-size: 14px; padding: 0 10px; }
  @media (prefers-reduced-motion: reduce) { .tile, .did li, .turn, .tick, dialog[open], .spin { animation: none; transition: none; } }
`;

// The colour of a logo, from its own pixels: the strongest one that isn't white, black or grey.
const TINTS = new Map();
function tint(image, domain) {
  if (!TINTS.has(domain)) {
    let found = null;
    try {
      const canvas = document.createElement("canvas"), n = 24; canvas.width = n; canvas.height = n;
      const draw = canvas.getContext("2d", { willReadFrequently: true }); draw.drawImage(image, 0, 0, n, n);
      const p = draw.getImageData(0, 0, n, n).data; let r = 0, g = 0, b = 0, all = 0;
      for (let i = 0; i < p.length; i += 4) {
        const high = Math.max(p[i], p[i + 1], p[i + 2]), low = Math.min(p[i], p[i + 1], p[i + 2]), much = ((high - low) / 255) ** 2 * (p[i + 3] / 255);
        r += p[i] * much; g += p[i + 1] * much; b += p[i + 2] * much; all += much;
      }
      if (all > 4) found = `rgb(${Math.round(r / all)}, ${Math.round(g / all)}, ${Math.round(b / all)})`;
    } catch (e) { /* no colour to be had: it keeps the ember */ }
    TINTS.set(domain, found);
  }
  return TINTS.get(domain);
}

class ConsoleAddCard extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${TOKENS}${BASE}${STYLE}</style><div class="page">
      <div class="hero"><h1>What shall we <em>add</em>?</h1><p>Pick it, and I'll set it up. I'll only ask for what needs you.</p></div>
      <label class="find">${icon("magnify")}<input type="search" placeholder="Search by name or brand" aria-label="Search by name or brand" autocomplete="off" enterkeyhint="search"></label>
      <div class="list" aria-live="polite"><p class="none">One moment…</p></div></div>
      <dialog aria-labelledby="what"><button class="round close" data-act="close" aria-label="Close">${icon("close")}</button><div class="sheet"></div></dialog>`;
    this._list = root.querySelector(".list"); this._dialog = root.querySelector("dialog"); this._sheet = root.querySelector(".sheet"); this._box = root.querySelector(".find input");
    this._shown = MORE; this._text = "";
    root.addEventListener("click", (event) => { const at = event.target.closest("[data-act]"); if (at) this._act(at.dataset.act, at, event); });
    this._box.addEventListener("input", () => { this._text = this._box.value; this._shown = MORE; this._draw(); });
    this._dialog.addEventListener("cancel", (event) => { event.preventDefault(); this._close(); });
    this._dialog.addEventListener("click", (event) => { if (event.target === this._dialog) this._close(); });
    // Logos: shown once they've loaded, and they lend the tile their colour. Without one, its first letter stays.
    root.addEventListener("load", (event) => {
      const image = event.target; if (image.tagName !== "IMG") return;
      image.classList.add("in");
      const colour = tint(image, image.dataset.domain), on = image.closest(".tile, .sheet");
      if (colour && on) on.style.setProperty("--tint", colour);
    }, true);
    root.addEventListener("error", (event) => { if (event.target.tagName === "IMG") event.target.remove(); }, true);
  }

  static getStubConfig() { return {}; }
  setConfig() {}
  getCardSize() { return 12; }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    follow(this, hass);
    if (first && this.isConnected) this._load();
  }
  connectedCallback() { if (this._hass) this._load(); }
  disconnectedCallback() { this._listen(false); this._drop(); if (this._dialog.open) this._dialog.close(); }
  // While a sheet is open, know when the connection to the house comes back.
  _listen(on) {
    if (!this._hass) return;
    const line = this._hass.connection;
    this._back = this._back || (() => this._again());
    line.removeEventListener("ready", this._back);
    if (on) line.addEventListener("ready", this._back);
  }

  async _load() {
    if (this._loading) return;
    this._loading = true;
    try {
      const [catalog, brands] = await Promise.all([this._hass.callWS({ type: "console/catalog" }), this._hass.callWS({ type: "brands/access_token" }).catch(() => null)]);
      this._catalog = catalog; this._token = brands && brands.token;
      this._rows = new Map(catalog.all.map((row) => [row.domain, row]));
      this._draw();
      this._linked();
    } catch (e) { this._list.innerHTML = `<div class="none"><p>I couldn't load the list. Check the connection.</p><button class="pill strong" data-act="again">Try again</button></div>`; }
    this._loading = false;
  }

  // Opened from a button in the chat or on a phone: go on with that setup. A link never starts one: with none
  // going, it shows what it is and waits for a tap.
  async _linked() {
    const asked = new URLSearchParams(location.search), what = asked.get("setup"), row = what && this._rows.get(what);
    if (!row) return;
    history.replaceState(null, "", location.pathname);
    if (asked.get("at") && (await this._start({ at: asked.get("at"), resume: true }, row))) return;
    if (!(await this._start({ what, resume: true }, row))) this._about(row);
  }

  // --- the page -----------------------------------------------------------------------------------------

  _logo(domain, name) {
    const src = `/api/brands/integration/${encodeURIComponent(domain)}/icon.png${this._token ? `?token=${encodeURIComponent(this._token)}` : ""}`;
    return `<span class="logo" aria-hidden="true">${esc(letter(name))}<img loading="lazy" decoding="async" alt="" data-domain="${esc(domain)}" src="${esc(src)}"></span>`;
  }

  _tile(row, found) {
    const colour = TINTS.get(row.domain), sub = found ? found.device || "Ready to add" : this._catalog.how[row.how];
    const at = `data-domain="${esc(row.domain)}"${found ? ` data-flow="${esc(found.flow_id)}"` : ""}`;
    return `<div class="tile"${colour ? ` style="--tint:${colour}"` : ""}>${this._logo(row.domain, row.name)}
      <button class="t" data-act="about" ${at}>${esc(row.name)}</button><p class="h">${esc(sub)}</p>
      ${row.have && !found ? `<span class="have">${icon("check-circle")}In your house</span>` : this._catalog.is_admin && row.how !== "hand" ? `<button class="add" data-act="add" ${at} aria-label="Add ${esc(row.name)}">Add</button>` : ""}</div>`;
  }

  _draw() {
    const c = this._catalog; if (!c) return;
    const wanted = plain(this._text);
    if (wanted || this._everything) {
      const start = (r) => (plain(r.name).startsWith(wanted) ? 0 : 1) + (r.how === "hand" ? 2 : 0);
      const hits = c.all.filter((r) => (wanted ? plain(r.name).includes(wanted) || plain(r.domain).includes(wanted) : r.how !== "hand"));
      if (wanted) hits.sort((a, b) => start(a) - start(b) || a.name.length - b.name.length);
      const ask = `<button class="pill strong" data-act="ask">Ask me about it</button>`;
      this._list.innerHTML = hits.length
        ? `<div class="grid">${hits.slice(0, this._shown).map((r) => this._tile(r)).join("")}</div>${hits.length > this._shown ? `<div class="all"><button class="pill" data-act="more">Show more</button></div>` : ""}`
        : `<div class="none"><p>I don't know anything called “${esc(this._text.trim())}”. It may go by its maker's name, or work through another brand.</p>${ask}</div>`;
      return;
    }
    const found = c.found.map((f) => this._tile(this._rows.get(f.domain) || { domain: f.domain, name: f.name, how: "home" }, f));
    this._list.innerHTML = `${found.length ? `<section class="shelf found"><h2>Found in your house</h2><div class="row">${found.join("")}</div></section>` : ""}
      ${c.shelves.map((s) => `<section class="shelf"><h2>${esc(s.name)}</h2><div class="row">${s.domains.map((d) => this._tile(this._rows.get(d))).join("")}</div></section>`).join("")}
      <div class="all"><button class="pill" data-act="everything">See all ${c.all.filter((r) => r.how !== "hand").length}</button></div>`;
  }

  _act(what, at) {
    const row = at.dataset.domain && (this._rows.get(at.dataset.domain) || { domain: at.dataset.domain, name: at.dataset.domain, how: "home" });
    if (what === "again") this._load();
    else if (what === "more") { this._shown += MORE; this._draw(); }
    else if (what === "everything") { this._everything = true; this._draw(); this._box.scrollIntoView({ block: "start", behavior: "smooth" }); }
    else if (what === "about") this._about(row, at.dataset.flow);
    else if (what === "add" && row.how === "extra" && !at.dataset.yes) this._about(row); // an add-on is added from the sheet that says what it is
    else if (what === "add") this._start({ what: row.with ? row.name : row.domain, ...(at.dataset.flow ? { flow_id: at.dataset.flow } : {}), ...(row.extra ? { extra: row.extra } : {}) }, row);
    else if (what === "ask") { this._close(); go("/console-home/home"); }
    else if (what === "close") this._close();
    else if (what === "choose") this._answer({ choice: at.dataset.value });
    else if (what === "did") this._answer({});
    else if (what === "link") { this._close(); go(at.dataset.to); }
    else if (what === "remove") this._remove();
    else if (what === "relook") this._relook();
  }

  // --- the sheet ----------------------------------------------------------------------------------------

  _open(row, html) {
    const colour = TINTS.get(row.domain);
    this._row = row;
    this._sheet.style.setProperty("--tint", colour || "var(--h-ember)");
    this._sheet.innerHTML = html;
    if (!this._dialog.open) { this._dialog.showModal(); this._listen(true); }
    this._dialog.scrollTop = 0;
  }
  _head(row, lead) { return `${this._logo(row.domain, row.name)}<h2 id="what">${esc(row.name)}</h2>${lead ? `<p class="lead">${esc(lead)}</p>` : ""}`; }

  _about(row, flow) {
    const c = this._catalog, gives = c.gives[row.domain];
    const lead = row.have && !flow ? "It's already in your house." : gives || c.leads[row.how];
    const can = c.is_admin && row.how !== "hand";
    if (row.how === "extra") {
      this._open(row, `${this._head(row, row.ask)}${row.about ? `<p class="lead about">In its makers' words: ${esc(row.about)}</p>` : ""}
        ${can ? `<button class="go" data-act="add" data-yes="1" data-domain="${esc(row.domain)}">Yes, add it</button><button class="go quiet" data-act="close">Not now</button>` : `<p class="lead">Someone who manages this house can add it.</p>`}`);
      return;
    }
    this._open(row, `${this._head(row, lead)}
      ${can ? `<button class="go" data-act="add" data-domain="${esc(row.domain)}"${flow ? ` data-flow="${esc(flow)}"` : ""}>${row.have && !flow ? "Add another" : "Set it up"}</button>` : row.how === "hand" ? `<button class="go" data-act="ask">Ask Console</button>` : `<p class="lead">Someone who manages this house can add it.</p>`}`);
  }

  // Start a setup, or go on with one, and follow it to its end. True when there is one to follow.
  async _start(ask, row) {
    this._drop();
    const mine = (this._run = {}), waiting = !ask.resume;
    this._drawn = {};
    if (waiting) this._open(row, `${this._head(row)}<ul class="did" role="status"><li class="busy"><span class="spin"></span><span>Setting up ${esc(row.name)}.</span></li></ul>`);
    try {
      let any = null, told; const first = new Promise((done) => { told = done; });
      const show = (setup) => {
        if (this._run === mine && setup) { if (!any && ask.resume) this._open(row, ""); this._show(setup, row); }
        any = any || Boolean(setup); told();
      };
      const at = waiting ? { setup_id: (await this._post("", { language: this._hass.language, ...ask })).id } : ask.at ? { setup_id: ask.at } : { what: ask.what };
      mine.show = (setup) => { if (this._run === mine && setup) this._show(setup, row); };
      if (this._run !== mine) { this._hass.callWS({ type: "console/setup/stop", setup_id: at.setup_id }).catch(() => {}); return false; }
      const stop = await this._hass.connection.subscribeMessage(show, { type: "console/setup/follow", ...at }, { resubscribe: false });
      if (this._run !== mine) { stop().catch(() => {}); return any; }
      this._unfollow = stop;
      await first;
      return any;
    } catch (error) {
      if (this._run === mine && waiting) this._open(row, `${this._head(row, (error && error.message) || "That didn't start. Check the connection and try again.")}<button class="go" data-act="add" data-domain="${esc(row.domain)}">Try again</button>`);
      return false;
    }
  }

  // Over plain HTTP with the address this house is open at: some makers send the person back to it.
  async _post(path, body) {
    const reply = await this._hass.fetchWithAuth(`/api/console/setup${path}`, { method: "POST", headers: { "Content-Type": "application/json", "HA-Frontend-Base": location.origin }, body: JSON.stringify(body) });
    const said = await reply.json().catch(() => ({}));
    if (!reply.ok) throw new Error(said.message || "");
    return said;
  }

  _show(setup, row) {
    this._setup = setup;
    const now = setup.status === "working" || setup.status === "yours" ? "going" : setup.status;
    if (this._drawn.now !== now) {
      this._drawn = { now };
      if (now === "done") { this._done(setup, row); return; }
      if (now === "stopped") { this._stopped(setup, row); return; }
      this._sheet.innerHTML = `${this._head(row)}<ul class="did" role="status"></ul><div class="need"></div>`;
    } else if (now === "done") { return; }
    const did = this._sheet.querySelector(".did"), need = this._sheet.querySelector(".need"), working = setup.status === "working";
    // Lines are added, never redrawn, so each one arrives once.
    const wait = did.querySelector(".busy"); if (wait) wait.remove();
    const last = working ? setup.log.length - 1 : setup.log.length;
    for (let i = did.children.length; i < Math.max(last, 0); i += 1) did.insertAdjacentHTML("beforeend", `<li>${icon("check")}<span>${esc(setup.log[i].text)}</span></li>`);
    if (working && setup.log.length) did.insertAdjacentHTML("beforeend", `<li class="busy"><span class="spin"></span><span>${esc(setup.log[last].text)}</span></li>`);
    const key = `${setup.turn} ${JSON.stringify(setup.ask)}`; // the same question asked again is a new one: its buttons work again
    if (this._drawn.ask !== key) { this._drawn.ask = key; need.innerHTML = setup.ask ? this._need(setup.ask) : ""; this._ready(need); }
  }

  _need(ask) {
    const links = (ask.links || []).map((u, i) => `<a class="go${ask.kind === "wait" && !i ? "" : " quiet"}" href="${esc(u)}" target="_blank" rel="noopener noreferrer">Open ${esc(new URL(u).hostname.replace(/^www\./, ""))}</a>`).join("");
    const bad = ask.error ? `<p class="bad" role="alert">${esc(ask.error)}</p>` : "";
    const top = `<p class="label">Your turn</p><h3>${esc(ask.title)}</h3>${ask.text ? `<p>${esc(ask.text)}</p>` : ""}${bad}`;
    if (ask.kind === "sign_in") return `<div class="turn">${top}<a class="go" href="${esc(ask.link)}" target="_blank" rel="noopener">${esc(ask.label)}</a></div>`;
    if (ask.kind === "wait") return `<div class="turn">${top}${links}<p class="safe"><span class="spin"></span>I'll carry on as soon as it's done.</p></div>`;
    if (ask.kind === "do") return `<div class="turn">${top}${links}<button class="go" data-act="did">${esc(ask.label)}</button></div>`;
    if (ask.kind === "choose") return `<div class="turn">${top}<div class="pick">${ask.options.map((o) => `<button data-act="choose" data-value="${esc(o.value)}">${esc(o.label)}</button>`).join("")}</div></div>`;
    const again = ask.again ? `<button class="go quiet" type="button" data-act="relook">${esc(this._catalog.look_again)}</button>` : "";
    return `<form class="turn" novalidate>${top}${links}${ask.fields.map((f, i) => this._field(f, i)).join("")}
      ${ask.secret ? `<p class="safe">${icon("lock-outline")}<span>This goes straight into your own house's setup. The AI never sees it.</span></p>` : ""}<button class="go" type="submit">${esc(ask.label)}</button>${again}</form>`;
  }

  _field(f, i) {
    const name = `name="f${i}"`, help = f.error ? `<small class="bad">${esc(f.error)}</small>` : f.help ? `<small>${esc(f.help)}</small>` : "", label = `${esc(f.label)}${f.required ? "" : ` <span class="soft">(optional)</span>`}`;
    if (f.kind === "boolean") return `<label class="f check"><input type="checkbox" ${name}${f.value ? " checked" : ""}><span>${label}${help}</span></label>`;
    if (f.kind === "select" || f.kind === "many") return `<label class="f">${label}<select ${name}${f.kind === "many" ? " multiple size=4" : ""}>${f.kind === "select" && f.value === undefined ? `<option value="">Choose…</option>` : ""}${(f.options || []).map((o) => `<option value="${esc(o.value)}"${String(f.value) === String(o.value) || (Array.isArray(f.value) && f.value.includes(o.value)) ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>${help}</label>`;
    const code = /code|pin|otp|2fa/i.test(f.name), mail = /mail/i.test(f.name) || /mail/i.test(f.label);
    const kind = f.kind === "password" ? `type="password" autocomplete="current-password"` : code ? `type="text" inputmode="${/pin|2fa|otp/i.test(f.name) ? "numeric" : "text"}" autocomplete="one-time-code"` : f.kind === "number" ? `type="text" inputmode="decimal"` : mail ? `type="email" autocomplete="username"` : /user/i.test(f.name) ? `type="text" autocomplete="username"` : `type="text" autocomplete="off"`;
    return `<label class="f">${label}<input ${name} ${kind} autocapitalize="none" spellcheck="false" value="${esc(f.value ?? "")}">${help}</label>`;
  }

  _ready(need) {
    const form = need.querySelector("form");
    if (!form) return;
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const fields = this._setup.ask.fields, values = {}; let missing = null;
      fields.forEach((f, i) => {
        const at = form.elements[`f${i}`];
        const value = f.kind === "boolean" ? at.checked : f.kind === "many" ? [...at.selectedOptions].map((o) => o.value) : at.value;
        if (value === "" || value === undefined) { if (f.required && !missing) missing = at; } else values[f.name] = value;
      });
      if (missing) { missing.focus(); missing.style.borderColor = "var(--h-danger)"; return; }
      this._answer(values);
    });
    const first = form.querySelector("input:not([type=checkbox]), select");
    if (first && matchMedia("(pointer: fine)").matches) first.focus();
  }

  async _answer(values) {
    const setup = this._setup, run = this._run, need = this._sheet.querySelector(".need");
    for (const button of need.querySelectorAll("button")) button.disabled = true;
    try {
      const now = await this._post(`/${setup.id}`, values);
      if (run && run.show && this._setup === setup) run.show(now); // in case the live line dropped meanwhile
    } catch (error) {
      for (const button of need.querySelectorAll("button")) button.disabled = false;
      const say = need.querySelector(".bad") || need.querySelector(".turn").appendChild(Object.assign(document.createElement("p"), { className: "bad" }));
      say.textContent = error.message || "That didn't go through. Try it once more.";
    }
  }

  _done(setup, row) {
    const r = setup.result, rooms = (now) => `<option value="">Which room?</option>${r.rooms.map((a) => `<option value="${esc(a.id)}"${a.id === now ? " selected" : ""}>${esc(a.name)}</option>`).join("")}`;
    const news = r.rooms.length ? r.devices.map((d) => `<div><span>${esc(d.name)}</span><select data-device="${esc(d.id)}" aria-label="Room for ${esc(d.name)}">${rooms(d.room)}</select></div>`).join("") : "";
    this._sheet.innerHTML = `<div class="tick${r.working ? "" : " wait"}">${icon(r.working ? "check" : "timer-sand")}</div><h2 id="what">${esc(row.name)}</h2><p class="lead" role="status">${esc(r.says)}</p>
      ${news ? `<div class="new">${news}</div>` : ""}<button class="go" data-act="close">Done</button><button class="link" data-act="remove">Take it out again</button>`;
    this._sheet.querySelectorAll("select").forEach((at) => at.addEventListener("change", () => {
      if (at.value) this._hass.callWS({ type: "console/setup/room", setup_id: setup.id, device_id: at.dataset.device, area_id: at.value }).catch(() => { at.value = ""; });
    }));
    this._changed = true;
  }

  _stopped(setup, row) {
    const r = setup.result, out = r.link && /^https?:/.test(r.link);
    this._sheet.innerHTML = `${this._head(row, r.why)}
      ${r.link ? (out ? `<a class="go" href="${esc(r.link)}" target="_blank" rel="noopener noreferrer">${esc(r.label)}</a>` : `<button class="go" data-act="link" data-to="${esc(r.link)}">${esc(r.label)}</button>`) : `<button class="go" data-act="add" data-yes="1" data-domain="${esc(row.domain)}">Try again</button>`}
      <button class="go quiet" data-act="ask">Ask Console</button>`;
    this._setup = null;
  }

  async _remove() {
    const done = await this._hass.callWS({ type: "console/setup/remove", setup_id: this._setup.id }).catch(() => ({}));
    if (done.ok) { this._changed = true; this._close(); } else this._sheet.querySelector(".lead").textContent = "I couldn't take it out. Try again in a moment.";
  }

  // Look for it on the network again: a fresh start, which begins with anything found since.
  async _relook() {
    const setup = this._setup, row = this._row;
    this._drop();
    await this._hass.callWS({ type: "console/setup/stop", setup_id: setup.id }).catch(() => {});
    this._start({ what: row.with ? row.name : row.domain }, row);
  }

  // A phone that slept or changed networks lost its live line: pick the setup up where it is now.
  async _again() {
    const setup = this._setup, run = this._run;
    if (!setup || !run || !run.show || !(setup.status === "working" || setup.status === "yours")) return;
    try {
      const stop = await this._hass.connection.subscribeMessage((now) => {
        if (now) run.show(now);
        else if (this._run === run) this._stopped({ result: { why: "That setup is over. Look in your house for it, or start it again." } }, this._row);
      }, { type: "console/setup/follow", setup_id: setup.id }, { resubscribe: false });
      if (this._run === run) this._unfollow = stop; else stop().catch(() => {});
    } catch (error) { /* the next reconnect tries again */ }
  }

  _drop() { this._run = null; if (this._unfollow) { this._unfollow().catch(() => {}); this._unfollow = null; } }

  // Closing the sheet stops a setup that's still going: nobody comes back to half a setup they waved away.
  _close() {
    const setup = this._setup;
    this._drop();
    if (setup && (setup.status === "working" || setup.status === "yours")) this._hass.callWS({ type: "console/setup/stop", setup_id: setup.id }).catch(() => {});
    this._setup = null;
    this._listen(false);
    if (this._dialog.open) this._dialog.close();
    this._sheet.innerHTML = "";
    if (this._changed || setup) { this._changed = false; this._load(); }
  }
}

register("console-add-card", ConsoleAddCard, "Console add", "Everything there is to add, set up by Console.");
