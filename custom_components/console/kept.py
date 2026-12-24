"""What an administrator keeps for administrators, on the ways Console switches things by itself.

The house rules are Sunrise's (its rules.py): an administrator says "only I change the heating", and Sunrise's own
tools hold everyone else to it. Console also switches things without those tools: a plain command answered at home,
a sentence it learned, the music tool, a tapped suggestion. Each of them asks here first, so there's no quicker way
round. A voice speaker can't tell who's talking, so nobody signed in is held too.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent

from . import wording

Held = Callable[..., str | None]  # (the things, the action if it's known) -> why not, in words for the person

# Home Assistant's own sentences that look, or keep time or lists, and switch nothing.
_LOOKS = re.compile(r"Get|Status|Nevermind|Respond|Timer|List|LastItems|Broadcast")
# What the others switch when the sentence doesn't name a kind of thing.
_KINDS = (("Climate", "climate"), ("Light", "light"), ("Fan", "fan"), ("Media", "media_player"), ("Volume", "media_player"),
          ("Vacuum", "vacuum"), ("Humidifier", "humidifier"), ("Mower", "lawn_mower"))  # fmt: skip
_DOES = {  # an intent, as the action it runs on each kind of thing; anything else counts as not known, which is held
    "HassTurnOn": {"cover": "open_cover", "valve": "open_valve", "lock": "lock", "": "turn_on"},
    "HassTurnOff": {"cover": "close_cover", "valve": "close_valve", "lock": "unlock", "": "turn_off"},
}


async def holds(hass: HomeAssistant, user_id: str | None) -> Held | None:
    """The rules as they hold for this person. None: an administrator, or a house without any."""
    rules = next((found for entry in hass.config_entries.async_entries("sunrise")
                  if (found := getattr(getattr(entry, "runtime_data", None), "rules", None)) is not None), None)  # fmt: skip
    if rules is None or not rules.rows:
        return None
    user = await hass.auth.async_get_user(user_id) if user_id else None
    if user is not None and user.is_active and user.is_admin:
        return None

    def held(things: Iterable[str], action: str | None = None) -> str | None:
        return next((wording.kept(rule["words"]) for thing in things if (rule := rules.held(thing, action))), None)

    return held


def _value(result: Any, name: str) -> list[str]:
    value = getattr((getattr(result, "entities", None) or {}).get(name), "value", None)
    return [str(v) for v in (value if isinstance(value, list | tuple | set) else [value]) if v]


def of_sentence(hass: HomeAssistant, result: Any, held: Held) -> tuple[str | None, bool]:
    """A sentence Home Assistant recognized, before it does it: why something in it is kept, and whether that's
    all it would switch."""
    name = result.intent.name
    if _LOOKS.search(name):
        return None, False
    one = lambda key: next(iter(_value(result, key)), None)  # noqa: E731
    kinds = _value(result, "domain") or [kind for word, kind in _KINDS if word in name]
    of = {"domains": kinds or None, "assistant": "conversation", "allow_duplicate_names": True}
    found = intent.async_match_targets(hass, intent.MatchTargetsConstraints(
        name=one("name"), area_name=one("area"), floor_name=one("floor"), device_classes=_value(result, "device_class") or None, **of,
    )).states  # fmt: skip
    if not found:  # "vacuum the den" names where, not what: anything of that kind may be what it switches
        found = intent.async_match_targets(hass, intent.MatchTargetsConstraints(**of)).states
    does = _DOES.get(name, {})
    why = [held([s.entity_id], f"{s.domain}.{does.get(s.domain, does[''])}" if does else None) for s in found]
    return next((w for w in why if w), None), bool(why) and all(why)
