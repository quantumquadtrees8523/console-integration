// Console settings: one of Console's own pages.
// Tabs: "Your profile" (console-profile.js), "Plan and usage", "What the house knows about you", "AI features", "Keys" (console-keys.js, administrators), "This box" (administrators) and "General".
const CATEGORY_NAMES = { control: "Controlling things", status: "Questions about the house", customization: "Customizing", setup: "Setting up", troubleshooting: "Fixing problems", other: "Other" };
const ROUTE_NAMES = { local: "Answered at home (no cloud)", flash_fast: "Cloud agent, quick", flash: "Cloud agent", pro: "Cloud agent, stronger model", fallback: "Cloud agent unavailable", other_agent: "Another agent" };
const AGENT_NAMES = { console: "Console", other_agents: "Other agents" };
const STATE_NAMES = { ok: "Working", near_limit: "Working, allowance running low", over_limit: "Paused until next month", not_linked: "Not connected", free_plan: "Not part of the Free plan", cloud_off: "Off: cloud access is turned off (General → Cloud access)", ai_off: "Off: AI is turned off (General → AI in this house)", operator_off: "Off: turned off by Console's operator" };
const TABS = [["profile", "Your profile"], ["plan", "Plan and usage"], ["knows", "What the house knows about you"], ["features", "AI features"], ["keys", "Keys"], ["box", "This box"], ["settings", "General"]];
const ADMIN_TABS = ["keys", "box"];
const TITLE = "Console settings";

import { PAGE, PAGE_AFTER, follow } from "./console-hearth.js";
import "./console-box.js";
import "./console-profile.js";
import "./console-keys.js";

const STYLE = PAGE + `
  :host { display: block; background: var(--primary-background-color); min-height: 100vh; color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
  header { display: flex; align-items: center; height: 56px; padding: 0 12px; background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); font-size: 20px; gap: 12px; }
  nav { display: flex; gap: 4px; padding: 0 12px; background: var(--app-header-background-color, var(--primary-color)); overflow-x: auto; }
  nav button { background: none; border: 0; border-bottom: 2px solid transparent; color: var(--app-header-text-color, #fff); opacity: .75; padding: 10px 12px; font: inherit; font-size: 14px; cursor: pointer; white-space: nowrap; }
  nav button.on { opacity: 1; border-color: currentColor; }
  main { max-width: 760px; margin: 0 auto; padding: 16px; display: flex; flex-direction: column; gap: 16px; }
  section { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px); border: 1px solid var(--divider-color); padding: 16px 20px; }
  h2 { font-size: 18px; font-weight: 500; margin: 0 0 10px; }
  .about { text-align: center; } .about .mark { margin: 0; font-family: var(--h-display); font-size: 28px; line-height: 1.2; } .about .soft { margin: 4px 0 0; } .about .credit { margin: 10px 0 0; font-size: 12.5px; color: var(--secondary-text-color); }
  p { margin: 6px 0; line-height: 22px; }
  .soft { color: var(--secondary-text-color); font-size: 14px; }
  .bar { height: 10px; border-radius: 5px; background: var(--divider-color); overflow: hidden; margin: 10px 0 6px; }
  .bar > div { height: 100%; background: var(--primary-color); }
  .bar.warn > div { background: var(--warning-color, #ffa600); }
  .bar.stop > div { background: var(--error-color, #db4437); }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  td { padding: 6px 0; border-top: 1px solid var(--divider-color); vertical-align: top; }
  td:last-child { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .note { padding: 10px 14px; border-radius: 10px; background: var(--secondary-background-color); font-size: 14px; line-height: 20px; }
  .note.on { background: color-mix(in srgb, var(--warning-color, #ffa600) 22%, transparent); }
  pre { white-space: pre-wrap; word-break: break-word; font-size: 12.5px; background: var(--secondary-background-color); padding: 12px; border-radius: 10px; margin: 8px 0 0; }
  button.act { font: inherit; font-size: 14px; padding: 7px 14px; border-radius: 18px; border: 1px solid var(--divider-color); background: none; color: var(--primary-color); cursor: pointer; }
  button.act.danger { color: var(--error-color, #db4437); border-color: var(--error-color, #db4437); }
  button.act[disabled] { opacity: .5; cursor: default; }
  textarea, input[type=text], input[type=password] { width: 100%; box-sizing: border-box; font: inherit; font-size: 14px; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  textarea { min-height: 180px; font-family: ui-monospace, Menlo, monospace; font-size: 13px; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
  a { color: var(--primary-color); }
  .where { display: flex; gap: 20px; align-items: flex-start; flex-wrap: wrap; }
  .where svg { flex: none; }
  .where .slice:hover { opacity: .85; }
  .where .legend { flex: 1; min-width: 240px; }
  .sw { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 8px; vertical-align: baseline; }
  .sw.free { background: none; border: 1.5px solid var(--divider-color); box-sizing: border-box; }
  .feature h2 { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .tag { font-size: 12px; font-weight: 500; padding: 2px 10px; border-radius: 10px; border: 1px solid var(--divider-color); color: var(--secondary-text-color); white-space: nowrap; }
  .tag.on { border-color: transparent; background: color-mix(in srgb, var(--success-color, #43a047) 20%, transparent); color: var(--primary-text-color); }
  .tag.high { border-color: transparent; background: color-mix(in srgb, var(--error-color, #db4437) 18%, transparent); color: var(--primary-text-color); }
  .tag.medium { border-color: transparent; background: color-mix(in srgb, var(--warning-color, #ffa600) 22%, transparent); color: var(--primary-text-color); }
  .facts { margin: 10px 0 4px; }
  .facts td:first-child { width: 150px; color: var(--secondary-text-color); padding-right: 12px; }
  .facts td:last-child { text-align: left; white-space: normal; }
  @media (max-width: 600px) { .facts td { display: block; width: auto !important; padding: 6px 0 0; } .facts td:last-child { border-top: 0; padding: 2px 0 8px; } }
` + PAGE_AFTER;

const PATH_NAMES = { chat: "Chat card", voice: "Voice", assist: "Assist in the app", suggestions: "Suggested routines", style: "Weekly reply style", setup: "Setting things up", automations: "Automations and scripts",
  suggestion_taps: "Taps on suggestions and quick actions", claude: "Other agents you connected", support: "While support mode was on" };
const PATH_NOTES = { suggestion_taps: "they run at home", claude: "on that agent's own plan", support: "Console's operator, or anyone's agent while it was on" };
const credits = (n) => `${n} credit${Number(n) === 1 ? "" : "s"}`;
const esc = (text) => String(text ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: "long", day: "numeric" }) : "");
const utcDay = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: "long", day: "numeric", timeZone: "UTC" }) : "");
const stamp = (seconds) => (seconds ? new Date(seconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "");
const dayTime = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "");

class ConsolePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._status = null; this._knows = null; this._tab = "profile"; this._editing = null; this._said = "";
    // The Keys tab can be opened from a link, on one entry: /console#keys=<id> (the "Type it in" button under a reply).
    this._hash = () => { const at = /^#keys(?:=([0-9a-f]{12}))?$/.exec(location.hash); if (at) { this._tab = "keys"; this._key_id = at[1] || null; if (this._hass) this._load(); } };
    this._hash();
  }
  connectedCallback() { window.addEventListener("hashchange", this._hash); }
  disconnectedCallback() { window.removeEventListener("hashchange", this._hash); }
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    follow(this, hass);
    const box = this.shadowRoot.querySelector("console-box");
    if (box) box.hass = hass;
    if (this._profile) this._profile.hass = hass;
    if (this._keys) this._keys.hass = hass;
    const sensor = hass.states["sensor.console_cloud_agent"];
    const key = sensor ? sensor.state + sensor.attributes.percent_used + (sensor.attributes.support || "") + sensor.attributes.banner_kind : "";
    if (first || key !== this._key) { this._key = key; this._load(); }
  }
  set narrow(value) { this._narrow = value; const menu = this.shadowRoot.querySelector("ha-menu-button"); if (menu) menu.narrow = value; }
  set panel(value) { this._panel = value; }

  _ws(message) { return this._hass.callWS(message); }
  // The recovery code opens every backup, so it comes over a request of its own, never the websocket (backups.py).
  async _recoveryCode() {
    const answer = await this._hass.fetchWithAuth("/api/console/backup/code", { method: "POST" });
    const got = await answer.json().catch(() => ({}));
    if (!answer.ok) throw new Error(got.message || "The recovery code couldn't be read.");
    return got;
  }

  async _load() {
    try {
      this._status = await this._ws({ type: "console/status" });
      if (this._tab === "plan") { try { this._paths = await this._ws({ type: "console/usage/paths" }); } catch (e) { this._paths = null; } }
      if (this._tab === "knows") {
        this._knows = await this._ws({ type: "console/knows" });
        try { this._metrics = await this._ws({ type: "console/metrics" }); } catch (e) { this._metrics = null; }
      }
      // Which of Console's screens was opened, counted once per visit to a tab (usage details: a fixed name, nothing else).
      if (this._seenTab !== this._tab) { this._seenTab = this._tab; this._ws({ type: "console/metrics/seen", screen: "settings_" + (this._tab === "settings" ? "general" : this._tab) }).catch(() => {}); }
      if (this._tab === "settings") {
        this._backup = await this._ws({ type: "console/backup/status" });
      }
      if (this._tab === "features") {
        try { this._features = await this._ws({ type: "console/features" }); } catch (e) { this._features = null; }
        try { this._sugg = await this._ws({ type: "console/suggestions" }); } catch (e) { this._sugg = null; }
      }
    } catch (error) { this._status = { error: String(error.message || error) }; }
    this._draw();
  }

  _rows(names, counts) {
    return Object.entries(names).filter(([key]) => (counts || {})[key]).map(([key, name]) => `<tr><td>${name}</td><td>${counts[key]}</td></tr>`).join("") || `<tr><td class="soft">Nothing yet this month.</td><td></td></tr>`;
  }

  // "Where it went": this month's credits by where the requests came from, as a pie with a legend that
  // also lists the paths that spend no credits. Colors: categorical slots 1-5, in a fixed order.
  _whereItWent() {
    const got = this._paths;
    if (!got) return "";
    const dark = !!(this._hass.themes && this._hass.themes.darkMode);
    const colors = dark ? ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"] : ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"];
    const paid = ["chat", "voice", "assist", "suggestions", "style", "automations"];
    const rows = got.paths;
    const slices = rows.filter((r) => paid.includes(r.path)).map((r) => ({ ...r, color: colors[paid.indexOf(r.path)] }));
    const total = slices.reduce((sum, r) => sum + r.spend_usd, 0);
    let pie = `<circle cx="80" cy="80" r="72" fill="var(--divider-color)"></circle><text x="80" y="85" text-anchor="middle" font-size="13" fill="var(--secondary-text-color)">No credits yet</text>`;
    if (total > 0) {
      let angle = -Math.PI / 2;
      const shown = slices.filter((r) => r.spend_usd > 0);
      pie = shown.map((r) => {
        const share = r.spend_usd / total;
        const tip = `${PATH_NAMES[r.path]}: ${credits(r.credits)}, ${Math.round(share * 100)}% (${r.turns} request${r.turns === 1 ? "" : "s"})`;
        if (shown.length === 1) return `<circle cx="80" cy="80" r="72" fill="${r.color}"><title>${esc(tip)}</title></circle>`;
        const end = angle + share * 2 * Math.PI;
        const [x1, y1, x2, y2] = [80 + 72 * Math.cos(angle), 80 + 72 * Math.sin(angle), 80 + 72 * Math.cos(end), 80 + 72 * Math.sin(end)];
        const d = `M80 80 L${x1.toFixed(2)} ${y1.toFixed(2)} A72 72 0 ${share > 0.5 ? 1 : 0} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z`;
        angle = end;
        return `<path class="slice" d="${d}" fill="${r.color}" stroke="var(--card-background-color)" stroke-width="2" stroke-linejoin="round"><title>${esc(tip)}</title></path>`;
      }).join("");
    }
    const legend = rows.map((r) => {
      const slot = paid.indexOf(r.path);
      const swatch = slot >= 0 ? `<span class="sw" style="background:${colors[slot]}"></span>` : `<span class="sw free"></span>`;
      const share = slot >= 0 && total > 0 ? ` · ${Math.round((r.spend_usd / total) * 100)}%` : "";
      const right = slot >= 0 ? `${credits(r.credits)}${share}` : "no credits";
      return `<tr><td>${swatch}${esc(PATH_NAMES[r.path] || r.path)}<div class="soft">${r.turns} request${r.turns === 1 ? "" : "s"}${PATH_NOTES[r.path] ? ` · ${PATH_NOTES[r.path]}` : ""}</div></td><td>${right}</td></tr>`;
    }).join("");
    return `<section>
        <h2>Where it went</h2>
        <p class="soft">This month's credits by where the requests came from. ${credits(got.credits_used)} used in all.</p>
        <div class="where"><svg viewBox="0 0 160 160" width="160" height="160" role="img" aria-label="Credits by where the requests came from">${pie}</svg>
        <table class="legend">${legend}</table></div>
        <p class="soft">Kept on this box. It isn't part of the monthly summary that is sent out.</p>
      </section>`;
  }

  _plan(s) {
    const plan = s.plan || {}, usage = s.usage || {};
    const percent = Math.min(100, s.percent || 0);
    const kind = s.cloud_agent === "over_limit" ? "stop" : s.cloud_agent === "near_limit" ? "warn" : "";
    const more = plan.next ? `${esc(plan.next.name)} is ${esc(plan.next.price)}. To change plans, contact ${esc(plan.contact)}.` : `To change plans, contact ${esc(plan.contact)}.`;
    const own = s.own_key || {};
    return `
      ${s.banner ? `<div class="note">${esc(s.banner.text)}</div>` : ""}
      ${plan.ai === false ? `<section>
        <h2>Your plan</h2>
        <p><b>${esc(plan.tier_name)}</b></p>
        <p class="soft">${esc(own.on ? own.about : own.free)}</p>
        ${own.on ? `<p class="soft">About ${credits(s.credits.used)} used this month, by this box's count. One credit is one cent of AI use. OpenRouter has the exact figure.</p>` : ""}
        <p class="soft">${more}</p>
        ${!s.is_admin ? "" : own.on ? `<div class="row"><button class="act danger" data-do="own-remove">Remove the key</button></div>` : `
        <p class="soft">${esc(own.add)} <a href="https://openrouter.ai/keys" target="_blank" rel="noopener">Get a key</a></p>
        <form id="own-form"><div class="row"><input id="own-key" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="200" placeholder="sk-or-…" aria-label="Your OpenRouter key"><button class="act">Use this key</button></div></form>`}
        <p class="soft" role="status">${esc(this._ownSaid || "")}</p>
      </section>` : `<section>
        <h2>Your plan</h2>
        <p><b>${esc(plan.tier_name)}</b> · Console's cloud agent can use up to ${credits(s.credits.allowed)} a month.</p>
        <div class="bar ${kind}"><div style="width:${percent}%"></div></div>
        <p class="soft">${s.percent}% used this month (${s.credits.used} of ${credits(s.credits.allowed)}). Starts again on ${utcDay(s.resets)}.</p>
        <p class="soft">One credit is one cent of AI use. A plain request costs about a twentieth of a credit; a long one that takes several steps can cost a few tenths.</p>
        <p class="soft">${more}</p>
      </section>`}
      ${s.site ? `<section>
        <h2>Console's site</h2>
        <p class="soft">Where this house is reached from away from home, and where you manage hubs, support mode and sign-in.</p>
        <div class="row"><a href="${esc(s.site)}/_console/" target="_blank" rel="noopener">Open Console's site</a><a href="${esc(s.site)}/" target="_blank" rel="noopener">Open this house through it</a></div>
      </section>` : ""}
      <section>
        <h2>Cloud agent</h2>
        <p>${STATE_NAMES[s.cloud_agent] || esc(s.cloud_agent)}</p>
        <p class="soft">When the cloud agent is paused or out of reach, your house still works: lights, routines and plain commands run at home.</p>
      </section>
      ${this._whereItWent()}
      <section>
        <h2>This month</h2>
        <p class="soft">${usage.turns || 0} requests · ${usage.ok || 0} done · ${usage.failed || 0} not done</p>
        <table>${this._rows(CATEGORY_NAMES, usage.by_category)}</table>
        <h2 style="margin-top:16px">How they were answered</h2>
        <table>${this._rows(ROUTE_NAMES, usage.by_route)}</table>
        <h2 style="margin-top:16px">Who answered</h2>
        <table>${this._rows(AGENT_NAMES, usage.by_agent)}</table>
      </section>`;
  }

  _knowsTab(s) {
    const k = this._knows;
    if (!k) return `<section><p class="soft">Loading…</p></section>`;
    const admin = s.is_admin;
    if (this._editing) {
      const e = this._editing;
      return `<section><h2>${esc(e.name)}</h2>
        <p class="soft">A note the agents keep about this house. Change it and save, or delete it.</p>
        <textarea id="memtext" ${admin ? "" : "readonly"}>${esc(e.text)}</textarea>
        <div class="row">${admin ? `<button class="act" data-do="mem-save">Save</button><button class="act danger" data-do="mem-delete">Delete this note</button>` : ""}<button class="act" data-do="mem-close">Back</button></div>
        <p class="soft">${esc(this._said)}</p></section>`;
    }
    const memory = k.sunrise
      ? (k.memory.length ? `<table>${k.memory.map((m) => `<tr><td><a href="#" data-do="mem-open" data-name="${esc(m.name)}">${esc(m.name)}</a><div class="soft">${esc(m.first_line || "")}</div></td><td class="soft">${esc(stamp(m.changed))}</td></tr>`).join("")}</table>` : `<p class="soft">Nothing remembered yet.</p>`)
      : `<p class="soft">Sunrise isn't installed, so there are no notes.</p>`;
    const presence = k.presence.length ? `<table>${k.presence.map((p) => `<tr><td>${esc(p.name)}</td><td>${esc(p.state === "home" ? "Home" : p.state === "not_home" ? "Away" : p.state)} · since ${dayTime(p.since)}</td></tr>`).join("")}</table>` : `<p class="soft">Your house isn't tracking anyone's presence.</p>`;
    const learned = k.learned.length ? `<table>${k.learned.map((l) => `<tr><td>“${esc(l.sentence)}”<div class="soft">${esc(l.names || "")} · learned ${day(l.learned_at)} · used ${l.uses || 0} times</div></td><td>${admin ? `<button class="act" data-do="forget" data-id="${esc(l.id)}">Forget</button>` : ""}</td></tr>`).join("")}</table>` : `<p class="soft">None yet. When you ask for the same thing the same way three times, Console teaches it to Home Assistant so it runs at home.</p>`;
    return `
      <section><h2>Notes the agents keep</h2>
        <p class="soft">Sunrise's memory: what Console and any other agent have written down about this house and what you prefer. Kept on this box only. Open a note to read, change or delete it.</p>${memory}</section>
      <section><h2>Who's home</h2>
        <p class="soft">What your house thinks right now.${s.is_admin ? " Who is tracked, and how, is under Advanced on the General tab." : " Someone who manages the house can change who is tracked."}</p>${presence}</section>
      <section><h2>Your own things</h2>
        <p class="soft">Your chats, your voice, your website sign-ins and your devices are on <a href="#profile" data-do="profile">your profile</a>.</p></section>
      <section><h2>The last voice requests</h2>
        <p class="soft">Your house holds the last few voice requests in memory, until it restarts. Right now it holds <b>${k.assist_runs}</b>.</p>
        ${admin ? `<div class="row"><button class="act" data-do="assist-clear" ${k.assist_runs ? "" : "disabled"}>Clear them now</button></div>` : ""}</section>
      <section><h2>Learned sentences</h2>
        <p class="soft">Phrasings this household says often, taught to the house's own agent so they run at home without the cloud.</p>${learned}</section>
      <section><h2>What is sent out</h2>
        <p class="soft">Once in a while Console sends these things to Console's relay, and nothing else${s.passes ? ", apart from what is said below" : ""}: no messages, no device names, no rooms, no times of day.</p>
        ${s.passes ? `<p class="soft"><b>${esc(s.passes.besides)}</b> ${esc(s.passes.about)}</p>` : ""}
        ${s.sharing ? `<p><b>${esc(s.sharing.title)}: ${s.sharing.on ? "on" : "off"}</b></p><p class="soft">${esc(s.sharing.about)}</p>
        ${s.is_admin ? `<div class="row"><button class="act" data-do="switch" data-entity="switch.console_share_requests" data-on="${s.sharing.on ? "0" : "1"}">${esc(s.sharing.on ? s.sharing.turn_off : s.sharing.turn_on)}</button></div>` : ""}` : ""}
        <p class="soft"><b>1. This month's totals for this house.</b> This is exactly what is sent (<code>spend_usd</code> is in dollars: 0.12 there is 12 credits):</p>
        <pre>${esc(JSON.stringify(k.usage, null, 2))}</pre>
        <p class="soft"><b>2. What kind of thing each request was</b>, as a label from a fixed list, such as <code>lights.on_off</code> or <code>automations.create</code>. Console works the label out from what was done, not from your words. The relay adds these counts to one total for all houses together and does not keep them for this house. These are the counts on this box waiting to be sent:</p>
        <pre>${esc(JSON.stringify(k.topics || {}, null, 2))}</pre>
        ${this._metricsHtml(s)}
        <p class="soft">To erase these counts along with everything else Console keeps, use General → Erase Console and Sunrise data.</p></section>
      <p class="soft">${esc(this._said)}</p>`;
  }

  // Usage details (metrics.py): every word here comes from the box (wording.METRICS_PAGE), and `body` is the exact text that is sent.
  _metricsHtml(s) {
    const m = this._metrics;
    if (!m) return "";
    const w = m.words;
    let pretty = m.body;
    try { pretty = JSON.stringify(JSON.parse(m.body), null, 2); } catch (e) { /* shown as it is */ }
    return `<p class="soft"><b>3. ${esc(w.title)}.</b> ${esc(w.about)} ${esc(w.unlike)}</p>
        <p><b>${esc(m.on ? w.on : w.off)}</b></p>
        <p class="soft">${esc(w.off_means)}</p>
        ${m.is_admin ? `<div class="row"><button class="act" data-do="switch" data-entity="switch.console_usage_details" data-on="${m.on ? "0" : "1"}">${esc(m.on ? w.turn_off : w.turn_on)}</button></div>` : ""}
        ${m.held ? `<p class="soft">${esc(w.held)}</p>` : ""}
        ${m.story ? `<p class="soft">${esc(w.story)}</p><p>${esc(m.story)}</p>` : ""}
        <p class="soft">${esc(w.exact)}</p>
        <details><summary>${esc(m.body.length)} bytes</summary><pre>${esc(pretty)}</pre><pre class="raw">${esc(m.body)}</pre></details>
        <p class="soft">${esc(w.erase)}</p>`;
  }

  _settings(s) {
    const admin = s.is_admin;
    const held = s.turned_off ? `<div class="note">${esc(s.turned_off)}</div>` : "";  // by Console's operator (state.operator_says)
    return `
      <section><h2>Your house's name</h2>
        ${admin ? `<p class="soft"><label for="house-name">What this house is called here and on Console's site. If it runs on an Arduino board, the board takes the name too, within a minute: “Lake House” is <code>lake-house</code> on your network.</label></p>
        <form class="row" id="house-form"><input type="text" id="house-name" maxlength="60" autocomplete="off" value="${esc(this._houseName ?? this._hass.config.location_name)}" style="flex:1;min-width:180px;width:auto"><button class="act" type="submit">Save</button></form>` : `<p><b>${esc(this._hass.config.location_name)}</b></p><p class="soft">Someone who looks after this house can change it.</p>`}
        <p class="soft" role="status">${esc(this._houseSaid || "")}</p></section>
      <section><h2>Home dashboard</h2>
        <p class="soft">Console builds the Home dashboard from your house: the chat, then lights, speakers and the rest of what you've exposed to Assist. It keeps it up to date until you edit it by hand.</p>
        <div class="row"><a href="${esc((s.dashboard || {}).url || "/console-home")}">Open Home</a>${admin ? `<button class="act" data-do="rebuild">Rebuild it from the house</button>` : ""}</div>
        <p class="soft">${esc(this._said)}</p></section>
      <section><h2>Off switches</h2>
        <p class="soft">These two switch everything off at once. To switch off one use of AI and keep the rest, see the AI features tab.</p>
        ${held}
        <p><b>Cloud access: ${s.switches.cloud ? "on" : "off"}</b></p>
        <p class="soft">Off: this house is off Console's relay. Nothing reaches it from outside: no opening it away from home, no other agent through the connector, no access for Console's operator. And Console sends nothing out: its cloud agent is off, no key is renewed, no usage totals are reported. Plain commands still work. ${s.turned_off ? "" : "<b>It can only be turned back on from inside the house</b>, on your home network. "}It is not a firewall: other things on this box that use the internet by themselves (Home Assistant Cloud, a music service, HACS) carry on.</p>
        ${s.passes ? `<p class="soft">${esc(s.passes.about)}</p>` : ""}
        <div class="row"><button class="act ${s.switches.cloud ? "danger" : ""}" ${s.turned_off ? "disabled" : ""} data-do="switch" data-entity="switch.console_cloud_access" data-on="${s.switches.cloud ? "0" : "1"}">${s.switches.cloud ? "Turn cloud access off" : "Turn cloud access on"}</button></div>
        <p style="margin-top:14px"><b>AI in this house: ${s.switches.ai ? "on" : "off"}</b></p>
        <p class="soft">Off: no AI agent can read or change anything in this house through its tools. That means Console's cloud agent, an agent you connected, and any other AI set up in this house. Only the house's own sentence matching answers, so plain commands still work. Two limits: an add-on that reloads is covered again within 15 seconds, and something holding a Home Assistant password or token of its own is not stopped by this switch.</p>
        <div class="row"><button class="act ${s.switches.ai ? "danger" : ""}" ${s.turned_off ? "disabled" : ""} data-do="switch" data-entity="switch.console_ai" data-on="${s.switches.ai ? "0" : "1"}">${s.switches.ai ? "Turn all AI off" : "Turn AI back on"}</button></div>
        <p class="soft">Both are also switches in your house (<code>switch.console_cloud_access</code>, <code>switch.console_ai</code>) and tiles on the Home dashboard.</p>
      </section>
      ${admin && s.site ? `<section><h2>Use another agent</h2>
        <p class="soft">Console needs nothing else. If you use another AI app that can connect to tools (MCP), it can work on this house with the same tools as the chat. Give it this address, then sign in and press <b>Allow</b>:</p>
        <pre>${esc(s.site)}/api/mcp/sunrise</pre>
      </section>` : ""}
      <section><h2>Backups and your recovery code</h2>
        ${this._backup && this._backup.available ? `
        <p><b>${this._backup.encrypted ? "Backups are encrypted with your recovery code" : "No recovery code yet"}</b></p>
        <p class="soft">Every backup of this house, including any copy that leaves it, is locked with your recovery code. Console's relay never keeps the code, and a backup can't be opened without it: not by Console's operator, not by anyone. Keep it somewhere safe that isn't this box. To restore on a new Home Assistant you need two things only: the backup file and this code.</p>
        <p class="soft">Copies go to: ${esc((this._backup.copies_go_to || []).join(", "))}. ${this._backup.automatic ? "Automatic backups are on." : "Automatic backups are off: turn them on under Settings → System → Backups."}</p>
        ${admin ? `<div class="row"><button class="act" data-do="code-show">${this._backup.encrypted ? "Show my recovery code" : "Make my recovery code"}</button><button class="act" data-do="code-download">Download recovery code</button><button class="act" data-do="backup-now">Back up now</button></div>` : ""}
        ${this._code ? `<pre id="code">${esc(this._code)}</pre>` : ""}
        <p class="soft">${esc(this._backupSaid || "")}</p>` : `<p class="soft">Backups aren't set up on this box.</p>`}
      </section>
      ${admin ? (s.offers || []).filter((o) => o.answer === "no").map((o) => this._offer(s, o)).join("") : ""}
      <section><h2>Updates</h2>
        <p class="soft">Console, Sunrise and the other integrations installed through HACS. <b>Update now</b> installs the latest release of each one that has an update waiting, then restarts the house once so they load (a minute or two). Home Assistant itself updates separately.</p>
        ${(s.updates || []).length ? `<table>${s.updates.map((u) => `<tr><td>${esc(u.name)}</td><td class="soft">${esc(u.version || "?")}${u.waiting ? ` → <b>${esc(u.latest)}</b>` : " (up to date)"}</td></tr>`).join("")}</table>` : `<p class="soft">HACS isn't installed here, or manages nothing.</p>`}
        ${admin ? `<div class="row"><button class="act" data-do="update-now">Update now</button></div>` : ""}
        <p class="soft">${esc(this._updateSaid || "")}</p>
        <p style="margin-top:14px"><b>Updates from Console's site: ${s.switches.updates ? "on" : "off"}</b></p>
        <p class="soft">On: when Console's operator has an update for this house, the people who manage it are asked. It goes in only if one of them says yes, now or tonight. Each one is listed under Support mode below. Off: this house isn't asked, and only Update now above updates it.</p>
        ${admin ? `<div class="row"><button class="act" data-do="switch" data-entity="switch.console_updates" data-on="${s.switches.updates ? "0" : "1"}">${s.switches.updates ? "Turn updates from Console's site off" : "Turn updates from Console's site on"}</button></div>` : ""}
      </section>
      <section><h2>Support mode</h2>
        <p class="soft">Off unless you turn it on. While it's on, Console's operator can open this house through Console's site and see what's in it, including the chat history kept on this box, to help you. It turns itself off after 7 days, and everything the operator opens is listed here.</p>
        <p><b>${s.support.on ? `On until ${dayTime(s.support.until)}` : "Off"}</b></p>
        ${admin ? `<div class="row"><button class="act" data-do="support" data-on="${s.support.on ? "0" : "1"}">${s.support.on ? "Turn support mode off" : "Turn support mode on"}</button></div>` : ""}
        ${(s.support.log || []).length ? `<table>${s.support.log.slice().reverse().map((l) => `<tr><td>${esc(l.what)}</td><td class="soft">${dayTime(l.at)}</td></tr>`).join("")}</table>` : `<p class="soft">Nothing has been done in support mode.</p>`}
      </section>
      ${s.unlinked ? `<section><h2>Connect this house to Console again</h2>
        <p class="soft">This house's Console data was erased here, and it has been refusing Console's relay since. Connecting again lets the relay hand it a cloud-agent key the next time it checks in (within two hours, or sooner if Console's operator asks).</p>
        ${admin ? `<div class="row"><button class="act" data-do="relink">Connect again</button></div>` : ""}</section>` : ""}
      ${admin ? `<section><h2>Erase Console and Sunrise data</h2>
        <p class="soft">Erases what Console and Sunrise keep on this box: everyone's chat history, the house's history (what was switched, when and by whom), the agents' notes (Sunrise's memory, its history and any skills you edited), learned sentences, this month's counts, the cloud-agent key and plan, and this house's link to Console's relay. Your devices, dashboards, automations and Home Assistant itself are not touched. To go ahead, type <b>erase my data</b>.</p>
        <div class="row"><input type="text" id="wipe-data" placeholder="erase my data" autocomplete="off" style="max-width:220px"><button class="act danger" data-do="wipe" data-level="data">Erase Console and Sunrise data</button></div>
      </section>
      <section><h2>Factory reset</h2>
        <p class="soft">Erases everything on this box: every device, room, dashboard, automation, user and setting, and all of Console's and Sunrise's data. The house restarts as a new install and asks you to create an account. Only the installed add-on integrations (so Console and Sunrise can be set up again) and the backups folder are kept. <b>This can't be undone.</b> To go ahead, type <b>factory reset</b>.</p>
        <div class="row"><input type="text" id="wipe-factory" placeholder="factory reset" autocomplete="off" style="max-width:220px"><button class="act danger" data-do="wipe" data-level="factory">Factory reset</button></div>
      </section>` : `<section><p class="soft">Erasing data and factory reset are for the people who manage this house.</p></section>`}
      <p class="soft">${esc(this._wipeSaid || "")}</p>${this._about(s)}`;
  }

  // Console's name first, and under it, smaller, what it's built on. For someone who manages the house, the one way
  // from Console to Home Assistant's own screens: nothing else in Console's cards leads there (owner, 2026-12-30).
  _about(s) {
    const about = s.about || {}, more = about.advanced;
    return `${more ? `<section><h2>${esc(more.title)}</h2><p class="soft">${esc(more.says)}</p>
        <div class="row"><a href="/config">${esc(more.open)}</a></div><p class="soft">${esc(more.back)}</p></section>` : ""}
      <section class="about"><p class="mark">Console</p><p class="soft">Version ${esc(s.version)}${s.sunrise ? " · with Sunrise" : ""}</p>${about.credit ? `<p class="credit">${esc(about.credit)}</p>` : ""}</section>`;
  }

  // AI features: each use of Console's cloud agent, what it's for, what it tends to cost, what this house
  // spent on it this month, and its own switch (features.py; the words come from the box).
  _featuresTab(s) {
    const f = this._features;
    if (!f) return `<section><p class="soft">Loading…</p></section>`;
    const admin = s.is_admin;
    const used = (m) => {
      if (!m.requests) return "Not used yet this month.";
      const each = m.each ? `, about ${credits(m.each)} each` : "";
      return `${m.requests} request${m.requests === 1 ? "" : "s"} · ${m.credits ? credits(m.credits) : "no credits"}${each}`;
    };
    const rows = f.features.map((x) => `<section class="feature">
        <h2><span>${esc(x.name)}</span><span class="tag ${x.on ? "on" : ""}">${x.on ? "On" : "Off"}</span><span class="tag ${esc(x.level)}">${esc(x.level_name)}${x.level === "none" ? "" : " cost"}</span></h2>
        <p>${esc(x.what)}</p>
        <table class="facts">
          <tr><td>What it tends to cost</td><td>${esc(x.cost)}</td></tr>
          <tr><td>Used this month</td><td>${esc(used(x.this_month))}</td></tr>
          <tr><td>If you turn it off</td><td>${esc(x.off.replace(/^Off: (.)/, (all, first) => first.toUpperCase()))}</td></tr>
        </table>
        ${admin && f.turned_off && x.key !== "chips" ? `<p class="soft">${esc(f.turned_off)}</p>` : admin ? `<div class="row"><button class="act ${x.on ? "danger" : ""}" data-do="feat" data-key="${esc(x.key)}" data-on="${x.on ? "0" : "1"}">${x.on ? "Turn it off" : "Turn it on"}</button>${x.key === "suggestions" ? `<button class="act" ${this._suggRuns ? `data-do="sugg-stop">Stop` : `data-do="sugg-run">Suggest now`}</button>` : ""}</div>` : ""}
        ${x.key === "suggestions" ? this._routines(admin) : ""}
        ${x.key === "chips" ? this._chipRules() : ""}
      </section>`).join("");
    return `
      <section><h2>AI features</h2>
        <p class="soft">${esc(f.about)}</p>
        ${f.turned_off ? `<div class="note">${esc(f.turned_off)}</div>` : ""}
        <p class="soft">This month so far: ${f.credits.allowed ? `${f.credits.used} of ${credits(f.credits.allowed)}` : credits(f.credits.used)}. The Plan and usage tab shows where they went.</p>
        ${admin ? "" : `<p class="soft">Only someone who manages this house can turn a feature on or off.</p>`}
        <p class="soft">${esc(this._said)}</p></section>
      ${this._asked(f.settings || [], admin && !f.turned_off)}
      ${rows}`;
  }

  // What can also be changed by asking the chat (preferences.py): how hard Console thinks, and quiet hours.
  _asked(settings, admin) {
    const thinking = settings.find((x) => x.setting === "thinking"), quiet = settings.find((x) => x.setting === "quiet_hours");
    if (!thinking || !quiet) return "";
    const acting = settings.find((x) => x.setting === "acting"), names = { low: "Low risk", high: "High risk", full: "Full auto" };
    const does = acting ? Object.entries(acting.choices).map(([key, what]) => `<tr><td>${names[key]}${key === acting.now ? ` <span class="tag on">Now</span>` : ""}</td><td>${esc(what.replace(/^[^:]+: (.)/, (all, first) => first.toUpperCase()))}${admin && key !== acting.now ? ` <button class="act" data-do="set" data-key="acting" data-value="${esc(key)}">Use this</button>` : ""}</td></tr>`).join("") : "";
    const levels = Object.entries(thinking.choices).map(([key, what]) => `<tr><td>${key[0].toUpperCase() + key.slice(1)}${key === thinking.now ? ` <span class="tag on">Now</span>` : ""}</td><td>${esc(what)}${admin && key !== thinking.now ? ` <button class="act" data-do="set" data-key="thinking" data-value="${esc(key)}">Use this</button>` : ""}</td></tr>`).join("");
    return `<section><h2>${esc(thinking.name)}</h2>
        <p class="soft">${esc(thinking.about)} You can also just ask Console: “think harder”.</p><table class="facts">${levels}</table></section>
      ${does ? `<section><h2>${esc(acting.name)}</h2><p class="soft">${esc(acting.about)}</p><table class="facts">${does}</table></section>` : ""}
      <section><h2>${esc(quiet.name)}</h2>
        <p>${quiet.now === "off" ? "There are none right now." : `From ${esc(quiet.now.replace("-", " to "))}.`}</p>
        <p class="soft">${esc(quiet.about)} To change them, ask Console: “no notifications from 9 at night to 7”.</p></section>`;
  }

  // Under "Suggested routines": the last run, the routines waiting or in use, and the ones kept.
  _routines(admin) {
    const g = this._sugg;
    if (!g) return "";
    if (!g.available) return `<p class="soft">Suggested routines need Sunrise, and it isn't installed.</p>`;
    const last = g.last_run;
    const lastLine = last ? (last.ran ? `Last run ${dayTime(last.at)}: ${last.made} new, ${credits(Math.round((last.cost_usd || 0) * 1000) / 10)} used.` : `Last run ${dayTime(last.at)} was skipped (${esc(last.why)}).`) : "It hasn't run yet.";
    const items = (g.items || []).map((i) => `<tr><td>${esc(i.name)}${i.quick ? ` <span class="tag on">Quick action</span>` : ""}<div class="soft">${esc(i.description || "")}</div></td><td>${i.taps} tap${i.taps === 1 ? "" : "s"}${i.auto ? ` <span class="tag on">Runs by itself</span>` : ""}${admin ? `${i.auto ? "" : ` <button class="act" data-do="sugg-keep" data-id="${esc(i.id)}" data-name="${esc(i.name)}">Let it run by itself now</button>`} <button class="act" data-do="sugg-dismiss" data-id="${esc(i.id)}">Remove</button>` : ""}</td></tr>`).join("");
    const kept = (g.kept || []).slice().reverse().map((k) => `<tr><td>${esc(k.name)}</td><td class="soft">runs by itself since ${dayTime(k.at)}</td></tr>`).join("");
    return `<p class="soft">${esc(lastLine)} A suggested routine is a real automation, switched off and labelled “Suggested”: a tap in the chat runs it once, and the second tap lets it run by itself from then on. It stays in the chat and, used often enough, becomes a quick action. One nobody taps for ${g.rules.expire_days} days is removed and never suggested again.</p>
        ${items ? `<table>${items}</table>` : `<p class="soft">No suggested routines waiting.</p>`}
        ${kept ? `<h2 style="margin-top:16px">Running by themselves</h2><table>${kept}</table><p class="soft">These are ordinary automations now: change or remove one under Settings → Automations, or ask the chat to undo it.</p>` : ""}
        <p class="soft">${esc(this._suggSaid || "")}</p>`;
  }

  _chipRules() {
    const g = this._sugg;
    if (!g || !g.rules) return "";
    const r = g.rules;
    const quick = (g.quick || []).map((q) => esc(q.name)).join(", ");
    return `<p class="soft">The chat always shows ${r.shown}. Tap one ${r.promote_taps} times on ${r.promote_days} different days and it becomes a quick action under the chat (at most ${r.quick_max}). One you see ${r.discard_seen} times and never tap is put away for ${r.rest_days} days. A quick action nobody uses for ${r.quick_idle_days} days goes back to being a suggestion. They only switch lights, switches, fans and helpers you've exposed to Assist, or run one of your scenes.</p>
        <p class="soft">${quick ? `Quick actions right now: ${quick}.` : "No quick actions yet."}</p>`;
  }

  _draw() {
    const s = this._status;
    if (!s) return;
    const root = this.shadowRoot;
    if (s.error) { root.innerHTML = `<style>${STYLE}</style><header>${TITLE}</header><main><section><h2>Console didn't answer</h2><p class="soft">${esc(s.error)}</p></section></main>`; return; }
    const body = this._tab === "plan" ? this._plan(s) : this._tab === "knows" ? this._knowsTab(s) : this._tab === "features" ? this._featuresTab(s) : this._tab === "box" ? "<console-box></console-box>" : this._tab === "profile" ? `<div id="profile"></div>` : this._tab === "keys" && s.is_admin ? `<div id="keys"></div>` : this._settings(s);
    root.innerHTML = `<style>${STYLE}</style>
      <header><span id="menu"></span><span>${TITLE}</span></header>
      <nav>${TABS.filter(([key]) => !ADMIN_TABS.includes(key) || s.is_admin).map(([key, name]) => `<button data-tab="${key}" class="${key === this._tab ? "on" : ""}">${name}</button>`).join("")}</nav>
      <main>${s.support && s.support.on ? `<div class="note on">Support mode is on until ${dayTime(s.support.until)}. Console's operator can open this house.</div>` : ""}${s.is_admin ? (s.offers || []).filter((o) => o.answer !== "no").map((o) => this._offer(s, o)).join("") : ""}${body}
        <p class="soft" style="text-align:center">Console ${esc(s.version)}${s.sunrise ? " · with Sunrise" : " · Sunrise isn't installed"}</p>
      </main>`;
    const menu = document.createElement("ha-menu-button");   // opens the sidebar on phones and narrow windows
    menu.hass = this._hass; menu.narrow = this._narrow;
    root.getElementById("menu").appendChild(menu);
    const box = root.querySelector("console-box"); if (box) box.hass = this._hass;
    if (this._tab === "profile") {   // one element, kept: what's half typed on it outlives a redraw of the page around it
      this._profile = this._profile || document.createElement("console-profile");
      this._profile.hass = this._hass;
      root.getElementById("profile").appendChild(this._profile);
    } else this._profile = null;
    if (this._tab === "keys" && s.is_admin) {   // kept too: a key half typed isn't lost when the page around it draws again
      this._keys = this._keys || document.createElement("console-keys");
      this._keys.hass = this._hass;
      if (this._key_id) { this._keys.entry = this._key_id; this._key_id = null; }
      root.getElementById("keys").appendChild(this._keys);
    } else this._keys = null;
    const nav = root.querySelector("nav"), on = nav.querySelector(".on"); // on a phone the tabs are wider than the screen
    if (on) nav.scrollLeft = on.offsetLeft - (nav.clientWidth - on.offsetWidth) / 2;
    root.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => { this._tab = b.dataset.tab; this._said = ""; this._houseName = null; this._houseSaid = ""; this._editing = null; this._code = null; this._load(); }));
    const house = root.getElementById("house-form");
    if (house) {
      const typed = root.getElementById("house-name");
      typed.addEventListener("input", () => { this._houseName = typed.value; }); // kept if the page draws again
      house.addEventListener("submit", (event) => { event.preventDefault(); this._do("house-name", {}); });
    }
    const ownForm = root.getElementById("own-form");
    if (ownForm) ownForm.addEventListener("submit", (event) => { event.preventDefault(); this._do("own-add", {}); });
    root.querySelectorAll("[data-do]").forEach((el) => el.addEventListener("click", (event) => { event.preventDefault(); this._do(el.dataset.do, el.dataset); }));
  }

  /* An update this house is asked about (offers.py). Nothing goes in until someone who manages the house says yes. */
  _offer(s, o) {
    const button = (answer, name, look) => `<button class="act ${look || ""}" data-do="offer" data-kind="${o.kind}" data-asked="${esc(o.asked_at)}" data-answer="${answer}">${name}</button>`;
    const said = { now: "<b>You said yes.</b> It starts within a few minutes.", tonight: "<b>You said tonight.</b> It goes in between 3:00 and 5:00.", no: "<b>You said not now.</b> It waits here in case you change your mind." }[o.answer];
    const safe = o.kind === "release" ? " If something doesn't come back right, the house goes back to what it has now." : "";
    return `<section id="offer"><h2>An update is ready</h2>
      <table>${o.rows.map((r) => `<tr><td>${esc(r.name)}</td><td class="soft">${r.from ? `${esc(r.from)} → ` : ""}<b>${esc(r.to)}</b></td></tr>`).join("")}</table>
      ${o.notes ? `<p style="white-space:pre-line">${esc(o.notes)}</p>` : ""}
      <p class="soft">The house restarts once, which takes a few minutes.${safe}</p>
      ${said ? `<p role="status">${said}</p>` : ""}
      <div class="row">${o.answer === "now" ? "" : button("now", "Update now")}${o.answer === "tonight" || o.answer === "now" ? "" : button("tonight", "Tonight")}${o.answer === "no" ? "" : button("no", o.answer ? "Cancel it" : "Not now")}</div>
      <p class="soft">${esc(this._offerSaid || "")}</p></section>`;
  }

  async _do(what, at) {
    try {
      if (what === "profile") { this._tab = "profile"; this._said = ""; }
      else if (what === "house-name") {
        const name = (this._houseName ?? this._hass.config.location_name).trim().replace(/\s+/g, " ");
        if (!name) { this._houseSaid = "Give the house a name."; return this._draw(); }
        await this._ws({ type: "config/core/update", location_name: name });
        this._houseName = name; this._houseSaid = `Saved. This house is called ${name}.`;
      }
      else if (what === "own-add" || what === "own-remove") {
        const adding = what === "own-add", key = adding ? this.shadowRoot.getElementById("own-key").value.trim() : "";
        if (adding && !key) { this._ownSaid = "Paste your OpenRouter key first."; return this._draw(); }
        if (!adding && !confirm("Remove the key? Console's agent stops working here until a key is added again. Plain commands still work.")) return;
        if (adding) { this._ownSaid = "Checking with OpenRouter…"; this._draw(); }
        // A secret goes over a web request of its own, never the websocket (inference.py says why).
        const answer = await this._hass.fetchWithAuth("/api/console/own_key", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(adding ? { do: "add", key } : { do: "remove" }) });
        const got = await answer.json().catch(() => ({}));
        this._ownSaid = !answer.ok ? got.message || "That didn't work. Nothing was changed." : adding ? "Saved. Console's agent is ready." : "Removed.";
      }
      else if (what === "mem-open") { this._editing = await this._ws({ type: "console/memory/read", name: at.name }); this._said = ""; }
      else if (what === "mem-close") { this._editing = null; }
      else if (what === "mem-save") { await this._ws({ type: "console/memory/write", name: this._editing.name, text: this.shadowRoot.getElementById("memtext").value }); this._editing = null; this._said = "Saved."; }
      else if (what === "mem-delete") { if (!confirm(`Delete the note “${this._editing.name}”? It can be brought back from Sunrise's history.`)) return; await this._ws({ type: "console/memory/delete", name: this._editing.name }); this._editing = null; this._said = "Deleted."; }
      else if (what === "forget") { await this._ws({ type: "console/learned/forget", sentence_id: at.id }); this._said = "Forgotten. That sentence goes to the cloud agent again."; }
      else if (what === "assist-clear") { const r = await this._ws({ type: "console/assist/clear" }); this._said = `Cleared ${r.cleared}.`; }
      else if (what === "rebuild") { const r = await this._ws({ type: "console/dashboard/rebuild" }); this._said = r.ok ? `Home dashboard: ${r.did}.` : r.why; }
      else if (what === "switch") {
        if (at.entity === "switch.console_cloud_access" && at.on === "0" && !confirm("Turn cloud access off? This house leaves Console's relay at once. If you're looking at this page from away from home it will stop loading, and it can only be turned back on from inside the house.")) return;
        await this._hass.callService("switch", at.on === "1" ? "turn_on" : "turn_off", { entity_id: at.entity }); await new Promise((done) => setTimeout(done, 300));
      }
      else if (what === "code-show") { this._code = (await this._recoveryCode()).code; }
      else if (what === "code-download") {
        const got = await this._recoveryCode();
        const text = `Console recovery code\n\n${got.code}\n\nKeep this somewhere safe that isn't your Console box.\nTo restore a backup on a new Home Assistant: choose "Restore from backup" on its first screen, upload the backup file, and type this code when it asks for the encryption key.\nConsole's relay doesn't have this code. If you lose it, your backups can't be opened.\n`;
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
        link.download = "console-recovery-code.txt";
        link.click();
        this._backupSaid = "Downloaded console-recovery-code.txt.";
      }
      else if (what === "backup-now") { const r = await this._ws({ type: "console/backup/now" }); this._backupSaid = `Started \u201c${r.name}\u201d. It appears under Settings → System → Backups when it's done.`; }
      else if (what === "offer") {
        try { await this._ws({ type: "console/update/answer", kind: at.kind, asked_at: at.asked, answer: at.answer }); this._offerSaid = ""; }
        catch (e) { this._offerSaid = e.message || "That didn't work. Nothing was changed."; }
      }
      else if (what === "update-now") {
        if (!confirm("Update now? Each integration with an update waiting is installed, then the house restarts once. This page comes back in a minute or two.")) return;
        this._updateSaid = "Updating…"; this._draw();
        const r = await this._ws({ type: "console/update/now" });
        const did = r.updated.map((u) => `${u.name} ${u.from} → ${u.to}`).join(", ");
        this._updateSaid = (did ? `Updated ${did}.` : r.unchecked.length ? "Nothing was installed." : "Everything was up to date.") + (r.unchecked.length ? ` Couldn't check for a newer release of: ${r.unchecked.join(", ")}.` : "") + (r.failed.length ? ` Not updated: ${r.failed.map((f) => `${f.name} (${f.why})`).join(", ")}.` : "") + (r.restarting ? " The house is restarting." : "");
      }
      else if (what === "support") { await this._ws({ type: "console/support/set", on: at.on === "1" }); this._said = ""; }
      else if (what === "feat") {
        if (at.key === "suggestions" && at.on === "1" && !confirm("Turn suggested routines on? The cloud agent will check what the house heard every hour, and look at the whole house on Mondays. Every run uses some of this month's credits. This page shows what they used.")) return;
        await this._ws({ type: "console/features/set", feature: at.key, on: at.on === "1" }); this._said = "";
      }
      else if (what === "set") { await this._ws({ type: "console/settings/set", setting: at.key, value: at.value }); this._said = ""; }
      else if (what === "sugg-keep") {
        if (!confirm(`Let “${at.name}” run by itself? From now on it runs on its own trigger, without a tap. You can undo it from the chat.`)) return;
        const r = await this._ws({ type: "console/suggestions/keep", suggestion_id: at.id }); this._suggSaid = r.reply;
      }
      else if (what === "sugg-run") { this._suggSaid = "Looking at the house…"; this._suggRuns = true; this._draw(); let r; try { r = await this._ws({ type: "console/suggestions/run" }); } finally { this._suggRuns = false; } this._suggSaid = r.why === "stopped" ? "Stopped." : r.ran ? `${r.made} new suggestion${r.made === 1 ? "" : "s"}.` : `Skipped: ${r.why}.`; }
      else if (what === "sugg-stop") { this._suggSaid = "Stopping…"; this._suggRuns = false; await this._ws({ type: "console/tasks/stop", kind: "suggestions" }); }
      else if (what === "sugg-dismiss") { const r = await this._ws({ type: "console/suggestions/dismiss", suggestion_id: at.id }); this._suggSaid = r.reply; }
      else if (what === "relink") { await this._ws({ type: "console/relink" }); this._wipeSaid = "Connected again. The cloud agent comes back when the relay next checks in."; }
      else if (what === "wipe") {
        const typed = this.shadowRoot.getElementById(`wipe-${at.level}`).value;
        const r = await this._ws({ type: "console/wipe", level: at.level, confirm: typed });
        this._wipeSaid = at.level === "factory" ? "The house is restarting as a new install. This page will stop answering." : "Erased. Console and Sunrise have started again with nothing remembered, and this house is no longer connected to Console.";
        if (r.restarting) return this._draw();
      }
    } catch (error) { if (what === "house-name") this._houseSaid = `That didn't save: ${error.message || error}`; else if (what.startsWith("code-") || what === "backup-now") this._backupSaid = String(error.message || error); else if (what === "wipe" || what === "relink") this._wipeSaid = String(error.message || error); else if (what.startsWith("sugg-")) this._suggSaid = String(error.message || error); else this._said = String(error.message || error); }
    await this._load();
  }
}

if (!customElements.get("console-panel")) customElements.define("console-panel", ConsolePanel);
window.ConsolePanel = ConsolePanel;
