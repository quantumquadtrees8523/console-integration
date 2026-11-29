"""Every sentence Console shows a household, in one place."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any


PANEL_TITLE = "Console settings"  # the page in Home Assistant's sidebar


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
    "Console's cloud agent is off: this house's Console data was erased here. Press Connect again in Console settings "
    "to turn it back on. You can still open the house through Console's site."
)

# The two wipes in Console settings → General (CON-69): what each erases, what happens after, what to do next.
WIPE_PAGE = {
    "type": "To go ahead, type",
    "erase": (
        "Erases what Console and Sunrise keep on this box: everyone's chat history, the agents' notes (Sunrise's "
        "memory, its history and any skills you edited), learned sentences, this month's counts, and the cloud-agent "
        "key and plan. Your devices, dashboards, automations and Home Assistant itself are not touched. Afterwards "
        "you can still open this house through Console's site, but Console's cloud agent, usage details and reports "
        "to Surya stay off until you press Connect again here."
    ),
    "erased": (
        "Erased. Console and Sunrise have started again with nothing remembered. You can still open this house through "
        "Console's site. Console's cloud agent stays off until you press Connect again."
    ),
    "factory": (
        "Erases everything in Home Assistant on this box: every device, room, dashboard, automation, user and setting, "
        "and all of Console's and Sunrise's data. Home Assistant restarts as a new install and asks for a new account. "
        "Only the integrations installed through HACS or by hand (so Sunrise and Console can be set up again) and the "
        "backups folder are kept. This can't be undone."
    ),
    "factory_after": (
        "Afterwards this house can't be reached through Console's site, even if the site still shows its hub as "
        "connected: the hub's sign-in to Home Assistant is erased too. Setting the box up again needs someone at a "
        "computer at home: make the new account, give the hub a new Home Assistant token, sign HACS in again, then "
        "add Sunrise and Console. Tell Surya before you do this, so he can help."
    ),
    "factory_done": (
        "Home Assistant is restarting as a new install, and this page will stop answering. To use Console again, the "
        "box has to be set up again at home: a new account, the hub's token, HACS, Sunrise and Console."
    ),
    "relink": (
        "This house's Console data was erased here, so it has been turning down the cloud-agent key Console's relay "
        "offers. You can still open the house through Console's site. Connecting again lets the relay hand it a key "
        "the next time it checks in (within two hours, or sooner if Console's operator asks)."
    ),
    "relinked": "Connected again. The cloud agent comes back when the relay next checks in.",
}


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
SWITCH_ADMIN_ONLY = "Only a Home Assistant administrator can change Console's switches for this house."
SWITCHES_PAGE = {  # Console settings → General → Off switches (CON-54)
    "admin_only": "Only a Home Assistant administrator can turn these on or off.",
    "where": (
        "Both are also switches in Home Assistant, for an administrator's automations. Assist and voice "
        "speakers can't change them."
    ),
}
# Console settings: the words the page needs even when Console doesn't answer (they reach it with the panel
# itself), and the short version a member sees (CON-58). A member isn't shown builder tooling: no terminal
# commands, entity ids, raw errors or the exact bytes that are sent.
SETTINGS_PAGE = {
    "didnt_answer_title": "Console didn't answer",
    "didnt_answer": (
        "Console settings couldn't load just now. Try again in a minute. If it keeps happening, tap the bug "
        "button at the top to tell Surya."
    ),
    "failed": "That didn't work, and nothing changed. Try again in a moment.",
    "admin_only": "Only a Home Assistant administrator can do that.",
    "member_home": "The Home dashboard has the chat, then the house's lights, speakers and everything else.",
    "member_site": "Open this house from away from home through Console's site.",
    "member_cloud_agent": (
        "When the cloud agent is paused or out of reach, your house still works: lights, routines and plain "
        "commands run at home."
    ),
    "member_sent_out": (
        "Once in a while Console sends Console's relay this house's totals for the month (how many requests, how "
        "they were answered, the credits used) and a count of what kind of thing each request was, from a fixed "
        "list. Never messages, device names, rooms, people or times of day. A Home Assistant administrator can "
        "see exactly what is sent, on this page."
    ),
    "member_note": "A note the agents keep about this house.",
    "member_notes": "What Console's agent has written down about this house and what you prefer. Kept on this box only.",
    "member_support": (
        "While support mode is on, Console's operator can open this house through Console's site to help, including "
        "the chat history kept on this box. A Home Assistant administrator turns it on, and it turns itself off "
        "after 7 days. Everything the operator opens is listed here."
    ),
    "names_member": {  # where the Plan tab names Claude, a member reads this instead
        "other_agent": "Another AI agent",
        "other_agents": "Other AI agents",
        "claude": "Other AI agents",
        "support": "Console's operator, or another AI agent while it was on",
    },
}
PRESENCE = {"home": "Home", "not_home": "Away"}
PRESENCE_UNKNOWN = "Not known"


def presence_name(state: str) -> str:
    """Where Home Assistant thinks a person is, in words: home, away, a zone's own name, or not known."""
    if state in PRESENCE:
        return PRESENCE[state]
    if state in ("unknown", "unavailable", ""):
        return PRESENCE_UNKNOWN
    return state  # a zone the household named (Work, School)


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


# --- suggestions and quick actions (suggestions.py) -------------------------------------------------

SUGGESTIONS_ON_TITLE = "Suggested routines are on"
SUGGESTIONS_ON = (
    "Console now listens to the house. Every hour its cloud agent checks what the house heard (a door opened, then "
    "someone switched a light), and every Monday at 3 AM it looks at how your house is used, and suggests a few "
    "routines in the chat. A suggestion stays off until it's been tapped twice; then it runs by itself. Every run "
    "uses some of this month's credits, the hourly ones too: see what they used in [Console settings](/console), "
    "under Where it went. Turn it off any time under AI features."
)
SUGGESTIONS_COST = (
    "Every run uses some of this month's credits: a little each hour, more on Mondays. None runs while three "
    "suggested routines are waiting. The Plan tab shows what they used, under Where it went."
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
            "Console listens to the house. Every hour the cloud agent checks what the house heard (a door opened or "
            "someone came home, and a light was switched by hand right after), and every Monday at 3 AM it reads "
            "how the house was used. It suggests up to 3 routines: each is a real automation, switched off, that "
            "shows as a suggestion in the chat. Tapped twice, it runs by itself from then on."
        ),
        "cost": "Medium: a short request every hour, and one long one a week. Flash only, with thinking off.",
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
    "reports": {
        "name": "Complaints and feature requests to Surya",
        "what": (
            "When you tell the cloud agent one of its replies was wrong, it asks what went wrong and writes it up for "
            "Surya, who makes Console: your words, what you asked, its reply, the steps it took and what the things "
            "it used showed at the time. When you wish Console did something, it writes that up in a sentence or "
            "two. You see exactly what would be sent, and nothing goes unless you tap Send."
        ),
        "cost": "Low: a short reply or two in the chat, like any other request.",
        "off": "Off: the agent doesn't offer to write anything up, and nothing can be sent from the chat.",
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


# --- usage details (metrics.py): what each counted thing is called, the weekly story, the page ------

# Every counted thing has a plain name here: the story is built from these and nothing else, and the page
# lists them. A thing with no name can't be registered (tests/test_metrics.py).
METRIC_NAMES = {
    "features": {
        "agent": "the cloud agent",
        "pro": "the stronger model",
        "suggestions": "suggested routines",
        "style": "weekly reply style",
        "chips": "suggestions and quick actions",
        "reports": "complaints and feature requests",
    },
    "tools": {
        "house_map": "reading the house",
        "act": "switching things",
        "audit": "the house audit",
        "diagnose_device": "device diagnosis",
        "fix_device": "device fixes",
        "registry_edit": "renaming and tidying",
        "discovered": "adding found devices",
        "changes": "the change list",
        "routine": "routines",
        "undo": "undo",
        "backup": "checkpoints",
        "update": "integration updates",
        "network_check": "the network check",
        "usage": "house usage",
        "list_skills": "the skill list",
        "get_skill": "reading a skill",
        "skill_update": "editing skills",
        "memory_list": "the memory list",
        "memory_read": "reading memory",
        "memory_write": "writing memory",
        "memory_delete": "deleting memory",
        "behavior_log": "the behavior history",
        "behavior_revert": "reverting behavior",
        "log_run": "run logs",
        "music": "music",
        "dashboard": "dashboards",
        "about": "facts about Console",
        "chat_history": "chat history",
        "console_handoff": "handing off to Claude Code",
        "console_escalate": "asking the stronger model",
        "console_report": "drafting a report",
        "assist_intent": "Home Assistant's own tools",
        "other": "other tools",
        "unregistered": "unregistered tools",
    },
    "skills": {
        "add-a-device": "add a device",
        "build-a-skill": "build a skill",
        "custom-cards": "custom cards",
        "device-diagnosis": "device diagnosis",
        "explain": "explain",
        "improve-home": "improve home",
        "learn-the-house": "learn the house",
        "match-my-style": "match my style",
        "music-assistant": "music assistant",
        "routines": "routines",
        "self-knowledge": "self knowledge",
        "undo": "undo",
        "welcome": "welcome",
        "wifi-diagnosis": "wifi diagnosis",
        "own": "the household's own skills",
    },
    "agents": {
        "cloud_agent": "Console's cloud agent",
        "assist_local": "Home Assistant's own agent at home",
        "connector": "Claude and other agents through the connector",
        "support": "agents in support mode",
        "taps": "taps on suggestions",
    },
    "surfaces": {
        "chat": "the chat card",
        "voice": "voice",
        "assist": "Assist in the app",
        "suggestions": "the suggested routines run",
        "style": "the reply style run",
        "automations": "automations and scripts",
        "suggestion_taps": "suggestion taps",
        "claude": "the connector",
        "support": "support mode",
    },
    "screens": {
        "chat_card": "the chat card",
        "settings_plan": "the Plan tab",
        "settings_knows": "the What the house knows tab",
        "settings_features": "the AI features tab",
        "settings_general": "the General tab",
        "music_panel": "the Music Assistant page",
    },
}

# The story's sentences. Only these words, the names above, dates and numbers can be in a story
# (metrics.scrub refuses anything else before it is sent).
STORY = {
    "nothing": "From {start} to {end} this house made no requests.",
    "requests": "From {start} to {end} this house made {turns} requests: {ok} done, {failed} not done.",
    "agents": "Answered by: {list}.",
    "surfaces": "Asked from: {list}.",
    "features": "AI features used: {list}.",
    "tools": "Tools used most: {list}.",
    "skills": "Skills read: {list}.",
    "screens": "Screens opened: {list}.",
    "taps": "Suggestions were tapped {taps} times and {promoted} became quick actions.",
    "never": "Never used in this window: {list}.",
    "never_count": "{unused} of {all} {kind} were never used.",
    "failed": "Failed or not confirmed more than once: {list}.",
    "item": "{name} ({count})",
    "failed_item": "{name} ({bad} of {all})",
    "kinds": {"tools": "tools", "skills": "skills"},
}

METRICS_PAGE = {
    "title": "Usage details",
    "about": (
        "So Console's maker can see what gets used and what doesn't in each house, this box counts how often "
        "each feature, tool, skill and screen is used each day, whether it worked, which model tier answered "
        "and roughly how long it took. Counts only: nothing you say, no device, room or person's name, and no "
        "time of day. The names are from fixed lists that are part of Console, so a word of yours can't get in."
    ),
    "story": "The summary in words, written on this box from the counts below and nothing else:",
    "exact": "This is exactly what is sent, byte for byte, the next time Console's relay asks:",
    "unlike": (
        "Unlike the labels above, these counts are kept for this house, by day, where Console's operator can "
        "read them."
    ),
    "on": "Usage details: on",
    "off": "Usage details: off",
    "off_means": (
        "Off: this box stops counting these and sends none, and Console's relay deletes the ones it has for "
        "this house. This month's totals above are still sent."
    ),
    "turn_off": "Turn usage details off",
    "turn_on": "Turn usage details on",
    "held": "The check on this report failed, so nothing is being sent. That is a fault in Console, not in your house.",
    "erase": "Erasing Console's data (General) erases these counts here and at the relay.",
}


# --- reports to Console's maker (reports.py): what a household sees before and after sending one ---------

# The parts of a report's text, which the household reads in the preview exactly as Surya will.
REPORT = {
    "complaint_title": "Complaint",
    "feature_title": "Feature request",
    "bug_title": "Bug",
    "no_note": "(Nothing written.)",
    "page": "Page",
    "versions": "Versions",
    "errors": "Console's recent errors, without message text",
    "no_errors": "None since Home Assistant started.",
    "request": "The request, in their words",
    "house_now": "The house now, which they chose to add",
    "what_went_wrong": "What went wrong, in their words",
    "asked": "What was asked",
    "reply": "Console's reply",
    "steps": "The agent's steps",
    "house": "The house when the reply was given",
    "route": "Route",
    "none": "not installed",
    "no_steps": "No steps were kept with this reply.",
    "no_house": "The reply didn't touch or read any device.",
}

# What the chat card shows around a draft.
REPORT_CARD = {
    "heading": "This is exactly what will be sent to Surya:",
    "send": "Send",
    "dont": "Don't send",
    "sending": "Sending…",
    "dropped": "Not sent.",
    "title": "Title",
    "up": "Good reply",
    "down": "Bad reply",
    "bug": "Report a problem with this page",
    "bug_what": "What went wrong? (optional)",
    "preview": "See what will be sent",
    "cancel": "Cancel",
    "close": "Close",
}

# Console's question when a reply gets a thumbs down: the start of the complaint thread.
COMPLAINT_ASK = (
    "Sorry that wasn't right. What went wrong? Tell me in a few words and I'll write it up for Surya, who makes "
    "Console. You'll see exactly what would be sent, and nothing goes unless you tap Send."
)


def report_sent(ref: str | None) -> str:
    return f"Sent to Surya{f' ({ref})' if ref else ''}. Thanks for telling him."


_NOT_SENT = "It wasn't sent"
REPORT_NOT_SENT = {
    "not_configured": f"{_NOT_SENT}: Console's relay isn't set up to take reports yet. Try again another day.",
    "not_offered": f"{_NOT_SENT}: this house hasn't heard from Console's relay lately. Try again in a while.",
    "bad_token": f"{_NOT_SENT}: this house hasn't heard from Console's relay lately. Try again in a while.",
    "too_many": f"{_NOT_SENT}: this house has sent a lot of reports in the last hour. Try again later.",
    "too_big": f"{_NOT_SENT}: it's too long.",
    "not_json": f"{_NOT_SENT}: Console made it wrong. That's a fault in Console, not in your house.",
    "schema": f"{_NOT_SENT}: Console made it wrong. That's a fault in Console, not in your house.",
    "linear": f"{_NOT_SENT}: the place reports go didn't take it. Try again later.",
    "cloud_off": f"{_NOT_SENT}: cloud access is turned off for this house.",
    "unlinked": f"{_NOT_SENT}: this house isn't connected to Console.",
    "unreachable": f"{_NOT_SENT}: Console's relay didn't answer. Try again in a moment.",
    "relay": f"{_NOT_SENT}: Console's relay didn't take it. Try again later.",
}
REPORT_GONE = "That report isn't here any more."
