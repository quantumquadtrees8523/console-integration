// Console's Home cards, in the Hearth look (console-hearth.js): the greeting and weather, scenes, lights
// by room, music and speakers, climate, doors/shades/switches, and the two off switches.
//
// Each is an ordinary Home Assistant dashboard card. Which things it shows comes from its config (the
// Home dashboard writes that from the house, dashboard.py), never from this file. It shows what Home
// Assistant says about them, including "Can't reach", and acts through Home Assistant's own services.
import { HearthCard, esc, icon, ids, nameOf, register, rooms, shortName, unreachable } from "./console-hearth.js";
import "./console-screens.js"; // Console's other screens (ask, devices, routines, notifications): one resource loads them all

const rawIcon = (name) => `<ha-icon icon="${esc(name)}" aria-hidden="true"></ha-icon>`;
const pct = (value, max) => Math.max(0, Math.min(100, Math.round((Number(value) / max) * 100)));
const stub = (hass, domains, most) => Object.keys((hass && hass.states) || {}).filter((id) => domains.includes(id.split(".")[0])).slice(0, most);
const missing = (id) => `<div class="missing">${esc(id)} isn't in this house.</div>`;
const GRID = { columns: 12, rows: "auto", min_columns: 6 };

// --- Lights ----------------------------------------------------------------------------------------

const COLOUR_MODES = ["hs", "rgb", "rgbw", "rgbww", "xy"];
const SHADES = [
  { name: "Candle", rgb: [255, 184, 119], kelvin: 2200 }, { name: "Warm", rgb: [255, 217, 168], kelvin: 2700 },
  { name: "Soft white", rgb: [255, 241, 220], kelvin: 3500 }, { name: "Daylight", rgb: [238, 244, 255], kelvin: 5500 },
  { name: "Ember", rgb: [255, 138, 107] }, { name: "Rose", rgb: [247, 166, 200] }, { name: "Dusk", rgb: [143, 179, 255] },
];

class ConsoleLightsCard extends HearthCard {
  static getStubConfig(hass) { return { entities: stub(hass, ["light"], 6) }; }
  check(config) { this._palette = null; return { title: "Lights", ...config }; }
  watched() { return rooms(this._config).flatMap((r) => r.entities); }
  getCardSize() { return 2 + Math.ceil(this.watched().length / 2) * 2; }
  getGridOptions() { return GRID; }
  styles() {
    return `
      .room + .room { margin-top: 18px; }
      .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; }
      .tile { position: relative; overflow: hidden; border-radius: 18px; border: 1px solid var(--h-border); background: color-mix(in srgb, var(--h-muted) 60%, transparent); padding: 13px 14px; }
      .tile.on { border-color: transparent; background: var(--h-card); box-shadow: var(--h-shadow); }
      .glow { position: absolute; right: -40px; top: -40px; width: 128px; height: 128px; border-radius: 50%; opacity: .55; filter: blur(26px); pointer-events: none; }
      .top { position: relative; display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: start; }
      .main { display: flex; align-items: center; gap: 10px; min-width: 0; border: 0; background: none; padding: 0; text-align: left; border-radius: 12px; }
      .main[disabled] { opacity: 1; }
      .txt { min-width: 0; }
      .tile .badge { background: var(--h-off); }
      .tile.on .badge { color: #2b1f16; }
      .swatch { width: 24px; height: 24px; border-radius: 50%; border: 2px solid var(--h-card); box-shadow: 0 1px 4px rgba(0,0,0,.25); padding: 0; }
      .palette { position: relative; display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
      .palette button { width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--h-border); padding: 0; }
      .tile input { position: relative; margin-top: 10px; }
    `;
  }
  _tile(id, room) {
    const st = this.st(id);
    if (!st) return missing(id);
    const dead = unreachable(st);
    const on = st.state === "on";
    const a = st.attributes;
    const name = shortName(nameOf(st, id), room);
    const modes = a.supported_color_modes || [];
    const dims = modes.length ? modes.some((m) => m !== "onoff") : a.brightness !== undefined;
    const colour = modes.some((m) => COLOUR_MODES.includes(m));
    const white = modes.includes("color_temp");
    const bright = a.brightness === undefined || a.brightness === null ? null : Math.max(1, pct(a.brightness, 255));
    const hex = Array.isArray(a.rgb_color) ? `rgb(${a.rgb_color.slice(0, 3).map(Number).join(",")})` : "#ffd9a8";
    const says = dead ? "Can't reach" : on ? (bright === null ? "On" : `${bright}%`) : "Off";
    const open = this._palette === id && !dead;
    const shades = SHADES.filter((s) => (s.kelvin ? colour || white : colour));
    return `
      <div class="tile${on ? " on" : ""}">
        ${on ? `<span class="glow" style="background:${hex}"></span>` : ""}
        <div class="top">
          <button class="main" data-act="toggle" data-id="${esc(id)}" data-k="toggle:${esc(id)}" aria-pressed="${on}" ${dead ? "disabled" : ""}
            aria-label="${esc(name)}: ${esc(says)}${dead ? "" : on ? ". Turn off" : ". Turn on"}">
            <span class="badge" ${on ? `style="background:${hex}"` : ""}>${icon(dead ? "wifi-off" : on ? "lightbulb-on-outline" : "lightbulb-outline")}</span>
            <span class="txt"><span class="name">${esc(name)}</span><span class="sub">${esc(says)}</span></span>
          </button>
          ${(colour || white) && !dead ? `<button class="swatch" data-act="palette" data-id="${esc(id)}" data-k="palette:${esc(id)}" aria-expanded="${open}" aria-label="Colour of ${esc(name)}" style="background:${hex}"></button>` : ""}
        </div>
        ${open ? `<div class="palette rise" role="group" aria-label="Colour of ${esc(name)}">${shades.map((s, i) => `<button data-act="shade" data-id="${esc(id)}" data-shade="${SHADES.indexOf(s)}" data-k="shade:${esc(id)}:${i}" title="${s.name}" aria-label="${s.name}" style="background:rgb(${s.rgb.join(",")})"></button>`).join("")}</div>` : ""}
        ${dims && !dead ? `<input type="range" min="1" max="100" value="${bright === null ? 50 : bright}" data-act="bright" data-id="${esc(id)}" data-k="bright:${esc(id)}" aria-label="Brightness of ${esc(name)}" style="--v:${bright === null ? 50 : bright}%">` : ""}
      </div>`;
  }
  render() {
    const list = rooms(this._config);
    const anyOn = this.watched().some((id) => (this.st(id) || {}).state === "on");
    const body = list.length
      ? list.map((r) => `<div class="room">${r.name ? `<p class="label">${esc(r.name)}</p>` : ""}<div class="grid">${r.entities.map((id) => this._tile(id, r.name)).join("")}</div></div>`).join("")
      : `<p class="empty">No lights here yet.</p>`;
    return `<div class="surface"><div class="head"><h2>${esc(this._config.title)}</h2>${list.length ? `<button class="link" data-act="alloff" data-k="alloff" ${anyOn ? "" : "disabled"}>All off</button>` : ""}</div>${body}</div>`;
  }
  sliding(act, at) {
    const sub = at.closest(".tile").querySelector(".sub");
    if (sub) sub.textContent = `${at.value}%`;
  }
  act(name, at) {
    const id = at.dataset.id;
    if (name === "toggle") this.call("light", "toggle", { entity_id: id });
    else if (name === "bright") this.call("light", "turn_on", { entity_id: id, brightness_pct: Number(at.value) });
    else if (name === "alloff") {
      const on = this.watched().filter((x) => (this.st(x) || {}).state === "on");
      if (on.length) this.call("light", "turn_off", { entity_id: on });
    } else if (name === "palette") { this._palette = this._palette === id ? null : id; this.draw(); }
    else if (name === "shade") {
      const shade = SHADES[Number(at.dataset.shade)];
      const modes = ((this.st(id) || {}).attributes || {}).supported_color_modes || [];
      const data = shade.kelvin && modes.includes("color_temp") ? { color_temp_kelvin: shade.kelvin } : { rgb_color: shade.rgb };
      this.call("light", "turn_on", { entity_id: id, ...data });
    }
  }
}

// --- Music and speakers ----------------------------------------------------------------------------

const CAN = { pause: 1, volume: 4, previous: 16, next: 32, on: 128, off: 256, play: 16384 };

class ConsoleSpeakersCard extends HearthCard {
  static getStubConfig(hass) { return { entities: stub(hass, ["media_player"], 4) }; }
  check(config) { return { title: "Music and speakers", ...config }; }
  watched() { return rooms(this._config).flatMap((r) => r.entities); }
  getCardSize() { return 2 + this.watched().length * 2; }
  getGridOptions() { return GRID; }
  styles() {
    return `
      .room + .room { margin-top: 16px; }
      .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 10px; }
      .spk { border-radius: 18px; background: color-mix(in srgb, var(--h-muted) 60%, transparent); padding: 13px 14px; }
      .row { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; align-items: center; }
      .art { display: grid; place-items: center; width: 44px; height: 44px; border-radius: 14px; background: var(--h-off); color: var(--h-muted-fg); }
      .art.hot { background: var(--h-ember); color: var(--h-ember-fg); }
      .art ha-icon { --mdc-icon-size: 22px; }
      .btns { display: flex; align-items: center; gap: 2px; }
      .spk input { margin-top: 10px; }
    `;
  }
  _row(id, room) {
    const st = this.st(id);
    if (!st) return missing(id);
    const dead = unreachable(st);
    const a = st.attributes;
    const can = (bit) => Boolean((a.supported_features || 0) & bit);
    const name = nameOf(st, id);
    const playing = st.state === "playing";
    const paused = st.state === "paused";
    const off = st.state === "off";
    const what = [a.media_title, a.media_artist].filter(Boolean).join(" · ");
    const says = dead ? "Can't reach" : playing ? what || "Playing" : paused ? (what ? `Paused · ${what}` : "Paused") : off ? "Off" : "Quiet";
    const tv = a.device_class === "tv";
    let main = "";
    if (dead) main = "";
    else if (off && can(CAN.on)) main = `<button class="round strong" data-act="power" data-id="${esc(id)}" data-k="power:${esc(id)}" aria-label="Turn on ${esc(name)}">${icon("power")}</button>`;
    else if (can(CAN.play) || can(CAN.pause)) main = `<button class="round strong" data-act="${playing ? "pause" : "play"}" data-id="${esc(id)}" data-k="play:${esc(id)}" aria-label="${playing ? "Pause" : "Play"} ${esc(name)}">${icon(playing ? "pause" : "play")}</button>`;
    const skips = (playing || paused) && !dead;
    const volume = !dead && !off && can(CAN.volume) && typeof a.volume_level === "number" ? pct(a.volume_level, 1) : null;
    return `
      <div class="spk">
        <div class="row">
          <span class="art${playing ? " hot" : ""}">${icon(dead ? "wifi-off" : tv ? "television" : "speaker")}</span>
          <div class="txt"><span class="name">${esc(shortName(name, room))}</span><span class="sub">${esc(says)}</span></div>
          <div class="btns">
            ${skips && can(CAN.previous) ? `<button class="round small" data-act="previous" data-id="${esc(id)}" data-k="previous:${esc(id)}" aria-label="Previous on ${esc(name)}">${icon("skip-previous")}</button>` : ""}
            ${main}
            ${skips && can(CAN.next) ? `<button class="round small" data-act="next" data-id="${esc(id)}" data-k="next:${esc(id)}" aria-label="Next on ${esc(name)}">${icon("skip-next")}</button>` : ""}
          </div>
        </div>
        ${volume === null ? "" : `<input type="range" min="0" max="100" value="${volume}" data-act="volume" data-id="${esc(id)}" data-k="volume:${esc(id)}" aria-label="Volume of ${esc(name)}" style="--v:${volume}%">`}
      </div>`;
  }
  render() {
    const list = rooms(this._config);
    const body = list.length
      ? list.map((r) => `<div class="room">${r.name ? `<p class="label">${esc(r.name)}</p>` : ""}<div class="grid">${r.entities.map((id) => this._row(id, r.name)).join("")}</div></div>`).join("")
      : `<p class="empty">No speakers here yet.</p>`;
    return `<div class="surface"><div class="head"><h2>${esc(this._config.title)}</h2></div>${body}</div>`;
  }
  act(name, at) {
    const data = { entity_id: at.dataset.id };
    const service = { play: "media_play", pause: "media_pause", previous: "media_previous_track", next: "media_next_track", power: "turn_on" }[name];
    if (service) this.call("media_player", service, data);
    else if (name === "volume") this.call("media_player", "volume_set", { ...data, volume_level: Number(at.value) / 100 });
  }
}

// --- Climate ---------------------------------------------------------------------------------------

const MODE_NAMES = { heat: "Heat", cool: "Cool", heat_cool: "Auto", auto: "Auto", off: "Off", dry: "Dry", fan_only: "Fan" };

class ConsoleClimateCard extends HearthCard {
  static getStubConfig(hass) { return { entities: stub(hass, ["climate"], 1) }; }
  check(config) { return { title: "Climate", ...config }; }
  watched() { return ids(this._config.entities); }
  getCardSize() { return 1 + this.watched().length * 3; }
  getGridOptions() { return GRID; }
  styles() {
    return `
      .thermo + .thermo { margin-top: 18px; padding-top: 18px; border-top: 1px solid var(--h-border); }
      .dial { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
      .dial .round { width: 48px; height: 48px; }
      .mid { text-align: center; min-width: 0; }
      .big { font-family: var(--h-display); font-size: 58px; line-height: 1; margin: 0; }
      .mid p { margin: 4px 0 0; }
      .modes { margin-top: 16px; display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; border-radius: 14px; }
      .modes button { border-radius: 11px; padding: 7px 4px; }
    `;
  }
  _one(id, many) {
    const st = this.st(id);
    if (!st) return missing(id);
    const a = st.attributes;
    const name = nameOf(st, id);
    if (unreachable(st)) return `<div class="thermo">${many ? `<p class="label">${esc(name)}</p>` : ""}<p class="empty">Can't reach ${esc(name)}.</p></div>`;
    const target = typeof a.temperature === "number" ? a.temperature : null;
    const inside = typeof a.current_temperature === "number" ? a.current_temperature : null;
    const show = (n) => (Number.isInteger(n) ? String(n) : n.toFixed(1));
    const modes = Array.isArray(a.hvac_modes) ? a.hvac_modes : [];
    return `
      <div class="thermo">
        ${many ? `<p class="label">${esc(name)}</p>` : ""}
        <div class="dial">
          ${target === null ? "<span></span>" : `<button class="round" data-act="down" data-id="${esc(id)}" data-k="down:${esc(id)}" aria-label="Cooler: ${esc(name)}">${icon("minus")}</button>`}
          <div class="mid">
            <p class="big" aria-label="${target === null ? "Inside now" : "Set to"} ${show(target === null ? inside ?? 0 : target)} degrees">${target === null ? (inside === null ? "–" : show(inside)) : show(target)}°</p>
            <p class="soft small">${target === null ? (st.state === "off" ? "Off" : "Inside now") : inside === null ? "" : `It's ${show(inside)}° inside`}</p>
          </div>
          ${target === null ? "<span></span>" : `<button class="round" data-act="up" data-id="${esc(id)}" data-k="up:${esc(id)}" aria-label="Warmer: ${esc(name)}">${icon("plus")}</button>`}
        </div>
        ${modes.length > 1 ? `<div class="seg modes" role="group" aria-label="Mode of ${esc(name)}">${modes.map((m) => `<button data-act="mode" data-id="${esc(id)}" data-mode="${esc(m)}" data-k="mode:${esc(id)}:${esc(m)}" aria-pressed="${st.state === m}">${esc(MODE_NAMES[m] || m)}</button>`).join("")}</div>` : ""}
      </div>`;
  }
  render() {
    const list = this.watched();
    return `<div class="surface"><div class="head"><h2>${esc(this._config.title)}</h2></div>${list.length ? list.map((id) => this._one(id, list.length > 1)).join("") : `<p class="empty">No thermostat here yet.</p>`}</div>`;
  }
  act(name, at) {
    const id = at.dataset.id;
    const a = (this.st(id) || {}).attributes || {};
    if (name === "mode") this.call("climate", "set_hvac_mode", { entity_id: id, hvac_mode: at.dataset.mode });
    else if ((name === "up" || name === "down") && typeof a.temperature === "number") {
      const step = Number(a.target_temp_step) || 1;
      let next = a.temperature + (name === "up" ? step : -step);
      if (typeof a.max_temp === "number") next = Math.min(a.max_temp, next);
      if (typeof a.min_temp === "number") next = Math.max(a.min_temp, next);
      this.call("climate", "set_temperature", { entity_id: id, temperature: Math.round(next * 10) / 10 });
    }
  }
}

// --- Doors, shades and switches --------------------------------------------------------------------

const ASK_BEFORE_OPENING = ["garage", "gate", "door"]; // covers that let someone in

class ConsoleThingsCard extends HearthCard {
  static getStubConfig(hass) { return { entities: stub(hass, ["lock", "cover", "switch"], 4) }; }
  check(config) { this._ask = null; return { title: "Doors, shades and switches", ...config }; }
  watched() { return ids(this._config.entities); }
  getCardSize() { return 1 + this.watched().length; }
  getGridOptions() { return GRID; }
  styles() {
    return `
      .row { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 10px 0; }
      .row + .row, .row + .ask, .ask + .row, .missing + .row, .row + .missing { border-top: 1px solid var(--h-border); }
      .missing { margin: 8px 0; }
      .ask { padding: 12px 0; }
      .ask p { margin: 0 0 10px; }
      .ask .btns { display: flex; gap: 8px; flex-wrap: wrap; }
    `;
  }
  _row(id) {
    const st = this.st(id);
    if (!st) return missing(id);
    const domain = id.split(".")[0];
    const name = nameOf(st, id);
    const dead = unreachable(st);
    const key = esc(id);
    if (this._ask === id && !dead) {
      const lock = domain === "lock";
      return `<div class="ask rise" role="group" aria-label="${lock ? "Unlock" : "Open"} ${esc(name)}?">
        <p><strong>${lock ? "Unlock" : "Open"} ${esc(name)}?</strong><br><span class="soft small">${lock ? "Anyone at the door will be able to open it. You can lock it again from here." : "It will open now. You can close it again from here."}</span></p>
        <div class="btns"><button class="pill" data-act="keep" data-k="keep:${key}">${lock ? "Keep locked" : "Keep closed"}</button><button class="pill strong" data-act="${lock ? "unlock" : "open"}" data-id="${key}" data-k="yes:${key}">${lock ? "Unlock" : "Open"}</button></div>
      </div>`;
    }
    let glyph, says, control, hot = false;
    if (domain === "lock") {
      const locked = st.state === "locked";
      const moving = st.state === "locking" || st.state === "unlocking";
      glyph = locked ? "lock" : "lock-open-variant"; hot = !locked && !dead;
      says = dead ? "Can't reach" : st.state === "jammed" ? "Jammed" : moving ? (st.state === "locking" ? "Locking…" : "Unlocking…") : locked ? "Locked" : "Unlocked";
      control = `<button class="pill" data-act="${locked ? "askunlock" : "lock"}" data-id="${key}" data-k="lock:${key}" ${dead || moving ? "disabled" : ""}>${locked ? "Unlock" : "Lock"}</button>`;
    } else if (domain === "cover") {
      const closed = st.state === "closed";
      const careful = ASK_BEFORE_OPENING.includes(st.attributes.device_class);
      glyph = careful ? "garage" : "blinds"; hot = !closed && !dead && careful;
      says = dead ? "Can't reach" : { open: "Open", closed: "Closed", opening: "Opening…", closing: "Closing…" }[st.state] || st.state;
      control = `<div class="seg" role="group" aria-label="${esc(name)}">
        <button data-act="${careful ? "askopen" : "open"}" data-id="${key}" data-k="open:${key}" aria-pressed="${st.state === "open" || st.state === "opening"}" ${dead ? "disabled" : ""}>Open</button>
        <button data-act="close" data-id="${key}" data-k="close:${key}" aria-pressed="${closed || st.state === "closing"}" ${dead ? "disabled" : ""}>Close</button></div>`;
    } else {
      const on = st.state === "on";
      glyph = { fan: "fan", humidifier: "air-humidifier" }[domain] || "power"; hot = on;
      says = dead ? "Can't reach" : on ? "On" : "Off";
      control = `<button class="switch" role="switch" aria-checked="${on}" aria-label="${esc(name)}" data-act="flip" data-id="${key}" data-k="flip:${key}" ${dead ? "disabled" : ""}></button>`;
    }
    return `<div class="row"><span class="badge${hot ? " hot" : ""}">${icon(dead ? "wifi-off" : glyph)}</span><div class="txt"><span class="name">${esc(name)}</span><span class="sub">${esc(says)}</span></div>${control}</div>`;
  }
  render() {
    const list = this.watched();
    return `<div class="surface"><div class="head"><h2>${esc(this._config.title)}</h2></div>${list.length ? list.map((id) => this._row(id)).join("") : `<p class="empty">Nothing here yet.</p>`}</div>`;
  }
  act(name, at) {
    const id = at.dataset.id;
    const data = { entity_id: id };
    if (name === "askunlock" || name === "askopen") { this._ask = id; this.draw(); const yes = this.shadowRoot.querySelector('[data-act="keep"]'); if (yes) yes.focus(); }
    else if (name === "keep") { this._ask = null; this.draw(); }
    else if (name === "unlock") { this._ask = null; this.call("lock", "unlock", data); this.draw(); }
    else if (name === "lock") this.call("lock", "lock", data);
    else if (name === "open") { this._ask = null; this.call("cover", "open_cover", data); this.draw(); }
    else if (name === "close") this.call("cover", "close_cover", data);
    else if (name === "flip") this.call("homeassistant", at.getAttribute("aria-checked") === "true" ? "turn_off" : "turn_on", data);
  }
}

// --- Scenes ----------------------------------------------------------------------------------------

class ConsoleScenesCard extends HearthCard {
  static getStubConfig(hass) { return { entities: stub(hass, ["scene", "script"], 4) }; }
  check(config) { this._ran = null; return config; }
  watched() { return ids(this._config.entities); }
  getCardSize() { return 1; }
  getGridOptions() { return GRID; }
  styles() {
    return `
      .scenes { display: flex; gap: 8px; flex-wrap: wrap; }
      .scene { display: inline-flex; align-items: center; gap: 10px; padding: 9px 16px 9px 10px; border-radius: 999px; border: 1px solid var(--h-border); background: var(--h-card); box-shadow: var(--h-shadow); font-size: 14.5px; font-weight: 500; }
      .scene:hover { box-shadow: var(--h-lift); }
      .scene .badge { width: 32px; height: 32px; background: var(--h-ember-soft); color: var(--h-fg); }
      .scene.ran .badge { background: var(--h-sage-soft); }
      .missing { display: inline-block; }
    `;
  }
  render() {
    const list = this.watched();
    if (!list.length) return "";
    return `<div class="scenes" role="group" aria-label="${esc(this._config.title || "Scenes")}">${list.map((id) => {
      const st = this.st(id);
      if (!st) return missing(id);
      const ran = this._ran === id;
      const glyph = ran ? "mdi:check" : st.attributes.icon || (id.startsWith("script.") ? "mdi:script-text-outline" : "mdi:palette-outline");
      return `<button class="scene${ran ? " ran" : ""}" data-act="run" data-id="${esc(id)}" data-k="run:${esc(id)}" ${unreachable(st) && id.startsWith("script.") ? "disabled" : ""}><span class="badge">${rawIcon(glyph)}</span>${esc(nameOf(st, id))}<span class="soft small" role="status">${ran ? "Done" : ""}</span></button>`;
    }).join("")}</div>`;
  }
  act(name, at) {
    if (name !== "run") return;
    const id = at.dataset.id;
    this.call(id.split(".")[0] === "script" ? "script" : "scene", "turn_on", { entity_id: id });
    this._ran = id; this.draw();
    clearTimeout(this._ranTimer);
    this._ranTimer = setTimeout(() => { this._ran = null; this.draw(); }, 1800);
  }
}

// --- Off switches ----------------------------------------------------------------------------------

class ConsoleOffSwitchesCard extends HearthCard {
  static getStubConfig(hass) { return { switches: stub(hass, ["switch"], 2).map((entity) => ({ entity })) }; }
  check(config) {
    if (!Array.isArray(config.switches)) throw new Error("List the switches: switches: [{entity, name, on, off}]");
    return { title: "Off switches", ...config };
  }
  watched() { return this._config.switches.map((s) => s && s.entity).filter((id) => typeof id === "string"); }
  getCardSize() { return 1 + this._config.switches.length * 2; }
  getGridOptions() { return GRID; }
  styles() {
    return `
      .sw { border-radius: 18px; padding: 13px 14px; background: var(--h-muted); }
      .sw.on { background: var(--h-sage-soft); }
      .sw + .sw, .sw + .missing, .missing + .sw { margin-top: 10px; }
      .line { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
      .line p { margin: 0; font-weight: 500; }
      .sw > p { margin: 4px 0 0; font-size: 13.5px; color: var(--h-muted-fg); }
    `;
  }
  render() {
    const rows = this._config.switches.filter((s) => s && typeof s.entity === "string").map((s) => {
      const st = this.st(s.entity);
      if (!st) return missing(s.entity);
      const on = st.state === "on";
      const dead = unreachable(st);
      const name = s.name || nameOf(st, s.entity);
      const says = dead ? "Can't reach" : on ? s.on || "On" : s.off || "Off";
      return `<div class="sw${on ? " on" : ""}"><div class="line"><p>${esc(name)}</p><button class="switch" role="switch" aria-checked="${on}" aria-label="${esc(name)}" data-act="flip" data-id="${esc(s.entity)}" data-k="flip:${esc(s.entity)}" ${dead ? "disabled" : ""}></button></div><p>${esc(says)}</p></div>`;
    });
    return `<div class="surface"><div class="head"><h2>${esc(this._config.title)}</h2></div>${rows.join("") || `<p class="empty">Nothing here yet.</p>`}</div>`;
  }
  act(name, at) {
    if (name === "flip") this.call("homeassistant", at.getAttribute("aria-checked") === "true" ? "turn_off" : "turn_on", { entity_id: at.dataset.id });
  }
}

// --- Greeting and weather --------------------------------------------------------------------------

const SKY = {
  "clear-night": ["Clear", "weather-night"], cloudy: ["Cloudy", "weather-cloudy"], exceptional: ["Unusual weather", "alert-circle-outline"], fog: ["Foggy", "weather-fog"],
  hail: ["Hail", "weather-hail"], lightning: ["Thunder", "weather-lightning"], "lightning-rainy": ["Thunderstorms", "weather-lightning-rainy"],
  partlycloudy: ["Partly cloudy", "weather-partly-cloudy"], pouring: ["Pouring", "weather-pouring"], rainy: ["Rainy", "weather-rainy"], snowy: ["Snowy", "weather-snowy"],
  "snowy-rainy": ["Sleet", "weather-snowy-rainy"], sunny: ["Sunny", "weather-sunny"], windy: ["Windy", "weather-windy"], "windy-variant": ["Windy", "weather-windy-variant"],
};
const sky = (condition) => SKY[condition] || [String(condition || "").replace(/[-_]/g, " ") || "Weather", "weather-cloudy"];
const and = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

class ConsoleGreetingCard extends HearthCard {
  static getStubConfig(hass) {
    return { people: stub(hass, ["person"], 4), lights: stub(hass, ["light"], 50), locks: stub(hass, ["lock"], 4), weather: stub(hass, ["weather"], 1)[0] };
  }
  check(config) { this._forecast = null; this._stop(); return config; }
  watched() { const c = this._config; return [...ids(c.people), ...ids(c.lights), ...ids(c.locks), ...(typeof c.weather === "string" ? [c.weather] : [])]; }
  getCardSize() { return 3; }
  getGridOptions() { return GRID; }
  set hass(hass) { super.hass = hass; this._listen(); }
  get hass() { return super.hass; }
  connectedCallback() { super.connectedCallback(); this._listen(); }
  disconnectedCallback() { this._stop(); }
  _stop() { if (this._unsub) { this._unsub.then((off) => off && off()).catch(() => {}); this._unsub = null; } }
  // The forecast comes the way Home Assistant's own weather card gets it: a subscription per entity.
  _listen() {
    const id = this._config && this._config.weather;
    if (this._unsub || !this.isConnected || !this._hass || typeof id !== "string" || !this._hass.states[id] || !this._hass.connection) return;
    try {
      this._unsub = this._hass.connection.subscribeMessage(
        (message) => { this._forecast = Array.isArray(message.forecast) ? message.forecast : null; this.draw(); },
        { type: "weather/subscribe_forecast", forecast_type: "daily", entity_id: id },
      );
      this._unsub.catch(() => { this._unsub = null; });
    } catch (e) { this._unsub = null; }
  }
  styles() {
    return `
      :host { container-type: inline-size; }
      .wrap { display: grid; gap: 18px; }
      .date { margin: 0; font-size: 14px; color: var(--h-muted-fg); }
      h1 { font-size: clamp(30px, 6cqw, 46px); line-height: 1.12; margin-top: 4px; }
      h1 em { color: var(--h-ember); }
      .sum { margin: 8px 0 0; color: var(--h-muted-fg); }
      .wx { display: flex; align-items: center; gap: 16px; padding: 14px 18px; }
      .wx > ha-icon { --mdc-icon-size: 40px; color: var(--h-dusk); }
      .now { flex: 1; min-width: 0; }
      .now .t { font-family: var(--h-display); font-size: 30px; line-height: 1; margin: 0; }
      .now .c { margin: 4px 0 0; font-size: 14px; color: var(--h-muted-fg); }
      .days { display: flex; gap: 14px; }
      .day { text-align: center; font-size: 12px; }
      .day p { margin: 0; }
      .day ha-icon { --mdc-icon-size: 16px; margin: 3px 0; }
      .day .hi { font-weight: 600; }
      @container (min-width: 700px) { .wrap { grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); align-items: end; } }
      @container (max-width: 460px) { .wx { flex-wrap: wrap; } .days { width: 100%; justify-content: space-between; gap: 6px; padding-top: 10px; border-top: 1px solid var(--h-border); } }
    `;
  }
  render() {
    const c = this._config;
    const now = new Date();
    const hour = now.getHours();
    const hello = hour < 5 ? "Hello" : hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
    const who = String(c.name || (this._hass.user && this._hass.user.name) || "").trim().split(/\s+/)[0];
    const whoShown = who ? who[0].toUpperCase() + who.slice(1) : "";
    const parts = [];
    const people = ids(c.people).map((id) => this.st(id)).filter(Boolean);
    if (people.length) {
      const home = people.filter((p) => p.state === "home").map((p) => nameOf(p, p.entity_id).split(/\s+/)[0]).map((n) => n[0].toUpperCase() + n.slice(1));
      parts.push(home.length ? `${and(home)} ${home.length > 1 ? "are" : "is"} home` : "Nobody's home");
    }
    const lights = ids(c.lights).map((id) => this.st(id)).filter(Boolean);
    if (lights.length) {
      const on = lights.filter((l) => l.state === "on").length;
      parts.push(on ? `${on} ${on === 1 ? "light" : "lights"} on` : "All lights off");
    }
    const locks = ids(c.locks).map((id) => this.st(id)).filter((l) => l && !unreachable(l));
    if (locks.length === 1) parts.push(`${nameOf(locks[0], locks[0].entity_id)} ${locks[0].state === "locked" ? "locked" : "unlocked"}`);
    else if (locks.length > 1) {
      const open = locks.filter((l) => l.state !== "locked").length;
      parts.push(open ? `${open} ${open === 1 ? "door" : "doors"} unlocked` : "Doors locked");
    }
    const wx = typeof c.weather === "string" ? this.st(c.weather) : null;
    let weather = "";
    if (wx && !unreachable(wx)) {
      const [words, glyph] = sky(wx.state);
      const temp = typeof wx.attributes.temperature === "number" ? `${Math.round(wx.attributes.temperature)}°` : "";
      const days = (this._forecast || []).slice(0, 5).map((d) => {
        const [dayWords, dayGlyph] = sky(d.condition);
        const name = new Date(d.datetime).toLocaleDateString([], { weekday: "short" });
        return `<div class="day" aria-label="${esc(name)}: ${esc(dayWords)}, ${Math.round(d.temperature)} degrees"><p class="soft">${esc(name)}</p>${icon(dayGlyph)}<p class="hi">${Math.round(d.temperature)}°</p>${typeof d.templow === "number" ? `<p class="soft">${Math.round(d.templow)}°</p>` : ""}</div>`;
      }).join("");
      weather = `<div class="surface wx">${icon(glyph)}<div class="now"><p class="t">${temp}</p><p class="c">${esc(words)} outside</p></div>${days ? `<div class="days">${days}</div>` : ""}</div>`;
    }
    return `<div class="wrap"><div>
        <p class="date">${esc(now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }))}</p>
        <h1>${hello}${whoShown ? `, <em>${esc(whoShown)}</em>` : ""}.</h1>
        ${parts.length ? `<p class="sum">${esc(parts.join(" · "))}</p>` : ""}
      </div>${weather}</div>`;
  }
}

register("console-greeting-card", ConsoleGreetingCard, "Console greeting", "Who's home, what's on, and the weather, in a sentence.");
register("console-scenes-card", ConsoleScenesCard, "Console scenes", "Your scenes, one tap each.");
register("console-lights-card", ConsoleLightsCard, "Console lights", "Lights by room: on and off, brightness and colour.");
register("console-speakers-card", ConsoleSpeakersCard, "Console music and speakers", "Speakers by room: what's playing, play and pause, volume.");
register("console-climate-card", ConsoleClimateCard, "Console climate", "A thermostat you can read from across the room.");
register("console-things-card", ConsoleThingsCard, "Console doors, shades and switches", "Locks ask before unlocking.");
register("console-off-switches-card", ConsoleOffSwitchesCard, "Console off switches", "Switches with a sentence saying what each one means right now.");
