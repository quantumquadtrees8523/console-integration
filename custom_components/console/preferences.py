"""What people change about Console by asking it: the `settings` tool.

"Think harder", "don't buzz my phone after nine", "stop suggesting routines": the person says it and Console
changes itself (PRINCIPLES.md, "Console can change itself when asked"). The same settings are in Console
settings, so asking and tapping always agree.

Three things are never here, because the chat could not undo them for the person or because they decide who
is let in: the off switches (switch.py), the chat's own switch under AI features, and support mode.
Only an administrator's request changes anything.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from . import features, wording
from .const import EFFORT_FULL, EFFORT_HIGH, MODEL_FLASH, MODEL_PRO

THINKING, QUIET = "thinking", "quiet_hours"
# How hard Console thinks about anything that isn't a plain command: the model it starts on, and its effort.
# Plain commands never think (router.py), whatever this says.
LEVELS = {"usual": (MODEL_FLASH, EFFORT_FULL), "more": (MODEL_FLASH, EFFORT_HIGH), "most": (MODEL_PRO, EFFORT_HIGH)}
# The settings that are an AI feature's own switch, by the name a person would use.
SWITCHES = {
    "stronger_model": features.PRO,
    "suggested_routines": features.WEEKLY,
    "reply_style": features.STYLE,
    "chat_suggestions": features.CHIPS,
}
_HOURS = re.compile(r"^\s*(\d{1,2}):?(\d{2})?\s*(?:-|to|–)\s*(\d{1,2}):?(\d{2})?\s*$")


class Refused(ValueError):
    """Not a change that can be made; the words are for the person."""


@dataclass(frozen=True)
class Change:
    setting: str
    was: str
    now: str


def level(data) -> str:
    kept = (data.data.get("preferences") or {}).get(THINKING)
    return kept if kept in LEVELS else "usual"


def thinking(data) -> tuple[str, str]:
    """The model a request that needs thought starts on, and how much it thinks. With the stronger model
    switched off under AI features, "most" is as far as the first model goes."""
    model, effort = LEVELS[level(data)]
    return (MODEL_FLASH, effort) if model == MODEL_PRO and not data.feature(features.PRO) else (model, effort)


def _quiet(data) -> str:
    start, end = data.nudges.state["quiet"]
    return "off" if start == end else f"{start}-{end}"


def value(data, setting: str) -> str:
    if setting == THINKING:
        return level(data)
    if setting == QUIET:
        return _quiet(data)
    return "on" if features.is_on(data, SWITCHES[setting]) else "off"


def listing(data) -> list[dict[str, Any]]:
    """Every setting that can be changed by asking: its value now, its choices and what they mean."""
    return [{"setting": key, "now": value(data, key)} | words for key, words in wording.SETTINGS.items()]


def _clock(hour: str, minute: str | None) -> str:
    if int(hour) > 23 or int(minute or 0) > 59:
        raise Refused(wording.SETTINGS_HOURS)
    return f"{int(hour):02d}:{int(minute or 0):02d}"


def change(data, setting: str, wanted: str) -> Change:
    """Change one setting. Raises Refused, in words, for one that can't be changed here."""
    if setting not in wording.SETTINGS:
        raise Refused(wording.settings_unknown(setting))
    wanted, was = str(wanted).strip().lower(), value(data, setting)
    if setting == THINKING:
        if wanted not in LEVELS:
            raise Refused(wording.SETTINGS_LEVELS)
        if wanted == "most" and not data.feature(features.PRO):
            raise Refused(wording.SETTINGS_NO_STRONGER)
        data.data.setdefault("preferences", {})[THINKING] = wanted
        data.changed()
    elif setting == QUIET:
        if wanted == "off":
            start = end = "00:00"
        elif match := _HOURS.match(wanted):
            start, end = _clock(match[1], match[2]), _clock(match[3], match[4])
        else:
            raise Refused(wording.SETTINGS_HOURS)
        data.nudges.set_quiet(start, end)
    else:
        if wanted not in ("on", "off"):
            raise Refused(wording.SETTINGS_ON_OFF)
        features.set_on(data, SWITCHES[setting], wanted == "on")
    return Change(setting, was, value(data, setting))
