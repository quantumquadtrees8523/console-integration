// "Keys", a tab of Console settings (vault.py): the house's passwords, keys and notes. For administrators.
// The list has no secret in it. One is fetched when its person taps Show or Copy, and forgotten again when the row closes.
// Whatever carries a secret goes over a web request of its own, never the websocket (vault.py says why).
// Every sentence here comes from the box (wording.VAULT_WORDS), so the page and the chat say the same things.
import { TOKENS, BASE, follow } from "./console-hearth.js";

const STYLE = `
  :host { display: block; background: none; }
  .surface { margin-bottom: 14px; }
  .surface > h2 { margin: 0 0 6px; }
  .about { margin: 0 0 14px; font-size: 15px; }
  .rows { list-style: none; margin: 0; padding: 0; }
  .rows > li { border-top: 1px solid var(--h-border); padding: 12px 0; }
  .rows > li:first-child { border-top: 0; padding-top: 2px; }
  .top { display: flex; align-items: center; gap: 12px; min-height: 44px; }
  .who { flex: 1; min-width: 0; }
  .who .name { font-size: 15.5px; }
  .waiting .badge { background: var(--h-ember-soft); color: var(--h-fg); }
  .acts { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
  .pill { min-height: 40px; }
  .value { display: block; margin: 10px 0 0; padding: 10px 12px; border-radius: 14px; background: var(--h-muted); font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace; font-size: 14px; overflow-wrap: anywhere; white-space: pre-wrap; user-select: all; }
  .note { margin: 8px 0 0; font-size: 14px; white-space: pre-wrap; overflow-wrap: anywhere; }
  form { display: grid; gap: 12px; margin-top: 12px; }
  label { display: grid; gap: 6px; font-size: 13px; font-weight: 600; color: var(--h-muted-fg); }
  input, select, textarea { font: inherit; font-size: 16px; font-weight: 400; min-height: 46px; padding: 8px 14px; border: 1px solid var(--h-border); border-radius: 14px; background: var(--h-bg); color: var(--h-fg); width: 100%; }
  textarea { min-height: 76px; resize: vertical; }
  input:focus, select:focus, textarea:focus { outline: none; border-color: var(--h-ember); }
  .kinds { display: flex; flex-wrap: wrap; gap: 8px; }
  .kinds .pill[aria-pressed="true"] { background: var(--h-primary); color: var(--h-primary-fg); }
  .said { margin: 0 0 14px; padding: 12px 14px; border-radius: 14px; background: var(--h-ember-soft); font-size: 15px; }
  .said.bad { background: none; border: 1px solid var(--h-danger); }
  .phrase { display: grid; grid-template-columns: repeat(auto-fill, minmax(118px, 1fr)); gap: 8px; margin: 12px 0; padding: 0; list-style: none; counter-reset: word; }
  .phrase li { counter-increment: word; padding: 9px 12px; border-radius: 12px; background: var(--h-muted); font-size: 16px; font-weight: 500; }
  .phrase li::before { content: counter(word) "  "; color: var(--h-muted-fg); font-weight: 400; font-variant-numeric: tabular-nums; }
  .foot { margin: 12px 0 0; font-size: 13px; }
  @media (max-width: 520px) { .surface { padding: 16px; } .acts .pill { flex: 1 1 auto; } }`;

const esc = (text) => String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (name) => `<ha-icon icon="mdi:${name}" aria-hidden="true"></ha-icon>`;
const ICONS = { login: "account-key-outline", key: "key-variant", note: "note-text-outline" };
const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : "");
const listed = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

class ConsoleKeys extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `<style>${TOKENS}${BASE}${STYLE}</style><div class="page"><p class="soft">Reading…</p></div>`;
    this._page = this.shadowRoot.querySelector(".page");
    this._got = null; this._open = null; this._editing = null; this._shown = null; this._phrase = null; this._said = null; this._draft = {};
    this._page.addEventListener("click", (event) => { const el = event.target.closest("[data-do]"); if (el) { event.preventDefault(); this._do(el.dataset.do, el.dataset); } });
    this._page.addEventListener("submit", (event) => { event.preventDefault(); this._do(event.target.dataset.form, {}); });
    this._page.addEventListener("input", (event) => { if (event.target.name) this._draft[event.target.name] = event.target.value; });   // kept if the page draws again
  }
  set hass(hass) { const first = !this._hass; this._hass = hass; follow(this, hass); if (first && this.isConnected) this._read(); }
  // The entry to open with only its secret left to type: where Console's "Type it in" button leads (#keys=<id>).
  set entry(id) { this._wanted = id || null; this._want(); }
  connectedCallback() { if (this._hass) this._read(); }
  disconnectedCallback() { this._shown = null; this._phrase = null; this._draft = {}; }   // nothing secret stays behind on a page nobody is looking at

  async _read() {
    try { this._got = await this._hass.callWS({ type: "console/vault" }); }
    catch (error) { this._got = { error: (error && error.message) || "Console didn't answer. Try again in a moment." }; }
    this._want();
    this._draw();
  }
  _want() {
    const row = this._got && !this._got.error && this._wanted && this._got.entries.find((entry) => entry.id === this._wanted);
    if (!row) return;
    this._wanted = null; this._open = row.id; this._editing = row.id; this._draft = {}; this._shown = null;
    this._draw();
    this.shadowRoot.querySelector("input[name=secret],textarea[name=secret]")?.focus();
  }
  async _ask(body) {
    const answer = await this._hass.fetchWithAuth("/api/console/vault", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const got = await answer.json().catch(() => ({}));
    if (!answer.ok) throw new Error(got.message || "That didn't work. Try again.");
    return got;
  }

  async _do(what, at) {
    const w = this._got.words;
    try {
      if (what === "open") { this._open = this._open === at.id ? null : at.id; this._editing = null; this._shown = null; this._draft = {}; }
      else if (what === "add") { this._editing = "new"; this._open = null; this._shown = null; this._draft = { kind: "login" }; }
      else if (what === "kind") this._draft.kind = at.kind;
      else if (what === "cancel") { this._editing = null; this._draft = {}; }
      else if (what === "change") { this._editing = at.id; this._shown = null; this._draft = {}; }
      else if (what === "show") this._shown = this._shown ? null : await this._ask({ do: "show", entry: at.id });
      else if (what === "copy") {
        const got = await this._ask({ do: "show", entry: at.id });
        await navigator.clipboard.writeText(got.secret || got.note);
        this._said = { text: w.copied };
      } else if (what === "forget") {
        const row = this._got.entries.find((entry) => entry.id === at.id);
        const uses = row.used_by.length ? ` ${w.forget_uses.replace("{names}", listed(row.used_by))}` : "";
        if (!confirm(w.forget_sure.replace("{label}", row.label) + uses)) return;
        await this._hass.callWS({ type: "console/vault/forget", entry: at.id });
        this._open = null; this._said = { text: w.forgotten };
        return this._read();
      } else if (what === "save") {
        const d = this._draft, id = this._editing;
        const sent = id === "new" ? { do: "add", kind: d.kind || "login" } : { do: "change", entry: id };
        for (const part of ["label", "site", "username", "secret", "note"]) if (d[part] !== undefined && (id === "new" || d[part] !== "" || part !== "secret")) sent[part] = d[part];
        const got = await this._ask(sent);
        this._editing = null; this._draft = {}; this._open = null;
        this._said = { text: [w.saved, got.pushed ? got.pushed.says : ""].filter(Boolean).join(" ") };
        return this._read();
      } else if (what === "phrase") {
        if (this._got.phrase_at && !confirm(w.phrase_again_sure)) return;
        this._phrase = (await this._ask({ do: "phrase" })).phrase;
        // Console's Mac app can keep it, sealed with that Mac's Keychain. It says true only when it did.
        const keep = window.consoleNative && window.consoleNative.keepCode;
        this._kept = keep ? (await keep("keys", this._phrase, this._hass.config.location_name).catch(() => false)) === true : false;
      } else if (what === "phrase-file") {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([w.phrase_file.replace("{phrase}", this._phrase)], { type: "text/plain" }));
        link.download = "console-recovery-phrase.txt"; link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        return;
      } else if (what === "phrase-done") { this._phrase = null; return this._read(); }
      else if (what === "restore") {
        const got = await this._ask({ do: "restore", phrase: this._draft.phrase || "" });
        this._draft = {}; this._said = { text: w.restored.replace("{count}", got.restored) };
        return this._read();
      } else if (what === "start-over") {
        await this._hass.callWS({ type: "console/vault/start_over", confirm: this._draft.confirm || "" });
        this._draft = {};
        return this._read();
      }
      if (what !== "copy") this._said = null;
    } catch (error) { this._said = { text: (error && error.message) || "That didn't work. Try again.", bad: true }; }
    this._draw();
  }

  _field(name, label, { type = "text", hint = "", value = "", most = 120, area = false, needed = false } = {}) {
    const shown = esc(this._draft[name] ?? value);
    const common = `name="${name}" maxlength="${most}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" data-lpignore="true" data-1p-ignore${needed ? " required" : ""}`;
    return `<label>${esc(label)}${area ? `<textarea ${common} placeholder="${esc(hint)}">${shown}</textarea>` : `<input type="${type}" ${common} placeholder="${esc(hint)}" value="${shown}">`}</label>`;
  }
  _form(row) {
    const g = this._got, w = g.words, fresh = !row, kind = fresh ? this._draft.kind || "login" : row.kind;
    const kinds = fresh ? `<div class="kinds" role="group">${Object.entries(g.kinds).map(([key, name]) => `<button type="button" class="pill" data-do="kind" data-kind="${key}" aria-pressed="${key === kind}">${esc(name)}</button>`).join("")}</div>` : "";
    const secret = kind === "note" ? "" : this._field("secret", w.type_secret[kind], { type: "password", most: g.limits.secret, needed: fresh || row.empty });
    return `<form data-form="save">${kinds}
      ${this._field("label", w.label, { hint: w.label_hint, value: row?.label, most: g.limits.label, needed: true })}
      ${kind === "note" ? "" : this._field("site", w.site, { hint: w.site_hint, value: row?.site, most: g.limits.site })}
      ${kind === "login" ? this._field("username", w.username, { value: row?.username, most: g.limits.username }) : ""}
      ${secret}
      ${this._field("note", kind === "note" ? w.type_secret.note : w.note, { area: true, most: g.limits.note, needed: kind === "note" && fresh })}
      <div class="acts"><button class="pill strong">${esc(w.save)}</button><button type="button" class="pill" data-do="cancel">${esc(w.cancel)}</button></div></form>`;
  }
  _row(row) {
    const w = this._got.words, open = this._open === row.id, shown = open && this._shown && this._shown.id === row.id ? this._shown : null;
    const under = [row.empty ? w.waiting : "", row.username, row.site, row.made_by === "agent" && !row.empty ? w.made_by_agent : ""].filter(Boolean).join(" · ") || this._got.kinds[row.kind];
    const top = `<button class="top link" style="width:100%;text-align:left" data-do="open" data-id="${row.id}" aria-expanded="${open}">
      <span class="badge">${icon(ICONS[row.kind])}</span><span class="who"><span class="name">${esc(row.label)}</span><span class="sub">${esc(under)}</span></span>${icon(open ? "chevron-up" : "chevron-down")}</button>`;
    if (!open) return `<li class="${row.empty ? "waiting" : ""}">${top}</li>`;
    if (this._editing === row.id) return `<li class="${row.empty ? "waiting" : ""}">${top}${this._form(row)}</li>`;
    const uses = row.used_by.length ? `<p class="soft small note">${esc(w.used_by.replace("{names}", listed(row.used_by)))}</p>` : "";
    const value = shown ? `${shown.secret ? `<code class="value">${esc(shown.secret)}</code>` : ""}${shown.note ? `<p class="note">${esc(shown.note)}</p>` : ""}` : "";
    return `<li>${top}${value}${uses}<div class="acts">
      ${row.empty ? "" : `<button class="pill" data-do="show" data-id="${row.id}">${esc(shown ? w.hide : w.show)}</button><button class="pill" data-do="copy" data-id="${row.id}">${esc(w.copy)}</button>`}
      <button class="pill" data-do="change" data-id="${row.id}">${esc(w.change)}</button><button class="pill danger" data-do="forget" data-id="${row.id}">${esc(w.forget)}</button></div></li>`;
  }

  _draw() {
    const g = this._got;
    if (!g) return;
    if (g.error) { this._page.innerHTML = `<section class="surface"><h2>Keys</h2><p class="soft">${esc(g.error)}</p></section>`; return; }
    const w = g.words, said = this._said ? `<p class="said${this._said.bad ? " bad" : ""}" role="status">${esc(this._said.text)}</p>` : "";
    if (g.locked) {
      this._page.innerHTML = `${said}<section class="surface"><h2>${esc(w.locked_title)}</h2><p class="about">${esc(w.locked)}</p>
          <form data-form="restore">${this._field("phrase", w.locked_hint, { area: true, most: 400, needed: true })}<div class="acts"><button class="pill strong">${esc(w.restore)}</button></div></form></section>
        <section class="surface"><h2>${esc(w.start_over_title)}</h2><p class="about">${esc(w.start_over)}</p>
          <form data-form="start-over">${this._field("confirm", "", { hint: "start over", most: 20 })}<div class="acts"><button class="pill danger">${esc(w.start_over_do)}</button></div></form></section>`;
      return;
    }
    if (this._phrase) {
      this._page.innerHTML = `<section class="surface"><h2>${esc(w.phrase_title)}</h2><p class="about">${esc(this._kept ? w.phrase_kept : w.phrase_once)}</p>
        <ol class="phrase">${this._phrase.split(" ").map((word) => `<li>${esc(word)}</li>`).join("")}</ol>
        <div class="acts"><button class="pill" data-do="phrase-file">${esc(w.phrase_download)}</button><button class="pill strong" data-do="phrase-done">${esc(this._kept ? w.phrase_ok : w.phrase_done)}</button></div></section>`;
      return;
    }
    const rows = g.entries.length ? `<ul class="rows">${g.entries.map((row) => this._row(row)).join("")}</ul>` : `<p class="empty">${esc(w.none)}</p>`;
    const add = this._editing === "new" ? this._form(null) : g.entries.length >= g.most ? "" : `<div class="acts"><button class="pill strong" data-do="add">${icon("plus")} ${esc(w.add)}</button></div>`;
    const shown = g.shown.times ? `<p class="soft foot">${esc(w.shown.replace("{times}", g.shown.times).replace("{last}", day(g.shown.last)))}</p>` : "";
    this._page.innerHTML = `${said}<section class="surface"><h2>${esc(w.title)}</h2><p class="about soft">${esc(w.about)}</p>${rows}${add}${shown}</section>
      <section class="surface"><h2>${esc(w.phrase_title)}</h2>
        <p class="about soft">${esc(g.phrase_at ? w.phrase_made.replace("{day}", day(g.phrase_at)) : w.phrase_none)}</p>
        <div class="acts"><button class="pill${g.phrase_at ? "" : " strong"}" data-do="phrase">${esc(g.phrase_at ? w.phrase_again : w.phrase_make)}</button></div>
        ${g.phrase_at ? `<p class="soft foot">${esc(g.at_site ? w.at_site : w.not_at_site)}</p>` : ""}</section>`;
  }
}
if (!customElements.get("console-keys")) customElements.define("console-keys", ConsoleKeys);
