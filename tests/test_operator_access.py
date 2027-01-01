"""The operator's switch for a house (state.operator_says; console-home protocol/operator-access.md): off takes the agent
and the cloud away whatever the household chose, nobody here can undo it, and on brings back what they had chosen."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import re
import time

import pytest

from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.console import features, openrouter, preferences, state as state_module, wording

from .conftest import ask
from .test_relay_api import HANDOVER
from .test_stop import LONG, Card, Thinking

CONFIG, ACCESS = "/api/console/relay/config", "/api/console/relay/access"
OFF = {"operator_access": "off", "inference": None, "site": "https://console.example"}
TOKENS = {"token": "t.x.y", "expires_at": "2099-01-01T00:00:00+00:00"}
ON = HANDOVER | {"operator_access": "on", "site": "https://console.example", "browser": TOKENS, "vault": TOKENS, "search": TOKENS}


async def say(client, body: dict) -> dict:
    answer = await client.post(CONFIG, json=body)
    assert answer.status == 200, await answer.text()
    return await answer.json()


@pytest.fixture
async def relay(hass, console, hass_client, aioclient_mock):
    """Console's site, with a working house: what it hands over goes in as the relay would send it."""
    for method in ("get", "post", "put", "delete"):  # the vault and the adapters look in on the site as the house starts
        getattr(aioclient_mock, method)(re.compile(r"https://console\.example/.*"), status=503)
    client = await hass_client()
    await say(client, ON)
    assert console.cloud_state() == "ok"
    return client


async def flip(hass, entity_id: str, on: bool) -> None:
    await hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()


async def test_off_takes_the_key_every_token_and_the_agent_and_leaves_the_house(hass, console, relay, model, lights_off):
    report = await say(relay, OFF)
    await hass.async_block_till_done()
    assert report["operator_access"] == "off" and report["cloud_agent"] == "operator_off"
    assert console.key() is None
    assert [console.data.get(kept) for kept in ("inference", "browser", "vault", "search", "adapters", "phone", "agent")] == [None] * 7
    sensor = hass.states.get("sensor.console_cloud_agent")
    assert sensor.state == "operator_off" and sensor.attributes["banner"] == wording.OPERATOR_OFF
    assert sensor.attributes["banner_kind"] == "off" and sensor.attributes["turned_off"] == wording.OPERATOR_SWITCH
    assert await ask(hass, "what should I automate next in this house") == wording.OPERATOR_OFF_REPLY
    assert model.calls == []
    await ask(hass, "turn off the kitchen light")  # the house itself goes on
    assert len(lights_off) == 1


async def test_what_the_household_had_chosen_comes_back(hass, console, relay):
    """AI off and the web search off before; the operator's off and on change neither, in any order."""
    await flip(hass, "switch.console_ai", False)
    features.set_on(console, "search", False)
    before = {key: features.is_on(console, key) for key in features.BY_KEY}
    await say(relay, OFF)
    assert {key for key in features.BY_KEY if features.is_on(console, key)} <= {features.CHIPS}
    assert hass.states.get("switch.console_ai").state == "off"
    await say(relay, ON)
    await hass.async_block_till_done()
    assert {key: features.is_on(console, key) for key in features.BY_KEY} == before
    assert hass.states.get("switch.console_ai").state == "off"
    assert hass.states.get("switch.console_cloud_access").state == "on" and console.cloud_state() == "ai_off"
    await flip(hass, "switch.console_ai", True)
    assert console.cloud_state() == "ok"


async def test_the_households_switches_do_nothing_and_show_off_with_the_note(hass, console, relay, hass_ws_client):
    await say(relay, OFF)
    assert (await relay.get(ACCESS)).status == 200  # a hub that knows this is here, so the switch may read off
    await hass.async_block_till_done()
    for entity_id in ("switch.console_cloud_access", "switch.console_ai"):
        shown = hass.states.get(entity_id)
        assert shown.state == "off" and shown.attributes["note"] == wording.OPERATOR_SWITCH
        for on in (True, False):
            with pytest.raises(ServiceValidationError, match="Turned off by Console's operator"):
                await flip(hass, entity_id, on)
    console.data["harness"] = "cloud"  # sharing how requests go is there only in such a house
    await flip(hass, "switch.console_share_requests", False)
    assert console.chosen("traces") is False
    for key in ("updates", "metrics", "traces"):  # a yes of their own, which they can take back at any time
        console.set_switch(key, False)
        assert console.switch(key) is False
        console.set_switch(key, True)
    ws = await hass_ws_client(hass)
    asks = [
        *({"type": "console/features/set", "feature": key, "on": True} for key in features.BY_KEY if key != features.CHIPS),
        {"type": "console/suggestions/set", "on": True},
        {"type": "console/settings/set", "setting": "thinking", "value": "more"},
    ]
    for n, message in enumerate(asks, 1):
        await ws.send_json({"id": n, **message})
        answer = await ws.receive_json()
        assert not answer["success"] and answer["error"]["message"] == wording.OPERATOR_SWITCH, message
    with pytest.raises(preferences.Refused, match="Turned off by Console's operator"):
        preferences.change(console, "thinking", "more")
    await ws.send_json({"id": 90, "type": "console/status"})
    status = (await ws.receive_json())["result"]
    assert status["turned_off"] == wording.OPERATOR_SWITCH and status["banner"]["text"] == wording.OPERATOR_OFF
    assert status["switches"]["cloud"] is False and status["switches"]["ai"] is False
    await ws.send_json({"id": 91, "type": "console/features"})
    listed = (await ws.receive_json())["result"]
    assert listed["turned_off"] == wording.OPERATOR_SWITCH and not any(row["on"] for row in listed["features"] if row["key"] != features.CHIPS)
    # None of it reached what they had chosen, and the relay hears that, not the operator's own word, as theirs.
    report = await (await relay.get("/api/console/relay/status")).json()
    assert report["operator_access"] == "off" and report["switches"] == {"cloud": True, "ai": True, "updates": True, "metrics": True}


async def test_no_agent_here_gets_the_houses_tools(hass, console, relay):
    """Another AI on this box, and one that had its tools in hand already."""
    context = llm.LLMContext(platform="mcp_server", context=Context(), language="en", assistant="conversation", device_id=None)
    had = await llm.async_get_api(hass, "assist", context)
    await say(relay, OFF)
    for api in llm.async_get_apis(hass):
        with pytest.raises(HomeAssistantError, match="operator turned off AI"):
            await llm.async_get_api(hass, api.id, context)
    with pytest.raises(HomeAssistantError, match="operator turned off AI"):
        await had.async_call_tool(llm.ToolInput(tool_name=had.tools[0].name, tool_args={}))
    await say(relay, ON)
    assert (await llm.async_get_api(hass, "assist", context)).tools


async def test_what_is_running_ends_at_once(hass, console, relay, model, hass_ws_client, monkeypatch):
    async def free(*_):
        return 0.0

    monkeypatch.setattr(openrouter, "cost_of", free)
    thinking, card = Thinking(model, monkeypatch), Card(await hass_ws_client(hass))
    await card.say(LONG)
    await thinking.entered.wait()
    told = []  # a browser that is really open is in test_browse.py (test_switching_it_off_closes_what_is_open)
    monkeypatch.setattr(console.browsers, "switched", lambda: told.append("browsers"))
    monkeypatch.setattr(console.phones, "switched", lambda: told.append("phones"))
    started = time.monotonic()
    await say(relay, OFF)
    async with asyncio.timeout(3):
        await card.until("done")
    await hass.async_block_till_done()
    assert thinking.cut == 1 and time.monotonic() - started < 3
    assert told == ["browsers", "phones"] and not console.tasks.running
    assert await ask(hass, "what should I automate next in this house") == wording.OPERATOR_OFF_REPLY


async def test_it_holds_through_a_restart_an_erase_and_a_relay_that_forgot(hass, console, relay):
    await say(relay, OFF)
    again = type(console)(hass)  # written down before the relay was answered
    await again.async_load()
    assert again.turned_off and again.key() is None and again.chosen("cloud")
    await say(relay, {k: v for k, v in ON.items() if k != "operator_access"})  # a relay rolled back to before this
    assert console.turned_off and console.key() is None
    await console.async_erase()
    assert console.turned_off and console.chosen("cloud") and console.chosen("ai")
    again = type(console)(hass)
    await again.async_load()
    assert again.turned_off
    await say(relay, ON)
    assert not console.turned_off and console.cloud_state() == "ok"
    again = type(console)(hass)
    await again.async_load()
    assert not again.turned_off


async def test_an_erased_house_hears_the_operator_too(hass, console, relay):
    console.data["unlinked"] = True
    await say(relay, OFF)
    assert console.turned_off
    assert (await relay.post(CONFIG, json=ON)).status == 409  # on again, and still waiting for someone here to connect it
    assert not console.turned_off and console.key() is None


async def test_the_households_own_off_keeps_the_relay_out_as_before(hass, console, relay):
    await flip(hass, "switch.console_cloud_access", False)
    assert (await relay.post(CONFIG, json=OFF)).status == 423 and not console.turned_off
    assert await (await relay.get(ACCESS)).json() == {"cloud": False, "operator": "on"}
    assert hass.states.get("switch.console_cloud_access").state == "off"  # which every hub takes as: leave


async def test_the_hub_is_told_whose_switch_is_off(hass, console, relay, hass_client, hass_read_only_access_token, monkeypatch):
    """An older hub hangs up on `off` in the cloud switch, and then nobody could turn it on again. So that one entity
    reads off only while a hub that asks the newer question is here."""
    assert await (await relay.get(ACCESS)).json() == {"cloud": True, "operator": "on"}
    monkeypatch.setattr(console, "_hub_asked", None)
    await say(relay, OFF)
    await hass.async_block_till_done()
    assert hass.states.get("switch.console_cloud_access").state == "unavailable"
    assert hass.states.get("switch.console_ai").state == "off"
    assert await (await relay.get(ACCESS)).json() == {"cloud": True, "operator": "off"}
    await hass.async_block_till_done()
    assert hass.states.get("switch.console_cloud_access").state == "off"
    monkeypatch.setattr(console, "_hub_asked", time.monotonic() - state_module.HUB_ASKS_S - 1)  # it went back to an older one
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert hass.states.get("switch.console_cloud_access").state == "unavailable"
    await say(relay, ON)
    await hass.async_block_till_done()
    assert hass.states.get("switch.console_cloud_access").state == "on"
    assert (await (await hass_client(hass_read_only_access_token)).get(ACCESS)).status == 403


async def test_only_the_relay_can_say_it(hass, console, relay, hass_client, hass_client_no_auth, hass_read_only_access_token):
    for client, status in ((await hass_client_no_auth(), 401), (await hass_client(hass_read_only_access_token), 403)):
        assert (await client.post(CONFIG, json=OFF)).status == status and not console.turned_off
    await say(relay, OFF)
    for client, status in ((await hass_client_no_auth(), 401), (await hass_client(hass_read_only_access_token), 403)):
        assert (await client.post(CONFIG, json=ON)).status == status and console.turned_off


async def test_updates_from_the_site_still_work_and_signing_in_from_outside_doesnt(hass, console, relay, hass_admin_user, monkeypatch):
    from custom_components.console import relay_api

    ran = []

    async def store():
        ran.append(True)
        return {"ok": True}

    monkeypatch.setattr(console.offers, "store", store)
    monkeypatch.setattr(relay_api, "_owner_login", lambda _request: object())
    await say(relay, OFF)
    assert (await relay.post("/api/console/relay/update", json={})).status == 200 and ran == [True]
    for path in ("allow", "link"):
        refused = await relay.post(f"/api/console/relay/{path}", json={"person": "a" * 32, "has_one": True})
        assert refused.status == 423 and (await refused.json())["message"] == wording.OPERATOR_OFF


async def test_updates_are_still_offered_and_still_need_the_households_yes(hass, console, relay, hass_ws_client):
    await say(relay, OFF)
    offer = {"release": 7, "versions": {"console": "99.0.0"}, "behind": ["console"], "notes": ""}
    assert (await relay.post("/api/console/relay/offer", json=offer)).status == 200
    report = await (await relay.get("/api/console/relay/status")).json()
    assert report["offer"]["release"] == 7 and report["offer"]["answer"] is None
    console.data["site_sign_in"] = None  # the site can't answer; this is someone in the house
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/update/answer", "kind": "release", "asked_at": report["offer"]["asked_at"], "answer": "now"})
    assert (await ws.receive_json())["success"]
    assert (await (await relay.get("/api/console/relay/status")).json())["offer"]["answer"] == "now"
    console.data["switches"]["cloud"] = False  # their own off: then nothing is offered
    assert (await relay.post("/api/console/relay/offer", json=offer | {"release": 8})).status == 423
