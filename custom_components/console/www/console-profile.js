// Your profile, the first tab of Console settings (owner, 2026-12-25: "let's move all of this into a singular profile
// page"): who you are in this home, what you're signed in on, your voice, what's kept of your chats, your password, and
// how Home Assistant looks to you. Everything here is the signed-in person's own; nobody sees anybody else's.
//
// Browsers signed in through Console's site are the site's to know and to end. Opened through the site, this asks it (its
// list has the house's devices in it too). Opened at the box's own address it shows what the house knows, and sends the
// person to the site for those.
import { TOKENS, BASE, esc, icon, follow } from "./console-hearth.js";

const ROLES = { owner: "Owner", admin: "Admin", member: "Member", guest: "Guest" };
const KINDS = { phone: "Home Assistant app", app: "Home Assistant app", agent: "An app or agent", key: "A long-lived access token", browser: "Browser" };
const ICONS = { phone: "cellphone", app: "cellphone", agent: "puzzle-outline", key: "key-outline", browser: "web" };
const CLOCKS = [["language", "Automatic"], ["12", "12-hour"], ["24", "24-hour"]];
const LOOKS = [["auto", "Automatic"], ["light", "Light"], ["dark", "Dark"]];
const day = (iso) => new Date(iso).toLocaleDateString(undefined, { month: "long", day: "numeric" });
const WHY = { invalid_credentials: "That isn't your current password.", invalid_current_password: "That isn't your current password." };

const STYLE = `
  :host { background: none; }
  .surface { margin-bottom: 14px; }
  .surface h2 { margin: 0 0 6px; }
  .surface p { margin: 0 0 10px; }
  .surface p:last-child { margin-bottom: 0; }
  .who { display: flex; align-items: center; gap: 16px; }
  .face { flex: none; display: grid; place-items: center; width: 60px; height: 60px; border-radius: 50%; background: var(--h-ember-soft); font: 400 27px/1 var(--h-display); }
  .who h2 { font-size: 26px; overflow-wrap: anywhere; }
  .tag { display: inline-block; padding: 2px 10px; border-radius: 999px; background: var(--h-secondary); font-size: 12.5px; font-weight: 500; white-space: nowrap; }
  .tag.now { background: var(--h-sage-soft); }
  .device { display: flex; align-items: center; gap: 12px; padding: 12px 0; border-top: 1px solid var(--h-border); flex-wrap: wrap; }
  .device:first-child { border-top: 0; }
  .device .txt { flex: 1 1 150px; min-width: 0; overflow-wrap: anywhere; }
  .device .name, .device .sub { white-space: normal; }
  .ask { flex-basis: 100%; }
  .buttons { display: flex; gap: 8px; flex-wrap: wrap; }
  .pill { min-height: 40px; }
  .pill.quiet { background: none; box-shadow: inset 0 0 0 1px var(--h-border); }
  a { color: var(--h-fg); }
  form { display: grid; gap: 10px; max-width: 340px; }
  label { display: grid; gap: 4px; font-size: 13.5px; color: var(--h-muted-fg); }
  input, select { font: inherit; font-size: 16px; min-height: 44px; padding: 8px 12px; border: 1px solid var(--h-border); border-radius: 14px; background: var(--h-bg); color: var(--h-fg); width: 100%; }
  form .pill { justify-self: start; }
  .choice { display: flex; align-items: center; justify-content: space-between; gap: 10px 16px; padding: 10px 0; border-top: 1px solid var(--h-border); flex-wrap: wrap; }
  .choice:first-of-type { border-top: 0; }
  .choice select { width: auto; max-width: 100%; }
  .seg button { min-height: 38px; }
  [role=status]:empty { display: none; }`;

class ConsoleProfile extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `<style>${TOKENS}${BASE}${STYLE}</style>
      ${["who", "devices", "voice", "chats", "sharing", "password", "looks", "out"].map((part) => `<section class="surface" id="${part}" hidden></section>`).join("")}
      <p class="soft" id="wait" role="status">Reading…</p>`;
    this._me = null; this._listed = null; this._asking = ""; this._said = {}; this._drawn = {};
    const root = this.shadowRoot;
    root.addEventListener("click", (event) => { const at = event.target.closest("[data-act]"); if (at && !at.disabled) this._act(at.dataset.act, at); });
    root.addEventListener("submit", (event) => { event.preventDefault(); this._act("password", event.target); });
    root.addEventListener("change", (event) => { if (event.target.id === "language") this._tell("hass-language-select", event.target.value); });
  }
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    follow(this, hass);
    if (first) this._load(); else if (this._me) this._looks();
  }

  async _load() {
    try {
      this._me = await this._hass.callWS({ type: "console/profile" });
      this._listed = await this._fromSite();
      this._put("wait", "");
      this._draw();
      if (location.hash === "#voice" && !this._shown) this._part("voice").scrollIntoView({ block: "center" });
      this._shown = true;
    } catch (error) { this._put("wait", `Your profile didn't load. ${esc((error && error.message) || "")} <button class="link" data-act="again">Try again</button>`); }
  }

  // What you're signed in on, as Console's site knows it. Null: not opened through the site, or this browser has no
  // sign-in of its own there (the phone app), so the house's own list is the one to show.
  async _fromSite() {
    if (!this._me.site || location.origin !== this._me.site) return null;
    try {
      const answer = await fetch("/_console/people/me/devices", { cache: "no-store" });
      const got = answer.ok ? await answer.json() : null;
      return got && got.house === "ok" ? got.devices.map((one) => ({ ...one, kept: one.here ? "here" : null })) : null;
    } catch (error) { return null; }
  }

  _part(name) { return this.shadowRoot.getElementById(name); }
  _put(part, html) {
    if (this._drawn[part] === html) return;
    this._drawn[part] = html;
    const at = this._part(part);
    at.innerHTML = html; at.hidden = !html;
  }
  _tell(name, detail) { this.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, composed: true })); }   // Home Assistant's own page saves its choices this way
  _status(part) { return `<p class="soft" role="status">${esc(this._said[part] || "")}</p>`; }
  // Nothing ends on one tap: the button asks first, in place.
  _sure(act, id, words, yes) {
    return `<div class="ask"><p>${esc(words)}</p><div class="buttons"><button class="pill danger" data-act="${act}" data-id="${esc(id)}">${esc(yes)}</button><button class="pill quiet" data-act="keep">Keep it</button></div></div>`;
  }

  _device(one) {
    const name = one.name || KINDS[one.kind];
    const others = one.also.length ? ` ${one.also.join(" and ")} will be signed out too: Home Assistant can't tell the two apart.` : "";
    const words = { relay: "How Console's site reaches this home. It has to stay.", site: "Opened through Console's site", together: "Signing it out would sign out the one you're using too" }[one.kept]
      || [one.name && KINDS[one.kind], one.seen && `last used ${day(one.seen)}`].filter(Boolean).join(", ");
    const right = one.kept === "here" ? `<span class="tag now">This one</span>`
      : one.kept === "site" ? `<a href="${esc(this._me.site)}/console#profile" target="_blank" rel="noopener">See it there</a>`
      : one.kept || this._asking === one.id ? "" : `<button class="pill" data-act="ask" data-id="${esc(one.id)}" aria-label="Sign out ${esc(name)}">Sign out</button>`;
    return `<div class="device"><span class="badge">${icon(ICONS[one.kind] || "devices")}</span><span class="txt"><span class="name">${esc(name)}</span><span class="sub">${esc(words)}</span></span>${right}
      ${this._asking === one.id ? this._sure("end", one.id, one.kind === "key" ? `Whatever uses “${name}” stops working in this home.` : `${name} will have to sign in again to use this home.${others}`, `Sign out ${name}`) : ""}</div>`;
  }

  _draw() {
    const me = this._me, devices = this._listed || me.devices, name = me.name || "You";
    this._put("who", `<div class="who"><span class="face" aria-hidden="true">${esc(([...name.trim()][0] || "·").toUpperCase())}</span><div><h2>${esc(name)}</h2><span class="tag">${ROLES[me.role]}</span></div></div>
      <p class="soft" style="margin-top:12px">${esc(me.words)}</p>`);
    this._put("devices", `<h2>Signed in on</h2>${devices.length ? `<div>${devices.map((one) => this._device(one)).join("")}</div>` : `<p class="soft">Nothing else is signed in.</p>`}${this._status("devices")}`);
    const voice = me.voice;
    this._put("voice", `<h2>Your voice</h2>${voice.made
      ? `<p>Only you are listened to.</p><p class="soft">When you talk to Console on your account it checks, on this box, that it's you. Other people and the television are left alone, and what they say doesn't leave the house. Learned ${day(voice.made)}. It's a filter, not a lock: a good recording of you could pass, so anything that asks for your yes still asks.</p>
        ${this._asking === "voice" ? this._sure("voice-forget", "", "Console goes back to listening to anyone who talks on your account.", "Forget my voice") : `<div class="buttons"><button class="pill" data-act="voice-learn">Teach it again</button><button class="pill quiet" data-act="ask" data-id="voice">Forget my voice</button></div>`}`
      : `<p class="soft">Teach Console your voice and it listens only to you when you talk to it on your account, however many people are in the room. It takes about half a minute. What your voice is like stays on this box as numbers; the recording isn't kept.</p>
        ${voice.available ? `<div class="buttons"><button class="pill strong" data-act="voice-learn">Teach Console my voice</button></div>` : `<p class="soft">This Home Assistant can't compare voices: a part it needs isn't installed.</p>`}`}${this._status("voice")}`);
    const n = me.chat_messages;
    this._put("chats", `<h2>What you've asked</h2>
      <p class="soft">Your chats are kept on this box, each with the work behind Console's replies, ${me.sharing && me.sharing.on ? "and you share new ones with Console's operator (below)" : "and only you see them"}. ${n ? `There ${n === 1 ? "is 1 message" : `are ${n} messages`} in them. The newest 200 chats are kept.` : "There are none right now."}</p>
      ${!n ? "" : this._asking === "chats" ? this._sure("chats-clear", "", "All your chats are deleted from this box. They can't be brought back.", "Delete my chats") : `<div class="buttons"><button class="pill" data-act="ask" data-id="chats">Delete my chats</button></div>`}
      ${me.website_sign_ins ? `<p style="margin-top:16px"><b>Websites Console used for you</b></p>
      <p class="soft">When you sign in to a website for Console, the browser stays signed in for next time. That is kept by <a href="https://browser-use.com" target="_blank" rel="noopener">Browser Use</a>, whose browsers Console rents, apart from everyone else's. Console never sees your passwords.</p>
      ${this._asking === "websites" ? this._sure("websites-forget", "", "You'll sign in again the next time Console uses those websites.", "Erase my sign-ins") : `<div class="buttons"><button class="pill" data-act="ask" data-id="websites">Erase my website sign-ins</button></div>`}` : ""}${this._status("chats")}`);
    const share = me.sharing;
    this._put("sharing", !share ? "" : `<h2>Share your chats to help fix Console</h2>
      <p class="soft">${esc(share.about)}</p>${share.on ? `<p class="soft">${esc(share.gone)}</p>` : ""}
      ${this._asking === "share" ? `<div class="ask"><p>${esc(share.ask)}</p><p>${esc(share.gone)}</p><p><a href="https://www.braintrust.dev" target="_blank" rel="noopener">What Braintrust is</a></p>
        <div class="buttons"><button class="pill strong" data-act="share-on">Share my chats</button><button class="pill quiet" data-act="keep">Not now</button></div></div>`
      : `<div class="buttons">${share.on ? `<button class="pill" data-act="share-off">Stop sharing</button>` : `<button class="pill" data-act="ask" data-id="share">Share my chats</button>`}</div>`}${this._status("sharing")}`);
    this._put("password", me.password === "none" ? `<h2>Your sign-in</h2><p class="soft">You sign in with Google, on Console's site. There's no password to remember.</p>`
      : me.password === "yes" ? `<h2>Your password</h2><p class="soft">For Home Assistant's own login on this box, which also works when the internet is out.</p>
      <form><label>Current password <input type="password" name="current" autocomplete="current-password" required></label>
        <label>New password <input type="password" name="new" autocomplete="new-password" required></label>
        <label>New password again <input type="password" name="again" autocomplete="new-password" required></label>
        <button class="pill">Change my password</button></form><p class="soft" role="status" id="password-said" style="margin-top:10px"></p>` : "");
    this._looks();
    this._put("out", this._asking === "out" ? this._sure("out", "", "You'll sign in again to use this home here.", "Sign out") : `<div class="buttons"><button class="pill quiet" data-act="ask" data-id="out">Sign out of this one</button></div>`);
  }

  _looks() {
    const hass = this._hass, locale = hass.locale || {}, known = (hass.translationMetadata && hass.translationMetadata.translations) || {};
    const languages = Object.entries(known).map(([key, one]) => [key, one.nativeName || key]).sort((a, b) => a[1].localeCompare(b[1]));
    const dark = hass.selectedTheme ? hass.selectedTheme.dark : undefined, look = dark === undefined || dark === null ? "auto" : dark ? "dark" : "light";
    const seg = (act, label, choices, now) => `<div class="choice"><span>${label}</span><div class="seg" role="group" aria-label="${label}">${choices.map(([key, words]) => `<button data-act="${act}" data-id="${key}" aria-pressed="${key === now}">${words}</button>`).join("")}</div></div>`;
    this._put("looks", `<h2>How it looks to you</h2>
      ${languages.length ? `<div class="choice"><label for="language" style="font-size:15px;color:inherit">Language</label><select id="language">${languages.map(([key, words]) => `<option value="${esc(key)}" ${key === locale.language ? "selected" : ""}>${esc(words)}</option>`).join("")}</select></div>` : ""}
      ${seg("clock", "Clock", CLOCKS, locale.time_format)}
      ${seg("look", "Light or dark", LOOKS, look)}
      <p class="soft">The language is for Home Assistant's own pages; Console's are in English. Two-step sign-in, notifications and the rest are on <a href="/profile">Home Assistant's own page</a>.</p>`);
  }

  async _act(what, at) {
    const id = at.dataset.id || "", part = { end: "devices", "voice-forget": "voice", "chats-clear": "chats", "websites-forget": "chats", "share-on": "sharing", "share-off": "sharing" }[what];
    if (what === "again") { this._put("wait", "Reading…"); return this._load(); }
    if (what === "clock") return this._tell("hass-time-format-select", id);
    if (what === "look") return this._tell("settheme", { dark: { auto: undefined, light: false, dark: true }[id] });
    if (what === "password") return this._password(at);
    if (what === "out") {
      if (this._listed) location.assign("/_console/signout"); else this._tell("hass-logout");
      return undefined;
    }
    if (what === "voice-learn") {
      const { Lesson } = await import("./console-voice.js");
      this._said = {};
      return new Lesson({ host: document.body, fetch: (path, options) => this._hass.fetchWithAuth(path, options), ended: () => this._load() });
    }
    this._said = {};
    if (what === "ask" || what === "keep") {
      const before = this._asking;
      this._asking = what === "ask" ? id : "";
      this._draw();
      const now = this.shadowRoot.querySelector(what === "ask" ? `[data-act="keep"]` : `[data-act="ask"][data-id="${CSS.escape(before)}"]`);
      return now && now.focus({ preventScroll: true });
    }
    at.disabled = true;
    try {
      if (what === "end") {
        const one = (this._listed || this._me.devices).find((device) => device.id === id);
        if (this._listed) await this._endOnSite(id); else await this._hass.callWS({ type: "console/profile/end", device: id });
        this._said.devices = `${one.name || KINDS[one.kind]} is signed out.`;
      } else if (what === "voice-forget") {
        if (!(await this._hass.fetchWithAuth("/api/console/voice/mine", { method: "DELETE" })).ok) throw new Error("That didn't work. Try again.");
        this._said.voice = "Forgotten. Console listens to anyone who talks on your account.";
      } else if (what === "chats-clear") {
        await this._hass.callWS({ type: "console/chat/clear" });
        this._said.chats = "Your chats are deleted.";
      } else if (what === "share-on" || what === "share-off") {
        const { on } = await this._hass.callWS({ type: "console/profile/share", on: what === "share-on" });
        this._said.sharing = on ? "Your chats are shared from now on." : "Your chats aren't shared any more.";
      } else if (what === "websites-forget") this._said.chats = (await this._hass.callWS({ type: "console/browser/forget" })).says;
    } catch (error) { this._said[part] = String((error && error.message) || error); }
    this._asking = "";
    await this._load();
  }

  async _endOnSite(id) {
    const answer = await fetch(`/_console/people/me/devices/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (answer.ok) return;
    const said = await answer.json().catch(() => ({}));
    throw new Error(typeof said.detail === "string" ? said.detail : "That didn't work. Try again in a minute.");
  }

  async _password(form) {
    const said = this._part("password-said"), typed = Object.fromEntries(new FormData(form)), button = form.querySelector("button");
    if (typed.new !== typed.again) { said.textContent = "The two new passwords aren't the same."; return; }
    button.disabled = true; said.textContent = "";
    try {
      await this._hass.callWS({ type: "config/auth_provider/homeassistant/change_password", current_password: typed.current, new_password: typed.new });
      form.reset(); said.textContent = "Your password is changed.";
    } catch (error) { said.textContent = WHY[error && error.code] || "That didn't save. Try again."; }
    button.disabled = false;
  }
}

if (!customElements.get("console-profile")) customElements.define("console-profile", ConsoleProfile);
