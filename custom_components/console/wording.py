"""Every sentence Console shows a household, in one place."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any


PANEL_TITLE = "Console settings"  # the page in Home Assistant's sidebar

# The Home dashboard's cards (dashboard.py writes these into their config; www/console.js draws them).
HOME_LIGHTS = "Lights"
HOME_SPEAKERS = "Music and speakers"
HOME_CLIMATE = "Climate"
HOME_THINGS = "Doors, shades and switches"
NO_ROOM = "No room yet"
# The Home dashboard's two tabs, and Console's other screens behind the second.
SCREEN_CHAT = "Console"
SCREEN_HOUSE = "House"
SCREEN_DEVICES = "Devices"
SCREEN_ROUTINES = "Routines"
SCREEN_NOTIFICATIONS = "Notifications"
ASK_DEVICES = "Ask about a device, or ask Console to change one"
ASK_ROUTINES = "Describe a routine and Console will write it"
OFF_SWITCHES_TITLE = "Off switches"
# What each off switch means right now, in a sentence, under its name.
OFF_SWITCHES = {
    "switch.console_cloud_access": {
        "name": "Cloud access",
        "on": "This house can be opened from Console's site, and Console's cloud agent can answer.",
        "off": "Cut off from Console's relay. Plain commands still work. It can only be turned back on from inside the house.",
    },
    "switch.console_ai": {
        "name": "AI in this house",
        "on": "Console, Claude and other agents can read and change things here.",
        "off": "No AI agent can read or change anything here. Plain commands still work.",
    },
}


def _more(plan: dict[str, Any]) -> str:
    contact = plan.get("contact") or "Surya"
    nxt = plan.get("next")
    if nxt:
        return f"Need more? {nxt['name']} is {nxt['price']}: contact {contact}."
    return f"Need more? Contact {contact}."


def near_limit(percent: int, plan: dict[str, Any]) -> str:
    return f"You've used {percent}% of this month's Console agent allowance. {_more(plan)}"


def over_limit(reset: datetime, plan: dict[str, Any]) -> str:
    day = f"{reset.strftime('%B')} {reset.day}"
    return (
        f"Console's cloud agent is paused until {day}: this month's allowance is used up. Your house still "
        f"works. Lights, routines and plain commands run at home, and Claude is unaffected. {_more(plan)}"
    )


NOT_LINKED = (
    "Console's cloud agent isn't connected right now. Your house still works: plain commands like "
    "“turn off the kitchen lights” run at home."
)

OVER_LIMIT_REPLY = (
    "I couldn't do that one: Console's cloud agent is paused because this month's allowance is used up. "
    "Plain commands like “turn off the kitchen lights” still work, and so does Claude."
)

NOT_LINKED_REPLY = (
    "I couldn't do that one: I can't reach Console's cloud agent right now. Plain commands like "
    "“turn off the kitchen lights” still work."
)

MODEL_FAILED_REPLY = (
    "Something went wrong on my side and I didn't finish that. Nothing else changed. Try again in a moment."
)

LEARNED = "I've learned that one: from now on it runs at home, without the cloud."


SUPPORT_TITLE = "Support mode is on"
SUPPORT_EXPIRED = "Turned itself off after 7 days."


def support_on(until: datetime) -> str:
    day = f"{until.strftime('%B')} {until.day}"
    return (
        f"Support mode is on until {day}. Console's operator can open this house and see what's in it. "
        "Turn it off any time in Console settings."
    )


def updated(by: str, updated: list[dict], failed: list[dict], restarting: bool) -> str:
    """The log line for an update run (updates.py)."""
    if not updated and not failed:
        return f"{by} checked for updates: everything was up to date."
    parts = [f"{u['name']} {u['from']} → {u['to']}" for u in updated]
    said = f"{by} updated {', '.join(parts)}." if parts else f"{by} tried to update."
    if failed:
        said += " Not updated: " + ", ".join(f"{f['name']} ({f['why']})" for f in failed) + "."
    return said + (" Home Assistant restarted to load them." if restarting else "")


UPDATES_OFF = "Updates from Console's site are turned off for this house."


UNLINKED = (
    "This house isn't connected to Console. Its data was erased here. Connect it again in Console settings."
)


CLOUD_OFF = (
    "Cloud access is turned off for this house: it is off Console's relay, so nothing reaches it from "
    "outside and Console's cloud agent is off. Plain commands still run at home. It can only be turned back "
    "on from inside the house, in Console settings."
)
AI_OFF = (
    "AI is turned off for this house: Console's cloud agent, Claude and any other AI agent can't read or "
    "change anything here. Plain commands still run at home. Turn it back on in Console settings."
)
CLOUD_OFF_REPLY = (
    "I couldn't do that one: cloud access is turned off for this house, so I can only do plain commands "
    "like \u201cturn off the kitchen lights\u201d."
)
AI_OFF_REPLY = (
    "I couldn't do that one: AI is turned off for this house, so I can only do plain commands like "
    "\u201cturn off the kitchen lights\u201d."
)
AGENT_OFF = (
    "Console's cloud agent is switched off under AI features, so only plain commands like “turn off the kitchen "
    "lights” are answered. Turn it back on in Console settings, under AI features."
)
AGENT_OFF_REPLY = (
    "I couldn't do that one: Console's cloud agent is switched off under AI features, so I can only do plain "
    "commands like \u201cturn off the kitchen lights\u201d."
)
AI_OFF_TOOLS = "AI is turned off for this house, in Console settings in Home Assistant. No AI agent can use its tools until someone there turns it back on."


_SECRET = re.compile(r"(eyJ[\w-]{8,}\.[\w-]+\.[\w-]+|sk-[\w-]{16,}|\b[A-Za-z0-9_-]{40,}\b)")


def _clean(text: Any) -> str:
    """A field of a handoff, with anything that looks like a key or token taken out."""
    return _SECRET.sub("[removed]", str(text or "").strip())


def handoff(args: dict[str, Any]) -> str:
    """The reply when the chat hands a request to Claude Code: plain steps, then one block to paste."""
    asked, why = _clean(args.get("asked")), _clean(args.get("why"))
    found, nxt = _clean(args.get("found")), _clean(args.get("next"))
    block = [
        "I'm working on my Home Assistant house, which runs Console and Sunrise.",
        f"What I asked Console's chat: {asked}",
    ]
    if found:
        block.append(f"What Console's chat found: {found}")
    block += [
        f"What I need you to do: {nxt}",
        "Use the Sunrise tools (the MCP server named console or sunrise) for anything inside Home Assistant.",
        "Tell me what you're about to change before you change it, and never ask me to paste a password or a key: if a sign-in is needed, open the page and let me type it.",
    ]
    reason = f" ({why})" if why else ""
    return (
        f"I can't do that from this chat{reason}. Claude Code can.\n\n"
        "1. Open Claude Code on a computer on your home network.\n"
        "2. Paste this, as it is:\n\n"
        "```text\n" + "\n".join(block) + "\n```\n\n"
        "If Claude Code isn't connected to this house yet, Console settings has the steps."
    )


# --- changing Console by asking (preferences.py) -------------------------------------------------------

SETTINGS = {
    "thinking": {
        "name": "How hard Console thinks",
        "choices": {
            "usual": "A quick think. Right for almost everything, and the cheapest.",
            "more": "Thinks longer before it answers. Slower, and a request costs a few times as much.",
            "most": "Starts on the stronger model and thinks longest. Slowest, and the dearest by far.",
        },
        "about": "Plain commands like \u201cturn off the lights\u201d are instant either way.",
    },
    "quiet_hours": {
        "name": "Quiet hours",
        "choices": "a start and an end on the 24-hour clock, like 22:00-07:00, or off",
        "about": "Console doesn't send your phones anything it wasn't asked for between these times.",
    },
    "stronger_model": {"name": "The stronger model", "choices": "on or off", "about": "Takes over when a request is too hard for the everyday one."},
    "suggested_routines": {"name": "Suggested routines", "choices": "on or off", "about": "Console looks at how the house is used and suggests routines."},
    "reply_style": {"name": "Matching how you talk", "choices": "on or off", "about": "Console learns how you like to be answered."},
    "chat_suggestions": {"name": "Suggestions in the chat", "choices": "on or off", "about": "The three things to tap above the box."},
}
TIMINGS_ADMIN = "Only a Home Assistant administrator can read how long things take."
SETTINGS_ADMIN = "Only an administrator of this house can change that. Ask whoever set the house up."
SETTINGS_LEVELS = "Thinking can be usual, more or most."
SETTINGS_ON_OFF = "That one can only be on or off."
SETTINGS_HOURS = "Give quiet hours as a start and an end, like 22:00-07:00, or say off."
SETTINGS_NO_STRONGER = "The stronger model is switched off for this house. Turn it on first, then thinking can go to most."


def settings_unknown(setting: str) -> str:
    return f"There's no setting called {setting} to change here. The ones there are: {', '.join(SETTINGS)}."


# --- connecting something by asking (connect.py) -------------------------------------------------------

CONNECT_TAP = "Tap to sign in. It opens the setup page for it in your house."
CONNECT_NEXT = "They sign in on that page. Console can't see the password. Once it's done they can ask you to use it."
CONNECT_PHONE_LABEL = "Get your code"
# What connecting one of these really brings, where people expect more than Home Assistant can do with it.
CONNECT_GIVES = {
    "google_drive": "Keeps this house's backups in Google Drive. It can't open or read other files there.",
    "google_sheets": "Lets routines add rows to a Google Sheet it makes. It can't read the person's other sheets.",
    "spotify": "Shows and controls what the person's Spotify is playing. Music on the house's speakers comes from Music Assistant.",
}


def connect_title(name: str) -> str:
    return f"Connect {name}"


def connect_key_label(name: str) -> str:
    return f"How to get a key for {name}"


def connect_unknown(what: str, near: list[str]) -> str:
    return f"I don't know a service called {what}." + (f" Did you mean {' or '.join(near)}?" if near else "")


def connect_by_hand(name: str) -> str:
    return f"{name} has no sign-in page. Somebody has to add it to Home Assistant's configuration file, which Claude Code can do."


def connect_needs_key(name: str) -> str:
    return (
        f"{name} isn't one tap yet. Its maker wants this house to have a key of its own first: about ten minutes on a "
        "computer, once. After that, signing in is one tap for everybody here."
    )


def connect_phone(site: str | None) -> list[str]:
    if not site:
        return ["Link this house to Console first: the bell in Home Assistant has the link."]
    return [
        "Install the Home Assistant app from the App Store or Google Play.",
        f"In the app, add a server and type {site}",
        "Tap the button here for a code, and type it when the app asks.",
        "Log in with your own name and home password.",
    ]


# --- suggestions and quick actions (suggestions.py) -------------------------------------------------

SUGGESTIONS_ON_TITLE = "Suggested routines are on"
SUGGESTIONS_ON = (
    "Console listens to the house. Every hour it checks at home, for free, whether the house heard something new "
    "(a door opened, then someone switched a light); only then does its cloud agent look. Every Monday at 3 AM "
    "the agent reads how your house is used. It suggests a few routines in the chat, each one bringing several "
    "things together, and your phone hears when one is waiting. A suggestion stays off until it's been tapped "
    "twice; then it runs by itself. The runs use some of this month's credits: see what they used in "
    "[Console settings](/console), under Where it went. Turn it off any time under AI features."
)
SUGGESTIONS_COST = (
    "A run uses some of this month's credits: a little when the house heard something new, more on Mondays. "
    "None runs while three suggested routines are waiting. The Plan tab shows what they used, under Where it went."
)
SUGGESTIONS_NO_SUNRISE = "Suggested routines need Sunrise, and it isn't installed."
SUGGESTION_GONE = "That suggestion isn't here any more."
SUGGESTION_DIDNT_RUN = "That suggestion didn't run. Nothing changed."

# Something to ask Console: what fills the chat's suggestions when the house has nothing better to offer.
ASKS = {
    "whats_on": "What's on right now?",
    "routines": "What routines would help here?",
    "can_do": "What can you do?",
}
ALL_LIGHTS_OFF = "Turn off all the lights"
WHY_ON_ONE = "It's on right now."
WHY_SCENE = "One of your scenes."
WHY_USED = "One of the things this house switches most."
WHY_THING = "Something this house can switch."
WHY_ROOM_USED = "One of the rooms this house lights most."
WHY_ROOM = "A whole room at once."
WHY_ASK = "Ask Console."


def room_lights(what: str, room: str) -> str:
    return f"Turn {what} the {room} lights"


def switch_thing(what: str, name: str) -> str:
    return f"Turn {what} {name}"


def why_on(count: int, room: str | None = None) -> str:
    return f"{count} light{' is' if count == 1 else 's are'} on{' there' if room else ''} right now."


def why_habit(hour: int, days: int, of: int) -> str:
    clock = f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"
    return f"Usually on around {clock}: {days} of the last {of} days."


def _what_changed(things: list[dict[str, Any]]) -> str:
    shown = [f"{t.get('name') or t.get('id')} is {t.get('now')}" for t in things[:4] if t.get("now") not in (None, "missing")]
    return (", ".join(shown) + ".") if shown else ""


def routine_ran(name: str, things: list[dict[str, Any]]) -> str:
    return f"Done: “{name}” ran. {_what_changed(things)}".strip()


def action_ran(name: str, rows: list[dict[str, Any]]) -> str:
    """What a tapped suggestion did, from the read-back: only what a thing shows may be called done."""
    done = [r for r in rows if r.get("result") == "CHECKED"]
    down = [r for r in rows if r.get("result") == "UNREACHABLE"]
    unsure = [r for r in rows if r.get("result") == "NOT CONFIRMED"]

    def names(some: list[dict[str, Any]]) -> str:
        return ", ".join(str(r.get("name") or r.get("id")) for r in some[:4]) + (" and more" if len(some) > 4 else "")

    said = []
    if done and all(r.get("now") in ("on", "off") for r in done):
        now = done[0]["now"] if len({r["now"] for r in done}) == 1 else None
        if len(done) == 1:
            said.append(f"Done. {names(done)} is {done[0]['now']}.")
        elif now:
            said.append(f"Done. {len(done)} things are {now}: {names(done)}.")
        else:
            said.append(f"Done. {_what_changed(done)}")
    elif done:
        said.append(f"Done: “{name}” ran.")
    else:
        said.append(f"“{name}” didn't run.")
    if unsure:
        said.append(f"{names(unsure)} didn't show the change.")
    if down:
        said.append(f"{names(down)} can't be reached.")
    return " ".join(said)


def action_failed(name: str, why: str) -> str:
    return f"“{name}” didn't run: {why}. Nothing changed." if why.strip() else f"“{name}” didn't run: you aren't allowed to switch that. Nothing changed."


def suggestion_progress(taps: int, days: int, need_taps: int, need_days: int, promoted: bool, was_quick: bool) -> str:
    """What a tap did for a suggestion's standing, in a few words. Nothing for a quick action: it's already one."""
    if promoted:
        return "You keep using this one, so it's a quick action now: it stays under the chat."
    if was_quick:
        return ""
    if taps < need_taps:
        left = need_taps - taps
        return f"Use it {left} more time{'s' if left != 1 else ''} and it stays under the chat as a quick action."
    if days < need_days:
        return "Use it on another day and it stays under the chat as a quick action."
    return ""


def suggestion_tapped(name: str) -> str:
    return f"Run \u201c{name}\u201d"


def suggestion_kept(name: str) -> str:
    return (
        f"“{name}” runs by itself from now on. To take it back, say “undo that routine” or remove it under "
        "Settings → Automations."
    )


def suggestion_dismissed(name: str) -> str:
    return f"Removed “{name}”. I won't suggest it again."


TAP_STEP = ("Ran at home", "A tap on a suggestion: no AI, no internet.")
CALL_OVER_LIMIT = "A call can't start: this month's allowance is used up. Plain commands typed in the chat still work."
CALL_NOT_LINKED = "A call can't start: this house has no link to Console's cloud agent right now."
CALL_FAILED = "I couldn't hear or speak just then. Try again in a moment."
CHAT_BUSY = "Console is still answering in this chat. Wait for it to finish, or start a new chat."


# --- AI features (features.py): what each is for, what it tends to cost, what off means ---------------

FEATURES_ABOUT = (
    "Each thing Console does with AI has its own switch here. One credit is one cent of AI use. What a feature "
    "tends to cost is a guide; what it used this month is counted on this box."
)
COST_LEVELS = {"none": "Free", "low": "Low", "medium": "Medium", "high": "High"}
FEATURES = {
    "agent": {
        "name": "Cloud agent in chat, voice and Assist",
        "what": (
            "Answers what Home Assistant's own agent can't: questions about the house, requests that take several "
            "steps, music, routines and dashboards. Plain commands like “turn off the kitchen lights” are tried at "
            "home first and cost nothing."
        ),
        "cost": (
            "Low for each request, and it adds up with use: about a twentieth of a credit for a plain request, a few "
            "tenths for a long one that takes several steps. This is where most of a month's credits go."
        ),
        "off": (
            "Off: only plain commands are answered. Anything else gets a reply saying the cloud agent is switched "
            "off. Claude through the connector isn't affected."
        ),
    },
    "pro": {
        "name": "Stronger model for hard requests",
        "what": (
            "When the first model fails, or says a request needs careful multi-step work, a stronger and slower "
            "model starts the request again."
        ),
        "cost": (
            "High for each request it takes, and rare: the stronger model costs more for the same words, and the "
            "first model's attempt is paid for too."
        ),
        "off": (
            "Off: the first model handles everything by itself. A request it can't finish ends with a plain "
            "“I didn't finish that” instead of being tried again."
        ),
    },
    "suggestions": {
        "name": "Suggested routines",
        "what": (
            "Console listens to the house. Every hour it checks at home whether the house heard something new (a "
            "door opened or someone came home, and a light was switched by hand right after); when it did, the cloud "
            "agent looks. Every Monday at 3 AM it reads how the house was used. It suggests up to 3 routines, each "
            "bringing several things together: a real automation, switched off, that shows as a suggestion in the "
            "chat and on your phone. Tapped twice, it runs by itself from then on."
        ),
        "cost": "Low: a short request in the hours the house heard something new, and one long one a week. Flash only, with thinking off.",
        "off": (
            "Off: the chat still has its suggestions, made at home for free. Only the routines the cloud agent "
            "writes stop arriving."
        ),
    },
    "style": {
        "name": "Weekly reply style",
        "what": (
            "Every Sunday morning the cloud agent rereads how each person writes to it and updates a note, so its "
            "replies keep matching them: short when you're short, casual when you're casual."
        ),
        "cost": (
            "Medium, once a week for each person with enough chat: one long request that reads up to 200 of their "
            "own messages."
        ),
        "off": "Off: the note it already has is still followed. It just isn't updated.",
    },
    "chips": {
        "name": "Suggestions and quick actions in chat",
        "what": (
            "Three things to tap in the chat, made on this box from what's on and how the house is used. The ones "
            "you keep using stay under the chat as quick actions."
        ),
        "cost": "Free. They're made at home with no AI, and a tap runs at home.",
        "off": "Off: the chat shows no suggestions and no quick actions. Nothing is forgotten; they're back when this is on.",
    },
}


# --- usage notifications (alerts.py) --------------------------------------------------------------

USAGE_TITLE_NEAR = "80% of this month's Console credits used"
USAGE_TITLE_OUT = "This month's Console credits are used up"


def usage_near(percent: int) -> str:
    return f"You've used {percent}% of this month's Console credits. [See where they went](/console)."


def usage_out(reset: datetime) -> str:
    day = f"{reset.strftime('%B')} {reset.day}"
    return (
        f"Console's cloud agent is paused until {day}. Your house still works at home. "
        "[See where the credits went](/console)."
    )


# --- Music Assistant in the sidebar (music_app.py, www/console-music-panel.js) ---------------------

MUSIC_PANEL_TITLE = "Music Assistant"
MUSIC_PANEL_WORDS = {
    "opening": "Opening Music Assistant…",
    "down": "Music Assistant isn't answering right now.",
    "failed": "Couldn't open Music Assistant:",
    "retry": "Try again",
    "link": "Music Assistant still has its own password. Sign in below once, then use your Home Assistant login from now on.",
    "link_button": "Use my Home Assistant login",
    "linking": "Connecting…",
    "sign_in_first": "Sign in to Music Assistant below first, then press this again.",
}
MUSIC_ADMINS_ONLY = "Only admins can open Music Assistant."
MUSIC_OPEN_FROM_SIDEBAR = "Open Music Assistant from Home Assistant's sidebar."
MUSIC_NOT_ANSWERING = "Music Assistant isn't answering."
MUSIC_NO_SETUP = "Music Assistant didn't start its Home Assistant setup."
MUSIC_SETUP_REFUSED = "Music Assistant didn't accept Home Assistant."
MUSIC_LOGIN_OFF = "Music Assistant connected to Home Assistant, but its Home Assistant login didn't turn on."


# --- nudges: what Console tells the phones without being asked (nudges.py) --------------------------

NUDGE_FIX = "Try to fix"
NUDGE_HOW = "Show me how"
NUDGE_BACK = "It's answering again. Nothing more to do."
NUDGE_GONE_TITLE = "That's sorted"
NUDGE_GONE = "It's answering again, so there's nothing to fix."
NUDGE_NO_AGENT = (
    "Console's cloud agent can't be used right now, so I can't look into it from here. Check that it has power and "
    "is on your Wi-Fi; Console settings says why the agent is paused."
)
NUDGE_NO_ANSWER = "I couldn't finish looking into that. Open the chat and ask me again."


def nudge_suggested_title(new: int) -> str:
    return "A routine your house could run" if new == 1 else f"{new} routines your house could run"


def nudge_suggested(names: list[str], waiting: int) -> str:
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    more = f" {waiting} are waiting in the chat." if waiting > len(names) else ""
    return f"From how your house is used: {listed}. Tap to try it once; nothing runs by itself until you say so.{more}"


def nudge_problem_title(problem: dict) -> str:
    if problem.get("kind") == "network":
        return f"{problem.get('count') or 'Several'} things dropped off at once"
    return f"{problem.get('name')} stopped answering"


def nudge_problem(problem: dict) -> str:
    minutes = int(problem.get("minutes") or 0)
    since = f" for {minutes} minutes" if minutes else ""
    where = f" in the {problem['area']}" if problem.get("area") else ""
    if problem.get("kind") == "network":
        return f"{problem.get('name')} all went quiet together{since}. That usually means the Wi-Fi or the router, not the things. I can look into it, or show you what to check."
    if problem.get("guarded"):
        return f"It hasn't answered{since}{where}. I don't touch locks, alarms or garage doors by myself: I can show you what to check."
    return f"It hasn't answered{since}{where}. I can try to bring it back, or show you how."


def nudge_back_title(name: str) -> str:
    return f"{name} is back"


def nudge_answer_title(name: str, fix: bool) -> str:
    return f"{name}: what I found" if fix else f"{name}: what to check"


def nudge_prompt(name: str, kind: str, fix: bool) -> str:
    """What the cloud agent is asked when someone presses a button on a problem's notification."""
    what = f"Several things stopped answering at once: {name}." if kind == "network" else f"“{name}” has stopped answering."
    skill = "wifi-diagnosis" if kind == "network" else "device-diagnosis"
    if fix:
        do = (
            "Fix what you can without anyone's hands (reload its integration, wake it, read it back) and change "
            "nothing else. Never touch a lock, alarm or garage door."
        )
        say = "what you found, what you did, and whether it answers now; if it needs hands, the exact steps"
    else:
        do = "Change nothing in the house."
        say = "the steps a person does by hand to bring it back, numbered, at most six, most likely first"
    return (
        f"{what} Follow the {skill} skill (get_skill name={skill}). {do} Reply in plain words for a phone "
        f"notification, under 90 words: {say}."
    )


SETUP_TITLE = "Setting up this house"


def setup_checklist(setup: dict, linked: bool, site: str | None) -> str:
    """The steps a new house goes through, as Home Assistant's notification shows them (Markdown)."""
    stage = int(setup.get("stage") or 0)
    tour = "finished" if setup.get("welcome") == "finished" else f"stage {stage} of 4 done" if stage else "not started"
    rows = [
        (linked, "This box is online and linked to your account"),
        (bool(setup.get("claude")), "Claude Code is connected to the house (say “set up my Console box” in Claude Code)"),
        (setup.get("welcome") == "finished", f"The tour with Claude: {tour}"),
        (int(setup.get("phones") or 0) > 0, "The Home Assistant app is on a phone, with Console's site as its server"),
        (int(setup.get("suggestions") or 0) > 0, "First ideas are waiting in the chat"),
    ]
    lines = [f"{'✅' if done else '⬜'} {words}" for done, words in rows]
    where = f"\n\nThe same steps, with the codes and links you need, are on [Console's site]({site}/_console/)." if site else ""
    return "\n".join(lines) + where + "\n\nThis note updates itself and goes away when the house is set up."

