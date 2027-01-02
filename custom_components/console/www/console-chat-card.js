// Console chat card: talk to Console, this home's agent, from a dashboard.
//
// The card is one feed of chats, and each chat is a thread inside it (owner, 2026-11-28: "a feed of chats
// and each chat has its own mini history ... like a Facebook comment thread"). It is drawn as comments:
// each one an avatar, a name and its words in a bubble, with a line under it (when, Reply). What you ask
// is a top-level comment; Console's answer and everything after are replies indented under it. The box at
// the bottom starts a new chat. Reply opens a box inside that thread, and what's written there goes into
// that chat alone: only its messages are the model's context. View more replies opens a chat's own
// history in place. Everything is kept on the box (never in this card, never off the
// box) with the work behind every reply: where the request went and why, the model's thinking, each tool
// it used and what came back. Ten chats at a time from the newest.
//
// A turn is asked through Console's own websocket command (console/chat), which answers as the turn
// happens. One message is one turn: the command is never sent again when the connection comes back
// (resubscribe: false). A turn runs on the box whoever is listening, so a card that reloads, reconnects
// or opens the feed on another screen watches the running turn (console/chat/watch) or finds the reply
// in its chat.
//
// Above the box you type in: always three suggestions, each a tap that runs something now. Under it:
// quick actions, the suggestions this household keeps using (suggestions.py).
//
// With `front: true` it is Console's main screen (owner, 2026-12-23: "the chat screen with the audio should be
// the main interface", "extremely basic"; PRINCIPLES.md, "The front screen"). It opens on a greeting, how the
// house is, up to four things in the house worth a tap right now, the day's tip (today.py) and the box. Say or type
// something and only that chat is on screen: what's said next goes on with it, until New chat. Earlier chats opens the feed.
//
// Three ways in, side by side: type, speak into the box (Dictation), or talk and hear the answer (Call).
//
// The main screen listens from the moment it's open (owner, 2027-01-01: "the audio should be default listening"): talk and
// it answers, with the chat still there to read and type in. One small button floating over it mutes it. Muted or not is
// the person's own setting, kept on the box with their account (LISTENS), so it's the same in every browser and app, the
// next time and right away. The microphone is open only while this page is what's on the screen.
//
// A chat can have several turns at once: what's said while Console is still answering in it goes beside that, with
// what is known so far (overlap.py). `_lives` holds the turns this card is watching.
import { firstName, halts, hello, houseLine, icon, unreachable } from "./console-hearth.js";
import "./console-sheet.js"; // a screen under a reply: the same sheet the Add tab asks with
import "./console-homes.js"; // the home you're in and the way to your others, at the top of the main screen
import { draw } from "./console-steps.js";
import { Screen, SCREEN_STYLE } from "./console-browser.js";   // the bar beside the chat with the web browser Console uses for them: to watch, stop and take over

const TASK_MS = 1000;       // something an agent does outside this chat is shown once it takes this long
const SENSOR = "sensor.console_cloud_agent";
const PAGE = 10;
const REPLIES = 50;   // a chat's replies, read at a time
const OPENING = 2;    // a chat's opening in the feed: what was asked and the reply (history.py)
const REFRESH_MS = 5 * 60 * 1000;
const ASK = "Ask Console";
const LISTENS = "console_listens";      // the person's own (frontend/set_user_data): false is muted, anything else listens
const MIC_AT = "console_mic_at";        // and where they dragged its button to: {x, y}, each 0 to 1 of the way across and down
const SAY_MS = 10 * 60 * 1000;          // how long a question with buttons waits for its answer (extras.py)
const LAST = "console-chat-last";       // the chat that was on screen, so a look at the house and back finds it
const DRAG = 6;                         // moved this far with a finger on it, it's being dragged and not tapped
const TOUCHES = ["click", "keydown", "touchend"];
const LAST_MS = 30 * 60 * 1000;
const MIC = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V21h2v-3.1A7 7 0 0 0 19 11h-2z"/></svg>`;
const MIC_OFF = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 11.2V5a3 3 0 0 0-5.9-.8L15 10.1zM4.3 3 3 4.3l6 6V11a3 3 0 0 0 4.1 2.8l1.5 1.5A5 5 0 0 1 7 11H5a7 7 0 0 0 6 6.9V21h2v-3.1a7 7 0 0 0 3-1.1L19.7 21 21 19.7zM19 11h-2c0 .7-.1 1.3-.4 1.9l1.5 1.5c.6-1 .9-2.2.9-3.4z"/></svg>`;
const TALK = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 3h2v18h-2zM7 7h2v10H7zm8 0h2v10h-2zM3 10h2v4H3zm16 0h2v4h-2z"/></svg>`;
const STOP = `<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/></svg>`;
const SEND = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 20V7.8l-5.6 5.6L4 12l8-8 8 8-1.4 1.4L13 7.8V20z"/></svg>`;

const STYLE = `
  :host { display: block; height: 100%; }
  [hidden] { display: none !important; }
  ha-card { display: flex; flex-direction: column; height: 100%; min-height: var(--console-chat-height, 420px); overflow: hidden; position: relative; }
  .banner { padding: 10px 16px; font-size: 14px; line-height: 20px; }
  .banner.warn { background: color-mix(in srgb, var(--warning-color, #ffa600) 18%, transparent); }
  .banner.stop { background: color-mix(in srgb, var(--error-color, #db4437) 18%, transparent); }
  .banner.offline, .banner.off { background: color-mix(in srgb, var(--secondary-text-color, #888) 16%, transparent); }
  .banner.support { background: color-mix(in srgb, var(--warning-color, #ffa600) 26%, transparent); }
  .banner a, .earlier { color: var(--primary-color); cursor: pointer; text-decoration: underline; white-space: nowrap; }
  .post { display: flex; flex-direction: column; gap: 6px; padding-bottom: 6px; }
  .thread { display: flex; flex-direction: column; gap: 6px; margin-left: 40px; }
  .first, .replies { display: flex; flex-direction: column; gap: 6px; }
  .view, .replies .earlier { align-self: flex-start; font: inherit; font-size: 13px; font-weight: 600; border: 0; background: none; padding: 2px 0 2px 4px; color: var(--secondary-text-color); cursor: pointer; }
  .view:hover, .replies .earlier:hover, .foot button:hover { text-decoration: underline; }
  .av { flex: none; width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; font-size: 14px; font-weight: 700; text-transform: uppercase;
        background: color-mix(in srgb, var(--primary-text-color) 16%, transparent); color: var(--primary-text-color); }
  .it > .av { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .thread .av { width: 24px; height: 24px; font-size: 11px; }
  .rbox { display: flex; gap: 8px; align-items: center; padding: 0; }
  .rbox textarea { min-height: 34px; padding: 7px 12px; border-radius: 17px; font-size: 14px; line-height: 18px; background: var(--secondary-background-color); border-color: transparent; }
  .none { padding: 14px; color: var(--secondary-text-color); font-size: 14px; }
  .log { flex: 1; min-height: 0; min-width: 0; overflow-y: auto; padding: 12px 16px 6px; display: flex; flex-direction: column; gap: 10px; overscroll-behavior: contain;
         user-select: text; -webkit-user-select: text; }
  .top { display: flex; justify-content: center; font-size: 12px; color: var(--secondary-text-color); min-height: 4px; }
  .hello { color: var(--secondary-text-color); font-size: 14px; line-height: 20px; }
  .turn { display: flex; gap: 8px; align-items: flex-start; }
  .cb { min-width: 0; display: flex; flex-direction: column; gap: 2px; align-items: flex-start; }
  .bubble { max-width: 100%; padding: 7px 12px; border-radius: 16px; background: var(--secondary-background-color); color: var(--primary-text-color); }
  .who { display: block; font-size: 13px; font-weight: 700; line-height: 18px; }
  .msg { font-size: 15px; line-height: 20px; overflow-wrap: anywhere; user-select: text; -webkit-user-select: text; cursor: text; }
  .me .msg { white-space: pre-wrap; }
  .first-words { font-size: 15px; line-height: 20px; color: var(--secondary-text-color); } .first-words + .msg { margin-top: 8px; }
  .msg.error { color: var(--error-color, #db4437); }
  .msg > :first-child { margin-top: 0; } .msg > :last-child { margin-bottom: 0; }
  .msg p { margin: 0 0 8px; } .msg ul, .msg ol { margin: 0 0 8px; padding-left: 22px; } .msg li { margin: 2px 0; }
  .msg h3, .msg h4 { margin: 10px 0 6px; font-size: 15px; font-weight: 700; }
  .msg blockquote { margin: 0 0 8px; padding-left: 10px; border-left: 3px solid var(--divider-color); color: var(--secondary-text-color); }
  .msg code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 13px; background: color-mix(in srgb, var(--primary-text-color) 10%, transparent); padding: 1px 5px; border-radius: 5px; }
  .code { position: relative; margin: 0 0 8px; }
  .code pre { margin: 0; padding: 10px 12px; border-radius: 10px; background: color-mix(in srgb, var(--primary-text-color) 9%, transparent); overflow-x: auto; white-space: pre-wrap; word-break: break-word; }
  .code pre code { background: none; padding: 0; }
  .copy { font: inherit; font-size: 12px; padding: 3px 9px; border-radius: 12px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-color); cursor: pointer; }
  .code .copy { position: absolute; top: 6px; right: 6px; }
  .foot { display: flex; gap: 12px; align-items: center; font-size: 12px; color: var(--secondary-text-color); padding-left: 12px; }
  .foot button, .foot .copy { font: inherit; font-size: 12px; font-weight: 700; border: 0; background: none; padding: 0; color: var(--secondary-text-color); cursor: pointer; border-radius: 0; }
  details.steps { font-size: 12px; color: var(--secondary-text-color); margin: 0 0 0 12px; align-self: stretch; }
  details.steps summary { cursor: pointer; list-style: none; display: flex; align-items: center; gap: 6px; padding: 2px 0; }
  details.steps summary::-webkit-details-marker { display: none; }
  details.steps summary::after { content: "\\25BE"; font-size: 11px; }
  details.steps[open] summary::after { content: "\\25B4"; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--primary-color); animation: pulse 1s ease-in-out infinite; }
  @keyframes pulse { 0%, 100% { opacity: .25; } 50% { opacity: 1; } }
  @media (prefers-reduced-motion: reduce) { .dot { animation: none; } }
  .steplist { margin: 4px 0 6px; padding: 0 0 0 12px; border-left: 2px solid var(--divider-color); display: flex; flex-direction: column; gap: 6px; }
  .step .t { color: var(--primary-text-color); }
  .step.failed .t { color: var(--error-color, #db4437); }
  .step .d { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; user-select: text; -webkit-user-select: text; }
  .step .fold { font: inherit; padding: 0 5px; border: 0; border-radius: 6px; background: color-mix(in srgb, var(--primary-text-color) 9%, transparent); color: inherit; cursor: pointer; text-align: left; overflow-wrap: anywhere; }
  .step .fold:hover { color: var(--primary-text-color); } .step .fold:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
  .one { font: inherit; font-size: 13px; align-self: flex-start; min-height: 32px; margin: 2px 0 0 12px; padding: 0 12px; border: 1px solid var(--divider-color); border-radius: 16px; background: none; color: var(--primary-text-color); cursor: pointer; }
  [data-view=chat] .one { margin-left: 0; } .one[hidden] { display: none; }
  .tasks { padding: 4px 16px; } .tasks[hidden] { display: none; }
  .task { display: flex; align-items: center; gap: 8px; font-size: 14px; color: var(--secondary-text-color); } .task .name { flex: 1; min-width: 0; }
  .task button { font: inherit; font-weight: 600; min-height: 44px; padding: 0 12px; border: 0; background: none; color: var(--primary-color); cursor: pointer; } .task button:disabled { color: inherit; cursor: default; }
  .step.think .d { font-style: italic; }
  .step .more { font: inherit; font-size: 11px; margin-left: 8px; padding: 0; border: 0; background: none; color: var(--primary-color); text-decoration: underline; cursor: pointer; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; }
  .strip { display: flex; align-items: baseline; gap: 8px; padding: 8px 12px 0; }
  .strip.quick { padding: 0 12px 10px; }
  .strip .row { display: flex; gap: 6px 8px; min-width: 0; }
  .strip.suggested .row { flex-wrap: wrap; }   /* all three are always in view, on a phone too */
  .strip.quick .row { overflow-x: auto; padding-bottom: 2px; scrollbar-width: thin; }
  .chip { display: inline-flex; align-items: center; flex: none; max-width: 100%; border: 1px solid var(--divider-color); border-radius: 16px; font-size: 13px; background: none; color: var(--primary-text-color); font-family: inherit; white-space: nowrap; }
  button.chip, .chip .go { cursor: pointer; }
  button.chip { padding: 6px 12px; }
  .chip .go { border: 0; background: none; color: inherit; font: inherit; padding: 6px 12px; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .chip .x { border: 0; background: none; color: var(--secondary-text-color); font: inherit; cursor: pointer; min-width: 32px; min-height: 32px; padding: 0 9px 0 0; }
  .chip.quick { border-color: color-mix(in srgb, var(--primary-color) 55%, var(--divider-color)); background: color-mix(in srgb, var(--primary-color) 9%, transparent); }
  .chip[disabled], .chip .go[disabled] { opacity: .5; cursor: default; }
  form { display: flex; gap: 8px; padding: 8px 12px 10px; align-items: flex-end; }
  textarea { flex: 1; min-width: 0; min-height: 42px; max-height: 140px; padding: 10px 14px; border-radius: 21px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); font: inherit; font-size: 15px; line-height: 20px; resize: none; box-sizing: border-box; }
  textarea:focus { outline: 2px solid var(--primary-color); outline-offset: -1px; }
  button.send, button.call, button.dictate, button.halt { flex: none; width: 44px; height: 44px; border-radius: 50%; border: 0; cursor: pointer; display: grid; place-items: center; padding: 0; background: var(--primary-color); color: var(--text-primary-color, #fff); }
  button.dictate { background: none; color: var(--secondary-text-color); }
  button.dictate.on { color: var(--text-primary-color, #fff); background: var(--error-color, #db4437); box-shadow: 0 0 0 calc(var(--level, 0) * 10px) color-mix(in srgb, var(--error-color, #db4437) 30%, transparent); }
  form svg { width: 22px; height: 22px; fill: currentColor; }
  .ears:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  button.halt[disabled] { opacity: .5; cursor: default; }
  button:focus-visible, a:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .note { padding: 6px 20px 0; font-size: 14px; color: var(--error-color, #db4437); }
  .msg a { color: var(--primary-color); }
  .msg a.tap { display: inline-flex; align-items: center; min-height: 44px; padding: 0 20px; border-radius: 22px; background: var(--primary-color); color: var(--text-primary-color, #fff); font-weight: 600; text-decoration: none; }
  .msg .say { min-height: 44px; padding: 0 20px; border-radius: 22px; border: 0; background: var(--primary-color); color: var(--text-primary-color, #fff); font: inherit; font-weight: 600; cursor: pointer; }
  .msg .says { display: flex; flex-wrap: wrap; gap: 8px; }
  .msg .say + .say { background: none; border: 1px solid var(--divider-color); color: var(--primary-text-color); }
  .msg .say:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .screen { margin: 8px 0 4px; width: min(520px, 100%); } .screen .did { margin: 0 0 8px; font-size: 13.5px; color: var(--secondary-text-color); }
  .screen .again { min-height: 40px; padding: 0 16px; border-radius: 20px; border: 1px solid var(--divider-color, #8887); background: none; color: inherit; font: inherit; font-size: 13.5px; cursor: pointer; }
  .screen .again:focus-visible { outline: 2px solid var(--primary-color, #d97230); outline-offset: 2px; }
  .bar, .welcome { display: none; }

  /* Console's main screen: one thing at a time. "start" greets, "chat" is the chat on screen, "feed" is all of them. */
  :host([front]) { height: calc(100vh - var(--header-height, 56px) - env(safe-area-inset-top, 0px)); height: calc(100dvh - var(--header-height, 56px) - env(safe-area-inset-top, 0px)); }
  ha-card[data-view] { min-height: 0; border: 0; box-shadow: none; background: none; padding-bottom: env(safe-area-inset-bottom, 0px); }
  ha-card[data-view] > * { box-sizing: border-box; width: 100%; max-width: 720px; margin-inline: auto; flex: none; }
  ha-card[data-view] > .log { flex: 1; padding: 8px 20px; gap: 20px; }
  ha-card[data-view] .bar { display: flex; min-height: 44px; padding: 4px 12px 0; }
  .bar span { flex: 1; } .bar button { flex: none; } .bar console-homes { z-index: 5; }
  .bar button { border: 0; background: none; font: inherit; font-size: 14px; font-weight: 500; min-height: 44px; padding: 0 10px; color: var(--secondary-text-color); cursor: pointer; border-radius: 12px; }
  .bar .pick { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .bar .pick::after { content: " \\25BE"; font-size: 11px; }
  .picker { position: absolute; z-index: 5; top: 50px; left: 50%; transform: translateX(-50%); padding: 8px; border: 1px solid var(--divider-color); border-radius: 18px;
            background: var(--card-background-color, #fff); box-shadow: 0 8px 28px rgba(0, 0, 0, .18); max-height: calc(100% - 70px); overflow-y: auto; }
  ha-card[data-view] > .picker { width: min(340px, calc(100% - 24px)); margin: 0; }
  .picker button { font: inherit; border: 0; background: none; color: var(--primary-text-color); cursor: pointer; border-radius: 12px; min-height: 44px; }
  .picker .models button { display: flex; flex-direction: column; justify-content: center; width: 100%; min-height: 52px; padding: 6px 12px; text-align: start; }
  .picker .n { font-size: 15px; font-weight: 500; } .picker .a { font-size: 13px; line-height: 18px; color: var(--secondary-text-color); } .picker p.a { margin: 8px 12px 6px; }
  .picker .h { font-size: 13px; font-weight: 600; color: var(--secondary-text-color); padding: 10px 12px 4px; }
  .picker .levels { display: flex; gap: 2px; padding: 0 4px; } .picker .levels button { flex: 1 1 auto; padding: 0 4px; } .picker .levels .n { font-size: 14px; }
  .picker button:hover { background: color-mix(in srgb, var(--primary-text-color) 6%, transparent); }
  .picker [aria-checked=true] { background: color-mix(in srgb, var(--primary-color) 14%, transparent); } .picker [aria-checked=true] .n { color: var(--primary-color); font-weight: 600; }
  .bar button:hover { color: var(--primary-text-color); }
  .foot .open { display: none; }
  [data-view=feed] .av, [data-view=feed] .bubble, [data-view=feed] .thread, [data-view=feed] .reply, [data-view=feed] .copy, [data-view=feed] .ask details { display: none !important; }
  ha-card[data-view=feed] > .log { gap: 0; } [data-view=feed] .ask .turn, [data-view=feed] .ask .cb { display: block; max-width: none; width: 100%; }
  [data-view=feed] .ask .foot { padding: 0; border-bottom: 1px solid var(--divider-color); }
  [data-view=feed] .foot .open { display: block; order: -1; flex: 1; min-width: 0; min-height: 52px; text-align: start; font-size: 16px; font-weight: 400; color: var(--primary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  [data-view=feed] .foot span { flex: none; } [data-view=feed] .foot button { min-height: 44px; }
  [data-view=start] > .log, [data-view=chat] .post:not(.now), [data-view=chat] .top, [data-view=chat] .view, [data-view=chat] .reply,
  [data-view=chat] > .strip, [data-view=feed] > .strip, [data-view] form .call, .live form .dictate { display: none !important; }
  .ears { position: absolute; z-index: 4; right: max(12px, env(safe-area-inset-right, 0px)); top: 60px; display: inline-flex; align-items: center; gap: 6px; min-width: 44px; height: 44px; padding: 0 11px; box-sizing: border-box;
          border: 1px solid var(--divider-color); border-radius: 22px; background: var(--card-background-color, #fff); color: var(--secondary-text-color); font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; box-shadow: 0 6px 20px -8px rgba(0, 0, 0, .35); }
  ha-card[data-view] > .ears { width: auto; margin: 0; touch-action: none; user-select: none; -webkit-user-select: none; }
  .moved > .ears { right: auto; left: calc(12px + var(--x) * (100% - 24px)); top: calc(12px + var(--y) * (100% - 24px)); translate: calc(var(--x) * -100%) calc(var(--y) * -100%); }
  .ears.held { cursor: grabbing; scale: 1.1; } .ears svg { width: 20px; height: 20px; fill: currentColor; flex: none; }
  @media (max-width: 860px) { ha-card[data-view=chat]:not(.moved) > .log, ha-card[data-view=feed]:not(.moved) > .log { padding-top: 64px; } }   /* the first words aren't under it */
  .live .ears { color: var(--text-primary-color, #fff); background: var(--primary-color); border-color: transparent; }
  [data-view=start] > .welcome { display: flex; flex: 1; min-height: 0; overflow-y: auto; flex-direction: column; align-items: center; justify-content: safe center; text-align: center; padding: 0 20px 12px; }
  .welcome h1 { margin: 0; font-family: "Fraunces", ui-serif, Georgia, serif; font-weight: 400; letter-spacing: -.01em; font-size: clamp(30px, 8vw, 44px); line-height: 1.12; }
  .welcome h1 em { color: var(--primary-color); }
  .welcome .now { margin: 10px 0 0; font-size: 16px; color: var(--secondary-text-color); min-height: 22px; }
  .hint { font-size: 15px; color: var(--secondary-text-color); margin: 10px 0 0; }
  .welcome .hello { max-width: 26em; margin-top: 16px; } .welcome .hello:empty { display: none; }
  .welcome .chips { justify-content: center; }
  [data-view] .strip.suggested .row { justify-content: center; width: 100%; }
  [data-view] .strip .chip { font-size: 14px; border-radius: 20px; } [data-view] button.chip, [data-view] .chip .go { min-height: 40px; }
  [data-view] form:not(.rbox) { padding: 12px 16px 14px; }
  [data-view] form:not(.rbox) textarea { min-height: 48px; padding: 13px 18px; border-radius: 24px; font-size: 16px; }
  [data-view] form:not(.rbox) button { width: 48px; height: 48px; }
  [data-view=chat] .av, [data-view=chat] .who { display: none; }
  [data-view=chat] .thread { margin-left: 0; gap: 18px; } [data-view=chat] .post, [data-view=chat] .first, [data-view=chat] .replies { gap: 18px; }
  [data-view=chat] .turn.me { justify-content: flex-end; } [data-view=chat] .turn.me .cb { align-items: flex-end; max-width: 85%; } [data-view=chat] .turn.me .foot { display: none; }
  [data-view=chat] .turn.it .bubble { background: none; padding: 0; } [data-view=chat] .turn.it .foot, [data-view=chat] details.steps { padding-left: 0; margin-left: 0; }
  [data-view=chat] details.steps { font-size: 13px; } [data-view=chat] details.steps summary { min-height: 32px; }
  [data-view=chat] .turn.it .foot { display: none; } [data-view=chat] .turn.it:hover .foot, [data-view=chat] .turn.it:focus-within .foot { display: flex; }
  [data-view=chat] .msg, [data-view=chat] .first-words { font-size: 16px; line-height: 24px; } [data-view=chat] .bubble { padding: 10px 16px; border-radius: 20px; }
  .today { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; width: 100%; max-width: 560px; margin-top: clamp(16px, 4vh, 36px); } .today[hidden], .tip[hidden] { display: none; }
  .today > :last-child:nth-child(odd) { grid-column: 1 / -1; }   /* one or three: no gap at the end */
  .card { display: grid; grid-template-columns: auto 1fr; align-items: center; gap: 2px 12px; min-height: 84px; padding: 12px 14px; box-sizing: border-box; text-align: start; font: inherit; cursor: pointer;
          border: 1px solid var(--divider-color); border-radius: 18px; background: var(--card-background-color, #fff); color: var(--primary-text-color); }
  .card ha-icon { grid-row: span 3; color: var(--secondary-text-color); --mdc-icon-size: 24px; width: 24px; }
  .card span { min-width: 0; overflow: hidden; text-overflow: ellipsis; } .card .n { font-size: 15px; font-weight: 600; line-height: 19px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
  .card .s { font-size: 13.5px; white-space: nowrap; } .card .w { font-size: 12.5px; line-height: 16px; color: var(--secondary-text-color); } .card .w:empty { display: none; }
  .card.on { background: color-mix(in srgb, var(--primary-color) 13%, var(--card-background-color, #fff)); border-color: color-mix(in srgb, var(--primary-color) 45%, transparent); } .card.on ha-icon, .card.on .s { color: var(--primary-color); }
  .card[disabled] { opacity: .55; cursor: default; }
  .tip { max-width: 560px; margin-top: 18px; font-size: 14px; line-height: 20px; color: var(--secondary-text-color); } .tip b { font-weight: 600; color: var(--primary-text-color); }
  .tip button { font: inherit; display: block; margin: 0 auto; min-height: 44px; padding: 0 12px; border: 0; background: none; color: var(--primary-color); font-weight: 600; cursor: pointer; }
`;

// What Console said while the answer was still to come, above the answer.
function first(turn, words) { if (words) turn.bubble.before(el("div", "first-words", words)); }

// The model's thinking, as one line: its first sentence (or what it has so far), at most GIST characters.
// The whole of it stays one tap away ("Show all"). Owner, 2026-11-27: the full stream was too noisy.
const GIST = 110;
const gist = (text) => {
  const flat = String(text || "").replace(/[*_`#>]+/g, "").replace(/\s+/g, " ").trim();
  const end = flat.search(/[.!?](\s|$)/);
  const first = end >= 0 ? flat.slice(0, end + 1) : flat;
  return first.length > GIST ? `${first.slice(0, GIST - 1).trimEnd()}…` : first;
};
const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
const credits = (usd) => { const c = (usd || 0) * 100; return c >= 10 ? String(Math.round(c)) : c >= 0.1 ? c.toFixed(1) : c.toFixed(2); };
const go = (path) => { history.pushState(null, "", path); window.dispatchEvent(new CustomEvent("location-changed")); };
const copyText = async (text, button) => {
  try { await navigator.clipboard.writeText(text); }
  catch (e) { const area = el("textarea"); area.value = text; document.body.appendChild(area); area.select(); try { document.execCommand("copy"); } catch (e2) { /* nothing more to try */ } area.remove(); }
  if (button) { const was = button.textContent; button.textContent = "Copied"; setTimeout(() => { button.textContent = was; }, 1400); }
};

// --- Markdown, built as DOM nodes (never as HTML), so nothing in a reply can run -------------------
// A page of this house opens here, in place; anything else in a tab of its own.
function anchor(text, address) {
  const a = el("a", "", text); a.href = address;
  if (address[0] === "/") a.addEventListener("click", (event) => { event.preventDefault(); go(address); });
  else { a.target = "_blank"; a.rel = "noopener noreferrer"; }
  return a;
}

function inline(parent, text) {
  const pattern = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(\[[^\]]+\]\((?:https?:\/\/|\/con(?:fig|sole)\b)[^\s)]+\))/g;
  let last = 0, match;
  while ((match = pattern.exec(text))) {
    if (match.index > last) parent.appendChild(document.createTextNode(text.slice(last, match.index)));
    const token = match[0];
    if (token[0] === "`") parent.appendChild(el("code", "", token.slice(1, -1)));
    else if (token.startsWith("**")) { const b = el("strong"); inline(b, token.slice(2, -2)); parent.appendChild(b); }
    else if (token[0] === "*") { const i = el("em"); inline(i, token.slice(1, -1)); parent.appendChild(i); }
    else { const parts = /\[([^\]]+)\]\((.+)\)/.exec(token); parent.appendChild(anchor(parts[1], parts[2])); }
    last = match.index + token.length;
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
}

// What can be said back with a tap. The box sends them beside the reply (guide.py, extras.py); nothing in a reply's own
// words can become one, whatever it claims.
function says(target, choices) {
  if (!Array.isArray(choices) || !choices.length) return;
  const row = el("p", "says");
  for (const text of choices.slice(0, 8)) {
    const b = el("button", "say", String(text)); b.type = "button";
    b.addEventListener("click", () => b.dispatchEvent(new CustomEvent("console-say", { bubbles: true, composed: true, detail: String(text) })));
    row.appendChild(b);
  }
  target.appendChild(row);
}

function markdown(target, source) {
  target.replaceChildren();
  const lines = String(source || "").replace(/\r/g, "").split("\n");
  let i = 0, list = null, para = [];
  const flush = () => { if (para.length) { const p = el("p"); inline(p, para.join("\n")); p.style.whiteSpace = "pre-wrap"; if (p.childNodes.length === 1 && p.firstChild.tagName === "A") p.firstChild.className = "tap"; target.appendChild(p); para = []; } };   // a link on its own is something to tap
  while (i < lines.length) {
    const line = lines[i];
    const fence = /^\s*```(\w*)\s*$/.exec(line);
    if (fence) {
      flush(); list = null;
      const body = [];
      i += 1;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) { body.push(lines[i]); i += 1; }
      i += 1;
      const box = el("div", "code"), pre = el("pre"), code = el("code", "", body.join("\n")), button = el("button", "copy", "Copy");
      button.type = "button";
      button.addEventListener("click", () => copyText(body.join("\n"), button));
      pre.appendChild(code); box.append(pre, button); target.appendChild(box);
      continue;
    }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    const numbered = /^\s*(\d+)[.)]\s+(.*)$/.exec(line);
    const quote = /^>\s?(.*)$/.exec(line);
    if (heading) { flush(); list = null; const h = el(heading[1].length <= 2 ? "h3" : "h4"); inline(h, heading[2]); target.appendChild(h); }
    else if (bullet || numbered) {
      flush();
      const kind = bullet ? "UL" : "OL";
      if (!list || list.tagName !== kind) { list = el(kind.toLowerCase()); if (numbered) list.start = Number(numbered[1]); target.appendChild(list); }
      const item = el("li"); inline(item, (bullet || numbered)[bullet ? 1 : 2]); list.appendChild(item);
    }
    else if (quote) { flush(); list = null; const q = el("blockquote"); inline(q, quote[1]); target.appendChild(q); }
    else if (!line.trim()) { flush(); if (list && !(lines[i + 1] && /^\s*(\d+[.)]|[-*])\s+/.test(lines[i + 1]))) list = null; }
    else if (list && /^\s{2,}\S/.test(line)) { const item = list.lastElementChild; item.appendChild(document.createTextNode(" ")); inline(item, line.trim()); }
    else { list = null; para.push(line); }
    i += 1;
  }
  flush();
}

const ago = (iso) => {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.round(minutes / 60)} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
};

class ConsoleChatCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._busy = false;      // a turn is running in one of the chats on screen
    this._loaded = false;    // the first read of the box is done
    this._banner = "";
    this._posts = new Map(); // the chats on screen, by id
    this._reply = null;      // the chat being replied in (null: what's typed starts a new chat)
    this._from = 0;          // index of the oldest chat on screen, in the feed
    this._more = false;      // whether the feed holds earlier ones
    this._sig = "";          // the feed as it was last read: a change means read it again
    this._seq = 0;           // goes up whenever the feed is drawn again: a late answer for the old one is dropped
    this._lives = new Set(); // the turns being watched, oldest first; each has its chat and what ends its subscription
    this._seenSent = "";
  }

  setConfig(config) { this._config = { title: "Console", ...config }; this._front = Boolean(config.front); this.toggleAttribute("front", this._front); this._build(); }
  static getStubConfig() { return { title: "Console" }; }
  getCardSize() { return 9; }
  getGridOptions() { return { columns: 12, rows: 9, min_rows: 6 }; }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (this._sheet) this._sheet.hass = hass;
    const sensor = hass.states[SENSOR];
    const key = sensor ? `${sensor.state}|${sensor.attributes.banner || ""}` : "none";
    if (key !== this._banner) { this._banner = key; this._drawBanner(sensor); if (this._loaded) this._tune(); }   // it may be able to listen now
    if (this._front) { this._greet(); this._states_of_cards(); this.shadowRoot.querySelector("console-homes").hass = hass; }
    if (first) this._start();
  }

  connectedCallback() {
    if (this._loaded) { this._follow_tasks(); this._follow_listening(); }
    if (!this._touched) {   // a browser may hold sound back until the page is touched: any touch will do
      this._touched = () => { if (this._audio && this._audio.state !== "running") this._audio.resume().catch(() => {}); };
      for (const kind of TOUCHES) window.addEventListener(kind, this._touched, true);
    }
    if (!this._timer) this._timer = setInterval(() => { if (!this._busy && document.visibilityState === "visible") this._loadSuggested(); }, REFRESH_MS);
    if (!this._onVisible) {
      this._onVisible = () => { this._tune(); if (document.visibilityState === "visible" && this._loaded) this._resync(); };
      document.addEventListener("visibilitychange", this._onVisible);
    }
  }

  disconnectedCallback() {
    if (this._web) this._web.close();
    if (this._call && this._call.end) this._call.end();
    if (this._ear) this._ear.end();
    if (this._audio) { this._audio.close().catch(() => {}); this._audio = null; }
    if (this._setting) { const stop = this._setting; this._setting = null; try { stop(); } catch (e) { /* already closed */ } }
    if (this._touched) { for (const kind of TOUCHES) window.removeEventListener(kind, this._touched, true); this._touched = null; }
    if (this._dictation) this._dictation.stop();
    clearInterval(this._timer); this._timer = null;
    clearTimeout(this._later);
    if (this._tasks) { const stop = this._tasks; this._tasks = null; try { stop(); } catch (e) { /* already closed */ } }
    if (this._onVisible) { document.removeEventListener("visibilitychange", this._onVisible); this._onVisible = null; }
  }

  _ws(message) { return this._hass.callWS(message); }

  async _start() {
    // When the connection to Home Assistant comes back (the phone woke up, the Wi-Fi returned), read the
    // chat again from the box: the turn that was running went on without this card.
    this._hass.connection.addEventListener("ready", () => { if (this._loaded) { this._resync(true); this._tune(); } });
    try { this._welcome = (await this._ws({ type: "console/status" })).onboarding || {}; } catch (e) { this._welcome = {}; }
    this._follow_tasks();
    if (this._front && this._hass.user && this._hass.user.is_admin) this._pick();
    this._ws({ type: "console/metrics/seen", screen: "chat_card" }).catch(() => {});  // usage details: that the card was opened, nothing else
    this._loadSuggested();
    if (this._front) this._current = this._lastChat();
    await this._loadFeed();
    this._loaded = true;
    if (this.isConnected) this._follow_listening();
    this._bottom();
    this._draft();
  }

  // A card that sent someone here to ask for something (Routines: New, Change) leaves the first words in the address.
  // They go in the box for the person to finish and send. Nothing is ever sent for them.
  _draft() {
    const asked = new URLSearchParams(location.search), text = asked.get("say");
    if (!text || !this._front) return;
    asked.delete("say");
    history.replaceState(history.state, "", `${location.pathname}${asked.size ? `?${asked}` : ""}`);
    this._area.value = text.slice(0, 200); this._sized();
    this._area.focus({ preventScroll: true }); this._area.setSelectionRange(this._area.value.length, this._area.value.length);
  }

  _build() {
    const root = this.shadowRoot;
    root.innerHTML = `<style>${STYLE}${SCREEN_STYLE}</style>
      <ha-card>
        <div class="banner" hidden></div>
        <div class="bar">${this._front ? "<console-homes></console-homes>" : ""}<span></span><button class="fresh" type="button">New chat</button><button class="pick" type="button" aria-haspopup="dialog" aria-expanded="false" hidden></button><button class="all" type="button">Earlier chats</button></div>
        <div class="picker" role="dialog" aria-label="Model and thinking" hidden></div>
        <div class="log" role="log" aria-live="polite"><div class="top"></div>${this._front ? "" : `<div class="hello"></div>`}</div>
        <div class="welcome"><h1></h1><p class="now" role="status"></p>${this._front ? `<div class="hello"></div>` : ""}
          <p class="hint" aria-hidden="true"></p><div class="today" role="group" aria-label="Right now" hidden></div><div class="tip" hidden></div></div>
        ${this._front ? `<button class="ears" type="button"></button>` : ""}
        <div class="strip suggested" hidden><div class="row" role="group" aria-label="Suggestions"></div></div>
        <div class="tasks" role="group" aria-label="What Console is working on" hidden></div>
        <div class="note" role="alert" hidden></div>
        <form><textarea rows="1" placeholder="${ASK}" aria-label="Ask Console" enterkeyhint="send"></textarea>
        <button class="dictate" type="button" aria-pressed="false" aria-label="Speak instead of typing" title="Speak instead of typing">${MIC}</button>
        <button class="call" type="button" aria-label="Talk to Console" title="Talk, and hear the answer">${TALK}</button>
        <button class="send" type="submit" aria-label="Send" title="Send" hidden>${SEND}</button>
        <button class="halt" type="button" aria-label="Stop" title="Stop" hidden>${STOP}</button></form>
        <div class="strip quick" hidden><div class="row" role="group" aria-label="Quick actions"></div></div>
      </ha-card>`;
    if (this._config.title) root.querySelector("ha-card").setAttribute("header", this._config.title);
    this._log = root.querySelector(".log");
    this._web = new Screen({ host: root.querySelector("ha-card"), ws: (message) => this._ws(message), ask: (path, init) => this._hass.fetchWithAuth(path, init), failed: (text) => this._note(text) });
    this._top = root.querySelector(".top");
    this._hello = root.querySelector(".hello");
    this._suggestedRow = root.querySelector(".strip.suggested");
    this._quickRow = root.querySelector(".strip.quick");
    const area = root.querySelector("form:not(.rbox) textarea");
    this._area = area;
    const submit = async () => {
      if (this._dictation) await this._dictation.stop();   // the last words said are part of it
      const text = area.value.trim();
      if ((this._running && halts(text)) || (this._aloud() && halts(text))) { area.value = ""; this._sized(); this._stop(); return; }
      if (text && this._free(this._on()) && this._loaded) { area.value = ""; this._sized(); this._send(text, this._on()); }
    };
    root.querySelector("form").addEventListener("submit", (event) => { event.preventDefault(); submit(); });
    area.addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); } if (event.key === "Escape" && (this._running || this._aloud())) this._stop(); });
    root.querySelector("button.halt").addEventListener("click", () => this._stop());
    area.addEventListener("input", () => { this._note(""); this._sized(); });
    root.addEventListener("console-say", (event) => {
      const at = event.composedPath()[0], post = [...this._posts.values()].find((p) => p.node.contains(at)) || this._on();
      if (this._free(post) && this._loaded) this._send(event.detail, post);
    });
    for (const talk of root.querySelectorAll("button.call, button.ears")) talk.addEventListener("click", () => {
      if (this._dragged) { this._dragged = false; return; }   // let go of after a drag: that isn't a tap
      if (this._front) this._mute(); else this._talk();
    });
    if (this._front) { this._draw_ears(); this._movable(root.querySelector(".ears")); }
    root.querySelector("button.dictate").addEventListener("click", () => this._dictate());
    root.querySelector(".bar .pick").addEventListener("click", () => this._open_picker(root.querySelector(".picker").hidden));
    root.addEventListener("pointerdown", (event) => { if (!root.querySelector(".picker").hidden && !event.composedPath().some((n) => n.classList && (n.classList.contains("picker") || n.classList.contains("pick")))) this._open_picker(false); });
    root.addEventListener("keydown", (event) => { if (event.key === "Escape" && !root.querySelector(".picker").hidden) { event.stopPropagation(); this._open_picker(false); root.querySelector(".bar .pick").focus(); } }, true);
    root.querySelector(".bar .fresh").addEventListener("click", () => { this._look("start"); area.focus(); });
    root.querySelector(".bar .all").addEventListener("click", () => { this._look("feed"); this._bottom(); });
    if (this._front) this._look("start");
    // Earlier chats come when the person pulls up past the top.
    this._log.addEventListener("wheel", (event) => { if (event.deltaY < 0 && this._log.scrollTop < 2) this._earlier(); }, { passive: true });
    let touchY = null;
    this._log.addEventListener("touchstart", (event) => { touchY = this._log.scrollTop < 2 ? event.touches[0].clientY : null; }, { passive: true });
    this._log.addEventListener("touchmove", (event) => { if (touchY !== null && event.touches[0].clientY - touchY > 60) { touchY = null; this._earlier(); } }, { passive: true });
    // A suggestion counts as seen when it is really on screen, not when the dashboard merely holds this card.
    if (window.IntersectionObserver) new IntersectionObserver((entries) => { this._onScreen = entries.some((entry) => entry.isIntersecting); this._seen(); }).observe(this._suggestedRow);
    else this._onScreen = true;
  }

  // --- the main screen: what is on it (start, chat or feed) ---------------------------------------------

  _look(view, post) {
    if (!this._front) return;
    this._view = view;
    this._current = view === "chat" ? post : null;
    const card = this.shadowRoot.querySelector("ha-card");
    card.dataset.view = view;
    for (const node of this._log.querySelectorAll(".post")) node.classList.toggle("now", Boolean(post) && node === post.node);
    card.querySelector(".bar .fresh").hidden = view === "start";
    card.querySelector("console-homes").toggleAttribute("small", view !== "start");   // four things share a phone's width then
    card.querySelector(".bar .all").hidden = view === "feed" || !this._any;
    this._keep();
  }

  // The chat on screen, which what's typed or said goes on with. None: it starts a new one.
  _on() { return this._front && this._view === "chat" ? this._current : null; }

  _keep() {
    if (!this._loaded) return;   // still finding the chat that was open: don't forget it
    try { if (this._current && this._current.id) sessionStorage.setItem(LAST, JSON.stringify({ id: this._current.id, at: Date.now() })); else sessionStorage.removeItem(LAST); } catch (e) { /* private browsing: start fresh */ }
  }

  _lastChat() {
    try { const last = JSON.parse(sessionStorage.getItem(LAST)); return last && Date.now() - last.at < LAST_MS ? { id: last.id } : null; } catch (e) { return null; }
  }

  _greet() {
    const root = this.shadowRoot, line = houseLine(this._hass.states, this._config), key = `${new Date().getHours()}|${line}`;
    if (key === this._greeted) return;
    this._greeted = key;
    const name = firstName(this._hass.user && this._hass.user.name), title = root.querySelector(".welcome h1");
    title.replaceChildren(hello(new Date().getHours()), ...(name ? [", ", el("em", "", name)] : []), ".");
    root.querySelector(".welcome .now").textContent = line;
  }

  // The box grows with what's in it, and offers Send once there is something to send. While Console works it offers Stop.
  _sized() {
    const area = this._area, form = area.form, some = Boolean(area.value.trim());
    area.style.height = "auto";
    area.style.height = area.value ? `${Math.min(area.scrollHeight + 2, 140)}px` : "";
    form.querySelector(".halt").hidden = !this._running && !this._aloud();
    form.querySelector(".send").hidden = !some || !this._free(this._on());
    form.querySelector(".call").hidden = some || Boolean(this._running);
  }

  // Whether something can be sent into a chat now: nothing is running, or it runs in that very chat.
  _free(post) { return !this._busy || Boolean(post && post.id && [...this._lives].some((live) => live.post === post)); }

  // With several turns at once each has its own Stop; with one, the Stop by the box is enough.
  _ones() { for (const live of this._lives) if (live.button) live.button.hidden = this._lives.size < 2; }

  _unwatch(live) { this._lives.delete(live); if (live.button) live.button.remove(); this._ones(); if (live.stop) { try { live.stop(); } catch (e) { /* already closed */ } live.stop = null; } }

  // A turn ended: the card is free when it was the last one.
  _ended(live) {
    this._unwatch(live);
    const last = [...this._lives].pop();
    this._busy = Boolean(last); this._runs(last ? last.post : null);
  }

  // The chat Console is answering in, or none.
  _runs(post) {
    const halt = this.shadowRoot.querySelector("button.halt"), had = this.shadowRoot.activeElement === halt;
    this._running = post; this._halting = false; halt.disabled = false;
    this._sized();
    if (had && !post && matchMedia("(pointer: fine)").matches) this._area.focus({ preventScroll: true });
  }

  // Whether Console is reading a reply aloud, and the Stop for all of it: the words, and what is still being answered.
  _aloud() { return Boolean(this._ear && this._ear.saying); }
  _stop() { if (this._ear) this._ear.stop(); if (this._running) this._halt(); }

  // Stop. The turn ends on the box, and its own reply says what was already done. Closing the card isn't a Stop.
  // `live`: that turn alone.
  async _halt(live) {
    if (live) {
      live.button.disabled = true;
      for (let i = 0; !live.turn && i < 30; i++) await new Promise((go) => setTimeout(go, 100));
      try { await this._ws({ type: "console/chat/cancel", thread_id: live.post.id, turn: live.turn }); } catch (e) { live.button.disabled = false; }
      return;
    }
    const post = this._running;
    if (!post || this._halting) return;
    this._halting = true;
    this.shadowRoot.querySelector("button.halt").disabled = true;
    for (let i = 0; !post.id && i < 30; i++) await new Promise((go) => setTimeout(go, 100));   // a new chat learns its id with its first event
    let heard = false;
    try { heard = (await this._ws({ type: "console/chat/cancel", thread_id: post.id })).stopping; } catch (e) { /* the connection went: the person can press it again */ }
    if (!heard && this._running === post) { this._halting = false; this.shadowRoot.querySelector("button.halt").disabled = false; }
  }

  // Which model answers in this person's chats and calls, and how much it thinks (preferences.py): the last pick stays.
  async _pick(change) {
    const n = (this._picks = (this._picks || 0) + 1);
    try { const got = await this._ws({ type: "console/picker", ...change }); if (n === this._picks) this._picker = got; }
    catch (e) { if (change) this._note("That didn't change. Check the connection and try again."); }
    if (this._picker) this._draw_picker();
  }

  _open_picker(open) {
    const root = this.shadowRoot;
    root.querySelector(".picker").hidden = !open;
    root.querySelector(".bar .pick").setAttribute("aria-expanded", String(open));
    if (open) { const on = root.querySelector(".picker [aria-checked=true]"); if (on) on.focus(); }
  }

  _draw_picker() {
    const root = this.shadowRoot, box = root.querySelector(".picker"), chip = root.querySelector(".bar .pick");
    const { model, effort, models, thinking, note } = this._picker, now = models.find((one) => one.id === model) || models[0];
    const level = thinking.find((one) => one.id === effort) || thinking[0];
    chip.hidden = false; chip.textContent = `${now.short} · ${level.name}`; chip.setAttribute("aria-label", `Model: ${now.name}. Thinking: ${level.name}. Change`);
    const focused = root.activeElement && root.activeElement.dataset ? root.activeElement.dataset.id : null;
    const group = (name, rows, chosen, pick) => {
      const list = el("div", name === "Model" ? "models" : "levels"); list.setAttribute("role", "radiogroup"); list.setAttribute("aria-label", name);
      list.append(...rows.map((row) => {
        const b = el("button", ""); b.type = "button"; b.dataset.id = row.id; b.setAttribute("role", "radio"); b.setAttribute("aria-checked", String(row.id === chosen));
        b.append(el("span", "n", row.name)); if (row.about) b.append(el("span", "a", row.about));
        b.addEventListener("click", () => pick(row.id));
        return b;
      }));
      return list;
    };
    const set = (next) => { this._picker = { ...this._picker, ...next }; this._draw_picker(); this._pick({ model: this._picker.model, effort: this._picker.effort }); };
    const levels = thinking.filter((one) => now.efforts.includes(one.id));
    box.replaceChildren(group("Model", models, now.id, (id) => { const to = models.find((one) => one.id === id); set({ model: id, effort: to.efforts.includes(this._picker.effort) ? this._picker.effort : "auto" }); }),
      el("div", "h", "Thinking"), group("Thinking", levels, level.id, (id) => set({ effort: id })), el("p", "a", note));
    const back = focused && [...box.querySelectorAll("button")].find((b) => b.dataset.id === focused); if (back) back.focus();
  }

  // What agents are doing outside this chat (tasks.py), each with a Stop. One that is over in a moment never shows.
  async _follow_tasks() {
    if (this._tasks || !this._hass) return;
    this._tasks = () => {};
    const show = ({ tasks }) => {
      clearTimeout(this._later);
      const at = performance.now();
      const draw = () => {
        const box = this.shadowRoot.querySelector(".tasks"), old = tasks.filter((task) => task.ms + performance.now() - at >= TASK_MS);
        box.hidden = !old.length;
        box.replaceChildren(...old.map((task) => {
          const row = el("div", "task"), stop = el("button", "", task.stopping ? "Stopping…" : "Stop"); stop.type = "button"; stop.disabled = task.stopping;
          stop.setAttribute("aria-label", `Stop: ${task.title}`);
          stop.addEventListener("click", async () => { stop.disabled = true; stop.textContent = "Stopping…"; try { await this._ws({ type: "console/tasks/stop", task_id: task.id }); } catch (e) { stop.disabled = false; stop.textContent = "Stop"; } });
          row.append(el("span", "dot"), el("span", "name", task.title), stop);
          return row;
        }));
        const young = tasks.filter((task) => !old.includes(task));
        if (young.length) this._later = setTimeout(draw, Math.max(50, TASK_MS - Math.max(...young.map((task) => task.ms)) - (performance.now() - at)));
      };
      draw();
    };
    try { const stop = await this._hass.connection.subscribeMessage(show, { type: "console/tasks" }); if (this._tasks) this._tasks = stop; else stop(); } catch (e) { this._tasks = null; }
  }

  _note(text) { const note = this.shadowRoot.querySelector(".note"); note.textContent = text; note.hidden = !text; }

  // Speaking into the box (console-call.js, Dictation): tap, say it, read it over, send it.
  async _dictate() {
    if (this._dictation) { this._dictation.stop(); return; }
    if (this._call) return;
    const Audio = window.AudioContext || window.webkitAudioContext, audio = new Audio();   // made in the tap itself
    audio.resume().catch(() => {});
    const button = this.shadowRoot.querySelector("button.dictate"), area = this._area;
    const show = (on) => { button.classList.toggle("on", on); button.setAttribute("aria-pressed", String(on)); button.title = on ? "Stop listening" : "Speak instead of typing"; area.placeholder = on ? "Listening…" : ASK; button.style.setProperty("--level", 0); };
    this._note(""); show(true);
    this._dictation = { stop: () => Promise.resolve() };   // held while the page fetches the code
    this._tune();   // one of them has the microphone at a time
    try {
      const { Dictation } = await import("./console-call.js");
      this._dictation = new Dictation({
        audio, language: this._hass.language, fetch: (path, options) => this._hass.fetchWithAuth(path, options),
        wrote: (text) => { area.value = `${area.value.trimEnd()} ${text}`.trimStart(); this._sized(); area.scrollTop = area.scrollHeight; },
        level: (level) => button.style.setProperty("--level", level),
        ended: (why) => { this._dictation = null; show(false); if (why) this._note(why); area.focus(); this._tune(); },
      });
      await this._dictation.start();
    } catch (error) { console.warn("console: couldn't listen", error); this._dictation = null; show(false); audio.close().catch(() => {}); this._note("I can't listen right now. You can still type."); this._tune(); }
  }

  _drawBanner(sensor) {
    const banner = this.shadowRoot.querySelector(".banner");
    if (!banner) return;
    const text = sensor && sensor.attributes.banner;
    banner.hidden = !text;
    if (!text) return;
    const kind = sensor.attributes.banner_kind || "warn";
    banner.className = `banner ${kind}`;
    banner.textContent = text + " ";
    const link = el("a", "", kind === "offline" ? "Details" : kind === "support" ? "Turn it off" : kind === "off" ? "Settings" : "Need more?");
    link.addEventListener("click", () => go("/console"));
    banner.appendChild(link);
  }

  _drawTop() {
    this._top.replaceChildren();
    if (this._more) { const earlier = el("span", "earlier", "Load earlier chats"); earlier.addEventListener("click", () => this._earlier()); this._top.appendChild(earlier); }
  }

  _drawHello() {
    if (!this._hello.isConnected) return;
    this._hello.replaceChildren();
    const welcome = this._welcome || {};
    const open = welcome.available && !welcome.done, theirs = open && welcome.by && !welcome.by.you;
    if (this._front && !(open && (!welcome.offered || theirs))) return;   // the greeting says enough
    const line = (text) => { const at = el("div", "msg", text); if (!this._front) at.style.cssText = "background: var(--secondary-background-color); color: var(--primary-text-color); margin-bottom: 10px;"; this._hello.appendChild(at); return at; };
    if (theirs) {
      // One person sets the house up at a time (knows.py). Someone else who looks after it can take it over.
      line(welcome.said || `${welcome.by.name} is setting this house up.`).setAttribute("role", "status");
    } else if (open && !welcome.offered) {
      line(this._front ? "I'm Console, your home's assistant. Shall I show you around? It takes a few minutes, and you can stop any time."
        : "Welcome. I'm Console, this home's agent. Want me to show you around? I'll learn your rooms and devices, add anything that's waiting, and set up one routine with you. It takes a few minutes and you can stop any time.");
    } else {
      this._hello.appendChild(el("div", "", "Ask for anything in your home: “turn off the kitchen lights”, “play jazz in the kitchen”, “add a dashboard for the kids' room”. Or tap a suggestion below."));
    }
    if (!open) return;
    const chips = el("div", "chips");
    chips.style.marginTop = "10px";
    const begin = async (take_over) => {
      let held;
      try { held = await this._ws({ type: "console/onboarding/hold", ...(take_over ? { take_over: true } : {}) }); } catch (e) { held = { ok: false }; }
      welcome.offered = true;
      if (held.ok) { welcome.by = { name: "", you: true }; welcome.said = ""; this._drawHello(); this._send(held.say || "Show me around."); return; }
      if (held.by) { welcome.by = held.by; welcome.said = held.why; }   // someone began it meanwhile
      this._drawHello();
    };
    const offers = theirs ? [["Take over", () => begin(true)]] : [[welcome.state === "started" ? "Pick up the welcome" : "Show me around", () => begin(false)]];
    if (!welcome.offered && !theirs) offers.push(["Not now", () => { welcome.offered = true; this._ws({ type: "console/onboarding/offered" }).catch(() => {}); this._drawHello(); }]);
    for (const [label, tapped] of offers) {
      const chip = el("button", "chip", label);
      chip.type = "button";
      chip.addEventListener("click", () => { for (const each of chips.children) each.disabled = true; tapped(); });
      chips.appendChild(chip);
    }
    this._hello.appendChild(chips);
  }

  // --- suggestions (always three, above the box) and quick actions (under it): suggestions.py --------

  async _loadSuggested() {
    try { this._suggested = await this._ws({ type: "console/suggestions", ...(this._front ? { today: true } : {}) }); } catch (e) { /* keep what's shown */ }
    this._drawToday();
    this._drawSuggested();
    this._drawQuick();
    this._seen();
  }

  // --- the main screen's cards and the day's tip (today.py) ---------------------------------------------

  _drawToday() {
    if (!this._front) return;
    const root = this.shadowRoot, { cards = [], tip = {} } = this._suggested || {}, key = JSON.stringify([cards, tip]);
    if (key === this._today) return;   // the same ones: nothing moves under a finger
    this._today = key;
    this._cards = cards.map((card) => {
      const button = el("button", "card"); button.type = "button"; button.dataset.id = card.id;
      button.innerHTML = icon({ light: "lightbulb", switch: "power-socket", fan: "fan", media_player: "speaker", scene: "palette" }[card.kind] || "toggle-switch");
      button.append(el("span", "n", card.name), el("span", "s"), el("span", "w", card.why));
      button.addEventListener("click", () => this._press(card));
      return { card, button };
    });
    const row = root.querySelector(".today"), note = root.querySelector(".tip");
    row.replaceChildren(...this._cards.map(({ button }) => button));
    row.hidden = !cards.length;
    note.hidden = !tip.text;
    note.replaceChildren(el("b", "", "Tip of the day. "), tip.text || "");
    if (tip.say) {
      const say = el("button", "", `“${tip.say}”`); say.type = "button"; say.title = "Put it in the box";
      say.addEventListener("click", () => { this._area.value = tip.say; this._sized(); this._area.focus(); });   // theirs to change and send
      note.appendChild(say);
    }
    this._states_of_cards();
  }

  // What each card says and looks like, from the house as it is this moment.
  _states_of_cards() {
    for (const { card, button } of this._cards || []) {
      const states = card.ids.map((id) => this._hass.states[id]), known = states.filter((st) => !unreachable(st)), on = known.filter((st) => st.state === "on").length;
      const scene = card.kind === "scene", media = card.kind === "media_player", lit = media ? known.some((st) => st.state === "playing") : !scene && on > 0;
      const said = scene ? "Scene" : !known.length ? "Can't reach" : media ? (lit ? known[0].attributes.media_title || "Playing" : "Paused") : lit ? (known.length > 1 && on < known.length ? `${on} of ${known.length} on` : "On") : "Off";
      button.querySelector(".s").textContent = said;
      button.classList.toggle("on", lit);
      button.disabled = !scene && !known.length;
      if (scene) button.removeAttribute("aria-pressed"); else button.setAttribute("aria-pressed", String(lit));
    }
  }

  async _press(card) {
    this._note("");
    try { await this._ws({ type: "console/today/press", card_id: card.id }); }
    catch (e) { this._note(`${card.name} didn't respond. ${(e && e.message) || ""}`.trim()); }
  }

  // With cards on the main screen, only a routine is suggested beside them: the cards are the lights and the rest.
  _offered() {
    const all = (this._suggested && this._suggested.suggested) || [];
    return this._front && this._cards && this._cards.length ? all.filter((item) => item.kind === "routine") : all;
  }

  _chip(item, quick) {
    // On the main screen a suggestion is only something to tap: one nobody taps puts itself away.
    const admin = !this._front && this._suggested && this._suggested.is_admin && item.kind !== "ask";
    const chip = el(admin ? "span" : "button", `chip${quick ? " quick" : ""}`);
    const go = admin ? el("button", "go") : chip;
    go.type = "button";
    go.textContent = `${item.kind === "ask" || this._front ? "" : "▶ "}${item.name}`;
    // A suggested routine is off until its second tap; after that it runs by itself (suggestions.py, AUTO_TAPS).
    const routine = item.kind !== "routine" ? "" : item.auto ? "Runs by itself now." : item.taps ? "Tap once more and it runs by itself." : "A routine Console suggests. Tap to run it once; the second tap lets it run by itself.";
    go.title = [item.why, routine || (quick ? "A quick action: you use this one often." : "")].filter(Boolean).join(" ");
    go.addEventListener("click", () => this._tap(item));
    if (admin) {
      const x = el("button", "x", "✕"); x.type = "button"; x.title = "Don't suggest this again"; x.setAttribute("aria-label", `Don't suggest ${item.name} again`);
      x.addEventListener("click", () => this._dismiss(item));
      chip.append(go, x);
    }
    return chip;
  }

  _drawSuggested() {
    const items = this._offered();
    this._suggestedRow.hidden = !items.length;
    this._suggestedRow.querySelector(".row").replaceChildren(...items.map((item) => this._chip(item, false)));
  }

  _drawQuick() {
    const items = (this._suggested && this._suggested.quick) || [];
    this._quickRow.hidden = !items.length;
    this._quickRow.querySelector(".row").replaceChildren(...items.map((item) => this._chip(item, true)));
  }

  // Tell the box which suggestions were on screen. One seen a few times and never tapped is discarded
  // there, and the next one takes its place. The box counts a sighting at most once every few hours.
  async _seen() {
    const ids = this._offered().map((item) => item.id);
    if (!ids.length || !this._onScreen || document.visibilityState !== "visible") return;
    const key = `${ids.join("|")}@${Math.floor(Date.now() / 3600000)}`;
    if (key === this._seenSent) return;
    this._seenSent = key;
    try { const got = await this._ws({ type: "console/suggestions/seen", ids }); if ((got.discarded || []).length) this._loadSuggested(); } catch (e) { /* an older Console on the box */ }
  }

  async _tap(item) {
    if (this._busy || !this._loaded) return;
    this._busy = true;
    const seq = this._seq, into = null;   // a tap under the feed is a new chat
    let done = null, failed = null;
    try { done = await this._ws({ type: "console/suggestions/tap", suggestion_id: item.id, thread_id: into ? into.id : null }); } catch (e) { failed = String(e.message || e); }
    this._busy = false;
    if (done && done.ask) { this._send(done.ask); this._loadSuggested(); return; }   // something to ask: sent like any message
    if (seq !== this._seq) return;
    const post = await this._postFor(into, `Run “${item.name}”`);
    this._append(post, this._turn("me", `Run “${item.name}”`, { post }));
    if (done) {
      this._name(post, done.thread_id);
      this._append(post, this._stored({ who: "console", text: done.reply, steps: [{ title: "Ran at home", detail: "A tap on a suggestion: no AI, no internet." }], meta: { route: "local" } }, post));
    } else this._append(post, this._turn("it", failed, { error: true, post }));
    this._drawActs(post);
    post.node.scrollIntoView({ block: "nearest" });
    this._loadSuggested();
  }

  async _dismiss(item) {
    try { await this._ws({ type: "console/suggestions/dismiss", suggestion_id: item.id }); } catch (e) { /* it's gone already */ }
    this._loadSuggested();
  }

  // --- the feed, and each chat a thread inside it ----------------------------------------------------

  // One chat in the feed, as a comment thread: the ask on top, then, indented under it, Console's answer,
  // the rest of the replies (closed until asked for) and the box to reply in.
  // The ask's holder is "ask", never "top": that name is the feed's own strip (Load earlier chats), which is
  // centred, and an ask that borrowed it sat in the middle with its replies to the left of it.
  _post(chat) {
    const node = el("div", "post"), top = el("div", "ask"), thread = el("div", "thread"), first = el("div", "first"), replies = el("div", "replies");
    const post = { id: chat.id || null, title: chat.title || "", count: 0, node, top, first, replies, open: false, from: null };
    replies.hidden = true;
    post.view = el("button", "view"); post.view.type = "button";
    post.view.addEventListener("click", () => { if (post.open) this._closeReplies(post); else this._openReplies(post); });
    post.box = el("form", "rbox"); post.box.hidden = true;
    const area = el("textarea"); area.rows = 1; area.placeholder = "Reply in this thread…"; area.setAttribute("aria-label", "Reply in this thread"); area.enterKeyHint = "send";
    const submit = () => { const text = area.value.trim(); if (text && this._free(post) && this._loaded) { area.value = ""; this._send(text, post); } };
    post.box.addEventListener("submit", (event) => { event.preventDefault(); submit(); });
    area.addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); } if (event.key === "Escape") this._setReply(null); });
    post.box.append(this._avatar("me"), area);
    thread.append(first, post.view, replies, post.box);
    node.append(top, thread);
    for (const message of chat.opening || []) this._append(post, this._stored(message, post));
    post.count = chat.count || post.count;
    if (post.id) this._posts.set(post.id, post);
    this._drawActs(post);
    return post;
  }

  _drawActs(post) {
    const more = Math.max(0, post.count - OPENING);
    post.view.hidden = !more;
    post.view.textContent = post.open ? "Hide replies" : `View ${more} more ${more === 1 ? "reply" : "replies"}`;
  }

  // A chat learns its id from the box when its first turn starts.
  _name(post, id) {
    if (!id || post.id === id) return;
    post.id = id;
    this._posts.set(id, post);
    if (post === this._current) this._keep();
  }

  // Put a comment into a chat on screen: the ask on top, the answer under it, then its replies.
  _append(post, turn) {
    if (post.count === 0) {
      post.top.appendChild(turn.node);
      const gone = el("button", "", "Delete"); gone.type = "button";
      gone.addEventListener("click", () => this._delete(post));
      turn.foot.appendChild(gone);
      if (this._front) {   // in the list of earlier chats, what was asked is what opens it
        const open = el("button", "open", turn.text); open.type = "button";
        open.addEventListener("click", () => this._setReply(post));
        turn.foot.prepend(open);
      }
    } else if (post.count < OPENING) post.first.appendChild(turn.node);
    else { post.replies.hidden = false; post.open = true; if (post.from === null) post.from = OPENING; post.replies.appendChild(turn.node); }
    post.count += 1;
  }

  // The chat a message goes into: the one being replied in (with its replies open), or a new one at the
  // bottom of the feed.
  async _postFor(into, title) {
    if (!this._front) this._hello.remove();
    if (into) { await this._openReplies(into); return into; }
    const post = this._post({ title: title.length > 60 ? `${title.slice(0, 59).trimEnd()}…` : title });
    this._log.appendChild(post.node);
    this._any = true;
    this._look("chat", post);
    this._bottom();
    return post;
  }

  // A chat's own history, opened in place: its newest replies, and a way to the earlier ones.
  async _openReplies(post) {
    if (post.open) return;
    post.open = true;
    post.replies.hidden = false;
    if (post.from === null && post.id && post.count > OPENING) await this._moreReplies(post);
    else if (post.from === null) post.from = OPENING;
    this._drawActs(post);
  }

  _closeReplies(post) {
    post.open = false;
    post.replies.hidden = true;
    this._drawActs(post);
  }

  async _moreReplies(post) {
    const seq = this._seq;
    let page = null;
    try { page = await this._ws({ type: "console/chat/history", thread_id: post.id, limit: REPLIES, ...(post.from !== null ? { before: post.from } : {}) }); } catch (e) { /* nothing more to show */ }
    if (seq !== this._seq) return;
    const earlier = post.replies.querySelector(".earlier");
    if (earlier) earlier.remove();
    if (!page) { if (post.from === null) post.from = OPENING; return; }
    const start = Math.max(page.from, OPENING);   // the opening is already in the feed
    const first = post.replies.firstChild;
    for (const message of page.messages.slice(start - page.from)) post.replies.insertBefore(this._stored(message, post).node, first);
    if (post.from === null) post.count = page.total;
    post.from = start;
    if (start > OPENING) {
      const link = el("button", "earlier", "Show earlier replies"); link.type = "button";
      link.addEventListener("click", () => this._moreReplies(post));
      post.replies.insertBefore(link, post.replies.firstChild);
    }
  }

  // Reply: open that thread's own box (one at a time). What's written there goes into that chat alone.
  _setReply(post) {
    if (this._front) { if (post) { this._look("chat", post); this._openReplies(post).then(() => this._bottom()); this._area.focus(); } return; }
    const was = this._reply;
    this._reply = post && post.id ? post : null;
    if (was && was !== this._reply) was.box.hidden = true;
    if (!this._reply) return;
    post.box.hidden = false;
    this._openReplies(post).then(() => { post.box.scrollIntoView({ block: "nearest" }); post.box.querySelector("textarea").focus(); });
  }

  async _delete(post) {
    if (!confirm(`Delete the chat “${post.title || "Chat"}” from this box? It can't be brought back.`)) return;
    if (post.id) { try { await this._ws({ type: "console/chat/thread/delete", thread_id: post.id }); } catch (e) { /* gone already */ } this._posts.delete(post.id); }
    if (this._reply === post) this._setReply(null);
    post.node.remove();
    this._any = Boolean(this._log.querySelector(".post"));
    if (!this._any) this._showHello();
    if (post === this._current || !this._any) this._look("start");
  }

  _showHello() {
    if (!this._hello.isConnected) this._top.after(this._hello);
    this._drawHello();   // on the main screen it's part of the greeting, and stays there
  }

  _clear() {
    this._seq += 1;
    for (const live of [...this._lives]) this._unwatch(live);
    this._busy = false;
    this._runs(null);
    this._log.querySelectorAll(".post").forEach((node) => node.remove());
    this._web.close();
    this._posts.clear();
    this._from = 0; this._more = false;
  }

  static _signature(feed) { return feed.chats.map((chat) => `${chat.id}:${chat.count}:${chat.working ? 1 : 0}`).join("|") + `/${feed.total}`; }

  // Draw the feed from the box: its newest chats, each closed on its opening, except the ones that were
  // open (and the one being replied in), which open again. A turn running in one of them is watched.
  async _loadFeed() {
    let feed = null;
    try { feed = await this._ws({ type: "console/chat/feed", limit: PAGE }); } catch (e) { /* nothing kept yet, or still offline */ }
    if (!feed) { if (!this._loaded) this._showHello(); return; }
    const open = [...this._posts.values()].filter((post) => post.open).map((post) => post.id);
    const replying = this._reply && this._reply.id;
    this._clear();
    this._reply = null;
    for (const chat of feed.chats) this._log.appendChild(this._post(chat).node);
    this._from = feed.from; this._more = feed.more; this._sig = ConsoleChatCard._signature(feed);
    if (feed.chats.length && !this._front) this._hello.remove(); else this._showHello();
    this._drawTop();
    this._any = feed.chats.length > 0;
    const current = this._current && this._posts.get(this._current.id);
    if (current && !open.includes(current.id)) open.push(current.id);
    this._look(current ? "chat" : this._view === "feed" ? "feed" : "start", current);
    const seq = this._seq;
    for (const id of open) if (this._posts.has(id)) await this._openReplies(this._posts.get(id));
    if (seq !== this._seq) return;
    if (replying && this._posts.get(replying)) this._setReply(this._posts.get(replying));
    const working = feed.chats.filter((chat) => chat.working).pop();
    if (working) { if (this._view === "start") this._look("chat", this._posts.get(working.id)); await this._watch(this._posts.get(working.id)); }
  }

  // The feed, read again from the box: after a reconnect, or when the page comes back into view. A turn
  // that finished meanwhile shows its reply; one still running is watched.
  async _resync(force) {
    if (this._busy && !force) return;
    let changed = force;
    if (!changed) {
      try { changed = ConsoleChatCard._signature(await this._ws({ type: "console/chat/feed", limit: PAGE })) !== this._sig; } catch (e) { return; }
    }
    if (changed) { const was = this._atBottom(); await this._loadFeed(); this._follow(was); }
    this._loadSuggested();
  }

  async _earlier() {
    if (!this._more || this._loading) return;
    this._loading = true;
    const seq = this._seq;
    try {
      const feed = await this._ws({ type: "console/chat/feed", before: this._from, limit: PAGE });
      if (seq === this._seq) {
        const first = this._log.querySelector(".post");
        const height = this._log.scrollHeight;
        for (const chat of feed.chats) if (!this._posts.has(chat.id)) this._log.insertBefore(this._post(chat).node, first);
        this._from = feed.from; this._more = feed.more;
        this._drawTop();
        this._log.scrollTop = this._log.scrollHeight - height;   // stay where the person was reading
      }
    } catch (e) { /* nothing earlier to show */ }
    this._loading = false;
  }

  // --- one message on screen ----------------------------------------------------------------------

  _avatar(who) {
    const name = who === "me" ? this._me() : "Console";
    const av = el("div", "av", name.slice(0, 1)); av.setAttribute("aria-hidden", "true");
    return av;
  }

  _me() { return (this._hass && this._hass.user && this._hass.user.name) || "You"; }

  // A question with buttons is only for the next thing said: after that, or a while later, its buttons go.
  _unsay(under) {
    for (const b of under.querySelectorAll(".say")) { const line = b.parentNode; b.remove(); if (!line.textContent.trim()) line.remove(); }
    if (under === this._log && this._web.state === "waiting") { this._web.left = true; this._web.set("giving"); }   // answered: Console goes on in it, or it's closed
  }

  // The browser waits for this person (browse.py): its bar opens by itself.
  async _browser(bubble, id) {
    this._web.left = false;
    if (!bubble.querySelector(".say") || !(await this._web.show(id, "waiting", true))) return;
    const says = bubble.querySelector(".says");
    if (!says) return;
    bubble.closest(".turn").scrollIntoView({ block: "start" });   // what is asked stays in view, and above all its buttons
    says.scrollIntoView({ block: "nearest" });
  }

  // A screen that came beside a reply (screens.py). The box builds it; the reply only names which. One is open at a
  // time: a new one closes the last, and when one closes, what was done is said in a line where it was. A reply read
  // back from the thread has a button that opens its screen again, as the house is now.
  _screen(turn, screen, open) {
    if (!screen || typeof screen.show !== "string" || !(this._hass.user && this._hass.user.is_admin)) return;
    const holder = el("div", "screen");
    turn.body.insertBefore(holder, turn.foot);
    const closed = (said, title) => {
      const again = el("button", "again", `Open ${title || screen.title || "it"} again`); again.type = "button";
      again.addEventListener("click", () => show(true));
      holder.replaceChildren(...(said ? [el("p", "did", said)] : []), again);
      return again;
    };
    const show = (focus) => {
      if (this._sheet) this._sheet.close();
      const sheet = document.createElement("console-sheet");
      sheet.hass = this._hass;
      sheet.addEventListener("console-sheet-closed", (event) => {
        const had = this.shadowRoot.activeElement === sheet;
        if (this._sheet === sheet) this._sheet = null;
        const again = closed(event.detail.said, event.detail.title);
        if (had) again.focus({ preventScroll: true });
      });
      holder.replaceChildren(sheet);
      this._sheet = sheet;
      sheet.open(screen);
      if (focus) requestAnimationFrame(() => { const head = sheet.shadowRoot.querySelector("h2"); if (head) head.focus({ preventScroll: true }); sheet.scrollIntoView({ block: "nearest" }); });
    };
    if (open) show(false); else closed("", "");
  }

  // One comment: avatar, then the name and the words in a bubble, and under it when, Reply and Copy.
  _turn(who, text, opts = {}) {
    const node = el("div", `turn ${who}`), body = el("div", "cb"), shell = el("div", "bubble");
    const bubble = el("div", `msg${opts.error ? " error" : ""}`);
    if (who === "me") bubble.textContent = text; else markdown(bubble, text);
    if (who === "it" && !(opts.at && Date.now() - Date.parse(opts.at) > 600000)) { says(bubble, opts.choices); if (opts.browser) this._browser(bubble, opts.browser); }   // the box forgets what it asked after ten minutes
    if (opts.at && Date.now() - new Date(opts.at).getTime() > SAY_MS) this._unsay(bubble);
    shell.append(el("span", "who", who === "me" ? this._me() : "Console"), bubble);
    const foot = el("div", "foot");
    foot.appendChild(el("span", "", opts.at ? ago(opts.at) : "just now"));
    const turn = { node, body, bubble, foot, text };
    if (opts.post) {
      const reply = el("button", "reply", "Reply"); reply.type = "button";
      reply.addEventListener("click", () => this._setReply(opts.post));
      foot.appendChild(reply);
    }
    if (who === "it") {
      const copy = el("button", "copy", "Copy"); copy.type = "button";
      copy.addEventListener("click", () => copyText(turn.text, copy));
      foot.appendChild(copy);
    }
    body.append(shell, foot);
    node.append(this._avatar(who), body);
    return turn;
  }

  // The work behind a reply: a line that opens into its steps. The same for a reply being written now
  // and for one read back from the thread.
  _work(turn) {
    const steps = el("details", "steps"), summary = el("summary"), list = el("div", "steplist");
    const dot = el("span", "dot"), label = el("span", "", "Working…");
    summary.append(dot, label); steps.append(summary, list);
    turn.body.appendChild(steps);
    const work = { steps, list, dot, label, count: 0, byKey: new Map(), thinking: null };
    work.add = (cls, title) => { const row = el("div", `step ${cls}`), t = el("div", "t", title), d = el("div", "d"); row.append(t, d); list.appendChild(row); work.count += 1; return { row, t, d }; };
    work.think = (text) => {
      if (!work.thinking) {
        const step = work.add("think", "Thinking"), more = el("button", "more", "Show all");
        step.full = ""; step.open = false; more.type = "button"; more.hidden = true;
        more.addEventListener("click", () => { step.open = !step.open; more.textContent = step.open ? "Show less" : "Show all"; step.d.textContent = step.open ? step.full : gist(step.full); });
        step.t.appendChild(more); step.more = more; work.thinking = step;
      }
      const thinking = work.thinking;
      thinking.full += text;
      if (!thinking.open) thinking.d.textContent = gist(thinking.full);
      thinking.more.hidden = gist(thinking.full) === thinking.full.replace(/\s+/g, " ").trim();
    };
    work.close = (meta, ms) => {
      dot.remove();
      const seconds = ms ? ` · ${(ms / 1000).toFixed(1)} s` : "";
      label.textContent = this._front ? (meta.route === "local" ? "Done at home, no internet" : `How I did it${meta.model ? ` · ${meta.model}${seconds}` : ""}`) : meta.route === "local" ? `Answered at home${seconds}` : `${work.count} step${work.count === 1 ? "" : "s"}${seconds}${meta.cost_usd ? ` · ${credits(meta.cost_usd)} credits` : ""}`;
      if (!work.count) steps.remove();
    };
    return work;
  }

  // What a step was asked and what came back, each easy to read (console-steps.js).
  _details(step) {
    step.d.replaceChildren(...[["", step.asked], ["→ ", step.gave]].filter(([, text]) => text).map(([mark, text]) => {
      const block = el("div"), what = el("span");
      draw(what, text);
      if (mark && what.textContent.includes("\n")) mark = "→\n";
      block.append(mark, what);
      return block;
    }));
  }

  // A message as the box keeps it. Console's replies come with their steps.
  _stored(message, post) {
    if (message.who === "you") return this._turn("me", message.text, { at: message.at, post });
    const turn = this._turn("it", message.text, { error: message.failed, at: message.at, post, choices: (message.meta || {}).choices, browser: (message.meta || {}).browser });
    first(turn, (message.meta || {}).first);
    this._screen(turn, (message.meta || {}).screen, false);
    const work = this._work(turn);
    for (const step of message.steps || []) {
      if (step.kind === "think") { work.thinking = null; work.think(step.detail || ""); continue; }
      work.thinking = null;
      const row = work.add(step.failed ? "failed" : "", step.title || "Step");
      this._details(Object.assign(row, { asked: step.detail, gave: step.result }));
    }
    const meta = message.meta || {};
    work.close(meta, meta.ms);
    return turn;
  }

  _atBottom() { return this._log.scrollHeight - this._log.scrollTop - this._log.clientHeight < 60; }
  _follow(was) { if (was) this._log.scrollTop = this._log.scrollHeight; }
  _bottom() { this._log.scrollTop = this._log.scrollHeight; }

  // --- a turn as it happens -----------------------------------------------------------------------

  // The reply being written: its work as it happens, then its words. Returns what to do with each event.
  _live(post, call) {   // `call`: a voice call waiting for this reply
    const seq = this._seq, live = { post, seq, stop: null };
    this._lives.add(live);
    if (call) call.halt = () => this._halt(live);
    this._busy = true;
    this._runs(post);
    const turn = this._turn("it", "", { post });
    turn.bubble.hidden = true; turn.foot.hidden = true;
    const work = this._work(turn);
    live.button = el("button", "one", "Stop this"); live.button.type = "button"; live.button.hidden = true;
    live.button.addEventListener("click", () => this._halt(live));
    turn.body.appendChild(live.button);
    const web = (event) => { live.web = event.id; this._web.left = false; this._web.show(event.id, event.state, event.state === "yours"); };   // the browser this request is using, and whose it is now
    this._append(post, turn);
    this._ones();
    turn.node.scrollIntoView({ block: "nearest" });
    const started = performance.now();
    let streamed = "", meta = {}, frame = 0, done = false;
    const paint = () => { frame = 0; const was = this._atBottom(); turn.bubble.hidden = !streamed; if (streamed) markdown(turn.bubble, streamed); this._follow(was); };
    const repaint = () => { if (!frame) frame = requestAnimationFrame(paint); };

    const finish = (event) => {
      if (done) return;
      done = true;
      if (call) call.done(event.reply || streamed || "Done.");
      if (frame) cancelAnimationFrame(frame);
      if (seq !== this._seq) return;   // the feed was drawn again meanwhile: this reply is in its chat
      const was = this._atBottom();
      turn.text = event.reply || streamed || "Done.";
      markdown(turn.bubble, turn.text); says(turn.bubble, meta.choices);
      this._screen(turn, meta.screen, true);
      if (meta.browser) this._browser(turn.bubble, meta.browser);
      else if (this._web.left || (live.web && this._web.id === live.web)) { this._web.left = false; this._web.finish(); }
      turn.bubble.hidden = false; turn.foot.hidden = false;
      if (event.error) turn.bubble.classList.add("error");
      this._name(post, event.thread_id);
      work.close(meta, event.ms || performance.now() - started);
      this._ended(live);
      this._sig = "";   // the feed on the box moved on: the next look reads it again
      this._drawActs(post);
      this._follow(was);
      this._loadSuggested();   // the house may look different now: what's worth suggesting too
    };

    const onEvent = (event) => {
      if (call && event.kind === "outcome") call.outcome(event.outcome);
      if (call && event.kind === "first") call.first(event.text);
      if (call && event.kind === "done") { if (event.error) call.outcome("failed"); call.done(event.reply || "Done."); }   // even if the feed was drawn again
      if (seq !== this._seq || done) return;
      const was = this._atBottom();
      if (event.kind === "thread") { live.turn = event.turn; this._name(post, event.thread_id); }
      else if (event.kind === "step") {
        let step = work.byKey.get(event.key);
        if (!step) { step = work.add("", event.title || "Step"); work.byKey.set(event.key, step); step.asked = event.detail; }
        if (event.result) step.gave = event.result;
        this._details(step);
        if (live.web && this._web.id === live.web) this._web.step(step, event);
        if (event.state === "failed") step.row.classList.add("failed");
        if (event.title) work.label.textContent = event.title + (event.state === "running" ? "…" : "");
        if (event.title && call) call.progress(event.title);
        work.thinking = null;
      } else if (event.kind === "thinking") { if (!work.thinking) work.label.textContent = "Thinking…"; work.think(event.text); }
      else if (event.kind === "said") { const said = work.add("", "Said"); said.d.textContent = event.text; streamed = ""; repaint(); work.thinking = null; }
      else if (event.kind === "first") { first(turn, event.text); }
      else if (event.kind === "text") { streamed += event.text; work.label.textContent = "Writing…"; repaint(); work.thinking = null; }
      else if (event.kind === "reset") { streamed = ""; repaint(); }
      else if (event.kind === "browser") { web(event); }
      else if (event.kind === "meta") { meta = event; }
      else if (event.kind === "done") { finish(event); }
      else if (event.kind === "stopping") { work.label.textContent = "Stopping…"; if (call) call.progress("Stopping"); }
      else if (event.kind === "gone") { done = true; turn.node.remove(); post.count -= 1; this._ended(live); this._resync(!this._busy); }   // it ended a moment ago: read the feed
      this._follow(was);
    };
    return Object.assign(live, { onEvent, finish });
  }

  // One message is one turn: `resubscribe: false` keeps Home Assistant from sending the command again
  // when the connection comes back. The "ready" listener reads the feed from the box instead.
  async _subscribe(live, message) {
    try {
      const stop = await this._hass.connection.subscribeMessage(live.onEvent, message, { resubscribe: false });
      if (this._lives.has(live)) live.stop = stop; else { try { stop(); } catch (e) { /* already closed */ } }
    } catch (error) {
      live.finish({ reply: error && error.code === "busy" ? String(error.message) : "I couldn't reach Console's agent in Home Assistant. Try again in a moment.", error: true });
    }
  }

  // What's typed in a thread's own box goes into that chat; what's typed under the feed starts a new chat.
  // While Console answers in a chat, what's sent there goes beside that.
  async _send(text, into, call) {
    if (!this._free(into) || !this._hass) return;
    const overlap = this._busy;
    this._busy = true;   // held from here: opening a chat's replies may take a moment
    const seq = this._seq;
    const post = await this._postFor(into || null, text);
    if (seq !== this._seq) { this._busy = this._lives.size > 0; return; }
    this._unsay(this._log);
    if (this._web.state === "done") this._web.close();   // what was seen last time has had its time
    this._append(post, this._turn("me", text, { post }));
    this._drawActs(post);
    await this._subscribe(this._live(post, call), { type: "console/chat", text, thread_id: post.id, ...(overlap ? { overlap } : {}), ...(call ? { spoken: true } : {}) });
    return post;
  }

  // --- listening from the start (console-call.js, an ambient Call) ---------------------------------------

  // The person's own setting, and every change to it, from whichever browser or app. If it can't be read, nothing listens:
  // they may have muted it.
  async _follow_listening() {
    if (!this._front || this._setting) return;
    const mine = this._setting = () => {};
    const follow = (key, told) => this._hass.connection.subscribeMessage(({ value }) => told(value), { type: "frontend/subscribe_user_data", key });
    try {
      const stop = await follow(LISTENS, (value) => { this._listens = value !== false; this._tune(); });
      const place = await follow(MIC_AT, (at) => { if (!this._dragging) this._place(at); }).catch(() => () => {});   // then it's where it always was
      const both = () => { stop(); place(); };
      if (this._setting === mine) this._setting = both; else both();
    } catch (e) { if (this._setting === mine) this._setting = null; }
  }

  // Where the button is: a share of the room there is, so it's in the same corner on a phone and a laptop, and never off the
  // screen. Nothing saved, or nothing that makes sense: where it starts out.
  _place(at) {
    const card = this.shadowRoot.querySelector("ha-card"), good = Boolean(at) && [at.x, at.y].every((n) => Number.isFinite(n));
    this._at = good ? { x: Math.min(1, Math.max(0, at.x)), y: Math.min(1, Math.max(0, at.y)) } : null;
    card.classList.toggle("moved", good);
    for (const side of ["x", "y"]) if (good) card.style.setProperty(`--${side}`, this._at[side].toFixed(4)); else card.style.removeProperty(`--${side}`);
  }

  // The button can be dragged anywhere on the screen, or moved with the arrow keys, and stays there from then on.
  _movable(button) {
    const room = () => { const card = this.shadowRoot.querySelector("ha-card").getBoundingClientRect(), b = button.getBoundingClientRect(); return { left: b.left - card.left - 12, top: b.top - card.top - 12, wide: Math.max(1, card.width - 24 - b.width), high: Math.max(1, card.height - 24 - b.height) }; };
    const move = (from, dx, dy) => this._place({ x: (from.left + dx) / from.wide, y: (from.top + dy) / from.high });
    const keep = () => { if (this._at) this._ws({ type: "frontend/set_user_data", key: MIC_AT, value: this._at }).catch(() => this._note("The microphone button moved only for now: I couldn't save that.")); };
    let from = null;
    button.addEventListener("pointerdown", (event) => { if (event.button) return; this._dragged = false; from = { ...room(), x: event.clientX, y: event.clientY }; button.setPointerCapture(event.pointerId); });
    button.addEventListener("pointermove", (event) => {
      if (!from) return;
      const dx = event.clientX - from.x, dy = event.clientY - from.y;
      if (!this._dragging && Math.hypot(dx, dy) < DRAG) return;
      this._dragging = true; button.classList.add("held"); move(from, dx, dy);
    });
    const drop = () => { from = null; button.classList.remove("held"); if (this._dragging) { this._dragging = false; this._dragged = true; keep(); } };
    button.addEventListener("pointerup", drop); button.addEventListener("pointercancel", drop);
    const ways = { ArrowLeft: [-24, 0], ArrowRight: [24, 0], ArrowUp: [0, -24], ArrowDown: [0, 24] };
    button.addEventListener("keydown", (event) => { this._dragged = false; if (ways[event.key]) { event.preventDefault(); move(room(), ...ways[event.key]); } });
    button.addEventListener("keyup", (event) => { if (ways[event.key]) keep(); });
  }

  _wanted() { return Boolean(this._front && this._listens && !this._refused && this.isConnected && document.visibilityState === "visible" && !this._dictation); }

  // Listen, or stop listening, whichever is wanted now. `tapped`: they're waiting for it, so what's wrong is said.
  async _tune(tapped) {
    if (!this._front) return;
    if (!this._wanted()) { if (this._ear) this._ear.listen(false); this._draw_ears(); return; }
    try {
      if (!this._audio) {   // made in the tap itself when there was one, or a phone won't let it play
        const audio = this._audio = new (window.AudioContext || window.webkitAudioContext)();
        audio.addEventListener("statechange", () => { this._draw_ears(); if (this._ear) this._ear.rest(); });
      }
      if (this._audio.state !== "running") this._audio.resume().catch(() => {});
      const { Call } = await import("./console-call.js");
      if (!this._wanted()) return;
      if (!this._ear) {
        this._ear = new Call({
          ambient: true, host: this.shadowRoot.querySelector("ha-card"), audio: this._audio, ask: this._asks(true), halt: () => this._halt(), language: this._hass.language,
          fetch: (path, options) => this._hass.fetchWithAuth(path, options), changed: () => { this._draw_ears(); this._sized(); }, trouble: (text) => this._note(text), ended: () => { this._ear = null; },
        });
      }
      await this._ear.listen(true);
      if (tapped) this._note("");
    } catch (error) {
      this._refused = Boolean(error.refused);   // the browser asked them, and they said no: it's asked again only when they tap
      if (tapped) this._note(error.message || "I can't listen right now. You can still type.");
    }
    this._draw_ears();
  }

  // The one button. Muted for good, or listening again; and when it should be listening and isn't, another try.
  async _mute() {
    const live = Boolean(this._ear && this._ear.live);
    if (this._listens && !live) { this._refused = false; this._tune(true); return; }
    this._listens = !live; this._refused = false;
    this._tune(true);
    try { await this._ws({ type: "frontend/set_user_data", key: LISTENS, value: this._listens }); }
    catch (e) { this._note("That's only for now: I couldn't save it. Check the connection and try again."); }
  }

  // Says what is so, never what was asked for: it looks like listening only when somebody would be heard.
  _draw_ears() {
    const root = this.shadowRoot, button = root.querySelector(".ears");
    if (!button) return;
    const live = Boolean(this._ear && this._ear.live), held = Boolean(!live && this._ear && this._ear.mic && this._ear.mic.stream), key = `${live}|${held}|${this._listens}`;
    if (key === this._ears) return;
    this._ears = key;
    root.querySelector("ha-card").classList.toggle("live", live);
    button.innerHTML = `${live ? MIC : MIC_OFF}${held ? "<span>Tap to start</span>" : ""}`;
    button.setAttribute("aria-label", live ? "Mute. Console is listening" : "Talk to Console"); button.title = live ? "Mute" : "Listen";
    root.querySelector(".hint").textContent = live ? "Listening. Just talk." : held ? "Tap anywhere, then just talk" : this._listens === false ? "Muted. Tap the microphone to talk" : "Tap the microphone to talk";
  }

  // Sends what was said, one thing after another, and brings back the reply. A call stays with the chat it began in;
  // listening beside the chat (`follow`) goes on with whichever is on the screen.
  _asks(follow) {
    let post = this._on();   // the chat on screen goes on aloud
    let line = Promise.resolve();   // one is sent after another, though they're answered side by side
    return (text, on) => {
      const send = async (call) => {
        if (follow) post = this._on();
        else if (post && post.id) post = this._posts.get(post.id) || null;   // the feed may have been drawn again, or the chat deleted
        for (let i = 0; !this._free(post) && i < 240; i++) await new Promise((go) => setTimeout(go, 50));   // a new chat learns its id with its first event
        post = (await this._send(text, post, call)) || null;
        if (!post) throw new Error("That didn't go through. Say it again.");
      };
      return new Promise((resolve, reject) => {
        const late = setTimeout(() => reject(new Error("That took too long. Look in the chat for the answer.")), 120000);
        const call = { progress: on.progress, outcome: on.outcome, first: on.first, set halt(stop) { on.halt = stop; }, done: (reply) => { clearTimeout(late); resolve(reply); } };
        line = line.then(() => send(call)).catch((error) => { clearTimeout(late); reject(error); });
      });
    };
  }

  // A voice call (console-call.js): what's said goes into one chat, like messages typed there.
  async _talk() {
    if (this._call || !this._loaded) return;
    if (this._dictation) this._dictation.stop();
    const Audio = window.AudioContext || window.webkitAudioContext;
    const audio = new Audio();   // made and woken in the tap itself, or a phone won't let it play
    audio.resume().catch(() => {});
    this._call = {};
    const ask = this._asks();
    try {
      const { Call } = await import("./console-call.js");
      this._call = new Call({
        host: this.shadowRoot.querySelector("ha-card"), audio, ask, halt: () => this._halt(), language: this._hass.language,
        fetch: (path, options) => this._hass.fetchWithAuth(path, options),
        learn: async () => {
          const { Lesson } = await import("./console-voice.js");
          new Lesson({ host: document.body, fetch: (path, options) => this._hass.fetchWithAuth(path, options), ended: () => {} });
        },
        ended: () => { this._call = null; if (this.isConnected) { this.shadowRoot.querySelector("button.call").focus(); this._bottom(); } },
      });
      await this._call.start();
    } catch (error) { console.warn("console: the call didn't start", error); this._call = null; audio.close().catch(() => {}); }
  }

  // A turn already running in a chat (the card reloaded, reconnected, or opened the feed on another screen).
  async _watch(post) {
    if (!post) return;
    const seq = this._seq;
    if (post.count > OPENING) await this._openReplies(post);
    if (seq !== this._seq) return;
    await this._subscribe(this._live(post), { type: "console/chat/watch", thread_id: post.id });
  }
}

// Home Assistant swaps in its own element registry while it starts. A card that registered before the
// swap is gone afterwards, and the dashboard shows "Configuration error" in its place. So: register,
// then look again a few times and register again if the card has been dropped.
const NAME = "console-chat-card";
function register() {
  if (customElements.get(NAME)) return;
  try { customElements.define(NAME, class extends ConsoleChatCard {}); } catch (e) { /* another copy got there first */ }
}
register();
for (const wait of [0, 300, 1000, 2500, 6000, 15000]) setTimeout(register, wait);
window.addEventListener("load", register);
document.addEventListener("visibilitychange", register);

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === NAME)) {
  window.customCards.push({
    type: "console-chat-card",
    name: "Console chat",
    description: "Talk to Console, this home's agent: one feed of your chats, each a thread you can reply in, with the work behind each reply, suggestions to tap, and quick actions.",
    preview: false,
  });
}
