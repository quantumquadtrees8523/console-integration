// What Console reads of a web page, and what it may press without asking (browse.py). It runs inside the rented
// browser, in a world of its own that the page's scripts can't see or change.
//
// Two rules live here, where no model can talk its way round them:
// - What somebody types themselves (passwords, codes, cards) is never read out and never filled in: `secret`.
// - Every button gets one of six kinds (`risk`), and browse.py decides which of them wait for a yes at the level this
//   house chose: "free" (known to be harmless), "low" (a light, a plug, a scene), "usual" (sends, books or saves),
//   "serious" (deletes, signs up, agrees), "unsure" (nobody has thought of it, or it's in another language), and
//   "always" (money, locks, garage doors, gates, alarms and heat), which waits for a yes at every level.
(() => {
  if (globalThis.__console) return true;
  const refs = [], typed = new Map(), called = new WeakMap();
  const PART = 9000;   // characters of a page at a time
  const SECRET = /pass(word|code|phrase|wd)|\bpwd\b|\bpin\b|\botp\b|one.?time|2fa|verification.?code|security.?(code|answer)|\bcv[vc]\b|card.?(number|no)\b|cardnumber|\bcc-|iban|routing|account.?number|\bssn\b|social.?security|passport|licen[cs]e.?number/i;
  const DOES = /\b(send|submit|buy|purchase|order now|place (the |your |my )?order|pay|checkout|check out|book|reserve|confirm|unsubscribe|subscribe|delete|remove|cancel|post|publish|share|reply|accept|agree|sign ?(up|out)|log ?out|register|join|apply|transfer|donate|save|update|rsvp|approve|decline|follow|like|vote|enrol?l|request|claim|redeem|one.?click|install|download|allow|enable|turn (on|off)|yes)\b/i;
  const MONEY = /\b(pay|payment|buy|purchase|order now|place (the |your |my |an )?order|order and pay|check ?out|donate|transfer|tip|one.?click|top ?up|upgrade|start (my |your |a )?(free )?trial|subscribe (now|and pay))\b/i;
  const PRICE = /[$€£¥₹]\s?\d|\d\s?(€|£|kr\b|zł|usd\b|eur\b|gbp\b)/i;
  const TOTAL = /\b(order total|grand total|amount due|total due|total to pay|due (today|now)|total)\b[^\n]{0,24}([$€£¥₹]\s?\d|\d\s?€)/i;
  const GUARDED = /\b((un)?lock(s|ed|ing)?|dead ?bolts?|garage|gates?|(dis)?arm(ed)?|alarms?|sirens?|security system|thermostats?|heat(ers?|ing)?|furnace|boiler|ovens?|stoves?|cooktop|hob|fireplace|sauna|space heater)\b/i;
  const GUARDED_PAGE = /\b((smart|door) locks?|dead ?bolts?|garage|gate opener|alarm system|security system|thermostats?|heat(ers?|ing)|furnace|boiler|sauna)\b/i;   // the page's own name: "Golden Gate Grill" isn't a gate
  const GUARDED_DO = /^(open|close|(un)?lock|(dis)?arm|turn (on|off)|on|off|start|stop)\b/i;
  const SERIOUS = /\b(delete|remove|erase|cancel|deactivate|reset|sign ?(up|out)|log ?out|register|join|password|unlink|revoke|agree|accept|install|download|allow|apply (now|for)|close (my |your |the )?account|subscribe)\b/i;
  const USUAL = /\b(sign ?in|log ?in|send|submit|book|reserve|save|update|post|publish|share|reply|rsvp|confirm|approve|decline|follow|like|vote|enrol?l|request|claim|redeem|add|schedule|continue|unsubscribe|turn (on|off)|enable|disable|set|apply|done|edit|change|create|start)\b|^(on|off|ok|okay|yes)$/i;
  const LAMPS = /\b(lights?|lamps?|bulbs?|dimmers?|plugs?|smart outlets?|scenes?|brightness|colou?r temperature|led strips?|night ?lights?)\b/i;
  const LAMPS_DO = /^(turn (it )?(on|off)|on|off|toggle|power|power (on|off)|dim(mer)?|bright(er|ness)?|warm(er)?|cool(er)?|activate|run( scene)?|play scene|set scene)$/i;
  const NOT_LAMPS = /mail|notif|privacy|marketing|share|shar(ed|ing)|account|public|cookie|delete|remove|firmware|reset|store|shop|cart/i;
  const LINK_DOES = /\b(unsubscribe|delete|remove|cancel|confirm|approve|accept|decline|pay now|buy now|one.?click|rsvp|sign ?out|log ?out|download)\b/i;
  const PERSONAL = /mail|phone|mobile|name|address|message|comment|note|amount|gift/i;
  const SAFE = /^(search|find|go|next|previous|prev|back|show|see|view|more|load more|read more|open|close|menu|main menu|navigation|filters?|sort|clear|reset filters|expand|collapse|details|learn more|(view|show|see|hide) (more|less|all|details|results|menu|map|times|photos|reviews|prices|availability|options)|skip|dismiss|not now|no,? thanks?|no thank you|today|calendar|check availability|find (a )?(times?|tables?)|(reject|decline) (all|cookies|all cookies|optional cookies)|(only |strictly )?necessary( cookies)?( only)?|\d{1,2}([:.]\d\d)?( ?[ap]m)?|(mon|tues|wednes|thurs|fri|satur|sun)day.*|(\w+,? )?(january|february|march|april|may|june|july|august|september|october|november|december)\b.*)$/i;

  const clean = (text) => String(text || "").replace(/[\u0000-\u001f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]+/g, " ").replace(/\s+/g, " ").trim();
  const short = (text, most) => { const t = clean(text); return t.length > most ? `${t.slice(0, most - 1)}…` : t; };
  const tag = (el) => el.localName;
  const seen = (el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  const labels = (el) => [...(el.labels || [])];
  // A label's own words, without those of the field inside it (a list would add all its choices).
  const words = (label) => { const copy = label.cloneNode(true); for (const inner of copy.querySelectorAll("input,select,textarea,button,script,style")) inner.remove(); return copy.textContent; };

  function name(el) {
    const by = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean).map((id) => { const l = el.getRootNode().getElementById?.(id); return l ? l.textContent : ""; }).join(" ");
    const button = tag(el) === "input" && ["button", "submit", "reset"].includes(el.type) ? el.value || (el.type === "submit" ? "Submit" : "") : "";
    const inside = ["input", "select", "textarea"].includes(tag(el)) ? "" : el.innerText || el.querySelector("img[alt],svg[aria-label]")?.getAttribute("alt") || el.querySelector("[aria-label]")?.getAttribute("aria-label") || el.querySelector("svg title")?.textContent;
    return short(by || el.getAttribute("aria-label") || labels(el).map(words).join(" ") || button || inside || el.placeholder || el.title || el.alt || el.name || "", 120);
  }

  const secret = (el) => el.type === "password" || SECRET.test([el.autocomplete, el.name, el.id, el.placeholder, name(el)].join(" "));
  const role = (el) => (el.getAttribute("role") || "").toLowerCase().split(" ")[0];
  const writes = (el) => tag(el) === "textarea" || el.isContentEditable || (tag(el) === "input" && !["button", "submit", "reset", "image", "checkbox", "radio", "file", "hidden", "range", "color"].includes(el.type));

  function kind(el) {
    const t = tag(el), r = role(el);
    if (t === "input" && el.type === "hidden") return null;
    if (t === "input" && el.type === "file") return "file";
    if (t === "select") return "list";
    if ((t === "input" && el.type === "checkbox") || ["checkbox", "switch", "menuitemcheckbox"].includes(r)) return "checkbox";
    if ((t === "input" && el.type === "radio") || ["radio", "menuitemradio"].includes(r)) return "choice";
    if (writes(el) && !(el.isContentEditable && el.parentElement?.isContentEditable)) return "field";
    if (el.isContentEditable) return null;
    if (t === "a" && el.hasAttribute("href")) return "link";
    if (t === "button" || t === "summary" || t === "input" || ["button", "tab", "option", "menuitem", "combobox", "treeitem", "gridcell", "link"].includes(r)) return r === "gridcell" && getComputedStyle(el).cursor !== "pointer" ? null : "button";
    if (!["label", "html", "body"].includes(t) && getComputedStyle(el).cursor === "pointer" && (!el.parentElement || getComputedStyle(el.parentElement).cursor !== "pointer") && (el.innerText || "").length < 200) return "button";
    return null;
  }

  // The words right around something: what it belongs to, as "Garage door" beside a button that says only "Open".
  function near(el) {
    let words = name(el);
    for (let at = el.parentElement || el.getRootNode().host; at && !["body", "html", "form", "main"].includes(tag(at)); at = at.parentElement || at.getRootNode().host) {
      const said = clean(at.innerText);
      if (said.length > 160) break;
      if (said) words = `${name(el)} ${said}`;
    }
    return words;
  }
  const about = () => clean(`${document.title} ${[...document.querySelectorAll("h1")].slice(0, 2).map((h) => h.innerText).join(" ")}`);

  // Whether money is on this page: then whatever isn't harmless waits for a yes, "Continue" and "Confirm" too.
  function money() {
    if (/\b(checkout|payment|billing|pay)\b/i.test(location.pathname.replace(/[-_/.]/g, " "))) return true;
    if ([...document.querySelectorAll("input")].some((f) => /^cc-/.test(f.autocomplete) || /card.?(number|no)\b|cardnumber|\bcv[vc]\b/i.test([f.name, f.id, f.placeholder, name(f)].join(" ")))) return true;
    if ([...document.querySelectorAll("iframe")].some((f) => f.getBoundingClientRect().height > 20 && /stripe|adyen|braintree|paypal|klarna|checkout|payment/i.test(`${f.src} ${f.title}`))) return true;
    return TOTAL.test((document.body?.innerText || "").slice(0, 60000));
  }

  // What pressing something that isn't harmless could do (`also`: where a link goes, which may say more than its words).
  function does(el, also = "") {
    const n = `${name(el)} ${also}`.trim(), around = near(el), where = `${around} ${about()}`, k = kind(el);
    if (MONEY.test(n) || GUARDED.test(around) || GUARDED_PAGE.test(about()) || money()) return "always";
    if (PRICE.test(around) && !/^add\b/i.test(n)) return "always";
    if (SERIOUS.test(n)) return "serious";
    if (LAMPS.test(where) && !NOT_LAMPS.test(where) && (k === "checkbox" || LAMPS_DO.test(n) || (el.hasAttribute("aria-pressed") && LAMPS.test(around)))) return "low";
    return USUAL.test(n) ? "usual" : "unsure";
  }

  // What pressing it means: see the six kinds at the top.
  function risk(el) {
    const k = kind(el), n = name(el), r = role(el);
    if (GUARDED_DO.test(n) && GUARDED.test(`${near(el)} ${about()}`)) return "always";   // a door, not a menu; a link or a tab too
    if (!el.form && ["choice", "list", "field"].includes(k) && !searches(el) && GUARDED.test(near(el))) return "always";   // "Heat", or the degrees: it may happen as soon as it's set
    if (k === "link") {
      const to = (el.getAttribute("href") || "").trim();
      if (/^#[^!/]/.test(to)) return "free";   // further down the same page
      if (to === "" || to[0] === "#" || !/^https?:$/.test(el.protocol)) return SAFE.test(n) ? "free" : does(el);   // a button in all but name
      return el.hasAttribute("download") || LINK_DOES.test(n) || LINK_DOES.test(el.pathname.replace(/[-_/.]/g, " ")) ? does(el, el.pathname.replace(/[-_/.]/g, " ")) : "free";
    }
    if (k === "choice") return el.form || tag(el) !== "input" ? "free" : does(el);
    if (k === "checkbox") return el.form && r !== "switch" ? "free" : does(el);
    if (["field", "list"].includes(k)) return "free";
    if (k === "file") return "always";   // and only the person can add one
    if (SAFE.test(n)) return "free";
    if (DOES.test(n)) return does(el);
    if (["tab", "option", "combobox"].includes(r) || tag(el) === "summary" || el.hasAttribute("aria-expanded") || (el.getAttribute("aria-haspopup") || "false") !== "false") return "free";
    if (el.type === "submit" && el.form && searches(el)) return "free";
    return does(el);
  }

  // A form that only looks something up: Enter in it, or its button, sends nothing to anybody.
  function searches(el) {
    const form = el.form || el.closest?.("form");
    const asks = (f) => f.type === "search" || role(f) === "searchbox" || /^(q|query|search|s|keywords?|k|term)$/i.test(f.name || "");
    if (el.closest?.("[role=search],search") || asks(el)) return true;
    if (!form || form.method !== "get" || DOES.test(name(el))) return false;
    const fields = [...form.elements].filter((f) => writes(f));
    const personal = (f) => secret(f) || ["email", "tel"].includes(f.type) || tag(f) === "textarea" || PERSONAL.test([f.name, f.id, name(f)].join(" "));
    return fields.length > 0 && !fields.some(personal);
  }

  function point(el) {
    let target = el;
    if (!el.getClientRects().length || !seen(el)) target = labels(el).find((l) => l.getClientRects().length) || el;
    target.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
    const box = [...target.getClientRects()].find((r) => r.width > 1 && r.height > 1);
    if (!box) return { error: "it isn't on the page any more" };
    let x = box.left + box.width / 2, y = box.top + box.height / 2;
    let hit = target.ownerDocument.elementFromPoint(x, y);
    while (hit?.shadowRoot) { const deeper = hit.shadowRoot.elementFromPoint(x, y); if (!deeper || deeper === hit) break; hit = deeper; }
    const within = (a, b) => { for (let n = a; n; n = n.parentNode || n.host) if (n === b) return true; return false; };
    if (!hit || !(within(hit, target) || within(target, hit) && kind(hit) === null || labels(el).some((l) => within(hit, l)))) return { error: `something else on the page covers it${hit && name(hit) ? `: “${short(name(hit), 60)}”` : ""}` };
    for (let w = target.ownerDocument.defaultView; w !== globalThis.window && w.frameElement; w = w.parent) { const f = w.frameElement.getBoundingClientRect(); x += f.left; y += f.top; }
    return { x, y };
  }

  function describe(el, k) {
    refs.push(el);
    called.set(el, name(el));
    const at = refs.length, n = name(el) || "no name", off = el.disabled || el.getAttribute("aria-disabled") === "true" ? ", can't be used yet" : "";
    if (k === "field") {
      if (secret(el)) return `[${at}] field “${n}” (${el.value ? "filled in" : "empty"}; only the person types here)`;
      const mine = typed.has(el) ? `: “${short(el.value ?? el.innerText, 120)}”` : (el.value ?? el.innerText ?? "").trim() ? " (filled in)" : " (empty)";
      return `[${at}] field “${n}”${el.type && !["text", "textarea"].includes(el.type) ? ` of kind ${el.type}` : ""}${el.required ? ", needed" : ""}${off}${mine}`;
    }
    if (k === "list") return `[${at}] list “${n}”${off}: ${short(el.selectedOptions[0]?.text, 60) || "nothing chosen"}; choices: ${[...el.options].slice(0, 40).map((o) => short(o.text, 40)).join(" | ")}`;
    if (k === "checkbox" || k === "choice") return `[${at}] ${k} “${n}”${off}: ${el.checked || el.getAttribute("aria-checked") === "true" ? "on" : "off"}`;
    if (k === "file") return `[${at}] file upload “${n}” (only the person can add a file)`;
    return `[${at}] ${k} “${n}”${off}`;
  }

  function read(from) {
    refs.length = 0;
    const lines = []; let line = "";
    const end = () => { if (clean(line)) lines.push(clean(line)); line = ""; };
    const walk = (node) => {
      if (node.nodeType === 3) { line += node.data; return; }
      if (node.nodeType !== 1) return;
      const t = tag(node);
      if (["script", "style", "noscript", "template", "head", "svg", "canvas", "video", "audio", "object"].includes(t)) return;
      const labelled = t === "input" && ["checkbox", "radio"].includes(node.type) && labels(node).some(seen);
      if (!seen(node) && !labelled && getComputedStyle(node).display !== "contents") return;
      const k = kind(node);
      if (k) { end(); lines.push(describe(node, k)); return; }
      if (t === "iframe" || t === "frame") {
        end();
        let inner = null;
        try { inner = node.contentDocument?.body; } catch { /* another site's */ }
        if (inner && node.contentDocument.URL !== "about:blank") walk(inner);
        else if (node.getClientRects()[0]?.height > 20) { let host = ""; try { host = new URL(node.src).hostname; } catch { /* none */ } lines.push(`(a frame${host ? ` from ${host}` : ""}${node.title ? `, “${short(node.title, 60)}”` : ""}: you can't see into it, only the person can use it)`); }
        return;
      }
      if (t === "img") { if (node.alt) line += ` (picture: ${short(node.alt, 80)}) `; return; }
      if (t === "br") { end(); return; }
      const style = getComputedStyle(node).display, block = !/^(inline|contents|table-cell)/.test(style);
      if (block) end(); else if (style !== "contents") line += " ";
      if (/^h[1-6]$/.test(t)) line = "# ";
      const kids = t === "slot" && node.assignedNodes().length ? node.assignedNodes() : (node.shadowRoot || node).childNodes;
      for (const kid of kids) walk(kid);
      if (["td", "th"].includes(t)) line += " | "; else if (block) end();
    };
    if (document.body) walk(document.body);
    end();
    const whole = lines.join("\n"), start = Math.max(0, Math.min(Number(from) || 0, whole.length));
    return { path: location.pathname, host: location.hostname, title: short(document.title, 120), text: whole.slice(start, start + PART), next: start + PART < whole.length ? start + PART : null, size: whole.length };
  }

  // Some websites swap a field for another the moment it's used: the one now there by the same name is the same field.
  const find = (ref) => {
    const at = Number(ref) - 1, el = refs[at];
    if (!el || el.isConnected) return el || null;
    if (kind(el) !== "field" || secret(el)) return null;
    const now = [...document.querySelectorAll("input,textarea,[contenteditable]")].filter((f) => kind(f) === "field" && seen(f) && name(f) === called.get(el));
    if (now.length !== 1) return null;
    called.set(now[0], called.get(el));
    return refs[at] = now[0];
  };
  const gone = { error: "there's nothing by that number now; read the page again" };

  globalThis.__console = {
    read,
    settled: () => [document.readyState, document.body ? document.body.innerText.length : 0, location.href].join(" "),
    look(ref) { const el = find(ref); return el ? { kind: kind(el), name: name(el) || "no name", risk: risk(el), secret: kind(el) === "field" && secret(el), searches: searches(el), off: Boolean(el.disabled), host: location.hostname } : gone; },
    point(ref) { const el = find(ref); return el ? point(el) : gone; },
    // What Console itself filled in and is still there, for the person to check before it's sent.
    filled: () => [...typed.keys()].filter((el) => el.isConnected && (el.value ?? el.innerText)).map((el) => [name(el), short(tag(el) === "select" ? el.selectedOptions[0]?.text : el.value ?? el.innerText, 200)]).slice(0, 12),
    focus(ref) {
      const el = find(ref);
      if (!el) return gone;
      if (kind(el) !== "field" || secret(el)) return { error: "only the person can type there; hand it to them" };
      el.scrollIntoView({ block: "center", behavior: "instant" }); el.focus();
      if (["date", "time", "month", "week", "datetime-local"].includes(el.type)) return { set: true };
      if (el.select) el.select(); else { const all = document.createRange(); all.selectNodeContents(el); getSelection().removeAllRanges(); getSelection().addRange(all); }
      const at = el.getRootNode().activeElement;
      return at === el ? { ok: true } : { error: "it doesn't take typing" };
    },
    set(ref, value) {
      const el = find(ref);
      if (!el || secret(el)) return gone;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, value);
      for (const event of ["input", "change"]) el.dispatchEvent(new Event(event, { bubbles: true }));
      return el.value ? { ok: true } : { error: "it didn't take that. Dates go in as 2027-01-31, times as 18:30" };
    },
    wrote(ref) { const el = find(ref); if (el) typed.set(el, true); return { ok: Boolean(el && clean(el.value ?? el.innerText)) }; },
    choose(ref, wanted) {
      const el = find(ref);
      if (!el || kind(el) !== "list") return gone;
      const want = clean(wanted).toLowerCase(), options = [...el.options];
      const pick = options.find((o) => clean(o.text).toLowerCase() === want) || options.find((o) => clean(o.text).toLowerCase().includes(want));
      if (!pick) return { error: "that isn't one of its choices" };
      el.value = pick.value; pick.selected = true; typed.set(el, true);
      for (const event of ["input", "change"]) el.dispatchEvent(new Event(event, { bubbles: true }));
      return { ok: true };
    },
  };
  return true;
})()
