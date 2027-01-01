// One sheet for everything Console asks a person (owner, 2026-12-30: "the screen they need appears in the chat").
//
// Two things live here. The renderer the Add tab was built on: a setup's questions in Console's look (a sign-in,
// fields to fill in, a choice, something to do at the device, a wait), every kind of field, and the room picker
// at the end. And <console-sheet>, which shows one screen with it wherever a card puts it: in the chat under the
// reply that brought it, or over the Devices card. The box builds every screen (screens.py, installer.py); what a
// reply carried only names it. What is typed here goes over plain HTTP to Home Assistant's own setup, or to the
// house's keys, and is forgotten here as soon as it's sent. No model sees any of it.
import { BASE, TOKENS, esc, follow, icon } from "./console-hearth.js";

export const SHEET = `
  .sheet { --tint: var(--h-ember); padding: 28px 24px; text-align: center; background: radial-gradient(110% 280px at 50% -40px, color-mix(in srgb, var(--tint) 50%, transparent), transparent 80%); }
  .sheet h2 { font-size: 28px; margin: 16px 0 0; } .sheet .lead { margin: 8px auto 0; max-width: 25em; color: var(--h-muted-fg); font-size: 16px; white-space: pre-line; overflow-wrap: anywhere; }
  .go { display: flex; align-items: center; justify-content: center; width: 100%; min-height: 52px; margin-top: 22px; padding: 0 20px; border: 0; border-radius: 26px; background: var(--h-ember); color: var(--h-ember-fg); font-size: 17px; font-weight: 600; text-decoration: none; }
  .go.quiet { background: var(--h-secondary); color: var(--h-fg); margin-top: 10px; font-weight: 500; } .go:active { transform: scale(.985); }
  .go.danger { background: var(--h-danger); color: #fff; }
  .go:focus-visible, .pick button:focus-visible, .link:focus-visible, .round:focus-visible { outline: 2px solid var(--h-ember); outline-offset: 2px; }
  .sheet .link { min-height: 44px; margin-top: 8px; padding: 0 12px; }
  .did { list-style: none; margin: 22px auto 0; padding: 0; display: grid; gap: 10px; text-align: start; max-width: 22em; font-size: 15.5px; }
  .did li { display: grid; grid-template-columns: 22px 1fr; gap: 10px; align-items: start; animation: h-rise .3s both; } .did ha-icon { color: var(--h-sage); --mdc-icon-size: 20px; margin-top: 1px; }
  .spin { width: 16px; height: 16px; margin: 3px; border-radius: 50%; border: 2.5px solid var(--h-ember-soft); border-top-color: var(--h-ember); animation: turn .8s linear infinite; } @keyframes turn { to { transform: rotate(1turn); } }
  .turn { margin-top: 22px; padding: 20px 18px 18px; border-radius: 22px; background: var(--h-bg); border: 1px solid var(--h-border); text-align: start; animation: h-rise .3s both; }
  .turn .label { color: var(--h-ember); margin: 0 0 6px; } .turn h3 { margin: 0; font: 400 21px/1.25 var(--h-display); } .turn p { margin: 8px 0 0; font-size: 15.5px; white-space: pre-line; overflow-wrap: anywhere; }
  .turn .bad { color: var(--h-danger); font-weight: 500; } .turn .safe, .safe { display: flex; gap: 8px; font-size: 13px; color: var(--h-muted-fg); text-align: start; } .safe ha-icon { --mdc-icon-size: 16px; margin-top: 1px; flex: none; }
  .turn .go { margin-top: 16px; }
  .group, .turn .group { margin: 24px 0 0; font-size: 11.5px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--h-muted-fg); }
  .f { display: block; margin-top: 16px; font-size: 14px; font-weight: 600; text-align: start; } .f small { display: block; font-weight: 400; font-size: 13px; color: var(--h-muted-fg); margin-top: 5px; } .f small.bad { color: var(--h-danger); }
  .f > input:not([type=checkbox]):not([type=radio]):not([type=color]), .f .three input, .f select, .f textarea { display: block; width: 100%; min-height: 50px; margin-top: 6px; padding: 0 16px; border-radius: 16px; border: 1px solid var(--h-border); background: var(--h-card); color: var(--h-fg); font: inherit; font-size: 16px; font-weight: 400; outline: none; }
  .f textarea { padding: 12px 16px; min-height: 96px; resize: vertical; } .f input[type=color] { display: block; width: 72px; height: 44px; margin-top: 6px; padding: 2px; border-radius: 12px; border: 1px solid var(--h-border); background: var(--h-card); }
  .f input:focus, .f select:focus, .f textarea:focus { border-color: var(--h-ember); box-shadow: 0 0 0 3px var(--h-ember-soft); } .f.check { display: flex; align-items: center; gap: 12px; min-height: 44px; } .f.check input { flex: none; width: 22px; height: 22px; accent-color: var(--h-ember); }
  .f .three { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; } .f .three span { display: block; font-weight: 400; font-size: 12.5px; color: var(--h-muted-fg); margin-top: 4px; }
  fieldset.f { border: 0; padding: 0; min-width: 0; margin-inline: 0; } fieldset.f legend { padding: 0; }
  .boxes { display: grid; gap: 2px; margin-top: 6px; padding: 6px 12px; max-height: 232px; overflow: auto; border-radius: 16px; border: 1px solid var(--h-border); background: var(--h-card); font-weight: 400; font-size: 15.5px; }
  .boxes label { display: flex; align-items: center; gap: 12px; min-height: 44px; } .boxes input { flex: none; width: 22px; height: 22px; margin: 0; accent-color: var(--h-ember); }
  .pick { display: grid; gap: 10px; margin-top: 16px; } .pick button { min-height: 52px; border-radius: 18px; border: 1px solid var(--h-border); background: var(--h-card); font-size: 16px; font-weight: 500; padding: 8px 16px; } .pick button:hover { border-color: var(--h-ember); }
  .tick { width: 88px; height: 88px; border-radius: 50%; margin: 4px auto 0; display: grid; place-items: center; background: var(--h-sage-soft); color: var(--h-sage); animation: pop .45s cubic-bezier(.2,1.6,.4,1) both; } .tick ha-icon { --mdc-icon-size: 46px; } .tick.wait { background: var(--h-ember-soft); color: var(--h-ember); } @keyframes pop { from { transform: scale(.5); opacity: 0; } }
  .new { margin-top: 20px; text-align: start; display: grid; gap: 8px; } .new div { display: flex; align-items: center; gap: 12px; justify-content: space-between; min-height: 48px; padding: 4px 6px 4px 16px; border-radius: 18px; background: var(--h-bg); border: 1px solid var(--h-border); font-weight: 500; }
  .new span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .new select { flex: none; max-width: 50%; min-height: 40px; border: 0; border-radius: 14px; background: var(--h-secondary); color: var(--h-fg); font: inherit; font-size: 14px; padding: 0 10px; }
  @media (prefers-reduced-motion: reduce) { .did li, .turn, .tick, .spin { animation: none; transition: none; } }
`;

// --- a setup's question, in Console's look (what the Add tab draws, and the chat) -----------------------

export function field(f, i) {
  const name = `name="f${i}"`, help = f.error ? `<small class="bad">${esc(f.error)}</small>` : f.help ? `<small>${esc(f.help)}</small>` : "", label = `${esc(f.label)}${f.required ? "" : ` <span class="soft">(optional)</span>`}`;
  if (f.kind === "boolean") return `<label class="f check"><input type="checkbox" ${name}${f.value ? " checked" : ""}><span>${label}${help}</span></label>`;
  if (f.kind === "many") return `<fieldset class="f"><legend>${label}</legend><div class="boxes">${(f.options || []).map((o) => `<label><input type="checkbox" ${name} value="${esc(o.value)}"${Array.isArray(f.value) && f.value.includes(o.value) ? " checked" : ""}>${esc(o.label)}</label>`).join("")}</div>${help}</fieldset>`;
  if (f.kind === "select") return `<label class="f">${label}<select ${name}>${f.value === undefined ? `<option value="">Choose…</option>` : ""}${(f.options || []).map((o) => `<option value="${esc(o.value)}"${String(f.value) === String(o.value) ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>${help}</label>`;
  if (f.kind === "lines") return `<label class="f">${label}<textarea ${name} rows="3" autocapitalize="none" spellcheck="false">${esc(f.value ?? "")}</textarea><small>One on each line.</small>${help}</label>`;
  if (f.kind === "time" || f.kind === "date" || f.kind === "color") return `<label class="f">${label}<input ${name} type="${f.kind}" value="${esc(f.kind === "time" ? String(f.value ?? "").slice(0, 5) : f.value ?? "")}">${help}</label>`;
  if (f.kind === "datetime") return `<label class="f">${label}<input ${name} type="datetime-local" value="${esc(String(f.value ?? "").replace(" ", "T").slice(0, 16))}">${help}</label>`;
  if (f.kind === "duration") {
    const now = f.value || {}, part = (key, words) => `<label><input name="f${i}.${key}" type="text" inputmode="numeric" aria-label="${esc(f.label)}: ${words}" value="${esc(now[key] ?? "")}"><span>${words}</span></label>`;
    return `<div class="f" role="group" aria-label="${esc(f.label)}">${label}<div class="three">${part("hours", "hours")}${part("minutes", "minutes")}${part("seconds", "seconds")}</div>${help}</div>`;
  }
  const code = /code|pin|otp|2fa/i.test(f.name), mail = /mail/i.test(f.name) || /mail/i.test(f.label);
  const kind = f.kind === "password" ? `type="password" autocomplete="current-password"` : code ? `type="text" inputmode="${/pin|2fa|otp/i.test(f.name) ? "numeric" : "text"}" autocomplete="one-time-code"` : f.kind === "number" ? `type="text" inputmode="decimal"` : mail ? `type="email" autocomplete="username"` : /user/i.test(f.name) ? `type="text" autocomplete="username"` : `type="text" autocomplete="off"`;
  return `<label class="f">${label}<input ${name} ${kind} autocapitalize="none" spellcheck="false" value="${esc(f.value ?? "")}">${help}</label>`;
}

// `words.look_again` is the catalogue's own label for looking on the network once more.
export function need(ask, words = {}) {
  const links = (ask.links || []).map((u, i) => `<a class="go${ask.kind === "wait" && !i ? "" : " quiet"}" href="${esc(u)}" target="_blank" rel="noopener noreferrer">Open ${esc(new URL(u).hostname.replace(/^www\./, ""))}</a>`).join("");
  const bad = ask.error ? `<p class="bad" role="alert">${esc(ask.error)}</p>` : "";
  const top = `<p class="label">Your turn</p><h3>${esc(ask.title)}</h3>${ask.text ? `<p>${esc(ask.text)}</p>` : ""}${bad}`;
  // The address is an integration's own, or Music Assistant's: only a web address or a page of this house is a link.
  const signIn = /^(https?:\/\/|\/(?!\/))/i.test(ask.link || "") ? ask.link : "#";
  if (ask.kind === "sign_in") return `<div class="turn">${top}<a class="go" href="${esc(signIn)}" target="_blank" rel="noopener">${esc(ask.label)}</a></div>`;
  if (ask.kind === "wait") return `<div class="turn" role="status">${top}${links}<p class="safe"><span class="spin"></span>${ask.listening ? "I'm listening for it. I'll carry on by myself." : "I'll carry on as soon as it's done."}</p></div>`;
  if (ask.kind === "do") return `<div class="turn">${top}${links}<button class="go" data-act="did">${esc(ask.label)}</button></div>`;
  if (ask.kind === "choose") return `<div class="turn">${top}<div class="pick">${ask.options.map((o) => `<button data-act="choose" data-value="${esc(o.value)}">${esc(o.label)}</button>`).join("")}</div></div>`;
  const again = ask.again ? `<button class="go quiet" type="button" data-act="relook">${esc(words.look_again || "Look again")}</button>` : "";
  let group = "";
  const fields = ask.fields.map((f, i) => { const head = (f.group || "") !== group ? `<p class="group">${esc(f.group || "")}</p>` : ""; group = f.group || ""; return head + field(f, i); }).join("");
  return `<form class="turn" novalidate>${top}${links}${fields}
    ${ask.secret ? `<p class="safe">${icon("lock-outline")}<span>This goes straight into your own house's setup. The AI never sees it.</span></p>` : ""}<button class="go" type="submit">${esc(ask.label)}</button>${again}</form>`;
}

// What a form holds, as the setup takes it. { values } or { missing: the first box that has to be filled in }.
export function values(form, fields) {
  const out = {}; let missing = null;
  fields.forEach((f, i) => {
    let at = form.elements[`f${i}`], value;
    if (f.kind === "duration") {
      at = form.elements[`f${i}.hours`]; value = {};
      for (const key of ["hours", "minutes", "seconds"]) { const typed = form.elements[`f${i}.${key}`].value.trim(); if (/^\d+$/.test(typed)) value[key] = Number(typed); }
      if (!Object.keys(value).length) value = "";
    } else if (f.kind === "many") {
      const boxes = [...form.querySelectorAll(`input[name="f${i}"]`)];
      at = boxes[0]; value = boxes.filter((box) => box.checked).map((box) => box.value);
      if (f.required && !value.length) value = "";
    } else value = f.kind === "boolean" ? at.checked : f.kind === "datetime" ? at.value.replace("T", " ") : at.value;
    if (value === "" || value === undefined) { if (f.required && !missing && at) missing = at; } else out[f.name] = value;
  });
  return missing ? { missing } : { values: out };
}

// Make a drawn question answer: `answer(values)` is called with what was typed.
export function ready(root, ask, answer) {
  const form = root.querySelector("form");
  if (!form) return;
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const got = values(form, ask.fields);
    if (got.missing) { got.missing.focus(); got.missing.style.borderColor = "var(--h-danger)"; return; }
    answer(got.values);
  });
  const first = form.querySelector("input, select, textarea");
  if (first && matchMedia("(pointer: fine)").matches) first.focus({ preventScroll: true });
}

// What a finished setup brought, with a room to pick for each new device.
export function brought(result) {
  const rooms = (now) => `<option value="">Which room?</option>${result.rooms.map((a) => `<option value="${esc(a.id)}"${a.id === now ? " selected" : ""}>${esc(a.name)}</option>`).join("")}`;
  const news = result.rooms.length ? result.devices.map((d) => `<div><span>${esc(d.name)}</span><select data-device="${esc(d.id)}" aria-label="Room for ${esc(d.name)}">${rooms(d.room)}</select></div>`).join("") : "";
  return news ? `<div class="new">${news}</div>` : "";
}
export function roomy(root, hass, setup) {
  root.querySelectorAll(".new select").forEach((at) => at.addEventListener("change", () => {
    if (at.value) hass.callWS({ type: "console/setup/room", setup_id: setup.id, device_id: at.dataset.device, area_id: at.value }).catch(() => { at.value = ""; });
  }));
}

// Over plain HTTP with the address this house is open at: some makers send the person back to it.
export async function post(hass, path, body) {
  const reply = await hass.fetchWithAuth(path, { method: "POST", headers: { "Content-Type": "application/json", "HA-Frontend-Base": location.origin }, body: JSON.stringify(body) });
  const said = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(said.message || "");
  return said;
}

// --- <console-sheet>: one screen, wherever a card puts it ----------------------------------------------

const OWN = `
  :host { display: block; font-family: var(--h-sans); color: var(--h-fg); }
  .card { position: relative; border-radius: 24px; background: var(--h-card); border: 1px solid var(--h-border); box-shadow: var(--h-shadow); overflow: hidden; animation: h-rise .28s cubic-bezier(.2,.7,.2,1) both; }
  .sheet { padding: 22px 20px 20px; text-align: start; }
  .sheet h2 { margin: 0 44px 0 0; font-size: 23px; line-height: 1.2; overflow-wrap: anywhere; } .sheet .lead { margin: 6px 0 0; max-width: none; font-size: 15px; }
  .close { position: absolute; z-index: 1; top: 10px; right: 10px; width: 44px; height: 44px; }
  .did { margin: 16px 0 0; max-width: none; } .turn { margin-top: 16px; }
  .tick { width: 56px; height: 56px; margin: 0; } .tick ha-icon { --mdc-icon-size: 30px; } .ended { display: flex; align-items: center; gap: 14px; } .ended h2 { margin: 0; }
  .part { display: grid; grid-template-columns: 1fr auto auto; align-items: center; gap: 4px 14px; padding: 12px 0; border-top: 1px solid var(--h-border); } .part:first-of-type { border-top: 0; }
  .part .n { font-weight: 600; font-size: 15px; min-width: 0; overflow-wrap: anywhere; } .part .n small { display: block; font-weight: 400; font-size: 12.5px; color: var(--h-muted-fg); }
  .part label { display: flex; align-items: center; gap: 8px; min-height: 44px; font-size: 14px; white-space: nowrap; } .part input { width: 20px; height: 20px; accent-color: var(--h-ember); margin: 0; }
  .part .mainly { grid-column: 1 / -1; min-height: 36px; color: var(--h-muted-fg); }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 14px; min-height: 52px; padding: 8px 0; border-top: 1px solid var(--h-border); font-size: 15px; font-weight: 500; } .row:first-of-type { border-top: 0; }
  .rows { margin-top: 12px; } .row > span:first-child { min-width: 0; overflow-wrap: anywhere; } .row select, .row input { flex: none; width: min(46%, 220px); min-height: 44px; padding: 0 12px; border-radius: 14px; border: 1px solid var(--h-border); background: var(--h-card); color: var(--h-fg); font: inherit; }
  .row .num { flex: none; display: flex; align-items: center; justify-content: flex-end; gap: 8px; width: min(46%, 220px); font-weight: 400; color: var(--h-muted-fg); } .row .num input { flex: 1; width: auto; min-width: 0; }
  .row select:focus, .row input:focus { outline: none; border-color: var(--h-ember); box-shadow: 0 0 0 3px var(--h-ember-soft); } .switch:focus-visible { outline: 2px solid var(--h-ember); outline-offset: 2px; } .switch[aria-checked="true"] { background: var(--h-ember); }
  .said { display: flex; align-items: center; gap: 8px; min-height: 22px; margin: 10px 0 0; font-size: 14.5px; color: var(--h-sage); } .said.bad { color: var(--h-danger); } .said ha-icon { --mdc-icon-size: 18px; flex: none; } .said .link { margin: 0; min-height: 32px; text-decoration: underline; }
  .danger-link { color: var(--h-danger); } .ask { margin: 18px 0 0; font-size: 15.5px; }
  .ends { display: flex; flex-wrap: wrap; gap: 4px 16px; align-items: center; justify-content: space-between; margin-top: 6px; } .ends .go { flex: 1 1 100%; margin-top: 10px; } .sheet > .go[data-k=done] { margin-top: 10px; }
  @media (max-width: 420px) { .part { grid-template-columns: 1fr 1fr; } .part .n { grid-column: 1 / -1; } .sheet { padding: 20px 16px 16px; } }
  @media (prefers-reduced-motion: reduce) { .card { animation: none; } }
`;

class ConsoleSheet extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${TOKENS}${BASE}${SHEET}${OWN}</style><section class="card" aria-labelledby="what"><button class="round close" data-act="close" aria-label="Close">${icon("close")}</button><div class="sheet"></div></section>`;
    this._sheet = root.querySelector(".sheet");
    this._lines = []; // what was done, in the order it was done
    root.addEventListener("click", (event) => { const at = event.target.closest("[data-act]"); if (at) this._act(at.dataset.act, at); });
    root.addEventListener("change", (event) => this._changed(event.target));
    root.addEventListener("keydown", (event) => {
      if (event.key === "Escape") { event.stopPropagation(); this.close(); }
      if (event.key === "Enter" && event.target.matches(".dev input[name=name], .row input")) { event.preventDefault(); this._changed(event.target); }
    });
  }

  set hass(hass) { this._hass = hass; follow(this, hass); }
  get hass() { return this._hass; }
  disconnectedCallback() { this._drop(); }

  // Show a screen: { show: "device" | "options" | "secret" | "app" | "setup", ... } as it came beside a reply.
  async open(screen) {
    this._screen = screen; this._lines = []; this._over = false;
    this._head(screen.title || "", `<ul class="did" role="status"><li class="busy"><span class="spin"></span><span>One moment…</span></li></ul>`);
    if (screen.show === "setup") { if (screen.id) this._followSetup(screen.id); else this._offer(screen); return; }
    try { this._show(await this._hass.callWS({ type: "console/screen/open", screen })); } catch (error) { this._gone((error && error.message) || "That didn't open. Check the connection and try again."); }
  }

  // Close it. A setup that's still going is stopped: nobody comes back to half a setup they waved away.
  close() {
    if (this._over) return;
    this._over = true;
    const setup = this._setup;
    this._drop();
    if (setup && (setup.status === "working" || setup.status === "yours")) this._hass.callWS({ type: "console/setup/stop", setup_id: setup.id }).catch(() => {});
    const title = (this._view && this._view.title) || (this._screen && this._screen.title) || "it";
    const said = this._lines.length ? this._lines.slice(-3).join(" ") : `Closed ${title}. Nothing was changed.`;
    this.dispatchEvent(new CustomEvent("console-sheet-closed", { detail: { said, title, changed: this._lines.length > 0 }, bubbles: true, composed: true }));
  }

  _head(title, body) { this._sheet.innerHTML = `<h2 id="what" tabindex="-1">${esc(title)}</h2>${body}`; }
  _gone(why) { this._head((this._screen && this._screen.title) || "", `<p class="lead" role="status">${esc(why)}</p><button class="go quiet" data-act="close">Close</button>`); }

  _show(view) {
    if (!view || view.gone) { this._gone((view && view.gone) || "That isn't in this house any more."); return; }
    this._view = view;
    if (view.show === "setup") { this._screen = { ...this._screen, title: view.title }; this._head(view.title, ""); this._followSetup(view.setup.id, view.setup); return; }
    if (view.show === "device") this._device(view);
    else if (view.show === "app") this._app(view);
    else if (view.show === "secret") this._secret(view);
  }

  _said() {
    const last = this._lines[this._lines.length - 1];
    return `<p class="said${this._bad ? " bad" : ""}" role="status" aria-live="polite">${last || this._bad ? `${icon(this._bad ? "alert-circle-outline" : "check")}<span>${esc(this._bad || last)}</span>${!this._bad && this._undo && this._undo.length ? `<button class="link" data-act="undo">${esc(this._view.words.undo)}</button>` : ""}` : ""}</p>`;
  }

  // --- a device ---
  _device(v) {
    const w = v.words, keep = this.shadowRoot.activeElement && this.shadowRoot.activeElement.dataset.k;
    const part = (p) => `<div class="part"><span class="n">${esc(p.name)}${p.main ? `<small>${esc(w.main)}</small>` : ""}</span>
      ${p.fixed ? "<span></span>" : `<label><input type="checkbox" data-k="use:${esc(p.id)}" data-op="use" data-id="${esc(p.id)}"${p.on ? " checked" : ""}>${esc(w.in_use)}</label>`}
      <label><input type="checkbox" data-k="shown:${esc(p.id)}" data-op="shown" data-id="${esc(p.id)}"${p.shown ? " checked" : ""}${p.on ? "" : " disabled"}>${esc(w.shown)}</label>
      ${p.control && p.on && p.shown && !p.main ? `<label class="mainly"><input type="radio" name="main" data-k="main:${esc(p.id)}" data-op="main" data-id="${esc(p.id)}">${esc(w.main)}</label>` : ""}</div>`;
    const ends = this._asking
      ? `<p class="ask" role="alert">${esc(v.remove.ask)}</p><button class="go danger" data-act="yes-remove" data-k="yes">${esc(w.yes_remove)}</button><button class="go quiet" data-act="keep" data-k="keep">${esc(w.keep)}</button>`
      : `<div class="ends"><button class="go" data-act="close" data-k="done">${esc(w.done)}</button>
          ${v.more ? `<button class="link" data-act="more" data-k="more">${esc(w.more)}</button>` : "<span></span>"}
          ${v.remove.ask ? `<button class="link danger-link" data-act="remove" data-k="remove">${esc(w.remove)}</button>` : ""}</div>`;
    this._head(v.title, `${v.maker ? `<p class="lead">${esc(v.maker)}</p>` : ""}<div class="dev">
      <label class="f">${esc(w.name)}<input name="name" data-k="name" type="text" autocomplete="off" maxlength="80" value="${esc(v.name)}"></label>
      <label class="f">${esc(w.room)}<select name="room" data-k="room">${v.room ? "" : `<option value="">${esc(w.no_room)}</option>`}${v.rooms.map((r) => `<option value="${esc(r.id)}"${r.id === v.room ? " selected" : ""}>${esc(r.name)}</option>`).join("")}</select></label>
      ${v.can_house ? `<label class="f check"><input type="checkbox" name="house" data-k="house"${v.house ? " checked" : ""}><span>${esc(w.house)}</span></label>` : ""}
      ${v.parts.length ? `<p class="group">${esc(w.parts)}</p>${v.parts.map(part).join("")}${v.left ? `<p class="soft small">And ${v.left} more.</p>` : ""}` : ""}
      ${this._said()}${ends}</div>`);
    const back = keep && this._sheet.querySelector(`[data-k="${CSS.escape(keep)}"]`);
    if (back) back.focus({ preventScroll: true });
  }

  // --- an app's own settings ---
  _app(v) {
    const keep = this.shadowRoot.activeElement && this.shadowRoot.activeElement.dataset.k;
    const row = (f) => {
      const at = `data-k="set:${esc(f.id)}" data-op="set" data-id="${esc(f.id)}" aria-label="${esc(f.say)}"`;
      if (f.kind === "switch") return `<div class="row"><span>${esc(f.say)}</span><button class="switch" role="switch" aria-checked="${f.value ? "true" : "false"}" data-act="flip" ${at}></button></div>`;
      if (f.kind === "select") return `<label class="row"><span>${esc(f.say)}</span><select ${at}>${f.options.map((o) => `<option${o === f.value ? " selected" : ""}>${esc(o)}</option>`).join("")}</select></label>`;
      if (f.kind === "number") return `<label class="row"><span>${esc(f.say)}</span><span class="num"><input type="number" ${at} value="${esc(f.value)}"${f.min != null ? ` min="${esc(f.min)}"` : ""}${f.max != null ? ` max="${esc(f.max)}"` : ""}${f.step != null ? ` step="${esc(f.step)}"` : ""}>${f.unit ? `<span>${esc(f.unit)}</span>` : ""}</span></label>`;
      return `<label class="row"><span>${esc(f.say)}</span><input type="${f.hidden ? "password" : "text"}" autocomplete="off" ${at} value="${esc(f.value)}"></label>`;
    };
    this._head(v.title, `${v.fields.length ? `<div class="rows">${v.fields.map(row).join("")}</div>` : `<p class="lead">${esc(v.words.none)}</p>`}${this._said()}<button class="go" data-act="close" data-k="done">${esc(v.words.done)}</button>`);
    const back = keep && this._sheet.querySelector(`[data-k="${CSS.escape(keep)}"]`);
    if (back) back.focus({ preventScroll: true });
  }

  // --- one key or password ---
  _secret(v) {
    const whose = [v.username, v.site].filter(Boolean).join(" · ");
    this._head(v.title, `${whose ? `<p class="lead">${esc(whose)}</p>` : ""}<form class="secret" novalidate>
      <label class="f">${esc(v.label)}<input name="secret" type="password" autocomplete="off" autocapitalize="none" spellcheck="false" maxlength="4096"></label>
      <p class="safe" style="margin-top:12px">${icon("lock-outline")}<span>${esc(v.help)}</span></p><p class="said bad" role="alert" hidden></p>
      <button class="go" type="submit">${esc(v.words.save)}</button></form>`);
    const form = this._sheet.querySelector("form"), box = form.elements.secret, bad = form.querySelector(".said");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!box.value) { box.focus(); box.style.borderColor = "var(--h-danger)"; return; }
      const send = { label: v.label, kind: v.kind, site: v.site, username: v.username, secret: box.value };
      box.value = ""; form.querySelector("button").disabled = true; // it's on its way: nothing of it stays on the page
      try { const came = await post(this._hass, "/api/console/screen/secret", send); this._lines.push(came.said); this.close(); }
      catch (error) { form.querySelector("button").disabled = false; bad.hidden = false; bad.textContent = error.message || "That didn't go through. Try it once more."; box.focus(); }
    });
    if (matchMedia("(pointer: fine)").matches) box.focus({ preventScroll: true });
  }

  async _change(change) {
    const screen = this._screen.show === "device" ? { show: "device", device: this._view.device } : this._screen;
    let came;
    try { came = await this._hass.callWS({ type: "console/screen/change", screen, change }); } catch (error) { came = { ok: false, said: (error && error.message) || "That didn't go through." }; }
    this._bad = came.ok ? "" : came.said;
    if (came.ok) { this._lines.push(came.said); this._undo = came.undo || []; }
    if (came.over) { this.close(); return; }
    if (came.view) this._view = came.view;
    this._asking = false;
    if (this._view.show === "device") this._device(this._view); else this._app(this._view);
  }

  _changed(at) {
    const v = this._view;
    if (!v || this._over) return;
    if (v.show === "device") {
      if (at.name === "name") { const value = at.value.trim(); if (value && value !== v.name) this._change({ op: "rename", value }); else at.value = v.name; }
      else if (at.name === "room" && at.value) this._change({ op: "room", value: at.value });
      else if (at.name === "house") this._change({ op: "house", value: at.checked });
      else if (at.dataset.op === "use") this._change({ op: at.checked ? "enable" : "disable", entity: at.dataset.id });
      else if (at.dataset.op === "shown") this._change({ op: at.checked ? "show" : "hide", entity: at.dataset.id });
      else if (at.dataset.op === "main") this._change({ op: "main", entity: at.dataset.id });
    } else if (v.show === "app" && at.dataset.op === "set") {
      const f = v.fields.find((x) => x.id === at.dataset.id);
      if (f) this._change({ entity: f.id, value: f.kind === "switch" ? at.checked : at.value });
    }
  }

  async _act(act, at) {
    if (act === "close") this.close();
    else if (act === "remove") { this._asking = true; this._device(this._view); const keep = this._sheet.querySelector("[data-k=keep]"); if (keep) keep.focus(); }
    else if (act === "keep") { this._asking = false; this._device(this._view); const again = this._sheet.querySelector("[data-k=remove]"); if (again) again.focus(); }
    else if (act === "yes-remove") this._change({ op: "remove", yes: true });
    else if (act === "more") { const more = this._view.more; this._view = null; this.open({ show: "options", entry: more.entry, how: more.how, title: more.title }); }
    else if (act === "undo") {
      const ids = this._undo; this._undo = [];
      const came = await this._hass.callWS({ type: "console/screen/undo", change_ids: ids, screen: { show: "device", device: this._view.device } }).catch(() => ({ ok: false, said: "That couldn't be put back." }));
      this._bad = came.ok ? "" : came.said;
      if (came.ok) this._lines.push(came.said);
      if (came.view) this._view = came.view;
      this._device(this._view);
    }
    else if (act === "flip") this._change({ entity: at.dataset.id, value: at.getAttribute("aria-checked") !== "true" });
    else if (act === "choose") this._answer({ choice: at.dataset.value });
    else if (act === "did") this._answer({});
    else if (act === "start") this._begin();
    else if (act === "take-out") this._takeOut();
    else if (act === "link") { const to = at.dataset.to; this.close(); history.pushState(null, "", to); window.dispatchEvent(new CustomEvent("location-changed", { bubbles: true, composed: true })); }
  }

  // --- a setup: something being added, or something already here being changed ---
  _offer(screen) {
    this._head(screen.title, `<p class="lead">One tap starts it. I'll only ask for what needs you.</p><button class="go" data-act="start">Set up ${esc(screen.title)}</button>`);
  }
  async _begin() {
    const screen = this._screen;
    this._head(screen.title, `<ul class="did" role="status"><li class="busy"><span class="spin"></span><span>Setting up ${esc(screen.title)}.</span></li></ul>`);
    try { const setup = await post(this._hass, "/api/console/setup", { what: screen.domain, language: this._hass.language }); if (!this._over) this._followSetup(setup.id, setup); }
    catch (error) { this._gone(error.message || "That didn't start. Check the connection and try again."); }
  }
  async _followSetup(id, first) {
    this._drop();
    const mine = (this._run = {});
    this._drawn = {};
    const show = (setup) => {
      if (this._run !== mine) return;
      if (setup) this._drawSetup(setup);
      else if (this._screen.domain && !this._setup) { this._drop(); this._offer(this._screen); } // read back later, and that setup is long over: one tap starts it afresh
      else this._gone("That setup is over. Ask me again and I'll start it afresh.");
    };
    mine.show = show;
    if (first) show(first);
    try {
      const stop = await this._hass.connection.subscribeMessage(show, { type: "console/setup/follow", setup_id: id }, { resubscribe: false });
      if (this._run === mine) this._unfollow = stop; else stop().catch(() => {});
    } catch (error) { if (this._run === mine && !first) this._gone("That didn't open. Check the connection and try again."); }
  }
  _drawSetup(setup) {
    this._setup = setup;
    const title = this._screen.title || setup.name, r = setup.result || {};
    const now = setup.status === "working" || setup.status === "yours" ? "going" : setup.status;
    if (this._drawn.now !== now) {
      this._drawn = { now };
      if (now === "done") {
        this._lines.push(r.says);
        this._sheet.innerHTML = `<div class="ended"><div class="tick${r.working ? "" : " wait"}">${icon(r.working ? "check" : "timer-sand")}</div><h2 id="what" tabindex="-1">${esc(title)}</h2></div><p class="lead" role="status">${esc(r.says)}</p>
          ${brought(r)}<div class="ends"><button class="go" data-act="close">Done</button>${setup.how ? "" : `<span></span><button class="link" data-act="take-out">Take it out again</button>`}</div>`;
        roomy(this._sheet, this._hass, setup);
        return;
      }
      if (now === "stopped") {
        this._lines.push(r.why);
        const out = r.link && /^https?:/.test(r.link);
        this._head(title, `<p class="lead" role="status">${esc(r.why)}</p>
          ${r.link ? (out ? `<a class="go" href="${esc(r.link)}" target="_blank" rel="noopener noreferrer">${esc(r.label)}</a>` : `<button class="go" data-act="link" data-to="${esc(r.link)}">${esc(r.label)}</button>`) : ""}<button class="go quiet" data-act="close">${r.skip ? "Skip it for now" : "Close"}</button>`);
        return;
      }
      this._head(title, `<ul class="did" role="status"></ul><div class="need"></div>`);
    } else if (now !== "going") return;
    const did = this._sheet.querySelector(".did"), needs = this._sheet.querySelector(".need"), working = setup.status === "working";
    const wait = did.querySelector(".busy"); if (wait) wait.remove();
    const last = working ? setup.log.length - 1 : setup.log.length;
    for (let i = did.children.length; i < Math.max(last, 0); i += 1) did.insertAdjacentHTML("beforeend", `<li>${icon("check")}<span>${esc(setup.log[i].text)}</span></li>`);
    if (working) did.insertAdjacentHTML("beforeend", `<li class="busy"><span class="spin"></span><span>${esc(setup.log.length ? setup.log[last].text : "One moment…")}</span></li>`);
    const key = `${setup.turn} ${JSON.stringify(setup.ask)}`;
    if (this._drawn.ask !== key) { this._drawn.ask = key; needs.innerHTML = setup.ask ? need(setup.ask) : ""; if (setup.ask) ready(needs, setup.ask, (typed) => this._answer(typed)); }
  }
  async _answer(typed) {
    const setup = this._setup, run = this._run, needs = this._sheet.querySelector(".need");
    for (const button of needs.querySelectorAll("button")) button.disabled = true;
    try {
      const now = await post(this._hass, `/api/console/setup/${setup.id}`, typed);
      if (run && run.show && this._setup === setup) run.show(now); // in case the live line dropped meanwhile
    } catch (error) {
      for (const button of needs.querySelectorAll("button")) button.disabled = false;
      const say = needs.querySelector(".bad") || needs.querySelector(".turn").appendChild(Object.assign(document.createElement("p"), { className: "bad" }));
      say.textContent = error.message || "That didn't go through. Try it once more.";
    }
  }
  async _takeOut() {
    const done = await this._hass.callWS({ type: "console/setup/remove", setup_id: this._setup.id }).catch(() => ({}));
    if (done.ok) { this._lines = [`Took ${this._screen.title || this._setup.name} out again.`]; this.close(); }
    else this._sheet.querySelector(".lead").textContent = "I couldn't take it out. Try again in a moment.";
  }
  _drop() { this._run = null; if (this._unfollow) { this._unfollow().catch(() => {}); this._unfollow = null; } }
}

if (!customElements.get("console-sheet")) customElements.define("console-sheet", ConsoleSheet);
