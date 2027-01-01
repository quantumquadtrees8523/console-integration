// Music, a tab of Home (console-tabs.js; music_app.py): Music Assistant's own app, relayed by Home Assistant at
// /console_music/, signed in with the Home Assistant login. The words come from wording.py (panel config).
// While the house's music has no Spotify account, a strip offers the one thing to do: Connect Spotify, which
// opens Console's own setup of it on the Add tab (music_spotify.py).
const MA_TOKEN = "ma_access_token"; // where Music Assistant's app keeps its sign-in (same origin, through the relay)

function heldToken(raw) {
  if (!raw) return null;
  try {
    const exp = Number(JSON.parse(atob(raw.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).exp || 0);
    return exp && exp * 1000 < Date.now() ? null : raw;
  } catch (e) {
    return raw;
  }
}

import { PAGE, PAGE_AFTER, follow, toTab } from "./console-hearth.js";

const STYLE = PAGE + `
  :host { display: flex; flex-direction: column; height: 100vh; background: var(--primary-background-color); color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  header { display: flex; align-items: center; height: 56px; padding: 0 12px; gap: 12px; flex: none; background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); font-size: 20px; }
  header button { background: none; border: 0; color: inherit; cursor: pointer; padding: 8px; font: inherit; line-height: 1; }
  header #menu { display: none; }
  :host([narrow]) header #menu.can { display: block; }
  iframe { flex: 1; width: 100%; border: 0; min-height: 0; background: #181818; }
  .strip { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 10px 16px; border-bottom: 1px solid var(--divider-color); background: var(--card-background-color); font-size: 14px; }
  .strip p { margin: 0; flex: 1; min-width: 240px; line-height: 20px; }
  .bad { color: var(--error-color, #db4437); }
  .center { margin: 48px auto; max-width: 520px; padding: 0 24px; line-height: 22px; }
  button.act { font: inherit; font-size: 14px; padding: 7px 14px; border-radius: 18px; border: 1px solid var(--divider-color); background: none; color: var(--primary-color); cursor: pointer; }
  button.act[disabled] { opacity: .5; cursor: default; }
  :host([tab]) { height: calc(100vh - var(--header-height, 56px) - env(safe-area-inset-top, 0px)); height: calc(100dvh - var(--header-height, 56px) - env(safe-area-inset-top, 0px)); }
  :host([tab]) header { display: none; }
` + PAGE_AFTER;

class ConsoleMusicPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._phase = "loading";
    this._src = "";
    this._haLogin = true;
    this._spotify = null; // false: the house's music has no Spotify account yet
    this._note = "";
    this._linking = false;
    this._started = false;
  }

  set hass(hass) {
    this._hass = hass;
    follow(this, hass);
    this._start();
  }

  // Once it has both, in whichever order they came: a page on its way to its tab opens nothing.
  _start() {
    if (this._started || !this._hass || !this._words || this._away) return;
    this._started = true;
    this._open();
    this._hass.callWS({ type: "console/metrics/seen", screen: "music_panel" }).catch(() => {});
  }

  set narrow(narrow) { this.toggleAttribute("narrow", !!narrow); }

  set panel(panel) {
    this._words = (panel && panel.config && panel.config.words) || {};
    this._title = (panel && panel.config && panel.config.title) || "Music";
    this._away = toTab(panel);
    this._render();
    this._start();
  }

  _w(key) { return (this._words || {})[key] || key; }

  async _post(path, body) {
    const r = await this._hass.fetchWithAuth(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
    return d;
  }

  _show(path, code) {
    // A fresh src each time, so the app reloads with the new sign-in.
    this._src = `${path}?${code ? `code=${encodeURIComponent(code)}&` : ""}t=${Date.now()}`;
    this._phase = "ready";
  }

  async _open() {
    this._phase = "loading";
    this._render();
    try {
      const held = heldToken(localStorage.getItem(MA_TOKEN)); // the box checks it: it may be from before the box was set up again
      const s = await this._post("/api/console/music/session", held ? { held } : { fresh: true });
      if (!s.up) this._phase = "down";
      else { this._haLogin = !!s.ha_login; this._spotify = s.spotify; this._show(s.path || "/console_music/", s.code); }
    } catch (e) {
      this._note = e.message || String(e);
      this._phase = "error";
    }
    this._render();
  }

  async _link() {
    const token = heldToken(localStorage.getItem(MA_TOKEN));
    if (!token) { this._note = this._w("sign_in_first"); this._render(); return; }
    this._linking = true;
    this._note = "";
    this._render();
    try {
      const s = await this._post("/api/console/music/link", { ma_token: token });
      this._haLogin = true;
      this._show("/console_music/", s.code);
    } catch (e) {
      this._note = e.message || String(e);
    }
    this._linking = false;
    this._render();
  }

  _render() {
    const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
    // Only where Home has no Music tab (a dashboard edited by hand): the way out is back to Home. Someone who
    // turned the sidebar back on in their profile keeps its button on a phone.
    const menu = this._hass && this._hass.dockedSidebar !== "always_hidden";
    const header = `<header><button id="back" aria-label="${esc(this._w("back"))}" title="${esc(this._w("back"))}">←</button><button id="menu" class="${menu ? "can" : ""}" aria-label="Menu">☰</button>${esc(this._title || "Music")}</header>`;
    let body;
    if (this._phase === "loading") body = `<p class="center">${esc(this._w("opening"))}</p>`;
    else if (this._phase === "down") body = `<div class="center"><p>${esc(this._w("down"))}</p><button class="act" id="retry">${esc(this._w("retry"))}</button></div>`;
    else if (this._phase === "error") body = `<div class="center"><p>${esc(this._w("failed"))} ${esc(this._note)}</p><button class="act" id="retry">${esc(this._w("retry"))}</button></div>`;
    else {
      const strip = !this._haLogin ? `<div class="strip"><p>${esc(this._w("link"))}${this._note ? `<br><span class="bad">${esc(this._note)}</span>` : ""}</p>
        <button class="act" id="link" ${this._linking ? "disabled" : ""}>${esc(this._linking ? this._w("linking") : this._w("link_button"))}</button></div>`
        : this._spotify === false ? `<div class="strip"><p>${esc(this._w("spotify"))}</p><button class="act" id="spotify">${esc(this._w("spotify_button"))}</button></div>` : "";
      const frame = this.shadowRoot.querySelector("iframe");
      if (frame && frame.getAttribute("src") === this._src) {
        // Keep the running app: only the strip changes.
        const old = this.shadowRoot.querySelector(".strip");
        if (old) old.remove();
        if (strip) frame.insertAdjacentHTML("beforebegin", strip);
        this._wire();
        return;
      }
      body = `${strip}<iframe title="Music Assistant" allow="autoplay; fullscreen" src="${esc(this._src)}"></iframe>`;
    }
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>${header}${body}`;
    this._wire();
  }

  _wire() {
    const on = (id, fn) => { const el = this.shadowRoot.getElementById(id); if (el) el.onclick = fn; };
    on("retry", () => this._open());
    on("link", () => this._link());
    on("spotify", () => { history.pushState(null, "", "/console-home/add?setup=spotify"); window.dispatchEvent(new CustomEvent("location-changed", { bubbles: true, composed: true })); });
    on("menu", () => this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true })));
    on("back", () => { history.pushState(null, "", "/console-home/house"); window.dispatchEvent(new CustomEvent("location-changed", { bubbles: true, composed: true })); });
  }
}

if (!customElements.get("console-music-panel")) customElements.define("console-music-panel", ConsoleMusicPanel);
