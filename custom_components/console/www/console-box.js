// "This box", a tab of Console settings (box.py): how the box is doing right now, and its last day.
// Only for looking: there's nothing here to press. It reads again every few seconds while it's on screen.
import { TOKENS, BASE, follow } from "./console-hearth.js";

const EVERY_MS = 5000;
const STYLE = `
  :host { background: none; }
  .surface { margin-bottom: 14px; }
  .surface h2 { margin: 0 0 4px; }
  .says { margin: 0; font-size: 15.5px; }
  .says.note { padding: 12px 14px; border-radius: 14px; background: var(--h-ember-soft); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 290px), 1fr)); gap: 14px; margin-bottom: 14px; }
  .grid .surface { margin: 0; }
  .big { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; margin: 0 0 10px; }
  .big b { font-family: var(--h-display); font-weight: 400; font-size: 34px; line-height: 1; letter-spacing: -.01em; }
  .big span { text-align: right; }
  .bar { height: 8px; border-radius: 4px; background: var(--h-muted); overflow: hidden; }
  .bar i { display: block; height: 100%; border-radius: 4px; background: var(--h-dusk); transition: width .6s cubic-bezier(.2, .8, .2, 1); }
  .high .bar i { background: var(--h-ember); } .full .bar i { background: var(--h-danger); }
  .flag { display: inline-flex; align-items: center; gap: 5px; margin: 10px 0 0; font-size: 13px; font-weight: 600; }
  .flag ha-icon { color: var(--h-ember); } .full .flag ha-icon { color: var(--h-danger); }
  .day { position: relative; margin-top: 16px; }
  .day svg { display: block; width: 100%; height: 56px; overflow: visible; touch-action: pan-y; }
  .day path { fill: none; stroke: var(--h-dusk); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
  .day line { stroke: var(--h-border); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .at { position: absolute; top: 0; height: 56px; width: 1px; background: var(--h-muted-fg); pointer-events: none; }
  .tip { position: absolute; top: -26px; padding: 3px 9px; border-radius: 9px; background: var(--h-primary); color: var(--h-primary-fg); font-size: 12.5px; white-space: nowrap; pointer-events: none; transform: translateX(-50%); }
  .day p { margin: 8px 0 0; }
  dl { margin: 0; }
  dl div { display: flex; justify-content: space-between; gap: 16px; padding: 9px 0; border-top: 1px solid var(--h-border); }
  dl div:first-child { border-top: 0; }
  dt { color: var(--h-muted-fg); } dd { margin: 0; text-align: right; font-variant-numeric: tabular-nums; }
  @media (prefers-reduced-motion: reduce) { .bar i { transition: none; } }`;

const esc = (text) => String(text ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : bytes >= 1e6 ? `${Math.round(bytes / 1e6)} MB` : `${Math.round(bytes / 1e3)} KB`);
const clock = (seconds) => new Date(seconds * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
function since(seconds) {
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - seconds) / 60));
  if (!minutes) return "less than a minute";
  const hours = Math.floor(minutes / 60), days = Math.floor(hours / 24);
  const some = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;
  return days ? `${some(days, "day")}${hours % 24 ? `, ${some(hours % 24, "hour")}` : ""}` : hours ? `${some(hours, "hour")}${minutes % 60 ? `, ${some(minutes % 60, "minute")}` : ""}` : some(minutes, "minute");
}

class ConsoleBox extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `<style>${TOKENS}${BASE}${STYLE}</style><div class="page"><p class="soft">Reading…</p></div>`;
    this._page = this.shadowRoot.querySelector(".page");
    this._seen = () => { if (!document.hidden) this._read(); };
  }
  set hass(hass) { const first = !this._hass; this._hass = hass; follow(this, hass); if (first && this.isConnected) this._read(); }
  connectedCallback() {
    document.addEventListener("visibilitychange", this._seen);
    this._timer = setInterval(this._seen, EVERY_MS);
    if (this._hass) this._read();
  }
  disconnectedCallback() { document.removeEventListener("visibilitychange", this._seen); clearInterval(this._timer); }

  async _read() {
    if (this._busy) return;
    this._busy = true;
    try { this._draw(await this._hass.callWS({ type: "console/box" })); }
    catch (error) {
      this._drawn = null;
      this._page.innerHTML = `<section class="surface"><h2>The box didn't answer</h2><p class="soft says">${error && error.code === "unauthorized" ? "Only someone who manages this house can see this page." : "I'll keep trying while this page is open."}</p></section>`;
    }
    this._busy = false;
  }

  _part(key, name, part, big, small, percent, day, unit) {
    if (!part) return "";
    const flag = part.flag ? `<p class="flag"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${esc(part.flag)}</p>` : "";
    return `<section class="surface ${esc(part.how)}" data-part="${key}"><p class="label">${name}</p>
      <p class="big"><b>${esc(big)}</b><span class="soft">${esc(small)}</span></p>
      ${percent === null ? "" : `<div class="bar" role="meter" aria-label="${name}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(percent)}"><i style="width:${Math.min(100, Math.max(0, percent))}%"></i></div>`}${flag}
      ${day ? this._line(key, day, unit) : ""}</section>`;
  }

  // The last day: one line, one colour, its lowest and highest said in words under it.
  _line(key, day, unit) {
    const rows = day.filter((r) => typeof r[key] === "number");
    if (rows.length < 3) return `<div class="day"><p class="soft small">The last day's line starts here: one reading every five minutes since the last restart.</p></div>`;
    const values = rows.map((r) => r[key]), low = Math.min(...values), high = Math.max(...values), from = rows[0].at, span = rows[rows.length - 1].at - from || 1;
    const [bottom, top] = unit === "%" ? [0, 100] : [low - 4, high + 4];
    const x = (at) => ((at - from) / span) * 100, y = (v) => 54 - ((v - bottom) / (top - bottom)) * 52;
    let line = "", before = 0;
    for (const r of rows) { line += `${before && r.at - before < 900 ? "L" : "M"}${x(r.at).toFixed(2)} ${y(r[key]).toFixed(2)}`; before = r.at; }
    const said = low === high ? `${Math.round(low)}${unit} all along` : `Between ${Math.round(low)}${unit} and ${Math.round(high)}${unit}`;
    return `<div class="day" data-line="${key}" data-unit="${esc(unit)}"><svg viewBox="0 0 100 56" preserveAspectRatio="none" role="img" aria-label="${esc(said)} since ${clock(from)}"><line x1="0" x2="100" y1="55" y2="55"></line><path d="${line}"></path></svg>
      <div class="at" hidden></div><div class="tip" hidden></div><p class="soft small">${esc(said)} since ${clock(from)}</p></div>`;
  }

  _draw(report) {
    const now = report.now, day = report.day, warm = now.temperature;
    this._report = report;
    if (this._over) return; // someone is reading the line: don't move it under their finger
    const rows = [
      ["The box has been on for", since(now.on_since)], ["Home Assistant has been running for", since(now.home_assistant.since)],
      ["Memory Home Assistant uses", size(now.home_assistant.memory)],
      ["Saved history", size(now.history)], ["Backups kept here", size(now.backups)],
      ...(now.swap.total ? [["Spare memory on disk", `${size(now.swap.used)} of ${size(now.swap.total)} used`]] : []),
      ...(now.network.received ? [["Received over the network", size(now.network.received)], ["Sent over the network", size(now.network.sent)]] : []),
    ];
    this._page.innerHTML = `<section class="surface"><h2>${esc(now.board || "This box")}</h2><p class="says ${report.well ? "soft" : "note"}" role="status">${esc(report.says)}</p></section>
      <div class="grid">
        ${this._part("memory", "Memory", now.memory, `${Math.round(now.memory.percent)}%`, `${size(now.memory.used)} of ${size(now.memory.total)} used`, now.memory.percent, day, "%")}
        ${this._part("disk", "Disk", now.disk, `${Math.round(now.disk.percent)}%`, `${size(now.disk.total - now.disk.used)} free of ${size(now.disk.total)}`, now.disk.percent)}
        ${this._part("processor", "Processor", now.processor, `${Math.round(now.processor.percent)}%`, `busy, across ${now.processor.cores} cores`, now.processor.percent, day, "%")}
        ${warm ? this._part("temperature", "Temperature", warm, `${Math.round(warm.now)}${warm.unit}`, "inside the box", null, day, warm.unit) : ""}
      </div>
      <section class="surface"><dl>${rows.map(([what, value]) => `<div><dt>${what}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl></section>
      <p class="soft small" style="text-align:center">Reads itself again every few seconds. Nothing here can be changed, and it stays on this box.</p>`;
    for (const at of this._page.querySelectorAll("[data-line]")) this._point(at);
  }

  // Point at a line to read it there.
  _point(at) {
    const svg = at.querySelector("svg"), mark = at.querySelector(".at"), tip = at.querySelector(".tip"), key = at.dataset.line;
    const rows = this._report.day.filter((r) => typeof r[key] === "number"), from = rows[0].at, span = rows[rows.length - 1].at - from || 1;
    const show = (event) => {
      const box = svg.getBoundingClientRect(), wanted = from + ((event.clientX - box.left) / box.width) * span;
      const near = rows.reduce((a, b) => (Math.abs(b.at - wanted) < Math.abs(a.at - wanted) ? b : a)), left = ((near.at - from) / span) * box.width;
      mark.hidden = tip.hidden = false; mark.style.left = `${left}px`;
      tip.textContent = `${clock(near.at)} · ${Math.round(near[key])}${at.dataset.unit}`;
      tip.style.left = `${Math.min(box.width - 50, Math.max(50, left))}px`;
      this._over = true;
    };
    const hide = () => { mark.hidden = tip.hidden = true; this._over = false; };
    svg.addEventListener("pointermove", show); svg.addEventListener("pointerdown", show);
    svg.addEventListener("pointerleave", hide); svg.addEventListener("pointercancel", hide);
  }
}

if (!customElements.get("console-box")) customElements.define("console-box", ConsoleBox);
