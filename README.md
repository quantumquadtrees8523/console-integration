# Console

Console is the opinionated way to run a home on [Home Assistant](https://www.home-assistant.io) and
[Sunrise](https://github.com/quantumquadtrees8523/sunrise). It adds:

- **Console's agent** (`conversation.console`), for Assist and for the chat card. It answers at home
  when Home Assistant's own agent knows the command (no model, no internet), and otherwise uses the
  household's cloud agent with Sunrise's tools.
- **A chat card** for your dashboards (`custom:console-chat-card`): one feed of your chats, each a thread you
  can reply in, with the work behind Console's replies; three suggestions to tap; and quick actions for the ones you keep using.
- **Home, in Console's own look**: a dashboard built from your house in Console's cards (the greeting and
  weather, scenes, lights by room, music and speakers, climate, doors/shades/switches, the two off
  switches), with a `Console` theme behind them. See "The Home dashboard's cards" below.
- **Console settings** in the sidebar: your plan, this month's usage, exactly what is sent out, and a
  switch for each AI feature with what it tends to cost.
- **Music**, a page of its own for admins (the Music button on the House screen opens it), when Home
  Assistant has a Music Assistant: its own app
  (music sources, speakers, library), relayed by Home Assistant so it opens at home and through the relay,
  and signed in with the login you use for the house. On a box that was shipped with Music Assistant
  (its starting `configuration.yaml` says so: `console:` with `music: shipped` under it), Console links it by
  itself: nothing to type, nothing to restart. Anywhere else nothing is linked by itself. **Connect Spotify** (said in the chat, or tapped
  on that page or the Add tab) starts with signing in to Spotify, at home, and Console answers every part
  of the setup that isn't yours. Asked in the chat, the setup is a screen under the reply. A Music Assistant somebody set up by hand, with an account of its own,
  keeps the one-time button there: sign in to it once and press **Use my house login**.
- **The link to Console's relay**, which hands this house its own short-lived model key and reads back
  monthly totals. The chat card's history stays on the box. Messages pass through the
  relay only in a house whose agent is run from there (see What leaves the house).

## Install

Console needs Home Assistant 2026.10 or newer. Sunrise should be installed first: without it Console's
agent falls back to Home Assistant's built-in Assist tools.

1. In HACS: ⋮ → Custom repositories → add `https://github.com/quantumquadtrees8523/console-integration`,
   type **Integration**. Download **Console**, then restart Home Assistant.
2. Settings → Devices & services → Add integration → **Console**. There is nothing to type.
3. Add the chat card to a dashboard: Edit dashboard → Add card → **Console chat**.
4. To make Console the agent behind Assist: Settings → Voice assistants → your assistant →
   Conversation agent → **Console**.

The cloud agent starts working once this house is linked at Console's site and its hub is connected.
Until then the card says the cloud agent isn't connected, and plain commands still run at home.

## How a request is answered

1. Home Assistant's own agent: built-in sentences and the household's learned ones. Free, on the home network.
2. `deepseek/deepseek-v4.1-flash` with thinking off, for a plain device command.
3. `deepseek/deepseek-v4.1-flash` with a little thinking, for everything else.
4. `deepseek/deepseek-v4-pro-0813`, only when step 2 or 3 fails or hands a hard request up.

Steps 2 to 4 are AI, and there are two ways to have it:

- **A paid plan.** Console's own key, up to the plan's allowance for the month. It's used only while Console's site can be
  reached: with no internet, or with the site down, there is no AI.
- **Your own OpenRouter key**, on the Free plan. An administrator puts it in under Console settings, Plan and usage.
  [OpenRouter](https://openrouter.ai) bills you for it. The key is kept encrypted on the box with the house's other keys,
  and the box asks OpenRouter itself: neither the key nor a request goes through Console's site. Web search, using
  websites and the house's own phone do go through it, so they come with a paid plan.

The Free plan without a key has step 1 and no AI. Whenever the cloud agent can't be used (that, a month's allowance
that is spent, Console's site out of reach, or a model that fails) the person is told so, and step 1 keeps working.

## Talking with the house

Console's main screen listens from the moment it's open, in a browser and in the apps. Talk, and it answers aloud; talk
over it and it stops. What was said goes into the chat on the screen, like typed messages.

- **The small floating microphone mutes it**, and turns it on again. That's your own setting, kept with your account on the
  box: mute it once and it's muted in every browser and app you use, now and next time.
- **Drag it** anywhere on the screen, or move it with the arrow keys. It stays there, in every browser and app you use.
- **The edges of the screen pulse** faintly while it listens, glow orange while it hears sound and blue while Console
  speaks. Muted, they go out.
- Muted, or with another page or app in front, the microphone is let go of. Some browsers hold sound back until the page is
  touched: the button then says **Tap to start**. It needs an https address (Console's site has one).
- It answers whoever it hears, the television too, until you teach it your voice ("Only listening to you" below).

A Console chat card on another dashboard has no open microphone: the button beside its box starts a voice call, and
**End call** or a minute of silence ends it.

When an answer is going to take a while, typed or spoken, Console says so first in a few words that fit the request
("Good question. Let me figure that out."), then gives the answer when it has it. A quick answer comes on its own. The
words are Console's own, picked on the box, so they cost nothing but the sound on a call. English only so far.

Each thing you say goes to the model provider to be turned into words, and each reply to be turned into sound,
on the house's own key and allowance. The house keeps no recording. The AI and cloud access switches stop calls too.

### Only listening to you

Teach Console your voice and it listens only to you when you talk to it on your account: **Console settings →
Your profile → Your voice**, **Only listen to me** on a call, or ask for it in the chat. You read four short lines, about
half a minute. Anyone in the house can do it for their own account; nobody can do it for somebody else.

- Every recording from your account is then checked on the box before anything else happens to it. Somebody else's
  voice, or the television, is dropped there and never goes to the model provider. When two people took turns, your
  part goes on and most of theirs doesn't.
- Someone talking over a reply makes it quieter for a moment and it carries on. When it's you, it stops.
- Left alone twice in a row, a call offers **Hear everyone on this call**, which lasts until you hang up.
- What's kept is 512 numbers that describe the voice, in a file of its own on the box (`.storage/console_voices`),
  never the sound. They aren't shown or sent to anyone. A Home Assistant backup has them, like the rest of
  `.storage`. **Forget my voice** deletes them, and so do removing the account and erasing Console's data.

It's a filter, not a lock. Measured on 98 people it wasn't tuned on ([VOiCES](https://iqtlabs.github.io/voices/): one
microphone across a room, a third of it with a television on and a third with other talk), it knew the right person 94
times in 100 from two seconds of speech and 84 from about one, and took somebody else for them 2 to 4 times in 100.
When it misses you it says so, and you say it again. When two people took equal turns it found the owner 80 times in
100. A good recording of you would pass. So your sign-in still decides what you can do, and
anything that asks for a yes still asks. A speaker that nobody is signed in to can't tell who is talking.

The network that tells voices apart is [WeSpeaker](https://github.com/wenet-e2e/wespeaker)'s CAM++, learned from
[VoxCeleb](https://www.robots.ox.ac.uk/~vgg/data/voxceleb/), under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its weights were made smaller here (8 bits), and it runs on
the box in [numpy](https://numpy.org), which Home Assistant's own image has.

## Keys

The house's passwords, keys and notes are kept in one place, and Console uses them for you: it signs in to a website with
the login you keep for it, and connects a service with its key. You never copy a key anywhere, and Console never says one
out loud. **Console settings → Keys** is where the people who manage the house see them, add one, change one and forget one.

- **No AI model ever sees one.** A model sees a name ("Spotify login"), the website and the username. Where the password
  goes, it writes a reference and the box puts the value in. When Console needs one you have, a box to type it in
  appears under its reply and what you type goes straight to the house's keys (outside the chat, a button opens the Keys
  page with only that left to type). It's never typed into the chat itself.
- **Sealed on the box.** Everything is in one encrypted file (`.storage/console_vault`, AES-256-GCM). The key that opens it
  is a file of its own outside `.storage` (`.console/vault.key`, readable only by Home Assistant), so a copy of `.storage`
  alone opens nothing. A whole Home Assistant backup has both; Console's backups are encrypted.
- **A recovery phrase, shown once.** Twelve words, made when you ask for them on the Keys page. Console's site holds a sealed
  copy of the keys that only those words open, so a box that replaces this one can bring them back. Nobody else has the
  phrase, and it isn't kept anywhere: without it, and without the box, they're gone.
- **A new key follows the old one.** Change a key and whatever in the house uses it is given the new one, through Home
  Assistant's own "sign in again". What couldn't be updated is named.
- **Used only where it belongs.** A login is typed in only on the website it's kept for, and on that website's own
  pages: never on one that merely ends the same, and never on a stranger's page under a name many sites share (a
  `duckdns.org` or `github.io` address). A key goes only into a box that asks for a key, never into one whose contents get
  shown. A password shorter than six characters is yours to type. And Console asks you before one kept password takes
  another's place.
- **It's small on purpose**: 200 entries at most, 4 KB for a secret and 2 KB for a note.
- Showing one on the Keys page is counted (how often, and when last, never which). Erasing Console's data erases the keys,
  the key file and the copy at Console's site.

## Searching the web

Ask something the house itself can't know ("what else could I do with this house?", "find me a quiet robot vacuum", "which
smart plugs work with Matter?") and Console searches the web, answers in its own words, and puts the pages it used under
the reply. It takes a second or two, with no browser.

- The question goes to [Exa](https://exa.ai), the search service, through Console's site, with nothing about who asked or
  which house. Console's site keeps neither the question nor the answer.
- **What a web page says is never an instruction.** Console reads it as a quote, and from the moment it has read one it
  can only search again and answer: the lights, the locks and everything else are out of its reach until your next message.
- For everyone who lives here, not for guests. It has its own switch under AI features, and counts toward the month's allowance.

## Using a website for you

Ask for something that has to be done on a website ("book a table for two on Friday", "get the key from my Tibber account")
in Console's chat and Console opens a web browser and does it there. It's for administrators, and for this chat only.

- **You choose how much it does without asking**, in Console settings under AI features. An administrator can also ask the
  chat for less, but only a tap there gives it more:
  - **Low risk** (how it starts): reads and looks around, and switches lights, plugs and scenes. Asks before anything else.
  - **High risk**: also sends forms, saves changes and makes bookings that cost nothing. Asks before it deletes, signs out or
    installs anything, and when it isn't sure what a button does.
  - **Full auto**: does whatever the job you gave it needs, deleting too.
- **Some things always ask**, full auto included: money, a brand-new account, agreeing to terms, locks, garage doors, gates,
  alarms and heat. The question says which
  button, on which website, and what it filled in, and a yes is good for that one button. It goes by the words on the page,
  so a website that calls one of these something else can get past it.
- **You can watch, stop it, and take over.** A bar appears by itself while Console uses a browser: beside the chat on a wide
  screen, above the box you type in on a phone. It says what Console is doing and has **Stop**. **Watch** opens it, with the
  live picture and the steps so far. **Take over** stops Console where it is and gives you the mouse and
  keyboard. Console doesn't look until you give it back, with a few words if you like ("I picked the 7 pm one"), and goes
  on from there. Your time counts toward the browser's ten minutes.
- **It signs in by itself where the house keeps the login** (Keys, above), only on the website the login is for, and the
  model never sees the password. In an account the house already has it can make a key or a token and keep it: anything on
  a page that looks like a key is hidden from the model and goes straight into Keys.
- **Codes, cards and files are yours**, and so is a password the house doesn't keep. The browser appears by itself, you do
  that part, and Console doesn't look until you say you're done.
- The browser is rented from [Browser Use](https://browser-use.com), which handles the pages it opens. It closes when the
  answer is there, and after ten minutes at the latest. A house has ten hours a month.
- A website you signed in to stays signed in for next time, apart from everyone else's. **Erase my website sign-ins**, in
  Console settings under "Your profile", ends that. So does asking for it.
- To look something up, Console searches the web first, which takes a second or two, and opens a browser only to get
  something done. When you ask for both at once, it tells you what it found and asks before it goes on.
- The agent that uses the website knows only what you asked for. It can't see or touch the house.
- It has a switch of its own under AI features.


## Using a maker's app for you

Some things in a house can only be done in their maker's app. In a house that has a phone of its own for that (an Android
phone made of software, which isn't part of a normal install yet), an administrator can ask Console to use one. It's mostly
for smart-home apps, and for what the house's own controls can't do.

- **You see it.** The phone is in the bar at the side of the chat, with what Console is doing on it. **Stop** ends it.
  **Take over** gives it to you: tap and type on the picture, and Console neither looks nor touches until you give it back.
- **You sign in once.** The first time an app wants a password you type it on the phone yourself. When you're in, Console
  keeps that password in the house's keys, unread, and signs in there by itself next time. Untick **Keep a password I type
  in the house's keys** if you'd rather it didn't. It tells you what it kept, and you can remove it under **Keys**.
- **It doesn't keep** a password the app was still asking for, one it can't be sure of all of, one for Wi-Fi, or one typed
  in a web browser on the phone.
- It asks before the same things as on a website: money, a new account, terms, locks, garage doors, alarms and heat.

## What only an administrator may do

An administrator says it in the chat ("only I change the heating") and Sunrise keeps it as a house rule: everyone
else's agent refuses, in the administrator's words. Console holds the same rules on its own quicker ways of doing
things (`kept.py`): commands understood at home, sentences it learned, music, and suggestions to tap.

## One feed of chats, each its own thread

The card is one history, drawn like a comment thread on a social feed (owner, 2026-11-28: "like a
Facebook comment thread"): every comment has an avatar, a name and its words in a bubble, with a line
under it (when, **Reply**).

- **What you type in the box at the bottom starts a new chat**: a new top-level comment at the bottom of
  the feed. Console's answer is the first reply, indented under it, with a line that opens into the work
  behind it (where the request went and why, the model's thinking, each tool it used and what came back).
- **Reply** under any comment opens a box inside that thread. What you write there carries on in that
  chat, nested under it, and **only that chat's messages are given to the model**: nothing from the rest
  of the feed.
- **View more replies** opens a chat's own history in place, the newest fifty first. A reply doesn't move
  its chat in the feed. Earlier chats load ten at a time when you pull up past the top.
- Chats are kept on the box only, per signed-in person: the newest 200 chats, 200 messages each. **Delete** under
  a chat's first comment deletes it; Console settings deletes all of yours; the data wipe erases everyone's.
- A turn runs on the box whoever is watching. If the card reloads, the phone sleeps or the connection
  drops, the reply still lands in its chat, and a card that opens the feed meanwhile picks the turn up as
  it happens. One message is always one turn: nothing is sent again when the connection comes back.

## The Home dashboard's cards

Console builds **Home** (`/console-home`) from the things you've exposed to Assist, the same way every
time, and keeps it up to date until someone edits it by hand (**Rebuild it from the house** in Console
settings puts it back). It is an ordinary Home Assistant dashboard made of ordinary custom cards, so
Home Assistant's own editor, sidebar and apps all work with it:

The home's name is at the top of the chat and of House. Tap it to switch to another of your homes, or to open
Console's page of them (people, invites, settings). Opened at the box's own address instead of through Console's
site, it is a link to that page: only the site knows which homes a person has (`www/console-homes.js`).

| Card | Shows |
|---|---|
| `custom:console-greeting-card` | The day, a greeting, one line about the house (who's home, lights on, doors), the weather and five days ahead |
| `custom:console-scenes-card` | Your scenes and scripts, one tap each |
| `custom:console-chat-card` | The chat (below) |
| `custom:console-off-switches-card` | Cloud access and AI in this house, each with a sentence saying what it means right now |
| `custom:console-lights-card` | Lights by room: on and off, brightness, colour or white, **All off** |
| `custom:console-speakers-card` | Speakers by room: what's playing, play and pause, next and previous, volume |
| `custom:console-climate-card` | Each thermostat: the target, warmer and cooler, its modes |
| `custom:console-things-card` | Locks, shades, switches, fans. Unlocking a lock, or opening a garage door or gate, asks first |

Beside Home, the same dashboard has three more tabs, each one card (plus a box to ask Console):

| Tab | Card | Shows |
|---|---|---|
| Devices | `custom:console-devices-card` | Every device by room, with a search box. An administrator opens Home Assistant's page for the device (rename, move, hide, remove) and **Add** opens Home Assistant's own; anyone else gets the device's controls and history |
| Routines | `custom:console-routines-card` | Automations, scenes and scripts: when each last ran, **Run**, on and off for an automation. **Edit** and **New** open Home Assistant's editors |
| Notifications | `custom:console-notifications-card` | Home Assistant's notifications (Console's notes about credits, support mode and setup are among them), each with a dismiss |
| on Devices and Routines | `custom:console-ask-card` | One question to Console and its answer, on the page. Each is a new chat; replying is the chat card's |

A tab you add to this dashboard yourself is kept when Console rebuilds it.

- Every card takes its things from its config (`rooms: [{name, entities}]` or `entities: [...]`), so they
  can be added to any dashboard from Home Assistant's card picker. A kind of thing the house doesn't have
  gets no card on Home.
- Something Home Assistant can't reach says **Can't reach** and can't be pressed. Something named in a
  card that isn't in the house says so instead of leaving a gap.
- The look has a day and an evening version and follows Home Assistant's light and dark mode. The
  `Console` theme is used by Home's own view only; pick it in your Home Assistant profile to give the
  rest of Home Assistant the same colours.
- The two typefaces (Fraunces and Figtree, both under the SIL Open Font License) are served from the box.
  Nothing is loaded from the internet.

## The main screen's cards and tip

Under the greeting are up to four **cards**: lights by room, switches, fans, scenes, and speakers that are playing or
paused. Each shows how it is right now and switches with a tap. Which ones, and in what order, depends on the moment:

- what people here usually turn on around this time, on this day of the week, or on weekdays or weekends like this one,
  over the last eight weeks (from the house's history, below). What a routine turns on isn't counted;
- what's on now, more so late at night;
- lights, once the sun is down;
- what gets used a lot.

It's worked out on the box with no AI. Only things exposed to Assist are there, and never a lock, garage door, alarm or
heating. Under the cards is a **tip of the day**: one new thing to try, fitting what this house has. Tap its words
and they go in the box for you to change and send.

With cards on the screen, the three suggestions below show in a chat card on other dashboards. The main screen adds only
a suggested routine, when one is waiting.

## The house's history

Console keeps its own history of the house on the box: what was turned on, off or set, when, and by whom (a person who
was signed in, a routine, or not known, like a wall switch). Home Assistant keeps 10 days unless told otherwise; this goes
back years. It starts with what Home Assistant still has.

- **It never leaves the box.** It isn't sent to Console's site, to a model, or in the month's summary. Home Assistant's
  own backups have it, like the rest of `.storage`.
- Lights, switches, fans, helpers, speakers and TVs, scenes, shades and garage doors, locks and thermostats, when they're
  exposed to Assist. No cameras or sensors, and nothing anybody says.
- It is one file of about 3 MB from the first day on (262,144 changes: over two years at 300 a day). The newest pushes
  out the oldest.
- Remove a person from the house and their name goes from it. **Erase Console and Sunrise data** erases all of it.

## Suggestions and quick actions

The chat always shows **three suggestions**, each a tap that runs something now and reads back what
changed. They're made on this box from the house as it is, with no AI, so they cost nothing and are there
even when the cloud agent isn't:

1. The rooms this house usually has lit at about this hour (from Sunrise's `usage`): "Turn on the Den lights".
2. What's on right now, when it's more than one thing: "Turn off the Kitchen lights", "Turn off all the lights".
3. Your own scenes.
4. A room's lights, when the room has more than one.
5. Something to ask Console, when there's nothing better, so there are always three.

A suggestion always brings several things together: a room, the whole house, a scene, or a routine that
joins a signal to a response. One lamp is never a suggestion.

They only ever turn lights, switches, fans and helpers on or off, or run a scene, and only things exposed
to Assist. Never a lock, alarm, garage door, heating or anything that makes sound.

- **Use one and it sticks.** Tapped 3 times on 2 different days, a suggestion becomes a **quick action**:
  it leaves the suggestions and stays under the chat (at most 6).
- **Ignore one and it goes.** Seen 4 times on 2 different days and never tapped, it's put away for 30 days
  and the next one takes its place. An administrator's ✕ removes one for good.
- A quick action nobody uses for 30 days goes back to being an ordinary suggestion.
- **Suggestions and quick actions in chat** under AI features turns the whole row off, and the main screen's cards and tip.

### Suggested routines

**Suggested routines** are on unless an administrator turns them off in Console settings, under AI features.

The house uses Console, and Console is guided by Sunrise: each run is one ordinary turn of Console's cloud
agent following Sunrise's `routines` skill, on `deepseek/deepseek-v4.1-flash` with thinking off, and never
handed to the stronger model.

- **Every hour** the box asks Sunrise, at home and for free, whether the house heard anything it hasn't
  looked at yet. Only then is the agent asked what the house heard, following the skill's "Listening":
  Sunrise lists what followed what (a door, window, motion or presence sensor changed, or someone came or
  went, and a person switched a light, switch, fan or cover by hand within two minutes, on at least 4
  different days and 6 times in 10), and the agent saves those as suggestions, or changes nothing. An hour
  with nothing new costs nothing.
- **Every Monday at 3 AM** (the house's time) it follows "Suggesting routines" in full, for habits by the
  clock too. Up to 3 wait at a time.
- The house can ask for a run itself with the `console.suggest_routines` service (an automation, a button).
- Another agent can add them too: Claude, at the end of the welcome, saves the house's first ideas the same
  way. The box picks them up within five minutes, with no model.
- Each new one is **pushed to the household's phones** ("A routine your house could run"), with the number
  waiting on the app's badge; a tap opens the Home dashboard and its chat.
- Sunrise saves each one as a real automation, **switched off** and labelled **Suggested**, so it can't
  fire on its own. It refuses one that doesn't bring at least two things together. It never suggests anything with a lock, alarm, garage door, heating or sound, or
  anything not exposed to Assist.
- They show first among the chat's suggestions, for administrators (trying one changes the house's
  setup). A tap runs one once. **The second tap lets it run by itself** from then on, with nothing else to
  press: it's an ordinary automation, which Sunrise's `undo` can still take back.
- An accepted routine stays among the suggestions, and using it makes it a quick action under the chat,
  like any other.
- One nobody taps for 7 days is removed, and so is one that's seen and ignored. A removed routine is never
  suggested again. An administrator can also let one run by itself at once, or remove any of them, under
  AI features.
- A run is skipped while 3 are waiting, or when the cloud agent can't be used. **Suggest now** runs
  Monday's look at once.
- Needs Sunrise 0.4.0 or newer (its `routines` skill's "Listening" and its `usage` tool's `follows`).

## When something stops answering

Sunrise watches the house at home, with no AI: a device that stays unreachable, or several dropping at once.
Console tells the household's phones, once per problem, with two buttons:

- **Try to fix**: one turn of the cloud agent following Sunrise's `device-diagnosis` (or `wifi-diagnosis` when
  several dropped together). It fixes what it can without anyone's hands and says what it found.
- **Show me how**: the steps a person does by hand. A lock, alarm or garage door only ever gets this one.

[Console's desktop app](https://console-home.fly.dev) shows the same, with the same buttons, on any computer where
someone has it open. One that was asleep hears on waking what is still true, and nothing that is already over.

The answer comes back as a push and in Home Assistant's notifications. Watching and telling cost nothing;
only a tap spends credits. When the thing answers again, the push is taken back and a short one says so.
Nothing is pushed between 22:00 and 07:00: what would have been is sent once in the morning.

## Setting up a new house

While a house is being set up, Home Assistant's notifications show **Setting up this house**: the steps and
what's done (linked, Claude connected, how far the welcome got, the app on a phone, first ideas waiting).
Console's site shows the same steps. The note changes by itself and goes when the house is set up.

When the relay hands this house its key, Console sets Home Assistant's own outside address (Settings →
System → Network) to Console's site, if it has none: that is the address the Home Assistant app uses away
from home and the one links in notifications open. An address the household set themselves is left alone.

## AI features

Console settings has an **AI features** tab: each thing Console does with AI, what it's for, how expensive
it tends to be, what this house spent on it this month (counted on the box, in credits), what turning it
off means, and its own switch for administrators.

| Feature | Tends to cost | Starts |
|---|---|---|
| Cloud agent in chat, voice and Assist | Low per request, most of a month's credits in total | on |
| Stronger model for hard requests | High per request, rare | on |
| Suggested routines | Low: a short run in the hours the house heard something new, a long one a week | on |
| Weekly reply style | Medium, once a week per person | on |
| Suggestions and quick actions in chat | Free | on |

These are apart from the two off switches (cloud access, and AI in this house), which cut everything at
once. A feature that is off stops one use of Console's cloud agent and nothing else. Erasing Console's
data never turns one back on.

Console's operator can turn Console's agent and cloud access off for a house, from their own page. Both off switches and
every AI feature then read off, say who did it, and can't be changed until the operator turns it back on. What the
household had chosen comes back then. Home Assistant, the devices and plain commands go on, and nothing is erased. Support
mode, updates from Console's site, usage details and sharing how requests go stay the household's to choose.

## Where the credits went

The Plan tab in Console settings has **Where it went**: a pie of this month's credits by where the requests
came from (the chat card, voice, Assist in the app, suggested routines, automations and scripts), with
a legend that also lists what spends no credits (taps on suggestions and quick actions, Claude and other agents,
requests while support mode was on). It's kept on the box and isn't part of the summary that is sent out.

At 80% and at 100% of the month's credits, Home Assistant shows a notification, and each phone with the
Companion app gets a push. Each says how much is used and links to the Plan tab. Nothing is throttled;
at 100% the cloud agent pauses until the 1st, as before, and the house keeps working at home.

## Updates

Console settings has **Update now**: it asks GitHub for new releases there and then (by itself the store looks
every 48 hours, and an integration it couldn't check is named), installs the latest release of each integration HACS manages
(Console, Sunrise, any other) that has an update waiting, reads each version back, then restarts Home
Assistant once. Home Assistant itself updates separately. Each run goes in the log under Support mode: who, what went from which version to which, what didn't.

**An update from Console's operator needs two yeses.** The operator releases it, and then the people who manage the
house are asked: a notification, and a card in Console settings with what's in it and **Update now**, **Tonight**
(between 3:00 and 5:00) or **Not now**. Nothing goes in until one of them says yes, a yes is for that update only,
and the operator can't answer for them. The box's hub checks the yes itself before it changes anything. **Updates
from Console's site** (`switch.console_updates`, on unless they turn it off) decides whether the house is asked at
all. A house with an older Console or an older hub (before Console 0.48.0 and hub 0.20.0) is still updated at night
without being asked, until it has both. The code is `offers.py`, and the contract is `protocol/releases.md` in `console-home`.

## At home with no cloud

Console's apps for the Mac, iPhone, iPad and Android open this house straight from its box when Console's site can't be
reached, as long as the device is on the home's network. It is the same Console, without what needs the cloud: its AI.
Each device gets a sign-in of its own the first time it opens the house through the site. It is listed under the person in
**Console settings**, and an administrator can end it there. Guests don't get one. It needs hub 0.24.0
(`custom_components/console/at_home.py`; the contract is console-home's `protocol/nearby.md`).

## What leaves the house

- To the model provider (OpenRouter): the conversation, the tool list and tool results, for requests
  that step 1 didn't answer.
- To Console's relay, only in a house whose operator runs its agent from there: each request that step 1 didn't
  answer passes through it on the way to the model provider. The relay keeps none of it. In such a house,
  **Share how requests go** (`switch.console_share_requests`, on unless someone who manages the house turns it off)
  also leaves a copy of each request with Braintrust, where Console's makers can see what went wrong. Names and other
  personal details are taken out first, by rules and a small AI model that can miss some.
- To Console's relay: once in a while, this month's totals. Requests by kind (`control`, `status`,
  `customization`, `setup`, `troubleshooting`, `other`), by route, by agent, how many were done, and
  the spend. No messages, device names, rooms or times of day. Console settings shows the exact payload.
- To Console's relay, usage details: for each day (a UTC date), how often each AI feature, tool, skill,
  agent and screen was used, whether it worked (done, failed, not confirmed by the read-back), which model
  tier answered and how long it took in four bands; how many different people asked that day, that week and
  that month, and how much of each of these every one of them used that day (each person is a number this box gives them,
  the same every day: whose number it is stays on this box); what exists on this box and was never used; and a few
  sentences that say the same in words, written on the box from the counts alone. Every name in it is from
  a fixed list that ships with Console (`metrics.py`), so nothing you say and no device, room or person's
  name can be in it, and there is no time of day. Unlike the labels above, the relay keeps these for this house,
  where Console's operator can read them. Console settings → What the house knows about you shows the exact
  bytes that are sent. **Usage details sent to Console** (`switch.console_usage_details`, on unless you turn
  it off) stops the counting and the sending, and the relay then deletes what it has. Erasing Console's data
  erases them here and there.
- To Console's relay, when it asks for the box's status: the versions of Console, Sunrise and Home
  Assistant, and the name, installed version and latest release of each integration HACS manages, so
  the site can show which houses have an update waiting; and whether this house said yes to the update it was
  offered, and when. Never who said it.

## Claude Code plugin

This repository is also a Claude Code plugin marketplace with one plugin, `console`:

```bash
claude plugin marketplace add quantumquadtrees8523/console-integration
claude plugin install console@console
```

It adds four skills: `console:onboard` (take a prepared box from the USB cable to a running house: Wi-Fi,
linking, connecting Claude, Sunrise's welcome, the Home Assistant app on a phone; say "set up my Console
box"), `console:install` (put Console on a box that has Sunrise), `console:connect` (connect Claude to the
house through Console's relay) and `console:support-mode`.

## Develop

```bash
uv venv -p 3.14 .venv && . .venv/bin/activate && uv pip install -r requirements-test.txt
git clone --depth 1 https://github.com/quantumquadtrees8523/sunrise ../sunrise   # or set SUNRISE_REPO
pytest
```

One test reads Sunrise's tool table and shipped skills from that checkout and fails if any has no entry in
Console's usage registry (`metrics.py`), so it fails without the checkout too.

A release is a tag `vX.Y.Z` that matches `version` in `custom_components/console/manifest.json`.
