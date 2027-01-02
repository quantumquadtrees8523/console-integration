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
- What a person says never leaves the box, except to answer them and as a scrubbed trace (`harness.TRACES`), and is never in Console's store (`.storage/console`): a turn
  leaves a route and a label there, and `test_nothing_a_person_says_is_kept` holds that line. The chat
  card's history is a file of its own on the box (`.storage/console_chat`, `history.py`), per signed-in
  person, as one feed of chats, each chat a thread (owner, 2026-11-28: "a feed of chats and each chat has
  its own mini history ... only that thread's convo is added to context": the card shows the feed, a reply
  names its chat, and a turn's context is that chat alone), shown and deletable in Console settings and erased by the data wipe.
  Nothing may send that file anywhere.
- **The chat, with talking built in, is Console's main screen** (owner, 2026-12-23: "the chat screen with the
  audio should be the main interface", "extremely basic"). The Home dashboard has two tabs: Console (the chat
  card with `front: true`, alone on a panel view) and House (Console's own cards, for looking and quick
  taps), with Devices, Routines and Notifications a tap behind House. A new feature starts as something you
  can say; it gets a screen only when looking beats asking. The chat card shows one thing at a time there:
  the greeting, one chat, or the list of earlier chats. When something needs a screen, it appears in the chat,
  under the reply that brought it (owner, 2026-12-30; "A screen in the chat" below). The House cards never send
  anyone to Home Assistant's settings (owner, 2026-12-30): a device opens Console's own screen for it, Add opens
  the Add tab, and a routine is written or changed by asking Console (the chat opens with the first words in the
  box). The Devices card shows the main control someone chose on a device's screen, and the House screens leave
  out what was hidden there.
- Three ways in, one microphone (`www/console-call.js`): type, speak into the box (`Dictation`: the words are
  written at each pause, to read over and send) or talk and hear the answer (`Call`). What's heard is never kept as sound.
- **The main screen listens by default** (owner, 2027-01-01: "the audio should be default listening", "a small floating mute
  vs no mute button", "persist across sessions and apps", "the outsides of the screen to flash to indicate the audio in and
  audio out"). It's the same `Call` with `ambient`, beside the chat. Muted or not is the person's own, in Home Assistant's
  user data (`console_listens`; only `false` is muted), and every open screen follows it at once; when it can't be read,
  nothing listens. Muted, hidden or on another page, the microphone is closed, never only ignored. The button shows whether
  somebody would be heard, never what was asked for. `Edges` glows for every call, orange in and blue out, and is smoothed on
  purpose: don't make it blink. In silence it breathes (`idle`), only while somebody would be heard (`Call.live`), and goes
  in a puff when they wouldn't. The button is dragged, and where it is (`console_mic_at`) is theirs in the same way. Anywhere else the microphone is open only from a tap until it stops, and one thing has it at a
  time: whatever else opens it on that screen calls `_tune` first and after.
- **A call listens to the person whose account it is** (owner, 2026-12-24: "only i can get the agent to do something",
  "when there is cross talk the agent ignores people who are not me"; `voices.py`, `voiceprint.py`,
  `www/console-voice.js`). Once someone taught it their voice, every recording from their account goes through
  `Voices.whose` before anything else, and what isn't theirs never leaves the box. If that can't be checked, nothing is
  listened to. The numbers for a voice are in `.storage/console_voices` only: no API, log, tool, page or report has
  them, and no administrator can read, add or remove somebody else's. It's a filter and never a permission: don't let
  anything be allowed because a voice matched. New ways of taking sound go through `_whose` too. The numbers in
  `voices.py` were measured, not guessed: measure again before changing them.
- **A guest uses the house and keeps nothing** (owner, 2026-12-24: "guest only has read and use", "guests can unlock").
  The site says who is one (`guest: true`), `people.py` remembers it and tells Sunrise, whose tools hold them to it:
  what's exposed, locks too after a yes, and routines of their own that go with their login. The household's notes are
  never shown to them, so a new screen that shows notes asks `logins.is_guest` first.
- **An admin can clear access** (owner, 2026-12-24: "either clear the entire user or else clear individual devices").
  `devices.py` lists what is signed in and ends one device or a whole login; the site's People list asks for it. A new
  way in for someone (a token, a webhook, an app's own login) has to end there too, or clearing isn't clearing.
- **The native apps at home** (CON-97, `at_home.py`). With the site out of reach they open this house on its own network,
  through the hub. Each device's sign-in there is an ordinary one of Home Assistant's, so `devices.py` ends it. It is
  given to the device at home only: nothing that opens the house may go out through Console's site.
- **One profile page** (owner, 2026-12-25: "a singular profile page", "in console settings"; `www/console-profile.js`,
  `console/profile`). Whatever is a person's own (their role here, devices, voice, chats, sign-ins, password, how it looks
  to them) goes there and in no other tab, and only ever about the person signed in. Browsers signed in through Console's
  site are ended by the site, never here alone: the site would let them straight back in. The site's own sign-in is shown
  and can't be ended there, or the house loses its site.
- **House rules hold on every way Console switches things** (`kept.py`). Sunrise keeps them, and its tools hold them;
  anything here that switches something without Sunrise's tools asks `kept.holds` first, or it's a way round them.
- Console can be changed by asking (`preferences.py`, the `settings` tool): how hard it thinks, quiet hours, its
  own features. Never the off switches, support mode, or whether the chat works at all. Admins only.
- **The operator's switch stands above the household's** (owner, 2027-01-01; `state.operator_says`, console-home
  `protocol/operator-access.md`). Off, `data.switch("cloud")` and `data.switch("ai")` are false whatever the household chose;
  `data.chosen(key)` is what they chose, never overwritten. So anything that uses the agent or the cloud asks `switch`, and
  what has to go on in a house that is off (updates, recovery) asks `chosen`.
- **Adding things** (`installer.py`, `catalog.py`, `setup_api.py`, `connect.py`, `www/console-add.js`): the Add
  tab shows what Home Assistant can connect to, by brand; one tap, or "connect X" in the chat, and Console runs
  Home Assistant's own setup itself. It hands over only for what a person alone can do (a sign-in on the maker's page, a
  key the house doesn't hold yet, a button on the thing, an address it couldn't find), and says which. A field the house's
  keys already hold the answer to is filled by the box (owner, 2026-12-30; `Installer.fill`, `connect`'s `fill`): the agent
  writes `vault:<id>`, never a value; a secret goes only into a field that asks for one (`vault.takes`: one the
  integration itself types as dots, or one whose name says so in a whole part, like `api_key`, and never one whose value
  gets shown, like `zip_code`, `key_id` or `public_key`: a setup names itself after such a field, and names are shown and
  told to models; when unsure it is no, and the person is asked); and the vault remembers which
  setup got it (`used_by`), so a new key can follow. Rules do most of it; the
  house's quick model only picks among a page's own plain options, and never sees a field that is, or might be, a
  password, key, code or account. What a person types goes to Home Assistant's own setup and nowhere else.
  A setup can be taken out again from the same sheet. Admins only, over HTTP because some makers send the
  person back to the address they came from.
  Owner, 2026-12-30: the questions are drawn by one sheet (`www/console-sheet.js`), for the Add tab and for the
  chat. `connect` in Console's own chat puts the question under its reply as a screen (`_came_of`), with no link
  and nothing sent to a phone; anywhere else it still gives the link. The same machinery changes what's already
  here (`Installer.change`: an integration's options, signing in again, a new address); there every page is the
  person's, with what's there now filled in, and no model has a say. It draws times, dates, durations, colours,
  lists, sections and the house's own rooms, devices and things by name. A page with a required part that truly
  can't be drawn (`setup_cant_draw`) stops in plain words with one button to Home Assistant's own window: that
  button, and Advanced in Console settings, are the only ways from Console's screens to Home Assistant's.
- **A screen in the chat** (owner, 2026-12-30; `screens.py`, `www/console-sheet.js`): the tool `screen` lets the
  agent put one in front of the person: a `device` (found by room and name: its name, room, parts, main control,
  More settings, Remove with a yes), an integration's `options`, a `secret` (one box for a key or password), or an
  `app`'s settings (an adapter's `{match, say}` list over select, switch, number and text entities). Console
  builds every screen on the box when the card opens it; what travels beside the reply (`Turn.screen`, as
  `choices` do) only names it, and the tool's result tells the model that it's shown and nothing else. A model
  never writes a field and never reads one: what's typed goes to Home Assistant's setup, to the registry through
  Sunrise's `registry_edit` (so it's in its list of changes and can be undone), or to the house's keys. Only in
  Console's own chat, only for administrators, one open at a time, and when it closes the card says in a line
  what was done. Two of its joins are made in `__init__.py`: `screens.connect_vault` (given `vault.put_from_screen`)
  and `screens.connect_apps` (given `adapters.app_screen`). The third is
  `screens._by_hand`, which does enable, disable, hide and show until Sunrise's `registry_edit` has those ops.
- **Console's own look** (owner, 2026-12-30: "they should be ours"; `www/console-shell.js`, loaded on every page):
  Home Assistant's sidebar is hidden through its own always-hide setting, the sidebar lists Console's pages
  only through each person's own sidebar setting, and the tab says Console. Nothing reaches into Home
  Assistant's pages. Console settings, General, ends with Console's name and under it, smaller,
  `wording.CREDIT`; for administrators, Advanced there is the one link to Home Assistant's own settings
  (`tests/test_look.py` holds both). Household text says Console or "your house" wherever it meant the thing they
  use; Home Assistant is named where that's the truth (the credit, its phone app, its own sign-in and restore).
- **One person sets the house up at a time** (owner, 2026-12-30; `knows.onboarding`, `knows.hold_onboarding`):
  `.storage/console` keeps who (`onboarding: {by, name, stage, at}`). The welcome is offered to administrators
  only; another one sees "<name> is setting this house up" with Take over, which carries on from the stage
  Sunrise's note has. A hold never ends by itself. Who holds it is never in what the relay is told.
- **How an app fits Console is data, not code** (owner, 2026-12-30: fitting an app in as it comes is "like trying to
  jam a puzzle piece into a slot that only kind of fits"; `adapters.py`, `app.py`, Console 0.42.0). An **adapter** is
  one small record per integration, never code (format 1; `tests/adapter.schema.json` is a copy of the contract): what
  its setup asks and where each answer comes from, what a person does with their hands and when (`setup.hands`,
  Console 0.43.0: some things listen only once the form was sent, so the press comes after **Start**), which of its entities are a device's main controls and which are
  noise, what it can do beyond what any device of its kind does (the tool `app`), which settings deserve a screen, and
  the proof that it still fits this house. Three tiers. **Vetted** ones ship in this repository
  (`custom_components/console/adapters/`: Music Assistant and Lutron Caséta). **Adapted** ones are written once at
  Console's site for every house that has the integration and fetched when cloud access is on
  (`.storage/console_adapters`: at most 64, each at most 32 KiB), proved on the box before they are used and again at
  start, after an update, and when the integration is set up or reloaded. An adapted one is data from outside: it can
  word a setup's questions and give plain defaults, and only a vetted one is followed to the house's keys
  (`how: vault`; `adapters.answers`, `vault.reference_for`). **Raw** is an integration with neither: it is
  handled as any device of its kind. An adapter only changes what Console shows and offers. It never rewrites Home
  Assistant's own records, and one that stops proving is switched off, which puts back what was there. Its settings
  screens are drawn by `screens.py` (`adapters.app_screen`), and a device's own screen lists its parts in the adapter's
  order with the noise left out. A new per-integration fix-up is an adapter first, and code only when data can't say it.
- **A request always ends** (`_enough` in `conversation.py`): one that goes in circles, takes too long or costs too
  much gets a last model call with no tools, to say what's done and what isn't. A tool that never comes back ends it
  too. Nobody waits on a spinner, and one request can't use up the month.
- **A thing is found by its room and name, never by its entity id.** People move rooms and rename them, and the ids keep
  the old words: on a real house three of five "off"s reached the wrong bedroom (2026-12-23). `devices_block` lists room and
  name first and marks an id that names another room.
- **Plain commands are read on the box** (`plain.py`), before Home Assistant's own agent and with no model: "dim the
  hallway", "kitchen and hallway lights off", "make it 20 percent", "is the back door locked?". It is strict: a word it
  doesn't understand means it doesn't take the sentence, because that word may be "don't" or "at 10". Add a phrasing to
  `SHAPES` with a test for what it takes, and one for what it must leave. Changes go through Sunrise's `act`, so they
  are read back and can be undone. Once something was tried, the answer is given there: never pass it on, or it may
  be done twice.
- **Doors ask first, everywhere** (`guarded` in `plain.py`, `moves_guarded` in `conversation.py`): Home Assistant's own
  agent would open a garage door the moment it's told to, so those sentences never reach it.
- **The house test** (`house_test/`) is about a hundred real requests judged by what changed. Run it (free, with
  `--model none`) after changing how requests are understood. A run with real models costs money: ask the owner first.
  `--braintrust` writes its traces to Braintrust (`traces.py`): the pretend house's only, never a real one's.
- **"I have some speakers"** (`guide.py`): somebody who wants to add something and doesn't know what it's called is
  helped with no model: what already showed up on the network first, then one short question (the name on the
  front), then on into the setup in the same chat. Only sentences that are about nothing else are taken. What can
  be tapped under a reply (`choices`) is made by Console and sent beside the words; nothing in a reply's own words
  can become a button.
- **Music needs nothing set up** (owner, 2026-12-30: "i should have it pre-installed on the box and all i need to do
  is connect my spotify account to it. one step. dead simple"; `music_setup.py`, `music_spotify.py`, `music_app.py`).
  A shipped box comes with a Music Assistant server beside Home Assistant, and Console links it by itself when it starts,
  when a person is added and when music is asked for: its first account for the house's owner, its Home Assistant
  login, Home Assistant's own entry at the box's own address, and the Music page with no restart. Nobody is ever
  asked for an address, a port or a token, and no name, password or token is logged. A Music Assistant that already
  has an account is left alone (a first account can be made only once) and keeps the one-time button on its page.
  Linking hands whatever answers at the box's own address a long-lived Home Assistant token for the owner, so it
  happens by itself only on a box that was shipped with its music, and only the box's starting `configuration.yaml`
  says that: `console:` with `music: shipped` under it (`music_setup.says_shipped`; a security review, 2026-12-31).
  Never widen that: no setting, screen or tool may turn it on, and "something answered on that port" is never a
  reason. Without the mark (a bare `console:` too) nothing is asked of that address, nothing is linked and no token
  is made: adding Music Assistant is a person's own act, with the one-time button. A shipped box also remembers the
  first server it saw and sends nothing to a different one (`changed`).
  Music Assistant takes a first account only in its first 15 minutes, and a house can be claimed later than that. The
  mark also loads Console before it is set up (`async_setup`): only that account is made then, as the house's own,
  and the rest follows the claim. If that window was missed, Console waits for the next start (`state` is `closed`),
  or for whatever starts Music Assistant again to ask for another look at `/api/console/music/setup`.
  Until it is linked, Home Assistant finds the box's own server on the network. It is never offered, on any screen or in
  the chat (`music_setup.finds_own`; owner, 2026-12-31: "we shouldn't need to set up music assistant here"), and a tap on
  an old list links it or says to try again: never Home Assistant's own pages for it, which end at Music Assistant's
  sign-in page. That page's "Sign in with Home Assistant" opens 127.0.0.1:8123, the one address Music Assistant has for
  Home Assistant and right only on the box, so don't send anyone there. A sign-in a browser kept from before a box was set
  up again is checked and replaced when the Music page opens (`held`), for the same reason.
  The Music page is reached from the House screen (`music_app.home_button`, admins only, because the sidebar is
  hidden) and left with its own back button; music somebody took out again stays out until they add it.
  "Connect Spotify" is one of the installer's setups, walked by `music_spotify.Connect`, so in the chat it is a
  screen under the reply like any other, and "Take it out again" takes the account out of Music Assistant. Say
  honestly what is left to the person, never "one step": they sign in at home, say yes to Spotify's player, give its key
  (`music_spotify.player_key` is where the agent's browser and the vault take that over) and choose "Music Assistant
  Pairing" in their Spotify app. A page nobody read is never guessed at: the setup stops and its button opens the
  Music page. Words about music name no server, address, port, provider or container
  (`test_nothing_a_household_reads_about_music_is_technical`). All of it was read from Music Assistant 2.11.3's
  source (`music_setup.READ_FROM`) and run against a stand-in (`tests/music_server.py`), never a real
  Spotify account. The pages Home Assistant's own music_assistant setup shows change between its versions: 2026.12.4, which
  boxes ship with, asks for the address on a page 2026.10.4, which the tests run on, didn't have, and no box linked its
  music until 0.43.1. So when the Home Assistant on the boxes moves, read its `music_assistant/config_flow.py` too. When
  Music Assistant's version moves, read `controllers/webserver/controller.py` (`/setup`, `/info`),
  `providers/hass/setup_flow.py` and `providers/spotify/setup_flow.py` again, and change the stand-in with the code.
- **Everything can be stopped** (`stop.py`; owner, 2026-12-23: "all chats should be cancelable"): the Stop button,
  "stop" typed or said, and Escape. The model's answer is cut off, no new tool starts, and a tool already running
  gets a moment to answer. It stops everything running in that chat; when
  several run, each also has its own Stop (`turn`). What an agent does outside a chat (a run, a fix from a notification, a
  speaker's or Assist's request, a setup) is listed by `tasks.py` with a Stop in the chat card: anything new that uses
  a model has one of the two. The reply then says what was already done. New waiting goes through `stop.race`.
- **How it turned out is heard before the words** (owner, 2026-12-24: "success, failure, and input required get their own
  different types of response"). `Trail.outcome` says `done`, `failed` or `asks` the moment it's known, and a call plays that
  sound (`www/sounds`, made by `scripts/make_sounds.py`). Done needs no more from a model: the call says "Done" from a sound
  it already has, and the screen says what changed. For the other two the model finds the words while the sound plays: a
  question goes through `console_ask`, whose name is known before its words. A longer request ends at "Done" only when the
  model marked its `act` as `finishes`: anything unsaid means another model call, so no half of a request is dropped.
- **When an answer is going to take a while, Console says so first** (owner, 2026-12-24: "a small acknowledgement to the
  user ala 'good question let me figure that out'"). `Trail.first` says a few words of Console's own (`wording.FIRST_WORDS`,
  picked by what was asked in `router.first_words`) once there has been nothing to read for `FIRST_S`, when the request
  needs thinking about, or `FIRST_LATE_S` otherwise; at once on a call, where they're spoken. No model is asked: that would
  be one more thing to wait for. They come once at most, and never after the answer has begun, how it went is known, or
  Stop. They're kept beside the reply (`meta.first`), not in it, and no model reads them. They say nothing about how it
  will go, and a kind that is no laughing matter (`urgent`) comes before "good question". English only so far.
- **A chat can have several requests at once** (`overlap.py`, up to `MOST`): a new one never waits for the words of the last,
  it gets what they are written from. Home Assistant keeps only the last log to finish, so each chat's requests are put
  together there. What belongs to one running request is keyed by its context id, never by its chat. What a request
  read from outside the house (a search's quote, a website's words) is never among what another is handed
  (`overlap.without_outside`): the request that read it lost the house's tools, and the one beside it still has them.
- **An administrator can pick the model and how much it thinks**, at the top of the chat (`preferences.PICKS`; owner,
  2026-12-24), for their own chats and calls; the last pick stays. Open models only. A picked model never hands up for a
  request being hard, only when it can't be reached. Everybody else, and everything outside the chat, uses the house's own.
- **One yes, then it's done** (`extras.py`): what Home Assistant doesn't come with, Console can fetch from its
  Marketplace and set up, for its own agent and for any other (`console__connect` in `llm.py`). Nobody is sent to
  another page to do it. Four things hold: only add-ons many people use and somebody still looks after are offered,
  and none that lets people or programs in; the person is told what it can do in `wording.py`'s words, never a
  model's; the yes is read from the person's own next message (or their tap), never decided by a model, and is for
  that one add-on only; what its makers wrote is shown to the person and never given to a model. Claude passes its
  person's yes on, and it counts only for something Claude was told about first. A new way to fetch something goes
  through here.
- **Using a website for someone** (owner, 2026-12-24; `browse.py`, `cdp.py`, `page.js`): a web browser rented by the
  minute from Browser Use through Console's site (console-home `protocol/browser.md`), driven from this box. The agent
  that uses it is a second one with no tool but the browser and nothing of the house; the house's agent never reads a
  page, and reads this one's answer later only as a quote (`browse.quoted`). `page.js` decides what is never read
  (passwords, codes, cards, and any text that looks like a key) and what kind of button each one is; `preferences.ALONE` has the kinds that go without a yes at
  the house's level (owner, 2026-12-29: low risk, high risk, full auto; only a person's tap raises it). "always" (money,
  a brand-new account, agreeing to terms, locks, garage doors, gates, alarms, heat) is in no level, and what isn't recognized is "unsure".
  **It gathers what it needs by itself** (owner, 2026-12-30: "the agent should autonomously get the puzzle pieces it needs
  to make something work"): it no longer hands every sign-in over. It signs in with a login the house keeps for that
  website (`fill`: the box puts the password in, only where the page's own address is the entry's website or part of it, and
  only into a field that asks for a password or a key. `vault.part_of`: a part only where one owner holds every name on
  the way, going by the Public Suffix List kept beside it as `shared_sites.txt`, so what is kept for `duckdns.org` or
  `github.io` is never for the strangers under it; a name the list doesn't know, and an entry `keep` took from a page, is
  for that exact website. A secret shorter than six characters is never typed into a website: `Vault.redact` takes a
  kept secret out of what a model reads of a page only from that length up, so a filled one is always one it hides), and sending that form needs no yes. In an account the house already
  has it may make a key or a token ("low"), and `keep` copies what the page shows straight into the vault: the model gets a
  number for hidden text, never the text. The house's agent then goes on with what Console says was kept, and with nothing
  the website or its agent said. Codes sent to a phone or an email, cards and files stay the person's to type (`ONCE`), as
  does a password the house doesn't keep. Add to "free" only
  what can't send, book, buy or change anything. A yes is read by `extras.said` from the person's own words, for one
  button on one unchanged page. The browser's address is control of it: memory only, never in a log, an event, the
  chat or the store. The person watches it in the chat's side bar (`console-browser.js`), which opens by itself (owner,
  2027-01-01: "the panels are not showing... both functional and pretty"), shows pictures the box takes (`Browsers.picture`,
  over `/api/console/browser/<id>/picture`, none while it's theirs) and stays with the last one when the job is over. Its class
  names begin with `w-`, because the chat card's rules apply inside it: try a change to either in `tests/web.py`'s
  `/chat-card`, where both are. They can stop it there, and take it over (owner, 2026-12-24: "i should also be able to
  take over from the agent"; `Browsers.drive`): while it's theirs no page is read and no model is asked, and the card
  holds back their clicks until the box says it's theirs. Administrators, in Console's own chat, ten minutes. `tests/test_browse.py` runs a real Chromium
  against pages served from the test (`tests/web.py`); it never rents one.
- **Which one first** (owner, 2026-12-31: "we should choose to use exa as a first pass for any kind of research tasks etc...
  then the browser to actually try and do things agentically. The android emulator should mostly be used for smarthome
  apps"): the `search` tool for anything to look up; `browse` to get something done; `phone` for a smart-home maker's app,
  once the house's own tools can't. It's in the agent's instructions and in what the model reads of `search` and
  `hand_off` (to=browser, to=app; `eight.py`). A request that has searched can't then use a browser (it has read strangers' words): it
  answers and offers, and the person's yes starts the browser.
- **Using a maker's app for someone** (owner, 2026-12-31; `phone.py`, the `phone` tool; the phone itself is housekeeper's
  `phone/`): an Android phone of the house's own, driven through a small service that reads its screen as text. `Phones`
  is a `Browsers`: the loop, the waiting, take over, Stop and the yes are browse.py's, once, and the rules above hold. It
  exists only in a house that was handed a `phone` (`{address, token, expires_at}`, `state.HANDED`; console-home
  `protocol/phone.md`, from relay 0.37.0, for a house the operator gave one): passwords travel that way, so `phone.safe`
  takes only HTTPS or the house's own network. What's its own:
  **It's shown in the chat** ("this android use should be shown in chat"): the same side bar and the same `browser` event,
  with pictures and touches over `/api/console/phone/<id>/...`, never the websocket, and never the phone's address or token.
  **A password typed to sign in is kept** ("when a user signs in the passwords should be saved to the box's password
  manager"): the phone says which kind of field each typed text went in, never the text; the box holds it in memory
  (`InUse.typed`) and `_keep` puts it in the vault once the person gives the phone back and the app no longer asks. Not
  kept, and said so: one the app still asks for, one typed in pieces with Delete, one about Wi-Fi, and one typed in a
  web browser, whose app can't say whose it was. The card has a tick for it, on by default. Such an entry carries `app`, the
  app's id, and goes back into that app only (`Vault.for_app`); it is for no website, so `browse` never gets it.
  The agent's `needs_yes` code comes from the phone and is used only in `_press_agreed`, after the person's own yes.
  If a website and an app both wait in a chat, a yes goes to the one that asked last (`conversation._waiting`).
  Its use is counted here, and in a report only as a tool without a name (`metrics.COUNTED_AS`) until the relay's lists have it.
  `tests/test_phone.py` uses a stand-in for the service (`tests/house_phone.py`): keep it as strict as the real one.
- **The house's keys** (owner, 2026-12-30; `vault.py`, the `vault` tool, `www/console-keys.js`, console-home
  `protocol/vault.md`). Console can keep keys, passwords and notes for the house and use them; before this it could not
  see or handle one at all. **A model never sees a secret**: it sees `{id, label, kind, site, username}` and writes
  `vault:<id>` where a value goes, and the box substitutes it (a setup's field, a website's password field, a
  reauthentication). Nothing that calls `Vault.secret` may hand its answer to a model, a log, an event or the store.
  Sealed in `.storage/console_vault` (AES-256-GCM); the key is `.console/vault.key` in Home Assistant's folder, mode 600,
  outside `.storage`, so a copy of `.storage` alone opens nothing. A recovery phrase, shown once and kept nowhere, wraps the
  key; the sealed copy goes to Console's site with the handover's `vault` token when it changed, and a box with nothing
  brings it back with the phrase. An erase the site didn't hear is owed (`owed`, one word in the file): `settle` sends it
  again before it looks for a copy or sends one, so what a household erased never comes back after a restart. Caps: 200 entries, 4 KiB a secret, 2 KiB a note, 256 KiB sealed. Administrators only, for
  the tool and for the Keys tab. What carries a secret between the Keys tab and the box goes over `/api/console/vault`,
  never the websocket, which Home Assistant logs when its debugging is on. Forgetting one takes the person's own yes
  (`extras.said`). So does putting one entry's secret in another's place (the tool's `roll` with `from`), and that is
  refused before anyone is asked unless the new one is an entry Console itself made, kept or asked for and both are for
  the same website (`Vault.roll_refused`): an agent talked into it could otherwise carry any kept password to an entry
  for a website of its choosing and sign in there with it. A changed secret is pushed to what uses it through Home Assistant's reauthentication or reconfiguration,
  and what couldn't be updated is said. How a person is asked for a secret is one line, `vault.ASK_WITH`: in
  Console's own chat the `secret` screen under the reply (what's typed there goes to `vault.put_from_screen`, which
  `__init__.py` gives `screens.connect_vault`), and a button to the Keys tab anywhere a screen can't be shown.
  A setup whose adapter says a field is a key from a website (`how: vault`, `adapters.vault_reference`) gets the one key
  kept for that website (`vault.reference_for`), and only when the adapter is one Console ships. An adapted one came
  from the site and is data from outside: it may word the question, but it is never followed to the keys, or it could
  name any website and have what the house keeps for it put into a setup, and sent to a host, of its choosing. No model
  is in it, the field has to take a secret (`vault.takes`), and with none kept or more than one the person is asked.
- **Searching the web** (owner, 2026-12-30; `search.py`, the `search` tool, console-home `protocol/search.md`): asked of
  Console's site with the handover's `search` token; the site asks Exa. What comes back is a quote from outside, never an
  instruction, and **once a request has read one it is offered only `search` and Console's own two tools**, a call to
  anything else is dropped, and the stronger model can't be handed to (`Turn.outside`). Its reply is kept as a website's
  words, the links under it are Console's own, and what was found is taken out of the chat's memory when the request ends
  (`put_away`), and is never handed to a request that joins the chat while this one is still running (`overlap.py`). A page is read only if a search in the same chat found it. For members and administrators, not guests, and
  for Console's own agent only: another agent's loop doesn't take the tools away. `browse` stays for doing something on a
  website for someone; looking something up is `search`'s.
- **The person is not technical and never needs to be** (owner, 2026-12-30). Console does a step itself whenever it can,
  and never tells anyone to look something up, open a settings page, find an address or copy a key. The prompt says so, and
  so does `about`.
- **No AI without the cloud, unless it's the house's own key** (owner, 2027-01-01: "we'll say no ai when the cloud is not
  present", "you need to pay for cloud access or else use your own key to use openrouter without a subscription";
  `inference.py`). A paid plan (`data.plan_has_ai`) runs on the key the relay hands over, and only while the site answers.
  The Free plan has no AI, or the house's own OpenRouter key: in the vault, used from this box only, never sent to the
  relay, counted apart (`own_usd`) and never toward an allowance. Whatever asks a model gets its key from `inference.key`,
  or asks `inference.present` first; `data.key()` alone doesn't say whether it may be used now.
- **The box is small** (`PRINCIPLES.md`): whatever this keeps has a cap in records or bytes, what never stops arriving
  goes in a circle (`deque(maxlen=…)` in memory, as `box.py` and `timings.py` do; `ring.py` in Sunrise on disk), and
  it's written seldom.
- **This box** (`box.py`, `www/console-box.js`): memory, disk, processor and temperature, for administrators to
  look at and never to change. Read when someone looks; the last day's readings stay in memory, never on the
  disk and never sent anywhere. The chat can answer the same through `about`.
- **People who were invited just use the house** (owner, 2026-12-23: "the user should not be asked to download
  anything"). Nothing in the house asks anyone to connect Claude, get an app or finish a setup, and a screen
  someone can't use isn't shown to them (`dashboard.py`: Add is for admins).
- **Google is the only sign-in** (owner, 2026-12-24: "i dont want two layers of login", "if i already have a home
  assistant account then it should be merged"). Someone who already had a user here proves it's theirs once, with
  Home Assistant's own login, and Google opens that same user from then on (`people.py`, `LinkView`). Never match by
  name, and never delete, or change the rights of, a user Console didn't make.
- **Open models only** (owner, 2026-12-23: "we also should not be using claude. we should be building entirely around
  open models"). That goes for the voice too: Whisper hears, Kokoro speaks, and a language it can't speak is left to
  the phone's own voice. No household text sends anyone to another company's assistant; a test checks it.
- The two model families are DeepSeek and GLM (`const.py`, `FAMILIES`; the `settings` tool changes which is
  used). When one is out of reach before anything was done, the other's quick model takes the turn.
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
- The main screen's cards and its tip of the day are in `today.py` (owner, 2027-01-01). A new input for which cards
  show is one more function in `SIGNALS`, never a rule in the card's JavaScript. A tap goes through `press`, which asks
  the house rules. A tip goes in `wording.TIPS`, says something Console can really do, and names what it `needs`.
- The house's own history is `house_history.py` (owner, 2027-01-02): who switched what and when, in a file of a fixed size.
  Learn from it freely on the box. Never send it, or a row of it, to the site, a model, a log or a trace, and never show one person
  what another did. Add a state at the end of `STATES`, never in between: the file holds its place in that list.
- What Console tells the phones without being asked is in `nudges.py`: a suggested routine waiting, a
  problem Sunrise's `watch` heard (with Try to fix and Show me how), and quiet hours.
  Watching and telling never call a model; only a person's tap does.
- The desktop app (`apps/desktop` in `console-home`) gets the same notices from `desktop.py`, over its own connection. It is
  never registered as a phone: Home Assistant stops an automation at a step that notifies one it can't reach, and a
  computer sleeps. What also goes to Home Assistant's own notifications isn't sent there twice (`belled`).
- Each use of the cloud agent is an AI feature with its own switch and its cost in words (`features.py`,
  the AI features tab). A new one gets a row there. `cloud_state()` is what the relay is told: a feature
  switch never changes it.
- **Waiting is measured** (owner, 2026-12-23: "telemetry for all agent interactions"). `timings.py` keeps every turn, model
  call, tool, voice step and other agent's tool call on the box: numbers and fixed names, never words, devices or
  arguments. Agents read it with `console__timings` (`llm.py`). A new way to reach an agent records its time there.
- **Eight tools, and seven guides** (owner, 2027-01: "a few, generalized tools that are read when necessary"; `eight.py`).
  The model is shown look, act, change, guide, notes, search, hand_off and ask, the same eight in every request, and each
  call becomes one call of a tool underneath (Sunrise's or Console's own), which keeps its name, its checks, its guards
  and its tests. So nothing new is shown to the model: what Console or Sunrise can newly do is a row in `eight.OPS` (or in
  `general.py`, which is Sunrise's file word for word: change both), and what it takes is read from the tool itself when
  it's asked for or got wrong. A row whose tool this house or this person doesn't have is left out. What a device or an
  app can do is never written down here: `look at=app` and `look at=device` read it from the house. Thinking is
  off unless the request needs it (`router.needs_thought`), and the soonest provider is asked for, within `MAX_PRICE`.
- **The agent's loop can run in the cloud** (owner, 2026-12-30; `harness.py`, console-home `protocol/harness.md`). When the
  handover says `harness: "cloud"`, a request opens one socket to Console's relay, and asking the model and deciding what
  to ask it next happens there. Everything else stays on the box and is the same code either way: what a request is made
  from, every tool behind its guards, the chat's memory, Stop, and how a request ends. `harness.Cloud.complete` stands
  where `openrouter.complete` stands in the loop in `conversation.py`, so a guard, a count or an ending put in that loop
  holds for both: don't make a second loop, and don't ask a model from that loop except through it. The box's own loop
  is the default, and the fallback while Console's site is there: a socket that can't be opened, or closes before a word or a
  call, then changes nothing anyone sees. With the site out of reach there is no AI (`inference.py`). After that, a drop ends the request with what was done. The household's switches are held here, not at
  the relay: with cloud access, AI or the cloud agent off, no socket is opened. What a person says then passes through
  the relay's memory, which keeps and logs none of it, and a house set this way is told so wherever it is told what
  leaves the box (`wording.HARNESS_PASSES`). Nothing of a turn is logged here either.
- **How requests go is shared, scrubbed** (owner, 2027-01-01: "default on. we will do a privacy audit later";
  `harness.TRACES`, console-home `protocol/harness.md` "Traces"). It is the one way words a person said leave for Console's
  makers without a tap, and only in a house set to the cloud. The relay scrubs them first, only what a person asked for
  is traced, and the household is told and can turn it off. One that did stays off. Don't make another way out.
- Usage is shown to a household in credits (one cent each, `credits.py`), never dollars. A plan's price stays in dollars.
- Usage is counted in one place, `metrics.py`, and everything reports through it: every request
  (`ConsoleData.count_turn`), every tool any agent calls, Console's own or Claude and Claude Code through the
  connector (`guard.CountedTool`, in front of every LLM API), taps and opened screens. Its `REGISTRY` is the
  single list of what can be counted. A new AI feature, tool, skill, agent, surface or screen is not done
  until it has an entry there and a plain name in `wording.METRIC_NAMES`; tests fail without (and one reads
  Sunrise's tools and skills from a checkout: `SUNRISE_REPO`, or `../sunrise`). Don't count anywhere else.
- Usage details keep to an allow-list, and that is the privacy rule: only ids from `REGISTRY` and the other
  fixed tuples in `metrics.py` are stored or sent, an unknown name lands on a catch-all (`unregistered`), a
  count is a number, a day is a UTC date. Never add a field that could hold words, a name, an entity, a room,
  a person or a time of day, and never derive a count from what was said: from the tool's name and its
  result only. The story is built from `wording.STORY` and the names alone, and `metrics.scrub` refuses any
  other word. Two counts are about people: how many asked (`people`), and what each used that day
  (`by_person`; owner, 2027-01-01: "numbered, no names"). `metrics.person` and `metrics._number` keep a salted mark
  for each account and the number it was given on the box; only the numbers are sent, a number is never given to a
  second person, and whose it is never leaves the box. The household is shown the exact bytes that are sent (`metrics.body`, one function for both),
  has `switch.console_usage_details`, and the data wipe erases the counts.
- The lists and the story's words are a contract: console-home `protocol/metrics.md`, with a copy of its
  schema at `tests/metrics.schema.json`. Add to the relay's lists and release it first, then register here
  and copy the schema: a box that sends an id the relay doesn't know has its whole report refused.
- The relay's requests to the box are in `relay_api.py`, and their contract is `protocol/tunnel.md` in
  `console-home`. Change the contract there first.
- The pages' files are served from `/console_static/<what's in the folder>/` (`_served_from` in `__init__.py`): a new version has new addresses, so a phone never mixes a file it kept with a new one, and may keep every file for good. Between those files, import with a plain `./name.js`: no `?v=`.
- Release: bump `version` in `manifest.json` and `VERSION` in `const.py`, merge. The `release` workflow publishes `vX.Y.Z` by itself when main's version has no release yet (a pushed tag or Run workflow does the same).
