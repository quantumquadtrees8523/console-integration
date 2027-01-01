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
from .const import EFFORT_FAST, EFFORT_FULL, EFFORT_HIGH, EFFORT_MEDIUM, FAMILIES, GLM_FLASH, MODEL_FLASH, MODEL_GPT_OSS, MODEL_NAMES, MODEL_NEMOTRON, MUST_THINK

THINKING, QUIET, BRAIN, ACTING = "thinking", "quiet_hours", "models", "acting"
# How hard Console thinks about anything that isn't a plain command: the model it starts on, and its effort.
# Plain commands never think (router.py), whatever this says.
LEVELS = {"usual": (0, EFFORT_FULL), "more": (0, EFFORT_HIGH), "most": (1, EFFORT_HIGH)}  # 0 the quick model, 1 the stronger
# What Console does without a yes while it uses a website or an app (owner, 2026-12-29: "there should be a setting for low
# risk, high risk, and full auto"), by the kinds in page.js. "always" is in none of them: money, locks, garage doors,
# gates, alarms and heat wait for a yes whatever this says (PRINCIPLES.md).
ALONE = {
    "low": frozenset({"free", "low"}),
    "high": frozenset({"free", "low", "usual"}),
    "full": frozenset({"free", "low", "usual", "serious", "unsure"}),
}
# What an administrator can pick at the top of the chat, for their own chats and calls (owner, 2026-12-24: "a model picker on
# the chat screen with the last model i picked being the current default ... thinking levels as well").
PICKS = (MODEL_FLASH, MODEL_GPT_OSS, MODEL_NEMOTRON, GLM_FLASH)
AUTO = "auto"  # Console decides how much to think, request by request
EFFORTS = (AUTO, EFFORT_FAST, EFFORT_FULL, EFFORT_MEDIUM, EFFORT_HIGH)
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


def acting(data) -> str:
    kept = (data.data.get("preferences") or {}).get(ACTING)
    return kept if kept in ALONE else "low"


def alone(data) -> frozenset[str]:
    """The kinds of button Console may press by itself, in a browser or an app."""
    return ALONE[acting(data)]


def family(data) -> str:
    """Whose models this house runs on: DeepSeek's or GLM's."""
    kept = (data.data.get("preferences") or {}).get(BRAIN)
    return kept if kept in FAMILIES else next(iter(FAMILIES))


def models(data) -> tuple[str, str]:
    """This house's quick model and its stronger one."""
    return FAMILIES[family(data)]


def spare(data) -> str:
    """The other family's quick model, for when this house's own can't be reached."""
    return next(quick for name, (quick, _) in FAMILIES.items() if name != family(data))


def thinking(data) -> tuple[str, str]:
    """The model a request that needs thought starts on, and how much it thinks. With the stronger model
    switched off under AI features, "most" is as far as the first model goes."""
    which, effort = LEVELS[level(data)]
    return models(data)[which if data.feature(features.PRO) else 0], effort


def efforts(model: str) -> list[str]:
    return [e for e in EFFORTS if e != EFFORT_FAST or model not in MUST_THINK]


def picked(data, user_id: str | None) -> tuple[str, str] | None:
    """The model and thinking this person picked for their chats, or None: as the house is set."""
    kept = (data.data.get("picks") or {}).get(user_id) or {}
    model, effort = kept.get("model"), kept.get("effort")
    return (model, effort) if model in PICKS and effort in efforts(model) else None


def pick(data, user_id: str, model: str, effort: str) -> None:
    """Keep what somebody picked. The house's own model with nothing said about thinking is no pick at all."""
    if model not in PICKS or effort not in EFFORTS:
        raise Refused(wording.PICK_UNKNOWN)
    if effort not in efforts(model):
        effort = AUTO
    kept = data.data.setdefault("picks", {})
    if (model, effort) == (models(data)[0], AUTO):
        kept.pop(user_id, None)
    else:
        kept[user_id] = {"model": model, "effort": effort}
    data.changed()


def picker(data, user_id: str) -> dict[str, Any]:
    """What the picker shows."""
    model, effort = picked(data, user_id) or (models(data)[0], AUTO)
    rows = []
    for one in PICKS:
        short, about = wording.PICK_MODELS[MODEL_NAMES[one]]
        rows.append({"id": one, "name": MODEL_NAMES[one], "short": short, "about": about, "efforts": efforts(one)})
    return {"model": model, "effort": effort, "models": rows, "thinking": [{"id": e, "name": wording.PICK_THINKING[e]} for e in EFFORTS], "note": wording.PICK_NOTE}


def _quiet(data) -> str:
    start, end = data.nudges.state["quiet"]
    return "off" if start == end else f"{start}-{end}"


def value(data, setting: str) -> str:
    if setting == THINKING:
        return level(data)
    if setting == ACTING:
        return acting(data)
    if setting == QUIET:
        return _quiet(data)
    if setting == BRAIN:
        return family(data)
    return "on" if features.is_on(data, SWITCHES[setting]) else "off"


def listing(data) -> list[dict[str, Any]]:
    """Every setting that can be changed by asking: its value now, its choices and what they mean."""
    return [{"setting": key, "now": value(data, key)} | words for key, words in wording.SETTINGS.items()]


def _clock(hour: str, minute: str | None) -> str:
    if int(hour) > 23 or int(minute or 0) > 59:
        raise Refused(wording.SETTINGS_HOURS)
    return f"{int(hour):02d}:{int(minute or 0):02d}"


def change(data, setting: str, wanted: str, tapped: bool = False) -> Change:
    """Change one setting. Raises Refused, in words, for one that can't be changed here. `tapped`: a person tapped it in
    Console settings, where a model only passes on what it understood."""
    if setting not in wording.SETTINGS:
        raise Refused(wording.settings_unknown(setting))
    if data.turned_off and setting != QUIET and SWITCHES.get(setting) != features.CHIPS:  # the rest are the agent's, which Console's operator turned off
        raise Refused(wording.OPERATOR_SWITCH)
    wanted, was = str(wanted).strip().lower(), value(data, setting)
    if setting == THINKING:
        if wanted not in LEVELS:
            raise Refused(wording.SETTINGS_LEVELS)
        if wanted == "most" and not data.feature(features.PRO):
            raise Refused(wording.SETTINGS_NO_STRONGER)
        data.data.setdefault("preferences", {})[THINKING] = wanted
        data.changed()
    elif setting == ACTING:
        if wanted not in ALONE:
            raise Refused(wording.SETTINGS_ACTING)
        if not tapped and not ALONE[wanted] <= ALONE[was]:
            raise Refused(wording.SETTINGS_ACTING_TAP)
        data.data.setdefault("preferences", {})[ACTING] = wanted
        data.changed()
    elif setting == BRAIN:
        if wanted not in FAMILIES:
            raise Refused(wording.SETTINGS_MODELS)
        data.data.setdefault("preferences", {})[BRAIN] = wanted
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
