"""Sharing your own chats with Console's operator (sharing.py): only what the person agreed to, only theirs, and never in
the way of a reply."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json

import aiohttp
import pytest

from homeassistant.components import conversation
from homeassistant.core import Context
from homeassistant.helpers import llm

from custom_components.console import browse, openrouter, sharing, toolbox, tools, wipe, wording
from custom_components.console.const import DOMAIN
from custom_components.console.status import status

from .conftest import ask, link
from .test_chat import chat
from .test_kill_switches import turn as switch

SITE = "https://console.example"
TRACES = f"{SITE}/_console/traces"
ODD = "is anything odd going on in the garden tonight, and should I go and have a look at it"


@pytest.fixture
async def house(hass, console, aioclient_mock):
    """A house whose relay takes shared chats."""
    link(console)
    console.data["site"] = SITE
    console.data["traces"] = {"token": "traces-token", "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()}
    aioclient_mock.post(TRACES, json={"ok": True})
    return console


async def _asks(client, **command) -> dict:
    chat.n = getattr(chat, "n", 100) + 1  # the same count `chat` uses: a connection's ids only go up
    await client.send_json({"id": chat.n, **command})
    return await client.receive_json()


async def wants(client, on: bool) -> dict:
    return await _asks(client, type="console/profile/share", on=on)


async def part(client) -> dict | None:
    return (await _asks(client, type="console/profile"))["result"]["sharing"]


async def sent(hass, mock) -> list[dict]:
    await hass.async_block_till_done(wait_background_tasks=True)
    return [json.loads(body) for _, url, body, _ in mock.mock_calls if str(url) == TRACES]


async def test_nothing_is_shared_until_the_person_turns_it_on_and_then_the_whole_request_is(hass, house, model, lights_off, hass_ws_client, aioclient_mock):
    client = await hass_ws_client(hass)
    offered = await part(client)
    assert offered["on"] is False and (offered["about"], offered["ask"]) == (wording.SHARING_OFF, wording.SHARING_ASK)
    model.say("All quiet. [[status]]")
    await chat(hass, hass_ws_client, ODD, client)
    assert await sent(hass, aioclient_mock) == []

    assert (await wants(client, True))["result"] == {"on": True} and (await part(client))["about"] == wording.SHARING_ON
    model.call_tool("assist__intent__HassTurnOff", {"name": "Kitchen light"})
    model.say("Nothing odd, and the kitchen light is off. [[control]]")
    answer, _ = await chat(hass, hass_ws_client, ODD, client)
    [trace] = await sent(hass, aioclient_mock)
    assert aioclient_mock.mock_calls[-1][3]["Authorization"] == "Bearer traces-token"
    assert set(trace) == {"v", "id", "chat", "at", "ms", "asked", "reply", "route", "console", "steps"}
    assert trace["asked"] == ODD and trace["reply"] == "Nothing odd, and the kitchen light is off."
    assert trace["chat"] == answer["thread_id"] and trace["route"]
    first, tool, last = trace["steps"]
    assert [step["kind"] for step in trace["steps"]] == ["model", "tool", "model"]
    assert first["messages"] == json.loads(json.dumps(model.calls[-2]["messages"])) and first["stats"]["cost_usd"] == 0.001
    assert "assist__intent__HassTurnOff" in first["tools"] and first["answer"]["tool_calls"] and first["error"] is None
    assert tool["name"] == "assist__intent__HassTurnOff" and tool["args"] == {"name": "Kitchen light"} and not tool["failed"]
    assert last["answer"]["content"].startswith("Nothing odd") and first["at"] <= tool["at"] <= last["at"]
    assert "test-key" not in json.dumps(trace)  # the model provider's key

    assert (await wants(client, False))["result"] == {"on": False}
    model.say("Still quiet. [[status]]")
    await chat(hass, hass_ws_client, ODD, client)
    assert len(await sent(hass, aioclient_mock)) == 1


async def test_only_their_own_typed_chats_are(hass, house, model, hass_ws_client, hass_admin_user, aioclient_mock):
    client = await hass_ws_client(hass)
    other = await hass.auth.async_create_user("Someone else", group_ids=["system-admin"])
    await house.sharing.choose(other.id, True)
    model.say("All quiet. [[status]]")
    await chat(hass, hass_ws_client, ODD, client)  # somebody else shares theirs: this isn't theirs
    await wants(client, True)
    for _ in range(3):
        model.say("All quiet. [[status]]")
    await chat(hass, hass_ws_client, ODD, client, spoken=True)  # a call, by the chat
    await ask(hass, ODD, Context(user_id=hass_admin_user.id))  # Assist in the app
    await ask(hass, ODD)  # an automation
    assert await sent(hass, aioclient_mock) == [] and model.script == []


async def test_only_someone_who_manages_the_house_can(hass, house, model, hass_ws_client, hass_admin_user, hass_read_only_access_token, aioclient_mock):
    member = await hass_ws_client(hass, hass_read_only_access_token)
    assert await part(member) is None
    refused = await wants(member, True)
    assert refused["error"] == {"code": "refused", "message": wording.SHARING_NOT_YOURS} and house.data["sharing"] == {}
    assert (await wants(member, False))["success"]

    client = await hass_ws_client(hass)
    await wants(client, True)
    hass_admin_user.groups = [await hass.auth.async_get_group("system-users")]  # they don't any more
    hass_admin_user.invalidate_cache()
    model.say("All quiet. [[status]]")
    await chat(hass, hass_ws_client, ODD, client)
    assert await sent(hass, aioclient_mock) == []


async def test_a_guest_never_can(hass, house, hass_admin_user, monkeypatch):
    monkeypatch.setattr(house.logins, "is_guest", lambda user_id: True)
    with pytest.raises(sharing.Refused):
        await house.sharing.choose(hass_admin_user.id, True)
    assert await house.sharing.page(hass_admin_user.id) is None


async def test_it_is_only_offered_where_there_is_somewhere_to_send_it(hass, house, hass_ws_client):
    client = await hass_ws_client(hass)
    house.data["traces"] = None
    assert await part(client) is None
    assert (await wants(client, True))["error"]["message"] == wording.SHARING_NOWHERE
    house.data["sharing"] = {"someone": True}
    assert await part(client) is None


@pytest.mark.parametrize("how", ["cloud off", "erased", "token ran out"])
async def test_what_stops_it(hass, house, model, hass_ws_client, hass_admin_user, aioclient_mock, how):
    client = await hass_ws_client(hass)
    await wants(client, True)
    if how == "cloud off":
        await switch(hass, "switch.console_cloud_access", False)
    elif how == "erased":
        await wipe.erase_data(hass, wipe.WORDS_DATA)
        assert hass.data[DOMAIN].data["sharing"] == {}
        link(house)
        house.data["site"], house.data["traces"] = SITE, {"token": "t", "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()}
    else:
        house.data["traces"]["expires_at"] = datetime.now(UTC).isoformat()
    model.say("All quiet. [[status]]")
    await chat(hass, hass_ws_client, ODD, client)
    assert await sent(hass, aioclient_mock) == []
    if how != "erased":
        assert (await part(client))["on"] is True  # still theirs to turn off
        assert (await wants(client, False))["success"] and house.data["sharing"] == {}


async def test_turning_it_off_while_a_request_runs_keeps_that_one_here(hass, house, model, hass_admin_user, aioclient_mock):
    await house.sharing.choose(hass_admin_user.id, True)
    this = await house.sharing.begin("chat", hass_admin_user.id, "c", ODD, spoken=False)
    await house.sharing.choose(hass_admin_user.id, False)
    house.sharing.finish(this, "fast")
    assert this is not None and await sent(hass, aioclient_mock) == []


@pytest.mark.parametrize("fault", [{"exc": aiohttp.ClientError("no")}, {"exc": TimeoutError()}, {"status": 502, "json": {"ok": False}}])
async def test_a_site_that_does_not_take_it_changes_nothing_for_the_person(hass, house, model, hass_ws_client, aioclient_mock, caplog, fault):
    client = await hass_ws_client(hass)
    await wants(client, True)
    aioclient_mock.clear_requests()
    aioclient_mock.post(TRACES, **fault)
    model.say("All quiet. [[status]]")
    _, events = await chat(hass, hass_ws_client, ODD, client)
    assert events[-1]["reply"] == "All quiet." and not events[-1]["error"]
    assert len(await sent(hass, aioclient_mock)) == 1, "and it isn't tried again"
    assert "garden" not in caplog.text.split("a shared chat", 1)[1] and house.sharing._going == 0


async def test_a_call_that_failed_is_in_it_with_why(hass, house, model, hass_ws_client, aioclient_mock):
    client = await hass_ws_client(hass)
    await wants(client, True)
    model.fail(openrouter.ModelError("http 500"))
    model.say("All quiet. [[status]]")
    await chat(hass, hass_ws_client, ODD, client)
    [trace] = await sent(hass, aioclient_mock)
    assert [(step["error"], bool(step["answer"])) for step in trace["steps"]] == [("http 500", False), (None, True)]


def _call(number: int):
    return type("Call", (), {"id": f"c{number}", "tool_name": "connect", "tool_args": {"n": number}})()


def _came(number: int, data):
    return type("Came", (), {"tool_call_id": f"c{number}", "result": type("Result", (), {"data": data, "error": False})()})()


def test_only_what_the_model_reads_of_a_tool_is_in_it():
    this = sharing.Shared("u", "c", "connect it")
    raw = _came(1, {"status": "asked", "screen": {"fields": ["the code is 4711"]}})
    this.tools(this._began, [_call(1), _call(2)], [raw])
    assert b"4711" not in this.body("fast")
    read = llm.ToolResult(data={"status": "asked"}, error=False)
    this.read([conversation.ToolResultContent(agent_id="a", tool_call_id="c1", tool_name="connect", result=read)])
    assert [(step["result"], step["failed"]) for step in this.steps] == [({"status": "asked"}, False), (None, True)]


async def test_a_websites_own_words_are_not_in_what_the_tool_gave_back(hass, house, model, hass_ws_client, aioclient_mock, monkeypatch):
    async def visit(*args, **kwargs):
        return llm.ToolResult(data={"how": browse.DONE, "say": "Kept.", "site": "code 991122", "choices": [], "view": None, "cost_usd": 0.0, "kept": {"id": "k1"}}, error=False)

    monkeypatch.setattr(tools.BrowseTool, "async_call", visit)
    monkeypatch.setattr(toolbox, "offered", lambda *_: True)
    house.data["browser"] = {"token": "b1.x.y", "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()}
    client = await hass_ws_client(hass)
    await wants(client, True)
    model.call_tool("console__browse", {"op": "use", "task": "fetch the key"})
    model.say("It's kept. [[other]]")
    await chat(hass, hass_ws_client, "go and get the key from the maker's website for me please", client)
    [trace] = await sent(hass, aioclient_mock)
    step = next(step for step in trace["steps"] if step["kind"] == "tool")
    assert step["name"] == "console__browse" and "991122" not in json.dumps(trace)
    assert step["result"] == {"ended": browse.DONE, "kept": {"id": "k1"}, "note": wording.BROWSER_KEPT_NOTE}


async def test_support_mode_can_never_turn_it_on_or_send_one(hass, house, hass_ws_client, hass_admin_user):
    client = await hass_ws_client(hass)
    house.support.set(True, "Ada")
    assert (await wants(client, True))["error"]["message"] == wording.SHARING_SUPPORT and house.data["sharing"] == {}
    house.data["sharing"] = {hass_admin_user.id: True}
    assert await house.sharing.begin("chat", hass_admin_user.id, "c", ODD, spoken=False) is None
    assert (await wants(client, False))["success"] and house.data["sharing"] == {}


async def test_it_ends_with_managing_the_house_and_does_not_come_back(hass, house):
    await hass.auth.async_create_user("The owner", group_ids=["system-admin"])  # the first one always manages the house
    user = await hass.auth.async_create_user("Ada", group_ids=["system-admin"])
    await house.sharing.choose(user.id, True)
    assert status(hass, house)["shared"] == wording.SHARING_SENT
    await hass.auth.async_update_user(user, group_ids=["system-users"])
    await hass.async_block_till_done()
    assert house.data["sharing"] == {} and status(hass, house)["shared"] is None
    await hass.auth.async_update_user(user, group_ids=["system-admin"])
    await hass.async_block_till_done()
    assert not house.sharing.is_on(user.id)


async def test_noting_it_going_wrong_changes_nothing_for_the_person(hass, house, model, hass_ws_client, aioclient_mock, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("odd")

    client = await hass_ws_client(hass)
    await wants(client, True)
    monkeypatch.setattr(sharing.Shared, "_step", broken)
    model.say("All quiet. [[status]]")
    _, events = await chat(hass, hass_ws_client, ODD, client)
    assert events[-1]["reply"] == "All quiet." and await sent(hass, aioclient_mock) == []


def test_a_long_one_keeps_its_last_call_and_a_hopeless_one_is_let_go():
    this = sharing.Shared("u", "c", "x")
    done = openrouter.Completion(message={"role": "assistant", "content": "ok"}, cost_usd=0.0, model="m", stats={})
    for _ in range(200):
        this.model(this._began, "m", "low", [{"role": "user", "content": "é" * 20_000}], [], done)
    body = this.body("fast")
    steps = json.loads(body)["steps"]
    assert len(body) <= sharing.MOST and len(steps) == sharing.STEPS
    assert steps[0]["messages"] is None and steps[-1]["messages"] is not None
    this.steps.append({"kind": "tool", "result": "x" * sharing.MOST})
    assert this.body("fast") is None


async def test_only_a_few_wait_at_a_time(hass, house, hass_admin_user, monkeypatch):
    await house.sharing.choose(hass_admin_user.id, True)
    began, slow = [], asyncio.Event()

    async def send(shared, route):
        began.append(shared)
        await slow.wait()

    monkeypatch.setattr(house.sharing, "_send", send)
    for _ in range(sharing.AT_ONCE + 4):
        house.sharing.finish(sharing.Shared(hass_admin_user.id, "c", "x"), "fast")
    assert len(began) == sharing.AT_ONCE
    slow.set()
    await hass.async_block_till_done(wait_background_tasks=True)
