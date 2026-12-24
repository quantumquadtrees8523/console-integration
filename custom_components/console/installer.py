"""Setting something up for a person: Console walks Home Assistant's own setup pages itself, and hands over only
for what truly needs a person (owner, 2026-12-23: "the agent should take it away and only yield control to the
human when it cannot do anything").

Home Assistant describes every setup as a run of pages: a form, a choice, a sign-in, a wait. For each page
Console asks who can answer it:

- **Console, with no AI:** a page with nothing to fill in, a field with one possible answer or its own default,
  where the house is, its country, language and time zone.
- **Console, with a model:** a plain choice left over (which region, which kind of device). It is shown the
  page's own words and a few facts about the house, never where the house is, and may say "I can't know".
- **The person:** a sign-in, a password, a code, an account, a button on a device, and anything Console can't know.

What a person types goes from their screen straight into Home Assistant's own setup. It is never given to a
model, never logged and never kept by Console (`test_what_a_person_types_reaches_no_model_and_no_file`).

A setup lives in memory only. Leaving the page keeps it for a while; stopping it leaves nothing behind.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass, field
import json
import logging
import re
import time
from typing import Any
import uuid

import probatio

from homeassistant.config_entries import SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.data_entry_flow import EVENT_DATA_ENTRY_FLOW_PROGRESSED, FlowResultType, InvalidData, UnknownFlow
from homeassistant.helpers import area_registry as ar, config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.translation import async_get_translations

from . import connect, features, openrouter, preferences, wording
from .const import EFFORT_FULL, PATH_SETUP

_LOGGER = logging.getLogger(__name__)

KEEP_S = 30 * 60  # how long a setup waits for its person before it's put away
PAGES = 25  # more than any real setup has: a flow that goes round in circles stops here
SETTLE_S = 12  # how long a new integration gets to bring its things in before Console says what arrived

SECRET = re.compile(r"pass|pin\b|^pin|code|token|key|secret|auth|2fa|otp|credential", re.IGNORECASE)
# Someone's own account or address: only they know it, and a model must never guess one.
THEIRS = re.compile(r"user(name)?$|e-?mail|account|login|phone|host|\bip|address|url|serial|^id$|device_id", re.IGNORECASE)
# A page with nothing to fill in that still needs hands: "press the button on the bridge", "enter this PIN on the TV".
HANDS = re.compile(
    r"\b(press|push|hold|tap|scan|unplug|plug in|turn on|switch on|authori[sz]e|visit|browse to|log ?in|sign ?in|go to|open the|"
    r"put .* in(to)? pairing|pairing mode|enter pin|pin code|accept the|within \d+ seconds)\b|\{(auth_?)?url\}|\{(pin|code|user_code)\}",
    re.IGNORECASE,
)
# Where a device is on the network. Asked only when nothing was found by itself.
WHERE = re.compile(r"^(host|hostname|ip|ip_address|address|url|device_input)$", re.IGNORECASE)
ONLINE = re.compile(r"user|e-?mail|login|phone", re.IGNORECASE)
NONE_FOUND = ("no_devices_found", "no_discovered_devices", "discovery_timeout", "no_devices", "no_unpaired_devices", "no_bridges", "discover_timeout")
ASKS = re.compile(r"^\s*(do|would) you (want|like) to (set ?up|add|start|configure)\b[^?]*\?", re.IGNORECASE)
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

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "domain": self.domain, "name": self.name, "status": self.status, "log": self.log,
                "ask": self.ask, "result": self.result}


def fields_of(schema: Any) -> list[dict[str, Any]]:
    """A page's fields as Home Assistant's own setup window is given them."""
    if schema is None:
        return []
    rows = probatio.to_field_list(schema, custom_serializer=cv.custom_serializer)
    return rows if isinstance(rows, list) else []


def _kind(row: dict[str, Any]) -> str:
    """text, password, number, boolean, select, many, location, or "window" for one only Home Assistant can draw."""
    if selector := row.get("selector"):
        name, how = next(iter(selector.items()))
        how = how or {}
        if name == "text":
            return "password" if how.get("type") == "password" else "window" if how.get("multiple") else "text"
        if name == "select":
            return "many" if how.get("multiple") else "select"
        if name in ("number", "boolean", "location", "country", "language", "timezone"):
            return "text" if name == "timezone" else name
        return "serial" if name == "serial_port" else "window"
    if row.get("type") == "expandable":
        return "section"
    return PLAIN_KINDS.get(str(row.get("type")), "window")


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


def is_secret(row: dict[str, Any]) -> bool:
    return _kind(row) == "password" or bool(SECRET.search(str(row.get("name"))))


def _shown(text: str | None, placeholders: dict[str, Any] | None) -> str:
    """Home Assistant's own words with the names filled in, as plain sentences."""
    out = text or ""
    for key, value in (placeholders or {}).items():
        out = out.replace("{" + key + "}", str(value))
    out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)
    out = re.sub(r"(?m)^\s*<?https?://\S+>?\s*$\n?", "", out)  # an address on a line of its own is a button instead
    out = re.sub(r"\b(select|click|press|tap)( on)? [*'\"]*submit[*'\"]*", f"tap {wording.SETUP_GO_ON}", out, flags=re.IGNORECASE)
    return re.sub(r"[*`_#]{1,3}(?=\S)|(?<=\S)[*`]{1,3}", "", out).strip()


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
        return self.hass.bus.async_listen(EVENT_DATA_ENTRY_FLOW_PROGRESSED, self._moved_on)

    # --- what a screen can ask for ----------------------------------------------------------------------

    async def start(self, domain: str, user_id: str | None, language: str, flow_id: str | None = None) -> Setup:
        """Set one thing up, or go on with the same person's setup of it that's already open."""
        self._put_away()
        for setup in self.setups.values():
            if setup.domain == domain and setup.user_id == user_id and setup.status in ("working", "yours") and flow_id in (None, setup.flow_id):
                return setup
        service, _ = await connect.find(self.hass, domain)
        name = service.name if service else domain
        setup = Setup(service.domain if service else domain, name, user_id, language)
        self.setups[setup.id] = setup
        if service is None or not service.config_flow:
            self._stop(setup, wording.connect_by_hand(name))
            return setup
        if await connect.needs_key(self.hass, setup.domain):
            self._stop(setup, wording.connect_needs_key(name), link=f"https://www.home-assistant.io/integrations/{setup.domain}/",
                       label=wording.connect_key_label(name))
            return setup
        self._say(setup, wording.setup_opening(name))
        self._go(setup, self._open(setup, flow_id))
        return setup

    @callback
    def open_for(self, domain: str, user_id: str | None) -> Setup | None:
        """This person's setup of one thing that is still going, or just finished."""
        self._put_away()
        return next((s for s in reversed(self.setups.values()) if s.domain == domain and s.user_id == user_id and s.status != "stopped"), None)

    async def answer(self, setup_id: str, values: dict[str, Any]) -> Setup:
        """What the person typed, chose or did. It goes into Home Assistant's own setup and nowhere else."""
        setup = self.setups[setup_id]
        if setup.status != "yours" or not setup.ask:
            return setup
        kind, asked = setup.ask["kind"], setup.ask
        setup.mine = False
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
            self._go(setup, self._configure(setup, {**setup.filled, **self._typed(known, typed)}))
        else:  # they did what the page asked: pressed the button, signed in
            self._go(setup, self._configure(setup, {} if kind == "do" else None))
        self.changed(setup)
        return setup

    @callback
    def cancel(self, setup_id: str) -> None:
        setup = self.setups.pop(setup_id, None)
        if setup and setup.flow_id and setup.status in ("working", "yours"):
            with contextlib.suppress(UnknownFlow):
                self.hass.config_entries.flow.async_abort(setup.flow_id)
        if setup:
            setup.status = "stopped"

    async def remove(self, setup_id: str) -> bool:
        """Undo a finished setup: take what it added out of Home Assistant again."""
        setup = self.setups.get(setup_id)
        if not setup or not setup.entry_id or not self.hass.config_entries.async_get_entry(setup.entry_id):
            return False
        await self.hass.config_entries.async_remove(setup.entry_id)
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
        if event := self._waiting.get(setup.id):
            event.set()
        for listener in list(self._listeners.get(setup.id, ())):
            listener(setup.view())

    @callback
    def _say(self, setup: Setup, text: str) -> None:
        setup.log.append({"text": text})
        self.changed(setup)

    @callback
    def _stop(self, setup: Setup, why: str, link: str | None = None, label: str | None = None) -> None:
        setup.status, setup.ask, setup.filled, setup.step, setup.schema = "stopped", None, {}, None, None
        setup.result = {"why": why} | ({"link": link, "label": label} if link else {})
        self.changed(setup)

    @callback
    def _needs(self, setup: Setup, ask: dict[str, Any]) -> None:
        setup.status, setup.ask, setup.touched = "yours", ask, time.monotonic()
        self.changed(setup)

    @callback
    def _put_away(self) -> None:
        for setup in [s for s in self.setups.values() if time.monotonic() - s.touched > KEEP_S]:
            self.cancel(setup.id)

    @callback
    def _go(self, setup: Setup, work) -> None:
        async def run() -> None:
            try:
                await work
            except Exception as error:  # noqa: BLE001  (any integration's own code runs in here)
                # The kind of failure only: its text can hold what the person typed.
                _LOGGER.warning("Console: setting up %s stopped (%s)", setup.domain, type(error).__name__)
                self._stop(setup, wording.setup_broke(setup.name))
                setup.result["broke"] = True

        self.hass.async_create_task(run(), f"console setup {setup.domain}")

    async def _open(self, setup: Setup, flow_id: str | None) -> None:
        """Start on what Home Assistant already found on the network when there is just one, else from its first page."""
        flows = self.hass.config_entries.flow
        found = [f for f in flows.async_progress_by_handler(setup.domain) if f["context"].get("source") not in (SOURCE_USER, "reauth", "reconfigure")]
        if flow_id is None and len(found) == 1:
            flow_id = found[0]["flow_id"]
        if flow_id:
            setup.flow_id = flow_id
            self._say(setup, wording.SETUP_FOUND)
            try:
                result = await flows.async_configure(flow_id)
            except UnknownFlow:
                result = await flows.async_init(setup.domain, context={"source": SOURCE_USER})
        else:
            result = await flows.async_init(setup.domain, context={"source": SOURCE_USER})
        await self._read(setup, result)

    async def _configure(self, setup: Setup, values: dict[str, Any] | None) -> None:
        schema = setup.schema
        setup.filled = {}
        try:
            result = await self.hass.config_entries.flow.async_configure(setup.flow_id, values)
        except InvalidData as error:
            # The page itself refused a value (a number that isn't one). Ask the person for the whole page.
            names = {str(path) for path in (error.schema_errors or {})}
            step = setup.step or {}
            await self._ask_page(setup, step, fields_of(schema), {}, {name: wording.SETUP_CHECK_FIELD for name in names})
            return
        except UnknownFlow:
            self._stop(setup, wording.setup_expired(setup.name))
            return
        await self._read(setup, result)

    @callback
    def _moved_on(self, event: Event) -> None:
        setup = next((s for s in self.setups.values() if s.flow_id == event.data.get("flow_id") and s.status in ("working", "yours")), None)
        if setup and (setup.step or {}).get("type") in (FlowResultType.EXTERNAL_STEP, FlowResultType.SHOW_PROGRESS):
            setup.ask, setup.status = None, "working"
            self._go(setup, self._configure(setup, None))

    async def _words(self, setup: Setup, language: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for category in ("config", "selector"):
            out |= await async_get_translations(self.hass, language, category, [setup.domain])
        return out

    async def _read(self, setup: Setup, result: dict[str, Any]) -> None:
        """One page: answer it, or hand it over."""
        for _ in range(PAGES):
            setup.flow_id = result.get("flow_id") or setup.flow_id
            setup.step, setup.schema = {k: v for k, v in result.items() if k != "data_schema"}, result.get("data_schema")
            kind = result["type"]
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
            setup.mine = True
            try:
                result = await self.hass.config_entries.flow.async_configure(setup.flow_id, answer)
            except InvalidData:
                # Console's own answer didn't fit the page: the person gets it, with nothing filled in for them.
                await self._ask_page(setup, result, fields_of(result.get("data_schema")), {}, {})
                return
        self._stop(setup, wording.setup_broke(setup.name))

    async def _watch(self, setup: Setup, result: dict[str, Any]) -> None:
        """A wait: the device is doing something, and may want a hand."""
        words, english = await self._words(setup, setup.language), await self._words(setup, "en")
        key = f"component.{setup.domain}.config.progress.{result.get('progress_action')}"
        text = _shown(words.get(key) or english.get(key), result.get("description_placeholders"))
        if text and HANDS.search(english.get(key) or ""):
            self._needs(setup, {"kind": "wait", "title": wording.SETUP_YOUR_TURN, "text": text, "links": _links(english.get(key), result.get("description_placeholders"))})
        elif text:
            self._say(setup, text)

    async def _fill(self, setup: Setup, step: dict[str, Any]) -> dict[str, Any] | None:
        """The answer to a form, or None when the person has been asked instead."""
        rows, errors = fields_of(step.get("data_schema")), step.get("errors") or {}
        english = await self._words(setup, "en")
        page = f"component.{setup.domain}.config.step.{step['step_id']}"
        text = english.get(f"{page}.description") or ""
        if not rows:
            rest = ASKS.sub("", text)
            if errors or (HANDS.search(rest) and not ASKS.match(text)):
                await self._ask_hands(setup, step, errors)
                return None
            if ASKS.match(text) and HANDS.search(rest) or "popup" in rest:
                words = await self._words(setup, setup.language)
                shown = _shown(ASKS.sub("", words.get(f"{page}.description") or text), step.get("description_placeholders"))
                self._say(setup, shown or wording.SETUP_CONFIRMED)
            else:
                self._say(setup, wording.SETUP_CONFIRMED)
            return {}
        if any(_kind(r) == "serial" for r in rows):
            if not (ports := await self._sticks()):
                self._stop(setup, wording.setup_no_stick(setup.name))
                return None
            rows = [{**r, "selector": {"select": {"options": ports}}} if _kind(r) == "serial" else r for r in rows]
        known, left = self._without_ai(rows)
        again = step["step_id"] in setup.tried
        setup.tried.add(step["step_id"])
        person = [r for r in left if is_secret(r) or THEIRS.search(str(r["name"])) or _kind(r) in ("window", "section")]
        plain = [r for r in left if r not in person]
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
            elif name in house and house[name] not in (None, "") and (not options or str(house[name]) in dict(options)):
                known[name] = house[name]
            elif (given := _given(row)) is not None and not is_secret(row):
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
        page = f"component.{setup.domain}.config.step.{step['step_id']}"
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
        page = f"component.{setup.domain}.config.step.{step['step_id']}"
        def named(source: dict[str, str]) -> dict[str, str]:
            return {o: (raw[o] if isinstance(raw, dict) else None) or source.get(f"{page}.menu_options.{o}") or o.replace("_", " ").capitalize() for o in raw}
        options = named(english)
        if len(options) == 1:
            return next(iter(options))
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
                            "text": _shown(words.get(f"{page}.description"), step.get("description_placeholders")),
                            "options": [{"value": k, "label": v} for k, v in named(words).items()]})
        return None

    async def _model(self, page: dict[str, Any], setup: Setup) -> dict[str, Any]:
        """Ask a model about one page: this house's quick one, then the other family's if it can't be reached. Nothing when AI is off or used up:
        the person is asked instead, and the setup still works."""
        if not self.data.feature(features.SETUP) or self.data.cloud_state() not in ("ok", "near_limit") or (inference := self.data.key()) is None:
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

    # --- handing over -----------------------------------------------------------------------------------

    def _label(self, setup: Setup, words: dict[str, str], step: dict[str, Any], name: str) -> str:
        return words.get(f"component.{setup.domain}.config.step.{step.get('step_id')}.data.{name}") or str(name).replace("_", " ").capitalize()

    async def _ask_hands(self, setup: Setup, step: dict[str, Any], errors: dict[str, str]) -> None:
        words = await self._words(setup, setup.language)
        page, blanks = f"component.{setup.domain}.config.step.{step['step_id']}", step.get("description_placeholders")
        text = words.get(f"{page}.description")
        self._needs(setup, {"kind": "do", "title": _shown(words.get(f"{page}.title"), blanks) or wording.SETUP_YOUR_TURN,
                            "text": _shown(text, blanks) or wording.SETUP_TRY_AGAIN, "links": _links(text, blanks),
                            "error": self._error(setup, words, errors.get("base")), "label": wording.SETUP_DID_IT})

    async def _ask_page(self, setup: Setup, step: dict[str, Any], rows: list[dict[str, Any]], known: dict[str, Any], errors: dict[str, str]) -> None:
        """Give the person the fields Console can't answer, in Console's look. What it knows stays filled in."""
        if any(r["name"] not in known and (_kind(r) == "section" or (_kind(r) == "window" and r.get("required"))) for r in rows):
            with contextlib.suppress(UnknownFlow):
                self.hass.config_entries.flow.async_abort(setup.flow_id)
            self._stop(setup, wording.setup_window(setup.name), link=connect.ADD + setup.domain, label=wording.connect_title(setup.name))
            return
        words = await self._words(setup, setup.language)
        page, blanks = f"component.{setup.domain}.config.step.{step.get('step_id')}", step.get("description_placeholders")
        shown = []
        for row in rows:
            if _kind(row) in ("window", "section", "location"):
                continue
            name, kind = str(row["name"]), _kind(row)
            how = (row.get("selector") or {}).get("select") or {}
            names = f"component.{setup.domain}.selector.{how.get('translation_key')}.options."
            shown.append({
                "name": name, "label": self._label(setup, words, step, name), "help": _shown(words.get(f"{page}.data_description.{name}"), blanks),
                "kind": "password" if is_secret(row) and kind == "text" and re.search("pass|secret|token|key", name, re.IGNORECASE) else kind,
                "required": bool(row.get("required")), "error": self._error(setup, words, errors.get(name)),
                **({"options": [{"value": v, "label": words.get(names + v) or w} for v, w in _options(row)]} if _options(row) else {}),
                # What Console or the page suggests, never something secret.
                **({"value": value} if not is_secret(row) and (value := known.get(name, _given(row))) is not None else {}),
            })
        asked = {row["name"] for row in shown}
        setup.filled = {k: v for k, v in known.items() if k not in asked}
        text = words.get(f"{page}.description")
        title, says, error = _shown(words.get(f"{page}.title"), blanks), _shown(text, blanks), self._error(setup, words, errors.get("base"))
        must = [str(r["name"]) for r in rows if r.get("required")]
        account = any(ONLINE.search(n) for n in must)
        lost = any(WHERE.match(n) and not (n == "url" and account) for n in must)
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
        self._needs(setup, {"kind": "fields", "title": title or wording.setup_needs(setup.name), "text": says, "links": _links(text, blanks), "fields": shown,
                            "secret": any(is_secret(r) for r in rows), "error": error, "again": lost, "label": wording.SETUP_GO_ON})

    @staticmethod
    def _error(setup: Setup, words: dict[str, str], code: str | None) -> str | None:
        return None if not code else words.get(f"component.{setup.domain}.config.error.{code}") or (code if " " in str(code) else wording.SETUP_TRY_AGAIN)

    @staticmethod
    def _typed(known: dict[str, dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for name, value in values.items():
            if known[name]["kind"] == "number" and isinstance(value, str):
                with contextlib.suppress(ValueError):
                    value = float(value) if "." in value else int(value)
            elif known[name]["kind"] in ("text", "password") and isinstance(value, str):
                value = value.strip()
            out[name] = value
        return out

    # --- the end ----------------------------------------------------------------------------------------

    async def _aborted(self, setup: Setup, result: dict[str, Any]) -> None:
        words, reason = await self._words(setup, setup.language), str(result.get("reason"))
        text = _shown(words.get(f"component.{setup.domain}.config.abort.{reason}"), result.get("description_placeholders"))
        if reason in ("already_configured", "single_instance_allowed", "all_configured", "already_configured_device", "already_configured_account"):
            self._stop(setup, wording.setup_already(setup.name))
        elif reason in NONE_FOUND:
            self._stop(setup, wording.setup_none_found(setup.name))
        else:
            self._stop(setup, wording.setup_stopped(setup.name, text))

    async def _finish(self, setup: Setup, entry: ConfigEntry) -> None:
        """Wait for its things to arrive, put the obvious ones in their rooms, and say what came."""
        setup.entry_id = entry.entry_id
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
