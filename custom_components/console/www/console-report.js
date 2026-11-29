// The bug button in the header of each of Console's pages (CON-38): the chat card, the settings tabs and
// the Music Assistant page. A tap opens a short form (what went wrong, optional); the box makes the report
// (console/report/bug: the page, the versions, Console's own recent errors without message text), shows it
// exactly as it would go, and only Send sends it (console/report/send). The words come from wording.py.
// "Ask Surya" (CON-57), under the allowance banner and on the Plan tab, opens the same form for a request for
// more credits (console/report/plan: what they'd like and the plan), sent the same way, only on a tap.
let words = null;

async function wordsFrom(hass) {
  if (!words) { try { words = (await hass.callWS({ type: "console/report/words" })).words || {}; } catch (e) { words = {}; } }
  return words;
}

const STYLE = `
  :host { position: fixed; inset: 0; z-index: 1000; display: grid; place-items: center; background: rgba(0,0,0,.45); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  .box { width: min(560px, calc(100vw - 32px)); max-height: calc(100vh - 48px); overflow-y: auto; box-sizing: border-box; padding: 16px 18px; border-radius: 14px;
         background: var(--card-background-color, #fff); color: var(--primary-text-color, #222); display: flex; flex-direction: column; gap: 10px; font-size: 14px; line-height: 20px; }
  h2 { margin: 0; font-size: 17px; font-weight: 500; }
  textarea { width: 100%; box-sizing: border-box; min-height: 70px; font: inherit; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); color: inherit; resize: vertical; }
  pre { margin: 0; padding: 8px 10px; border-radius: 8px; background: var(--secondary-background-color, #f2f2f2); white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/17px ui-monospace, Menlo, Consolas, monospace; max-height: 300px; overflow-y: auto; }
  .soft { color: var(--secondary-text-color, #666); }
  .row { display: flex; gap: 8px; justify-content: flex-end; }
  button { font: inherit; padding: 6px 14px; border-radius: 16px; border: 1px solid var(--divider-color, #ccc); background: none; color: inherit; cursor: pointer; }
  button.yes { background: var(--primary-color, #03a9f4); border-color: transparent; color: var(--text-primary-color, #fff); }
  button[disabled] { opacity: .5; cursor: default; }
`;

class ConsoleBugReport extends HTMLElement {
  async open(hass, page, kind = "bug") {
    this._hass = hass; this._page = page; this._kind = kind;
    this.attachShadow({ mode: "open" });
    const w = await wordsFrom(hass);
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><div class="box" role="dialog" aria-modal="true"></div>`;
    this._box = this.shadowRoot.querySelector(".box");
    this.addEventListener("click", (event) => { if (event.composedPath()[0] === this) this.remove(); });
    this._form(w);
  }

  _el(tag, cls, text) { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; }
  _button(text, cls, fn) { const b = this._el("button", cls, text); b.type = "button"; b.addEventListener("click", fn); return b; }

  _title(w) { return (this._kind === "plan" ? w.plan : w.bug) || ""; }

  _form(w) {
    const hint = (this._kind === "plan" ? w.plan_what : w.bug_what) || "";
    const area = this._el("textarea"); area.placeholder = hint; area.setAttribute("aria-label", hint);
    const said = this._el("div", "soft"), row = this._el("div", "row");
    const preview = this._button(w.preview || "", "yes", async () => {
      preview.disabled = true;
      const ask = this._kind === "plan" ? { type: "console/report/plan", note: area.value.trim() } : { type: "console/report/bug", page: this._page, note: area.value.trim() };
      try { this._preview(w, await this._hass.callWS(ask)); }
      catch (e) { said.textContent = String(e.message || e); preview.disabled = false; }
    });
    row.append(this._button(w.cancel || "", "", () => this.remove()), preview);
    this._box.replaceChildren(this._el("h2", "", this._title(w)), area, row, said);
    area.focus();
  }

  // Exactly what would go: the title and the text, as the box made them. Nothing has been sent yet.
  _preview(w, draft) {
    const said = this._el("div", "soft"), row = this._el("div", "row");
    const send = this._button(w.send || "", "yes", async () => {
      send.disabled = true; said.textContent = w.sending || "";
      let done = null;
      try { done = await this._hass.callWS({ type: "console/report/send", draft_id: draft.id }); }
      catch (e) { said.textContent = String(e.message || e); send.disabled = false; return; }
      said.textContent = done.said || "";
      if (!done.ok) { send.disabled = false; return; }   // kept, to try again
      row.replaceChildren(this._button(w.close || "", "", () => this.remove()));
    });
    row.append(this._button(w.dont || "", "", () => this.remove()), send);
    this._box.replaceChildren(this._el("h2", "", this._title(w)), this._el("div", "soft", w.heading || ""), this._el("pre", "", draft.title), this._el("pre", "", draft.text), row, said);
  }
}
if (!customElements.get("console-bug-report")) customElements.define("console-bug-report", ConsoleBugReport);

// The button itself, for a page's header. `hass` is a function: the page's Home Assistant object changes.
export function bugButton(hass, page, style = "") {
  const button = document.createElement("button");
  button.type = "button"; button.textContent = "🐞";
  button.style.cssText = "background:none;border:0;color:inherit;font-size:18px;line-height:1;padding:6px;cursor:pointer;opacity:.85;" + style;
  wordsFrom(hass()).then((w) => { button.title = w.bug || ""; button.setAttribute("aria-label", w.bug || ""); });
  button.addEventListener("click", () => { const dialog = document.createElement("console-bug-report"); document.body.appendChild(dialog); dialog.open(hass(), page()); });
  return button;
}

// "Ask Surya" (CON-57): the one tap from "Need more?" to Surya, through the same preview and Send.
export function askSurya(hass) {
  const dialog = document.createElement("console-bug-report");
  document.body.appendChild(dialog);
  dialog.open(hass, "", "plan");
}

// The Plan tab's button for the same.
export function askSuryaButton(hass) {
  const button = document.createElement("button");
  button.type = "button"; button.className = "act";
  wordsFrom(hass()).then((w) => { button.textContent = w.plan || ""; });
  button.addEventListener("click", () => askSurya(hass()));
  return button;
}
