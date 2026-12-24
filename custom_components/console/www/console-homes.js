// The home you're in, by name, and the way to your others (owner, 2026-12-24: "simply switch between
// profiles for different homes", with Console's page of your homes never buried). A button at the top of
// Console's two screens; a tap lists the homes.
//
// Which homes a person has is Console's site's to know, not this house's. Opened through the site, this
// asks it, and switching is the site's own form: its answer clears what Home Assistant kept in this
// browser for the house being left. Opened at home on the box's own address, there is no site underneath
// to ask, so the list is one link to it. A house that isn't linked to the site draws nothing.
import { esc, fonts, icon, TOKENS } from "./console-hearth.js";

let site = null;   // asked once per page: Console's site, or "" for a house that isn't linked to it
const siteOf = (hass) => (site = site || hass.callWS({ type: "console/status" }).then((s) => s.site || "").catch(() => { site = null; return ""; }));

class ConsoleHomes extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._open = false; this._site = ""; this._name = ""; this._homes = null; this._why = "";
    this.shadowRoot.addEventListener("click", (event) => {
      const at = event.target.closest("button");
      if (at && at.dataset.to) this._switch(at.dataset.to);
      else if (at) this._show(!this._open);
    });
    this.addEventListener("keydown", (event) => { if (event.key === "Escape" && this._open) { event.stopPropagation(); this._show(false); this.shadowRoot.querySelector("button").focus(); } });
    this._away = (event) => { if (this._open && !event.composedPath().includes(this)) this._show(false); };
  }
  connectedCallback() {
    if (Object.hasOwn(this, "hass")) { const early = this.hass; delete this.hass; this.hass = early; }   // set before this was defined
    fonts();
    document.addEventListener("pointerdown", this._away);
  }
  disconnectedCallback() { document.removeEventListener("pointerdown", this._away); }

  set hass(hass) {
    const dark = Boolean(hass.themes && hass.themes.darkMode), name = (hass.config && hass.config.location_name) || "Home";
    if (dark !== this.hasAttribute("dark")) this.toggleAttribute("dark", dark);
    if (!this._asked) { this._asked = true; siteOf(hass).then((found) => { this._site = found; this._draw(); }); }
    if (name !== this._name) { this._name = name; this._draw(); }
  }

  get _through() { return location.origin === this._site; }

  async _show(open) {
    this._open = open; this._why = "";
    this._draw();
    if (!open || !this._through) return;
    try {
      const answer = await fetch("/_console/houses", { cache: "no-store" });
      if (answer.ok) this._homes = (await answer.json()).houses.filter((home) => !home.ended);
      else if (answer.status !== 401) throw new Error();   // 401: the phone app, which never signed in to the site
    } catch (e) { this._why = "Couldn't list your homes just now."; }
    if (this._open) this._draw();
  }

  _switch(id) {
    const form = document.createElement("form");
    form.method = "post"; form.action = "/_console/switch"; form.hidden = true;
    for (const [name, value] of [["to", id], ["next", "/"]]) { const field = document.createElement("input"); field.name = name; field.value = value; form.append(field); }
    document.body.append(form);
    form.submit();
  }

  _draw() {
    const root = this.shadowRoot, held = root.activeElement && root.activeElement.dataset.k;
    if (!this._site) { root.innerHTML = ""; return; }
    const others = (this._homes || []).filter((home) => !home.current);
    // The page of your homes needs the browser's own sign-in, so from the box's address it's a tab of its own.
    const signedIn = this._through && this._homes;
    const list = this._open ? `<div class="list" id="list">
        ${others.map((home) => `<button type="button" data-to="${esc(home.id)}" data-k="${esc(home.id)}"><span class="face" aria-hidden="true">${esc((home.name.trim()[0] || "·").toUpperCase())}</span><span class="txt">${esc(home.name)}${home.connected ? "" : "<small>Not connected</small>"}</span></button>`).join("")}
        ${this._why ? `<p role="status">${esc(this._why)}</p>` : ""}
        <a href="${esc(this._site)}/_console/" data-k="all" ${signedIn ? "" : `target="_blank" rel="noopener"`}><span class="face plain">${icon("home-group")}</span><span class="txt">Your homes<small>Switch, invite people, settings</small></span></a>
      </div>` : "";
    root.innerHTML = `<style>${TOKENS}
      :host { position: relative; min-width: 0; font-size: 14px; }
      * { box-sizing: border-box; }
      button, a { font: inherit; color: inherit; cursor: pointer; text-decoration: none; }
      .now { display: flex; align-items: center; gap: 6px; max-width: 100%; min-height: 44px; padding: 0 10px; border: 0; border-radius: 12px; background: none; font-weight: 500; }
      .now:hover, .now[aria-expanded="true"] { background: var(--h-secondary); }
      .now span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      @media (max-width: 480px) { :host([small]) .now span { display: none; } }
      ha-icon { --mdc-icon-size: 18px; display: inline-flex; flex: none; color: var(--h-muted-fg); }
      .now ha-icon:first-child { color: var(--h-ember); }
      .list { position: absolute; z-index: 5; top: calc(100% + 4px); left: 0; width: max-content; min-width: 240px; max-width: min(320px, calc(100vw - 32px)); padding: 6px; border: 1px solid var(--h-border); border-radius: var(--h-radius); background: var(--h-card); box-shadow: var(--h-lift); }
      .list button, .list a { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 52px; padding: 6px 10px; border: 0; border-radius: 16px; background: none; font-size: 15px; font-weight: 500; text-align: left; }
      .list button:hover, .list a:hover { background: var(--h-muted); }
      .list p { margin: 0; padding: 8px 10px; color: var(--h-muted-fg); }
      .face { flex: none; display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--h-ember-soft); font: 400 17px/1 var(--h-display); }
      .face.plain { background: var(--h-muted); }
      .txt { min-width: 0; overflow-wrap: anywhere; line-height: 1.25; }
      small { display: block; font-size: 12.5px; font-weight: 400; color: var(--h-muted-fg); }
      :focus-visible { outline: 2px solid var(--h-ember); outline-offset: -2px; }
    </style><button class="now" type="button" data-k="now" aria-expanded="${this._open}" aria-label="${esc(this._name)}: your homes">${icon("home")}<span>${esc(this._name)}</span>${icon("chevron-down")}</button>${list}`;
    const again = held && root.querySelector(`[data-k="${CSS.escape(held)}"]`);
    if (again) again.focus({ preventScroll: true });
  }
}

// Registered again if Home Assistant's own registry replaced the first (console-hearth.js, register).
const define = () => { if (!customElements.get("console-homes")) try { customElements.define("console-homes", class extends ConsoleHomes {}); } catch (e) { /* another copy got there first */ } };
define();
for (const wait of [300, 1000, 2500, 6000, 15000]) setTimeout(define, wait);
