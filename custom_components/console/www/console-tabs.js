// Console settings and Music as tabs of Home, beside Console, Home and Add (owner, 2027-01-01: "all in the same
// menu rather than two"). Each is the page it always was (console-panel.js, console-music-panel.js), without its own
// title bar, and its file is fetched when its tab is first opened. A tab that's left lets its page go, and coming
// back starts a new one: Music's sign-in is good for one opening.
import { follow, register, TOKENS } from "./console-hearth.js";

const STYLE = `${TOKENS}
  :host { display: block; }
  p { margin: 48px auto; max-width: 520px; padding: 0 24px; line-height: 22px; text-align: center; font-family: var(--h-sans); color: var(--h-muted-fg); }
`;
const LOST = "This page didn't load. Check your connection, then open this tab again.";

class TabCard extends HTMLElement {
  constructor() { super(); this.attachShadow({ mode: "open" }); this._page = null; }
  setConfig() {}
  getCardSize() { return 12; }
  set hass(hass) {
    this._hass = hass;
    follow(this, hass);
    if (this._page) this._page.hass = hass; else this._open();
  }
  connectedCallback() { this._open(); }
  disconnectedCallback() { this._page = null; this.shadowRoot.innerHTML = ""; }

  async _open() {
    if (!this.isConnected || !this._hass) return;
    const [tag, load] = this.page();
    try { await load(); } catch (error) {
      if (!this._page) this.shadowRoot.innerHTML = `<style>${STYLE}</style><p role="alert">${LOST}</p>`;
      return;
    }
    if (!this.isConnected || this._page) return; // left, or opened by another call, while the file came
    const page = this._page = document.createElement(tag);
    page.toggleAttribute("tab", true);
    page.panel = { config: this.words() };
    page.hass = this._hass;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>`;
    this.shadowRoot.appendChild(page);
  }

  words() { return {}; }
}

class ConsoleSettingsCard extends TabCard {
  page() { return ["console-panel", () => import("./console-panel.js")]; }
}

class ConsoleMusicCard extends TabCard {
  page() { return ["console-music-panel", () => import("./console-music-panel.js")]; }
  // Its sentences come from wording.py, with the page's own registration (__init__.py).
  words() {
    const { title, words } = ((this._hass.panels || {})["console-music"] || {}).config || {};
    return { title, words };
  }
}

register("console-settings-card", ConsoleSettingsCard, "Console settings", "Your profile, plan, AI features and the rest.");
register("console-music-card", ConsoleMusicCard, "Console music", "Music Assistant's own app, for the people who manage the house.");
