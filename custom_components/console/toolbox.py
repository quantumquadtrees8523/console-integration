"""Which tools a request takes to the model. Every tool's description is read by the model on every call, so a
request takes the few that most need, and the rest by kind: from its own words (no model), from what this
chat already used, or when the model asks (`more_tools`), in time for its next call.

A tool this file doesn't know (Home Assistant's own, another integration's) always goes along.
"""

from __future__ import annotations

import re

MORE = "more_tools"
GROUPS: dict[str, tuple[str, ...]] = {
    "routines": ("routine", "changes", "undo", "backup"),
    "devices": ("diagnose_device", "fix_device", "network_check", "audit", "discovered", "registry_edit", "connect", "changes", "undo", "backup"),
    "dashboards": ("dashboard",),
    "console": ("settings", "about", "chat_history", "usage", "update", "timings", "connect"),
    "notes_and_skills": ("get_skill", "list_skills", "skill_update", "memory_list", "memory_write", "memory_delete", "behavior_log", "behavior_revert", "log_run"),
    "rules": ("house_rules",),
    "websites": ("browse",),
    "apps": ("phone",),  # a maker's app, on the house's own phone (phone.py)
    "search": ("search",),  # looking something up on the web (search.py): quick, and no browser
    "keys": ("vault", "connect"),  # the house's keys and passwords (vault.py)
}
ALL = frozenset(GROUPS)
_GROUPED = {name for names in GROUPS.values() for name in names}
_WORDS = {
    "routines": r"automat\w*|routines?|schedul\w*|every|each|whenever|when|if|unless|until|after|before|at \d|sunset|sunrise|sundown|tonight|tomorrow|remind\w*|undo|put back|changed?|backup|checkpoint",
    "devices": r"fix|broken?|offline|unavailable|wrong|not (?:work|respond|connect)\w*|n[o']t work\w*|stopped|slow|wi-?fi|network|router|signal|batter\w+|add|new|found|discover\w*|pair\w*|connect\w*|link|rename|call(?:ed)?|name|move[ds]?|rooms?|remove|delete|set ?up|install\w*|download\w*|add-?ons?|problems?|why|undo|check",
    "dashboards": r"dashboards?|screens?|cards?|tabs?|graphs?|charts?|maps?",
    "console": r"console|yourself|you|your|settings?|think\w*|quiet|credits?|plan|spen[dt]\w*|cost\w*|usage|used?|updat\w+|version|connect\w*|sign ?in|phone|earlier|said|told|slow|fast\w*|latency|long",
    "notes_and_skills": r"remember|forget|notes?|memor\w+|prefer\w*|always|never|skills?|learn\w*|welcome|show me around|tour|get(?:ting)? started|set ?up|setting up|walk me|onboard\w*|like|love|hate|help",
    "rules": r"rules?|only (?:i|me|my\w*|we|us|admins?|administrators?|adults?|grown)|nobody|no ?one|any(?:one|body)|every(?:one|body)|kids?|child\w*|guests?|allow\w*|permission|permit\w*|let|may|limits|mine",
    "websites": r"web\s?sites?|web|pages?|sites?|online|internet|browsers?|brows\w+|google|look(?:ing)? (?:it |this |that |them )?up|search\w*|find out|order\w*|deliver\w*|book\w*|reserv\w*|appointments?|tickets?|flights?|hotels?|restaurants?|tables?|buy|price[sd]?|cheap\w*|shop\w*|stores?|open(?:ing)? (?:hours|times?)|forms?|fill (?:in|out)|log ?in|sign(?:ed)?.?(?:in|ins)|news|scores?|reviews?|recipes?|\w+\.(?:com|org|net|gov|edu|io|co|uk)",
    "apps": r"apps?|android|play store",
    "search": r"search\w*|look(?:ing|ed)? (?:it |this |that |them |something |things )?up|find (?:me|us|out)|what else|ideas?|suggest\w*|recommend\w*|best|better|compar\w+|versus|vs|reviews?|news|recipes?|how (?:do|does|can|could|should|to|much|many|long)|works? with|compatible|worth|web|online|internet|google|prices?|cheap\w*|latest|newest|open(?:ing)? (?:hours|times?)|near(?:by| me| us)|who (?:is|was|won|makes)|what(?:'s| is| are| was) (?:a|an|the)\b",
    "keys": r"keys?|passwords?|pass ?codes?|tokens?|log-?ins?|credentials?|secrets?|api|accounts?|sign(?:ed|ing)? ?(?:in|up)|connect\w*|link|set ?up|vault|roll|rotat\w+",
}
_FIND = {group: re.compile(rf"\b(?:{words})\b", re.IGNORECASE) for group, words in _WORDS.items()}

# A screen in the chat (screens.py; owner, 2026-12-30), one block: it comes out with the devices' tools, with Console's
# own, and with the welcome's, and talk of a password, a key or options brings Console's own out.
for _group in ("devices", "console", "notes_and_skills"):
    GROUPS[_group] += ("screen",)
_GROUPED.add("screen")
_FIND["console"] = re.compile(rf"\b(?:{_WORDS['console']}|passwords?|keys?|options?|log ?in)\b", re.IGNORECASE)


def for_text(text: str) -> set[str]:
    """The kinds of tool a request's own words call for."""
    return {group for group, found in _FIND.items() if found.search(text)}


def of_tool(name: str) -> set[str]:
    """What using this tool means will be needed next. A skill may use anything."""
    if name == "get_skill":
        return set(ALL)
    return {next(group for group, names in GROUPS.items() if name in names)} if name in _GROUPED else set()


def offered(name: str, groups: set[str]) -> bool:
    if name == MORE:
        return groups != ALL
    return name not in _GROUPED or any(name in GROUPS[group] for group in groups)


_SKILLS = re.compile(r"\n\nSkills \(get_skill name=\.\.\.\):\n.*?(?=\n\nMemory \(memory_read name=\.\.\.\):)", re.DOTALL)


def instructions(system: str, groups: set[str]) -> str:
    """The instructions without the index of skills, for a request that isn't offered them."""
    return system if "notes_and_skills" in groups else _SKILLS.sub("", system)
