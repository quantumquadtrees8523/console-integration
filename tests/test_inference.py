"""Whose key the agent runs on (inference.py, CON-96): none on the Free plan, unless the house has its own OpenRouter
key, and on Console's key only while Console's site can be reached."""

from __future__ import annotations

import logging

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.console import alerts, harness, inference, openrouter, voice, wording
from custom_components.console.const import OPENROUTER_URL

from .conftest import ask, link
from .test_harness import chat, hand_over, relay  # noqa: F401 (a fixture)

QUESTION = "what should I automate next in this house"
SECRET = "sk-or-v1-this-houses-own-key"
FREE = {"plan": {"tier": "free", "tier_name": "Free", "cap_usd": 0.0, "ai": False, "next": {"name": "Standard", "price": "$6.50 a month"}, "contact": "Sam"}, "over": True, "site": "https://console.example"}
ORDINARY = {"data": {"label": "sk-or-...", "is_management_key": False, "limit_remaining": None}}
KEY = f"{OPENROUTER_URL}/key"


def free(console) -> None:
    console.apply_relay_config(dict(FREE))


async def post(client, **body):
    return await client.post("/api/console/own_key", json=body)


@pytest.fixture
async def own(hass, console, hass_client, aioclient_mock):
    """A house on the Free plan that has put in a key of its own."""
    free(console)
    aioclient_mock.get(KEY, json=ORDINARY)
    client = await hass_client()
    assert (await post(client, do="add", key=f"  {SECRET}\n")).status == 200
    return client


async def test_the_free_plan_has_no_ai_and_plain_commands_still_work(hass, console, model, lights_off, consoles_site):
    link(console)
    free(console)
    assert console.cloud_state() == "free_plan" and console.key() is None
    assert console.data["inference"] is None  # the key from the plan it had is gone at once, not when it runs out
    assert await ask(hass, QUESTION) == wording.FREE_PLAN_REPLY
    await ask(hass, "turn off the kitchen light")
    assert len(lights_off) == 1 and model.calls == [] and consoles_site.asked == 0
    assert voice.refused(console) == wording.CALL_FREE_PLAN
    # "over" is for a box from before there was a plan without AI: nobody here is told that an allowance ran out.
    assert console.used == 0 and hass.states.get("sensor.console_cloud_agent").attributes["banner"] is None
    alerts.UsageAlerts(hass, console).check()
    assert not console.data["alerts"]["levels"]


@pytest.mark.parametrize(("plan", "has"), [({"cap_usd": 1.0}, True), ({"cap_usd": 0.0}, False), ({"cap_usd": 0.0, "ai": True}, True), ({"cap_usd": 2.0, "ai": False}, False)])
async def test_a_relay_from_before_it_said_so_is_taken_by_the_allowance(hass, console, plan, has):
    console.apply_relay_config({"plan": {"tier": "free", "tier_name": "Free"} | plan})
    assert console.plan_has_ai is has


async def test_the_houses_own_key_runs_the_agent_without_consoles_site(hass, console, model, own, consoles_site, hass_storage, caplog, hass_ws_client):
    caplog.set_level(logging.DEBUG)
    consoles_site.up = False
    assert console.cloud_state() == "ok" and harness.link(console) is None
    model.say("Try the hallway lights at sunset. [[other]]")
    assert await ask(hass, QUESTION) == "Try the hallway lights at sunset."
    assert model.calls[0]["key"] == SECRET and consoles_site.asked == 0
    # What it costs is the key's owner's: counted apart, and never toward an allowance the house may have later.
    assert console.month()["own_usd"] == model.cost == console.shown_usd and console.spend_usd == 0
    assert console.summary()["spend_usd"] == 0
    # The key itself is in the sealed vault and nowhere else.
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/status"})
    got = (await ws.receive_json())["result"]
    assert got["own_key"]["on"] is True and got["plan"]["ai"] is False
    await console.async_save_now()
    for shown in (str(got), str(hass_storage["console"]), str(console.data), str(console.vault.listing()), caplog.text):
        assert SECRET not in shown
    assert wording.OWN_KEY_LABEL in str(console.vault.listing())


async def test_on_a_paid_plan_consoles_key_is_used_and_the_houses_own_waits(hass, console, model, own):
    link(console, cap=2.0, ai=True)
    assert console.key()["key"] == "test-key" and console.own_key() is None
    free(console)
    assert console.key()["key"] == SECRET


async def test_the_houses_own_key_never_goes_to_the_relay(hass, console, own):
    hand = {"harness": "cloud", "agent": {"token": "t", "expires_at": "2099-01-01T00:00:00+00:00"}}
    console.apply_relay_config(FREE | hand)
    assert console.key()["key"] == SECRET and harness.link(console) is None


@pytest.mark.parametrize(("answer", "words"), [
    ({"status": 401, "json": {}}, wording.OWN_KEY_WRONG),
    ({"json": {"data": {"is_management_key": True}}}, wording.OWN_KEY_MANAGES),
    ({"status": 500, "json": {}}, wording.OWN_KEY_UNCHECKED),
    ({"exc": TimeoutError()}, wording.OWN_KEY_UNCHECKED),
])  # fmt: skip
async def test_a_key_openrouter_wont_take_is_not_kept(hass, console, hass_client, aioclient_mock, answer, words):
    free(console)
    aioclient_mock.get(KEY, **answer)
    said = await post(await hass_client(), do="add", key=SECRET)
    assert said.status == 400 and (await said.json())["message"] == words
    assert console.data["own_key"] is None and console.vault.rows() == []


async def test_a_new_key_takes_the_old_ones_place_and_removing_it_leaves_nothing(hass, console, own):
    assert (await post(own, do="add", key=SECRET + "-2")).status == 200
    assert len(console.vault.rows()) == 1 and console.key()["key"] == SECRET + "-2"
    assert (await post(own, do="remove")).status == 200
    assert console.vault.rows() == [] and console.key() is None and console.cloud_state() == "free_plan"


async def test_forgotten_in_the_keys_tab_it_is_gone_here_too(hass, console, own):
    await console.vault.forget(console.data["own_key"])
    assert console.cloud_state() == "free_plan" and console.key() is None


async def test_only_an_administrator_adds_or_removes_it(hass, console, own, hass_client, hass_read_only_access_token):
    theirs = await hass_client(hass_read_only_access_token)
    assert (await post(theirs, do="remove")).status == 403 and (await post(theirs, do="add", key="sk-or-x")).status == 403
    assert console.key()["key"] == SECRET
    assert (await post(own, do="dance")).status == 400 and (await post(own, do="add", key="two\nlines")).status == 400


async def test_the_off_switches_stop_it_as_well(hass, console, own):
    console.set_switch("ai", False)
    assert console.cloud_state() == "ai_off"


async def test_out_of_credit_is_said_as_the_keys_and_the_next_request_tries_again(hass, console, model, own):
    model.fail(openrouter.LimitReached("402"))
    assert await ask(hass, QUESTION) == wording.OWN_KEY_LIMIT_REPLY
    assert console.data["limit_hit"] is None and console.cloud_state() == "ok"
    model.fail(openrouter.KeyRejected("401"))
    assert await ask(hass, QUESTION) == wording.OWN_KEY_REJECTED_REPLY


async def test_what_comes_through_consoles_site_is_said_to_need_a_plan(hass, console, own, hass_admin_user):
    assert await console.search.why_not(hass_admin_user.id) == wording.SEARCH_PAID
    assert await console.browsers.why_not(hass_admin_user.id) == wording.BROWSER_PAID


# --- no AI while Console's site can't be reached ------------------------------------------------------


async def test_without_consoles_site_its_key_is_not_used(hass, console, model, lights_off, consoles_site, monkeypatch):
    """Owner, 2027-01-01: "we'll say no ai when the cloud is not present"."""
    link(console)
    console.data["site"] = "https://console.example"
    consoles_site.up = False
    assert console.key() is not None  # there is one, good for hours yet
    assert await ask(hass, QUESTION) == wording.NOT_LINKED_REPLY
    with pytest.raises(inference.Away):
        await inference.key(hass, console)
    with pytest.raises(openrouter.KeyRejected):
        await voice.hear(hass, b"")
    assert (await console.suggestions.run(force=True))["why"] == "cloud agent out of reach"
    assert model.calls == [] and consoles_site.asked == 1  # asked once: a no is good for a few seconds
    await ask(hass, "turn off the kitchen light")
    assert len(lights_off) == 1

    consoles_site.up = True
    monkeypatch.setattr(inference, "AWAY_S", 0)
    model.say("Start with the hallway. [[other]]")
    model.say("Then the porch. [[other]]")
    assert await ask(hass, QUESTION) == "Start with the hallway."  # and back by itself
    assert await ask(hass, QUESTION) == "Then the porch." and consoles_site.asked == 2  # a yes is good for a minute


async def test_in_the_cloud_harness_no_socket_and_no_site_means_no_ai(hass, console, model, relay, hass_ws_client, consoles_site):  # noqa: F811
    relay.refuse = 502
    consoles_site.up = False
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert events[-1]["reply"] == wording.NOT_LINKED_REPLY and model.calls == [] and relay.knocks == 1


@pytest.mark.parametrize(("status", "body", "here"), [(200, {"ok": True}, True), (502, {"ok": True}, False), (200, "<html>Sign in to this Wi-Fi</html>", False), (200, {"ok": False}, False)])
async def test_only_the_relay_saying_its_well_counts(socket_enabled, hass, status, body, here):
    async def health(_request: web.Request) -> web.Response:
        return web.Response(status=status, text=body) if isinstance(body, str) else web.json_response(body, status=status)

    app = web.Application()
    app.router.add_get("/health", health)
    server = TestServer(app)
    await server.start_server()
    site = str(server.make_url("")).rstrip("/")
    try:
        assert await ANSWERS(hass, site) is here
    finally:
        await server.close()
    assert await ANSWERS(hass, site) is False  # nothing there at all


ANSWERS = inference._answers  # noqa: SLF001 (before conftest puts its stand-in there)
