// Console's other screens as cards, in the Hearth look: a box to ask Console from any page, the devices
// room by room, the routines (automations, scenes and scripts), and the notifications.
//
// Like the Home cards (console.js) these are ordinary dashboard cards: they show what Home Assistant
// says and act through its services. Changing a device or writing a routine is Home Assistant's own
// page, opened from here; nothing is edited in a second place.
import { HearthCard, esc, icon, ids, nameOf, register, unreachable } from "./console-hearth.js";

const GRID = { columns: 12, rows: "auto", min_columns: 6 };
const go = (path) => { history.pushState(null, "", path); window.dispatchEvent(new CustomEvent("location-changed", { bubbles: true, composed: true })); };
const ago = (when) => {
  const then = new Date(when).getTime();
  if (!when || Number.isNaN(then)) return "";
  const s = Math.max(0, (Date.now() - then) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return d === 1 ? "yesterday" : `${d} days ago`;
};
const GLYPH = {
  light: "lightbulb-outline", switch: "power", media_player: "speaker", climate: "thermostat", lock: "lock", cover: "blinds", fan: "fan",
  humidifier: "air-humidifier", vacuum: "robot-vacuum", camera: "cctv", sensor: "gauge", binary_sensor: "radiobox-marked", assist_satellite: "microphone",
  weather: "weather-partly-cloudy", update: "package-up", button: "gesture-tap-button", remote: "remote", water_heater: "water-boiler", valve: "valve",
};
const FIRST = ["light", "media_player", "climate", "lock", "cover", "fan", "switch", "humidifier", "vacuum", "camera", "assist_satellite", "binary_sensor", "sensor"];

// --- Ask Console ---------------------------------------------------------------------------------------

// One question, one answer, on any page. It is a new chat each time; the whole conversation, and
// replying in it, is the chat card's.
class ConsoleAskCard extends HearthCard {
  static getStubConfig() { return { placeholder: "Ask the house anything" }; }
  check(config) { this._answer = null; this._busy = false; return { placeholder: "Ask the house anything", chat: "/console-home", ...config }; }
  getCardSize() { return 1; }
  getGridOptions() { return GRID; }
  styles() {
    return `
      .ask { display: flex; align-items: flex-end; gap: 8px; padding: 8px; border-radius: var(--h-radius); background: var(--h-card); border: 1px solid var(--h-border); box-shadow: var(--h-lift); }
      textarea { flex: 1; min-height: 44px; max-height: 128px; resize: none; border: 0; background: none; color: inherit; font: inherit; padding: 11px 12px; outline: none; }
      textarea::placeholder { color: var(--h-muted-fg); }
      .send { width: 44px; height: 44px; border-radius: 14px; }
      .answer { margin-top: 10px; display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 12px; }
      .answer .badge { background: var(--h-primary); color: var(--h-primary-fg); font-family: var(--h-display); }
      .who { margin: 0; font-size: 14px; } .who b { font-weight: 600; }
      .words { margin: 2px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.55; }
      .words.bad { color: var(--h-danger); }
      .answer .link { padding-left: 0; color: var(--h-ember); font-weight: 500; }
    `;
  }
  render() {
    const a = this._answer;
    const answer = a ? `<div class="surface answer rise" aria-live="polite"><span class="badge" aria-hidden="true">C</span><div>
        <p class="who"><b>Console</b> <span class="soft">· ${esc(a.done ? "answered" : a.words ? "answering" : a.step || "thinking")}</span></p>
        <p class="words${a.bad ? " bad" : ""}">${esc(a.words)}</p>
        ${a.done && this._config.chat ? `<button class="link" data-act="chat" data-k="chat">Continue in the chat</button>` : ""}
      </div></div>` : "";
    return `<div class="ask"><textarea rows="1" data-k="box" aria-label="Ask Console" placeholder="${esc(this._config.placeholder)}" ${this._busy ? "disabled" : ""}>${esc(this._text || "")}</textarea>
      <button class="round strong send" data-act="send" data-k="send" aria-label="Send" ${this._busy ? "disabled" : ""}>${icon("arrow-up")}</button></div>${answer}`;
  }
  connectedCallback() {
    super.connectedCallback();
    if (this._wired) return;
    this._wired = true;
    this.shadowRoot.addEventListener("input", (event) => { if (event.target.tagName === "TEXTAREA") this._text = event.target.value; });
    this.shadowRoot.addEventListener("keydown", (event) => {
      if (event.target.tagName === "TEXTAREA" && event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); this._send(); }
    });
  }
  act(name) {
    if (name === "send") this._send();
    else if (name === "chat") go(this._config.chat);
  }
  async _send() {
    const text = (this._text || "").trim();
    if (!text || this._busy || !this._hass) return;
    this._busy = true; this._text = "";
    const answer = this._answer = { words: "", step: "", done: false, bad: false };
    this.draw();
    const end = (words, bad) => { if (words !== undefined) answer.words = words; answer.bad = Boolean(bad); answer.done = true; this._busy = false; if (this._answer === answer) this.draw(); if (stop) stop(); };
    let stop = null;
    try {
      const ask = { type: "console/chat", text: (this._config.prefix || "") + text };
      stop = await this._hass.connection.subscribeMessage((event) => {
        if (this._answer !== answer) return;
        if (event.kind === "text") answer.words += event.text || "";
        else if (event.kind === "reset") answer.words = "";
        else if (event.kind === "step" && event.title) answer.step = event.title;
        else if (event.kind === "done") { end(event.reply || answer.words, event.error); return; }
        else return;
        this.draw();
      }, ask, { resubscribe: false });
      if (answer.done) stop();
    } catch (error) { end((error && error.message) || "That didn't go through.", true); }
  }
}

// --- Devices -------------------------------------------------------------------------------------------

class ConsoleDevicesCard extends HearthCard {
  static getStubConfig() { return {}; }
  check(config) { this._q = ""; return { title: "Devices", ...config }; }
  getCardSize() { return 8; }
  getGridOptions() { return GRID; }
  connectedCallback() {
    super.connectedCallback();
    if (this._wired) return;
    this._wired = true;
    this.shadowRoot.addEventListener("input", (event) => {
      if (!event.target.matches("[data-k=find]")) return;
      this._q = event.target.value; this.draw();
      const box = this.shadowRoot.querySelector("[data-k=find]");
      if (box) box.setSelectionRange(box.value.length, box.value.length);
    });
  }
  // Each device with the one thing of its that says most about it (a light before a signal-strength sensor).
  _devices() {
    const hass = this._hass;
    if (!hass || !hass.devices || !hass.entities) return [];
    const mine = {};
    for (const entry of Object.values(hass.entities)) {
      if (!entry.device_id || entry.hidden || entry.entity_category) continue;
      (mine[entry.device_id] = mine[entry.device_id] || []).push(entry.entity_id);
    }
    const rank = (id) => { const at = FIRST.indexOf(id.split(".")[0]); return at < 0 ? FIRST.length : at; };
    const out = [];
    for (const device of Object.values(hass.devices)) {
      if (device.disabled_by || device.entry_type === "service" || !mine[device.id]) continue;
      const main = mine[device.id].slice().sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))[0];
      out.push({ id: device.id, name: device.name_by_user || device.name || "Unnamed device", maker: [device.manufacturer, device.model].filter(Boolean).join(" "), area: device.area_id || null, main });
    }
    return out.sort((a, b) => a.name.localeCompare(b.name));
  }
  watched() { this._list = this._devices(); return this._list.map((d) => d.main); }
  set hass(hass) {
    if (this._hass && (hass.devices !== this._hass.devices || hass.areas !== this._hass.areas || hass.entities !== this._hass.entities)) this._seen = null;
    super.hass = hass;
  }
  get hass() { return super.hass; }
  styles() {
    return `
      .kick { margin: 0 0 2px; font-size: 12px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--h-muted-fg); }
      .top { display: flex; align-items: end; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
      h1 { font-size: 30px; }
      .find { display: flex; align-items: center; gap: 8px; padding: 10px 14px; margin-bottom: 18px; }
      .find input { flex: 1; border: 0; background: none; color: inherit; font: inherit; outline: none; min-width: 0; }
      .find input::placeholder { color: var(--h-muted-fg); }
      .room { margin-top: 20px; }
      .room h2 span { font-family: var(--h-sans); font-size: 14px; color: var(--h-muted-fg); }
      .list { padding: 0; overflow: hidden; margin-top: 8px; }
      .dev { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; align-items: center; width: 100%; padding: 12px 16px; border: 0; background: none; text-align: left; }
      .dev + .dev { border-top: 1px solid var(--h-border); }
      .dev:hover { background: color-mix(in srgb, var(--h-muted) 60%, transparent); }
      .dev .badge { width: 40px; height: 40px; border-radius: 14px; background: var(--h-secondary); color: var(--h-fg); }
      .dev .badge.dead { background: var(--h-muted); color: var(--h-muted-fg); }
      .dev .name { font-size: 15px; }
    `;
  }
  render() {
    const hass = this._hass;
    const admin = Boolean(hass.user && hass.user.is_admin);
    const list = this._list || this._devices();
    const areas = hass.areas || {};
    const q = this._q.trim().toLowerCase();
    const shown = q ? list.filter((d) => `${d.name} ${d.maker}`.toLowerCase().includes(q)) : list;
    const names = Object.values(areas).map((a) => ({ id: a.area_id, name: a.name })).sort((a, b) => a.name.localeCompare(b.name));
    names.push({ id: null, name: "No room yet" });
    const known = new Set(names.map((r) => r.id));
    const rows = names.map((room) => {
      const here = shown.filter((d) => (known.has(d.area) ? d.area : null) === room.id);
      if (!here.length) return "";
      return `<section class="room"><h2>${esc(room.name)} <span>${here.length}</span></h2><div class="surface list">${here.map((d) => {
        const st = this.st(d.main);
        const dead = unreachable(st);
        const domain = d.main.split(".")[0];
        const hot = st && ["on", "playing", "open", "unlocked", "heat", "cool"].includes(st.state);
        const says = dead ? "Can't reach" : { on: "On", off: "Off", playing: "Playing", paused: "Paused", idle: "Quiet", locked: "Locked", unlocked: "Unlocked", open: "Open", closed: "Closed", home: "Home", not_home: "Away" }[st.state]
          || (st.attributes.unit_of_measurement ? `${st.state} ${st.attributes.unit_of_measurement}` : st.state.replace(/_/g, " "));
        return `<button class="dev" data-act="open" data-id="${esc(d.id)}" data-main="${esc(d.main)}" data-k="dev:${esc(d.id)}" aria-label="${esc(d.name)}: ${esc(says)}">
          <span class="badge${dead ? " dead" : hot ? " hot" : ""}">${icon(dead ? "wifi-off" : GLYPH[domain] || "devices")}</span>
          <span><span class="name">${esc(d.name)}</span><span class="sub">${esc([d.maker, says].filter(Boolean).join(" · "))}</span></span>${icon("chevron-right")}</button>`;
      }).join("")}</div></section>`;
    }).join("");
    const roomCount = new Set(list.map((d) => d.area).filter((a) => a && known.has(a))).size;
    return `<div class="top"><div><p class="kick">${list.length} ${list.length === 1 ? "device" : "devices"} in ${roomCount} ${roomCount === 1 ? "room" : "rooms"}</p><h1>${esc(this._config.title)}</h1></div>
        ${admin ? `<button class="pill strong" data-act="add" data-k="add">${icon("plus")} Add</button>` : ""}</div>
      <label class="surface find">${icon("magnify")}<input data-k="find" type="search" placeholder="Find a device" aria-label="Find a device" value="${esc(this._q)}"></label>
      ${rows || `<p class="empty">${list.length ? "Nothing matches that." : "No devices here yet."}</p>`}`;
  }
  act(name, at) {
    const admin = Boolean(this._hass.user && this._hass.user.is_admin);
    if (name === "add") go("/config/integrations/dashboard");
    // An administrator lands on Home Assistant's page for the device (rename, move to a room, hide parts
    // of it, remove it). Anyone else gets its controls and history.
    else if (name === "open" && admin) go(`/config/devices/device/${at.dataset.id}`);
    else if (name === "open") this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: at.dataset.main }, bubbles: true, composed: true }));
  }
}

// --- Routines ------------------------------------------------------------------------------------------

const KINDS = [["all", "All"], ["automation", "Routines"], ["scene", "Scenes"], ["script", "Scripts"]];
const KIND_NAME = { automation: "Routine", scene: "Scene", script: "Script" };

class ConsoleRoutinesCard extends HearthCard {
  static getStubConfig() { return {}; }
  check(config) { this._kind = "all"; this._ran = null; this._older = false; return { title: "Routines", stale_days: 7, ...config }; }
  getCardSize() { return 8; }
  getGridOptions() { return GRID; }
  watched() {
    const named = ids(this._config.entities);
    if (named.length) return named;
    return Object.keys((this._hass && this._hass.states) || {}).filter((id) => id.startsWith("automation.") || id.startsWith("scene.") || id.startsWith("script.")).sort();
  }
  styles() {
    return `
      .kick { margin: 0 0 2px; font-size: 12px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--h-muted-fg); }
      .top { display: flex; align-items: end; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
      h1 { font-size: 30px; }
      .kinds { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; margin-bottom: 16px; }
      .kinds button { padding: 7px 8px; }
      .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }
      article { display: flex; flex-direction: column; padding: 16px; }
      article.offed { opacity: .7; }
      .hd { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; align-items: start; }
      .hd h2 { font-size: 19px; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .ft { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; padding-top: 14px; font-size: 14px; }
      .ft div { display: flex; gap: 6px; }
      .pill ha-icon { --mdc-icon-size: 16px; vertical-align: -3px; }
      .older { margin-top: 22px; padding-top: 14px; border-top: 1px solid var(--h-border); }
      .oh { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
      .fold { font-size: 15px; font-weight: 600; color: var(--h-fg); display: inline-flex; align-items: center; gap: 4px; }
      .fold .soft { font-weight: 400; }
    `;
  }
  render() {
    const admin = Boolean(this._hass.user && this._hass.user.is_admin);
    const all = this.watched().map((id) => [id, this.st(id)]).filter(([, st]) => st);
    // Newest use first. One that last ran more than a week ago goes under "Not used lately", folded away;
    // one that has never run stays in the main list (it may be new), after the ones that have.
    const lastOf = (id, st) => { const when = id.startsWith("scene.") ? (unreachable(st) ? "" : st.state) : st.attributes.last_triggered; const t = when ? new Date(when).getTime() : NaN; return Number.isNaN(t) ? 0 : t; };
    const edge = Date.now() - (Number(this._config.stale_days) || 7) * 86400000;
    const list = all.filter(([id]) => this._kind === "all" || id.startsWith(this._kind + "."))
      .sort((a, b) => lastOf(b[0], b[1]) - lastOf(a[0], a[1]) || nameOf(a[1], a[0]).localeCompare(nameOf(b[1], b[0])));
    const older = list.filter(([id, st]) => { const t = lastOf(id, st); return t && t < edge; });
    const recent = list.filter((row) => !older.includes(row));
    const stillOn = older.filter(([id, st]) => id.startsWith("automation.") && st.state === "on").map(([id]) => id);
    const card = ([id, st]) => {
      const kind = id.split(".")[0];
      const dead = unreachable(st) && kind !== "scene";
      const on = kind !== "automation" || st.state === "on";
      const last = kind === "scene" ? (unreachable(st) ? "" : st.state) : st.attributes.last_triggered;
      const name = nameOf(st, id);
      const ran = this._ran === id;
      const edit = kind === "automation" ? (st.attributes.id ? `/config/automation/edit/${st.attributes.id}` : "") : kind === "scene" ? (st.attributes.id ? `/config/scene/edit/${st.attributes.id}` : "") : `/config/script/edit/${id.split(".")[1]}`;
      return `<article class="surface${on ? "" : " offed"}">
        <div class="hd"><div><p class="label" style="margin:0">${KIND_NAME[kind]}</p><h2 title="${esc(name)}">${esc(name)}</h2></div>
          ${kind === "automation" ? `<button class="switch" role="switch" aria-checked="${st.state === "on"}" aria-label="${esc(name)} on or off" data-act="flip" data-id="${esc(id)}" data-k="flip:${esc(id)}" ${dead ? "disabled" : ""}></button>` : ""}</div>
        <div class="ft"><span class="soft" role="status">${ran ? "Ran just now" : dead ? "Can't reach" : last ? `Ran ${esc(ago(last))}` : "Hasn't run yet"}</span><div>
          ${admin && edit ? `<button class="pill" data-act="edit" data-path="${esc(edit)}" data-k="edit:${esc(id)}" aria-label="Edit ${esc(name)}">Edit</button>` : ""}
          <button class="pill" data-act="run" data-id="${esc(id)}" data-k="run:${esc(id)}" aria-label="Run ${esc(name)}" ${dead ? "disabled" : ""}>${icon("play")} Run</button></div></div>
      </article>`;
    };
    const cards = recent.map(card).join("");
    const days = Number(this._config.stale_days) || 7;
    const shelf = older.length ? `<section class="older"><div class="oh">
        <button class="link fold" data-act="older" data-k="older" aria-expanded="${this._older}">${icon(this._older ? "chevron-down" : "chevron-right")} Not used lately <span class="soft">· ${older.length} · last ran more than ${days} days ago</span></button>
        ${admin && this._older && stillOn.length ? `<button class="pill" data-act="rest" data-k="rest">Turn off the ${stillOn.length} still on</button>` : ""}</div>
        ${this._older ? `<div class="grid">${older.map(card).join("")}</div>` : ""}</section>` : "";
    return `<div class="top"><div><p class="kick">What the house does by itself</p><h1>${esc(this._config.title)}</h1></div>
        ${admin ? `<button class="pill strong" data-act="new" data-k="new">${icon("plus")} New</button>` : ""}</div>
      <div class="seg kinds" role="group" aria-label="Kind">${KINDS.map(([k, label]) => `<button data-act="kind" data-kind="${k}" data-k="kind:${k}" aria-pressed="${this._kind === k}">${label}</button>`).join("")}</div>
      ${cards ? `<div class="grid">${cards}</div>` : older.length ? "" : `<p class="empty">${all.length ? "None of that kind yet." : "No routines yet. Describe one to Console and it will write it."}</p>`}${shelf}`;
  }
  act(name, at) {
    const id = at.dataset.id;
    if (name === "kind") { this._kind = at.dataset.kind; this.draw(); }
    else if (name === "older") { this._older = !this._older; this.draw(); }
    // Turning off is a tap, never automatic: an alarm for a leak may rightly go a year without running.
    // A routine that is off is still in Home Assistant, so Console and Claude can find it and turn it on.
    else if (name === "rest") {
      const edge = Date.now() - (Number(this._config.stale_days) || 7) * 86400000;
      const stale = this.watched().filter((x) => { const st = this.st(x); const t = st && st.attributes.last_triggered ? new Date(st.attributes.last_triggered).getTime() : NaN; return x.startsWith("automation.") && st && st.state === "on" && t && t < edge; });
      if (stale.length) this.call("automation", "turn_off", { entity_id: stale });
    }
    else if (name === "new") go("/config/automation/edit/new");
    else if (name === "edit") go(at.dataset.path);
    else if (name === "flip") this.call("automation", at.getAttribute("aria-checked") === "true" ? "turn_off" : "turn_on", { entity_id: id });
    else if (name === "run") {
      const kind = id.split(".")[0];
      this.call(kind, kind === "automation" ? "trigger" : "turn_on", { entity_id: id });
      this._ran = id; this.draw();
      clearTimeout(this._ranTimer);
      this._ranTimer = setTimeout(() => { this._ran = null; this.draw(); }, 2500);
    }
  }
}

// --- Notifications -------------------------------------------------------------------------------------

// Home Assistant's own notifications (the bell), in the Hearth look. Console's notes about credits,
// support mode and setup are among them.
const words = (text) => esc(text)
  .replace(/\[([^\]]+)\]\(((?:https?:\/\/|\/)[^)\s]+)\)/g, (_, label, href) => (href.startsWith("/") ? `<a href="${href}" data-nav="${href}">${label}</a>` : `<a href="${href}" target="_blank" rel="noreferrer noopener">${label}</a>`))
  .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");

class ConsoleNotificationsCard extends HearthCard {
  static getStubConfig() { return {}; }
  check(config) { return { title: "Notifications", settings: "/console", ...config }; }
  getCardSize() { return 6; }
  getGridOptions() { return GRID; }
  set hass(hass) { super.hass = hass; this._listen(); }
  get hass() { return super.hass; }
  connectedCallback() {
    super.connectedCallback(); this._listen();
    if (this._wired) return;
    this._wired = true;
    this.shadowRoot.addEventListener("click", (event) => { const link = event.target.closest("a[data-nav]"); if (link) { event.preventDefault(); go(link.dataset.nav); } });
  }
  disconnectedCallback() { if (this._unsub) { this._unsub.then((off) => off && off()).catch(() => {}); this._unsub = null; } }
  _listen() {
    if (this._unsub || !this.isConnected || !this._hass || !this._hass.connection) return;
    this._notes = this._notes || {};
    try {
      this._unsub = this._hass.connection.subscribeMessage((event) => {
        const got = event.notifications || {};
        if (event.type === "current") this._notes = { ...got };
        else if (event.type === "removed") for (const id of Object.keys(got)) delete this._notes[id];
        else Object.assign(this._notes, got);
        this._loaded = true; this.draw();
      }, { type: "persistent_notification/subscribe" });
      this._unsub.catch(() => { this._unsub = null; this._loaded = true; this._failed = true; this.draw(); });
    } catch (e) { this._unsub = null; }
  }
  styles() {
    return `
      .top { display: flex; align-items: end; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
      h1 { font-size: 30px; }
      .note { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; padding: 16px; }
      .note + .note { margin-top: 12px; }
      .note .badge { width: 40px; height: 40px; background: var(--h-ember-soft); color: var(--h-fg); }
      .note h2 { font-family: var(--h-sans); font-size: 15.5px; font-weight: 600; letter-spacing: 0; }
      .body { margin: 3px 0 0; font-size: 14px; color: var(--h-muted-fg); white-space: pre-wrap; overflow-wrap: anywhere; }
      .body a { color: var(--h-ember); }
      .when { margin: 8px 0 0; font-size: 12px; color: var(--h-muted-fg); }
      .quiet { padding: 56px 0; text-align: center; color: var(--h-muted-fg); }
      .quiet ha-icon { --mdc-icon-size: 32px; }
      .foot { margin: 28px 0 0; text-align: center; font-size: 12.5px; color: var(--h-muted-fg); }
      .foot a { color: inherit; }
    `;
  }
  render() {
    const notes = Object.values(this._notes || {}).sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
    const list = notes.map((n) => `<article class="surface note rise"><span class="badge">${icon("bell-outline")}</span><div>
        <h2>${esc(n.title || "From your house")}</h2><p class="body">${words(n.message || "")}</p><p class="when">${esc(ago(n.created_at))}</p></div>
        <button class="round small" data-act="dismiss" data-id="${esc(n.notification_id)}" data-k="x:${esc(n.notification_id)}" aria-label="Dismiss: ${esc(n.title || "notification")}">${icon("close")}</button></article>`).join("");
    const empty = this._failed ? `<p class="empty">Notifications couldn't be read just now.</p>` : !this._loaded ? `<p class="empty">Loading…</p>` : `<div class="quiet">${icon("bell-off-outline")}<p>All quiet.</p></div>`;
    return `<div class="top"><h1>${esc(this._config.title)}</h1>${notes.length > 1 ? `<button class="link" data-act="all" data-k="all">Dismiss all</button>` : ""}</div>
      ${list || empty}
      ${this._config.settings ? `<p class="foot">You'll hear here at 80% and 100% of this month's credits. <a href="${esc(this._config.settings)}" data-nav="${esc(this._config.settings)}">Plan and usage</a></p>` : ""}`;
  }
  act(name, at) {
    if (name === "dismiss") this.call("persistent_notification", "dismiss", { notification_id: at.dataset.id });
    else if (name === "all") this.call("persistent_notification", "dismiss_all", {});
  }
}

register("console-ask-card", ConsoleAskCard, "Console ask box", "Ask Console one thing from any page.");
register("console-devices-card", ConsoleDevicesCard, "Console devices", "Every device, room by room.");
register("console-routines-card", ConsoleRoutinesCard, "Console routines", "Automations, scenes and scripts: run them, switch them on and off.");
register("console-notifications-card", ConsoleNotificationsCard, "Console notifications", "Home Assistant's notifications in Console's look.");
