// What a tool was asked and what it gave back, under "How I did it" (console-chat-card.js), made easy to read:
// JSON on lines of its own, and what is only noise to a person (ids, very long texts) folded to its ends until tapped.
// It reads what it's given piece by piece and never needs it whole: the box cuts long answers short (trail.py).

const LONG = 160;             // a text longer than this is folded
const ID = /^(?:[0-9a-f]{12,}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9A-HJKMNP-TV-Z]{26}|(?:[0-9a-f]{2}:){5,}[0-9a-f]{2})$/i;
const KEY = /^(?=.*\d)(?=.*[a-z])(?=.*[A-Z])[A-Za-z0-9+/]{20,}={0,2}$/;   // letters, capitals and numbers in one long run
const TAIL = /^(.*[_:.-])((?:0x)?[0-9a-f]{6,}(?:[_-]\w{1,8})?)$/i;   // light.wiz_rgbw_a8bb50c3d1f0: a name with an id at its end

// Whether a word is an id, and what of it is worth showing: null when it's to be read as it is.
export function folded(word) {
  if ((ID.test(word) && /\d/.test(word) && /[a-z]/i.test(word)) || KEY.test(word)) return `${word.slice(0, 4)}…${word.slice(-3)}`;
  const tail = TAIL.exec(word);
  if (tail && /\d/.test(tail[2]) && !/^\d{4}(-|$)/.test(tail[2]) && !/^\d+$/.test(tail[2])) return `${tail[1]}…${tail[2].slice(-3)}`;
  return null;
}

// A text as parts: strings, and { full, short } for what is folded.
export function parts(text) {
  const out = [], put = (part) => { if (typeof part === "string" && typeof out[out.length - 1] === "string") out[out.length - 1] += part; else if (part !== "") out.push(part); };
  for (const word of String(text).split(/([\w.:+/-]+=*)/)) { const short = folded(word); put(short ? { full: word, short } : word); }
  return out;
}

const opens = { "{": "}", "[": "]" };

// JSON, whole or cut short, as parts with line breaks and two spaces a level. Not JSON: its text, as it is.
export function pretty(source) {
  const text = String(source ?? "");
  if (!/^\s*[[{]\s*(?:["{[\]}\d-]|true|false|null|$)/.test(text)) return fold(text);
  const out = [], put = (...more) => { for (const part of more) if (typeof part === "string" && typeof out[out.length - 1] === "string") out[out.length - 1] += part; else out.push(part); };
  const inside = [];   // the brackets open around here
  let fresh = true, named = false;   // at the start of a line; a value on the line of its name
  const line = () => { if (!fresh) put("\n"); put("  ".repeat(Math.max(0, inside.length - 1))); fresh = true; named = false; };
  const item = () => { if (inside[inside.length - 1] === "[" && !named) put("- "); };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === '"') {
      let end = i + 1;
      while (end < text.length && text[end] !== '"') end += text[end] === "\\" ? 2 : 1;
      const raw = text.slice(i + 1, end), key = /^\s*:/.test(text.slice(end + 1, end + 9));
      let said = raw;
      try { said = JSON.parse(`"${raw}"`); } catch (e) { /* cut in the middle: as it came */ }
      if (key) put(said); else { item(); put(...fold(said)); }
      fresh = false; i = end;
    } else if (opens[c]) {
      const close = text.indexOf(opens[c], i), all = close === -1 ? null : text.slice(i + 1, close);
      if (all !== null && !all.trim()) { item(); put("none"); fresh = false; i = close; continue; }
      if (c === "[" && all !== null && all.length < 48 && !/[[{"]/.test(all)) { item(); put(all.replace(/\s*,\s*/g, ", ").trim()); fresh = false; i = close; continue; }   // [255, 180, 107]
      item();
      const first = !out.length || (c === "{" && inside[inside.length - 1] === "[" && !named);   // its first name goes on this line
      inside.push(c);
      if (first) { fresh = true; named = false; } else line();
    } else if (c === "}" || c === "]") inside.pop();
    else if (c === ",") line();
    else if (c === ":") { put(": "); named = true; }
    else if (!/\s/.test(c)) { if (/[,[{]/.test(text.slice(0, i).trimEnd().slice(-1))) item(); put(c); fresh = false; }
  }
  return out.map((part) => (typeof part === "string" ? part.replace(/ +(?=\n)/g, "") : part)).filter((part) => part !== "");
}

function fold(text) {
  if (text.length <= LONG || /^\s*$/.test(text)) return parts(text);
  const cut = text.lastIndexOf(" ", LONG - 40);
  return [{ full: text, short: `${text.slice(0, cut > 40 ? cut : LONG - 40)}…` }];
}

// Draw a step's details into `node`. A folded part is a button: a tap shows all of it, another folds it again.
export function draw(node, text) {
  node.replaceChildren(...pretty(text).map((part) => {
    if (typeof part === "string") return document.createTextNode(part);
    const b = document.createElement("button");
    b.type = "button"; b.className = "fold"; b.textContent = part.short;
    b.setAttribute("aria-expanded", "false"); b.title = "Show all of it";
    b.addEventListener("click", () => {
      const open = b.getAttribute("aria-expanded") !== "true";
      b.setAttribute("aria-expanded", String(open)); b.textContent = open ? part.full : part.short; b.title = open ? "Show less" : "Show all of it";
    });
    return b;
  }));
}
