"""Adapters: how one Home Assistant integration fits Console, as data and never as code (owner, 2026-12-30:
an app from the Marketplace in its original form is "a puzzle piece into a slot that only kind of fits").

One small record per integration says how its setup goes (`setup`), which of its entities are a device's main
controls and which are noise (`shape`), what it can do beyond the generic (`actions`), its settings screen
(`screens`), what needn't be kept in the history (`upkeep`) and how to prove it still fits (`proof`). The format
is FORMAT_1 below, the same as the contract's schema (tests hold the two equal).

- **Vetted** adapters ship with Console (`adapters/*.json`). **Adapted** ones come from Console's site, only with
  cloud access on, and are kept in a file of their own (.storage/console_adapters): at most KEEP of them, each at
  most MAX_BYTES, the oldest out, written a while after something really changed. An integration with neither is
  **raw**: Console's generic handling, as before.
- An adapter is used only while it **proves**: no model, just "is this service there, is there an entity like
  this". It is proved when it arrives, at start, after an update, and when its integration is set up or loaded
  again. One that fails is switched off, which is the generic handling, and a new one is asked for.
- What goes to the site to have one written is a **packet** with nothing of this house in it: the names and kinds
  of the setup's fields, the kinds of entity, the integration's own actions and its own error texts.
- An adapter only changes what Console shows and offers. It never changes Home Assistant's own records, so taking
  it away puts back exactly what was there.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
import json
import logging
from pathlib import Path
import re
import time
from typing import Any

import aiohttp

from homeassistant.components import websocket_api
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntry, ConfigEntryChange, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, __version__ as HA_VERSION
from homeassistant.core import CoreState, Event, HassJob, HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.loader import IntegrationNotFound, async_get_integration, async_get_loaded_integration

from . import features, wording
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

FORMAT = 1
MAX_BYTES = 32 * 1024  # one adapter, and one packet
KEEP = 64  # adapted adapters kept on the box
ASKED = 256  # integrations it remembers having asked the site about
SAVE_S = 300  # how long after a change the file is written
SETTLE_S = 15  # how long an integration gets to bring its things in before it is proved
LOOK_AGAIN_S = 6 * 3600  # how often the site is asked again for one that wasn't there
PER_RUN = 10  # integrations asked about in one go (the site takes 20 asks to write one from a house in an hour)
# The site never says when an adapter it was asked to write is there, so the box asks: this long after the ask, then
# this long after that, and so on. Nine times for one ask, over about five days. After that it is asked only when
# Console looks at that integration anyway (a start, a handover, its setup or reload), at most once in LOOK_AGAIN_S.
AGAIN_S = (180, 900, 3600, 6 * 3600, *(24 * 3600,) * 5)
HOLD_S = 3600  # after the site said "too many": how long nothing more is asked to be written
# What a packet may hold, as the site reads it (protocol/adapters.md of home-services): more would be refused whole.
FIELDS, ENTITIES, SERVICES, ERRORS = 60, 400, 300, 20
PARTS = ("setup", "shape", "actions", "screens", "upkeep")
UNDERSTOOD = frozenset(PARTS)  # the parts this Console can use: an adapter that requires another is declined
OK, FAILED, WAITING = "ok", "failed", "waiting"  # waiting: its integration isn't set up here, or has brought nothing yet
TARGETS = frozenset({"entity_id", "device_id", "area_id", "floor_id", "label_id"})  # an action never names its own things
NEVER = frozenset({"console", "sunrise", "hacs", "homeassistant", "demo", "kitchen_sink"})  # nothing is asked about these

_WORDS = {"type": "string", "minLength": 1, "maxLength": 200}
_NAME = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,39}$"}
_SERVICE = {"type": "string", "pattern": "^[a-z][a-z0-9_]*\\.[a-z][a-z0-9_]*$"}
_MATCH = {
    "type": "object",
    "minProperties": 1,
    "properties": {
        "domain": _NAME,
        "device_class": _NAME,
        "translation_key": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_]{0,63}$"},
        "entity_category": {"enum": ["config", "diagnostic"]},
        "platform": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"},
        "unit": {"type": "string", "maxLength": 20},
    },
    "additionalProperties": False,
}
_MATCHES = {"type": "array", "maxItems": 40, "items": _MATCH}
# Format 1, as the contract's adapter.schema.json has it with its references written out
# (test_the_format_here_is_the_contracts). A key it doesn't name is ignored, except in a match and a proof.
FORMAT_1: dict[str, Any] = {
    "type": "object",
    "required": ["format", "integration", "tier", "rev", "proof"],
    "properties": {
        "format": {"const": 1},
        "integration": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"},
        "tier": {"enum": ["vetted", "adapted"]},
        "rev": {"type": "integer", "minimum": 1, "maximum": 1000000},
        "proven_on": {
            "type": "object",
            "properties": {
                "integration": {"type": "array", "maxItems": 20, "items": {"type": "string", "maxLength": 40}},
                "home_assistant": {"type": "array", "maxItems": 20, "items": {"type": "string", "maxLength": 20}},
            },
        },
        "requires": {"type": "array", "maxItems": 5, "uniqueItems": True, "items": {"enum": list(PARTS)}},
        "setup": {
            "type": "object",
            "properties": {
                "asks": {
                    "type": "array",
                    "maxItems": 40,
                    "items": {
                        "type": "object",
                        "required": ["field", "how"],
                        "properties": {
                            "field": {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,64}$"},
                            "how": {"enum": ["find", "ask", "vault", "default"]},
                            "say": _WORDS,
                            "default": {"type": ["string", "number", "boolean", "null"]},
                            "secret": {"type": "boolean"},
                        },
                    },
                },
                "needs_key": {
                    "type": "object",
                    "required": ["site", "say"],
                    "properties": {"site": {"type": "string", "pattern": "^[a-z0-9.-]{3,100}$"}, "say": _WORDS},
                },
                "hands": {
                    "type": "array",
                    "maxItems": 10,
                    "items": {
                        "type": "object",
                        "required": ["step", "when", "say"],
                        "properties": {
                            "step": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"},
                            "when": {"enum": ["before", "during"]},
                            "say": _WORDS,
                            "ready": _WORDS,
                        },
                    },
                },
            },
        },
        "shape": {
            "type": "object",
            "properties": {
                "kind": {"enum": ["speakers", "tv", "lights", "plugs", "cameras", "climate", "locks", "blinds", "vacuum",
                                  "appliances", "printers", "sensors", "music", "other"]},  # fmt: skip
                "main": _MATCHES,
                "more": _MATCHES,
                "hide": _MATCHES,
            },
        },
        "actions": {
            "type": "array",
            "maxItems": 30,
            "items": {
                "type": "object",
                "required": ["id", "say", "service"],
                "properties": {
                    "id": _NAME,
                    "say": _WORDS,
                    "service": _SERVICE,
                    "on": {"enum": ["main", "more", "none"]},
                    "data": {"type": "object", "maxProperties": 20},
                    "args": {
                        "type": "object",
                        "maxProperties": 10,
                        "additionalProperties": {
                            "type": "object",
                            "required": ["type"],
                            "properties": {
                                "type": {"enum": ["string", "number", "boolean"]},
                                "say": _WORDS,
                                "options": {"type": "array", "maxItems": 40, "items": {"type": ["string", "number"]}},
                            },
                        },
                    },
                    "asks_first": {"type": "boolean"},
                },
            },
        },
        "screens": {
            "type": "array",
            "maxItems": 10,
            "items": {
                "type": "object",
                "required": ["id", "title", "fields"],
                "properties": {
                    "id": _NAME,
                    "title": _WORDS,
                    "fields": {
                        "type": "array",
                        "maxItems": 30,
                        "items": {"type": "object", "required": ["match", "say"], "properties": {"match": _MATCH, "say": _WORDS}},
                    },
                },
            },
        },
        "upkeep": {"type": "object", "properties": {"quiet": _MATCHES}},
        "proof": {
            "type": "array",
            "minItems": 1,
            "maxItems": 20,
            "items": {
                "type": "object",
                "minProperties": 1,
                "maxProperties": 1,
                "properties": {"has_entity": _MATCH, "has_service": _SERVICE},
                "additionalProperties": False,
            },
        },
    },
}

_IS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: (isinstance(v, int) and not isinstance(v, bool)) or (isinstance(v, float) and v.is_integer()),
}


def _same(a: Any, b: Any) -> bool:
    """Equal as JSON has it: true is not 1."""
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _problems(value: Any, rule: dict[str, Any], at: str) -> list[str]:
    """What is wrong with a value against one rule of the format. These are the only words of JSON Schema the
    format uses; a test fails when the contract starts using another."""
    if "type" in rule:
        kinds = rule["type"] if isinstance(rule["type"], list) else [rule["type"]]
        if not any(_IS[kind](value) for kind in kinds):
            return [f"{at}: not {' or '.join(kinds)}"]
    out: list[str] = []
    if "const" in rule and not _same(value, rule["const"]):
        out.append(f"{at}: not {rule['const']!r}")
    if "enum" in rule and not any(_same(value, one) for one in rule["enum"]):
        out.append(f"{at}: not one of {', '.join(map(str, rule['enum']))}")
    if isinstance(value, str):
        if len(value) < rule.get("minLength", 0) or len(value) > rule.get("maxLength", len(value)):
            out.append(f"{at}: too short or too long")
        if "pattern" in rule and not re.search(rule["pattern"], value):
            out.append(f"{at}: not the form it should have")
    elif _IS["number"](value):
        if value < rule.get("minimum", value) or value > rule.get("maximum", value):
            out.append(f"{at}: too small or too large")
    elif isinstance(value, list):
        if len(value) < rule.get("minItems", 0) or len(value) > rule.get("maxItems", len(value)):
            out.append(f"{at}: too few or too many")
        if rule.get("uniqueItems") and any(_same(a, b) for i, a in enumerate(value) for b in value[:i]):
            out.append(f"{at}: the same one twice")
        if "items" in rule:
            out += [problem for i, item in enumerate(value) for problem in _problems(item, rule["items"], f"{at}[{i}]")]
    elif isinstance(value, dict):
        if len(value) < rule.get("minProperties", 0) or len(value) > rule.get("maxProperties", len(value)):
            out.append(f"{at}: too few or too many")
        out += [f"{at}: no {name}" for name in rule.get("required", ()) if name not in value]
        named, rest = rule.get("properties", {}), rule.get("additionalProperties", True)
        for name, inner in value.items():
            if name in named:
                out += _problems(inner, named[name], f"{at}.{name}")
            elif rest is False:
                out.append(f"{at}: {name} isn't known here")
            elif isinstance(rest, dict):
                out += _problems(inner, rest, f"{at}.{name}")
    return out


def check(record: Any) -> list[str]:
    """What is wrong with a record as format 1. Nothing: it is an adapter."""
    return _problems(record, FORMAT_1, "adapter")


# What an adapter or a packet may never carry: something of a house. What the site refuses (its guide.PRIVATE: a
# network address, a MAC address, a serial-like run of 12 or more letters and digits with a digit in it, a number of
# 8 or more digits, a .local name, an e-mail), and here a web address and control characters as well.
_OF_A_HOUSE = re.compile(
    r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"
    r"|\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b"
    r"|\b(?:[0-9a-f]{1,4}:){3,}[0-9a-f:]*"
    r"|\b(?=[0-9a-z]*\d)[0-9a-z]{12,}\b"
    r"|\b\d{8,}\b"
    r"|\b[\w-]+\.local\b"
    r"|\S+@\S+"
    r"|://|[\x00-\x08\x0b-\x1f\x7f]",
    re.IGNORECASE,
)
# An entity id (`light.kitchen`) is something of a house wherever it stands, but for the three places that are shaped
# like one by nature: an action's service, a proof's service, and the site a key comes from.
_ENTITY_DOMAINS = (
    "air_quality", "alarm_control_panel", "automation", "binary_sensor", "button", "calendar", "camera",
    "climate", "cover", "date", "datetime", "device_tracker", "event", "fan", "group", "humidifier", "image",
    "input_boolean", "input_button", "input_datetime", "input_number", "input_select", "input_text",
    "lawn_mower", "light", "lock", "media_player", "notify", "number", "person", "remote", "scene", "script",
    "select", "sensor", "siren", "sun", "switch", "text", "time", "todo", "update", "vacuum", "valve",
    "water_heater", "weather", "zone",
)  # fmt: skip
_ENTITY_ID = re.compile(rf"\b(?:{'|'.join(_ENTITY_DOMAINS)})\.[a-z0-9_]+\b")
_NOT_ENTITIES = re.compile(r"actions\.\d+\.service|proof\.\d+\.has_service|setup\.needs_key\.site")


def of_a_house(value: Any, entity_ids: bool = True) -> bool:
    """Whether a string or a number looks like it came out of one home."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return False
    text = str(value)
    return bool(_OF_A_HOUSE.search(text) or (entity_ids and _ENTITY_ID.search(text)))


def _strangers(value: Any, at: str = "") -> bool:
    """Whether anything in a record, a key included, is something of a house."""
    if isinstance(value, dict):
        return any(of_a_house(key) or _strangers(inner, f"{at}.{key}" if at else str(key)) for key, inner in value.items())
    if isinstance(value, list):
        return any(_strangers(inner, f"{at}.{n}") for n, inner in enumerate(value))
    return of_a_house(value, entity_ids=not _NOT_ENTITIES.fullmatch(at))


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield str(key)
            yield from _strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)


def declined(record: Any, integration: str | None = None, fetched: bool = False) -> str | None:
    """Why this box won't take a record, or None when it will. Stricter than the format: its size, nothing shaped
    like a house's own detail, no action that names its own things, and every part it requires understood here."""
    if not isinstance(record, dict):
        return "it isn't a record"
    try:
        size = len(json.dumps(record, ensure_ascii=False).encode())
    except (TypeError, ValueError):
        return "it isn't data"
    if size > MAX_BYTES:
        return "it is larger than an adapter may be"
    if wrong := check(record):
        return wrong[0]
    if strange := sorted(set(record.get("requires", ())) - UNDERSTOOD):
        return f"it requires {', '.join(strange)}, which this Console doesn't know"
    if integration is not None and record["integration"] != integration:
        return "it is for another integration"
    if fetched and record["tier"] != "adapted":
        return "only Console itself carries vetted adapters"
    if _strangers(record):
        return "it holds something shaped like an address, a serial or an entity id"
    if any(TARGETS & set(action.get("data", {})) for action in record.get("actions", ())):
        return "an action names its own things"
    if any(action.get("on") == "none" and action["service"].partition(".")[0] != record["integration"] for action in record.get("actions", ())):
        return "an action on no entity isn't the integration's own"
    return None


def traits(entry: er.RegistryEntry, state: State | None) -> dict[str, str | None]:
    """What an adapter can match an entity by: its kind, never its name, its room or its id."""
    held = state.attributes if state is not None else {}
    return {
        "domain": entry.domain,
        "device_class": entry.device_class or entry.original_device_class or held.get("device_class"),
        "translation_key": entry.translation_key,
        "entity_category": entry.entity_category.value if entry.entity_category else None,
        "platform": entry.platform,
        "unit": entry.unit_of_measurement or held.get("unit_of_measurement"),
    }


def fits(match: dict[str, str], of: dict[str, str | None]) -> bool:
    """Whether an entity is what a match describes: every key the match names is the same."""
    return bool(match) and all(of.get(key) == value for key, value in match.items())


def _read_vetted(folder: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for file in sorted(folder.glob("*.json")):
        try:
            out[file.stem] = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out[file.stem] = None
    return out


class Adapters:
    """The adapters on this box, which of them prove, and the way to Console's site for one that's missing."""

    def __init__(self, hass: HomeAssistant, data) -> None:
        self.hass, self.data = hass, data
        self._store: Store[dict[str, Any]] = Store(hass, 1, "console_adapters", private=True)
        self.vetted: dict[str, dict[str, Any]] = {}
        self.fetched: dict[str, dict[str, Any]] = {}  # integration -> adapter, in the order they arrived
        self.asked: dict[str, dict[str, Any]] = {}  # integration -> {"version", "why", "tell"}: what the site was asked to write
        self.told: dict[str, list[Any]] = {}  # integration -> [rev, ok]: the proof the site already knows
        self.state: dict[str, str] = {}  # integration -> ok, failed or waiting
        self._using: dict[str, dict[str, Any]] = {}  # integration -> the adapter in use (ok or waiting)
        self._fields: dict[str, dict[str, dict[str, Any]]] = {}  # integration -> the setup fields Console has seen, by name
        self._looked: dict[str, float] = {}  # integration -> when the site was last asked for one
        self._off: set[tuple[str, str, int]] = set()  # the ones already said to be off, so the log says it once
        self._due: set[str] = set()
        self._timer: Callable[[], None] | None = None
        self._again: dict[str, float] = {}  # integration -> when the site is next asked whether its adapter is written
        self._again_timer: Callable[[], None] | None = None
        self._hold = 0.0  # until when nothing is asked to be written (the site said "too many")
        self._saved = ""

    # --- what is on the box ---------------------------------------------------------------------------------

    async def async_load(self) -> None:
        folder = Path(__file__).parent / "adapters"
        for name, record in (await self.hass.async_add_executor_job(_read_vetted, folder)).items():
            why = declined(record, name) or (None if record["tier"] == "vetted" else "it isn't marked vetted")
            if why:
                _LOGGER.error("Console: the adapter it ships for %s can't be used: %s", name, why)
            else:
                self.vetted[name] = record
        stored = await self._store.async_load() or {}
        for name, record in (stored.get("fetched") or {}).items():
            if declined(record, name, fetched=True) is None and len(self.fetched) < KEEP:
                self.fetched[name] = record
        self.asked = {k: v for k, v in list((stored.get("asked") or {}).items())[-ASKED:] if isinstance(v, dict)}
        self.told = {k: v for k, v in (stored.get("told") or {}).items() if k in self.fetched}
        self._saved = json.dumps(self._kept(), sort_keys=True)

    def _kept(self) -> dict[str, Any]:
        return {"fetched": self.fetched, "asked": self.asked, "told": self.told}

    @callback
    def _save(self) -> None:
        """Written a while later, and only when what would be written is new."""
        while len(self.fetched) > KEEP:
            self.fetched.pop(next(iter(self.fetched)))
        while len(self.asked) > ASKED:
            self.asked.pop(next(iter(self.asked)))
        self.told = {k: v for k, v in self.told.items() if k in self.fetched}
        if (now := json.dumps(self._kept(), sort_keys=True)) != self._saved:
            self._saved = now
            self._store.async_delay_save(self._kept, SAVE_S)

    async def async_erase(self) -> None:
        """Everything this file keeps, gone: the adapters that came from the site and what it was asked for."""
        self.fetched, self.asked, self.told, self._fields, self._looked, self._again = {}, {}, {}, {}, {}, {}
        self._saved = json.dumps(self._kept(), sort_keys=True)
        await self._store.async_remove()
        self.prove_all()

    @callback
    def add(self, record: Any, integration: str) -> str | None:
        """An adapter that arrived from the site. Why it was declined, or None when it is kept and proved."""
        if why := declined(record, integration, fetched=True):
            return why
        self.fetched.pop(integration, None)
        self.fetched[integration] = record
        self._save()
        self.prove(integration)
        return None

    @callback
    def remove(self, integration: str) -> None:
        """Take an adapted adapter away again. What Console shows goes back to what it was without it."""
        if self.fetched.pop(integration, None) is not None:
            self._save()
            self.prove(integration)

    # --- proof ------------------------------------------------------------------------------------------------

    def _things(self, integration: str) -> list[tuple[er.RegistryEntry, dict[str, str | None]]]:
        """An integration's own entities here, each with what it can be matched by."""
        return [(entry, traits(entry, self.hass.states.get(entry.entity_id)))
                for entry in er.async_get(self.hass).entities.values() if entry.platform == integration and not entry.disabled_by]  # fmt: skip

    def _proves(self, record: dict[str, Any]) -> str:
        integration = record["integration"]
        if not any(e.state is ConfigEntryState.LOADED for e in self.hass.config_entries.async_entries(integration)):
            return WAITING
        things = self._things(integration)
        for row in record["proof"]:
            if "has_service" in row:
                domain, _, service = row["has_service"].partition(".")
                if not self.hass.services.has_service(domain, service):
                    return FAILED
            elif not any(fits(row["has_entity"], of) for _, of in things):
                return FAILED if things else WAITING  # nothing of it has arrived yet: that isn't a wrong fit
        return OK

    @callback
    def prove(self, integration: str) -> str | None:
        """Prove an integration's adapter now: the one Console ships first, else the one from the site. One that
        fails is off (the generic handling) and the site is told, so it can write a new one."""
        before, using = (self.state.get(integration), self._using.get(integration)), None
        state: str | None = None
        for record in (self.vetted.get(integration), self.fetched.get(integration)):
            if record is None:
                continue
            state = self._proves(record)
            if state == FAILED and (off := (integration, record["tier"], record["rev"])) not in self._off:
                self._off.add(off)
                _LOGGER.warning("Console: the %s adapter for %s (rev %s) doesn't fit what is here, so it is off", *off[1:2], integration, record["rev"])
            if record["tier"] == "adapted" and state != WAITING and self.told.get(integration) != [record["rev"], state == OK]:
                self.hass.async_create_task(self._tell(integration, record["rev"], state == OK), f"console adapter proof {integration}")
            if state != FAILED:
                using = record
                break
        if state is None:
            self.state.pop(integration, None)
        else:
            self.state[integration] = state
        if using is None:
            self._using.pop(integration, None)
        else:
            self._using[integration] = using
        if state == FAILED and before[0] != FAILED:
            self.hass.async_create_task(self._want_new(integration), f"console adapter again {integration}")
        if (state, using) != before:
            self._changed(integration, before[0], state)
        return state

    @callback
    def prove_all(self, _event: Any = None) -> None:
        for integration in {*self.vetted, *self.fetched, *self.state}:
            self.prove(integration)

    @callback
    def prove_soon(self, integration: str | None = None, wait: float = SETTLE_S) -> None:
        """Prove one adapter, or all of them, once its integration has had a moment to bring its things in."""
        self._due |= {integration} if integration else {*self.vetted, *self.fetched}
        if self._timer is None and self._due:
            self._timer = async_call_later(self.hass, wait, HassJob(self._proving, "console adapters", cancel_on_shutdown=True))

    @callback
    def _proving(self, _now: Any = None) -> None:
        due, self._due, self._timer = self._due, set(), None
        for integration in due:
            self.prove(integration)
        self.hass.async_create_task(self.look(*due), "console adapters: looking")

    @callback
    def _changed(self, integration: str, before: str | None, now: str | None) -> None:
        """What Console shows may have changed: the Home screen is brought up to date, and somebody who asked is told."""
        if now == OK and (self.asked.get(integration) or {}).pop("tell", False):
            self._save()
            self.hass.async_create_task(self._announce(integration), f"console adapter ready {integration}")
        if OK in (before, now) and self.hass.state is CoreState.running:
            self.hass.async_create_task(self._redraw(), "console adapters: the Home screen")

    async def _redraw(self) -> None:
        from . import dashboard  # noqa: PLC0415 (it reads this file)

        try:
            await dashboard.ensure(self.hass, self.data)
        except Exception:  # noqa: BLE001 (a dashboard that can't be built mustn't stop anything else)
            _LOGGER.debug("Console: the Home dashboard couldn't be brought up to date", exc_info=True)

    async def _announce(self, integration: str) -> None:
        if self.hass.services.has_service("persistent_notification", "create"):
            await self.hass.services.async_call(
                "persistent_notification", "create",
                {"notification_id": f"console_adapter_{integration}", "title": wording.ADAPTER_READY_TITLE,
                 "message": wording.adapter_ready(await self._name(integration))}, blocking=False,
            )  # fmt: skip

    async def _name(self, integration: str) -> str:
        try:
            return (await async_get_integration(self.hass, integration)).name
        except IntegrationNotFound:
            return integration.replace("_", " ").capitalize()

    # --- when ---------------------------------------------------------------------------------------------------

    @callback
    def start(self) -> Callable[[], None]:
        """Prove everything once the house is up, and again whenever an integration is set up or loaded again."""

        @callback
        def entry_changed(change: ConfigEntryChange, entry: ConfigEntry) -> None:
            if entry.domain not in NEVER and (entry.state is ConfigEntryState.LOADED or change is ConfigEntryChange.REMOVED):
                self.prove_soon(entry.domain)

        @callback
        def registry_changed(event: Event) -> None:
            if event.data.get("action") == "create" and (entry := er.async_get(self.hass).async_get(event.data["entity_id"])):
                if entry.platform in self.vetted or entry.platform in self.fetched:
                    self.prove_soon(entry.platform)

        def stop_timer() -> None:
            for timer in (self._timer, self._again_timer):
                if timer is not None:
                    timer()
            self._timer = self._again_timer = None

        if _WS not in self.hass.data:  # what the Devices card asks (www/console-shape.js)
            self.hass.data[_WS] = True
            websocket_api.async_register_command(self.hass, ws_shape)
        stops = [async_dispatcher_connect(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, entry_changed),
                 self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, registry_changed), stop_timer]  # fmt: skip
        if self.hass.state is CoreState.running:
            self.prove_all()
            self.prove_soon(wait=1)
            self._again_later()
        else:
            self.prove_all()  # what can be said already; the rest once everything has loaded

            @callback
            def started(_event: Event) -> None:
                self.prove_all()
                self.prove_soon()
                self._again_later()

            stops.append(self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started))
        return lambda: [stop() for stop in stops] and None

    @callback
    def handed_over(self) -> None:
        """The site just handed over what reaches it (state.py): a good moment to look for what's missing."""
        if self.hass.state is CoreState.running:  # not at once: the rest of what was handed over is still being read
            self.hass.async_create_task(self.look(), "console adapters: looking", eager_start=False)
        self._again_later()

    # --- what the rest of Console asks ------------------------------------------------------------------------

    def of(self, integration: str | None, setting_up: bool = False) -> dict[str, Any] | None:
        """The adapter in use for an integration: one that proves. For a setup, also one whose integration isn't
        here yet, since that is what the setup is about to change."""
        if integration is None or self.state.get(integration) not in ((OK, WAITING) if setting_up else (OK,)):
            return None
        return self._using.get(integration)

    def named(self, app: str) -> str | None:
        """The integration with an adapter in use that somebody means: by its own name, the name of its setup, or the
        name of one of its devices. Never by an id."""
        wanted = _plain(app)
        devices = dr.async_get(self.hass)
        for integration in sorted(self._using):
            if not wanted or self.of(integration) is None:
                continue
            names = {_plain(integration)}
            try:
                names.add(_plain(async_get_loaded_integration(self.hass, integration).name))
            except IntegrationNotFound:
                pass
            for entry in self.hass.config_entries.async_entries(integration):
                names.add(_plain(entry.title))
                names |= {_plain(d.name_by_user or d.name or "") for d in dr.async_entries_for_config_entry(devices, entry.entry_id)}
            if wanted in names:
                return integration
        return None

    def role(self, entity_id: str) -> str | None:
        """main, more or hide for one of a shaped integration's entities; None for anything else, which is left as it is."""
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None or (record := self.of(entry.platform)) is None or not (shape := record.get("shape")):
            return None
        of = traits(entry, self.hass.states.get(entity_id))
        return next((part for part in ("main", "more", "hide") if any(fits(match, of) for match in shape.get(part, ()))), None)

    def roles(self) -> dict[str, str]:
        """Every entity an adapter in use has a role for, by entity id."""
        out = {}
        for integration in self._using:
            if (self.of(integration) or {}).get("shape"):
                out |= {entry.entity_id: role for entry, _ in self._things(integration) if (role := self.role(entry.entity_id))}
        return out

    def about(self) -> dict[str, Any]:
        """For whoever looks after the box: each adapter here and whether it is in use, and what they'd have to do
        by hand about the history, because Console can't."""
        rows = []
        for record in (*self.vetted.values(), *self.fetched.values()):
            name = record["integration"]
            if self._using.get(name) is record:
                state = "in use" if self.state.get(name) == OK else "waiting for its integration"
            else:
                state = "off: it doesn't fit what is here" if self._proves(record) == FAILED else "not needed: Console ships one"
            rows.append({"integration": name, "tier": record["tier"], "rev": record["rev"], "state": state})
        return {"adapters": rows} | ({"history": quiet} if (quiet := self.quiet()) else {})

    def entities_for(self, device_id: str, match: dict[str, str] | None = None, role: str | None = None) -> list[str]:
        """A device's entities that an adapter means: the ones a match describes, or the ones in a role."""
        out = []
        for entry in er.async_entries_for_device(er.async_get(self.hass), device_id):
            if entry.disabled_by or self.of(entry.platform) is None:
                continue
            if match is not None and not fits(match, traits(entry, self.hass.states.get(entry.entity_id))):
                continue
            if role is not None and self.role(entry.entity_id) != role:
                continue
            out.append(entry.entity_id)
        return sorted(out)

    def for_device(self, device_id: str) -> dict[str, Any] | None:
        """The adapter in use for a device: its integration's, when it has one that proves."""
        device = dr.async_get(self.hass).async_get(device_id)
        if device is None:
            return None
        domains = {entry.domain for entry_id in device.config_entries if (entry := self.hass.config_entries.async_get_entry(entry_id))}
        return next((record for domain in sorted(domains) if (record := self.of(domain))), None)

    def screens(self, device_id: str) -> list[dict[str, Any]]:
        """An adapter's settings screens for a device: [{id, title, fields: [{match, say}]}], each field one that
        this device really has. `entities_for(device_id, match)` gives a field's entities."""
        record = self.for_device(device_id)
        out = []
        for screen in (record or {}).get("screens", ()):
            fields = [{"match": dict(f["match"]), "say": f["say"]} for f in screen["fields"] if self.entities_for(device_id, f["match"])]
            if fields:
                out.append({"id": screen["id"], "title": screen["title"], "fields": fields})
        return out

    def quiet(self) -> list[dict[str, Any]]:
        """What the adapters say needn't be kept in the history, and still is. Home Assistant's recorder can't be
        told to stop keeping an entity while it runs: that is a line in configuration.yaml and a restart. So Console
        changes nothing here; it lists them, with the lines, for whoever looks after the box."""
        from homeassistant.components.recorder import DOMAIN as RECORDER  # noqa: PLC0415
        from homeassistant.components.recorder.entity_options import is_entity_recorded  # noqa: PLC0415

        if RECORDER not in self.hass.config.components:
            return []
        out = []
        for integration in sorted(self._using):
            record = self.of(integration)
            if not (quiet := ((record or {}).get("upkeep") or {}).get("quiet")):
                continue
            kept = sorted(entry.entity_id for entry, of in self._things(integration)
                          if any(fits(match, of) for match in quiet) and is_entity_recorded(self.hass, entry.entity_id))  # fmt: skip
            if kept:
                lines = "recorder:\n  exclude:\n    entities:\n" + "".join(f"      - {entity_id}\n" for entity_id in kept)
                out.append({"integration": integration, "entities": kept, "lines": lines, "say": wording.ADAPTER_QUIET})
        return out

    # --- a setup (installer.py) -------------------------------------------------------------------------------

    @callback
    def saw(self, integration: str, rows: list[dict[str, Any]], kind: Callable[[dict[str, Any]], str]) -> None:
        """The fields of a setup page Console just read: their names and kinds only, for a packet later."""
        fields = self._fields.setdefault(integration, {})
        for row in rows:
            name = str(row.get("name"))
            if len(fields) < 40 and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
                fields[name] = {"name": name, "type": kind(row), "required": bool(row.get("required"))}
        while len(self._fields) > KEEP:
            self._fields.pop(next(iter(self._fields)))

    def ask_of(self, integration: str, field: str) -> dict[str, Any]:
        """What an adapter says about one field of its integration's setup: {how, say, default, secret}, or nothing."""
        record = self.of(integration, setting_up=True)
        return next((ask for ask in ((record or {}).get("setup") or {}).get("asks", ()) if ask["field"] == field), {})

    def needs_key(self, integration: str) -> dict[str, Any] | None:
        """Where an integration's key comes from, in the adapter's words: {say, link}. A link only from an adapter
        Console ships: a site named by one that came from elsewhere is said, not opened."""
        record = self.of(integration, setting_up=True)
        if not (needs := ((record or {}).get("setup") or {}).get("needs_key")):
            return None
        return {"say": needs["say"], "link": f"https://{needs['site']}" if record["tier"] == "vetted" else None}

    def hands(self, integration: str, step: str) -> dict[str, Any]:
        """What an adapter says a person does at the device for one page of its setup: {when, say, ready}, or nothing."""
        record = self.of(integration, setting_up=True)
        return next((one for one in ((record or {}).get("setup") or {}).get("hands", ()) if one["step"] == step), {})

    # --- Console's site ---------------------------------------------------------------------------------------

    def _token(self) -> str | None:
        got = self.data.data.get("adapters")
        on = self.data.switch("cloud") and self.data.switch("ai") and self.data.feature(features.SETUP) and not self.data.data.get("unlinked")
        if not on or not isinstance(got, dict) or not got.get("token") or not self.data.data.get("site"):
            return None
        try:
            return got["token"] if datetime.fromisoformat(got["expires_at"]) > self.data.now() else None
        except (KeyError, TypeError, ValueError):
            return None

    async def _site(self, method: str, path: str, body: dict[str, Any] | None = None, query: dict[str, str] | None = None) -> tuple[int, Any]:
        """One request to the site: its status and what it answered, or (0, None) when it can't be asked."""
        if (token := self._token()) is None:
            return 0, None
        try:
            async with async_get_clientsession(self.hass).request(
                method, f"{self.data.data['site']}/_console/adapters/{path}", json=body, params=query,
                headers={"Authorization": f"Bearer {token}"}, timeout=aiohttp.ClientTimeout(total=40), allow_redirects=False,
            ) as answer:  # fmt: skip
                raw = await answer.read()
                if len(raw) > MAX_BYTES + 1024:
                    return answer.status, None
                try:
                    return answer.status, json.loads(raw) if raw else None
                except ValueError:
                    return answer.status, None
        except (aiohttp.ClientError, TimeoutError):
            return 0, None

    async def _tell(self, integration: str, rev: int, ok: bool) -> None:
        status, _ = await self._site("POST", f"{integration}/proof", {"rev": rev, "ok": ok})
        if 200 <= status < 300:
            self.told[integration] = [rev, ok]
            self._save()

    async def _source(self, integration: str) -> tuple[str, str] | None:
        """Where an integration's public source is and its version, when it is one the site may be asked about:
        Home Assistant's own, or one on the Marketplace's own list. Anything else may be a household's own work.
        The address is left empty when it isn't a plain https one of a named site, and the version when it isn't
        letters, digits and .+_- (the site refuses a version of any other shape)."""
        if integration in NEVER or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", integration):
            return None
        try:
            found = await async_get_integration(self.hass, integration)
        except IntegrationNotFound:
            return None
        if found.is_built_in:
            return "https://github.com/home-assistant/core", _version(HA_VERSION)
        from . import extras  # noqa: PLC0415 (it reads the Marketplace, which only some houses have)

        store = extras._store(self.hass)  # noqa: SLF001
        for repository in store.repositories.list_all if store is not None else ():
            if repository.data.domain == integration and store.repositories.is_default(repository.data.id):
                source = f"https://github.com/{repository.data.full_name}"
                return (source if _SOURCE_OK.fullmatch(source) and len(source) <= 300 else ""), _version(found.version)
        return None

    def _candidates(self) -> list[str]:
        """Integrations set up here with something of their own in the house, and no adapter in use."""
        entities = er.async_get(self.hass)
        with_things = {entry.platform for entry in entities.entities.values() if not entry.disabled_by}
        loaded = {e.domain for e in self.hass.config_entries.async_entries() if e.state is ConfigEntryState.LOADED}
        return sorted(d for d in (loaded & with_things) - NEVER if self.state.get(d) not in (OK, WAITING))

    async def look(self, *integrations: str, tell: bool = False) -> None:
        """For each integration with no adapter in use: ask the site for one, and where it has none, ask it once
        per version of that integration to write one. Nothing at all with cloud access off."""
        if self._token() is None:
            return
        now, asked, open_ = time.monotonic(), 0, self._candidates()
        for integration in integrations or open_:
            if asked >= PER_RUN or integration not in open_:
                continue
            if not tell and now - self._looked.get(integration, -LOOK_AGAIN_S) < LOOK_AGAIN_S:
                continue
            if (source := await self._source(integration)) is None:
                continue
            self._looked[integration], asked = now, asked + 1
            await self._get(integration, *source, why="proof_failed" if self.state.get(integration) == FAILED else "new", tell=tell)

    async def _want_new(self, integration: str) -> None:
        """An adapter stopped fitting: the site may already have a newer one; else it is asked to write one."""
        if self._token() is not None and (source := await self._source(integration)) is not None:
            self._looked[integration] = time.monotonic()
            await self._get(integration, *source, why="proof_failed")

    async def _get(self, integration: str, source: str, version: str, why: str, tell: bool = False) -> None:
        """Ask the site for the adapter, and where it has none (or only the one that failed here), ask once for
        this version of the integration that one be written. The site's answers (protocol/adapters.md):
        202 it is asked for (or this house was added to one already written); 400 `schema`, 413 `too_big` and
        409 `enough` it will never take this ask, so it isn't made again; 429 `too_many` nothing more is asked
        to be written for an hour; anything else is tried another time."""
        status, record = await self._site("GET", integration, query={"version": version, "format": str(FORMAT)})
        if status == 200 and record != self.fetched.get(integration):
            if (refused := self.add(record, integration)) is None:
                if tell and self.state.get(integration) != OK:
                    self.asked.setdefault(integration, {})["tell"] = True
                    self._save()
                return
            _LOGGER.warning("Console: the adapter the site has for %s was declined: %s", integration, refused)
        if status not in (200, 404):
            return  # the site can't say right now: asked again another time
        before = self.asked.get(integration) or {}
        if before.get("version") == version and before.get("why") == why:
            if tell and not before.get("tell") and before.get("again", 0) < len(AGAIN_S):
                before["tell"] = True
                self._save()
            return
        if time.monotonic() < self._hold:
            return
        body = {"integration": integration, "version": version, "home_assistant": _version(HA_VERSION)[:20] or "0"} | ({"source": source} if source else {})
        status, _ = await self._site("POST", "jobs", body | {"why": why, "packet": await self.packet(integration)})
        if status == 429:
            self._hold = time.monotonic() + HOLD_S
        elif status == 202:
            self.asked.pop(integration, None)
            self.asked[integration] = {"version": version, "why": why, "again": 0} | ({"tell": True} if tell else {})
            self._save()
            self._again.pop(integration, None)
            self._again_later(integration)
        elif status in (400, 409, 413):  # not asked again for this version, and not waited for
            self.asked.pop(integration, None)
            self.asked[integration] = {"version": version, "why": why, "again": len(AGAIN_S)}
            self._save()

    # --- asking again -----------------------------------------------------------------------------------------

    @callback
    def _again_later(self, integration: str | None = None) -> None:
        """Set the clock for what was asked to be written and isn't here yet (AGAIN_S says when)."""
        now = time.monotonic()
        for name in [integration] if integration else list(self.asked):
            tries = (self.asked.get(name) or {}).get("again", len(AGAIN_S))
            if isinstance(tries, int) and 0 <= tries < len(AGAIN_S) and self.state.get(name) not in (OK, WAITING):
                self._again.setdefault(name, now + AGAIN_S[tries])
        if self._again_timer is None and self._again:
            wait = max(1.0, min(self._again.values()) - now)
            self._again_timer = async_call_later(self.hass, wait, HassJob(self._asking_again, "console adapters: asking again", cancel_on_shutdown=True))

    @callback
    def _asking_again(self, _now: Any = None) -> None:
        self._again_timer = None
        self.hass.async_create_task(self._ask_again(), "console adapters: asking again")

    async def _ask_again(self) -> None:
        now = time.monotonic()
        for name in [name for name, at in self._again.items() if at <= now + 1][:PER_RUN]:
            del self._again[name]
            asked = self.asked.get(name)
            if asked is None or self.state.get(name) in (OK, WAITING):
                continue
            if self._token() is None or (source := await self._source(name)) is None:
                continue  # it can't be asked now: taken up again at the next handover
            asked["again"] = asked.get("again", 0) + 1
            self._save()
            self._looked[name] = now
            await self._get(name, *source, why=asked.get("why", "new"))
        self._again_later()

    # --- the packet -------------------------------------------------------------------------------------------

    async def packet(self, integration: str) -> dict[str, Any]:
        """What the site gets to write an adapter from: kinds, never things. No name, room, entity id, address or
        serial is read to make it, and anything shaped like one is left out."""
        words = await async_get_translations(self.hass, "en", "config", [integration])
        words |= await async_get_translations(self.hass, "en", "exceptions", [integration])
        start = f"component.{integration}."
        fields = dict(self._fields.get(integration, {}))
        for key in sorted(words):  # a setup Console never walked: the names its pages have, their kind not known
            if (found := re.fullmatch(re.escape(start) + r"config\.step\.[a-z0-9_]+\.data\.([A-Za-z0-9_.-]{1,64})", key)) and len(fields) < 40:
                fields.setdefault(found[1], {"name": found[1], "type": "unknown", "required": False})
        seen: dict[str, dict[str, str | None]] = {}
        for _, of in self._things(integration):
            row = {key: of[key] for key in ("domain", "device_class", "translation_key", "entity_category", "unit")}
            if not _problems({k: v for k, v in row.items() if v is not None}, _MATCH, "") and not any(of_a_house(v) for v in row.values()):
                if all(v is None or len(v) <= most for v, most in zip(row.values(), (40, 40, 64, 20, 20), strict=True)):
                    seen.setdefault(json.dumps(row, sort_keys=True), row)
        errors = sorted({
            text.strip()[:200] for key, text in words.items()
            if re.match(re.escape(start) + r"(config\.(error|abort)\.|exceptions\.)", key) and isinstance(text, str)
            and text.strip() and not of_a_house(text)
        })  # fmt: skip
        services = sorted(f"{integration}.{name}" for name in self.hass.services.async_services_for_domain(integration)
                          if _NAME_OK.fullmatch(name) and len(integration) + len(name) < 100 and not of_a_house(f"{integration}.{name}", entity_ids=False))  # fmt: skip
        asks = [{"name": f["name"], "type": str(f["type"])[:40], "required": bool(f["required"])} for f in fields.values()
                if not of_a_house(f["name"]) and not of_a_house(f["type"])]  # fmt: skip
        packet = {"setup_fields": asks[:FIELDS], "entities": [seen[key] for key in sorted(seen)][:ENTITIES],
                  "services": services[:SERVICES], "errors": errors[:ERRORS]}  # fmt: skip
        def size(value: Any) -> int:
            return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())

        while size(packet) > MAX_BYTES:  # whatever it takes to fit: one off the largest part at a time
            packet[max(packet, key=lambda part: size(packet[part]))].pop()
        return packet


_SOURCE_OK = re.compile(r"https://(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[A-Za-z0-9._~/-]*)?")


def _version(version: Any) -> str:
    """A version as the site takes one: at most 40 letters, digits and .+_-, or nothing."""
    return text if re.fullmatch(r"[0-9A-Za-z.+_-]{0,40}", text := str(version or "")) else ""


_NAME_OK = re.compile(r"[a-z][a-z0-9_]{0,63}")
_WS = f"{DOMAIN}_adapters_ws"


@websocket_api.websocket_command({"type": "console/adapters/shape"})
@callback
def ws_shape(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """main, more or hide for the entities that adapters in use speak of. Reading: anyone signed in."""
    connection.send_result(msg["id"], {"roles": found.roles() if (found := get(hass)) is not None else {}})


# --- for the rest of Console, which needn't know whether adapters are there ------------------------------------


def get(hass: HomeAssistant) -> Adapters | None:
    return getattr(hass.data.get(DOMAIN), "adapters", None)


def role(hass: HomeAssistant, entity_id: str) -> str | None:
    """main, more or hide when an adapter in use says so of this entity; None otherwise (shown as it always was)."""
    return found.role(entity_id) if (found := get(hass)) is not None and found._using else None  # noqa: SLF001


def shown(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether Console shows this entity among a device's controls. Home Assistant's own record of it is untouched."""
    return role(hass, entity_id) != "hide"


def ask_of(hass: HomeAssistant, integration: str, field: Any) -> dict[str, Any]:
    return found.ask_of(integration, str(field)) if (found := get(hass)) is not None else {}


def needs_key(hass: HomeAssistant, integration: str) -> dict[str, Any] | None:
    return found.needs_key(integration) if (found := get(hass)) is not None else None


def hands(hass: HomeAssistant, integration: str, step: Any) -> dict[str, Any]:
    return found.hands(integration, str(step)) if (found := get(hass)) is not None else {}


def key_from(hass: HomeAssistant, integration: str, name: str) -> tuple[str, str]:
    """What to say when an integration wants a key of the house's own first, and the page to send its person to: the
    adapter's words and site, else Console's usual words and Home Assistant's own page about it."""
    needs = needs_key(hass, integration) or {}
    return needs.get("say") or wording.connect_needs_key(name), needs.get("link") or f"https://www.home-assistant.io/integrations/{integration}/"


def screens(hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
    """An adapter's settings screens for a device, for the chat's `screen` tool (kind `app`): a list of
    {id, title, fields: [{match, say}]}; nothing when the device's integration has no adapter in use."""
    return found.screens(device_id) if (found := get(hass)) is not None else []


def app_screen(hass: HomeAssistant, app: str, screen: str = "") -> dict[str, Any] | None:
    """One settings screen of an app, as screens.py draws it (`screens.connect_apps`): {app, id, title, fields:
    [{match, say}]}, or None. `app` is what somebody calls it (the integration, its setup or one of its devices, by
    name); `screen` is the screen's id, or "" for the app's first. Every field is held to the app's own entities:
    an adapter speaks of its own integration and nothing else in the house."""
    found = get(hass)
    if found is None or (integration := found.named(app)) is None:
        return None
    pages = (found.of(integration) or {}).get("screens") or []
    page = next((p for p in pages if p["id"] == screen), None) if screen else (pages[0] if pages else None)
    if page is None:
        return None
    return {"app": integration, "id": page["id"], "title": page["title"],
            "fields": [{"match": field["match"] | {"platform": integration}, "say": field["say"]} for field in page["fields"]]}  # fmt: skip


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).casefold()).strip()


def entities_for(hass: HomeAssistant, device_id: str, match: dict[str, str]) -> list[str]:
    """The entities of a device that one of its screen's fields means."""
    return found.entities_for(device_id, match) if (found := get(hass)) is not None else []


# --- the vault (another part of Console keeps it; these two are the whole of what a setup needs from it) -------


async def vault_reference(hass: HomeAssistant, integration: str, field: str, site: str | None = None) -> str | None:
    """A reference to the key the vault holds for this field of this integration's setup (`vault:<id>`), or None
    when it has none. A reference is not the key. The vault's own rule decides (`vault.reference_for`): only for an
    adapter Console ships, the one key kept for the website that record names, for a field that takes a secret;
    otherwise the person is asked as before."""
    from . import vault  # noqa: PLC0415 (it reads installer.py, which reads this file)

    return vault.reference_for(hass, integration, field, site)


async def vault_value(hass: HomeAssistant, reference: str) -> str | None:
    """The key a reference stands for, for Console to put into Home Assistant's own setup page and nowhere else:
    it is never shown, logged, kept or given to a model. None when the vault won't give it."""
    from . import vault  # noqa: PLC0415 (it reads installer.py, which reads this file)

    return vault.value_of(hass, reference)


async def answers(hass: HomeAssistant, integration: str, rows: list[dict[str, Any]], known: dict[str, Any],
                  kind: Callable[[dict[str, Any]], str], options: Callable[[dict[str, Any]], list[tuple[str, str]]]) -> dict[str, Any]:  # fmt: skip
    """What an adapter answers on a setup page, for the fields the rules left open: a default that fits the
    field, or, for an adapter Console ships, a key from the vault. Everything else on the page stays whose it was."""
    out: dict[str, Any] = {}
    if (found := get(hass)) is None:
        return out
    found.saw(integration, rows, kind)
    record = found.of(integration, setting_up=True) or {}
    site = ((record.get("setup") or {}).get("needs_key") or {}).get("site")  # the vault knows a key by the site it is from
    for row in rows:
        name = str(row["name"])
        ask = found.ask_of(integration, name)
        if not ask or name in known:
            continue
        if ask["how"] == "default" and not ask.get("secret") and _suits(ask.get("default"), kind(row), options(row)):
            out[row["name"]] = ask["default"]
        elif ask["how"] == "vault" and record.get("tier") == "vetted" and kind(row) in ("text", "password"):
            # Only for an adapter Console ships. One from the site may say a field is a key, and the person is then
            # asked for it as one; it is never followed to what the house keeps (vault.reference_for holds this too).
            reference = await vault_reference(hass, integration, name, site)
            if reference and (value := await vault_value(hass, reference)):
                out[row["name"]] = value
    return out


def _suits(value: Any, kind: str, options: list[tuple[str, str]]) -> bool:
    """Whether a default is something this field could hold."""
    if value is None or kind == "password":
        return False
    if options:
        return kind == "select" and str(value) in dict(options)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return kind == "text" and isinstance(value, str)
