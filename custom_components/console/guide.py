"""Help with adding something, before anyone knows what it is: "I have some speakers, can you help me set them up?"

(Owner, 2026-12-23: "and then the agent guides me through it".) No model takes part, so it's quick, costs nothing and
goes the same way every time. Console looks at what already showed up on the network first, and offers it. With nothing
there it asks one short question, the name on the front, and goes on into the setup that belongs to it (connect.py) in
the same chat. Somebody who doesn't know the name is asked what else it says on it, and is never left with "I can't".

Only sentences that are about nothing else are taken; everything else goes on to Home Assistant's own agent and the
model as before. The choices under a reply are made here and sent beside its words, never read out of them, so nothing
a model writes can turn into one.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import re
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback

from . import catalog, connect, extras, wording

if TYPE_CHECKING:
    from .state import ConsoleData

ASKED_S = 600  # how long a question waits for its answer; and only the very next thing said is one
OFFERED = 4  # found things offered at once
NAME_MAX = 40


@dataclass(frozen=True)
class Kind:
    """A kind of thing homes have. `names`: what's written on the front, and whose setup that is. `says`: what else
    it may say on it or its box, for the many makers that have no setup of their own."""

    key: str
    words: str
    names: dict[str, str]
    says: dict[str, str]
    more: tuple[str, ...] = ()

    @property
    def domains(self) -> set[str]:
        return {*self.names.values(), *self.more}


_ANY = {"Matter": "matter", "Tuya or Smart Life": "tuya", "Zigbee": "zha", "HomeKit": "homekit_controller"}
KINDS = (
    Kind("speakers", r"speakers?|sound ?bars?|stereos?|receivers?|(?:sound|audio) systems?|home ?pods?",
         {"Sonos": "sonos", "Google": "cast", "Amazon Echo": "alexa_devices", "Bose": "soundtouch", "Denon": "heos", "Yamaha": "yamaha_musiccast", "HomePod": "apple_tv"},
         {"Google Cast": "cast", "AirPlay": "apple_tv", "Alexa": "alexa_devices"}, ("bluesound", "linkplay", "devialet", "squeezebox", "onkyo", "denonavr", "music_assistant")),
    Kind("tv", r"tvs?|televisions?|telly|projectors?",
         {"Samsung": "samsungtv", "LG": "webostv", "Sony": "braviatv", "Roku": "roku", "Vizio": "vizio", "Philips": "philips_js", "Panasonic": "panasonic_viera", "Apple TV": "apple_tv"},
         {"Google TV": "androidtv_remote", "Roku TV": "roku", "Fire TV": "androidtv"}, ("cast",)),
    Kind("lights", r"lights?|(?:light ?)?bulbs?|lamps?|(?:light|led) ?strips?|light switch(?:es)?|dimmers?",
         {"Philips Hue": "hue", "Lutron": "lutron_caseta", "WiZ": "wiz", "Govee": "govee_light_local", "LIFX": "lifx", "Nanoleaf": "nanoleaf", "Kasa": "tplink", "Tapo": "tplink"}, _ANY, ("shelly", "yeelight", "homeworks", "elgato", "tplink", "matter")),
    Kind("plugs", r"plugs?|outlets?|sockets?|power ?strips?",
         {"Kasa": "tplink", "Tapo": "tplink", "Shelly": "shelly", "Wemo": "wemo", "SwitchBot": "switchbot"}, _ANY, ("matter",)),
    Kind("cameras", r"(?:security )?(?:cameras?|cams?)|baby ?monitors?|(?:video )?door ?bells?",
         {"Ring": "ring", "Google Nest": "nest", "Reolink": "reolink", "Blink": "blink", "UniFi": "unifiprotect"}, {"ONVIF": "onvif", "HomeKit": "homekit_controller", "Tuya or Smart Life": "tuya"}, ("foscam", "doorbird", "amcrest")),
    Kind("climate", r"thermostats?|heat(?:er|ers|ing| pumps?)|air ?con(?:ditioners?|ditioning)?|acs?|air purifiers?",
         {"ecobee": "ecobee", "Google Nest": "nest", "Honeywell": "honeywell", "Sensibo": "sensibo", "tado": "tado", "Daikin": "daikin"}, _ANY, ("lyric", "netatmo", "mill")),
    Kind("locks", r"(?:door ?)?locks?|dead ?bolts?|garage(?: door)?(?: openers?)?|gates?",
         {"August": "august", "Yale": "yale", "Schlage": "schlage", "SwitchBot": "switchbot", "Nuki": "nuki", "Aladdin": "aladdin_connect"}, _ANY, ("gogogate2",)),
    Kind("blinds", r"blinds?|shades?|curtains?|shutters?",
         {"Hunter Douglas": "hunterdouglas_powerview", "Lutron": "lutron_caseta", "Somfy": "somfy_mylink", "Motionblinds": "motion_blinds", "SwitchBot": "switchbot"}, _ANY),
    Kind("vacuum", r"(?:robot |robotic )?(?:vacuums?|vacuum cleaners?|mops?)|hoovers?|robot lawn ?mowers?|lawn ?mowers?",
         {"Roborock": "roborock", "Roomba": "roomba", "Ecovacs": "ecovacs", "Shark": "sharkiq", "Husqvarna": "husqvarna_automower"}, {"Matter": "matter", "Tuya or Smart Life": "tuya"}),
    Kind("appliances", r"wash(?:er|ers|ing machines?)|dryers?|dish ?washers?|fridges?|refrigerators?|freezers?|ovens?|coffee machines?|appliances?",
         {"Bosch": "home_connect", "Siemens": "home_connect", "LG": "lg_thinq", "Samsung": "smartthings", "Miele": "miele", "Whirlpool": "whirlpool"}, {"Matter": "matter", "SmartThings": "smartthings", "Home Connect": "home_connect"}),
    Kind("printers", r"printers?", {"HP": "ipp", "Brother": "brother", "Epson": "epson", "Canon": "ipp"}, {"AirPrint": "ipp"}),
    Kind("sensors", r"(?:motion |door |window |leak |water |temperature |smoke )*(?:sensors?|detectors?|thermometers?)",
         {"Aqara": "homekit_controller", "SwitchBot": "switchbot", "Shelly": "shelly", "Airthings": "airthings", "Netatmo": "netatmo"}, _ANY),
)  # fmt: skip
BY_KEY = {kind.key: kind for kind in KINDS}
# Set up by name with no model, when that's all that was asked. Others are found by the model's connect tool.
KNOWN = {domain for shelf in catalog.SHELVES.values() for domain in shelf} | {d for kind in KINDS for d in kind.domains}

_KIND = [(kind, re.compile(rf"\b(?:{kind.words})\b")) for kind in KINDS]
_THINGS = re.compile(r"\b(?:smart )?(?:things?|devices?|stuff|gadgets?|gear|something|products?)\b")
_HAVE = re.compile(r"\b(?:i|we)(?:'ve| have)? (?:just |also |recently )?(?:have|got|bought|own|picked up)\b|\b(?:i|we)'ve got\b")
_ADD = re.compile(r"\b(?:set(?:ting)? ?up|set (?:it|them|this|these) up|add|connect|hook(?:ing)? ?up|hook (?:it|them) up|install|pair|link)\b")
_NEW = re.compile(r"\b(?:new|another|more|some|other)\b")
_NOT = re.compile(r"\b(?:do|did|don't|does) (?:i|we) (?:have|own|got)\b|\b(?:not?|never|stop|remove|delete|disconnect)\b")
_WHAT_ELSE = re.compile(r"\bwhat (?:else |other things |more )?(?:can|could|should) (?:i|we|you) (?:still )?(?:add|connect|hook up|set up)\b")
_BLUETOOTH = re.compile(r"\bblue ?tooth\b")
_FILLER = frozenset(
    "a an the some my our new another more other few couple of two three four pair these those this that them it its i we i've we've have has got had just "
    "also recently bought own picked up set setup setting add adding connect connecting hook hooking install installing pair pairing link linking can could "
    "would will you please help me us to too and so hey hi hello console okay ok um uh in here house home with want wanna like need how do does get into at "
    "wireless smart wifi wi fi bluetooth old i'd we'd there's there are is what else should still for now yeah yes well".split()
)
_LEAD = re.compile(
    r"^\W*(?:(?:um|uh|oh|so|well|ok|okay|i think|it|they|that|says?|is|are|it's|its|they're|that's|the|a|an|from|by|made|maker|brand|name|called|written|just|add|connect)\b\W*)+", re.IGNORECASE
)
_NOBODY_KNOWS = re.compile(
    r"\b(?:no idea|not sure|(?:don't|do not|dunno|can't) ?(?:know|tell|see)?|nothing|no name|none|neither|something else|isn't one|there's no|there isn't)\b", re.IGNORECASE
)
_ALL = re.compile(r"\b(?:all|both|everything|each)\b", re.IGNORECASE)
_COMMAND = re.compile(
    r"^\W*(?:turn|switch|play|pause|stop|set|dim|open|close|lock|unlock|start|make|run|show|tell|what|how|why|who|when|where|which|is|are|do|does|can|could|will|"
    r"please|never|cancel|wait|undo|thanks?|good|hello|hi|hey)\b", re.IGNORECASE
)  # fmt: skip


@dataclass
class Said:
    """A reply: its words, what can be tapped to answer it, and pages to go on with (address: words)."""

    words: str
    choices: list[str] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)
    ok: bool = True
    screen: dict[str, Any] | None = None  # the setup to show under the reply, where a screen can be (screens.py)


@dataclass
class Asked:
    """A question that waits for its answer: what each choice does."""

    kind: Kind | None
    step: str  # found, name, says or what
    does: dict[str, tuple] = field(default_factory=dict)
    at: float = field(default_factory=time.monotonic)


def _low(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip()


def clean(name: str) -> str:
    """A device's own name comes from the network, so only its letters are kept: it can't be a link or a page."""
    return " ".join(re.sub(r"[^\w\s'’.&+-]", " ", name).split())[:NAME_MAX].strip()


def kind_only(what: str) -> Kind | None:
    """The kind of thing meant, when a name says nothing more than that ("my new speakers")."""
    text = _low(what)
    for kind, words in _KIND:
        if words.search(text) and not set(re.findall(r"[\w']+", words.sub(" ", text))) - _FILLER:
            return kind
    return None


def opening(text: str) -> tuple[str, Kind | None, str] | None:
    """What somebody wants added: ("kind", which, ""), ("what", None, "") when they say nothing about it yet, or
    ("name", kind or None, the rest) when there is more to it, which may be a maker's name. None: it's about something else."""
    said = _low(text)
    if len(said) > 160 or _NOT.search(said):
        return None
    if _WHAT_ELSE.search(said) and not set(re.findall(r"[\w']+", said)) - _FILLER:
        return "what", None, ""
    adding = bool(_ADD.search(said))
    if not adding and not _HAVE.search(said):
        return None
    kind, left = None, said
    for each, words in _KIND:
        if words.search(said):
            kind, left = each, words.sub(" ", said)
            break
    else:
        left = _THINGS.sub(" ", said)
    rest = [word for word in re.findall(r"[\w'&+.-]*\w", left) if word not in _FILLER]
    if rest:
        return ("name", kind, " ".join(rest)) if adding and len(rest) <= 4 else None
    if kind:
        return "kind", kind, ""
    return ("what", None, "") if left != said else None


class Guide:
    """The questions that are open, at most one to each person."""

    def __init__(self, hass: HomeAssistant, data: ConsoleData) -> None:
        self.hass, self.data = hass, data
        self._asked: dict[str, Asked] = {}

    @callback
    def forget(self, user_id: str) -> None:
        self._asked.pop(user_id, None)

    async def answer(self, user_id: str | None, text: str) -> Said | None:
        """What Console says to this by itself, or None when it's for somebody else to answer."""
        if not user_id:
            return None
        asked = self._asked.pop(user_id, None)
        if asked and time.monotonic() - asked.at < ASKED_S and (said := await self._answered(user_id, asked, text)):
            return said
        if (wants := opening(text)) is None:
            return None
        what, kind, rest = wants
        if what == "name":
            domain = await self._named(kind, rest)
            if domain is None:
                return None
        elif kind and not _NEW.search(_low(text)) and not _HAVE.search(_low(text)) and self._have(kind):
            return None  # "set up the lights", in a house that has lights: about those, not new ones
        user = await self.hass.auth.async_get_user(user_id)
        if not user or not user.is_admin:
            return Said(wording.guide_member([u.name.split()[0] for u in await self.hass.auth.async_get_users() if u.is_admin and u.is_active and not u.system_generated and u.name]), ok=False)
        if what == "name":
            return await self._connect(user_id, domain, kind)
        return await self.open(user_id, kind, bluetooth=bool(kind and kind.key == "speakers" and _BLUETOOTH.search(_low(text))))

    async def open(self, user_id: str, kind: Kind | None, bluetooth: bool = False) -> Said:
        """The first question: what's here already comes before anything the person has to look up."""
        found = [row for row in await self._found() if kind is None or row["domain"] in kind.domains][:OFFERED]
        if found:
            does = {wording.guide_add(row["label"]): ("flow", row) for row in found}
            if len(found) > 1:
                does[wording.GUIDE_ALL] = ("all", found)
            does[wording.GUIDE_ELSE] = ("else",)
            return self._ask(user_id, Asked(kind, "found", does), wording.guide_found([row["label"] for row in found]))
        if kind is None:
            does = {label: ("kind", key) for key, label in wording.GUIDE_KINDS.items()}
            return self._ask(user_id, Asked(None, "what", does), wording.GUIDE_WHAT, {"/console-home/add": wording.GUIDE_SEE_ALL})
        if bluetooth:
            return await self._says(user_id, kind, wording.GUIDE_BLUETOOTH)
        return await self._name(user_id, kind)

    async def _name(self, user_id: str, kind: Kind, looked: bool = True) -> Said:
        names = await self._easy(kind.names)
        does: dict[str, tuple] = {name: ("name", domain) for name, domain in names.items()}
        words = wording.guide_name(self._have(kind) if looked else [], list(names)[:3], looked)
        return self._ask(user_id, Asked(kind, "name", {**does, wording.GUIDE_NO_NAME: ("unknown",)}), words)

    async def _says(self, user_id: str, kind: Kind, words: str = "", name: str = "") -> Said:
        says = await self._easy(kind.says)
        does: dict[str, tuple] = {label: ("name", domain) for label, domain in says.items()}
        return self._ask(user_id, Asked(kind, "says", {**does, wording.GUIDE_NONE: ("none",)}), words or wording.guide_says(list(says), name))

    async def _easy(self, names: dict[str, str]) -> dict[str, str]:
        """The names to offer: first those that don't send anyone to register with the maker. Any other can still be said."""
        need = await connect.needing_keys(self.hass)
        return dict([(name, domain) for name, domain in names.items() if domain not in need][:OFFERED]) or names

    @callback
    def _ask(self, user_id: str, asked: Asked, words: str, links: dict[str, str] | None = None) -> Said:
        self._asked[user_id] = asked
        return Said(words, list(asked.does), links or {})

    async def _answered(self, user_id: str, asked: Asked, text: str) -> Said | None:
        """The answer to an open question. None when it's about something else, and then the question is over."""
        said, kind = _low(text).strip(" .!?"), asked.kind
        does = next((what for label, what in asked.does.items() if _low(label) == said), None)
        if does is None and asked.step == "found":
            rows = [what[1] for what in asked.does.values() if what[0] == "flow"]
            named = [row for row in rows if _low(row["label"]) in said or _low(row["name"]) == said]
            if _ALL.search(said) and len(said.split()) <= 5 and not _COMMAND.search(said):
                does = ("all", rows)
            elif len(named) == 1:
                does = ("flow", named[0])
            elif extras.said(text) is not None:
                does = ("all", rows) if extras.said(text) else ("else",)
        if does is None and len(said.split()) <= 8 and _NOBODY_KNOWS.search(said):
            does = {"found": ("else",), "name": ("unknown",), "says": ("none",)}.get(asked.step)
        if does is None and asked.step == "what" and (each := kind_only(text)):
            does = ("kind", each.key)
        if does is None:
            return await self._called(user_id, asked, text)
        if does[0] == "kind":
            return await self.open(user_id, BY_KEY[does[1]])
        if does[0] == "name":
            return await self._connect(user_id, does[1], kind)
        if does[0] == "flow":
            return await self._add(user_id, [does[1]])
        if does[0] == "all":
            return await self._add(user_id, does[1])
        if does[0] == "else":
            return await self._name(user_id, kind, looked=False) if kind else Said(wording.GUIDE_TELL_ME)
        if does[0] == "unknown" and kind:
            return await self._says(user_id, kind)
        return Said(wording.guide_label(bool(kind and kind.key == "speakers")))

    async def _called(self, user_id: str, asked: Asked, text: str) -> Said | None:
        """They said a name: whose is it?"""
        name = clean(_LEAD.sub("", text)) or clean(text)
        if domain := await self._named(asked.kind, name):
            return await self._connect(user_id, domain, asked.kind)
        if asked.step == "found" or len(name.split()) > 3 or _COMMAND.search(text):
            return None
        service, near = await connect.find(self.hass, name)
        if service or await extras.search(self.hass, name, loosely=False):
            return await self._connect(user_id, name, asked.kind)
        if near:
            return self._ask(user_id, Asked(asked.kind, "name", {each: ("name", each) for each in near[:OFFERED]} | {wording.GUIDE_NONE: ("unknown",)}), wording.guide_near(near[:OFFERED]))
        if asked.kind and asked.step == "name":
            return await self._says(user_id, asked.kind, name=name)
        return None

    async def _named(self, kind: Kind | None, name: str) -> str | None:
        """Whose setup a maker's name means, when it can only mean that."""
        plain = connect.plain(name)
        for known in (kind.names, kind.says) if kind else ():
            for label, domain in known.items():
                if plain == connect.plain(label):
                    return domain
        service, _ = await connect.find(self.hass, name)
        if service and service.domain in KNOWN and plain in (connect.plain(service.name), connect.plain(service.brand), connect.plain(service.domain)):
            return service.brand
        return None

    async def _connect(self, user_id: str, what: str, kind: Kind | None) -> Said:
        """On into the setup itself, as the connect tool would."""
        out = await connect.start(self.hass, what, user_id)
        if out.get("status") == "ask_first":
            return Said(out["ask"], [wording.EXTRA_YES, wording.EXTRA_NO])
        words = connect.says(out, fetched=False) if out.get("status") else str(out.get("why") or out.get("steps") or "")
        return Said(words, links={out["link"]: out["label"]} if out.get("link") else {}, ok=bool(out.get("ok")), screen=out.get("screen"))

    async def _add(self, user_id: str, rows: list[dict[str, Any]]) -> Said:
        """Add what was found: each its own setup, all at once."""
        came = await asyncio.gather(*(connect.start_found(self.hass, row["domain"], row["flow_id"], row["label"], user_id) for row in rows))
        return Said("\n\n".join(dict.fromkeys(connect.says(out, fetched=False) for out in came)), links={out["link"]: out["label"] for out in came if out.get("link")}, ok=all(out["ok"] for out in came),
                    screen=next((out["screen"] for out in came if out.get("screen")), None) if len(came) == 1 else None)

    async def _found(self) -> list[dict[str, Any]]:
        """What's in the house that nobody added yet, each with a name to say. The same name twice is one offer."""
        rows: dict[str, dict[str, Any]] = {}
        for row in await catalog.found(self.hass):
            device, name = clean(row["device"]), clean(row["name"])
            label = f"{device} ({name})"[:NAME_MAX * 2] if device else name
            rows.setdefault(label, row | {"name": name, "label": label})
        return list(rows.values())

    def _have(self, kind: Kind) -> list[str]:
        return sorted({entry.title for entry in self.hass.config_entries.async_entries() if entry.domain in kind.domains and entry.source != "ignore"})[:3]
