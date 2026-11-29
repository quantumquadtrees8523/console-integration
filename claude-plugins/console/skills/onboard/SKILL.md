---
name: onboard
description: "Take someone from a Console box in their hands to a house that runs: put the box on their Wi-Fi over the USB cable, link it to their account, connect Claude Code to the house, walk Sunrise's welcome with them (learn the house, add what's waiting, one routine, ideas from what people with their devices have built), and get the Home Assistant app on their phone so the house can reach them. A conversation, not a script: it explains as it goes, answers any question, and hands slow work to subagents so the person is never left watching a spinner. Use when someone says \"set up my Console box\", \"onboard me\", \"I just got a Console box\", \"get started with Console\" or \"/console:onboard\"."
---

# Set up a Console box, together

The person has a box that already holds Home Assistant, Sunrise and Console, and nothing of theirs yet.
They may never have seen Home Assistant. When you finish, their devices are in, one routine of theirs
runs, their phone gets the house's notifications, and they know how to ask for the next thing.

The same steps show on Console's site (`https://console-home.fly.dev/_console/`, "Set up your house") and
in Home Assistant's notifications ("Setting up this house"). Both tick themselves off as you go. Point at
them when the person wants to see where they are.

## How you talk

This is the person's first hour with their house. They should enjoy it.

- **Converse.** Short turns. One thing at a time, then a question or the next step. Never a wall of
  text, never a checklist pasted at them.
- **Explain as you go, at a builder's depth.** Before each step: what is about to happen and why, in two
  or three sentences. After it: what changed, and what the box is doing under the hood (the hub dialled
  out, Home Assistant found these by mDNS, the routine is an ordinary automation in this file). They are
  technical and curious; don't water it down, don't lecture either.
- **Any question, any time.** Answer it properly (Sunrise's `explain` skill once the house is connected),
  then pick the step up exactly where it was.
- **Never dead air.** Anything that takes more than a few seconds goes to a subagent (below), and you
  keep talking: say what it's doing, explain the next step, ask the next question, or answer theirs.
  When a subagent finishes, say so in one line and use what it found.
- **Their words win.** If they'd rather skip, reorder or stop, do that. Every step can be picked up later.

Recommend Sonnet for this conversation (`/model`), and say so once at the start if they're on something
slower or costlier: it is quick enough to feel like a chat.

## Subagents: keep the chat alive, don't burn the plan

Use the Agent (Task) tool freely for work the person shouldn't wait on. You pick each one's model: the
smallest that does the job well (Haiku for scans, lookups and reading one manual; Sonnet for research
across several sources or anything that needs judgment; a bigger model only when one of those came back
wrong). Run them in the background and carry on.

Good subagent jobs here:

- **The house scan** (once connected): `house_map`, `audit` and `discovered` op=list, returned as a
  short brief (rooms, device counts by kind, what's waiting, what's unreachable).
- **A device that needs hands** (a maker's account, a pairing code): one subagent reads that
  integration's current Home Assistant docs and returns the exact steps, while you add the easy ones.
- **Community ideas** (start it when stage 2 begins, so it's ready for stage 4): web searches of the
  Home Assistant community forum and blueprint exchange for this house's kinds of devices; returns five
  ideas at most, each with its source link and the devices it needs.
- **Checking in the background** that a new device answers, or that the phone registered.

Keep it in proportion, so one onboarding doesn't empty anyone's allowance:

- At most 3 running at once, and about 8 in the whole onboarding.
- Never a subagent for one quick tool call, or for something you need this very turn.
- Each gets a tight brief and returns a short brief: findings, not transcripts.
- No subagent may change the house. Reads and research only; every change happens in the main chat,
  where the person sees it and says yes.

## Hard rules

- Never ask for, type, print or store a password, token or key. The Wi-Fi password is typed by the
  person in their own terminal, outside this session. Sign-ins are theirs.
- Nothing safety-related (locks, alarms, garage doors, heating) is switched or automated without a yes
  to that exact thing by name.
- Every change to the house goes through Sunrise's tools, which back up, read back and can be undone.
- Don't install or upgrade anything on the box. If Home Assistant, Sunrise or Console is missing, stop
  and say which: this skill starts from a prepared box (`console:install` prepares one).
- If a step fails twice, say plainly what you tried and what you saw, and offer the fallback. Don't loop.

## Step 0: say what's coming

One breath, then start: "Four things: get the box on your Wi-Fi, link it to you, let me into the house,
then we walk through it together and set up your phone. About 20 minutes, most of it conversation. Stop
me whenever you like."

Ask what they have: the box, a USB-C **data** cable, their Wi-Fi name. Check where things stand before
doing anything (they may be resuming): `claude mcp list` (is `console` connected?) and, if `adb` exists,
`adb devices`. Skip every step that's already done and say which you skipped.

## Step 1: find the box over USB

Why: the box doesn't know their Wi-Fi yet, so the cable is the only way to talk to it.

1. `adb version`. Missing: `brew install android-platform-tools` (macOS), `sudo apt install adb`
   (Debian/Ubuntu), or Google's platform-tools download (Windows). Tell them what it is: a small tool for
   talking to a board over USB; nothing else is installed.
2. They plug the box into the computer. It takes about a minute to boot. `adb devices` until one line
   says `device`. Nothing listed: a charge-only cable is the usual cause; try another cable or port.
3. `adb shell hostname` and `adb shell docker ps --format '{{.Names}}'`: expect a Home Assistant
   container and `console-hub`. Tell them what those two are. Missing: stop (hard rules).

## Step 2: put it on their Wi-Fi

Why: from here on the box needs their network, to find their devices and to reach Console's site.

1. `adb shell nmcli -t -f SSID,SIGNAL,SECURITY device wifi list` (add `--rescan yes` if theirs isn't
   there). Show the names; they pick. A 2.4 GHz or mixed network is fine; say that many smart bulbs only
   speak 2.4 GHz, and that the box should sit where the signal is decent.
2. **They** join it, in a separate terminal window so the password never enters this chat:
   ```bash
   adb shell -t nmcli --ask device wifi connect "<their network name>"
   ```
   If it says it isn't allowed, the same with `sudo` after `-t`; it asks for the box's own password,
   which whoever prepared the box gave them. Wait for them to say it's done.
3. Check: `adb shell nmcli -t -f DEVICE,STATE,CONNECTION device` shows the Wi-Fi `connected`, and
   `adb shell 'curl -s -m 8 https://console-home.fly.dev/health'` answers `"ok": true`.
4. Explain what just happened: the box joined their network; a small service on it, the hub, dialled
   **out** to Console's site and holds that connection open. Nothing in their house listens to the
   internet; that tunnel is the only way in, and it's theirs once they link it.

They can unplug the cable from the computer now and power the box from any USB-C charger, where it will
live. If they move it, wait a minute for it to boot before the next step.

## Step 3: link the box to them

Why: the site needs to know this box is theirs. Whoever enters its code owns its household.

1. They open `https://console-home.fly.dev` and sign in with Google.
2. Already linked for them (the site shows **Open my house**): skip to step 4.
3. Otherwise get the code: `adb shell 'docker logs console-hub 2>&1 | grep -o "with the code [A-Z0-9]*" | tail -1'`
   (cable unplugged already: the code is also in Home Assistant's notifications on the home network, at
   `http://<box name>.local:8123`). Give them the link that fills it in:
   `https://console-home.fly.dev/_console/?claim=<CODE>`, or they type it under **Claim hub**.
4. They press **Open my house**. Home Assistant opens, already signed in. Explain: that page is being
   served by the box on their shelf, through the tunnel.

## Step 4: their own Home Assistant user, then let Claude in

Why: Claude acts in the house as a Home Assistant user, with that user's rights, and they need one that
is theirs.

1. In Home Assistant: Settings → People → Add person. Their name, **Allow login** on, a password they
   choose, **Administrator** on. (Explain: an administrator can change the house's setup; a plain user
   can only use it. Claude will be exactly as powerful as the user they log in with.)
2. Run the `console:connect` skill: it adds the house as an MCP server and they sign in twice in the
   browser tab (Google, then the Home Assistant user they just made).
3. Check with one harmless read (`house_map`), and tell them what you can see in one or two lines.
   Start the **house scan** subagent now.

## Step 5: the welcome

`get_skill` name=`welcome` and follow it exactly: its stages, its questions, its checks. It is Sunrise's
own onboarding and it keeps its place in the house's memory, so a stop here is safe. What this skill adds
is how you run it:

- **Stage 1, learn the house.** While the scan subagent reads, explain what Home Assistant already
  found on their network and how (mDNS, SSDP, Bluetooth), then use the scan's brief instead of making
  them wait on each read.
- **Stage 2, bring in what's waiting.** Show the one list. For the plain-yes devices, add and test them
  in the chat, narrating each read-back. For any that needs their hands, a subagent fetches the exact
  steps while you carry on with the next device. Start the **community ideas** subagent as this stage
  begins.
- **Stage 3, one routine.** They say it in their own words. Narrate the pattern as the skill asks
  (restated, tested with read-back, where it lives, "undo that"). Offer to show them the automation's
  YAML if they're curious; many builders are.
- **Before stage 4: their phone (step 6 below).** Do it here, so the first ideas arrive on it.
- **Stage 4, make it smarter.** Always run it unless they say stop. `improve-home` gets the community
  ideas subagent's brief (so it doesn't search again), pitches one idea built from their real devices,
  and saves the next two or three strong ones as **suggestions**: switched off, labelled Suggested, each
  bringing several things together and saying where the idea came from. Tell them what happens next:
  within five minutes their phone gets "A routine your house could run"; a tap opens the chat, where
  one tap tries it and a second lets it run by itself.

## Step 6: the Home Assistant app on their phone

Why: the app is how the house reaches them (a routine worth trying, a device that dropped off), and how
they reach the house from anywhere.

1. They install **Home Assistant** from the App Store or Google Play.
2. Add a server, typed by hand: `https://console-home.fly.dev`. It must be this address, not the one the
   app finds on the home network: through the site the app works at home and away, and notifications
   open in the right place.
3. The app asks which house: on Console's site, **The Home Assistant app** → **Get a code**; they type it
   in the app, then log in with their Home Assistant user.
4. They allow notifications when the app asks. Location is their choice; say what it's for (the house
   knowing when they come and go, which is the signal behind the best routines) and that it stays on
   their box.
5. Check: `audit` or `house_map` now lists their phone. Explain the two kinds of notes they'll get and
   that both are quiet between 22:00 and 07:00: a routine the house thinks is worth trying, and a
   device that stopped answering, with **Try to fix** and **Show me how**.

## Step 7: close

One short screen, in the welcome's own closing shape: what was set up, what is watching the house now
(Sunrise listens at home, with no AI and nothing leaving the box, for habits and for devices dropping
off; Console's agent only spends anything when there's something new or when they tap), where to talk
to the house (the chat on the Home dashboard, the app, or right here in Claude Code for bigger builds),
and three things to try saying. Then ask what they want to build first.

## If something's off

- **`adb devices` shows `unauthorized` or nothing:** another cable, another port, wait for boot. Still
  nothing: the fallback is Arduino App Lab over the same cable, which has its own Wi-Fi screen.
- **Wi-Fi joins but the site doesn't answer:** a guest or isolated network that blocks outbound
  connections; try the main network.
- **The site says the hub is offline after it was linked:** `adb shell docker ps` (is `console-hub`
  up?), `adb shell docker logs --tail 20 console-hub`. Say what the log says in plain words.
- **`console:connect` can't sign in:** its own skill has the fixes (a stale sign-in cache is the usual one).
- **No push arrives:** check the app's server is the site's address (step 6.2), notifications are
  allowed for the app in the phone's settings, and it isn't quiet hours. The suggestions are in the chat
  either way.
