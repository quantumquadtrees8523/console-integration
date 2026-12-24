"""Plain commands, understood on the box: no AI, no internet, no cost.

Home Assistant's own agent knows many sentences, and misses many a household says every day: "dim the living room",
"kitchen and hallway lights off", "make it 20 percent". This reads those. It is strict on purpose: every word has to be
understood, or the request isn't taken and goes on to the next agent. "Don't turn off the lights" and "turn off the
lights at 10" have a word too many, and that word is what matters.

Changes go through Sunrise's `act`, so each is read back from the device, keeps to what this person may control, and can
be put back exactly as it was. A lock or a garage door is never moved here before the person has said yes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
import re
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, intent, llm

from . import wording
from .const import LLM_API_SUNRISE

if TYPE_CHECKING:
    from .kept import Held
    from . import ConsoleData

ASK_S = 120  # a yes to "Open the garage door?" is a yes to that for this long, and only as the very next message
RECENT_S = 600  # "make it 20 percent" means what was just talked about
GUARDED_CLASSES = ("garage", "door", "gate")
KINDS = {  # the word for a kind of thing: its domain, and for covers which of them
    "light": ("light", ()), "lamp": ("light", ()), "fan": ("fan", ()), "speaker": ("media_player", ("speaker",)),
    "blind": ("cover", ("blind",)), "shade": ("cover", ("shade",)), "curtain": ("cover", ("curtain",)), "shutter": ("cover", ("shutter",)),
}  # fmt: skip
WINDOW = ("blind", "shade", "curtain", "shutter")  # one word for another, when a house has only the other
SWITCHED = ("light", "switch", "fan", "media_player", "input_boolean", "humidifier")
# What a thing says it can do, as Home Assistant numbers it.
PLAYER_PAUSE, PLAYER_VOLUME, PLAYER_ON, PLAYER_OFF, PLAYER_PLAY, FAN_SPEED, COVER_POSITION = 1, 4, 128, 256, 16384, 1, 4
STATES = {"on": ("on",), "off": ("off",), "open": ("open", "opening"), "closed": ("closed",), "shut": ("closed",), "locked": ("locked",), "unlocked": ("unlocked", "open")}
WHITE = {"warm white": 2700, "warm": 2700, "soft white": 2700, "neutral white": 4000, "cool white": 5500, "cold white": 5500, "daylight": 5500}
NUMBERS = {"ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
           "seventy five": 75, "eighty": 80, "ninety": 90, "a hundred": 100, "one hundred": 100, "half": 50, "full": 100, "max": 100, "maximum": 100}  # fmt: skip
DEGREES = {"a degree": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}

_AMOUNT = rf"(?P<n>\d{{1,3}}|{'|'.join(sorted(NUMBERS, key=len, reverse=True))})"
VALUE = rf"{_AMOUNT} ?(?:%|percent|per cent)|(?P<word>full|max|maximum|half)(?: brightness)?"
ASKED = r"(?:can|could|would|will) (?:you|we)(?: please)?(?: like)?"
LEAD = re.compile(rf"^(?:(?:hey|hi|yo|ok|okay|so|um+|uh+|er+|please|console|just|well|alright|now|go ahead and|{ASKED}|i (?:want|need) (?:you )?to|i(?:'d| would) like (?:you )?to)(?: and)? )+")
TAIL = re.compile(r"(?:(?: and)? (?:please|now|right now|for me|thanks|thank you|console))+$")
AGAIN = re.compile(r"^(?:(?:actually|no|never mind|nevermind|wait|and|then|oh|oops|sorry) )+")
ARTICLES = re.compile(r"^(?:all of the|all of|all the|all my|all|every|each|both|both of the|the|my|our) ")
ALL = re.compile(r"^(?:all|every|each)\b")
HOME = re.compile(r" (?:everywhere|(?:in|around|throughout) (?:the |my |our )?(?:whole )?(?:house|home|place|apartment|flat))$")
PRONOUN = re.compile(r"^(?:it|them|that|those|these|that one|both|those lights|these lights|them all|all of them)$")
MORE = {"brighter": 1, "lighter": 1, "dimmer": -1, "darker": -1}
YES = re.compile(r"^(?:(?:yes|yeah|yep|yup|sure|ok|okay|please|go ahead|do it|confirm|confirmed|absolutely|of course|unlock|lock|open|close|disarm|it|the|garage|door|gate|front|back|and|now|thanks|thank you)(?: |$))+$")
SURE = re.compile(r"\b(?:yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|confirm|confirmed|absolutely|of course)\b")
NO = re.compile(r"^(?:no|nope|nah|not now|no thanks|no thank you|cancel|don't|never mind|nevermind|leave it|stop)\b")

SHAPES: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(f"^(?:{pattern})$"), verb) for pattern, verb in (
    (r"(?:lights? out)", "out"),
    (rf"(?:turn|switch|put) (?:back )?on (?P<t>.+?) (?:to|at) (?:{VALUE})", "level"),
    (r"(?:turn|switch|put|shut|flip) (?:back )?(?P<way>on|off|out) (?P<t>.+)", "switch"),
    (r"turn (?P<way>of) (?P<t>.+)", "switch"),
    (r"(?:(?:turn|switch|put|shut|flip|get|have) )?(?P<t>.+?) (?:back )?(?P<way>on|off|out)(?: again)?", "switch"),
    (r"(?:kill|cut) (?P<t>.+)", "kill"),
    (r"(?P<k>lights?|lamps?|fans?) (?P<way>on|off|out) in (?P<r>.+)", "switch"),
    (rf"(?:(?:set|turn|put|bring|change|make|dim|have|get) )?(?:the brightness (?:of|in|for) )?(?P<t>.+?)(?: brightness)?(?: up| down)? (?:to|at) (?:{VALUE})", "level"),
    (rf"(?:set|turn|put|bring|change|dim) (?:the brightness (?:of|in|for) )?(?P<t>.+?)(?: brightness)?(?: up| down)? to {_AMOUNT}", "level"),
    (rf"(?:make|set|turn|dim) (?P<t>.+?) (?:{VALUE})", "level"),
    (r"(?P<word>full|max|maximum|half) brightness (?:in|for|on) (?P<t>.+)", "level"),
    (r"(?P<way>dim|brighten) (?P<t>.+?)(?: (?:a (?:little|bit|tad|touch)|a little bit|some))?", "nudge"),
    (r"(?:make |turn |get )?(?P<t>.+?)(?: (?:a (?:little|bit|tad|touch)|a little bit|much|a lot))? (?P<way>brighter|lighter|dimmer|darker)", "nudge"),
    (rf"(?:make|set|turn|change) (?P<t>.+?) (?:to )?(?P<white>{'|'.join(sorted(WHITE, key=len, reverse=True))})", "white"),
    (r"(?P<way>open|close|shut|unlock|lock) (?P<t>.+?)(?: again| back up)?", "move"),
    (r"(?P<way>pause|stop|resume|unpause) (?P<t>.+?)", "play"),
    (rf"(?:set|turn|put|change) (?:the volume (?:of|on|in) )?(?P<t>.+?)(?: volume)? (?:to|at) (?:{VALUE})", "volume"),
    (r"turn (?P<t>.+?) (?P<way>up|down)(?: (?:a (?:little|bit|tad|touch)|a little bit))?", "volume_nudge"),
    (r"turn (?P<way>up|down) (?P<t>.+?)(?: (?:a (?:little|bit|tad|touch)|a little bit))?", "volume_nudge"),
    (rf"make it (?:(?P<deg>\d|{'|'.join(DEGREES)}) degrees? )(?P<way>warmer|hotter|cooler|colder)", "heat"),
    (r"turn (?P<way>up|down) (?:the )?(?:heat|heating|thermostat|temperature)", "heat"),
    (rf"turn (?:the )?(?:heat|heating|thermostat|temperature) (?P<way>up|down)(?: (?:by )?(?P<deg>\d|{'|'.join(DEGREES)})(?: degrees?)?)?", "heat"),
    (r"(?:the )?same (?:thing )?(?:in|for|with|on) (?P<t>.+)|do the same (?:in|for|with) (?P<t2>.+)", "same"),
    (r"undo(?: that| it| this)?|(?:put|change|set) (?:it|them|that|those|everything) back(?: (?:how|the way|exactly how|exactly the way|as) (?:it|they|everything) (?:was|were)(?: before)?)?", "undo"),
))  # fmt: skip
ASKS = re.compile(rf"^(?:is|are) (?P<t>.+?) (?P<state>{'|'.join(STATES)})$")


@dataclass(frozen=True)
class Step:
    """One change: the action, what it's for, and the words for it."""

    action: str
    things: tuple[str, ...]
    data: dict[str, Any] = field(default_factory=dict)
    verb: str = ""
    value: Any = None


@dataclass
class Recent:
    """What a conversation was last about, for "it", "them", "the same" and "undo that"."""

    things: tuple[str, ...] = ()
    steps: tuple[Step, ...] = ()
    changes: tuple[str, ...] = ()
    until: float = 0.0


@dataclass(frozen=True)
class Answer:
    words: str
    ok: bool = True
    choices: tuple[str, ...] = ()
    domain: str | None = None
    category: str = "control"
    kept: bool = False  # an administrator keeps some of it for themselves (kept.py), so it isn't simply done


def _key(name: str) -> str:
    """A name as it's compared: "Kitchen Lights", "the kitchen light" and "kitchen lights" are one."""
    words = re.sub(r"[^\w\s]", " ", name.casefold().replace("'", "")).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def _near(word: str, known: str) -> bool:
    """One slip apart: a letter missing, added, changed, or two swapped."""
    if abs(len(word) - len(known)) > 1 or word == known or word[0] != known[0]:  # a slip is seldom in the first letter
        return False
    at = next((i for i, (a, b) in enumerate(zip(word, known, strict=False)) if a != b), min(len(word), len(known)))
    a, b = word[at:], known[at:]
    return a[1:] == b or a == b[1:] or a[1:] == b[1:] or (a[:2] == b[:2][::-1] and a[2:] == b[2:])


def guarded(hass: HomeAssistant, thing: str) -> bool:
    """Locks, alarms, garage doors and gates: moved only after a yes. The same list as Sunrise's."""
    if thing.split(".")[0] in ("lock", "alarm_control_panel"):
        return True
    state = hass.states.get(thing)
    return thing.startswith("cover.") and state is not None and state.attributes.get("device_class") in GUARDED_CLASSES


class House:
    """What can be named right now: the things this house lets its assistants use, by name, by room and by kind."""

    def __init__(self, hass: HomeAssistant) -> None:
        from homeassistant.components import conversation  # noqa: PLC0415
        from homeassistant.components.homeassistant.exposed_entities import async_should_expose  # noqa: PLC0415

        self.hass = hass
        entities, devices, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
        self.rooms = {_key(name): area.id for area in areas.async_list_areas() for name in (area.name, *_plain(area.aliases))}
        # "Asha's room" and "Asha's lights" are the Asha Bedroom's, when that's the only room that starts with her name.
        self.whose = {key.removesuffix(" bedroom"): key for key in self.rooms if key.endswith(" bedroom")}
        self.whose = {name: key for name, key in self.whose.items() if not any(k != key and k.startswith(f"{name} ") for k in self.rooms)}
        self.rooms |= {f"{name} room": self.rooms[key] for name, key in self.whose.items()}
        self.names: dict[str, set[str]] = {}
        self.room_of: dict[str, str | None] = {}
        more = getattr(intent, "async_get_entity_aliases", None)  # Home Assistant 2026.11 and later
        for state in hass.states.async_all((*SWITCHED, "cover", "lock", "climate")):
            thing = state.entity_id
            if not async_should_expose(hass, conversation.DOMAIN, thing):
                continue
            entry = entities.async_get(thing)
            if entry is not None and (entry.hidden_by or entry.entity_category):
                continue
            device = devices.async_get(entry.device_id) if entry and entry.device_id else None
            self.room_of[thing] = (entry.area_id if entry else None) or (device.area_id if device else None)
            aliases = more(hass, entry, state=state) if more else entry.aliases if entry else ()
            for name in {state.name, *_plain([entry.name] if entry else ()), *_plain(aliases)}:
                self.names.setdefault(_key(name), set()).add(thing)

    def state(self, thing: str) -> State | None:
        return self.hass.states.get(thing)

    def guarded(self, thing: str) -> bool:
        return guarded(self.hass, thing)

    def of_kind(self, kind: str, room: str | None) -> list[str]:
        domain, classes = KINDS[kind]
        here = [t for t, r in self.room_of.items() if t.startswith(f"{domain}.") and not self.guarded(t) and (room is None or r == room)]
        if not classes:
            return here
        by: dict[str | None, dict[str, Any]] = {}
        for thing in here:
            by.setdefault(self.room_of[thing], {})[thing] = self.state(thing).attributes.get("device_class")
        return [  # room by room: "the blinds" are the shades where a room has only shades, and never its curtains too
            thing for known in by.values()
            for thing in [t for t, c in known.items() if c in classes] or [t for t, c in known.items() if kind in WINDOW and c in WINDOW]
        ]  # fmt: skip

    def mend(self, text: str) -> str:
        """The sentence with one misspelled word put right, when only one name in the house is that close."""
        known = {word for name in (*self.rooms, *self.names) for word in name.split() if len(word) > 4}
        words = text.split()
        for i, word in enumerate(words):
            if len(word) > 4 and _key(word) not in known and len(near := {k for k in known if _near(_key(word), k)}) == 1:
                return " ".join([*words[:i], near.pop(), *words[i + 1 :]])
        return text

    def find(self, phrase: str, kind: str | None = None, recent: Recent | None = None) -> tuple[str, ...]:
        """The things a phrase names, or nothing: a phrase that fits two things, or has a word too many, names none."""
        phrase = phrase.strip()
        if PRONOUN.match(phrase):
            return recent.things if recent else ()
        whole = bool(ALL.match(phrase) or HOME.search(f" {phrase}"))
        phrase = HOME.sub("", phrase)
        while (shorter := ARTICLES.sub("", phrase)) != phrase:
            phrase = shorter
        parts = [part for part in phrase.split(" and ") if part]
        if len(parts) > 1:
            shared = kind or next((k for part in parts for w in part.split() if (k := _key(w)) in KINDS), None)
            found = [self.find(part, shared, recent) for part in parts]
            return tuple(dict.fromkeys(t for things in found for t in things)) if all(found) else ()
        if (theirs := re.match(r"^(\w+?)(?:'s?|s) (?!(?:bed)?room\b)(.+)$", phrase)) and (room := self.whose.get(_key(theirs[1]))):
            phrase = f"{room} {theirs[2]}"
        key = _key(phrase)
        if len(named := self.names.get(key, set())) == 1:
            return tuple(named)
        if key in KINDS:
            return tuple(self.of_kind(key, None)) if whole else ()
        for own in KINDS:
            if (room := self.rooms.get(key.removesuffix(f" {own}"))) and key.endswith(f" {own}"):
                return tuple(self.of_kind(own, room))
            if (at := re.match(rf"^{own} (?:in|of) (?:the )?(.+)$", key)) and (room := self.rooms.get(at[1])):
                return tuple(self.of_kind(own, room))
        if kind and (room := self.rooms.get(key)):
            return tuple(self.of_kind(kind, room))
        return ()


def called(hass: HomeAssistant, thing: str) -> str:
    """What the household calls it: the name they gave it, without its device's name in front."""
    entry, state = er.async_get(hass).async_get(thing), hass.states.get(thing)
    return (entry.name if entry and entry.name else None) or (state.name if state else thing)


def _plain(names: Iterable[Any] | None) -> list[str]:
    return [name for name in names or () if isinstance(name, str)]


def _tidy(text: str) -> str:
    text = (text or "").casefold().replace("’", "'").strip()
    text = re.sub(r"[.!?]+$", "", text)
    text = re.sub(r"[,;]\s*(?:and |then )*|\.\s+|\s+(?:and )?then\s+", " and ", text)
    text = re.sub(r"\b(\w+)( \1\b)+", r"\1", re.sub(r"\s+", " ", text)).strip()
    return TAIL.sub("", LEAD.sub("", f"{text}"))


def _amount(match: re.Match[str]) -> int | None:
    found = match.groupdict()
    said = found.get("n") or found.get("word")
    if said is None:
        return None
    number = int(said) if said.isdigit() else NUMBERS[said]
    return number if 0 <= number <= 100 else None


class Plain:
    """Reads a sentence, does it, and says what happened. One for the house."""

    def __init__(self, hass: HomeAssistant, data: ConsoleData) -> None:
        self.hass, self.data = hass, data
        self._recent: dict[str, Recent] = {}
        self._asked: dict[str, tuple[Step, float]] = {}

    async def answer(self, text: str, chat: str, context: llm.LLMContext, language: str, held: Held | None = None) -> Answer | None:
        """What Console did about it, or None: not a plain command, so somebody else's turn. `held` is the house rules
        for whoever asked: Sunrise's `act` keeps to them anyway, and this says so before anything is tried or asked."""
        asked = self._asked.pop(chat, None)
        if not language.lower().startswith("en") or LLM_API_SUNRISE not in {api.id for api in llm.async_get_apis(self.hass)}:
            return None
        said = _tidy(text)
        if asked and time.monotonic() < asked[1]:
            if NO.match(said):
                return Answer(wording.PLAIN_LEFT)
            if YES.match(said) and SURE.search(said):
                return await self._do((asked[0],), chat, context, confirmed=True, held=held)
        house = House(self.hass)
        recent = self._recent.get(chat)
        if recent and time.monotonic() > recent.until:
            recent = None
        if (question := ASKS.match(said)) and (reply := self._look(house, question, recent, chat)):
            return reply
        if text.strip().endswith("?") and not re.match(rf"^(?:\w+,? )?{ASKED}\b", text.strip().casefold()):
            return None
        if recent:
            said = AGAIN.sub("", said)
        for sentence in dict.fromkeys((said, house.mend(said))):
            if steps := self._read(sentence, house, recent):
                if steps[0].verb == "undo":
                    return await self._undo(recent, chat, context)
                if held is not None and all(why := [held([t], step.action) for step in steps for t in step.things]):
                    return Answer(why[0], kept=True)
                if any(house.guarded(t) for step in steps for t in step.things):
                    return self._ask(steps, house, chat)
                return await self._do(steps, chat, context, held=held)
        return None

    @callback
    def about(self, chat: str, things: Iterable[str]) -> None:
        """Home Assistant's own agent just answered about these: "turn those off" means them."""
        if keep := tuple(t for t in things if t.split(".")[0] in (*SWITCHED, "cover") and not guarded(self.hass, t)):
            self._recent[chat] = Recent(keep, until=time.monotonic() + RECENT_S)
        else:
            self.forget(chat)

    @callback
    def forget(self, chat: str) -> None:
        """Somebody else answered, so nobody here knows what "it" is any more."""
        self._recent.pop(chat, None)

    # --- reading ---

    def _read(self, text: str, house: House, recent: Recent | None) -> tuple[Step, ...]:
        """The whole sentence as one change, or as two or more joined by "and"; nothing if any of it isn't understood."""
        if step := self._step(text, house, recent):
            return step
        for joint in re.finditer(r" and ", text):
            if (first := self._step(text[: joint.start()], house, recent)) and (rest := self._read(text[joint.end() :], house, recent)):
                both = [thing for step in first + rest for thing in step.things]  # "off and then on again" has an order; this doesn't
                return () if len(both) != len(set(both)) or "undo" in (first[0].verb, rest[0].verb) else first + rest
        return ()

    def _step(self, text: str, house: House, recent: Recent | None) -> tuple[Step, ...]:
        for shape, verb in SHAPES:
            if (match := shape.match(text)) and (steps := getattr(self, f"_as_{verb}")(match, house, recent)):
                return steps
        return ()

    def _as_out(self, match, house: House, recent) -> tuple[Step, ...]:
        return self._each("off", tuple(house.of_kind("light", None)), house)

    def _as_switch(self, match, house: House, recent) -> tuple[Step, ...]:
        found = match.groupdict()
        phrase = f"{found['k']} in {found['r']}" if found.get("k") else found["t"]
        way = "on" if match["way"] == "on" else "off"
        if way == "on" and recent and recent.changes and PRONOUN.match(phrase) and all(step.verb == "off" for step in recent.steps):
            return (Step("", recent.things, verb="undo"),)  # "turn them back on": as they were, and only those that were on
        return self._each(way, house.find(phrase, recent=recent), house)

    def _each(self, way: str, things: tuple[str, ...], house: House) -> tuple[Step, ...]:
        if not things or any(t.split(".")[0] not in SWITCHED for t in things):
            return ()
        if any(t.startswith("media_player.") and not _can(house.state(t), PLAYER_ON if way == "on" else PLAYER_OFF) for t in things):
            return ()  # many speakers have no off, and a TV that's off often can't be reached at all
        by: dict[str, list[str]] = {}
        for thing in things:
            by.setdefault(thing.split(".")[0], []).append(thing)
        return tuple(Step(f"{domain}.turn_{way}", tuple(some), verb=way) for domain, some in by.items())

    def _as_kill(self, match, house: House, recent) -> tuple[Step, ...]:
        things = house.find(match["t"], recent=recent)
        return self._each("off", things, house) if all(t.startswith("light.") for t in things) else ()

    def _as_level(self, match, house: House, recent) -> tuple[Step, ...]:
        value = _amount(match)
        things = house.find(match["t"], "light" if match.groupdict().get("word") else None, recent)
        return () if value is None else self._at(value, things, house)

    def _at(self, value: int, things: tuple[str, ...], house: House) -> tuple[Step, ...]:
        kinds = {t.split(".")[0] for t in things}
        if len(kinds) != 1:
            return ()
        kind = kinds.pop()
        if kind == "light" and all(_dims(house.state(t)) for t in things):
            return (Step("light.turn_on", things, {"brightness_pct": value}, "level", value),) if value else self._each("off", things, house)
        if kind == "fan" and all(_can(house.state(t), FAN_SPEED) for t in things):
            return (Step("fan.set_percentage", things, {"percentage": value}, "level", value),)
        if kind == "cover" and not any(house.guarded(t) for t in things) and all(_can(house.state(t), COVER_POSITION) for t in things):
            return (Step("cover.set_cover_position", things, {"position": value}, "level", value),)
        return ()

    def _as_nudge(self, match, house: House, recent) -> tuple[Step, ...]:
        """Brighter or dimmer than each is now: only those that are on, and never down to nothing."""
        up = {"dim": -1, "brighten": 1}.get(match["way"]) or MORE[match["way"]]
        by: dict[int, list[str]] = {}
        for thing in house.find(match["t"], "light", recent):
            state = house.state(thing)
            if not thing.startswith("light.") or not _dims(state):
                return ()
            if state.state == "on":
                now = (state.attributes.get("brightness") or 255) / 2.55
                by.setdefault(round(min(100, max(now * 1.5, now + 15)) if up > 0 else max(5, now * 0.6)), []).append(thing)
        return tuple(Step("light.turn_on", tuple(some), {"brightness_pct": to}, "level", to) for to, some in by.items())

    def _as_white(self, match, house: House, recent) -> tuple[Step, ...]:
        things, kelvin = house.find(match["t"], None, recent), WHITE[match["white"]]
        if not things or any(not t.startswith("light.") or "color_temp" not in (house.state(t).attributes.get("supported_color_modes") or ()) for t in things):
            return ()
        return (Step("light.turn_on", things, {"color_temp_kelvin": kelvin}, "white", match["white"]),)

    def _as_move(self, match, house: House, recent) -> tuple[Step, ...]:
        way, things = {"shut": "close"}.get(match["way"], match["way"]), house.find(match["t"], None, recent)
        domain = "lock" if way in ("lock", "unlock") else "cover"
        if not things and domain == "cover" and _key(match["t"]).removeprefix("the ") == "garage":  # "open the garage"
            doors = [t for t in house.room_of if t.startswith("cover.") and house.state(t).attributes.get("device_class") == "garage"]
            things = tuple(doors) if len(doors) == 1 else ()
        if not things or any(not t.startswith(f"{domain}.") for t in things):
            return ()
        return (Step(f"lock.{way}" if domain == "lock" else f"cover.{way}_cover", things, verb=way),)

    def _as_play(self, match, house: House, recent) -> tuple[Step, ...]:
        way = "play" if match["way"] in ("resume", "unpause") else "pause"
        if re.match(r"^(?:the |all the |all )?music(?: everywhere)?$", match["t"]):
            wanted = "playing" if way == "pause" else "paused"
            things = tuple(t for t in house.room_of if t.startswith("media_player.") and house.state(t).state == wanted and house.state(t).attributes.get("device_class") != "tv")
        else:
            things = house.find(re.sub(r"^(?:the )?music (?:in|on) ", "", match["t"]), "speaker" if "music" in match["t"] else None, recent)
        if not things or any(not t.startswith("media_player.") or not _can(house.state(t), PLAYER_PLAY if way == "play" else PLAYER_PAUSE) for t in things):
            return ()
        return (Step(f"media_player.media_{way}", things, verb=way),)

    def _as_volume(self, match, house: House, recent) -> tuple[Step, ...]:
        value, things = _amount(match), house.find(match["t"].removesuffix(" volume"), None, recent)
        if value is None or not things or any(not t.startswith("media_player.") or not _loud(house.state(t)) for t in things):
            return ()
        return (Step("media_player.volume_set", things, {"volume_level": value / 100}, "volume", value),)

    def _as_volume_nudge(self, match, house: House, recent) -> tuple[Step, ...]:
        by: dict[int, list[str]] = {}
        for thing in house.find(match["t"].removesuffix(" volume"), None, recent):
            if not thing.startswith("media_player.") or not _loud(house.state(thing)):
                return ()
            now = house.state(thing).attributes["volume_level"]
            by.setdefault(round(min(100, max(0, now * 100 + (10 if match["way"] == "up" else -10)))), []).append(thing)
        return tuple(Step("media_player.volume_set", tuple(some), {"volume_level": to / 100}, "volume", to) for to, some in by.items())

    def _as_heat(self, match, house: House, recent) -> tuple[Step, ...]:
        """A few degrees more or less, when there is only one thing it can mean."""
        heaters = [t for t in house.room_of if t.startswith("climate.")]
        state = house.state(heaters[0]) if len(heaters) == 1 else None
        now = state.attributes.get("temperature") if state else None
        if now is None or state.state == "off":
            return ()
        said = match.groupdict().get("deg")
        by = int(said) if said and said.isdigit() else DEGREES.get(said or "", 1)
        to = now + (by if match["way"] in ("warmer", "hotter", "up") else -by)
        if not state.attributes.get("min_temp", to) <= to <= state.attributes.get("max_temp", to):
            return ()
        return (Step("climate.set_temperature", (heaters[0],), {"temperature": to}, "heat", to),)

    def _as_same(self, match, house: House, recent) -> tuple[Step, ...]:
        if not recent or len(recent.steps) != 1:
            return ()
        last = recent.steps[0]
        kind = next((k for k, (domain, _) in KINDS.items() if last.things[0].startswith(f"{domain}.")), None)
        things = house.find(match["t"] or match["t2"], kind, recent)
        if not things or any(t.split(".")[0] != last.things[0].split(".")[0] for t in things):
            return ()
        return self._at(last.value, things, house) if last.verb == "level" else (replace(last, things=things),)

    def _as_undo(self, match, house: House, recent) -> tuple[Step, ...]:
        return (Step("", recent.things, verb="undo"),) if recent and recent.changes else ()

    def _look(self, house: House, question: re.Match[str], recent: Recent | None, chat: str) -> Answer | None:
        """ "Is the kitchen light on?", from what each thing says of itself. Only when every one of them can tell."""
        phrase, wanted = question["t"], STATES[question["state"]]
        some = re.match(r"^any (?:of )?(?:the )?", phrase)
        if question["state"] in ("locked", "unlocked") and _key(re.sub(r"^(?:any|all|the|of|my|our| )+", "", phrase)) in ("door", "lock"):
            things = tuple(t for t in house.room_of if t.startswith("lock."))
        else:
            things = house.find(f"all {phrase[some.end():]}" if some else phrase, None, recent)
        rows = [house.state(t) for t in things]
        kinds = {"on": SWITCHED, "off": SWITCHED, "locked": ("lock",), "unlocked": ("lock",)}.get(question["state"], ("cover",))
        if not rows or any(row is None or row.domain not in kinds or row.state in ("unavailable", "unknown") for row in rows):
            return None
        fits = [row for row in rows if (row.state in wanted) or (question["state"] == "on" and row.domain == "media_player" and row.state != "off")]
        self.about(chat, things)
        return Answer(wording.plain_look(question["state"], [called(self.hass, r.entity_id) for r in fits], [(called(self.hass, r.entity_id), r.state) for r in rows if r not in fits], bool(some)), domain=rows[0].domain, category="question")

    # --- doing ---

    def _ask(self, steps: tuple[Step, ...], house: House, chat: str) -> Answer | None:
        """A lock or a garage door: only by itself, only one, and only after a yes."""
        if len(steps) != 1 or len(steps[0].things) != 1 or (state := house.state(steps[0].things[0])) is None:
            return None
        self._asked[chat] = (steps[0], time.monotonic() + ASK_S)
        self.forget(chat)
        return Answer(wording.plain_ask(steps[0].verb, called(self.hass, state.entity_id)), choices=(wording.plain_yes(steps[0].verb), wording.PLAIN_NO), domain=state.domain)

    async def _tools(self, context: llm.LLMContext) -> llm.APIInstance:
        return await llm.async_get_api(self.hass, LLM_API_SUNRISE, context)

    async def _do(self, steps: tuple[Step, ...], chat: str, context: llm.LLMContext, confirmed: bool = False, held: Held | None = None) -> Answer | None:
        api = await self._tools(context)
        extra = {"confirmed": True} if confirmed else {}
        results = await asyncio.gather(*(
            api.async_call_tool(llm.ToolInput(tool_name="act", tool_args={"action": s.action, "entity_ids": list(s.things)} | ({"data": s.data} if s.data else {}) | extra))
            for s in steps
        ), return_exceptions=True)  # fmt: skip
        # Once something was tried, the answer is given here: passing it on could do it twice, or deny what was done.
        told = [
            _data(result) if not isinstance(result, BaseException)
            else {"results": [{"id": t, "result": "NOT CONFIRMED"} for t in step.things]}
            for step, result in zip(steps, results, strict=True)
        ]  # fmt: skip
        rows = [row for one in told for row in one.get("results") or []]
        if not rows:
            return None
        done = [(step, [row for row in one.get("results") or [] if row.get("result") == "CHECKED"]) for step, one in zip(steps, told, strict=True)]
        rules = list(dict.fromkeys(
            (held([row["id"]], step.action) if held else None) or wording.PLAIN_KEPT
            for step, one in zip(steps, told, strict=True) for row in one.get("results") or [] if row.get("result") == "ADMIN ONLY"
        ))  # fmt: skip
        missed = [(called(self.hass, row["id"]), str(row.get("result"))) for row in rows if row.get("result") not in ("CHECKED", "ADMIN ONLY")]
        self._recent[chat] = Recent(
            tuple(dict.fromkeys(t for s in steps for t in s.things)), steps, tuple(str(one["change_id"]) for one in told if one.get("change_id")), time.monotonic() + RECENT_S
        )
        words = [wording.plain_done(step.verb, step.value, [called(self.hass, row["id"]) for row in some], step.things[0].split(".")[0]) for step, some in done if some]
        return Answer(wording.plain_told([*words, *rules], missed), ok=not missed, domain=steps[0].things[0].split(".")[0], kept=bool(rules))

    async def _undo(self, recent: Recent | None, chat: str, context: llm.LLMContext) -> Answer | None:
        if recent is None or not recent.changes:
            return None
        api = await self._tools(context)
        fine = True
        for change in reversed(recent.changes):
            fine &= bool(_data(await api.async_call_tool(llm.ToolInput(tool_name="undo", tool_args={"change_id": change}))).get("undone"))
        self._recent[chat] = Recent(recent.things, until=time.monotonic() + RECENT_S)
        return Answer(wording.PLAIN_BACK if fine else wording.PLAIN_NOT_BACK, ok=fine, domain=recent.things[0].split(".")[0])


def _dims(state: State | None) -> bool:
    return state is not None and bool(set(state.attributes.get("supported_color_modes") or ()) - {"onoff", "unknown"})


def _can(state: State | None, feature: int) -> bool:
    return state is not None and state.state not in ("unavailable", "unknown") and bool(int(state.attributes.get("supported_features") or 0) & feature)


def _loud(state: State | None) -> bool:
    """Whether it says how loud it is and takes a number."""
    return _can(state, PLAYER_VOLUME) and state.attributes.get("volume_level") is not None


def _data(result: Any) -> dict[str, Any]:
    """What a tool answered, whichever way this Home Assistant hands it over."""
    data = getattr(result, "data", result)
    return data if isinstance(data, dict) else {}
