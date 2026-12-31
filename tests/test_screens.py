"""Screens in the chat: Console builds them, a model only picks which one, and what's typed goes where it should."""

from __future__ import annotations

import json
import os
from pathlib import Path

import probatio as vol
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockModule, mock_config_flow, mock_integration, mock_platform

from homeassistant import config_entries
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.const import EntityCategory
from homeassistant.data_entry_flow import section
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.selector import AreaSelector, ConstantSelector, ConstantSelectorConfig, EntitySelector, EntitySelectorConfig, ObjectSelector, TextSelector, TextSelectorConfig, TimeSelector
from homeassistant.setup import async_setup_component

from custom_components.console import connect, dashboard, screens, toolbox, wording
from custom_components.console.const import PATH_CHAT

from .conftest import ask, link
from .test_chat import chat


def meta(events: list[dict]) -> dict:
    """What travelled beside the reply."""
    return next((e for e in reversed(events) if e["kind"] == "meta"), {})

SECRET = "correct horse battery staple"


@pytest.fixture
def lamps(hass):
    """Two devices that share a name, in two rooms, each with a light and a signal reading."""
    areas, devices, entities = ar.async_get(hass), dr.async_get(hass), er.async_get(hass)
    entry = MockConfigEntry(domain="hue", title="Philips Hue")
    entry.add_to_hass(hass)
    made = {}
    for room in ("Kitchen", "Bedroom"):
        area = areas.async_create(room)
        device = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("hue", room)}, name="Lamp", manufacturer="Signify")
        devices.async_update_device(device.id, area_id=area.id)
        light = entities.async_get_or_create("light", "hue", f"{room}-light", device_id=device.id, config_entry=entry, suggested_object_id=f"{room.lower()}_lamp")
        signal = entities.async_get_or_create("sensor", "hue", f"{room}-signal", device_id=device.id, config_entry=entry, original_name="Signal",
                                              entity_category=EntityCategory.DIAGNOSTIC, suggested_object_id=f"{room.lower()}_lamp_signal")
        hass.states.async_set(light.entity_id, "on", {"friendly_name": f"{room} lamp"})
        async_expose_entity(hass, "conversation", light.entity_id, True)
        made[room] = (device.id, light.entity_id, signal.entity_id)
    return made


async def _ws(client, **message) -> dict:
    await client.send_json_auto_id(message)
    answer = await client.receive_json()
    assert answer["success"], answer
    return answer["result"]


# --- which screen: the agent names it, Console builds it -----------------------------------------------


async def test_the_agent_names_a_device_by_room_and_name_and_its_screen_goes_beside_the_reply(hass, console, model, lamps, hass_ws_client):
    link(console)
    model.call_tool("console__screen", {"show": "device", "name": "lamp", "room": "bedroom"})
    model.say("Its settings are right below. [[setup]]")
    result, events = await chat(hass, hass_ws_client, "I want to rename the bedroom lamp and change its room")
    done = events[-1]
    assert done["reply"] == "Its settings are right below."  # nothing in the reply's own words: no link, no button
    assert meta(events)["screen"] == {"show": "device", "device": lamps["Bedroom"][0], "title": "Lamp"}
    told = model.calls[-1]["messages"][-1]["content"]  # what the agent read back: that it's shown, and nothing of it
    assert '"ok":true' in told.replace(" ", "") and lamps["Bedroom"][0] not in told and "light." not in told
    schema = next(t for t in model.calls[0]["tools"] if t["function"]["name"].endswith("screen"))["function"]["parameters"]["properties"]
    assert "entity" not in json.dumps(schema) and set(schema) == {"show", "name", "room", "change", "kind", "site", "username", "page"}

    # The same chat, read again later: the screen is still beside that reply.
    client = await hass_ws_client(hass)
    kept = await _ws(client, type="console/chat/history", thread_id=result["thread_id"])
    assert kept["messages"][-1]["meta"]["screen"]["device"] == lamps["Bedroom"][0]


async def test_two_of_one_name_are_told_apart_by_room_and_a_name_nobody_has_gets_the_nearest(hass, console, lamps):
    token = screens.PATH.set(PATH_CHAT)
    try:
        both = await screens.pick(hass, {"show": "device", "name": "Lamp"})
        assert both == {"ok": False, "why": "There's more than one Lamp: in Bedroom and Kitchen. Ask which room they mean, then give room too."}
        none = await screens.pick(hass, {"show": "device", "name": "Lamb"})
        assert none["ok"] is False and "Did you mean Lamp?" in none["why"]
        assert (await screens.pick(hass, {"show": "poster", "name": "x"}))["why"] == wording.SCREEN_KINDS
    finally:
        screens.PATH.reset(token)
    # Anywhere but Console's own chat there's nowhere to show one, and the tool says so.
    assert (await screens.pick(hass, {"show": "device", "name": "Lamp", "room": "Kitchen"})) == {"ok": False, "why": wording.SCREEN_NOT_HERE}


async def test_the_screen_tool_is_only_in_consoles_own_chat_and_only_an_administrators(hass, console, model, lamps, hass_ws_client, hass_read_only_access_token):
    link(console)
    model.say("Hello. [[other]]")
    await ask(hass, "rename the bedroom lamp to something else please")  # Assist in the app: no screen to show it on
    assert not any(t["function"]["name"].endswith("screen") for t in model.calls[0]["tools"])

    model.call_tool("console__screen", {"show": "device", "name": "lamp", "room": "bedroom"})
    model.say("Someone who manages the house can. [[setup]]")
    _, events = await chat(hass, hass_ws_client, "I want to rename the bedroom lamp", await hass_ws_client(hass, hass_read_only_access_token))
    assert "screen" not in meta(events) and wording.SCREEN_ADMIN in model.calls[-1]["messages"][-1]["content"]
    for words in ("rename the bedroom lamp", "what's my spotify password doing", "show me around", "change the settings of my Hue"):
        assert toolbox.offered("screen", toolbox.for_text(words)), words


# --- a device's screen ---------------------------------------------------------------------------------


async def test_a_devices_screen_says_what_it_is_and_every_change_is_one_line(hass, console, lamps, hass_ws_client):
    device_id, light, signal = lamps["Bedroom"]
    client, screen = await hass_ws_client(hass), {"show": "device", "device": lamps["Bedroom"][0]}
    view = await _ws(client, type="console/screen/open", screen=screen)
    assert (view["name"], view["maker"], view["house"]) == ("Lamp", "Signify", True)
    assert [r["name"] for r in view["rooms"]] == ["Bedroom", "Kitchen"] and view["room"] == ar.async_get(hass).async_get_area_by_name("Bedroom").id
    assert [(p["name"], p["on"], p["shown"], p["main"], p["control"]) for p in view["parts"]] == [("Light", True, True, True, True), ("Signal", True, True, False, False)]
    assert view["remove"] == {"cant": "Lamp can't be removed by itself: what brought it would only add it again. Hide it instead."}
    assert view["more"] is None  # this one has no settings of its own, so there's no button for them

    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "rename", "value": "Reading lamp"})
    assert came["ok"] and came["said"] == "Renamed to Reading lamp." and came["view"]["name"] == "Reading lamp"
    assert dr.async_get(hass).async_get(device_id).name_by_user == "Reading lamp"
    kitchen = ar.async_get(hass).async_get_area_by_name("Kitchen").id
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "room", "value": kitchen})
    assert came["said"] == "Moved Reading lamp to Kitchen." and dr.async_get(hass).async_get(device_id).area_id == kitchen

    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "hide", "entity": signal})
    assert came["said"] == "Signal: hidden." and er.async_get(hass).async_get(signal).hidden_by is er.RegistryEntryHider.USER
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "disable", "entity": signal})
    assert er.async_get(hass).async_get(signal).disabled_by is er.RegistryEntryDisabler.USER and came["view"]["parts"][1]["on"] is False
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "enable", "entity": signal})
    assert er.async_get(hass).async_get(signal).disabled_by is None

    # Somebody else's thing, or nothing at all, changes nothing and says so.
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "hide", "entity": lamps["Kitchen"][1]})
    assert came == {"ok": False, "said": wording.SCREEN_NO_CHANGE, "view": came["view"]}
    assert er.async_get(hass).async_get(lamps["Kitchen"][1]).hidden_by is None


async def test_off_the_house_screens_means_off_them_and_back_on_brings_it_back(hass, console, lamps, hass_ws_client):
    _, light, _ = lamps["Kitchen"]
    client, screen = await hass_ws_client(hass), {"show": "device", "device": lamps["Kitchen"][0]}
    assert light in json.dumps(dashboard.build(hass))
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "house", "value": False})
    assert came["said"] == "Lamp is off the House screens." and came["view"]["house"] is False
    assert light not in json.dumps(dashboard.build(hass)) and lamps["Bedroom"][1] in json.dumps(dashboard.build(hass))
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "house", "value": True})
    assert came["view"]["house"] is True and light in json.dumps(dashboard.build(hass))


async def test_the_main_control_is_the_one_its_person_chose_and_the_devices_card_is_told(hass, console, lamps, hass_ws_client):
    device_id, light, _ = lamps["Kitchen"]
    entry = hass.config_entries.async_entries("hue")[0]
    plug = er.async_get(hass).async_get_or_create("switch", "hue", "kitchen-plug", device_id=device_id, config_entry=entry, original_name="Socket")
    client, screen = await hass_ws_client(hass), {"show": "device", "device": device_id}
    assert await _ws(client, type="console/screen/mains") == {"mains": {}}
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "main", "entity": plug.entity_id})
    assert came["said"] == "Socket: now the main control." and [p["main"] for p in came["view"]["parts"]] == [False, True, False]
    assert await _ws(client, type="console/screen/mains") == {"mains": {device_id: plug.entity_id}}
    er.async_get(hass).async_remove(plug.entity_id)  # it's gone: the choice goes with it, and the light is the main one again
    assert await _ws(client, type="console/screen/mains") == {"mains": {}}
    assert (await _ws(client, type="console/screen/open", screen=screen))["parts"][0]["main"] is True


async def test_remove_takes_a_yes_and_takes_out_what_brought_it_when_that_is_all_it_brought(hass, console, hass_ws_client):
    async def unload(hass, entry):
        return True

    mock_integration(hass, MockModule("wiz", async_setup_entry=unload, async_unload_entry=unload))
    entry = MockConfigEntry(domain="wiz", title="WiZ bulb")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("wiz", "1")}, name="Desk bulb")
    client, screen = await hass_ws_client(hass), {"show": "device", "device": device.id}
    view = await _ws(client, type="console/screen/open", screen=screen)
    assert view["remove"] == {"ask": "Remove Desk bulb? It's the only thing WiZ bulb brought, so WiZ bulb is taken out of this house with it. Routines that use it will stop working."}
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "remove"})  # no yes: nothing happens
    assert came["ok"] is False and dr.async_get(hass).async_get(device.id) and hass.config_entries.async_get_entry(entry.entry_id)
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "remove", "yes": True})
    assert came == {"ok": True, "said": "Removed Desk bulb.", "over": True}
    assert dr.async_get(hass).async_get(device.id) is None and hass.config_entries.async_get_entry(entry.entry_id) is None
    assert await _ws(client, type="console/screen/open", screen=screen) == {"gone": wording.SCREEN_GONE}


async def test_only_an_administrator_opens_or_changes_a_screen(hass, console, lamps, hass_ws_client, hass_client, hass_read_only_access_token):
    client = await hass_ws_client(hass, hass_read_only_access_token)
    screen = {"show": "device", "device": lamps["Kitchen"][0]}
    for message in ({"type": "console/screen/open", "screen": screen}, {"type": "console/screen/change", "screen": screen, "change": {"op": "rename", "value": "Mine"}},
                    {"type": "console/screen/undo", "change_ids": ["x"]}):
        await client.send_json_auto_id(message)
        assert (await client.receive_json())["error"]["code"] == "unauthorized"
    http = await hass_client(hass_read_only_access_token)
    assert (await http.post("/api/console/screen/secret", json={"label": "Wi-Fi", "secret": SECRET})).status == 403
    assert dr.async_get(hass).async_get(lamps["Kitchen"][0]).name_by_user is None


SUNRISE = Path(os.environ.get("SUNRISE_REPO") or Path(__file__).resolve().parents[2] / "sunrise") / "custom_components"


@pytest.mark.skipif(not (SUNRISE / "sunrise" / "house.py").is_file(), reason="Sunrise isn't beside this checkout")
async def test_with_the_real_sunrise_a_change_is_in_its_list_and_undo_puts_it_back(hass, console, lamps, hass_ws_client, monkeypatch):
    """Not a stand-in: Sunrise itself beside Console. A rename and a move go through its registry_edit, so they're in its
    list of changes and Undo puts them back. Hiding goes through it too once it has that op; until then Console does it."""
    import custom_components

    monkeypatch.setattr(custom_components, "__path__", [*custom_components.__path__, str(SUNRISE)])
    hass.data.pop("custom_components", None)
    assert await async_setup_component(hass, "onboarding", {})
    sunrise = MockConfigEntry(domain="sunrise", title="Sunrise")
    sunrise.add_to_hass(hass)
    assert await hass.config_entries.async_setup(sunrise.entry_id)
    device_id, light, _ = lamps["Bedroom"]
    client, screen = await hass_ws_client(hass), {"show": "device", "device": device_id}
    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "rename", "value": "Reading lamp"})
    assert came["ok"] and len(came["undo"]) == 1 and dr.async_get(hass).async_get(device_id).name_by_user == "Reading lamp"
    listed = sunrise.runtime_data.store.rows("changes")
    assert [(row["op"], row["target"], row["after"]) for row in listed][-1] == ("rename", device_id, "Reading lamp")
    back = await _ws(client, type="console/screen/undo", change_ids=came["undo"], screen=screen)
    assert back["ok"] and back["said"] == wording.SCREEN_UNDONE and back["view"]["name"] == "Lamp"
    assert dr.async_get(hass).async_get(device_id).name_by_user is None

    came = await _ws(client, type="console/screen/change", screen=screen, change={"op": "hide", "entity": light})
    assert came["ok"] and er.async_get(hass).async_get(light).hidden_by is er.RegistryEntryHider.USER
    ops = [row["op"] for row in sunrise.runtime_data.store.rows("changes")]
    assert came["undo"] == [] and "hide" not in ops or len(came["undo"]) == 1 and "hide" in ops  # by hand until Sunrise has the op, through it after


# --- a secret ------------------------------------------------------------------------------------------


async def test_a_secret_goes_from_the_persons_hands_to_the_vault_and_nowhere_else(hass, console, model, hass_ws_client, hass_client, caplog, hass_storage):
    link(console)
    model.call_tool("console__screen", {"show": "secret", "name": "Spotify password", "site": "spotify.com", "username": "sam@example.com"})
    model.say("Type it in the box below. [[setup]]")
    _, events = await chat(hass, hass_ws_client, "the house needs my spotify password to play my lists")
    screen = meta(events)["screen"]
    assert screen == {"show": "secret", "label": "Spotify password", "kind": "password", "site": "spotify.com", "username": "sam@example.com", "title": "Spotify password"}

    client, http = await hass_ws_client(hass), await hass_client()
    screens.connect_vault(hass, screens._no_vault)  # as on a box without vault.py, which connects its own at setup
    # Until the vault is connected the screen has no box at all: it says plainly that the house can't keep one yet.
    assert (await _ws(client, type="console/screen/open", screen=screen))["gone"] == wording.SCREEN_NO_VAULT
    refused = await http.post("/api/console/screen/secret", json={**screen, "secret": SECRET})
    assert refused.status == 503 and (await refused.json())["message"] == wording.SCREEN_NO_VAULT

    kept = []

    async def put(hass, *, label, kind, site, username, secret):
        kept.append((label, kind, site, username, secret))
        return "key_1"

    screens.connect_vault(hass, put)
    view = await _ws(client, type="console/screen/open", screen=screen)
    assert "gone" not in view and view["help"] == wording.SCREEN_SECRET_HELP and SECRET not in json.dumps(view)
    assert (await http.post("/api/console/screen/secret", json={**screen, "secret": ""})).status == 400
    saved = await http.post("/api/console/screen/secret", json={**screen, "secret": SECRET})
    assert await saved.json() == {"ok": True, "said": "Saved in this house's keys: Spotify password."}
    assert kept == [("Spotify password", "password", "spotify.com", "sam@example.com", SECRET)]
    # Nowhere else: no model was sent it, no log has it, and it isn't in Console's store or its chats.
    await console.async_save_now()
    assert SECRET not in json.dumps([call["messages"] for call in model.calls]) and SECRET not in caplog.text
    assert SECRET not in json.dumps(hass_storage, default=str) and SECRET not in json.dumps(console.data, default=str)


async def test_a_vault_that_fails_never_has_its_own_words_shown(hass, console, hass_client):
    async def put(hass, **kept):
        raise screens.HomeAssistantError(f"could not store {kept['secret']}")

    screens.connect_vault(hass, put)
    refused = await (await hass_client()).post("/api/console/screen/secret", json={"label": "Wi-Fi", "secret": SECRET})
    assert refused.status == 400 and await refused.json() == {"message": wording.SCREEN_FAILED}


# --- an app's own settings ------------------------------------------------------------------------------


@pytest.fixture
def app(hass):
    """An app with a few settings of the kinds a screen can draw, and an adapter that describes them."""
    entities = er.async_get(hass)
    made = {}
    for domain, key, state, has in (("select", "quality", "high", {"options": ["low", "high"]}), ("switch", "crossfade", "off", {}),
                                    ("number", "volume_limit", "70", {"min": 0, "max": 100, "step": 5, "unit_of_measurement": "%"}),
                                    ("text", "announce_name", "Kitchen", {"mode": "text"}), ("sensor", "quality", "ok", {})):
        entry = entities.async_get_or_create(domain, "music_assistant", f"{domain}-{key}", translation_key=key, entity_category=EntityCategory.CONFIG)
        hass.states.async_set(entry.entity_id, state, has)
        made[f"{domain}.{key}"] = entry.entity_id
    described = {"app": "music_assistant", "id": "sound", "title": "Music: sound", "fields": [
        {"match": {"platform": "music_assistant", "domain": "select", "translation_key": "quality"}, "say": "How good the sound is"},
        {"match": {"platform": "music_assistant", "domain": "switch", "translation_key": "crossfade"}, "say": "Blend one song into the next"},
        {"match": {"platform": "music_assistant", "domain": "number"}, "say": "Loudest it may go"},
        {"match": {"platform": "music_assistant", "domain": "text"}, "say": "What it calls this room"},
        {"match": {"platform": "music_assistant", "domain": "sensor"}, "say": "A reading, which is nothing to set"},
        {"match": {"platform": "music_assistant", "translation_key": "nothing_has_this"}, "say": "Something this house hasn't got"},
        {"match": {"platform": "music_assistant", "made_up": "x"}, "say": "A match this version doesn't know"},
    ]}
    screens.connect_apps(hass, lambda hass, name, page: described if name in ("music_assistant", "Music Assistant") else None)
    return made


async def test_an_apps_screen_is_the_adapters_plain_words_over_the_things_they_match(hass, console, app, hass_ws_client):
    token = screens.PATH.set(PATH_CHAT)
    try:
        picked = await screens.pick(hass, {"show": "app", "name": "Music Assistant"})
        assert (await screens.pick(hass, {"show": "app", "name": "Plex"})) == {"ok": False, "why": wording.SCREEN_NO_APPS}
    finally:
        screens.PATH.reset(token)
    assert picked["screen"] == {"show": "app", "app": "music_assistant", "page": "sound", "title": "Music: sound"}
    client = await hass_ws_client(hass)
    view = await _ws(client, type="console/screen/open", screen=picked["screen"])
    # What can't be drawn, or isn't there, is left out: no line that can't work.
    assert [(f["say"], f["kind"], f["value"]) for f in view["fields"]] == [
        ("How good the sound is", "select", "high"), ("Blend one song into the next", "switch", False),
        ("Loudest it may go", "number", "70"), ("What it calls this room", "text", "Kitchen")]
    assert view["fields"][0]["options"] == ["low", "high"] and (view["fields"][2]["min"], view["fields"][2]["max"], view["fields"][2]["unit"]) == (0, 100, "%")


async def test_setting_one_calls_the_things_own_action_as_the_person_who_tapped(hass, console, app, hass_ws_client, hass_admin_user):
    from pytest_homeassistant_custom_component.common import async_mock_service

    picked, turned, set_ = async_mock_service(hass, "select", "select_option"), async_mock_service(hass, "switch", "turn_on"), async_mock_service(hass, "number", "set_value")
    client, screen = await hass_ws_client(hass), {"show": "app", "app": "music_assistant", "page": "sound"}
    came = await _ws(client, type="console/screen/change", screen=screen, change={"entity": app["select.quality"], "value": "low"})
    assert came["ok"] and came["said"] == "How good the sound is: low." and picked[0].data == {"entity_id": app["select.quality"], "option": "low"}
    assert picked[0].context.user_id == hass_admin_user.id
    came = await _ws(client, type="console/screen/change", screen=screen, change={"entity": app["switch.crossfade"], "value": True})
    assert came["said"] == "Blend one song into the next: On." and len(turned) == 1
    came = await _ws(client, type="console/screen/change", screen=screen, change={"entity": app["number.volume_limit"], "value": "55"})
    assert came["said"] == "Loudest it may go: 55 %." and set_[0].data["value"] == 55.0
    # A value that isn't one of its choices, and a thing the screen doesn't show, are refused.
    assert (await _ws(client, type="console/screen/change", screen=screen, change={"entity": app["select.quality"], "value": "loudest"}))["ok"] is False
    assert (await _ws(client, type="console/screen/change", screen=screen, change={"entity": app["sensor.quality"], "value": "x"}))["said"] == wording.SCREEN_GONE
    assert len(picked) == 1


# --- connect asks in the chat ---------------------------------------------------------------------------


class Asking(config_entries.ConfigFlow):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="Pretend", data=user_input)
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("username"): str, vol.Required("password"): str}))


@pytest.fixture
def hue(hass):
    async def fine(hass, entry):
        return True

    mock_integration(hass, MockModule("hue", async_setup_entry=fine, async_unload_entry=fine))
    mock_platform(hass, "hue.config_flow", None)


async def test_connect_asks_in_the_chat_and_what_is_typed_there_reaches_no_model(hass, console, model, hue, hass_ws_client, hass_client, hass_admin_user):
    from pytest_homeassistant_custom_component.common import async_mock_service

    link(console)
    MockConfigEntry(domain="mobile_app", title="My phone", data={"device_name": "My phone", "user_id": hass_admin_user.id}).add_to_hass(hass)
    pushed = async_mock_service(hass, "notify", "mobile_app_my_phone")
    model.call_tool("console__connect", {"what": "hue"})
    model.say("It needs your sign-in: the question is right below. [[setup]]")
    with mock_config_flow("hue", Asking):
        _, events = await chat(hass, hass_ws_client, "could you get hue going so the hall lamp works from here")
        done = events[-1]
        screen = meta(events)["screen"]
        assert screen["show"] == "setup" and screen["domain"] == "hue" and screen["title"] == "Philips Hue" and screen["id"] in console.installer.setups
        assert done["reply"] == "It needs your sign-in: the question is right below." and "/console-home" not in done["reply"] and "](" not in done["reply"]
        told = model.calls[-1]["messages"][-1]["content"]
        assert "on the screen under your reply" in told and '"sent_to":[]' in told and "link" not in told
        assert pushed == []  # they're looking at it: nothing is sent to their phone as well

        # The card follows that setup and answers it over plain HTTP, exactly as the Add tab does.
        http = await hass_client()
        view = await (await http.post(f"/api/console/setup/{screen['id']}", json={"username": "sam@example.com", "password": SECRET})).json()
        await console.installer.settled(console.installer.setups[screen["id"]], 20)
    assert view["status"] in ("working", "done") and hass.config_entries.async_entries("hue")[0].data["password"] == SECRET
    assert SECRET not in json.dumps([call["messages"] for call in model.calls])


async def test_anywhere_else_connect_still_gives_its_link(hass, console, model, hue):
    with mock_config_flow("hue", Asking):
        got = await connect.start(hass, "hue", "someone")
    assert got["status"] == "needs_person" and got["link"].startswith("/console-home/add?setup=hue&at=") and "screen" not in got


# --- changing what's already here: options, signing in again, a new address -------------------------------


class Changing(config_entries.ConfigFlow):
    """Something already here that can be changed three ways."""

    VERSION = 1
    told: dict = {}

    @staticmethod
    def async_get_options_flow(entry):
        return Options()

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        if user_input is not None:
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=user_input)
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({vol.Required("password"): str}))

    async def async_step_reconfigure(self, user_input=None):
        if user_input is not None:
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data_updates=user_input)
        return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema({vol.Required("host", default=self._get_reconfigure_entry().data["host"]): str}))


class Options(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            Changing.told = user_input
            return self.async_create_entry(data=user_input)
        now = self.config_entry.options
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Required("scan", default=now.get("scan", 30)): int,
            vol.Optional("night", default=now.get("night", "22:00:00")): TimeSelector(),
            vol.Optional("only", default=now.get("only", [])): EntitySelector(EntitySelectorConfig(domain="light", multiple=True)),
            vol.Optional("room"): AreaSelector(),
            vol.Optional("names", default=["Hall", "Porch"]): TextSelector(TextSelectorConfig(multiple=True)),
            vol.Required("kind", default="bridge"): ConstantSelector(ConstantSelectorConfig(value="bridge", label="Bridge")),
            vol.Required("advanced"): section(vol.Schema({vol.Required("retries", default=3): int, vol.Optional("note"): str}), {"collapsed": True}),
        }))


WORDS = {
    "component.hue.options.step.init.title": "How often to look",
    "component.hue.options.step.init.data.scan": "Seconds between looks",
    "component.hue.options.step.init.sections.advanced.name": "For the curious",
    "component.hue.options.step.init.sections.advanced.data.retries": "Tries before giving up",
    "component.hue.config.step.reauth_confirm.data.password": "Password",
}


@pytest.fixture
def here(hass, hue, lamps, monkeypatch):
    """Hue, already set up, with options, a sign-in and an address that can each be changed."""
    async def words(hass, language, category, integrations=None, config_flow=None):
        return {k: v for k, v in WORDS.items() if f".{category}." in k}

    monkeypatch.setattr("custom_components.console.installer.async_get_translations", words)
    entry = hass.config_entries.async_entries("hue")[0]
    hass.config_entries.async_update_entry(entry, data={"host": "bridge.local", "password": "old"}, options={"scan": 45})
    with mock_config_flow("hue", Changing):
        yield entry


async def test_options_are_asked_in_consoles_look_with_what_is_there_now_and_no_model_has_a_say(hass, console, model, here, hass_ws_client, hass_client):
    link(console)
    client, http = await hass_ws_client(hass), await hass_client()
    opened = await _ws(client, type="console/screen/open", screen={"show": "options", "entry": here.entry_id, "how": "options"})
    assert opened["show"] == "setup" and opened["title"] == "Philips Hue: settings"
    setup = console.installer.setups[opened["setup"]["id"]]
    await console.installer.settled(setup, 20)
    ask_ = setup.view()["ask"]
    assert setup.status == "yours" and ask_["kind"] == "fields" and ask_["title"] == "How often to look" and model.calls == []
    fields = {f["name"]: f for f in ask_["fields"]}
    assert list(fields) == ["scan", "night", "only", "room", "names", "advanced.retries", "advanced.note"]  # the constant is Console's to send
    assert (fields["scan"]["label"], fields["scan"]["value"], fields["scan"]["kind"]) == ("Seconds between looks", 45, "number")
    assert (fields["night"]["kind"], fields["night"]["value"]) == ("time", "22:00:00")
    lights = {o["label"]: o["value"] for o in fields["only"]["options"]}
    assert fields["only"]["kind"] == "many" and set(lights) >= {"Bedroom lamp", "Kitchen lamp"} and all(v.startswith("light.") for v in lights.values())  # the house's own things, by name
    assert [o["label"] for o in fields["room"]["options"]] == ["Bedroom", "Kitchen"] and fields["room"]["kind"] == "select"
    assert (fields["names"]["kind"], fields["names"]["value"]) == ("lines", "Hall\nPorch")
    assert (fields["advanced.retries"]["label"], fields["advanced.retries"]["group"], fields["advanced.retries"]["value"]) == ("Tries before giving up", "For the curious", 3)

    kitchen = ar.async_get(hass).async_get_area_by_name("Kitchen").id
    await http.post(f"/api/console/setup/{setup.id}", json={"scan": "60", "night": "23:30", "only": [lights["Kitchen lamp"]], "room": kitchen,
                                                           "names": "Hall\n Stairs \n", "advanced.retries": "5"})
    await console.installer.settled(setup, 20)
    assert setup.status == "done" and setup.result["says"] == "Saved Philips Hue's settings." and setup.view()["how"] == "options"
    assert Changing.told == {"scan": 60, "night": "23:30", "only": [lights["Kitchen lamp"]], "room": kitchen, "names": ["Hall", "Stairs"],
                             "kind": "bridge", "advanced": {"retries": 5}}
    assert here.options["scan"] == 60 and model.calls == []
    # Done isn't "take it out again" for something that was only changed.
    assert await console.installer.remove(setup.id) is False and hass.config_entries.async_get_entry(here.entry_id)


async def test_signing_in_again_and_a_new_address_are_walked_the_same_way(hass, console, model, here, hass_ws_client, hass_client):
    client, http = await hass_ws_client(hass), await hass_client()
    for how, typed, says in (("reauth", {"password": SECRET}, "Philips Hue is signed in again."), ("reconfigure", {"host": "bridge-2.local"}, "Philips Hue is reconnected.")):
        opened = await _ws(client, type="console/screen/open", screen={"show": "options", "entry": here.entry_id, "how": how})
        setup = console.installer.setups[opened["setup"]["id"]]
        await console.installer.settled(setup, 20)
        assert setup.status == "yours" and setup.ask["kind"] == "fields", setup.view()
        if how == "reconfigure":
            assert setup.ask["fields"][0]["value"] == "bridge.local"  # where it is now, to change
        else:
            assert setup.ask["secret"] is True and "value" not in setup.ask["fields"][0]  # never the old password
        await http.post(f"/api/console/setup/{setup.id}", json=typed)
        await console.installer.settled(setup, 20)
        assert (setup.status, setup.result["says"]) == ("done", says)
    assert here.data == {"host": "bridge-2.local", "password": SECRET} and model.calls == []
    assert len(hass.config_entries.async_entries("hue")) == 1


async def test_closing_a_change_halfway_leaves_it_as_it_was(hass, console, here, hass_ws_client):
    client = await hass_ws_client(hass)
    opened = await _ws(client, type="console/screen/open", screen={"show": "options", "entry": here.entry_id, "how": "options"})
    setup = console.installer.setups[opened["setup"]["id"]]
    await console.installer.settled(setup, 20)
    assert len(hass.config_entries.options.async_progress()) == 1
    await _ws(client, type="console/setup/stop", setup_id=setup.id)
    assert hass.config_entries.options.async_progress() == [] and here.options == {"scan": 45}


async def test_the_tool_finds_what_to_change_by_its_name_and_says_when_it_has_nothing_of_that_kind(hass, console, here):
    token = screens.PATH.set(PATH_CHAT)
    try:
        with mock_config_flow("hue", Changing):
            for name in ("Philips Hue", "hue", "lamp"):  # its own name, its brand, a device it brought
                picked = await screens.pick(hass, {"show": "options", "name": name, "room": "Kitchen"})
                assert picked["screen"] == {"show": "options", "entry": here.entry_id, "how": "options", "title": "Philips Hue: settings"}, name
            assert (await screens.pick(hass, {"show": "options", "name": "hue", "change": "sign_in"}))["screen"]["how"] == "reauth"
        plain = MockConfigEntry(domain="wiz", title="WiZ bulb")
        plain.add_to_hass(hass)
        assert (await screens.pick(hass, {"show": "options", "name": "WiZ bulb"})) == {"ok": False, "why": "WiZ bulb has no settings of its own to change."}
        assert "Nothing called Sonos is set up" in (await screens.pick(hass, {"show": "options", "name": "Sonos"}))["why"]
    finally:
        screens.PATH.reset(token)


class Undrawable(config_entries.ConfigFlow):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("payload"): ObjectSelector()}))


async def test_what_truly_cannot_be_drawn_says_so_and_offers_to_skip_it(hass, console, model, hue):
    with mock_config_flow("hue", Undrawable):
        setup = await console.installer.start("hue", "someone", "en")
        await console.installer.settled(setup, 20)
    assert setup.status == "stopped" and setup.result["skip"] is True
    assert "a part I can't show here yet (a page of settings written out by hand)" in setup.result["why"] and "Nothing was changed" in setup.result["why"]
    assert "link" not in setup.result and "Home Assistant" not in setup.result["why"], "nobody is sent there to finish it"


def test_nothing_of_console_sends_a_person_to_home_assistants_own_setup_windows():
    ours = Path(screens.__file__).parent
    for file in [*ours.glob("*.py"), *ours.glob("www/*.js")]:
        assert "/config/integrations" not in file.read_text(), file.name
