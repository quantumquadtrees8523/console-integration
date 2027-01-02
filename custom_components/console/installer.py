"""Setting something up for a person: Console walks Home Assistant's own setup pages itself, and hands over only
for what truly needs a person (owner, 2026-12-23: "the agent should take it away and only yield control to the
human when it cannot do anything").

Home Assistant describes every setup as a run of pages: a form, a choice, a sign-in, a wait. For each page
Console asks who can answer it:

- **Console, with no AI:** a page that only asks whether to set this up, a field with one possible answer or its
  own default, where the house is, its country, language and time zone.
- **Console, with a model:** a plain choice left over (which region, which kind of device). It is shown the
  page's own words and a few facts about the house, never where the house is, and may say "I can't know".
- **The person:** a sign-in, a password, a code, an account, a button on a device, anything Console can't know, and
  **every page that would do something they didn't ask for** (erase, replace, switch off, accept terms). A page is
  pressed for them only when it says nothing more than "shall I set this up?" (`_only_asks`): the rule names what
  is safe, so a page nobody has seen yet goes to the person.

What a person types goes from their screen straight into Home Assistant's own setup. It is never given to a
model, never logged and never kept by Console (`test_what_a_person_types_reaches_no_model_and_no_file`).

A setup lives in memory only. Leaving the page keeps it for a while; stopping it leaves nothing behind.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass, field
from datetime import timedelta
import json
import logging
import re
import time
from typing import Any
import uuid

import probatio

from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.data_entry_flow import EVENT_DATA_ENTRY_FLOW_PROGRESSED, FlowResultType, InvalidData, UnknownFlow
from homeassistant.helpers import area_registry as ar, config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.translation import async_get_translations

from . import adapters, connect, extras, features, inference as own_or_console, openrouter, preferences, wording
from .const import EFFORT_FULL, PATH_SETUP

_LOGGER = logging.getLogger(__name__)

KEEP_S = 30 * 60  # how long a setup waits for its person before it's put away
PAGES = 25  # more than any real setup has between two answers from its person: one that goes round in circles stops here
TIDY = timedelta(minutes=5)
SETTLE_S = 12  # how long a new integration gets to bring its things in before Console says what arrived

SECRET = re.compile(r"pass|pin\b|^pin|code|token|key|secret|auth|2fa|otp|credential|psk|npsso|pswd|pwd|cert", re.IGNORECASE)
# Someone's own account or address: only they know it, and a model must never guess one.
THEIRS = re.compile(
    r"user(name)?$|e-?mail|account|login|phone|host|\bip|address|url|serial|(^|_| )ids?$|device_id|unique_id|mfa|contact|trusted|giid|agreement|"
    r"installation|\bvin\b|\bmac\b|vehicle|person|tracked|location|path|file|folder|sender|recipient", re.IGNORECASE,
)
# A choice whose words this house or its account wrote (a street, a phone number, a device's name) is the person's.
# These are the maker's own lists, whatever they hold: which region, which kind.
GENERAL = re.compile(r"region|country|language|server|type|model|version|generation|brand|protocol|mode|unit|currency|province|area$", re.IGNORECASE)
# What nobody may decide for a person: a page or a choice that says any of this is theirs, always.
RISKY = re.compile(
    r"eras|overw?rit|delet|remov|reset|replac|migrat|disabl|turn(ed)? off|unlock|format|wip(e|ing)|lost|cannot be undone|form_|new network|"
    r"\bterms\b|accept|agree|licen[cs]e|purchase|\bpay|subscri|charge|warning|not recommended|save (them|it|this)", re.IGNORECASE,
)
# A page with nothing to fill in that still needs hands: "press the button on the bridge", "enter this PIN on the TV".
HANDS = re.compile(
    r"\b(press|push|hold|tap|scan|unplug|plug in|turn on|switch on|authori[sz]e|visit|browse to|log ?in|sign ?in|go to|open the|"
    r"put .* in(to)? pairing|pairing mode|enter pin|pin code|accept the|within \d+ seconds)\b|\{(auth_?)?url\}|\{(pin|code|user_code)\}",
    re.IGNORECASE,
)
# A page whose own words put what the hands do after it's sent: the device only listens from then on. For an app with
# no adapter that says so (adapters.hands). Read from Home Assistant's own pages, 2026-12-31: four of them do it.
AFTERWARDS = re.compile(
    r"\b(?:after|once) (?:you )?(?:submit(?:ting)?|select|click|press)\b[*_ ]*(?:submit[*_]*|this form)?,?\s*|"
    r"^\s*(?:select|click|press) [*_]*submit[*_]*, then\s+", re.IGNORECASE,
)
# Where a device is on the network. Asked only when nothing was found by itself.
WHERE = re.compile(r"^(host|hostname|ip|ip_address|address|url|device_input)$", re.IGNORECASE)
ONLINE = re.compile(r"user|e-?mail|login|phone", re.IGNORECASE)
NONE_FOUND = ("no_devices_found", "no_discovered_devices", "discovery_timeout", "no_devices", "no_unpaired_devices", "no_bridges", "discover_timeout")
ASKS = re.compile(r"^\s*(do|would) you (want|like) to (set ?up|add|start|configure)\b[^?]*\?", re.IGNORECASE)
# Every way Home Assistant's own pages say "shall I set this up?", a sentence at a time (read from all 464 of its
# pages with nothing to fill in, 2026-12-23). A page made of these and nothing else is pressed for the person.
ONLY_ASKS = re.compile(
    r"^((do|would) you (want|like) to (set ?up|add|start (the )?set ?up|configure|enable|continue)\b[^,;]*|are you sure you want to set ?up\b.*|"
    r"(set ?up|add) [^,;]*\?|(set ?up|add) .* integration|(please )?confirm (adding|setting up|the configuration of)\b.*|"
    r"you are about to add\b.* to home assistant|home assistant has found an? .* on your network|"
    r"an? .* (was|has been) (found|discovered|detected)\b.*|(press|select) submit to (continue|begin|start) (setting up|set ?up)\b.*|"
    r"(controller uid|controller ip|host|model|firmware|device id|serial number): \S+( \S+: \S+)*)$", re.IGNORECASE,
)
HIDDEN = re.compile("pass|secret|token|key|psk|npsso|pswd|pwd", re.IGNORECASE)  # typed as dots, not letters
ADD, OPTIONS, REAUTH, RECONFIGURE = "add", "options", "reauth", "reconfigure"
CHANGED = ("reauth_successful", "reconfigure_successful")  # how Home Assistant says a change to something already here worked
PICKS = 300  # how many things of the house one list offers
# Home Assistant's own kinds of field that are a plain box here: a time, a date, a colour.
BOXES = {"time": "time", "date": "date", "datetime": "datetime", "duration": "duration", "color_rgb": "color", "color_temp": "number",
         "icon": "text", "template": "text", "entity": "thing", "device": "thing", "area": "thing"}
PLAIN_KINDS = {"string": "text", "integer": "number", "float": "number", "number": "number", "boolean": "boolean", "select": "select", "multi_select": "many"}


@dataclass
class Setup:
    """One thing being set up, and where it has got to."""

    domain: str
    name: str
    user_id: str | None
    language: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    flow_id: str | None = None
    status: str = "working"  # working, yours (waiting for the person), done, stopped
    log: list[dict[str, Any]] = field(default_factory=list)  # what Console did, in words
    ask: dict[str, Any] | None = None  # what it needs from the person
    result: dict[str, Any] | None = None
    entry_id: str | None = None
    tried: set[str] = field(default_factory=set)  # pages Console already answered once
    touched: float = field(default_factory=time.monotonic)
    # Only while a page is being answered; never shown, logged or given to a model.
    step: dict[str, Any] | None = None
    schema: Any = None
    mine: bool = False  # whether the last answer was Console's own
    filled: dict[str, Any] = field(default_factory=dict)
    found: bool = False  # Home Assistant had found it already: its own setup of it, not one Console began
    given: bool = False  # the person has answered a page: what the next ones say can be about them
    over: bool = False  # stopped while a page was still on its way
    pages: int = 0  # answered by Console since its person last did
    turn: int = 0  # how often it has been handed over
    extra: extras.Extra | None = None  # the add-on it was fetched with, after a yes to exactly that
    then: str = ""  # what to do at the device once the page has been sent, while it listens; never shown before
    from_vault: dict[str, str] = field(default_factory=dict)  # field -> the vault entry its value came from (vault.py)
    how: str = "add"  # or a change to something already here: options, reauth (signing in again), reconfigure

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "domain": self.domain, "name": self.name, "status": self.status, "log": self.log,
                "ask": self.ask, "turn": self.turn, "result": self.result} | ({} if self.how == ADD else {"how": self.how})

    @property
    def page(self) -> str:
        """Where Home Assistant keeps the words of this setup's pages."""
        return f"component.{self.domain}.{'options' if self.how == OPTIONS else 'config'}"


def fields_of(schema: Any) -> list[dict[str, Any]]:
    """A page's fields as Home Assistant's own setup window is given them."""
    if schema is None:
        return []
    rows = probatio.to_field_list(schema, custom_serializer=cv.custom_serializer)
    return rows if isinstance(rows, list) else []


def asked_as_passwords(setup: Setup) -> set[str]:
    """The fields of the page a setup waits on that the integration itself asks for as a password: its own page types
    them as dots. A field Console only hides because of its name or its adapter isn't one (vault.takes)."""
    return {str(row["name"]) for row in _opened(fields_of(setup.schema), {}) if _kind(row) == "password"}


def _kind(row: dict[str, Any]) -> str:
    """text, password, number, boolean, select, many, lines, time, date, datetime, duration, color, location, constant, or
    "window" for one that can't be drawn here."""
    if selector := row.get("selector"):
        name, how = next(iter(selector.items()))
        how = how or {}
        if name == "text":
            return "password" if how.get("type") == "password" else "lines" if how.get("multiple") else "text"
        if name == "select":
            return "many" if how.get("multiple") else "select"
        if name in ("number", "boolean", "location", "country", "language", "timezone"):
            return "text" if name == "timezone" else name
        if name == "constant":
            return "constant"
        if BOXES.get(name) == "thing":  # one of the house's own things, picked by its name
            return "many" if how.get("multiple") else "select"
        return "serial" if name == "serial_port" else BOXES.get(name, "window")
    if row.get("type") == "expandable":
        return "section"
    return PLAIN_KINDS.get(str(row.get("type")), "window")


def _thing(row: dict[str, Any]) -> bool:
    """Whether a field picks one of the house's own things: a device, a room, something a device has."""
    return BOXES.get(next(iter(row.get("selector") or {}), "")) == "thing"


def _opened(rows: list[dict[str, Any]], known: dict[str, Any]) -> list[dict[str, Any]]:
    """A page's fields with each folded part that still needs an answer opened out: a field in one is "part.field"."""
    out: list[dict[str, Any]] = []
    for row in rows:
        if _kind(row) == "section" and row["name"] not in known:
            out += [{**inner, "name": f"{row['name']}.{inner['name']}", "in": str(row["name"])} for inner in row.get("schema") or []]
        else:
            out.append(row)
    return out


def _for_box(kind: str, value: Any) -> Any:
    """A value as the box on the screen takes it."""
    if kind == "lines" and isinstance(value, (list, tuple)):
        return "\n".join(str(v) for v in value)
    if kind == "color" and isinstance(value, (list, tuple)) and len(value) == 3:
        return "#" + "".join(f"{int(v):02x}" for v in value)
    return value


def _options(row: dict[str, Any]) -> list[tuple[str, str]]:
    """What can be picked, as (value, words)."""
    raw = ((row.get("selector") or {}).get("select") or {}).get("options") if row.get("selector") else row.get("options")
    if isinstance(raw, dict):
        return [(str(k), str(v)) for k, v in raw.items()]
    out = []
    for option in raw or []:
        if isinstance(option, dict):
            out.append((str(option.get("value")), str(option.get("label") or option.get("value"))))
        elif isinstance(option, (list, tuple)) and len(option) == 2:
            out.append((str(option[0]), str(option[1])))
        else:
            out.append((str(option), str(option)))
    return out


def _given(row: dict[str, Any]) -> Any:
    """The value the page already suggests, or None."""
    if row.get("default") not in (None, ""):
        return row["default"]
    return (row.get("description") or {}).get("suggested_value") if isinstance(row.get("description"), dict) else None


def is_secret(row: dict[str, Any], label: str = "") -> bool:
    """Something typed that nobody else may see. A tick box or a list never is one."""
    kind = _kind(row)
    return kind == "password" or (kind not in ("boolean", "select", "many", "section") and bool(SECRET.search(f"{row.get('name')} {label}")))


def _only_asks(text: str) -> bool:
    """Whether a page's words are nothing more than "shall I set this up?"."""
    plain = re.sub(r"[*`_]{1,3}(?=\S)|(?<=\S)[*`]{1,3}|'$", "", text.strip())
    said = [part.strip(" .'") for part in re.split(r"(?<=[?!])\s+|(?<=\w\w\.)\s+|(?<=\}\.)\s+|\n+", plain)]
    return bool(plain) and not RISKY.search(plain) and all(ONLY_ASKS.match(part) for part in said if part)


def _shown(text: str | None, placeholders: dict[str, Any] | None) -> str:
    """Home Assistant's own words with the names filled in, as plain sentences."""
    out = text or ""
    for key, value in (placeholders or {}).items():
        out = out.replace("{" + key + "}", str(value))
    out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)
    out = re.sub(r"(?m)^\s*<?https?://\S+>?\s*$\n?", "", out)  # an address on a line of its own is a button instead
    out = re.sub(r"\b(select|click|press|tap)( on)? [*'\"]*submit[*'\"]*", f"tap {wording.SETUP_GO_ON}", out, flags=re.IGNORECASE)
    return re.sub(r"[*`_#]{1,3}(?=\S)|(?<=\S)[*`]{1,3}", "", out).strip()


def _first_up(text: str) -> str:
    """Each sentence with its capital, after the words that opened it were taken out."""
    return re.sub(r"(^|\. )([a-z])", lambda found: found[1] + found[2].upper(), text)


def _links(text: str | None, placeholders: dict[str, Any] | None) -> list[str]:
    """Web addresses a page wants opened: the ones in its words, and any it was given to show."""
    filled = text or ""
    for key, value in (placeholders or {}).items():
        filled = filled.replace("{" + key + "}", str(value))
    return list(dict.fromkeys(u.rstrip(".,)*`") for u in re.findall(r"https?://[^\s<>\"')\]]+", filled)))[:3]


def _json(text: str) -> dict[str, Any]:
    """The one JSON object in a model's answer, or an empty one."""
    with contextlib.suppress(ValueError):
        got = json.loads(text[text.index("{") : text.rindex("}") + 1])
        return got if isinstance(got, dict) else {}
    return {}


class Installer:
    """Every setup running in this house now."""

    def __init__(self, hass: HomeAssistant, data) -> None:
        self.hass, self.data = hass, data
        self.setups: dict[str, Setup] = {}
        self._listeners: dict[str, set[Callable[[dict[str, Any]], None]]] = {}
        self._waiting: dict[str, asyncio.Event] = {}

    @callback
    def start_listening(self) -> Callable[[], None]:
        """Home Assistant says when a sign-in finished elsewhere, or a device did what it was asked."""
        stops = [self.hass.bus.async_listen(EVENT_DATA_ENTRY_FLOW_PROGRESSED, self._moved_on),
                 async_track_time_interval(self.hass, self._put_away, TIDY, name="console setups")]
        return lambda: [stop() for stop in stops] and None

    # --- what a screen can ask for ----------------------------------------------------------------------

    async def start(self, domain: str, user_id: str | None, language: str, flow_id: str | None = None) -> Setup:
        """Set one thing up, or go on with the same person's setup of it that's already open."""
        # --- the house's own music (music_spotify.py): there, Spotify is connected by Console, not through these pages ---
        from . import music_spotify  # noqa: PLC0415 (it reads this file)

        if (own := await music_spotify.setup_for(self, domain, user_id, language, flow_id)) is not None:
            return own
        self._put_away()
        for setup in self.setups.values():
            if setup.how == ADD and setup.domain == domain and setup.user_id == user_id and setup.status in ("working", "yours") and flow_id in (None, setup.flow_id):
                return setup
        service, _ = await connect.find(self.hass, domain)
        name = service.name if service else domain
        setup = Setup(service.domain if service else domain, name, user_id, language)
        self.setups[setup.id] = setup
        if service is None or not service.config_flow:
            self._stop(setup, wording.connect_by_hand(name))
            return setup
        if flow_id and self._taken(flow_id, setup):  # what somebody typed there is theirs, and so is the rest of it
            self._stop(setup, wording.setup_someone_elses(name))
            return setup
        if await connect.needs_key(self.hass, setup.domain):
            why, link = adapters.key_from(self.hass, setup.domain, name)  # the app's own record may say where its key comes from
            self._stop(setup, why, link=link, label=wording.connect_key_label(name))
            return setup
        self._say(setup, wording.setup_opening(name))
        self._go(setup, self._open(setup, flow_id))
        return setup

    async def change(self, entry_id: str, how: str, user_id: str | None, language: str) -> Setup | None:
        """Change something that's already here: its options, its sign-in, or where it's reached. The same pages, walked
        the same way, except that every one of them is its person's: nothing about what they already have is decided
        for them, and no model sees any of it. None when it isn't here, or has nothing of that kind to change."""
        self._put_away()
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is None or how not in (OPTIONS, REAUTH, RECONFIGURE):
            return None
        if (how == OPTIONS and not entry.supports_options) or (how == RECONFIGURE and not entry.supports_reconfigure):
            return None
        for setup in self.setups.values():
            if setup.how == how and setup.entry_id == entry_id and setup.user_id == user_id and setup.status in ("working", "yours"):
                return setup
        setup = Setup(entry.domain, entry.title or entry.domain, user_id, language, how=how, entry_id=entry_id)
        self.setups[setup.id] = setup
        self._go(setup, self._open_change(setup, entry))
        return setup

    async def _open_change(self, setup: Setup, entry: ConfigEntry) -> None:
        flows = self.hass.config_entries.flow
        if setup.how == OPTIONS:
            result = await self.hass.config_entries.options.async_init(entry.entry_id, context={"source": SOURCE_USER})
        elif setup.how == RECONFIGURE:
            result = await flows.async_init(entry.domain, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
        else:
            # Home Assistant may have asked for the sign-in already, when it stopped working: that one is gone on with.
            asked = [f for f in flows.async_progress_by_handler(entry.domain, match_context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id})
                     if not self._taken(f["flow_id"], setup)]
            if asked:
                setup.flow_id, setup.found = asked[0]["flow_id"], True
                result = await flows.async_configure(setup.flow_id)
            else:
                result = await flows.async_init(entry.domain, data=dict(entry.data), context={
                    "source": SOURCE_REAUTH, "entry_id": entry.entry_id, "title_placeholders": {"name": entry.title}, "unique_id": entry.unique_id})
        await self._read(setup, result)

    def _flows(self, setup: Setup):
        return self.hass.config_entries.options if setup.how == OPTIONS else self.hass.config_entries.flow

    @callback
    def fetch(self, extra: extras.Extra, user_id: str | None, language: str) -> Setup:
        """Get an add-on somebody just said yes to, and set it up (extras.py)."""
        for setup in self.setups.values():
            if setup.domain == extra.domain and setup.user_id == user_id and setup.status in ("working", "yours"):
                return setup
        setup = Setup(extra.domain, extra.name, user_id, language, extra=extra)
        self.setups[setup.id] = setup
        self._say(setup, wording.extra_getting(extra.name))
        self._go(setup, self._fetch(setup, extra))
        return setup

    async def _fetch(self, setup: Setup, extra: extras.Extra) -> None:
        why = await extras.download(self.hass, extra)
        if setup.over:  # stopped meanwhile: it isn't set up, and its files go again
            await extras.take_out(self.hass, extra.id)
        elif why:
            self._stop(setup, why)
        else:
            self.data.extras.half_done(extra)
            self._say(setup, wording.setup_opening(setup.name))
            await self._open(setup, None)

    @callback
    def open_for(self, domain: str, user_id: str | None) -> Setup | None:
        """This person's setup of one thing that is still going, or just finished."""
        self._put_away()
        return next((s for s in reversed(self.setups.values()) if s.how == ADD and s.domain == domain and s.user_id == user_id and s.status != "stopped"), None)

    async def answer(self, setup_id: str, values: dict[str, Any]) -> Setup:
        """What the person typed, chose or did. It goes into Home Assistant's own setup and nowhere else."""
        setup = self.setups[setup_id]
        # --- the house's own music (music_spotify.py): its setup isn't one of Home Assistant's, and takes its own answers ---
        from . import music_spotify  # noqa: PLC0415 (it reads this file)

        if (own := music_spotify.driver_of(self.hass, setup_id)) is not None:
            return own.answer(values)
        if setup.status != "yours" or not setup.ask:
            return setup
        kind, asked = setup.ask["kind"], setup.ask
        setup.mine, setup.given, setup.pages = False, True, 0
        setup.ask, setup.status, setup.touched = None, "working", time.monotonic()
        if kind == "choose":
            picked = str(values.get("choice"))
            if picked not in [o["value"] for o in asked["options"]]:
                setup.ask, setup.status = asked, "yours"
                return setup
            self._go(setup, self._configure(setup, {"next_step_id": picked}))
        elif kind == "fields":
            known = {row["name"]: row for row in asked["fields"]}
            typed = {k: v for k, v in values.items() if k in known and v not in (None, "")}
            sent = {k: dict(v) if isinstance(v, dict) else v for k, v in setup.filled.items()}
            for name, value in self._typed(known, typed).items():
                if part := known[name].get("in"):  # a field in a folded part of the page goes back inside it
                    sent.setdefault(part, {})[name[len(part) + 1 :]] = value
                else:
                    sent[name] = value
            self._go(setup, self._configure(setup, sent))
        elif setup.then:  # the device listens from now on, so now is when it's pressed
            self._go(setup, self._configure(setup, {}))
            self._needs(setup, {"kind": "wait", "title": setup.then, "text": "", "links": [], "listening": True})
            setup.then = ""
            return setup
        elif asked.get("listening"):  # nothing to answer: the device does, and one page is never sent twice at once
            setup.ask, setup.status = asked, "yours"
            return setup
        else:  # they did what the page asked: pressed the button, signed in
            self._go(setup, self._configure(setup, {} if kind == "do" else None))
        self.changed(setup)
        return setup

    async def fill(self, setup_id: str, refs: dict[str, Any]) -> str | None:
        """Answer the page a setup is waiting on with what the vault holds: `refs` is field -> "vault:<id>", from the agent,
        which never sees a value. A secret only goes in a field that asks for one, and a username in one that asks for the
        account. None when the page was answered, or why not, in words safe for a model. Nothing is answered by halves."""
        from . import vault  # noqa: PLC0415 (it reads this file)

        setup = self.setups.get(setup_id)
        if setup is None or setup.status != "yours" or not setup.ask or setup.ask["kind"] != "fields":
            return wording.SETUP_NOT_WAITING
        kept, values, sources, dots = self.data.vault, {}, {}, asked_as_passwords(setup)
        rows = {row["name"]: row for row in setup.ask["fields"]}
        for name, wanted in refs.items():
            row, entry_id = rows.get(str(name)), vault.ref(wanted)
            if row is None or entry_id is None or kept.row(entry_id) is None:
                return wording.setup_no_such_field(str(name)) if row is None else wording.VAULT_GONE
            if row["kind"] not in ("text", "password"):
                return wording.VAULT_NOT_THAT_FIELD
            value = kept.value_for(entry_id, row["name"], row["name"] in dots)
            if value is None:
                return wording.VAULT_NOT_THAT_FIELD if vault.takes(row["name"], row["name"] in dots) is None else wording.VAULT_EMPTY
            values[row["name"]], sources[row["name"]] = value, entry_id
        if missing := [row["label"] for row in rows.values() if row["required"] and row["name"] not in values and row.get("value") in (None, "")]:
            return wording.setup_still_needs(missing)
        setup.from_vault |= sources
        await self.answer(setup_id, {name: row["value"] for name, row in rows.items() if row.get("value") not in (None, "")} | values)
        return None

    @callback
    def cancel(self, setup_id: str) -> None:
        if setup := self.setups.pop(setup_id, None):
            going, setup.status, setup.over = setup.status in ("working", "yours"), "stopped", True
            setup.result = setup.result or {"why": wording.SETUP_LEFT}
            if going:
                self._leave(setup)
            self._listeners.pop(setup_id, None)
            if event := self._waiting.pop(setup_id, None):
                event.set()
            self.data.tasks.changed()

    @callback
    def cancel_since(self, user_id: str | None, since: float) -> None:
        """Stop in a chat also stops what that chat had just begun to set up. One that waits for its person stays."""
        for setup in [s for s in self.setups.values() if s.user_id == user_id and s.status == "working" and s.touched >= since]:
            self.cancel(setup.id)

    @callback
    def _leave(self, setup: Setup) -> None:
        """Leave Home Assistant's own setup window as it was: nothing half done stays open. Something it had found by
        itself stays found: one its person had answered goes, with what they typed, and is found afresh. A change to something already here is left the same way."""
        if setup.flow_id and (setup.how != ADD or not setup.entry_id) and (setup.given or not setup.found):
            flows = self._flows(setup)
            again = getattr(flows, "_progress", {}).get(setup.flow_id) if setup.found and setup.how == ADD else None
            with contextlib.suppress(UnknownFlow):
                flows.async_abort(setup.flow_id)
                if again is not None:  # nothing would find it a second time, and "skip it" isn't "never"
                    context = {k: v for k, v in again.context.items() if k in ("source", "discovery_key")}
                    self.hass.async_create_task(flows.async_init(setup.domain, context=context, data=again.init_data), f"console found {setup.domain}")

    def _taken(self, flow_id: str, mine: Setup) -> bool:
        return any(s is not mine and s.flow_id == flow_id and s.status in ("working", "yours") for s in self.setups.values())

    async def remove(self, setup_id: str) -> bool:
        """Undo a finished setup: take what it added out of Home Assistant again."""
        # --- the house's own music (music_spotify.py): a Spotify account it connected is taken out of the music, not here ---
        from . import music_spotify  # noqa: PLC0415 (it reads this file)

        if (own := await music_spotify.take_out(self, setup_id)) is not None:
            return own
        setup = self.setups.get(setup_id)
        if not setup or setup.how != ADD or not setup.entry_id or not self.hass.config_entries.async_get_entry(setup.entry_id):
            return False
        await self.hass.config_entries.async_remove(setup.entry_id)
        if setup.extra:
            await extras.take_out(self.hass, setup.extra.id)
        self.setups.pop(setup_id, None)
        return True

    @callback
    def room(self, setup_id: str, device_id: str, area_id: str) -> bool:
        """Put one of the new devices in a room."""
        setup = self.setups.get(setup_id)
        if not setup or not setup.result or not ar.async_get(self.hass).async_get_area(area_id):
            return False
        row = next((d for d in setup.result["devices"] if d["id"] == device_id), None)
        if row is None:
            return False
        dr.async_get(self.hass).async_update_device(device_id, area_id=area_id)
        row["room"] = area_id
        self.changed(setup)
        return True

    @callback
    def follow(self, setup_id: str, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        self._listeners.setdefault(setup_id, set()).add(listener)
        return lambda: self._listeners.get(setup_id, set()).discard(listener)

    async def settled(self, setup: Setup, timeout: float) -> None:
        """Wait until a setup needs its person or is over (what the chat does before it answers)."""
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(timeout):
                while setup.status == "working":
                    event = self._waiting.setdefault(setup.id, asyncio.Event())
                    event.clear()
                    await event.wait()

    # --- walking the pages ------------------------------------------------------------------------------

    @callback
    def changed(self, setup: Setup) -> None:
        self.data.tasks.changed()
        if event := self._waiting.get(setup.id):
            event.set()
        for listener in list(self._listeners.get(setup.id, ())):
            listener(setup.view())

    @callback
    def _say(self, setup: Setup, text: str) -> None:
        setup.log.append({"text": text})
        self.changed(setup)

    @callback
    def _stop(self, setup: Setup, why: str, link: str | None = None, label: str | None = None, skip: bool = False) -> None:
        """`skip`: trying again would end the same way, so a screen offers to go on without it."""
        self._leave(setup)
        setup.status, setup.ask, setup.filled, setup.step, setup.schema = "stopped", None, {}, None, None
        setup.result = {"why": why} | ({"link": link, "label": label} if link else {}) | ({"skip": True} if skip else {})
        self.changed(setup)

    @callback
    def _needs(self, setup: Setup, ask: dict[str, Any]) -> None:
        setup.status, setup.ask, setup.touched, setup.turn = "yours", ask, time.monotonic(), setup.turn + 1
        self.changed(setup)

    @callback
    def _put_away(self, _now: Any = None) -> None:
        for setup in [s for s in self.setups.values() if time.monotonic() - s.touched > KEEP_S]:
            self.cancel(setup.id)

    @callback
    def _go(self, setup: Setup, work) -> None:
        async def run() -> None:
            try:
                await work
            except Exception as error:  # noqa: BLE001  (any integration's own code runs in here)
                if setup.over:
                    return
                # The kind of failure only: its text can hold what the person typed.
                _LOGGER.warning("Console: setting up %s stopped (%s)", setup.domain, type(error).__name__)
                self._stop(setup, wording.setup_broke(setup.name))
                setup.result["broke"] = True

        self.hass.async_create_task(run(), f"console setup {setup.domain}")

    async def _open(self, setup: Setup, flow_id: str | None) -> None:
        """Start on what Home Assistant already found on the network when there is just one, else from its first page."""
        flows = self.hass.config_entries.flow
        found = [f for f in flows.async_progress_by_handler(setup.domain)
                 if f["context"].get("source") not in (SOURCE_USER, "reauth", "reconfigure") and not self._taken(f["flow_id"], setup)]
        if flow_id is None and len(found) == 1:
            flow_id = found[0]["flow_id"]
        if flow_id:
            setup.flow_id, setup.found = flow_id, True
            self._say(setup, wording.SETUP_FOUND)
            try:
                result = await flows.async_configure(flow_id)
            except UnknownFlow:
                setup.found = False
                result = await flows.async_init(setup.domain, context={"source": SOURCE_USER})
        else:
            result = await flows.async_init(setup.domain, context={"source": SOURCE_USER})
        await self._read(setup, result)

    async def _configure(self, setup: Setup, values: dict[str, Any] | None) -> None:
        schema = setup.schema
        setup.filled = {}
        try:
            result = await self._flows(setup).async_configure(setup.flow_id, values)
        except InvalidData as error:
            # The page itself refused a value (a number that isn't one). Ask the person for the whole page.
            names = {str(path) for path in (error.schema_errors or {})}
            step = setup.step or {}
            await self._ask_page(setup, step, fields_of(schema), {}, {name: wording.SETUP_CHECK_FIELD for name in names})
            return
        except UnknownFlow:
            if not setup.over:
                self._stop(setup, wording.setup_expired(setup.name))
            return
        if setup.status == "yours" and not setup.over:  # it listened, and heard something or gave up: Console's turn again
            setup.ask, setup.status = None, "working"
        await self._read(setup, result)

    @callback
    def _moved_on(self, event: Event) -> None:
        setup = next((s for s in self.setups.values() if s.flow_id == event.data.get("flow_id") and s.status in ("working", "yours")), None)
        if setup and (setup.step or {}).get("type") in (FlowResultType.EXTERNAL_STEP, FlowResultType.SHOW_PROGRESS):
            setup.ask, setup.status = None, "working"
            self._go(setup, self._configure(setup, None))

    async def _words(self, setup: Setup, language: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for category in ("options" if setup.how == OPTIONS else "config", "selector"):
            out |= await async_get_translations(self.hass, language, category, [setup.domain])
        return out

    async def _read(self, setup: Setup, result: dict[str, Any]) -> None:
        """One page: answer it, or hand it over."""
        while setup.pages < PAGES:
            setup.pages += 1
            setup.flow_id = result.get("flow_id") or setup.flow_id
            if setup.over:  # stopped while this page was on its way: nothing of it stays
                if result["type"] is FlowResultType.CREATE_ENTRY and setup.how == ADD:
                    await self.hass.config_entries.async_remove(result["result"].entry_id)
                self._leave(setup)
                return
            setup.step, setup.schema = {k: v for k, v in result.items() if k != "data_schema"}, result.get("data_schema")
            kind = result["type"]
            if kind is FlowResultType.CREATE_ENTRY and setup.how != ADD:
                self._went_in(setup)
                return
            if kind is FlowResultType.CREATE_ENTRY:
                await self._finish(setup, result["result"])
                return
            if kind is FlowResultType.ABORT:
                await self._aborted(setup, result)
                return
            if kind is FlowResultType.EXTERNAL_STEP:
                self._needs(setup, {"kind": "sign_in", "title": wording.setup_sign_in(setup.name), "text": wording.SETUP_SIGN_IN,
                                    "link": result.get("url"), "label": wording.setup_sign_in(setup.name)})
                return
            if kind in (FlowResultType.EXTERNAL_STEP_DONE, FlowResultType.SHOW_PROGRESS_DONE):
                answer: dict[str, Any] | None = None
            elif kind is FlowResultType.SHOW_PROGRESS:
                await self._watch(setup, result)
                return
            elif kind is FlowResultType.MENU:
                picked = await self._pick(setup, result)
                if picked is None:
                    return
                answer = {"next_step_id": picked}
            elif kind is FlowResultType.FORM:
                answer = await self._fill(setup, result)
                if answer is None:
                    return
            else:
                self._stop(setup, wording.setup_broke(setup.name))
                return
            if setup.over:  # stopped while Console was looking at the page: it isn't answered
                self._leave(setup)
                return
            setup.mine = True
            try:
                result = await self._flows(setup).async_configure(setup.flow_id, answer)
            except InvalidData:
                # Console's own answer didn't fit the page: the person gets it, with nothing filled in for them.
                await self._ask_page(setup, result, fields_of(result.get("data_schema")), {}, {})
                return
        self._stop(setup, wording.setup_broke(setup.name))

    async def _watch(self, setup: Setup, result: dict[str, Any]) -> None:
        """A wait: the device is doing something, and may want a hand."""
        words, english = await self._words(setup, setup.language), await self._words(setup, "en")
        key = f"{setup.page}.progress.{result.get('progress_action')}"
        text = _shown(words.get(key) or english.get(key), result.get("description_placeholders"))
        if text and HANDS.search(english.get(key) or ""):
            self._needs(setup, {"kind": "wait", "title": wording.SETUP_YOUR_TURN, "text": text, "links": _links(english.get(key), result.get("description_placeholders"))})
        elif text:
            self._say(setup, text)

    async def _fill(self, setup: Setup, step: dict[str, Any]) -> dict[str, Any] | None:
        """The answer to a form, or None when the person has been asked instead."""
        rows, errors = fields_of(step.get("data_schema")), step.get("errors") or {}
        english = await self._words(setup, "en")
        page = f"{setup.page}.step.{step['step_id']}"
        text = english.get(f"{page}.description") or ""
        title = english.get(f"{page}.title") or ""
        if setup.how != ADD:  # what they already have is theirs to change: every page, with what's there now filled in
            if rows:
                await self._ask_page(setup, step, rows, {str(r["name"]): v for r in rows if (v := _given(r)) is not None and not is_secret(r)}, errors)
            else:
                await self._ask_hands(setup, step, errors, did=bool(HANDS.search(text)))
            return None
        if not rows:
            rest = ASKS.sub("", text)
            # The first page of what they just asked for, with nothing on it: they already said yes to that.
            blank = not text and not title and step["step_id"] == SOURCE_USER and setup.pages == 1
            popup = bool(ASKS.match(text)) and "popup on your" in rest and not RISKY.search(text)  # it asks on its own screen next
            again, setup.tried = step["step_id"] in setup.tried, setup.tried | {step["step_id"]}
            if errors or again or not (blank or popup or _only_asks(text or title)):
                await self._ask_hands(setup, step, errors, did=bool(HANDS.search(rest)))
                return None
            words = await self._words(setup, setup.language)
            shown = _shown(ASKS.sub("", words.get(f"{page}.description") or text), step.get("description_placeholders")) if popup else ""
            self._say(setup, shown or wording.SETUP_CONFIRMED)
            return {}
        if any(_kind(r) == "serial" for r in rows):
            if not (ports := await self._sticks()):
                self._stop(setup, wording.setup_no_stick(setup.name))
                return None
            rows = [{**r, "selector": {"select": {"options": ports}}} if _kind(r) == "serial" else r for r in rows]
        known, left = self._without_ai(rows)
        # After the rules, the app's own record (adapters.py): a default it gives, a key the vault holds. Never through a model.
        known |= await adapters.answers(self.hass, setup.domain, rows, known, _kind, _options)
        left = [r for r in left if r["name"] not in known]
        again = step["step_id"] in setup.tried
        setup.tried.add(step["step_id"])
        person = [r for r in left if not self._for_model(setup, english, step, r)]
        plain = [r for r in left if r not in person]
        if RISKY.search(" ".join((text, title))):  # it does more than set something up: they see all of it first
            await self._ask_page(setup, step, rows, known, errors)
            return None
        if errors or again:  # Console's answer, or theirs, didn't work: the person sees the page and what it said
            await self._ask_page(setup, step, rows, known, errors)
            return None
        if plain:
            chosen = await self._ask_model(setup, english, step, plain)
            known |= chosen
            person += [r for r in plain if r["name"] not in chosen]
        if person:
            # While they're here: a password or an account the page calls optional, which many homes do need.
            person += [r for r in rows if not r.get("required") and r["name"] not in known and (is_secret(r) or THEIRS.search(str(r["name"]))) and _kind(r) in ("text", "password")]
            await self._ask_page(setup, step, [r for r in rows if r in person], known, {})
            return None
        self._say(setup, wording.setup_filled([self._label(setup, english, step, r["name"]) for r in rows if r["name"] in known and r in plain]))
        return known

    def _for_model(self, setup: Setup, english: dict[str, str], step: dict[str, Any], row: dict[str, Any]) -> bool:
        """Whether a field may be put to a model: never a secret, an account or an address, never one only Home
        Assistant can draw, and a list only when its maker wrote the words on it."""
        label, name = self._label(setup, english, step, row["name"]), str(row["name"])
        if adapters.ask_of(self.hass, setup.domain, name):  # what the app's own record speaks of is Console's or the person's
            return False
        if _kind(row) in ("window", "section", "password", "lines") or _thing(row) or SECRET.search(f"{name} {label}") or THEIRS.search(name) or THEIRS.search(label):
            return False
        if not (options := _options(row)):
            return True
        key = ((row.get("selector") or {}).get("select") or {}).get("translation_key")
        if RISKY.search(" ".join(f"{value} {means}" for value, means in options)):
            return False
        if key and all(f"component.{setup.domain}.selector.{key}.options.{value}" in english for value, _ in options):
            return True
        return not setup.given and bool(GENERAL.search(name))

    async def _sticks(self) -> list[dict[str, str]]:
        """What's plugged into this box's USB ports, by name."""
        if "usb" not in self.hass.config.components:
            return []
        from homeassistant.components import usb  # noqa: PLC0415 (it needs packages only a house that uses it has)

        ports = [p for p in await usb.async_scan_serial_ports(self.hass) if isinstance(p, usb.USBDevice)]
        return [{"value": p.device, "label": " ".join(dict.fromkeys(x for x in (p.manufacturer, p.description) if x)) or p.device} for p in ports]

    def _without_ai(self, rows: list[dict[str, Any]], folded: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """What Console knows already, and the fields that still need an answer."""
        config, known, left = self.hass.config, {}, []
        house = {"country": config.country, "language": config.language, "time_zone": config.time_zone, "timezone": config.time_zone,
                 "latitude": config.latitude, "longitude": config.longitude, "elevation": config.elevation}
        for row in rows:
            name, kind, options = str(row["name"]), _kind(row), _options(row)
            if kind == "section":  # a folded part of the page: left as it is when all of it may be
                inner, open_ = self._without_ai(row.get("schema") or [], folded=True)
                if open_:
                    left.append(row)
                else:
                    known[name] = inner
            elif kind == "location":
                known[name] = {"latitude": config.latitude, "longitude": config.longitude}
            elif kind == "constant":
                known[name] = ((row.get("selector") or {}).get("constant") or {}).get("value", True)
            elif name in house and house[name] not in (None, "") and (not options or str(house[name]) in dict(options)):
                known[name] = house[name]
            elif (given := _given(row)) is not None and not is_secret(row) and not (kind == "boolean" and given and RISKY.search(name)):
                known[name] = given
            elif kind == "select" and options and (len(options) == 1 or (folded and row.get("required"))):  # as Home Assistant's own window does
                known[name] = options[0][0]
            elif kind == "boolean":
                known[name] = False
            elif row.get("required"):
                left.append(row)
        return known, left

    async def _ask_model(self, setup: Setup, english: dict[str, str], step: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        """A model's answers to plain fields, checked against what the page allows. The page's own wording goes to it
        with its blanks left blank: they can hold a name, an address or a code."""
        page = f"{setup.page}.step.{step['step_id']}"
        asked = [{"field": r["name"], "label": self._label(setup, english, step, r["name"]), "help": english.get(f"{page}.data_description.{r['name']}", ""),
                  "type": _kind(r), **({"options": [{"value": v, "means": w} for v, w in _options(r)[:60]]} if _options(r) else {})} for r in rows]
        got = await self._model({"page": english.get(f"{page}.title", ""), "says": english.get(f"{page}.description", ""), "fields": asked}, setup)
        values, out = got.get("values") if isinstance(got.get("values"), dict) else {}, {}
        for row in rows:
            value, options = values.get(row["name"]), dict(_options(row))
            if value in (None, "") or (options and str(value) not in options) or not isinstance(value, (str, int, float, bool)):
                continue
            out[row["name"]] = value
        return out

    async def _pick(self, setup: Setup, step: dict[str, Any]) -> str | None:
        """Which way to go at a fork. None when the person has been asked."""
        raw = step.get("menu_options") or []
        words, english = await self._words(setup, setup.language), await self._words(setup, "en")
        page = f"{setup.page}.step.{step['step_id']}"
        def named(source: dict[str, str]) -> dict[str, str]:
            return {o: (raw[o] if isinstance(raw, dict) else None) or source.get(f"{page}.menu_options.{o}") or o.replace("_", " ").capitalize() for o in raw}
        options = named(english)
        if len(options) == 1:
            return next(iter(options))
        ask_first = wording.SETUP_ASK_FIRST.get(setup.domain)
        theirs = ask_first or RISKY.search(" ".join([english.get(f"{page}.title", ""), english.get(f"{page}.description", ""), *options, *options.values()]))
        if theirs or setup.how != ADD:  # one of these ways undoes something, or it's about what they already have: nobody picks it for them
            setup.tried.add(step["step_id"])
        best = [o for o, means in options.items() if "recommended" in means.lower()]
        if len(best) == 1 and step["step_id"] not in setup.tried:  # its maker says which
            setup.tried.add(step["step_id"])
            self._say(setup, wording.setup_chose(re.sub(r"\s*\([^)]*\)\s*$", "", named(words)[best[0]])))
            return best[0]
        if step["step_id"] not in setup.tried:
            setup.tried.add(step["step_id"])
            got = await self._model({"page": english.get(f"{page}.title", ""), "says": english.get(f"{page}.description", ""), "fields": [
                {"field": "choice", "label": "Which way to set it up", "type": "select", "options": [{"value": k, "means": v} for k, v in options.items()]}]}, setup)
            choice = (got.get("values") or {}).get("choice") if isinstance(got.get("values"), dict) else None
            if choice in options:
                self._say(setup, wording.setup_chose(named(words)[choice]))
                return choice
        self._needs(setup, {"kind": "choose", "title": _shown(words.get(f"{page}.title"), step.get("description_placeholders")) or wording.SETUP_WHICH,
                            "text": "\n\n".join(part for part in (_shown(words.get(f"{page}.description"), step.get("description_placeholders")), ask_first) if part),
                            "options": [{"value": k, "label": v} for k, v in named(words).items()]})
        return None

    async def _model(self, page: dict[str, Any], setup: Setup) -> dict[str, Any]:
        """Ask a model about one page: this house's quick one, then the other family's if it can't be reached. Nothing when AI is off or used up:
        the person is asked instead, and the setup still works."""
        if not self.data.feature(features.SETUP) or self.data.cloud_state() not in ("ok", "near_limit"):
            return {}
        try:
            inference = await own_or_console.key(self.hass, self.data)
        except openrouter.KeyRejected:
            return {}
        config = self.hass.config
        facts = {"setting_up": setup.name, "country": config.country, "language": config.language, "time_zone": config.time_zone,
                 "units": "metric" if config.units.length_unit == "km" else "US", "rooms": [a.name for a in ar.async_get(self.hass).async_list_areas()][:40]}
        messages = [{"role": "system", "content": wording.SETUP_PROMPT}, {"role": "user", "content": json.dumps({"house": facts, **page}, ensure_ascii=False)}]
        for model in (preferences.models(self.data)[0], preferences.spare(self.data)):
            try:
                done = await openrouter.complete(async_get_clientsession(self.hass), inference, model, messages, [], EFFORT_FULL)
            except (openrouter.LimitReached, openrouter.KeyRejected):
                return {}
            except openrouter.ModelError:
                continue
            self.data.add_spend(done.cost_usd, PATH_SETUP, model)
            if got := _json(str(done.message.get("content") or "")):
                return got
        return {}

    def _things(self, row: dict[str, Any]) -> list[tuple[str, str]]:
        """The house's own things a field lets its person pick from: (id, its name and room)."""
        kind, how = next(iter(row["selector"].items()))
        how, areas = how or {}, ar.async_get(self.hass)
        if kind == "area":
            return sorted(((a.id, a.name) for a in areas.async_list_areas()), key=lambda o: o[1].lower())[:PICKS]
        devices, entities = dr.async_get(self.hass), er.async_get(self.hass)
        filters = how.get("filter") or [{k: how[k] for k in ("integration", "manufacturer", "model", "domain", "device_class") if how.get(k)}]
        filters = [f for f in (filters if isinstance(filters, list) else [filters]) if f]

        def among(have: Any, want: Any) -> bool:
            return not want or have in (want if isinstance(want, list) else [want])

        def named(name: str, area_id: str | None) -> str:
            room = areas.async_get_area(area_id) if area_id else None
            return f"{name} ({room.name})" if room and room.name.lower() not in name.lower() else name

        out = []
        if kind == "device":
            for device in devices.devices.values():
                brought = {entry.domain for entry_id in device.config_entries if (entry := self.hass.config_entries.async_get_entry(entry_id))}
                if device.disabled_by or (filters and not any(
                        (not f.get("integration") or f["integration"] in brought) and among(device.manufacturer, f.get("manufacturer"))
                        and among(device.model, f.get("model")) for f in filters)):
                    continue
                out.append((device.id, named(device.name_by_user or device.name or "", device.area_id)))
        else:
            leave = set(how.get("exclude_entities") or ())
            for state in self.hass.states.async_all():
                entry = entities.async_get(state.entity_id)
                if state.entity_id in leave or (how.get("include_entities") and state.entity_id not in how["include_entities"]) or (entry and entry.hidden_by):
                    continue
                if filters and not any(
                        among(state.domain, f.get("domain")) and among(state.attributes.get("device_class"), f.get("device_class"))
                        and among(entry.platform if entry else None, f.get("integration")) for f in filters):
                    continue
                device = devices.async_get(entry.device_id) if entry and entry.device_id else None
                out.append((state.entity_id, named(state.name, (entry.area_id if entry else None) or (device.area_id if device else None))))
        return sorted((o for o in out if o[1]), key=lambda o: o[1].lower())[:PICKS]

    @callback
    def _went_in(self, setup: Setup) -> None:
        """A change to something already here was taken."""
        setup.status, setup.ask, setup.filled, setup.step, setup.schema = "done", None, {}, None, None
        setup.result = {"working": True, "says": wording.screen_changed(setup.name, setup.how), "devices": [], "more": 0, "rooms": []}
        self.changed(setup)

    # --- handing over -----------------------------------------------------------------------------------

    def _label(self, setup: Setup, words: dict[str, str], step: dict[str, Any], name: str) -> str:
        inside, _, last = str(name).rpartition(".")  # a field in a folded part of the page has its words there
        at = f"sections.{inside}.data.{last}" if inside else f"data.{name}"
        return words.get(f"{setup.page}.step.{step.get('step_id')}.{at}") or last.replace("_", " ").capitalize()

    async def _ask_hands(self, setup: Setup, step: dict[str, Any], errors: dict[str, str], did: bool = True) -> None:
        """A page with nothing to fill in that's theirs: something to do with their hands, or to say yes to. One thing at
        a time: when the device only listens once the page is sent, they first get to it, and hear what to press then."""
        words, english = await self._words(setup, setup.language), await self._words(setup, "en")
        page, blanks = f"{setup.page}.step.{step['step_id']}", step.get("description_placeholders")
        text, setup.then = words.get(f"{page}.description"), ""
        hands = adapters.hands(self.hass, setup.domain, step["step_id"])
        if hands.get("when") == "during" or (not hands and AFTERWARDS.search(english.get(f"{page}.description") or "")):
            setup.then = hands.get("say") or _first_up(_shown(AFTERWARDS.sub("", text or ""), blanks))
            self._needs(setup, {"kind": "do", "title": hands.get("ready") or wording.setup_stand_by(setup.name), "text": wording.SETUP_THEN_PRESS, "links": [],
                                "error": wording.SETUP_NOT_NOTICED if errors else None, "label": wording.SETUP_START})
            return
        if hands:
            self._needs(setup, {"kind": "do", "title": hands["say"], "text": "", "links": [], "error": wording.SETUP_NOT_NOTICED if errors else None, "label": wording.SETUP_DID_IT})
            return
        self._needs(setup, {"kind": "do", "title": _shown(words.get(f"{page}.title"), blanks) or wording.SETUP_YOUR_TURN,
                            "text": _shown(text, blanks) or wording.SETUP_TRY_AGAIN, "links": _links(text, blanks),
                            "error": self._error(setup, words, errors.get("base")), "label": wording.SETUP_DID_IT if did else wording.SETUP_GO_ON})

    async def _ask_page(self, setup: Setup, step: dict[str, Any], rows: list[dict[str, Any]], known: dict[str, Any], errors: dict[str, str]) -> None:
        """Give the person the fields Console can't answer, in Console's look. What it knows stays filled in."""
        rows = _opened(rows, known)
        if cant := next((r for r in rows if r["name"] not in known and _kind(r) == "window" and r.get("required")), None):
            # Said plainly, and left out for now. Nobody is sent to Home Assistant's own windows to finish it (owner, 2026-12-31).
            self._stop(setup, wording.setup_cant_draw(setup.name, next(iter(cant.get("selector") or {}), "")), skip=True)
            return
        words, english = await self._words(setup, setup.language), await self._words(setup, "en")
        page, blanks = f"{setup.page}.step.{step.get('step_id')}", step.get("description_placeholders")
        shown, hidden, inside = [], False, {}
        for row in rows:
            name, kind, part = str(row["name"]), _kind(row), row.get("in")
            value = known.get(name, _given(row))
            if kind in ("window", "section", "location", "constant"):
                if part and kind == "constant":
                    inside.setdefault(part, {})[name[len(part) + 1 :]] = ((row.get("selector") or {}).get("constant") or {}).get("value", True)
                continue
            fit = adapters.ask_of(self.hass, setup.domain, name)  # the app's own record: its words for this field, and what is secret
            hush = bool(fit.get("secret")) or fit.get("how") == "vault"
            secret = is_secret(row, self._label(setup, english, step, row["name"])) or hush
            how = (row.get("selector") or {}).get("select") or {}
            names = f"component.{setup.domain}.selector.{how.get('translation_key')}.options."
            options = self._things(row) if _thing(row) else _options(row)
            help_ = f"sections.{part}.data_description.{name[len(part) + 1 :]}" if part else f"data_description.{name}"
            shown.append({
                "name": name, "label": self._label(setup, words, step, name), "help": fit.get("say") or _shown(words.get(f"{page}.{help_}"), blanks),
                "kind": "password" if secret and kind == "text" and (hush or HIDDEN.search(f"{name} {self._label(setup, english, step, row['name'])}")) else kind,
                "required": bool(row.get("required")), "error": self._error(setup, words, errors.get(name)),
                **({"options": [{"value": v, "label": words.get(names + v) or w} for v, w in options]} if options or _thing(row) else {}),
                # What Console or the page suggests, never something secret.
                **({"value": _for_box(kind, value)} if not secret and value is not None else {}),
                **({"in": part, "group": words.get(f"{page}.sections.{part}.name") or str(part).replace("_", " ").capitalize()} if part else {}),
            })
            hidden = hidden or secret
        asked = {row["name"] for row in shown}
        setup.filled = {k: v for k, v in known.items() if k not in asked and "." not in k} | inside
        text = words.get(f"{page}.description")
        title, says, error = _shown(words.get(f"{page}.title"), blanks), _shown(text, blanks), self._error(setup, words, errors.get("base"))
        must = [str(r["name"]) for r in rows if r.get("required")]
        account = any(ONLINE.search(n) for n in must)
        lost = any(WHERE.match(n) and not (n == "url" and account) for n in must)
        lost = lost or any(adapters.ask_of(self.hass, setup.domain, n).get("how") == "find" for n in must)  # the record says Console looks for it
        if lost and (needs := wording.SETUP_SERVER.get(setup.domain)):  # no address a person could type would help
            self._stop(setup, needs)
            return
        if lost:  # Console looked for it and found nothing: say so, and offer to look again before anyone hunts for an address
            title = wording.setup_where(setup.name)
            says = "\n\n".join(part for part in (wording.SETUP_NOT_FOUND, says if len(says) > 75 else "") if part)
        elif account:
            title = wording.setup_sign_in(setup.name)
        elif not title and must and all(is_secret(r) for r in rows if r.get("required")):
            title = wording.setup_key(setup.name)
        if error and setup.mine:
            error = wording.setup_usual_failed(error)
        links = _links(text, blanks)
        if hidden and (needs := adapters.needs_key(self.hass, setup.domain)):  # the app's own record: where the key asked for here comes from
            says, links = "\n\n".join(part for part in (needs["say"], says) if part), [*([needs["link"]] if needs["link"] else []), *links][:3]
        self._needs(setup, {"kind": "fields", "title": title or wording.setup_needs(setup.name), "text": says, "links": links, "fields": shown,
                            "secret": hidden, "error": error, "again": lost, "label": wording.SETUP_GO_ON})

    @staticmethod
    def _error(setup: Setup, words: dict[str, str], code: str | None) -> str | None:
        return None if not code else words.get(f"{setup.page}.error.{code}") or (code if " " in str(code) else wording.SETUP_TRY_AGAIN)

    @staticmethod
    def _typed(known: dict[str, dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for name, value in values.items():
            kind = known[name]["kind"]
            if kind == "number" and isinstance(value, str):
                with contextlib.suppress(ValueError):
                    value = float(value) if "." in value else int(value)
            elif kind in ("text", "password") and isinstance(value, str):
                value = value.strip()
            elif kind == "lines" and isinstance(value, str):
                value = [line.strip() for line in value.splitlines() if line.strip()]
            elif kind == "color" and isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                value = [int(value[i : i + 2], 16) for i in (1, 3, 5)]
            elif kind == "duration" and isinstance(value, dict):
                value = {k: int(v) for k, v in value.items() if k in ("hours", "minutes", "seconds") and str(v).isdigit()}
            out[name] = value
        return out

    # --- the end ----------------------------------------------------------------------------------------

    async def _aborted(self, setup: Setup, result: dict[str, Any]) -> None:
        words, reason = await self._words(setup, setup.language), str(result.get("reason"))
        text = _shown(words.get(f"{setup.page}.abort.{reason}"), result.get("description_placeholders"))
        if setup.how != ADD and reason in CHANGED:
            self._went_in(setup)
        elif reason in ("already_configured", "single_instance_allowed", "all_configured", "already_configured_device", "already_configured_account"):
            self._stop(setup, wording.setup_already(setup.name))
        elif reason in NONE_FOUND:
            self._stop(setup, wording.setup_none_found(setup.name))
        elif reason in ("missing_credentials", "missing_configuration"):
            self._stop(setup, adapters.key_from(self.hass, setup.domain, setup.name)[0])
        else:
            self._stop(setup, wording.setup_stopped(setup.name, text))

    async def _finish(self, setup: Setup, entry: ConfigEntry) -> None:
        """Wait for its things to arrive, put the obvious ones in their rooms, and say what came."""
        setup.entry_id = entry.entry_id
        for name, entry_id in setup.from_vault.items():  # so a new key can follow the old one here (vault.push)
            await self.data.vault.used(entry_id, entry.entry_id, name)
        self._say(setup, wording.SETUP_ARRIVING)
        devices, entities, before, until = dr.async_get(self.hass), er.async_get(self.hass), -1, time.monotonic() + SETTLE_S
        while time.monotonic() < until:
            things = er.async_entries_for_config_entry(entities, entry.entry_id)
            if entry.state is not ConfigEntryState.SETUP_IN_PROGRESS and (len(things) == before or entry.state is not ConfigEntryState.LOADED):
                break
            before = len(things)
            await asyncio.sleep(1)
        areas = sorted(ar.async_get(self.hass).async_list_areas(), key=lambda a: -len(a.name))
        rows = []
        for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
            if device.entry_type is not None or device.disabled_by:
                continue
            name = device.name_by_user or device.name or setup.name
            if not device.area_id and (area := next((a for a in areas if a.name.lower() in name.lower()), None)):
                devices.async_update_device(device.id, area_id=area.id)
                rows.append({"id": device.id, "name": name, "room": area.id, "placed": True})
            else:
                rows.append({"id": device.id, "name": name, "room": device.area_id})
        kinds: dict[str, int] = {}
        for thing in er.async_entries_for_config_entry(entities, entry.entry_id):
            if not thing.disabled_by and not thing.entity_category and not thing.hidden_by:
                kinds[thing.domain] = kinds.get(thing.domain, 0) + 1
        working = entry.state is ConfigEntryState.LOADED
        setup.status, setup.ask, setup.filled, setup.step, setup.schema = "done", None, {}, None, None
        setup.result = {"working": working, "says": wording.setup_done(setup.name, len(rows), kinds, working), "devices": rows[:40], "more": max(0, len(rows) - 40),
                        "rooms": [{"id": a.id, "name": a.name} for a in sorted(areas, key=lambda a: a.name)]}
        self.changed(setup)
