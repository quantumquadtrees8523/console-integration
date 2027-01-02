"""Where a turn goes, and what it's counted as.

1. Home Assistant's own agent (built-in and learned sentences): free, on the home network.
2. Flash with thinking off, for a plain device command.
3. Flash for everything else, with a little thinking only when the request needs it.
4. Pro, only after Flash fails or hands a hard case up.
"""

from __future__ import annotations

import re

from .const import CATEGORIES, EFFORT_FAST, EFFORT_FULL, ROUTE_FAST, ROUTE_FULL

_COMMAND = re.compile(
    r"^(please\s+)?(turn|switch|set|dim|brighten|raise|lower|open|close|play|pause|resume|stop|skip|mute|"
    r"unmute|start|lock|unlock|activate|run|toggle|make|put)\b",
    re.IGNORECASE,
)
_NOT_PLAIN = re.compile(
    r"\b(dashboard|automation|routine|schedule|every|whenever|when|if|why|how|what|which|rename|create|add|"
    r"remove|delete|set up|setup|install|fix|diagnose|remember|forget|help|explain|tomorrow|tonight at|"
    r"minutes?|hours?|sunset|sunrise)\b",
    re.IGNORECASE,
)


def plain_command(text: str) -> bool:
    """A short imperative about a device ("turn off the desk lamp", "play jazz in the kitchen")."""
    text = text.strip()
    return len(text.split()) <= 12 and bool(_COMMAND.match(text)) and not _NOT_PLAIN.search(text)


# Work worth a pause: arranging things, finding out why, weighing up. Asking what is on isn't.
_THOUGHT = re.compile(
    r"\b(automat\w*|routines?|schedul\w*|every|whenever|if|unless|until|why|how come|how (?:do|can|should|would)|fix|broken?|diagnos\w*|"
    r"offline|wrong|not working|(?:doesn|isn|won|don)['’]?t|plan|design|dashboards?|set ?up|install|compare|figure|suggest\w*|recommend\w*|"
    r"should|best|better|explain|instead|ideas?|improve|when (?!did|was|is|will|does))\b",
    re.IGNORECASE,
)


# Remembering something, or a job with a guide of its own (set-up, a tour): following one takes a little thinking.
_BY_THE_BOOK = re.compile(
    r"\b(remember|forget|notes?|memor\w+|prefer\w*|always|never|skills?|guides?|learn\w*|welcome|show me around|tour|get(?:ting)? started|set ?up|setting up|"
    r"walk me|onboard\w*|like|love|hate|help)\b",
    re.IGNORECASE,
)
# Once a chat has used any tool but these, what comes next in it is rarely a quick question.
PLAIN_TOOLS = frozenset({"act", "house_map", "describe", "music", "app", "memory_read", "how_to", "GetDateTime", "GetLiveContext"})


def by_the_book(text: str) -> bool:
    return bool(_BY_THE_BOOK.search(text))


def needs_thought(text: str) -> bool:
    return len(text.split()) > 25 or bool(_THOUGHT.search(text))


# What to say first when the answer will take a while (wording.FIRST_WORDS). The first kind that fits: a smoke alarm is
# never a "good question", and only what was put as a question is.
_ASKED = tuple((kind, re.compile(words, re.IGNORECASE)) for kind, words in (
    ("urgent", r"\b(?:smoke|smell\w*|(?:fire|house|burglar) alarm|alarms? (?:is|are|was|went|keeps?|going|sounding)|on fire|a fire(?! ?(?:place|pit|stick|tv))|"
               r"carbon monoxide|leak\w*|flood\w*|burglars?|intruders?|break-?ins?|broke in|emergency|hurt|fell(?! asleep)|fallen)\b"),
    ("trouble", r"\b(?:fix|broken?|diagnos\w*|offline|wrong|not working|stopped working|unavailable|(?:doesn|isn|won|didn|aren)'?t|keeps)\b"),
    ("question", r"\b(?:why|how come|how (?:do|can|should|would|could|does)|should (?:i|we)|(?:is|would) it (?:be )?(?:better|worth)|"
                 r"what(?:'s| is| are) the (?:best|difference))\b"),
    ("make", r"\b(?:automat\w*|routines?|schedul\w*|every|whenever|when (?:i|we|it|the|someone|somebody|anyone|everyone)|dashboards?|plan|design|"
             r"set ?up|install|create|add|build|suggest\w*|recommend\w*|ideas?)\b"),
    ("look", r"^(?:(?:hey|ok|okay|so|and|console)[, ]+)*(?:(?:can you |could you )?(?:tell me|check|look|find|see) ?)?"
             r"(?:what|which|who|where|when|how|if|whether|is|are|was|were|did|does|has|any|do (?:i|we|you))\b|^(?:can you |could you )?(?:check|look)\b"),
))  # fmt: skip
# Words an English sentence has and its neighbours don't. The first words are English, so nobody else gets them.
_ENGLISH = re.compile(
    r"\b(?:the|my|what|which|why|how|when|where|who|are|does|did|can|could|would|should|you|your|this|that|there|it|please|turn|make|"
    r"show|tell|give|find|check|look|have|has|any|every|everything|lights?|and|with|from|for|off|up|some|create|add|build|dim|play|leave|smell|smoke|hurt|fell)\b",
    re.IGNORECASE,
)


def first_words(text: str) -> str | None:
    """Which first words fit what somebody asked, or None: it doesn't read as English."""
    text = text.replace("’", "'")
    if not _ENGLISH.search(text) or sum(c.isalpha() and not c.isascii() for c in text) * 5 > len(text):
        return None
    return next((kind for kind, words in _ASKED if words.search(text)), "do")


def first_route(text: str) -> tuple[str, str]:
    """The route and thinking effort for a turn the local agent didn't take."""
    return (ROUTE_FAST, EFFORT_FAST) if plain_command(text) else (ROUTE_FULL, EFFORT_FULL)


# --- labels ----------------------------------------------------------------------------------------

_CONTROL_INTENTS = ("TurnOn", "TurnOff", "Toggle", "Set", "Media", "Vacuum", "Open", "Close", "Lock", "Unlock",
                    "StartTimer", "CancelTimer", "Pause", "Unpause", "Volume", "Lawn", "Fan", "Climate")  # fmt: skip
_STATUS_INTENTS = ("GetState", "GetWeather", "GetCurrent", "GetTemperature", "TimerStatus", "Nevermind")


def category_for_intent(intent_name: str | None) -> str:
    """A local turn's label, from the intent Home Assistant matched."""
    name = intent_name or ""
    if any(part in name for part in _STATUS_INTENTS):
        return "status"
    if any(part in name for part in _CONTROL_INTENTS):
        return "control"
    return "other"


_TOOL_CATEGORY = {
    "act": "control",
    "routine": "customization",
    "dashboard": "customization",
    "registry_edit": "customization",
    "skill_update": "customization",
    "settings": "customization",
    "connect": "setup",
    "memory_write": "customization",
    "diagnose_device": "troubleshooting",
    "fix_device": "troubleshooting",
    "network_check": "troubleshooting",
    "audit": "troubleshooting",
    "house_map": "status",
    "describe": "status",
    "changes": "status",
    "usage": "status",
    "memory_read": "status",
    "memory_list": "status",
    "timings": "status",
}
_ORDER = ("setup", "troubleshooting", "customization", "control", "status", "other")
_SETUP_SKILLS = ("welcome", "add-a-device", "learn-the-house", "install", "onboard")


def category_for_tools(calls: list[tuple[str, dict]]) -> str:
    """A label from the tools a turn used (name, arguments): the strongest one wins."""
    found = set()
    for name, args in calls:
        name = name.rsplit("__", 1)[-1]
        if name == "get_skill":
            skill = str((args or {}).get("name") or "")
            found.add("setup" if any(s in skill for s in _SETUP_SKILLS) else "other")
        elif name.startswith("Hass"):
            found.add(category_for_intent(name))
        else:
            found.add(_TOOL_CATEGORY.get(name, "other"))
    return next((c for c in _ORDER if c in found), "other")


_LABEL = re.compile(r"\s*\[\[(" + "|".join(CATEGORIES) + r")\]\]\s*$", re.IGNORECASE)


def split_label(reply: str) -> tuple[str, str | None]:
    """The reply without its trailing [[label]], and the label if the model gave one."""
    found = _LABEL.search(reply or "")
    if not found:
        return (reply or "").strip(), None
    return reply[: found.start()].strip(), found.group(1).lower()
