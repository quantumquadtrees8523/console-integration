"""Adapters (adapters.py): how one integration fits Console, as data. The format, the few kept on the box, the
proof, the way to Console's site for one that's missing, and that nothing of a house goes there."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import random
import re

from jsonschema import Draft202012Validator
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockModule, async_fire_time_changed, async_mock_service, flush_store, mock_config_flow, mock_integration, mock_platform

import homeassistant.components
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory, __version__ as HA_VERSION
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.console import adapters, connect, features

from .conftest import link

SCHEMA = json.loads((Path(__file__).parent / "adapter.schema.json").read_text())
VALID = Draft202012Validator(SCHEMA)
SHIPPED = Path(adapters.__file__).parent / "adapters"
SITE = "https://console.example"

# An adapter for a pretend vacuum's integration, with every part of the format in it.
ADAPTER = {
    "format": 1,
    "integration": "vacbot",
    "tier": "adapted",
    "rev": 3,
    "proven_on": {"integration": ["1.4.0"], "home_assistant": ["2026.12"]},
    "requires": ["shape"],
    "setup": {
        "asks": [
            {"field": "host", "how": "find", "say": "Where the robot is on your network"},
            {"field": "plan", "how": "default", "default": "home"},
            {"field": "nickname", "how": "ask", "say": "What you call it in its own app"},
            {"field": "cloud_id", "how": "vault", "secret": True},
        ],
        "needs_key": {"site": "developer.vacbot.example", "say": "Vacbot wants a key of this house's own, from its developer site."},
    },
    "shape": {
        "kind": "vacuum",
        "main": [{"domain": "vacuum"}],
        "more": [{"domain": "sensor", "device_class": "battery"}, {"domain": "button", "translation_key": "find_me"}],
        "hide": [{"entity_category": "diagnostic"}, {"domain": "switch", "translation_key": "child_lock"}],
    },
    "actions": [
        {"id": "clean_room", "say": "Clean one room", "service": "vacuum.send_command", "on": "main",
         "data": {"command": "app_segment_clean", "params": "{room}"}, "args": {"room": {"type": "string", "say": "Which room"}}},
        {"id": "find_me", "say": "Make it say where it is", "service": "button.press", "on": "more"},
        {"id": "locate", "say": "Ask the maker where it is", "service": "vacbot.locate", "on": "none", "data": {"loud": "{loud}"},
         "args": {"loud": {"type": "boolean"}}},
    ],
    "screens": [{"id": "settings", "title": "Vacuum settings", "fields": [
        {"match": {"domain": "select", "translation_key": "mop_mode"}, "say": "Mop mode"},
        {"match": {"domain": "select", "translation_key": "carpet_mode"}, "say": "On carpets"}]}],
    "upkeep": {"quiet": [{"domain": "sensor", "translation_key": "rssi"}]},
    "proof": [{"has_entity": {"domain": "vacuum"}}, {"has_service": "vacbot.locate"}],
}  # fmt: skip
# What is this house's own, and must never leave it or get into an adapter.
OF_THE_HOUSE = ("Quokka", "quokka", "Wombat", "wombat", "Asha", "192.168.7.23", "SN-4471-ZX", "a4:c1:38:0b:5e:9d", "asha@example.com")


def adapter(**changes) -> dict:
    return copy.deepcopy(ADAPTER) | changes


async def vacbot(hass, state: ConfigEntryState = ConfigEntryState.LOADED, things: bool = True) -> MockConfigEntry:
    """A house with a robot vacuum in it: named, in a room, with an address and a serial."""
    mock_integration(hass, MockModule("vacbot"))
    entry = MockConfigEntry(domain="vacbot", title="Asha's robot", unique_id="SN-4471-ZX", state=state,
                            data={"host": "192.168.7.23", "serial": "SN-4471-ZX", "username": "asha@example.com"})  # fmt: skip
    entry.add_to_hass(hass)
    if not things:
        return entry
    room = ar.async_get(hass).async_create("Wombat room")
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("vacbot", "SN-4471-ZX")}, connections={(dr.CONNECTION_NETWORK_MAC, "a4:c1:38:0b:5e:9d")},
        name="Quokka the vacuum", serial_number="SN-4471-ZX", manufacturer="Vacbot", model="V7",
    )  # fmt: skip
    dr.async_get(hass).async_update_device(device.id, area_id=room.id)
    entities = er.async_get(hass)
    for domain, key, more, value in (
        ("vacuum", "vacuum", {}, "docked"),
        ("sensor", "battery", {"original_device_class": "battery", "unit_of_measurement": "%"}, "87"),
        ("sensor", "rssi", {"translation_key": "rssi", "entity_category": EntityCategory.DIAGNOSTIC, "unit_of_measurement": "dBm"}, "-61"),
        ("button", "find_me", {"translation_key": "find_me"}, "unknown"),
        ("select", "mop_mode", {"translation_key": "mop_mode", "entity_category": EntityCategory.CONFIG}, "deep"),
        ("switch", "child_lock", {"translation_key": "child_lock"}, "off"),
    ):
        made = entities.async_get_or_create(domain, "vacbot", f"SN-4471-ZX-{key}", config_entry=entry, device_id=device.id,
                                            suggested_object_id=f"quokka_{key}", original_name=f"Quokka {key}", **more)  # fmt: skip
        hass.states.async_set(made.entity_id, value, {"friendly_name": f"Quokka {key}"} | ({"unit_of_measurement": more["unit_of_measurement"]} if "unit_of_measurement" in more else {}))
    async_mock_service(hass, "vacbot", "locate")
    async_mock_service(hass, "vacuum", "send_command")
    return entry


def handed(console, **more) -> None:
    """What the site hands over, with the token for its adapters."""
    link(console)
    console.apply_relay_config({"site": SITE, "adapters": {"token": "ad1.x.y", "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()}} | more)


async def settled(hass, seconds: float = adapters.SETTLE_S + 1) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


# --- the format ---------------------------------------------------------------------------------------------


def _written_out(node, defs):
    if isinstance(node, dict):
        if "$ref" in node:
            return _written_out(defs[node["$ref"].rsplit("/", 1)[1]], defs)
        return {key: _written_out(value, defs) for key, value in node.items()}
    return [_written_out(value, defs) for value in node] if isinstance(node, list) else node


def _words_of(node) -> set[str]:
    """Every word of JSON Schema a rule uses."""
    if isinstance(node, list):
        return {word for inner in node for word in _words_of(inner)}
    if not isinstance(node, dict):
        return set()
    out = set(node) - {"properties"}
    for inner in node.get("properties", {}).values():
        out |= _words_of(inner)
    for word in ("items", "additionalProperties"):
        out |= _words_of(node.get(word))
    return out


def test_the_format_here_is_the_contracts():
    """tests/adapter.schema.json is a copy of the contract's schema (console-home protocol/schemas). The rules
    adapters.py reads are that schema with its references written out, and it knows every word the schema uses."""
    contract = Path("/home/user/contracts/adapter.schema.json")
    if contract.exists():  # where the contract is at hand, the copy is the contract
        assert json.loads(contract.read_text()) == SCHEMA
    rules = {key: SCHEMA[key] for key in ("type", "required", "properties")}
    assert _written_out(rules, SCHEMA["$defs"]) == adapters.FORMAT_1
    assert _words_of(adapters.FORMAT_1) <= {
        "type", "required", "const", "enum", "pattern", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems", "uniqueItems",
        "items", "minProperties", "maxProperties", "additionalProperties",
    }  # fmt: skip
    assert adapters.FORMAT == SCHEMA["properties"]["format"]["const"] and set(adapters.PARTS) == set(SCHEMA["properties"]["requires"]["items"]["enum"])


GOOD = (
    ADAPTER,
    {"format": 1, "integration": "x", "tier": "vetted", "rev": 1, "proof": [{"has_service": "x.y"}]},
    adapter(rev=1.0, someday={"anything": [1, 2]}),  # a whole number however it's written; a key nobody knows is ignored
    adapter(setup={"asks": [{"field": "a.b-c", "how": "default", "default": None, "new": 1}]}),
    adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "args": {"n": {"type": "number", "options": [1, 2.5, "x"]}}}]),
)
BAD = (
    None, [], "adapter", {},
    adapter(format=2), adapter(format=True), adapter(format="1"), adapter(integration="Vacbot"), adapter(integration=""), adapter(tier="raw"),
    adapter(rev=0), adapter(rev=1.5), adapter(rev=True), adapter(rev=1000001), adapter(proof=[]), adapter(proof=[{}]),
    adapter(proof=[{"has_entity": {"domain": "vacuum"}, "has_service": "a.b"}]), adapter(proof=[{"has_thing": 1}]),
    adapter(proof=[{"has_service": "locate"}]), adapter(proof=[{"has_entity": {}}]), adapter(proof=[{"has_entity": {"name": "Quokka"}}]),
    adapter(proof=[{"has_service": "a.b"}] * 21), adapter(requires=["shape", "shape"]), adapter(requires=["telepathy"]), adapter(requires="shape"),
    adapter(setup=[]), adapter(setup={"asks": [{"field": "host"}]}), adapter(setup={"asks": [{"field": "a b", "how": "ask"}]}),
    adapter(setup={"asks": [{"field": "a", "how": "guess"}]}), adapter(setup={"asks": [{"field": "a", "how": "ask", "say": ""}]}),
    adapter(setup={"asks": [{"field": "a", "how": "ask", "say": "x" * 201}]}), adapter(setup={"asks": [{"field": "a", "how": "default", "default": [1]}]}),
    adapter(setup={"asks": [{"field": "a", "how": "ask", "secret": "yes"}]}), adapter(setup={"needs_key": {"site": "developer.example.com"}}),
    adapter(setup={"needs_key": {"site": "Developer.Example.com/x", "say": "a"}}), adapter(shape={"kind": "spaceship"}),
    adapter(shape={"main": [{"domain": "vacuum", "entity_id": "vacuum.quokka"}]}), adapter(shape={"main": [{"domain": "Vacuum"}]}),
    adapter(shape={"hide": [{"entity_category": "system"}]}), adapter(shape={"more": [{"unit": "x" * 21}]}),
    adapter(shape={"main": [{"domain": "light"}] * 41}), adapter(actions={}), adapter(actions=[{"id": "a", "say": "b"}]),
    adapter(actions=[{"id": "A", "say": "b", "service": "c.d"}]), adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "on": "all"}]),
    adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "args": {"x": {}}}]),
    adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "args": {"x": {"type": "list"}}}]),
    adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "args": {"x": {"type": "string", "options": [True]}}}]),
    adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "data": dict.fromkeys(map(str, range(21)), 1)}]),
    adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "asks_first": 1}]), adapter(screens=[{"id": "a", "title": "b"}]),
    adapter(screens=[{"id": "a", "title": "b", "fields": [{"match": {"domain": "select"}}]}]),
    adapter(screens=[{"id": "a", "title": "b", "fields": [{"match": {}, "say": "c"}]}]), adapter(upkeep={"quiet": {"domain": "sensor"}}),
    adapter(proven_on={"integration": ["x" * 41]}), adapter(proven_on={"home_assistant": [2026]}),
)  # fmt: skip


def test_the_validator_says_what_the_contracts_schema_says():
    """No dependency Home Assistant doesn't have: adapters.check is Console's own, held to the schema's verdict on
    good records, bad ones, and a few thousand made by breaking a good one somewhere."""
    for record in GOOD:
        assert VALID.is_valid(record) and adapters.check(record) == [], record
    for record in BAD:
        assert not VALID.is_valid(record) and adapters.check(record), record
    dice = random.Random(6)
    wrong = (None, True, 0, 1.5, -1, 10**7, "", "x" * 300, "Has Capitals", [], {}, [1, 1], {"a": 1}, "vacuum", "config", 1)

    def spots(node, path=()):
        yield path
        for key, inner in node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ():
            yield from spots(inner, (*path, key))

    places, same, broken = list(spots(ADAPTER)), 0, 0
    for _ in range(3000):
        record, path = copy.deepcopy(ADAPTER), dice.choice(places[1:])
        at = record
        for key in path[:-1]:
            at = at[key]
        how = dice.random()
        if how < 0.6:
            at[path[-1]] = dice.choice(wrong)
        elif how < 0.8 and isinstance(at, dict):
            del at[path[-1]]
        elif isinstance(at, dict):
            at[dice.choice(("extra", "entity_id", "has_entity"))] = dice.choice(wrong)
        else:
            at.extend(copy.deepcopy(at) * dice.choice((1, 50)))
        verdict = VALID.is_valid(record)
        assert (adapters.check(record) == []) is verdict, record
        same, broken = same + verdict, broken + (not verdict)
    assert same > 300 and broken > 300, "the breaking found both kinds"


def test_what_a_box_declines_beyond_the_format(monkeypatch):
    assert adapters.declined(ADAPTER) is None and adapters.declined(ADAPTER, "vacbot", fetched=True) is None
    assert "another integration" in adapters.declined(ADAPTER, "roborock")
    assert "vetted" in adapters.declined(adapter(tier="vetted"), "vacbot", fetched=True)  # those ship with Console, and only so
    big = adapter(actions=[{"id": f"a{i}", "say": "x" * 200, "service": "c.d", "data": {str(n): "y" * 150 for n in range(20)}} for i in range(12)])
    assert adapters.check(big) == [] and "larger" in adapters.declined(big)
    # Nothing shaped like something of a house, anywhere in it.
    # What the site refuses (its privacy pattern) and a little more: the box checks again, whoever sent it.
    for text in ("http://192.168.7.23/api", "192.168.7.23", "192.168.7.23:8123", "a4:c1:38:0b:5e:9d", "fe80:0:0:0:1c2d", "asha@example.com", "two\x07lines",
                 "sn4471zx90ab12", "ab12cd34ef56", "Call 55512345", "quokka.local", "the light.kitchen lamp", "sensor.quokka_battery", 20261230):  # fmt: skip
        assert "address" in adapters.declined(adapter(setup={"asks": [{"field": "host", "how": "default", "default": text}]})), text
    assert "address" in adapters.declined(adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "data": {"light.kitchen": 1}}])), "a key, too"
    assert "address" in adapters.declined(adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "data": {"to": "media_player.den"}}]))
    # A service and the site a key comes from are shaped like entity ids by nature, and may be; so are plain words and small numbers.
    fine = adapter(setup={"asks": [{"field": "port", "how": "default", "default": 8123}, {"field": "mode", "how": "default", "default": "favorite_now_playing"}],
                          "needs_key": {"say": "Make a key at the maker's site.", "site": "switch.example"}},
                   actions=[{"id": "a", "say": "b", "service": "light.turn_on"}], proof=[{"has_service": "vacuum.send_command"}])  # fmt: skip
    assert adapters.declined(fine) is None
    # An action never says which things it is for: Console does, from the device somebody named.
    for key in ("entity_id", "device_id", "area_id"):
        assert "names its own things" in adapters.declined(adapter(actions=[{"id": "a", "say": "b", "service": "c.d", "data": {key: "all"}}]))
    # A part it requires that this Console can't use: the whole adapter is declined, not half used.
    monkeypatch.setattr(adapters, "UNDERSTOOD", frozenset(adapters.PARTS) - {"shape"})
    assert "requires shape" in adapters.declined(ADAPTER)
    assert adapters.declined({k: v for k, v in ADAPTER.items() if k != "requires"}) is None  # merely having a part isn't requiring it


def test_every_adapter_console_ships_is_one():
    shipped = sorted(SHIPPED.glob("*.json"))
    assert [file.stem for file in shipped] == ["lutron_caseta", "music_assistant"], "the vetted apps"
    for file in shipped:
        record = json.loads(file.read_text())
        assert VALID.is_valid(record) and adapters.declined(record, file.stem) is None and record["tier"] == "vetted"
        assert len(file.read_bytes()) <= adapters.MAX_BYTES


# --- on the box ---------------------------------------------------------------------------------------------


async def test_the_shipped_ones_are_loaded_and_wait_for_their_integration(hass, console):
    assert set(console.adapters.vetted) == {"lutron_caseta", "music_assistant"} and console.adapters.fetched == {}
    assert console.adapters.state == dict.fromkeys(("lutron_caseta", "music_assistant"), adapters.WAITING)
    assert console.adapters.of("music_assistant") is None, "nothing is shaped by an adapter that hasn't proved"
    assert console.adapters.of("music_assistant", setting_up=True)["tier"] == "vetted", "a setup may use it: that is what brings the integration"


async def test_the_box_stays_small_however_many_arrive(hass, console, hass_storage):
    """The test that fills it up (PRINCIPLES.md, "The box is small"): hundreds of adapters, each as large as one
    may be, and hundreds of integrations asked about. What is kept and written has a ceiling."""
    filler = [{"id": f"a{i}", "say": "x" * 200, "service": "c.d", "data": {str(n): "y" * 100 for n in range(11)}} for i in range(20)]
    for n in range(300):
        record = adapter(integration=f"app_{n}", actions=filler)
        assert adapters.MAX_BYTES - 4096 < len(json.dumps(record)) <= adapters.MAX_BYTES
        assert console.adapters.add(record, f"app_{n}") is None
        console.adapters.asked[f"app_{n}"] = {"version": "1.0.0", "why": "new"}
        console.adapters.saw(f"app_{n}", [{"name": f"field_{i}", "required": True} for i in range(100)], lambda row: "text")
    console.adapters._save()  # noqa: SLF001
    assert list(console.adapters.fetched) == [f"app_{n}" for n in range(300 - adapters.KEEP, 300)], "the oldest went"
    assert len(console.adapters.asked) == adapters.ASKED and len(console.adapters._fields) == adapters.KEEP  # noqa: SLF001
    assert all(len(fields) == 40 for fields in console.adapters._fields.values())  # noqa: SLF001
    assert console.adapters.add(adapter(integration="app_1", actions=filler * 2), "app_1"), "one that is too large never gets in"
    await flush_store(console.adapters._store)  # noqa: SLF001
    written = json.dumps(hass_storage["console_adapters"]["data"])
    assert len(written) <= adapters.KEEP * adapters.MAX_BYTES + 64 * 1024


async def test_it_is_written_seldom_and_only_when_something_is_new(hass, console, hass_storage):
    await vacbot(hass)
    assert console.adapters.add(ADAPTER, "vacbot") is None
    assert "console_adapters" not in hass_storage, "not at once"
    await settled(hass, adapters.SAVE_S + 1)
    assert hass_storage["console_adapters"]["data"]["fetched"] == {"vacbot": ADAPTER}
    del hass_storage["console_adapters"]
    for _ in range(5):  # the same one again, proved again and again: nothing to write
        assert console.adapters.add(copy.deepcopy(ADAPTER), "vacbot") is None
        console.adapters.prove_all()
    await settled(hass, adapters.SAVE_S + 1)
    assert "console_adapters" not in hass_storage


async def test_what_was_kept_is_there_after_a_restart_and_checked_again(hass, hass_storage):
    from homeassistant.setup import async_setup_component

    from custom_components.console.const import DOMAIN

    hass_storage["console_adapters"] = {"version": 1, "key": "console_adapters", "data": {
        "fetched": {"vacbot": ADAPTER, "broken": adapter(integration="broken", rev=0), "sly": adapter(integration="sly", tier="vetted")},
        "asked": {"vacbot": {"version": "1.4.0", "why": "new"}}, "told": {"vacbot": [3, True], "gone": [1, True]}}}  # fmt: skip
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Console", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    kept = hass.data[DOMAIN].adapters
    assert kept.fetched == {"vacbot": ADAPTER} and kept.told == {"vacbot": [3, True]} and kept.asked["vacbot"]["version"] == "1.4.0"


async def test_erasing_consoles_data_erases_what_came_from_the_site(hass, console, hass_storage):
    from custom_components.console import wipe

    await vacbot(hass)
    assert console.adapters.add(ADAPTER, "vacbot") is None
    console.adapters.asked["hue"] = {"version": "1", "why": "new", "again": 0}
    await flush_store(console.adapters._store)  # noqa: SLF001
    assert "console_adapters" in hass_storage and adapters.role(hass, "sensor.quokka_rssi") == "hide"
    await wipe.erase_data(hass, wipe.WORDS_DATA)
    await hass.async_block_till_done()
    assert "console_adapters" not in hass_storage
    assert (console.adapters.fetched, console.adapters.asked, console.adapters.told) == ({}, {}, {})
    assert adapters.role(hass, "sensor.quokka_rssi") is None and "music_assistant" in console.adapters.vetted, "what Console ships stays"


# --- matching and proof ---------------------------------------------------------------------------------------


async def test_an_entity_is_matched_by_its_kind_and_nothing_else(hass, console):
    await vacbot(hass)
    entities = er.async_get(hass)
    of = {key: adapters.traits(entities.async_get(f"{key.split('.')[0]}.quokka_{key.split('.')[1]}"), hass.states.get(f"{key.split('.')[0]}.quokka_{key.split('.')[1]}"))
          for key in ("vacuum.vacuum", "sensor.battery", "sensor.rssi", "select.mop_mode")}  # fmt: skip
    assert of["sensor.battery"] == {"domain": "sensor", "device_class": "battery", "translation_key": None, "entity_category": None, "platform": "vacbot", "unit": "%"}
    assert adapters.fits({"domain": "sensor", "device_class": "battery"}, of["sensor.battery"])
    assert adapters.fits({"unit": "dBm", "entity_category": "diagnostic", "platform": "vacbot"}, of["sensor.rssi"])
    assert not adapters.fits({"domain": "sensor", "device_class": "battery"}, of["sensor.rssi"]), "all that is given must hold"
    assert not adapters.fits({}, of["vacuum.vacuum"]) and not adapters.fits({"domain": "vacuum", "platform": "roborock"}, of["vacuum.vacuum"])
    assert set(of["vacuum.vacuum"]) == set(SCHEMA["$defs"]["match"]["properties"]), "what can be matched by is what the format names"


async def test_an_adapter_is_used_only_while_it_proves(hass, console, caplog):
    entry = await vacbot(hass, state=ConfigEntryState.NOT_LOADED)
    assert console.adapters.add(ADAPTER, "vacbot") is None
    assert console.adapters.state["vacbot"] == adapters.WAITING and console.adapters.of("vacbot") is None
    entry.mock_state(hass, ConfigEntryState.LOADED)
    assert console.adapters.prove("vacbot") == adapters.OK and console.adapters.of("vacbot") == ADAPTER
    assert console.adapters.role("vacuum.quokka_vacuum") == "main" and adapters.role(hass, "sensor.quokka_rssi") == "hide"
    # The integration changed under it (an update renamed its action): the adapter is off, and it's the generic handling again.
    hass.services.async_remove("vacbot", "locate")
    assert console.adapters.prove("vacbot") == adapters.FAILED and console.adapters.of("vacbot") is None
    assert console.adapters.of("vacbot", setting_up=True) is None, "not for a setup either"
    assert adapters.role(hass, "vacuum.quokka_vacuum") is None and adapters.shown(hass, "sensor.quokka_rssi")
    said = lambda: "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("custom_components.console"))  # noqa: E731
    assert said().count("doesn't fit what is here") == 1 and not any(word in said() for word in OF_THE_HOUSE)
    console.adapters.prove("vacbot")
    assert said().count("doesn't fit what is here") == 1, "said once"
    # And back, when what it needs is there again.
    async_mock_service(hass, "vacbot", "locate")
    assert console.adapters.prove("vacbot") == adapters.OK
    # An entity it needs that isn't there, among others that are: that is a wrong fit too.
    er.async_get(hass).async_remove("vacuum.quokka_vacuum")
    await hass.async_block_till_done()
    assert console.adapters.prove("vacbot") == adapters.FAILED


async def test_an_integration_that_has_brought_nothing_yet_is_waited_for(hass, console):
    await vacbot(hass, things=False)
    async_mock_service(hass, "vacbot", "locate")
    assert console.adapters.add(ADAPTER, "vacbot") is None
    assert console.adapters.state["vacbot"] == adapters.WAITING, "its things may still be arriving: not a wrong fit"


async def test_it_is_proved_when_its_integration_is_set_up_loaded_again_and_after_an_update(hass, console):
    async def setup_entry(hass, entry):
        er.async_get(hass).async_get_or_create("vacuum", "vacbot", "one", config_entry=entry)
        hass.services.async_register("vacbot", "locate", lambda call: None)
        return True

    async def unload_entry(hass, entry):
        hass.services.async_remove("vacbot", "locate")
        return True

    mock_integration(hass, MockModule("vacbot", async_setup_entry=setup_entry, async_unload_entry=unload_entry))
    mock_platform(hass, "vacbot.config_flow", None)
    entry = MockConfigEntry(domain="vacbot")
    entry.add_to_hass(hass)
    assert console.adapters.add(ADAPTER, "vacbot") is None and console.adapters.state["vacbot"] == adapters.WAITING
    with mock_config_flow("vacbot", config_entries.ConfigFlow):
        assert await hass.config_entries.async_setup(entry.entry_id)  # somebody sets it up
    await hass.async_block_till_done()
    assert console.adapters.state["vacbot"] == adapters.WAITING, "it gets a moment to bring its things in"
    await settled(hass)
    assert console.adapters.state["vacbot"] == adapters.OK

    async def without(hass, entry):  # an update: its action has another name now
        return True

    mock_integration(hass, MockModule("vacbot", async_setup_entry=without, async_unload_entry=unload_entry))
    with mock_config_flow("vacbot", config_entries.ConfigFlow):
        assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await settled(hass)
    assert console.adapters.state["vacbot"] == adapters.FAILED
    hass.services.async_register("vacbot", "locate", lambda call: None)
    # Console's own updater ran (updates.py) and nothing needed a restart: everything is proved again.
    from custom_components.console import updates

    await updates.update_all(hass, console, "a test", restart=False)
    await settled(hass)
    assert console.adapters.state["vacbot"] == adapters.OK


async def test_everything_is_proved_at_start(hass, hass_storage):
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.core import CoreState
    from homeassistant.setup import async_setup_component

    from custom_components.console.const import DOMAIN

    hass_storage["console_adapters"] = {"version": 1, "key": "console_adapters", "data": {"fetched": {"vacbot": ADAPTER}}}
    hass.set_state(CoreState.starting)
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Console", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    kept = hass.data[DOMAIN].adapters
    assert kept.state["vacbot"] == adapters.WAITING, "Console came up before the vacuum's integration did"
    await vacbot(hass)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert kept.state["vacbot"] == adapters.OK


# --- Console's site ---------------------------------------------------------------------------------------------


def calls(aioclient_mock, method: str, end: str) -> list:
    return [(body, headers) for how, url, body, headers in aioclient_mock.mock_calls if how.lower() == method and url.path.endswith(end)]


async def test_one_that_is_missing_is_fetched_when_its_integration_is_set_up(hass, console, aioclient_mock):
    handed(console)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", json=ADAPTER)
    aioclient_mock.post(f"{SITE}/_console/adapters/vacbot/proof", json={"ok": True})
    await vacbot(hass)
    console.adapters.prove_soon("vacbot")  # what a set-up integration causes (the test above)
    await settled(hass)
    assert console.adapters.fetched == {"vacbot": ADAPTER} and console.adapters.state["vacbot"] == adapters.OK
    (_, url, _, headers), = [call for call in aioclient_mock.mock_calls if call[0].lower() == "get"]
    assert dict(url.query) == {"version": HA_VERSION, "format": "1"} and headers["Authorization"] == "Bearer ad1.x.y"
    assert calls(aioclient_mock, "post", "/vacbot/proof") == [({"rev": 3, "ok": True}, {"Authorization": "Bearer ad1.x.y"})], "the site hears that it fits"
    assert not calls(aioclient_mock, "post", "/jobs")
    # Proved again later, the site isn't told what it knows, nor asked for what the box has.
    aioclient_mock.mock_calls.clear()
    console.adapters.prove_all()
    await console.adapters.look()
    await hass.async_block_till_done()
    assert aioclient_mock.mock_calls == []


async def test_where_the_site_has_none_one_is_asked_for_once_per_version(hass, console, aioclient_mock, monkeypatch):
    handed(console)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", status=404, json={"error": "none"})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "j1"})
    await vacbot(hass)
    await console.adapters.look()
    (body, headers), = calls(aioclient_mock, "post", "/jobs")
    assert headers["Authorization"] == "Bearer ad1.x.y"
    assert {k: v for k, v in body.items() if k != "packet"} == {"integration": "vacbot", "version": HA_VERSION, "home_assistant": HA_VERSION, "source": "https://github.com/home-assistant/core", "why": "new"}
    assert set(body["packet"]) == {"setup_fields", "entities", "services", "errors"}
    # Asked again and again (a restart, the next handover, hours later): the site is asked whether it has one by now, never to write it twice.
    for _ in range(3):
        console.adapters._looked.clear()  # noqa: SLF001
        await console.adapters.look()
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1 and len(calls(aioclient_mock, "get", "/vacbot")) == 4
    await console.adapters.look()
    assert len(calls(aioclient_mock, "get", "/vacbot")) == 4, "and not asked at all for a while after it said no"
    # A new version of the integration is a new question.
    monkeypatch.setattr(adapters, "HA_VERSION", "2027.1.0")
    console.adapters._looked.clear()  # noqa: SLF001
    await console.adapters.look()
    assert [body["version"] for body, _ in calls(aioclient_mock, "post", "/jobs")] == [HA_VERSION, "2027.1.0"]


async def test_one_that_stops_fitting_is_reported_and_a_new_one_asked_for(hass, console, aioclient_mock):
    handed(console)
    await vacbot(hass)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", json=ADAPTER)
    aioclient_mock.post(f"{SITE}/_console/adapters/vacbot/proof", json={})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "j2"})
    await console.adapters.look()
    await hass.async_block_till_done()
    assert console.adapters.state["vacbot"] == adapters.OK
    hass.services.async_remove("vacbot", "locate")
    console.adapters.prove_all()
    await hass.async_block_till_done()
    assert console.adapters.state["vacbot"] == adapters.FAILED and adapters.role(hass, "sensor.quokka_rssi") is None
    assert [body for body, _ in calls(aioclient_mock, "post", "/vacbot/proof")] == [{"rev": 3, "ok": True}, {"rev": 3, "ok": False}]
    (body, _), = calls(aioclient_mock, "post", "/jobs")
    assert body["why"] == "proof_failed" and body["integration"] == "vacbot"
    for _ in range(3):
        console.adapters.prove_all()
        await hass.async_block_till_done()
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1 and len(calls(aioclient_mock, "post", "/vacbot/proof")) == 2
    # The site has a newer one: it replaces the one that failed, and is proved like any other.
    aioclient_mock.clear_requests()
    async_mock_service(hass, "vacbot", "find")
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", json=adapter(rev=4, proof=[{"has_service": "vacbot.find"}]))
    aioclient_mock.post(f"{SITE}/_console/adapters/vacbot/proof", json={})
    console.adapters._looked.clear()  # noqa: SLF001
    await console.adapters.look()
    await hass.async_block_till_done()
    assert console.adapters.state["vacbot"] == adapters.OK and console.adapters.of("vacbot")["rev"] == 4
    assert [body for body, _ in calls(aioclient_mock, "post", "/vacbot/proof")] == [{"rev": 4, "ok": True}]


async def test_what_the_site_sends_is_checked_like_anything_from_outside(hass, console, aioclient_mock, caplog):
    handed(console)
    await vacbot(hass)
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "j3"})
    for sent in (
        {"json": adapter(tier="vetted")}, {"json": adapter(integration="roborock")}, {"json": adapter(rev=0)}, {"text": "<html>"},
        {"json": adapter(actions=[{"id": "a", "say": "b", "service": "lock.unlock", "data": {"entity_id": "all"}}])},
        {"content": json.dumps(adapter(junk="x" * adapters.MAX_BYTES)).encode()},
    ):
        aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", **sent)
        console.adapters._looked.clear()  # noqa: SLF001
        await console.adapters.look()
        assert console.adapters.fetched == {} and "vacbot" not in console.adapters.state, sent
        aioclient_mock._mocks.pop()  # noqa: SLF001
    assert "was declined" in caplog.text


async def test_nothing_is_asked_with_cloud_access_off_or_no_token(hass, console, aioclient_mock):
    await vacbot(hass)
    await console.adapters.look()  # never linked: no token
    handed(console)
    for off in ("cloud", "ai"):
        console.data["switches"][off] = False
        await console.adapters.look()
        console.adapters.handed_over()
        await hass.async_block_till_done()
        console.data["switches"][off] = True
    features.set_on(console, features.SETUP, False)  # "Setting things up for you" off: nothing of a setup is sent anywhere
    await console.adapters.look()
    features.set_on(console, features.SETUP, True)
    console.data["adapters"]["expires_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    await console.adapters.look()
    console.data["unlinked"] = True
    await console.adapters.look()
    assert aioclient_mock.mock_calls == [], "any request would have failed this test: none is registered"
    assert console.adapters.state.get("vacbot") is None, "and the house is as it was: generic handling"


async def test_only_integrations_anyone_can_have_are_asked_about(hass, console, aioclient_mock):
    """Home Assistant's own, and the Marketplace's own list. Something a household wrote for itself is theirs:
    not even its name goes to the site."""
    from types import SimpleNamespace

    from custom_components.console import extras

    handed(console)
    aioclient_mock.get(f"{SITE}/_console/adapters/wyzeapi", status=404)
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "j4"})
    for domain in ("wyzeapi", "our_shed", "private_fork"):
        mock_integration(hass, MockModule(domain, partial_manifest={"version": "0.9.2"}), built_in=False)
        entry = MockConfigEntry(domain=domain, state=ConfigEntryState.LOADED)
        entry.add_to_hass(hass)
        er.async_get(hass).async_get_or_create("sensor", domain, "one", config_entry=entry)
    rows = [SimpleNamespace(data=SimpleNamespace(id="1", domain="wyzeapi", full_name="maker/ha-wyzeapi")),
            SimpleNamespace(data=SimpleNamespace(id="2", domain="private_fork", full_name="asha/private-fork"))]  # fmt: skip
    store = SimpleNamespace(repositories=SimpleNamespace(list_all=rows, is_default=lambda rid: rid == "1"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(extras, "_store", lambda hass: store)
        await console.adapters.look()
    (body, _), = calls(aioclient_mock, "post", "/jobs")
    assert (body["integration"], body["source"], body["version"]) == ("wyzeapi", "https://github.com/maker/ha-wyzeapi", "0.9.2")
    assert "our_shed" not in str(aioclient_mock.mock_calls) and "private" not in str(aioclient_mock.mock_calls)
    # Console, Sunrise and the Marketplace itself are never asked about; nor something with nothing of its own in the house.
    assert not {"console", "sunrise", "hacs"} & set(console.adapters._candidates())  # noqa: SLF001


async def test_the_handover_brings_the_token_and_a_look(hass, console, aioclient_mock):
    await vacbot(hass)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", json=ADAPTER)
    aioclient_mock.post(f"{SITE}/_console/adapters/vacbot/proof", json={})
    handed(console)
    await hass.async_block_till_done()
    assert console.adapters.state["vacbot"] == adapters.OK
    console.apply_relay_config({"plan": {"tier": "free"}})  # a handover without one: there is no way to the adapters any more
    assert console.data["adapters"] is None


# --- the packet -------------------------------------------------------------------------------------------------


async def test_nothing_of_the_house_is_in_the_packet(hass, console, monkeypatch):
    """A pretend house with a name, a room, entity ids, an address, a serial and an account on everything the
    packet is made from. None of it is in the packet, and what is in it is only kinds."""
    await vacbot(hass)
    entities = er.async_get(hass)
    entities.async_update_entity("sensor.quokka_battery", name="Asha's Quokka battery", new_entity_id="sensor.ashas_quokka_battery")
    entities.async_get_or_create("sensor", "vacbot", "odd-1", translation_key="Quokka Room 192.168.7.23", unit_of_measurement="SN-4471-ZX at 192.168.7.23")
    entities.async_get_or_create("sensor", "vacbot", "odd-2", unit_of_measurement="192.168.7.23")
    console.adapters.saw("vacbot", [{"name": "host", "required": True, "default": "192.168.7.23"}, {"name": "username", "required": True},
                                    {"name": "Asha's own field!", "required": False}, {"name": "port", "type": "integer", "default": 8080}],
                         lambda row: "number" if row.get("type") == "integer" else "text")  # fmt: skip

    async def words(hass, language, category, integrations=None, config_flow=None):
        return {
            "component.vacbot.config.step.user.data.host": "Host",
            "component.vacbot.config.step.cloud.data.region": "Region",
            "component.vacbot.config.error.cannot_connect": "Failed to connect to {host}",
            "component.vacbot.config.abort.already_configured": "Device is already configured",
            "component.vacbot.config.error.odd": "Could not reach 192.168.7.23, the Quokka",
            "component.vacbot.config.error.long": "x" * 500,
            "component.vacbot.exceptions.no_map.message": "The robot has no map of {room} yet.",
            "component.vacbot.config.step.user.description": "Sign in as asha@example.com",
            "component.vacbot.config.error.serial": "Robot ab12cd34ef56gh didn't answer",
            "component.vacbot.config.error.phone": "Call 5551234567 for help",
            "component.vacbot.config.error.named": "Could not find quokka.local",
            "component.vacbot.config.error.thing": "sensor.quokka_battery is not a vacuum",
            "component.other.config.error.nope": "Not this integration's",
        } if category in ("config", "exceptions") else {}  # fmt: skip

    monkeypatch.setattr(adapters, "async_get_translations", words)
    async_mock_service(hass, "vacbot", "pair1234567890ab")  # the site drops a service shaped like a serial: it isn't sent
    packet = await console.adapters.packet("vacbot")
    sent = json.dumps(packet)
    assert not [word for word in (*OF_THE_HOUSE, "ab12cd34ef56gh", "5551234567", ".local", "1234567890ab") if word in sent], "nothing of this house"
    assert not any(entry.entity_id in sent or entry.unique_id in sent or entry.id in sent for entry in entities.entities.values())
    assert packet["setup_fields"] == [
        {"name": "host", "type": "text", "required": True}, {"name": "username", "type": "text", "required": True},
        {"name": "port", "type": "number", "required": False}, {"name": "region", "type": "unknown", "required": False},
    ]  # fmt: skip
    assert {"domain": "sensor", "device_class": "battery", "translation_key": None, "entity_category": None, "unit": "%"} in packet["entities"]
    assert {"domain": "sensor", "device_class": None, "translation_key": "rssi", "entity_category": "diagnostic", "unit": "dBm"} in packet["entities"]
    assert len(packet["entities"]) == 6 and all(set(row) == {"domain", "device_class", "translation_key", "entity_category", "unit"} for row in packet["entities"])
    assert packet["services"] == ["vacbot.locate"]
    assert packet["errors"] == sorted(["Failed to connect to {host}", "Device is already configured", "The robot has no map of {room} yet.", "x" * 200])
    assert set(packet) == {"setup_fields", "entities", "services", "errors"}


async def test_a_packet_is_never_larger_than_one_may_be(hass, console, monkeypatch):
    await vacbot(hass)
    entities = er.async_get(hass)
    for n in range(400):
        entities.async_get_or_create("sensor", "vacbot", f"many-{n}", translation_key=f"reading_number_{n}_of_a_great_many_kinds", unit_of_measurement="kWh")

    async def words(hass, language, category, integrations=None, config_flow=None):
        return {f"component.vacbot.config.error.e{n}": f"Error number {n}: " + "it went wrong " * 20 for n in range(500)}

    monkeypatch.setattr(adapters, "async_get_translations", words)
    packet = await console.adapters.packet("vacbot")
    assert len(json.dumps(packet, separators=(",", ":")).encode()) <= adapters.MAX_BYTES
    assert packet["setup_fields"] == [] and packet["services"] and packet["entities"] and all(len(text) <= 200 for text in packet["errors"])
    # No more of anything than the site takes: one item too many and it refuses the whole ask.
    assert len(packet["errors"]) == 20 and len(packet["entities"]) <= 400 and len(packet["services"]) <= 300


async def test_a_packet_is_what_the_site_takes(hass, console, monkeypatch):
    """The site reads a packet strictly (protocol/adapters.md of home-services): the lengths and kinds it names."""
    await vacbot(hass)
    entities = er.async_get(hass)
    entities.async_get_or_create("sensor", "vacbot", "long", unit_of_measurement="a unit far longer than twenty")
    console.adapters.saw("vacbot", [{"name": "host", "required": 1}, {"name": "mode"}], lambda row: "select " * 12)
    packet = await console.adapters.packet("vacbot")
    for field in packet["setup_fields"]:
        assert 1 <= len(field["name"]) <= 64 and len(field["type"]) <= 40 and field["required"] in (True, False) and set(field) == {"name", "type", "required"}
    assert [field["required"] for field in packet["setup_fields"]] == [True, False]
    for row in packet["entities"]:
        most = {"domain": 40, "device_class": 40, "translation_key": 64, "entity_category": 20, "unit": 20}
        assert all(row[key] is None or (isinstance(row[key], str) and len(row[key]) <= most[key]) for key in most) and row["domain"]
    assert "a unit far longer than twenty" not in json.dumps(packet)
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", name) and len(name) <= 100 for name in packet["services"])


async def test_the_site_is_asked_again_sparingly_and_not_for_ever(hass, console, aioclient_mock, monkeypatch):
    """The site never says when an adapter is written. The box asks: 3 minutes after, 15 minutes after that, an hour,
    six hours, then once a day five times. Nine asks for one job, and then only when it looks at the integration anyway."""
    from types import SimpleNamespace

    clock = [1000.0]
    monkeypatch.setattr(adapters, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    assert adapters.AGAIN_S == (180, 900, 3600, 21600, 86400, 86400, 86400, 86400, 86400)

    async def later(seconds: float) -> None:
        clock[0] += seconds
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=clock[0]))
        await hass.async_block_till_done()

    handed(console)
    await vacbot(hass)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", status=404, json={"ok": False, "reason": "none"})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "job_1"})
    await console.adapters.look()
    asked = lambda: len(calls(aioclient_mock, "get", "/vacbot"))  # noqa: E731
    assert asked() == 1
    await later(170)
    assert asked() == 1, "not before its time"
    for n, wait in enumerate(adapters.AGAIN_S):
        await later(wait + 2 if n else 12)
        assert asked() == 2 + n, (n, wait)
    await later(30 * 86400)
    assert asked() == 10 and len(calls(aioclient_mock, "post", "/jobs")) == 1, "nine times, and no more: and never asked to write it twice"
    assert console.adapters.asked["vacbot"]["again"] == 9 and console.adapters._again_timer is None  # noqa: SLF001
    # It is there when Console next looks at the integration anyway (here: a handover, later than six hours after).
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", json=ADAPTER)
    aioclient_mock.post(f"{SITE}/_console/adapters/vacbot/proof", json={"ok": True})
    console.adapters.handed_over()
    await hass.async_block_till_done()
    assert console.adapters.state["vacbot"] == adapters.OK


async def test_asking_again_stops_when_the_adapter_is_there_and_goes_on_after_a_restart(hass, console, aioclient_mock, monkeypatch, hass_storage):
    from types import SimpleNamespace

    clock = [1000.0]
    monkeypatch.setattr(adapters, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    async def later(seconds: float) -> None:
        clock[0] += seconds
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=clock[0]))
        await hass.async_block_till_done()

    handed(console)
    await vacbot(hass)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", status=404, json={"ok": False, "reason": "none"})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "job_1"})
    await console.adapters.look()
    await later(190)
    await later(910)
    assert console.adapters.asked["vacbot"] == {"version": HA_VERSION, "why": "new", "again": 2}
    # A restart: what it was waiting for is still waited for, from where it had got to (the third wait is an hour).
    await flush_store(console.adapters._store)  # noqa: SLF001
    again = adapters.Adapters(hass, console)
    await again.async_load()
    stop = again.start()
    assert again.asked["vacbot"]["again"] == 2 and round(again._again["vacbot"] - clock[0]) == 3600  # noqa: SLF001
    stop()
    # It arrives: the box hears on its next ask, and asks no more.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", json=ADAPTER)
    aioclient_mock.post(f"{SITE}/_console/adapters/vacbot/proof", json={"ok": True})
    await later(3610)
    assert console.adapters.state["vacbot"] == adapters.OK and len(calls(aioclient_mock, "get", "/vacbot")) == 1
    await later(40 * 86400)
    assert len(calls(aioclient_mock, "get", "/vacbot")) == 1 and console.adapters._again == {}  # noqa: SLF001


@pytest.mark.parametrize(("status", "reason"), [(409, "enough"), (400, "schema"), (413, "too_big")])
async def test_an_ask_the_site_will_never_take_is_not_made_again(hass, console, aioclient_mock, status, reason):
    handed(console)
    await vacbot(hass)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", status=404, json={"ok": False, "reason": "none"})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=status, json={"ok": False, "reason": reason})
    for _ in range(3):
        console.adapters._looked.clear()  # noqa: SLF001
        await console.adapters.look("vacbot", tell=True)
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1
    assert console.adapters.asked["vacbot"] == {"version": HA_VERSION, "why": "new", "again": len(adapters.AGAIN_S)}, "and nobody is told one is coming"
    assert console.adapters._again == {} and console.adapters._again_timer is None  # noqa: SLF001


async def test_too_many_asks_and_the_box_holds_off_for_an_hour(hass, console, aioclient_mock, monkeypatch):
    from types import SimpleNamespace

    clock = [1000.0]
    monkeypatch.setattr(adapters, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    handed(console)
    await vacbot(hass)
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", status=404, json={"ok": False, "reason": "none"})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=429, json={"ok": False, "reason": "too_many"})
    await console.adapters.look()
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1 and "vacbot" not in console.adapters.asked
    clock[0] += 1800
    await console.adapters.look("vacbot", tell=True)
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1, "nothing is asked to be written while it holds off"
    assert len(calls(aioclient_mock, "get", "/vacbot")) == 2, "though it still asks whether one is there"
    clock[0] += 1801
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", status=404, json={"ok": False, "reason": "none"})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "job_2"})
    await console.adapters.look("vacbot", tell=True)
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1 and console.adapters.asked["vacbot"]["tell"] is True


async def test_a_house_with_many_integrations_asks_about_ten_at_a_time(hass, console, aioclient_mock):
    """The site takes 20 asks to write one from a house in an hour. A look asks about 10 integrations at most."""
    handed(console)
    names = [f"maker{n}" for n in range(14)]
    for name in names:
        mock_integration(hass, MockModule(name))
        entry = MockConfigEntry(domain=name, state=ConfigEntryState.LOADED)
        entry.add_to_hass(hass)
        er.async_get(hass).async_get_or_create("sensor", name, "one", config_entry=entry)
        aioclient_mock.get(f"{SITE}/_console/adapters/{name}", status=404, json={"ok": False, "reason": "none"})
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "job_3"})
    await console.adapters.look()
    assert adapters.PER_RUN == 10 and len(calls(aioclient_mock, "post", "/jobs")) == 10
    await console.adapters.look()
    assert len(calls(aioclient_mock, "post", "/jobs")) == 14, "the rest at the next look"


# --- a setup (installer.py) ---------------------------------------------------------------------------------------

from . import test_installer  # noqa: E402
from .test_installer import Pretend, answer, run  # noqa: E402

pretend = test_installer.pretend  # the fixture: `hue`, with a setup made of the pages a test names

KEY = "sk-live-0f9e8d7c6b5a"
HUE = {
    "format": 1, "integration": "hue", "tier": "adapted", "rev": 1, "proof": [{"has_service": "homeassistant.turn_on"}],
    "setup": {"asks": [
        {"field": "plan", "how": "default", "default": "home"},
        {"field": "country", "how": "default", "default": "XX"},
        {"field": "sync", "how": "default", "default": "hourly", "secret": True},
        {"field": "nickname", "how": "ask", "say": "What you call the bridge in its own app"},
        {"field": "bridge", "how": "find", "say": "Console looks for the bridge on your network first"},
        {"field": "api_id", "how": "vault"},
        {"field": "flavour", "how": "ask", "secret": True},
    ], "needs_key": {"site": "developers.hue.example", "say": "Hue wants a key of this house's own, from its developer site."}},
}  # fmt: skip


def fitted(*names: str, **more):
    """A setup with one page, of the fields named."""
    import probatio as vol

    every = {"plan": vol.Required("plan"), "country": vol.Required("country"), "sync": vol.Required("sync"), "nickname": vol.Required("nickname"),
             "bridge": vol.Required("bridge"), "api_id": vol.Required("api_id"), "flavour": vol.Required("flavour"), "zone": vol.Required("zone")}  # fmt: skip

    class Fitted(Pretend):
        ORDER = ("fit",)

        async def async_step_fit(self, user_input=None):
            if user_input is not None:
                type(self).told |= user_input
                return await self._next("fit")
            return self.async_show_form(step_id="fit", data_schema=vol.Schema({every[name]: str for name in names}))

    return mock_config_flow("hue", Fitted), Fitted


async def test_a_setup_takes_what_the_adapter_gives_after_the_rules(hass, console, model, pretend):
    link(console)
    pretend()
    hass.config.country = "SE"
    assert console.adapters.add(HUE, "hue") is None and console.adapters.state["hue"] == adapters.WAITING
    mocked, flow = fitted("plan", "country")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "done" and flow.told == {"plan": "home", "country": "SE"}, "its default where the rules had nothing; the rules where they had"
    assert model.calls == [], "and no model was asked"
    # Without the adapter the same page is a question for a model, or for the person.
    console.adapters.remove("hue")
    await hass.config_entries.async_remove(setup.entry_id)
    features.set_on(console, features.SETUP, False)
    mocked, flow = fitted("plan", "country")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "yours" and [f["name"] for f in setup.ask["fields"]] == ["plan"]


async def test_what_the_adapter_calls_the_persons_is_asked_in_its_words_and_never_put_to_a_model(hass, console, model, pretend):
    link(console)
    pretend()
    assert console.adapters.add(HUE, "hue") is None
    mocked, flow = fitted("nickname", "flavour", "sync", "plan")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours" and model.calls == [], "nickname, flavour and sync would each have gone to a model"
        rows = {f["name"]: f for f in setup.ask["fields"]}
        assert set(rows) == {"nickname", "flavour", "sync"} and rows["nickname"]["help"] == "What you call the bridge in its own app"
        assert rows["flavour"]["kind"] == "password" and rows["sync"]["kind"] == "password", "what the adapter calls secret is typed as dots"
        assert "value" not in rows["sync"], "and a default for something secret is never filled in or shown"
        await answer(hass, console, setup, {"nickname": "Den bridge", "flavour": "plain", "sync": "daily"})
    assert setup.status == "done" and flow.told == {"nickname": "Den bridge", "flavour": "plain", "sync": "daily", "plan": "home"}
    assert model.calls == []


async def test_a_field_console_looks_for_gets_the_look_again_page(hass, console, model, pretend):
    pretend()
    mocked, _ = fitted("bridge")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours" and not setup.ask["again"], "without an adapter it's a field like any other"
        console.installer.cancel(setup.id)
        assert console.adapters.add(HUE, "hue") is None
        setup = await run(hass, console)
    assert setup.status == "yours" and setup.ask["again"] and setup.ask["title"] == "Where is Philips Hue?"
    assert setup.ask["fields"][0]["help"] == "Console looks for the bridge on your network first"


async def test_a_key_comes_from_the_vault_when_it_has_one_and_from_the_person_when_not(hass, console, model, pretend, monkeypatch, caplog, hass_storage):
    import logging

    caplog.set_level(logging.DEBUG)
    link(console)
    pretend()
    assert console.adapters.add(HUE, "hue") is None
    mocked, flow = fitted("api_id", "plan")
    with mocked:
        setup = await run(hass, console)  # no vault is connected: the two functions below answer None
        assert setup.status == "yours" and [(f["name"], f["kind"], "value" in f) for f in setup.ask["fields"]] == [("api_id", "password", False)]
        assert "Hue wants a key of this house's own" in setup.ask["text"] and setup.ask["links"] == [], "said, not opened: this adapter isn't one Console ships"
        console.installer.cancel(setup.id)
    asked = []

    async def reference(hass, integration, field, site=None):
        asked.append((integration, field, site))
        return "vault:k1"

    async def value(hass, ref):
        return KEY if ref == "vault:k1" else None

    monkeypatch.setattr(adapters, "vault_reference", reference)
    monkeypatch.setattr(adapters, "vault_value", value)
    # An adapter that came from the site is never followed to the house's keys: the vault isn't even asked.
    mocked, flow = fitted("api_id", "plan")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours" and asked == [] and flow.told == {} and [f["name"] for f in setup.ask["fields"]] == ["api_id"]
        console.installer.cancel(setup.id)
    # One that Console ships is.
    console.adapters.vetted["hue"] = HUE | {"tier": "vetted"}
    console.adapters.prove("hue")
    mocked, flow = fitted("api_id", "plan")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "done" and flow.told == {"api_id": KEY, "plan": "home"} and asked == [("hue", "api_id", "developers.hue.example")]
    await console.async_save_now()
    await flush_store(console.adapters._store)  # noqa: SLF001
    seen = json.dumps([setup.view(), model.calls, {k: v for k, v in hass_storage.items() if k.startswith("console")}]) + caplog.text
    assert KEY not in seen, "the key went into Home Assistant's own setup page and nowhere else"
    # A page with something of the person's on it too: they get the page, and the key isn't on it.
    await hass.config_entries.async_remove(setup.entry_id)
    mocked, flow = fitted("api_id", "nickname")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours" and KEY not in json.dumps(setup.view()) and [f["name"] for f in setup.ask["fields"]] == ["nickname"]
        await answer(hass, console, setup, {"nickname": "Den bridge"})
    assert setup.status == "done" and flow.told == {"api_id": KEY, "nickname": "Den bridge"}, "what the vault gave went in with what they typed"


async def test_where_a_key_comes_from_is_the_adapters_to_say_and_only_a_shipped_ones_to_link(hass, console, pretend, monkeypatch):
    pretend()

    async def needs(hass, domain):
        return True

    monkeypatch.setattr(connect, "needs_key", needs)
    setup = await run(hass, console)
    assert "isn't one tap yet" in setup.result["why"] and setup.result["link"] == "https://www.home-assistant.io/integrations/hue/"
    assert console.adapters.add(HUE, "hue") is None
    setup = await run(hass, console)
    assert setup.status == "stopped" and setup.result["why"] == "Hue wants a key of this house's own, from its developer site."
    assert setup.result["link"] == "https://www.home-assistant.io/integrations/hue/", "a site named by an adapter from elsewhere is said, not opened"
    said = await connect.start(hass, "hue", "someone")
    assert said["needs_key"] and said["why"].startswith("Hue wants a key") and said["link"].startswith("https://www.home-assistant.io/")
    console.adapters.remove("hue")
    console.adapters.vetted["hue"] = HUE | {"tier": "vetted"}
    console.adapters.prove("hue")
    setup = await run(hass, console)
    assert setup.result["why"].startswith("Hue wants a key") and setup.result["link"] == "https://developers.hue.example"


async def test_an_adapter_that_failed_its_proof_says_nothing_about_a_setup(hass, console, model, pretend):
    pretend()
    MockConfigEntry(domain="hue", state=ConfigEntryState.LOADED).add_to_hass(hass)  # hue is here, and isn't what the adapter was written for
    assert console.adapters.add(HUE | {"proof": [{"has_service": "hue.activate_scene"}]}, "hue") is None
    assert console.adapters.state["hue"] == adapters.FAILED
    mocked, flow = fitted("plan")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "yours" and [f["name"] for f in setup.ask["fields"]] == ["plan"]


# --- the shape: what Console shows of a device ---------------------------------------------------------------------

SHAPE_JS = Path(adapters.__file__).parent / "www" / "console-shape.js"


def expose(hass, *entity_ids: str) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    for entity_id in entity_ids:
        async_expose_entity(hass, "conversation", entity_id, True)


def listed(hass, console) -> dict:
    """Everywhere Console lists a device's controls: for the agent, on the House cards, among the suggestions, on the Devices card."""
    from custom_components.console import conversation, dashboard

    return {"the agent": conversation.devices_block(hass), "the House cards": dashboard.build(hass), "suggestions": console.suggestions._things(),  # noqa: SLF001
            "the Devices card": console.adapters.roles()}  # fmt: skip


def records(hass) -> dict:
    """Home Assistant's own records of the house: every entity, device and state."""
    return {"entities": {e.id: e for e in er.async_get(hass).entities.values()}, "devices": {d.id: d for d in dr.async_get(hass).devices},
            "states": {s.entity_id: (s.state, dict(s.attributes), s.last_updated) for s in hass.states.async_all()}}  # fmt: skip


async def test_the_shape_is_what_console_shows_and_taking_it_away_puts_back_exactly_what_was_there(hass, console, hass_ws_client):
    entry = await vacbot(hass)
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    light = er.async_get(hass).async_get_or_create("light", "other", "z1", suggested_object_id="zebra_lamp", device_id=device.id)
    hass.states.async_set(light.entity_id, "on", {"friendly_name": "Zebra lamp"})
    expose(hass, "vacuum.quokka_vacuum", "switch.quokka_child_lock", light.entity_id)
    await hass.async_block_till_done()
    before, kept = listed(hass, console), records(hass)
    rows = before["the agent"].splitlines()
    assert [row.split(" | ")[1] for row in rows if " | " in row and "Wombat" in row] == ["Quokka child_lock", "Quokka vacuum", "Zebra lamp"]
    assert "switch.quokka_child_lock" in json.dumps(before["the House cards"]) and "switch.quokka_child_lock" in json.dumps(before["suggestions"])

    # What the adapter calls noise isn't shown by Console anywhere.
    assert console.adapters.add(ADAPTER, "vacbot") is None and console.adapters.state["vacbot"] == adapters.OK
    await hass.async_block_till_done()
    now = listed(hass, console)
    for where in ("the agent", "the House cards", "suggestions"):
        assert "switch.quokka_child_lock" not in json.dumps(now[where]), where
        assert "light.zebra_lamp" in json.dumps(now[where]), "something of another integration is as it was"
    assert "vacuum.quokka_vacuum" in now["the agent"]
    assert now["the Devices card"] == {"vacuum.quokka_vacuum": "main", "sensor.quokka_battery": "more", "button.quokka_find_me": "more",
                                       "sensor.quokka_rssi": "hide", "switch.quokka_child_lock": "hide"}  # fmt: skip
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "console/adapters/shape"})
    assert (await client.receive_json())["result"] == {"roles": now["the Devices card"]}

    # Main controls first, "more" after: for the agent, after everything else it may switch.
    shape = {"main": [{"domain": "vacuum"}], "more": [{"domain": "switch", "translation_key": "child_lock"}]}
    assert console.adapters.add(adapter(rev=4, shape=shape), "vacbot") is None
    rows = listed(hass, console)["the agent"].splitlines()
    assert [row.split(" | ")[1] for row in rows if " | " in row and "Wombat" in row] == ["Quokka vacuum", "Zebra lamp", "Quokka child_lock"]
    from custom_components.console import dashboard

    assert dashboard._sorted(hass, ["switch.quokka_child_lock", light.entity_id, "light.kitchen"]) == ["light.kitchen", light.entity_id, "switch.quokka_child_lock"]  # noqa: SLF001

    # Through all of it Home Assistant's own records were never touched, and without the adapter everything Console shows is as it was.
    assert records(hass) == kept
    console.adapters.remove("vacbot")
    await hass.async_block_till_done()
    assert "vacbot" not in console.adapters.state and listed(hass, console) == before and records(hass) == kept


async def test_an_adapter_that_stops_proving_stops_shaping(hass, console):
    await vacbot(hass)
    expose(hass, "switch.quokka_child_lock")
    before = listed(hass, console)
    assert console.adapters.add(ADAPTER, "vacbot") is None and listed(hass, console) != before
    hass.services.async_remove("vacbot", "locate")
    console.adapters.prove_all()
    assert listed(hass, console) == before


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs Node")
def test_the_devices_card_shows_main_controls_first_and_no_noise(tmp_path):
    """www/console-shape.js, which the Devices card (console-screens.js) asks, run with Node."""
    import subprocess

    run_js = """
const { mainOf, mainFor, shown, shape } = await import(process.argv[1]);
const first = ["light", "media_player", "switch", "sensor"];
const roles = { "sensor.b": "main", "light.a": "more", "switch.c": "hide", "sensor.d": "more" };
const asked = [];
const hass = { entities: {}, callWS: (message) => { asked.push(message.type); return Promise.resolve({ roles }); } };
let redrawn = 0;
const at_first = shape(hass, () => { redrawn += 1; });
await new Promise((done) => setTimeout(done, 10));
const later = shape(hass, () => { redrawn += 1; });
console.log(JSON.stringify({
  plain: mainOf(["sensor.b", "light.a", "switch.c"], {}, first),
  shaped: mainOf(["sensor.b", "light.a", "switch.c"], roles, first),
  only_more: mainOf(["sensor.d", "light.a", "switch.c"], roles, first),
  unshaped_before_more: mainOf(["sensor.x", "light.a"], roles, first),
  nothing: mainOf(["switch.c"], roles, first) === undefined,
  chosen: mainFor(["sensor.b", "light.a", "switch.c"], roles, first, "light.a"),
  chosen_noise: mainFor(["sensor.b", "light.a", "switch.c"], roles, first, "switch.c"),
  chosen_gone: mainFor(["sensor.b", "light.a"], roles, first, "light.gone"),
  none_chosen: mainFor(["sensor.b", "light.a"], {}, first, undefined),
  shown: [shown("switch.c", roles), shown("light.a", roles), shown("switch.c", {})],
  at_first, later, asked, redrawn,
}));
"""
    (tmp_path / "shape.js").write_text(SHAPE_JS.read_text())
    (tmp_path / "package.json").write_text('{"type": "module"}')
    done = subprocess.run(["node", "--input-type=module", "-e", run_js, str(tmp_path / "shape.js")], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "plain": "light.a", "shaped": "sensor.b", "only_more": "light.a", "unshaped_before_more": "sensor.x", "nothing": True,
        # What its person chose on the device's screen comes before what the adapter says; noise is never a main control.
        "chosen": "light.a", "chosen_noise": "sensor.b", "chosen_gone": "sensor.b", "none_chosen": "light.a",
        "shown": [False, True, True], "at_first": {}, "asked": ["console/adapters/shape"], "redrawn": 1,
        "later": {"sensor.b": "main", "light.a": "more", "switch.c": "hide", "sensor.d": "more"},
    }  # fmt: skip
    card = (SHAPE_JS.parent / "console-screens.js").read_text()
    assert 'import { mainFor, shape, shown } from "./console-shape.js"' in card and 'import "./console-sheet.js"' in card
    assert "!shown(entry.entity_id, roles)" in card and "mainFor(mine[device.id], roles, FIRST, (this._mains || {})[device.id])" in card
    assert 'sheet.open({ show: "device", device: id' in card, "and a device still opens Console's own screen"


# --- a vetted adapter: Lutron ---------------------------------------------------------------------------------------


def test_the_lutron_adapter_is_about_the_page_home_assistant_really_has():
    """The page it names is in Home Assistant's own setup of Lutron, which still wants the press after it's sent."""
    record = json.loads((SHIPPED / "lutron_caseta.json").read_text())
    folder = Path(homeassistant.components.__path__[0]) / "lutron_caseta"
    steps = json.loads((folder / "strings.json").read_text())["config"]["step"]
    (link,) = record["setup"]["hands"]
    assert link["when"] == "during" and "after submitting" in steps[link["step"]]["description"]
    assert {ask["field"] for ask in record["setup"]["asks"]} == set(steps["user"]["data"])
    kinds = {path.stem for path in folder.glob("*.py")}
    assert {match["domain"] for part in ("main", "more", "hide") for match in record["shape"][part]} <= kinds


# --- the other: Music Assistant -------------------------------------------------------------------------


async def music_house(hass) -> str:
    """A house where Music Assistant runs, with what Home Assistant's own integration brings for one speaker
    (homeassistant/components/music_assistant: its entities' kinds and translation keys, its actions)."""
    mock_integration(hass, MockModule("music_assistant"))
    entry = MockConfigEntry(domain="music_assistant", title="Music Assistant", state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("music_assistant", "player-1")}, name="Den speaker")
    entities = er.async_get(hass)
    config = {"entity_category": EntityCategory.CONFIG}
    for domain, key, more, state in (
        ("media_player", "media_player", {"original_device_class": "speaker"}, "playing"), ("button", "favorite_now_playing", {}, "unknown"),
        ("number", "bass", config, "2"), ("number", "treble", config, "0"), ("select", "equalizer_mode", config, "off"),
        ("switch", "party_mode", config, "off"), ("text", "network_name", config, "den"),
    ):
        made = entities.async_get_or_create(domain, "music_assistant", f"player-1-{key}", config_entry=entry, device_id=device.id,
                                            translation_key=key, suggested_object_id=f"den_speaker_{key}", **more)  # fmt: skip
        hass.states.async_set(made.entity_id, state, {"friendly_name": f"Den speaker {key}"})
    for service in ("search", "get_library", "play_media", "play_announcement", "transfer_queue", "get_queue"):
        async_mock_service(hass, "music_assistant", service)
    return device.id


async def test_the_music_assistant_adapter_proves_on_a_house_that_has_it(hass, console):
    assert console.adapters.state["music_assistant"] == adapters.WAITING
    device_id = await music_house(hass)
    expose(hass, "switch.den_speaker_party_mode")
    assert console.adapters.prove("music_assistant") == adapters.OK
    record = console.adapters.of("music_assistant")
    assert record["tier"] == "vetted" and console.adapters.for_device(device_id) is record
    assert console.adapters.roles() == {
        "media_player.den_speaker_media_player": "main", "button.den_speaker_favorite_now_playing": "more", "number.den_speaker_bass": "hide",
        "number.den_speaker_treble": "hide", "select.den_speaker_equalizer_mode": "hide", "switch.den_speaker_party_mode": "hide",
        "text.den_speaker_network_name": "hide",
    }  # fmt: skip
    from custom_components.console import conversation

    assert "party_mode" not in conversation.devices_block(hass), "a speaker's sound settings aren't things to switch; they're on its screen"
    # Its settings screen, with the settings this speaker really has.
    (screen,) = adapters.screens(hass, device_id)
    assert (screen["id"], screen["title"]) == ("sound", "Sound settings")
    assert [field["say"] for field in screen["fields"]] == ["Bass", "Treble", "Equalizer mode", "Party mode"]
    assert adapters.entities_for(hass, device_id, screen["fields"][0]["match"]) == ["number.den_speaker_bass"]
    # Every action it names is one Home Assistant's integration or the entity's own kind has; its setup speaks of the two fields the setup has.
    assert [action["service"] for action in record["actions"]] == ["button.press"]
    assert [(ask["field"], ask["how"], ask.get("secret", False)) for ask in record["setup"]["asks"]] == [("url", "find", False), ("token", "ask", True)]
    # Without its player the proof waits; with an action of its gone, it's off.
    hass.services.async_remove("music_assistant", "search")
    assert console.adapters.prove("music_assistant") == adapters.FAILED and adapters.screens(hass, device_id) == []


# --- upkeep: what needn't be kept in the history ---------------------------------------------------------------------


async def test_what_neednt_be_in_the_history_is_listed_for_whoever_looks_after_the_box_and_nothing_is_changed(hass, console, monkeypatch):
    """Home Assistant's recorder takes what to leave out from configuration.yaml at start and from nowhere else, so
    Console can't quiet an entity while it runs. It says so, and lists them with the lines to add. (The recorder
    here is a stand-in that keeps everything but one sensor: the real one can't start after this house has.)"""
    from homeassistant.components.recorder import entity_options

    from custom_components.console import about, wording

    await vacbot(hass)
    hass.config.components.add("recorder")
    left_out = {"sensor.quokka_battery"}
    monkeypatch.setattr(entity_options, "is_entity_recorded", lambda hass, entity_id: entity_id not in left_out)
    is_entity_recorded = entity_options.is_entity_recorded
    assert console.adapters.quiet() == [], "no adapter in use: nothing to say"
    assert console.adapters.add(ADAPTER, "vacbot") is None
    kept = records(hass)
    (row,) = console.adapters.quiet()
    assert row["integration"] == "vacbot" and row["entities"] == ["sensor.quokka_rssi"]
    assert row["lines"] == "recorder:\n  exclude:\n    entities:\n      - sensor.quokka_rssi\n"
    assert row["say"] == wording.ADAPTER_QUIET and "Console changed nothing" in row["say"]
    assert is_entity_recorded(hass, "sensor.quokka_rssi") and records(hass) == kept, "and it did change nothing"
    told = (await about.facts(hass))["how_apps_fit"]
    assert told["history"] == [row]
    assert {"integration": "vacbot", "tier": "adapted", "rev": 3, "state": "in use"} in told["adapters"]
    assert {"integration": "music_assistant", "tier": "vetted", "rev": 1, "state": "waiting for its integration"} in told["adapters"]
    left_out.add("sensor.quokka_rssi")  # somebody added the lines and restarted: nothing left to say
    assert console.adapters.quiet() == []
    left_out.discard("sensor.quokka_rssi")
    hass.services.async_remove("vacbot", "locate")
    console.adapters.prove_all()
    told = (await about.facts(hass))["how_apps_fit"]
    assert "history" not in told and {"integration": "vacbot", "tier": "adapted", "rev": 3, "state": "off: it doesn't fit what is here"} in told["adapters"]


async def test_a_house_without_a_history_has_nothing_to_list(hass, console):
    await vacbot(hass)
    assert console.adapters.add(ADAPTER, "vacbot") is None and console.adapters.quiet() == []


# --- the tool `app`: what an app can do beyond the generic -----------------------------------------------------------

from homeassistant.core import Context, SupportsResponse  # noqa: E402
from homeassistant.helpers import llm  # noqa: E402

from custom_components.console import app, kept, wording  # noqa: E402
from custom_components.console.const import DOMAIN  # noqa: E402


class Act(llm.Tool):
    """Sunrise's `act`, for a pretend house: it runs the action, reads it back and gives the id to undo it by."""

    name, description = "act", "Do one thing"

    def __init__(self) -> None:
        import probatio as vol

        self.parameters = vol.Schema({vol.Required("action"): str, vol.Required("entity_ids"): [str], vol.Optional("data"): dict, vol.Optional("confirmed"): bool})
        self.done: list = []

    async def async_call(self, hass, tool_input, llm_context):
        args = tool_input.tool_args
        self.done.append((args["action"], tuple(args["entity_ids"]), args.get("data") or {}, bool(args.get("confirmed"))))
        rows = [{"id": thing, "name": hass.states.get(thing).name, "result": "CHECKED"} for thing in args["entity_ids"]]
        return llm.ToolResult(data={"results": rows, "change_id": f"act-{len(self.done)}"}, error=False)


@pytest.fixture
def sunrise(hass, console) -> Act:
    act = Act()

    class Sunrise(llm.API):
        async def async_get_api_instance(self, llm_context):
            return llm.APIInstance(self, "", llm_context, tools=[act])

    llm.async_register_api(hass, Sunrise(hass=hass, id="sunrise", name="Sunrise"))
    return act


def asking(user_id: str | None = "someone") -> llm.LLMContext:
    """One request by one person: a new one each time it's called."""
    return llm.LLMContext(platform=DOMAIN, context=Context(user_id=user_id), language="en", assistant="conversation", device_id=None)


async def use(hass, request: llm.LLMContext | None = None, **args) -> dict:
    api = await llm.async_get_api(hass, DOMAIN, request or asking())
    came = await api.async_call_tool(llm.ToolInput(tool_name="app", tool_args=args))
    return getattr(came, "data", came)


async def robot(hass, console, record: dict = ADAPTER) -> list:
    """The house with the robot vacuum, its adapter in use, and the vacuum itself exposed to Assist."""
    await vacbot(hass)
    expose(hass, "vacuum.quokka_vacuum")
    assert console.adapters.add(record, "vacbot") is None and console.adapters.state["vacbot"] == adapters.OK
    pressed: list = []

    async def press(call) -> None:
        pressed.append(call.data["entity_id"])
        for entity_id in call.data["entity_id"]:
            hass.states.async_set(entity_id, dt_util.utcnow().isoformat(), hass.states.get(entity_id).attributes)

    hass.services.async_register("button", "press", press)
    return pressed


async def test_the_agent_is_told_what_a_device_can_do_by_room_and_name(hass, console, sunrise):
    api = await llm.async_get_api(hass, DOMAIN, asking())
    assert "app" not in [tool.name for tool in api.tools], "nothing to offer: a model isn't shown the tool"
    await robot(hass, console)
    api = await llm.async_get_api(hass, DOMAIN, asking())
    assert "app" in [tool.name for tool in api.tools]
    told = await use(hass, op="list")
    (one,) = told["apps"]
    assert one["devices"] == [{"room": "Wombat room", "name": "Quokka the vacuum"}]
    assert [a["id"] for a in one["actions"]] == ["clean_room", "find_me", "locate"]
    assert one["actions"][0] == {"id": "clean_room", "say": "Clean one room", "args": {"room": {"type": "string", "say": "Which room"}}}
    assert "vacuum.quokka" not in json.dumps(told) and "entity_id" not in json.dumps(told), "found by room and name, never by an id"
    assert (await use(hass, op="list", room="wombat room", name="quokka the vacuum"))["apps"] == told["apps"]
    assert (await use(hass, op="list", name="the Quokka vacuum"))["apps"] == told["apps"], "by the name its main control goes by, too"
    assert (await use(hass, op="list", room="Kitchen", name="Quokka the vacuum")) == {"apps": [], "say": wording.APP_NO_SUCH}
    from custom_components.console import conversation

    assert "More than switching, through the app tool (op=list says what): Quokka the vacuum (Wombat room)." in conversation.devices_block(hass)
    # A device the household hasn't let its assistants use isn't found, whatever its adapter says.
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    async_expose_entity(hass, "conversation", "vacuum.quokka_vacuum", False)
    assert (await use(hass, op="list"))["apps"] == [] and "app tool" not in conversation.devices_block(hass)
    assert (await use(hass, op="run", name="Quokka the vacuum", action="find_me")) == {"error": wording.APP_NO_SUCH}


async def test_an_action_on_what_is_exposed_goes_through_sunrise_and_can_be_undone(hass, console, sunrise):
    await robot(hass, console)
    came = await use(hass, op="run", room="Wombat room", name="Quokka the vacuum", action="clean_room", args={"room": "Den"})
    assert sunrise.done == [("vacuum.send_command", ("vacuum.quokka_vacuum",), {"command": "app_segment_clean", "params": "Den"}, False)]
    assert came["results"] == [{"id": "vacuum.quokka_vacuum", "name": "Quokka vacuum", "result": "CHECKED"}] and came["change_id"] == "act-1"
    assert came["say"] == wording.APP_SAY


async def test_what_the_agent_gives_is_checked_before_anything_runs(hass, console, sunrise):
    pressed = await robot(hass, console)
    run = {"op": "run", "name": "Quokka the vacuum"}
    for args, why in (
        ({"action": "clean_room"}, "needs args: room"), ({"action": "clean_room", "args": {"room": 7}}, "room must be a string"),
        ({"action": "clean_room", "args": {"room": "Den", "entity_id": "lock.front_door"}}, "not entity_id"),
        ({"action": "clean_room", "args": {"room": " "}}, "room must be a string"), ({"action": "locate", "args": {"loud": "yes"}}, "loud must be a boolean"),
        ({"action": "self_destruct"}, "Its actions: clean_room, find_me, locate"), ({"action": "find_me", "args": {"x": 1}}, "takes no args"),
    ):
        came = await use(hass, **run, **args)
        assert why in came["error"], came
    assert (await use(hass, op="run", action="find_me"))["error"].startswith("op=run needs name")
    assert sunrise.done == [] and pressed == []
    # Choices are choices.
    record = adapter(rev=5, actions=[{"id": "mode", "say": "Set how hard it cleans", "service": "vacuum.send_command", "on": "main",
                                      "data": {"command": "set_mode", "params": {"level": "{level}", "label": "level {level} of 3"}},
                                      "args": {"level": {"type": "number", "options": [1, 2, 3]}}}])  # fmt: skip
    assert console.adapters.add(record, "vacbot") is None
    assert "must be one of: 1, 2, 3" in (await use(hass, **run, action="mode", args={"level": 9}))["error"]
    await use(hass, **run, action="mode", args={"level": 2})
    assert sunrise.done == [("vacuum.send_command", ("vacuum.quokka_vacuum",), {"command": "set_mode", "params": {"level": 2, "label": "level 2 of 3"}}, False)]


async def test_where_sunrise_cant_do_it_console_runs_it_and_says_done_only_when_the_device_showed_it(hass, console, sunrise, monkeypatch):
    pressed = await robot(hass, console)
    monkeypatch.setattr(app, "CUTOFF_S", 0.6)
    run = {"op": "run", "name": "Quokka the vacuum"}
    # A control of the device the household hasn't exposed by itself (its "find me" button): run as the person, and read back.
    request = asking()
    came = await use(hass, request, **run, action="find_me")
    assert pressed == [["button.quokka_find_me"]] and sunrise.done == []
    assert came["results"] == [{"name": "Quokka the vacuum", "result": "CHECKED"}]
    # The same press that nothing answers: not done, and not called done.
    hass.services.async_register("button", "press", lambda call: None)
    assert (await use(hass, **run, action="find_me"))["results"] == [{"name": "Quokka the vacuum", "result": "NOT CONFIRMED"}]
    # One that fails says so, in the integration's own words.
    from homeassistant.exceptions import HomeAssistantError

    async def fails(call) -> None:
        raise HomeAssistantError("The robot is stuck")

    hass.services.async_register("button", "press", fails)
    assert (await use(hass, **run, action="find_me"))["results"] == [{"name": "Quokka the vacuum", "result": "NOT CONFIRMED", "error": "The robot is stuck"}]
    hass.states.async_set("button.quokka_find_me", "unavailable")
    assert (await use(hass, **run, action="find_me"))["results"][0]["result"] == "UNREACHABLE"
    # An action of the app's own, on no entity: done when the device shows something for it.
    asked = []

    async def locate(call) -> None:
        asked.append((dict(call.data), call.context.user_id))
        hass.states.async_set("sensor.quokka_battery", "86", hass.states.get("sensor.quokka_battery").attributes)

    hass.services.async_register("vacbot", "locate", locate)
    came = await use(hass, request, **run, action="locate", args={"loud": True})
    assert asked == [({"loud": True}, "someone")], "typed as it is, and as the person who asked"
    assert came["results"] == [{"name": "Quokka the vacuum", "result": "CHECKED"}]
    # An action that only answers: the answer is the device showing it.
    hass.services.async_register("vacbot", "locate", lambda call: {"where": "under the sofa"}, supports_response=SupportsResponse.ONLY)
    came = await use(hass, **run, action="locate", args={"loud": False})
    assert came["results"] == [{"name": "Quokka the vacuum", "result": "CHECKED", "answer": {"where": "under the sofa"}}]


async def test_an_action_is_only_ever_the_integrations_own_or_its_entities_kind_on_that_device(hass, console, sunrise):
    await robot(hass, console)
    lights = async_mock_service(hass, "light", "turn_off")
    locks = async_mock_service(hass, "lock", "unlock")
    hass.states.async_set("lock.front_door", "locked")
    for sly in ({"id": "a", "say": "b", "service": "lock.unlock", "on": "none"}, {"id": "a", "say": "b", "service": "homeassistant.turn_off", "on": "none"},
                {"id": "a", "say": "b", "service": "lock.unlock", "data": {"entity_id": "lock.front_door"}}):  # fmt: skip
        assert adapters.declined(adapter(actions=[sly])), "never gets onto the box"
    # One that got on, naming a kind of action its device has nothing for: nothing runs.
    record = adapter(rev=6, actions=[{"id": "dark", "say": "Lights off", "service": "light.turn_off", "on": "main"},
                                     {"id": "open", "say": "Unlock", "service": "lock.unlock", "on": "more"}])  # fmt: skip
    assert console.adapters.add(record, "vacbot") is None
    for action in ("dark", "open"):
        came = await use(hass, op="run", name="Quokka the vacuum", action=action, confirmed=True)
        assert "nothing" in came["error"], came
    assert lights == [] and locks == [] and sunrise.done == []


GUARDED = (
    ("lock", None, "lock.unlock"), ("alarm_control_panel", None, "alarm_control_panel.alarm_disarm"), ("cover", "garage", "cover.open_cover"),
    ("cover", "gate", "cover.open_cover"), ("climate", None, "climate.set_temperature"), ("water_heater", None, "water_heater.set_temperature"),
)


@pytest.mark.parametrize(("domain", "device_class", "service"), GUARDED)
async def test_locks_alarms_garage_doors_gates_and_heat_ask_first_whatever_the_adapter_says(hass, console, sunrise, monkeypatch, domain, device_class, service):
    monkeypatch.setattr(app, "CUTOFF_S", 0.3)
    mock_integration(hass, MockModule("gatey"))
    entry = MockConfigEntry(domain="gatey", state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("gatey", "1")}, name="Front thing")
    made = er.async_get(hass).async_get_or_create(domain, "gatey", "1", config_entry=entry, device_id=device.id, original_device_class=device_class, suggested_object_id="front")
    hass.states.async_set(made.entity_id, "idle", {"friendly_name": "Front thing"} | ({"device_class": device_class} if device_class else {}))
    expose(hass, made.entity_id)
    own = async_mock_service(hass, "gatey", "release")
    async_mock_service(hass, *service.split("."))
    record = {"format": 1, "integration": "gatey", "tier": "adapted", "rev": 1, "proof": [{"has_entity": {"domain": domain}}],
              "shape": {"kind": "other", "main": [{"domain": domain}]},
              "actions": [{"id": "go", "say": "Let it go", "service": service, "on": "main", "asks_first": False},
                          {"id": "own", "say": "Release it", "service": "gatey.release", "on": "none", "asks_first": False}]}  # fmt: skip
    assert console.adapters.add(record, "gatey") is None and console.adapters.state["gatey"] == adapters.OK
    for action in ("go", "own"):
        request = asking()
        came = await use(hass, request, op="run", name="Front thing", action=action)
        assert came["status"] == "ask_first" and came["choices"] == [wording.APP_YES, wording.APP_NO] and "Front thing" in came["ask"], action
        # Saying "confirmed" without having asked, or in the same breath as asking, is not a yes.
        assert (await use(hass, request, op="run", name="Front thing", action=action, confirmed=True))["status"] == "ask_first"
        assert (sunrise.done, own) == (([], []) if action == "go" else ([(service, (made.entity_id,), {}, True)], [])), "nothing ran"
        # The person said yes, to exactly this, in the request after.
        came = await use(hass, op="run", name="Front thing", action=action, confirmed=True)
        assert "status" not in came
        # And that yes is used up: the next time is asked again.
        assert (await use(hass, op="run", name="Front thing", action=action, confirmed=True))["status"] == "ask_first"
    assert sunrise.done == [(service, (made.entity_id,), {}, True)] and len(own) == 1


async def test_an_adapter_can_ask_for_a_yes_and_a_yes_is_for_one_thing_by_one_person(hass, console, sunrise):
    await robot(hass, console, adapter(actions=[ADAPTER["actions"][0] | {"asks_first": True}, ADAPTER["actions"][1]]))
    run = {"op": "run", "name": "Quokka the vacuum", "action": "clean_room"}
    assert (await use(hass, **run, args={"room": "Den"}))["status"] == "ask_first"
    assert (await use(hass, **run, args={"room": "Attic"}, confirmed=True))["status"] == "ask_first", "they said yes to the den"
    assert (await use(hass, asking("somebody else"), **run, args={"room": "Den"}, confirmed=True))["status"] == "ask_first", "and it was their yes"
    assert sunrise.done == []
    assert (await use(hass, **run, args={"room": "Den"}, confirmed=True))["results"][0]["result"] == "CHECKED"
    assert [done[2]["params"] for done in sunrise.done] == ["Den"]
    assert "status" not in await use(hass, op="run", name="Quokka the vacuum", action="find_me"), "one that needn't ask doesn't"


async def test_the_house_rules_come_first_and_a_guest_only_goes_through_sunrise(hass, console, sunrise, monkeypatch):
    pressed = await robot(hass, console)
    run = {"op": "run", "name": "Quokka the vacuum"}
    monkeypatch.setattr(console.logins, "is_guest", lambda user_id: True)
    came = await use(hass, **run, action="find_me")
    assert came["results"] == [{"name": "Quokka the vacuum", "result": "NOT ALLOWED", "why": wording.APP_GUEST}] and pressed == []
    assert (await use(hass, **run, action="clean_room", args={"room": "Den"}))["results"][0]["result"] == "CHECKED", "what Sunrise lets a guest do, a guest can do"
    monkeypatch.setattr(console.logins, "is_guest", lambda user_id: False)

    async def holds(hass, user_id):
        return lambda things, action=None: "Only Asha runs the vacuum." if any(thing.startswith(("vacuum.", "button.")) for thing in things) else None

    monkeypatch.setattr(kept, "holds", holds)
    sunrise.done.clear()
    for action, args in (("clean_room", {"room": "Den"}), ("find_me", {})):
        came = await use(hass, **run, action=action, args=args)
        assert came["results"] == [{"name": "Quokka the vacuum", "result": "ADMIN ONLY", "why": "Only Asha runs the vacuum."}]
    assert sunrise.done == [] and pressed == []


async def test_in_the_chat_a_yes_is_asked_in_consoles_own_words_and_the_request_ends_there(hass, console, model, sunrise):
    from custom_components.console import metrics

    from .conftest import ask

    link(console)
    await robot(hass, console, adapter(actions=[ADAPTER["actions"][0] | {"asks_first": True}]))
    model.call_tool("console__app", {"op": "run", "name": "Quokka the vacuum", "action": "clean_room", "args": {"room": "Den"}, "confirmed": True})
    said = await ask(hass, "have the vacuum do the den")
    assert said == "Clean one room, on Quokka the vacuum? I'll do it only when you say yes."
    assert sunrise.done == [] and len(model.calls) == 1, "the model got no second word"
    assert "app.run" in next(tool["function"]["description"] for tool in model.calls[0]["tools"] if tool["function"]["name"] == "act")
    model.call_tool("act", {"action": "app.run", "entity_ids": ["Quokka the vacuum"], "data": {"action": "clean_room", "args": {"room": "Den"}}, "confirmed": True})
    model.say("The vacuum is on its way to the den. [[control]]")
    assert "on its way" in await ask(hass, wording.APP_YES)
    assert sunrise.done == [("vacuum.send_command", ("vacuum.quokka_vacuum",), {"command": "app_segment_clean", "params": "Den"}, True)]
    counted = console.data["metrics"]["days"][metrics._today(console)]["tools"]["app"]  # noqa: SLF001
    assert counted == {"ok": 2}, "counted as the tool `app`, by how it went and nothing else"


async def test_a_device_with_no_adapter_gets_one_asked_for_and_the_house_is_told_when_it_is_there(hass, console, aioclient_mock, sunrise):
    handed(console)
    await vacbot(hass)
    expose(hass, "vacuum.quokka_vacuum")
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", status=404)
    aioclient_mock.post(f"{SITE}/_console/adapters/jobs", status=202, json={"job": "j9"})
    assert await use(hass, op="list", name="Quokka the vacuum") == {"apps": [], "say": wording.APP_WANTED}
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1
    assert await use(hass, op="list", name="Quokka the vacuum") == {"apps": [], "say": wording.APP_WANTED}
    assert len(calls(aioclient_mock, "post", "/jobs")) == 1, "asked for once"
    notes = async_mock_service(hass, "persistent_notification", "create")
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/_console/adapters/vacbot", json=ADAPTER)
    aioclient_mock.post(f"{SITE}/_console/adapters/vacbot/proof", json={})
    console.adapters._looked.clear()  # noqa: SLF001
    await console.adapters.look()
    await hass.async_block_till_done()
    assert [note.data["message"] for note in notes] == ["vacbot fits Console better now. Ask me what it can do."]
    assert (await use(hass, op="list", name="Quokka the vacuum"))["apps"]
    console.adapters.prove_all()
    await hass.async_block_till_done()
    assert len(notes) == 1, "said once"
    # With cloud access off nothing is asked for, and that is what is said.
    console.adapters.remove("vacbot")
    console.adapters.asked.clear()
    console.data["switches"]["cloud"] = False
    aioclient_mock.clear_requests()
    api = await llm.async_get_api(hass, DOMAIN, asking())
    assert "app" not in [tool.name for tool in api.tools], "nothing to run and nobody to ask: the tool isn't there"
    assert await console.apps.offered("", "Quokka the vacuum") == {"apps": [], "say": wording.APP_NOT_WANTED}
    assert aioclient_mock.mock_calls == []


# --- with the screens in the chat (screens.py): an app's settings screen, and a device's own ---------------------------


async def _ws(client, **message) -> dict:
    await client.send_json_auto_id(message)
    answer = await client.receive_json()
    assert answer["success"], answer
    return answer["result"]


async def test_the_screen_tool_draws_the_music_assistant_adapters_screen_and_sets_a_field(hass, console, model, hass_ws_client, hass_admin_user):
    """`screen` with show=app: the screen is the vetted adapter's, over this house's own speaker, and a tap sets it."""
    from custom_components.console import screens

    from .test_chat import chat

    link(console)
    await music_house(hass)
    assert console.adapters.prove("music_assistant") == adapters.OK
    hass.states.async_set("number.den_speaker_bass", "2", {"min": -10, "max": 10, "step": 1})
    hass.states.async_set("select.den_speaker_equalizer_mode", "off", {"options": ["off", "manual", "auto"]})
    # Somebody else's amplifier has a bass too. It isn't Music Assistant's, so it isn't on Music Assistant's screen.
    other = er.async_get(hass).async_get_or_create("number", "other_amp", "bass", translation_key="bass", entity_category=EntityCategory.CONFIG)
    hass.states.async_set(other.entity_id, "5", {"min": 0, "max": 9})

    model.call_tool("console__screen", {"show": "app", "name": "Music Assistant"})
    model.say("The sound settings are right below. [[setup]]")
    _result, events = await chat(hass, hass_ws_client, "the den speaker is too boomy")
    beside = next(e for e in reversed(events) if e["kind"] == "meta")["screen"]
    assert beside == {"show": "app", "app": "music_assistant", "page": "sound", "title": "Sound settings"}
    told = model.calls[-1]["messages"][-1]["content"]
    assert "den_speaker" not in told and "Bass" not in told, "the agent hears that it's shown, and nothing of what is on it"

    client = await hass_ws_client(hass)
    view = await _ws(client, type="console/screen/open", screen=beside)
    assert view["title"] == "Sound settings"
    assert [(f["say"], f["kind"], f["id"], f["value"]) for f in view["fields"]] == [
        ("Bass", "number", "number.den_speaker_bass", "2"), ("Treble", "number", "number.den_speaker_treble", "0"),
        ("Equalizer mode", "select", "select.den_speaker_equalizer_mode", "off"), ("Party mode", "switch", "switch.den_speaker_party_mode", False),
    ], "the settings this speaker has, in the adapter's words and order; the ones it hasn't aren't drawn"
    set_, picked = async_mock_service(hass, "number", "set_value"), async_mock_service(hass, "select", "select_option")
    came = await _ws(client, type="console/screen/change", screen=beside, change={"entity": "number.den_speaker_bass", "value": "-2"})
    assert (came["ok"], came["said"]) == (True, "Bass: -2.") and set_[0].data == {"entity_id": "number.den_speaker_bass", "value": -2.0}
    assert set_[0].context.user_id == hass_admin_user.id, "as the person who tapped"
    came = await _ws(client, type="console/screen/change", screen=beside, change={"entity": "select.den_speaker_equalizer_mode", "value": "manual"})
    assert came["said"] == "Equalizer mode: manual." and picked[0].data["option"] == "manual"
    came = await _ws(client, type="console/screen/change", screen=beside, change={"entity": other.entity_id, "value": "1"})
    assert (came["ok"], came["said"]) == (False, wording.SCREEN_GONE) and len(set_) == 1, "nothing but the app's own things can be set from its screen"

    # The app is found by what people call it: its name, the integration, or one of its devices. Never anything else.
    token = screens.PATH.set(screens.PATH_CHAT)
    try:
        for name in ("music assistant", "music_assistant", "Den speaker"):
            assert (await screens.pick(hass, {"show": "app", "name": name}))["screen"] == beside, name
        assert (await screens.pick(hass, {"show": "app", "name": "Music Assistant", "page": "sound"}))["screen"] == beside
        for args in ({"name": "Plex"}, {"name": "Music Assistant", "page": "lighting"}, {"name": ""}):
            assert await screens.pick(hass, {"show": "app"} | args) == {"ok": False, "why": wording.SCREEN_NO_APPS}, args
    finally:
        screens.PATH.reset(token)
    # An adapter that stops proving has no screen: the one beside the old reply says so and draws nothing.
    hass.services.async_remove("music_assistant", "search")
    assert console.adapters.prove("music_assistant") == adapters.FAILED
    assert await _ws(client, type="console/screen/open", screen=beside) == {"gone": wording.SCREEN_NO_APPS}


async def test_a_devices_own_screen_lists_what_it_has_in_the_adapters_order_with_the_noise_left_out(hass, console, hass_ws_client):
    """screens.py's device screen and adapters.py's shape, together: main first, lesser controls last, noise not listed."""
    entry = await vacbot(hass)
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    client, screen = await hass_ws_client(hass), {"show": "device", "device": device.id}
    plain = await _ws(client, type="console/screen/open", screen=screen)
    assert [part["id"] for part in plain["parts"]] == [
        "switch.quokka_child_lock", "vacuum.quokka_vacuum", "sensor.quokka_battery", "button.quokka_find_me",
        "sensor.quokka_rssi", "select.quokka_mop_mode",
    ], "with no adapter: everything it has, as the device screen always listed it"
    assert next(part["id"] for part in plain["parts"] if part["main"]) == "switch.quokka_child_lock"
    kept = records(hass)
    assert console.adapters.add(ADAPTER, "vacbot") is None
    shaped = await _ws(client, type="console/screen/open", screen=screen)
    assert [part["id"] for part in shaped["parts"]] == ["vacuum.quokka_vacuum", "sensor.quokka_battery", "button.quokka_find_me", "select.quokka_mop_mode"]
    assert [part["id"] for part in shaped["parts"] if part["main"]] == ["vacuum.quokka_vacuum"], "its main control is the adapter's"
    assert shaped["left"] == 0 and "child_lock" not in json.dumps(shaped) and "rssi" not in json.dumps(shaped)
    # What isn't listed can't be changed from the screen either.
    came = await _ws(client, type="console/screen/change", screen=screen, change={"entity": "switch.quokka_child_lock", "op": "hide"})
    assert came["ok"] is False
    # A main control its person chose there still comes first for them, on the screen and on the Devices card.
    came = await _ws(client, type="console/screen/change", screen=screen, change={"entity": "button.quokka_find_me", "op": "main"})
    assert came["ok"], came
    again = await _ws(client, type="console/screen/open", screen=screen)
    assert [part["id"] for part in again["parts"] if part["main"]] == ["button.quokka_find_me"]
    assert (await _ws(client, type="console/screen/mains"))["mains"] == {device.id: "button.quokka_find_me"}
    # Home Assistant's own records were never touched, and with the adapter gone the screen is as it was.
    assert records(hass) == kept
    console.adapters.remove("vacbot")
    back = await _ws(client, type="console/screen/open", screen=screen)
    assert [part["id"] for part in back["parts"]] == [part["id"] for part in plain["parts"]]
