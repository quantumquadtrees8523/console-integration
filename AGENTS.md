# Agent notes

**Read [`PRINCIPLES.md`](PRINCIPLES.md) first.** It is the quality bar for everything a household sees, hears or
waits for, in all four repos, and its last section is the checklist for every pull request.

Console's Home Assistant integration (domain `console`). It builds on Sunrise and never the other way
round: everything that talks to the internet lives here; Sunrise makes no internet calls.

Three open source projects make the home lab (owner, 2026-11-28). **Console** is the harness: everything
about the agent (models, turns, schedules, what it spends). **Sunrise** is the skillset: the skills and the
tools they use. **Makaan** is the operating system on top of Home Assistant. Put a change where it belongs:
a skill's method or a tool in Sunrise, when and on which model it runs here.

- One GitHub Issue, one branch, one PR. CI is the gate. A behavior is done only when a test proves it.
- `custom_components/console/wording.py` holds every sentence a household reads. Change words there.
- What a person says never leaves the box and is never in Console's store (`.storage/console`): a turn
  leaves a route and a label there, and `test_nothing_a_person_says_is_kept` holds that line. The chat
  card's history is a file of its own on the box (`.storage/console_chat`, `history.py`), per signed-in
  person, as one feed of chats, each chat a thread (owner, 2026-11-28: "a feed of chats and each chat has
  its own mini history ... only that thread's convo is added to context": the card shows the feed, a reply
  names its chat, and a turn's context is that chat alone), shown and deletable in Console settings and erased by the data wipe.
  Nothing may send it anywhere.
- **The chat, with talking built in, is Console's main screen** (owner, 2026-12-23: "the chat screen with the
  audio should be the main interface", "extremely basic"). The Home dashboard has two tabs: Console (the chat
  card with `front: true`, alone on a panel view) and House (Console's own cards, for looking and quick
  taps), with Devices, Routines and Notifications a tap behind House. A new feature starts as something you
  can say; it gets a screen only when looking beats asking. The chat card shows one thing at a time there:
  the greeting, one chat, or the list of earlier chats.
- Three ways in, one microphone (`www/console-call.js`): type, speak into the box (`Dictation`: the words are
  written at each pause, to read over and send) or talk and hear the answer (`Call`). It's open only from a tap
  until it stops, and what's heard is never kept as sound.
- Console can be changed by asking (`preferences.py`, the `settings` tool): how hard it thinks, quiet hours, its
  own features. Never the off switches, support mode, or whether the chat works at all. Admins only.
- "Connect X" (`connect.py`) ends in one button: Home Assistant's own setup page for X, in the chat and on the
  asker's own phones. Console never sees a password. It adds the button to the reply itself, because a small
  model can't be relied on to copy an address. The chat opens only `/config…` and `/console…` in place.
- What the agent is doing during a turn (`trail.py`) goes to the cards showing that chat, and its steps are
  kept with the reply in that person's thread (owner, 2026-11-28: "show each chat and agent's work within
  the thread of a chat"). Same file, same rules as the chat history: on the box only, never logged, never
  in Console's store.
- A chat turn runs on the box whoever is listening. The card never sends a message twice: it subscribes
  with `resubscribe: false`, and after a reconnect reads the thread and watches a running turn
  (`console/chat/watch`).
- The chat always offers three suggestions (`suggestions.py`), made at home with no AI unless a run added
  routines. Each brings several things together (a room, the house, a scene, a routine): one lamp is never a
  suggestion. Three taps on two days makes one a quick action; four sightings on two days with no tap
  discards it. Only lights, switches, fans, helpers and scenes exposed to Assist.
- What Console tells the phones without being asked is in `nudges.py`: a suggested routine waiting, a
  problem Sunrise's `watch` heard (with Try to fix and Show me how), quiet hours, and the setup checklist.
  Watching and telling never call a model; only a person's tap does.
- Each use of the cloud agent is an AI feature with its own switch and its cost in words (`features.py`,
  the AI features tab). A new one gets a row there. `cloud_state()` is what the relay is told: a feature
  switch never changes it.
- **Waiting is measured** (owner, 2026-12-23: "telemetry for all agent interactions"). `timings.py` keeps every turn, model
  call, tool, voice step and other agent's tool call on the box: numbers and fixed names, never words, devices or
  arguments. Agents read it with `console__timings` (`llm.py`). A new way to reach an agent records its time there.
- **A request takes only the tools and instructions it needs** (owner: "as needed on demand tool loading", `toolbox.py`).
  A new tool of Console's or Sunrise's goes in one of its groups, or it is read by the model on every call. Thinking is
  off unless the request needs it (`router.needs_thought`), and the soonest provider is asked for, within `MAX_PRICE`.
- Usage is shown to a household in credits (one cent each, `credits.py`), never dollars. A plan's price stays in dollars.
- The relay's requests to the box are in `relay_api.py`, and their contract is `protocol/tunnel.md` in
  `console-relay`. Change the contract there first.
- Release: bump `version` in `manifest.json` and `VERSION` in `const.py`, merge. The `release` workflow publishes `vX.Y.Z` by itself when main's version has no release yet (a pushed tag or Run workflow does the same).
