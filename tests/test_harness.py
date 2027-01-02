"""The agent's loop in the cloud (harness.py; console-home protocol/harness.md), against a stand-in for the relay's
socket served from the test. No real relay and no real model is reached: what these hold is the box's half.

`harness.schema.json` beside this file is the relay's own (console-home protocol/schemas/harness.schema.json, relay
0.48.0), copied as it is. Every frame the box sends is checked against it, and so is every one the stand-in sends
unless a test is about a relay that doesn't keep to it."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer
import jsonschema
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component

from custom_components.console import about, features, harness, tools, wording
from custom_components.console.const import MODEL_FLASH, MODEL_PRO, OPENROUTER_URL
from custom_components.console.status import status

from . import test_instant
from .conftest import ask
from .test_chat import chat, titles
from .test_kept import SUNRISE
from .test_stop import Card

act = test_instant.act  # a fixture: Sunrise's `act`, standing in
SCHEMA = json.loads((Path(__file__).parent / "harness.schema.json").read_text())
FRAME = jsonschema.Draft202012Validator(SCHEMA)
LONG = "is anything odd going on in the garden tonight, and should I go and have a look at it"
OFF = "assist__intent__HassTurnOff"
PASSES = f"{wording.HARNESS_PASSES} {wording.HARNESS_SHARED}"  # what a household is told, with sharing on


class Turn:
    """The relay's side of one turn: what a script says to the box, and hears from it."""

    def __init__(self, ws: web.WebSocketResponse, relay: Relay, asked: dict) -> None:
        self.ws, self.relay, self.asked = ws, relay, asked

    async def send(self, kind: str, **fields) -> None:
        frame = {"type": kind, **fields}
        if self.relay.strict:
            assert kind in ("say", "call", "done", "failed")
            FRAME.validate(frame)
        await self.ws.send_json(frame)

    async def say(self, text: str, pieces: int = 7) -> None:
        for start in range(0, len(text), pieces):
            await self.send("say", text=text[start : start + pieces])

    async def call(self, call: str, tool: str, /, **args) -> None:
        await self.send("call", id=call, name=tool, args=args)

    async def done(self, route: str = "quick", usd: float = 0.002, calls: int = 1) -> None:
        await self.send("done", route=route, usd=usd, calls=calls)

    async def hear(self) -> dict | None:
        """The box's next frame, or None when it has closed the socket."""
        message = await self.ws.receive()
        if message.type is not web.WSMsgType.TEXT:
            return None
        frame = json.loads(message.data)
        assert frame["type"] in ("result", "stop") and len(message.data.encode()) <= SCHEMA["x-max-bytes"]
        FRAME.validate(frame)
        self.relay.heard.append(frame)
        return frame

    async def results(self, n: int) -> dict[str, dict]:
        """What `n` calls came to, by id, as the model will read them."""
        got = [await self.hear() for _ in range(n)]
        assert all(frame and frame["type"] == "result" and isinstance(frame["content"], str) for frame in got), got
        return {frame["id"]: json.loads(frame["content"]) for frame in got}

    async def rest(self) -> None:
        """Wait until the box goes."""
        while await self.hear() is not None:
            pass


class Relay:
    """Console's relay, as far as a box's turns go: `wss://<relay>/_console/agent`, playing one script for each turn."""

    def __init__(self) -> None:
        self.scripts: list = []
        self.turns: list[dict] = []  # each `turn` a box sent
        self.heard: list[dict] = []  # every frame after it
        self.tokens: list[str | None] = []
        self.knocks = 0
        self.ended = 0
        self.refuse: int | None = None  # answer the socket's opening with this status instead
        self.close_with: int | None = None  # take the socket and close it with this code, before reading anything
        self.strict = True  # the stand-in itself keeps to the schema
        self.wrong: list[BaseException] = []  # what a script found wrong: a test fails on it, whatever the box made of it
        self.site = ""

    def play(self, script) -> None:
        self.scripts.append(script)

    async def socket(self, request: web.Request) -> web.StreamResponse:
        self.knocks += 1
        self.tokens.append(request.headers.get("Authorization"))
        if self.refuse:
            return web.Response(status=self.refuse)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if self.close_with:
            await ws.close(code=self.close_with)
            return ws
        said = await ws.receive_str()
        asked = json.loads(said)
        try:
            assert asked["type"] == "turn" and len(said.encode()) <= SCHEMA["x-max-bytes"]
            FRAME.validate(asked)
        except Exception as err:  # noqa: BLE001
            self.wrong.append(err)
        self.turns.append(asked)
        try:
            await self.scripts.pop(0)(Turn(ws, self, asked))
        except Exception as err:  # noqa: BLE001
            self.wrong.append(err)
        finally:
            await ws.close()
            self.ended += 1
        return ws

    async def all_ended(self) -> None:
        async with asyncio.timeout(5):
            while self.ended < len(self.turns):
                await asyncio.sleep(0.01)


def hand_over(console, relay: Relay, harness_: str | None = "cloud", minutes: int = 360, **more) -> None:
    """What the relay hands a house: its key and plan, where its agent's loop runs, and what opens a turn there."""
    soon = (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()
    console.apply_relay_config(
        {
            "inference": {"base_url": OPENROUTER_URL, "key": "test-key", "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()},
            "plan": {"tier": "free", "tier_name": "Free", "cap_usd": 1.0},
            "agent": {"token": "agent-token", "expires_at": soon},
        }
        | ({"harness": harness_} if harness_ else {})
        | more
    )
    console.data["site"] = relay.site  # a handover takes only https, and the stand-in is on this machine


@pytest.fixture
async def relay(socket_enabled, hass, console):
    found = Relay()
    app = web.Application()
    app.router.add_get(harness.WHERE, found.socket)
    server = TestServer(app)
    await server.start_server()
    found.site = str(server.make_url("")).rstrip("/")
    hand_over(console, found)
    yield found
    await hass.async_block_till_done(wait_background_tasks=True)
    await server.close()
    assert not found.wrong, found.wrong
    assert not found.scripts, "a turn the test expected was never opened"


def steps(events: list[dict]) -> list[str]:
    return titles(events)


async def test_the_handover_says_where_the_loop_runs(hass, console, hass_client):
    client = await hass_client()
    body = {
        "inference": {"base_url": OPENROUTER_URL, "key": "household-key", "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()},
        "plan": {"tier": "standard", "tier_name": "Standard", "cap_usd": 2.0, "ai": True},
        "site": "https://relay.example",
        "harness": "cloud",
        "agent": {"token": "agent-token", "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()},
    }
    assert console.data["harness"] == "box" and harness.link(console) is None  # until a handover says otherwise
    answer = await client.post("/api/console/relay/config", json=body)
    assert answer.status == 200 and "agent-token" not in await answer.text()
    assert console.data["harness"] == "cloud" and console.data["agent"]["token"] == "agent-token"
    assert harness.link(console) == ("wss://relay.example/_console/agent", "agent-token")
    for other in ({"harness": "box"}, {"harness": "moon"}, {"harness": None}, {}):
        await client.post("/api/console/relay/config", json={k: v for k, v in body.items() if k != "harness"} | other)
        assert console.data["harness"] == "box" and harness.link(console) is None, other
    await client.post("/api/console/relay/config", json={k: v for k, v in body.items() if k != "agent"})
    assert console.data["agent"] is None and harness.link(console) is None  # set to the cloud, with nothing to open a turn


async def test_a_house_set_to_the_cloud_gets_its_reply_from_there(hass, console, model, relay, hass_ws_client):
    async def script(turn: Turn) -> None:
        await turn.say("Two lights are on: the kitchen and the hall. [[status]]")
        await turn.done(usd=0.002)
        await turn.rest()

    relay.play(script)
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert model.calls == []  # the box asked no model itself
    assert relay.tokens == ["Bearer agent-token"]
    asked = relay.turns[0]
    assert asked["type"] == "turn" and asked["v"] == 1 and len(asked["id"]) == 32
    assert asked["traced"] is True  # unless the household turned sharing how requests go off
    assert (asked["key"], asked["base_url"]) == ("test-key", OPENROUTER_URL)
    assert asked["models"] == {"quick": MODEL_FLASH, "strong": MODEL_PRO} and asked["thinking"] is True
    assert asked["system"].startswith("You are Console") and asked["messages"][-1] == {"role": "user", "content": "which lights did we leave on downstairs and should I worry"}
    assert all(set(tool) == {"name", "description", "parameters"} for tool in asked["tools"])
    names = [tool["name"] for tool in asked["tools"]]
    assert OFF in names and "ask" in names and "console_escalate" not in names and len(names) < 12
    assert 100 < asked["limits"]["seconds"] <= 150 and asked["limits"]["usd"] == 0.1 and asked["limits"]["steps"] == 24

    assert steps(events) == ["Tried at home first", "Sent to the cloud agent", wording.HARNESS_STEP[0]]
    streamed = "".join(e["text"] for e in events if e["kind"] == "text")
    assert streamed.strip() == "Two lights are on: the kitchen and the hall."  # in pieces, and never its label
    assert len([e for e in events if e["kind"] == "text"]) > 3
    assert events[-1]["reply"] == "Two lights are on: the kitchen and the hall." and events[-1]["error"] is False
    meta = [e for e in events if e["kind"] == "meta"][0]
    assert meta["route"] == "flash" and meta["cost_usd"] == 0.002 and meta["model_calls"] == 1
    month = console.summary()
    assert month["by_route"]["flash"] == 1 and month["by_category"]["status"] == 1 and month["spend_usd"] == 0.002
    assert console.month()["by_model"][MODEL_FLASH] == {"calls": 1, "spend_usd": 0.002}
    row = console.timings.rows[-1]
    assert row["route"] == "flash" and [m["provider"] for m in row["models"]] == [harness.PROVIDER]
    await relay.all_ended()
    assert relay.heard == []  # it ended there, so there was nothing to stop


async def real_sunrise(hass, monkeypatch) -> None:
    """Not a stand-in: Sunrise itself, from its checkout, set up beside Console (as test_kept.py does)."""
    import custom_components

    monkeypatch.setattr(custom_components, "__path__", [*custom_components.__path__, str(SUNRISE)])
    hass.data.pop("custom_components", None)
    assert await async_setup_component(hass, "onboarding", {})
    entry = MockConfigEntry(domain="sunrise", title="Sunrise")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)



def slow_tools(monkeypatch, wait: float = 0.2, same: bool = False) -> list[str]:
    """Console's settings and music tools, standing in for things in the house that take a while."""
    log: list[str] = []

    def stand_in(name: str):
        async def call(_self, _hass, _input, _context):
            log.append(f"{name} began")
            await asyncio.sleep(wait)
            log.append(f"{name} finished")
            return llm.ToolResult(data={"ok": True} if same else {"ok": True, "was": name}, error=False)

        return call

    monkeypatch.setattr(tools.SettingsTool, "async_call", stand_in("settings"))
    monkeypatch.setattr(tools.MusicTool, "async_call", stand_in("music"))
    return log


def paired(messages: list[dict]) -> bool:
    """Whether a provider would take it: every call has its answer right after it, and no answer comes alone."""
    waiting: set[str] = set()
    for message in messages:
        if message["role"] == "tool":
            if message["tool_call_id"] not in waiting:
                return False
            waiting.discard(message["tool_call_id"])
        elif waiting:
            return False
        waiting |= {call["id"] for call in message.get("tool_calls") or []}
    return not waiting


async def test_its_tools_run_on_the_box_two_at_once_and_their_answers_go_back(hass, console, model, relay, hass_ws_client, monkeypatch):
    from .test_metrics import today

    log, seen = slow_tools(monkeypatch), {}

    async def script(turn: Turn) -> None:
        await turn.say("On it.")
        await turn.call("c1", "console__settings", op="set", setting="thinking", value="more")
        await turn.call("c2", "console__music", op="play", what="jazz", room="kitchen")
        seen.update(await turn.results(2))
        await turn.say("Both done. [[customization]]")
        await turn.done(usd=0.004, calls=2)
        await turn.rest()

    relay.play(script)
    _, events = await chat(hass, hass_ws_client, "put some quiet jazz on in the kitchen and think harder about your answers from now on")
    assert log[:2] == ["settings began", "music began"] and sorted(log[2:]) == ["music finished", "settings finished"]  # together, not in turn
    assert seen == {"c1": {"data": {"ok": True, "was": "settings"}, "error": False}, "c2": {"data": {"ok": True, "was": "music"}, "error": False}}
    assert model.calls == []
    assert [e["text"] for e in events if e["kind"] == "said"] == ["On it."]  # words before a tool move into the steps
    running = [e for e in events if e["kind"] == "step" and e.get("state") == "running"]
    assert [e["title"] for e in running] == ["Changing its own setting: thinking", "Music: play jazz"]
    assert all([f for f in events if f["kind"] == "step" and f["key"] == e["key"] and f.get("result")] for e in running)
    assert events[-1]["reply"] == "Both done."
    assert today(console)["tools"] == {"settings": {"ok": 1}, "music": {"ok": 1}}  # counted where every tool is
    row = console.timings.rows[-1]
    assert [t["names"] for t in row["tools"]] == [["settings", "music"]] and len(row["models"]) == 2
    meta = [e for e in events if e["kind"] == "meta"][0]
    assert meta["model_calls"] == 2 and meta["cost_usd"] == 0.004 and console.summary()["spend_usd"] == 0.004
    assert console.summary()["by_category"]["customization"] == 1


async def test_a_second_request_in_the_chat_goes_with_the_first_and_what_it_did(hass, console, model, relay, hass_ws_client):
    async def first(turn: Turn) -> None:
        await turn.call("c1", OFF, name="Kitchen light")
        await turn.results(1)
        await turn.say("The kitchen light is off. [[control]]")
        await turn.done()

    async def second(turn: Turn) -> None:
        await turn.say("Yes, it is. [[status]]")
        await turn.done()

    async_mock_service(hass, "light", "turn_off")
    relay.play(first)
    relay.play(second)
    card = Card(await hass_ws_client(hass))
    await card.say("could you make the kitchen dark for the movie")
    assert (await card.until("done"))["reply"] == "The kitchen light is off."
    await card.say("and is it really dark in there now, or is something else still on")
    assert (await card.until("done"))["reply"] == "Yes, it is."
    sent = relay.turns[1]["messages"]
    assert paired(sent) and [m["role"] for m in sent] == ["user", "assistant", "tool", "assistant", "user"]  # this chat, and nothing else
    assert sent[1]["tool_calls"][0]["function"]["name"] == OFF and sent[3]["content"] == "The kitchen light is off."


async def test_requests_beside_each_other_each_get_a_turn_of_their_own(hass, console, model, relay, hass_ws_client):
    """overlap.py: the second doesn't wait for the first one's words, and is told what they are being written from."""
    held, go = asyncio.Event(), asyncio.Event()

    async def first(turn: Turn) -> None:
        await turn.call("c1", OFF, name="Kitchen light")
        await turn.results(1)
        held.set()
        await go.wait()
        await turn.say("The kitchen light is off. [[control]]")
        await turn.done()

    async def second(turn: Turn) -> None:
        await turn.say("Then I'd try the lamp. [[control]]")
        await turn.done()

    async_mock_service(hass, "light", "turn_off")
    relay.play(first)
    relay.play(second)
    one, two = Card(await hass_ws_client(hass)), Card(await hass_ws_client(hass))
    await one.say(LONG)
    await held.wait()
    two.n += 1
    await two.client.send_json({"id": two.n, "type": "console/chat", "text": "alright then, what else could we use to make it dark in there", "thread_id": one.thread, "overlap": True})
    assert (await two._answer(two.n))["success"]
    assert (await two.until("done"))["reply"] == "Then I'd try the lamp."
    sent = relay.turns[1]["messages"]
    assert paired(sent) and [m["role"] for m in sent] == ["user", "assistant", "tool", "user", "user"] and "answered separately" in sent[3]["content"]
    go.set()
    assert (await one.until("done"))["reply"] == "The kitchen light is off."
    assert console.live == {} and console.stops == {} and console.streams == {}


@pytest.mark.skipif(not (SUNRISE / "sunrise" / "rules.py").is_file(), reason="no Sunrise checkout beside this one")
async def test_a_lock_still_asks_first(hass, console, model, relay, monkeypatch, hass_admin_user):
    """Sunrise's own `act`, not a stand-in: the relay asking for the door changes nothing about who has to say yes."""
    await real_sunrise(hass, monkeypatch)
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    async_expose_entity(hass, "conversation", "lock.front", True)
    unlocked = async_mock_service(hass, "lock", "unlock")
    seen = {}

    async def script(turn: Turn) -> None:
        assert {"look", "act", "change", "guide", "notes", "search", "hand_off", "ask"} <= {tool["name"] for tool in turn.asked["tools"]}
        await turn.call("c1", "act", action="lock.unlock", entity_ids=["lock.front"])
        seen.update(await turn.results(1))
        await turn.call("c2", "ask", kind="question", words="Shall I unlock the front door?")
        await turn.rest()

    relay.play(script)
    said = await ask(hass, "please unlock the front door for the plumber when you get a moment", Context(user_id=hass_admin_user.id))
    assert unlocked == [] and said == "Shall I unlock the front door?"
    row = seen["c1"]["data"]["results"][0]
    assert row["result"] == "REFUSED" and "only after the person says yes" in row["why"]
    await relay.all_ended()
    assert [frame["type"] for frame in relay.heard] == ["result", "stop"]  # the question ended it: the yes is the person's
    assert model.calls == []


@pytest.mark.skipif(not (SUNRISE / "sunrise" / "guests.py").is_file(), reason="that Sunrise is from before guests")
async def test_a_guest_still_cannot_do_what_a_guest_cannot(hass, console, model, relay, monkeypatch):
    await real_sunrise(hass, monkeypatch)
    await hass.auth.async_create_user("Alex Doe", group_ids=["system-admin"])  # the first person is the owner
    ram = await hass.auth.async_create_user("Ram Doe", group_ids=["system-users"])
    await hass.config_entries.async_entries("sunrise")[0].runtime_data.guests.mark(ram.id, True)
    seen = {}

    async def script(turn: Turn) -> None:
        assert "(not for guests)" in turn.asked["system"]  # the household's notes aren't shown to them, here or there
        await turn.call("c1", "sunrise__memory_read", name="house")
        await turn.call("c2", "sunrise__backup", op="create", confirmed=True)
        seen.update(await turn.results(2))
        await turn.say("Those two are for the people who live here. [[other]]")
        await turn.done()

    relay.play(script)
    said = await ask(hass, "what do your notes say about this house, and take a checkpoint of it while you are there", Context(user_id=ram.id))
    assert said == "Those two are for the people who live here."
    assert all("that isn't for a guest" in json.dumps(answer) for answer in seen.values()), seen
    assert model.calls == []


async def test_stop_in_the_middle_of_the_answer_stops_the_turn_there(hass, console, model, relay, hass_ws_client):
    async def script(turn: Turn) -> None:
        await turn.say("The garden is quiet. The gate", pieces=100)
        assert await turn.hear() == {"type": "stop"}
        await turn.send("failed", why="stopped", usd=0.003)
        await turn.rest()

    async def after(turn: Turn) -> None:
        await turn.say("All quiet. [[status]]")
        await turn.done(usd=0.001)

    relay.play(script)
    relay.play(after)
    card = Card(await hass_ws_client(hass))
    await card.say(LONG)
    await card.until("text")
    assert await card.stop() is True
    done = await card.until("done")
    assert (done["reply"], done["stopped"], done["error"]) == ("The garden is quiet. The gate\n\nStopped.", True, False)
    await relay.all_ended()
    assert relay.heard == [{"type": "stop"}] and model.calls == []
    await hass.async_block_till_done(wait_background_tasks=True)
    assert console.summary()["spend_usd"] == 0.003  # what the cut-off answer cost
    assert console.live == {} and console.stops == {} and console.streams == {}

    await card.say("ok, and is the garden light doing what it should be doing right now or not")
    assert (await card.until("done"))["reply"] == "All quiet."
    assert paired(relay.turns[1]["messages"])


async def test_a_relay_that_says_nothing_after_stop_is_not_waited_for(hass, console, model, relay, hass_ws_client, monkeypatch):
    """The reply never waits on what a stopped turn had cost, and a relay that never says is given up on."""
    monkeypatch.setattr(harness, "SETTLE_S", 0.2)
    gone = asyncio.Event()

    async def script(turn: Turn) -> None:
        await turn.say("The garden", pieces=100)
        assert await turn.hear() == {"type": "stop"}
        assert await turn.hear() is None  # and then the box closes the socket by itself
        gone.set()

    relay.play(script)
    card = Card(await hass_ws_client(hass))
    await card.say(LONG)
    await card.until("text")
    await card.stop()
    assert (await card.until("done"))["reply"] == "The garden\n\nStopped."
    async with asyncio.timeout(5):
        await gone.wait()
    assert console.summary()["spend_usd"] == 0


async def test_when_the_socket_cannot_be_opened_the_box_answers_and_nobody_is_told(hass, console, model, relay, hass_ws_client):
    relay.refuse = 503
    model.say("Two lights are on. [[status]]")
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert events[-1]["reply"] == "Two lights are on." and events[-1]["error"] is False
    assert steps(events) == ["Tried at home first", "Sent to the cloud agent"]  # exactly what a house on the box sees
    assert relay.knocks == 1 and relay.turns == [] and [call["model"] for call in model.calls] == [MODEL_FLASH]
    assert console.summary()["by_route"]["flash"] == 1 and console.summary()["failed"] == 0

    model.say("Still two. [[status]]")  # for a minute the box doesn't knock again: nobody waits on a relay that is away
    until = hass.data[harness.RESTING]
    assert await ask(hass, "and how many of them are still on now that some time has passed") == "Still two."
    assert relay.knocks == 1 and hass.data[harness.RESTING] == until  # and a request in that minute doesn't make it longer
    hass.data[harness.RESTING] = 0.0
    relay.refuse = None

    async def script(turn: Turn) -> None:
        await turn.say("One now. [[status]]")
        await turn.done()

    relay.play(script)
    assert await ask(hass, "and how many of them are on now that even more time has passed") == "One now."
    assert relay.knocks == 2 and len(model.calls) == 2

    hass.data[harness.RESTING] = 0.0
    console.data["site"] = "http://127.0.0.1:9"  # nothing listens there
    model.say("None. [[status]]")
    assert await ask(hass, "and how many of them are on now that the relay has gone away") == "None."


async def test_when_it_drops_before_anything_came_the_box_answers_and_nobody_is_told(hass, console, model, relay, hass_ws_client):
    async def script(turn: Turn) -> None:
        return  # the turn arrived, and the socket closes

    relay.play(script)
    model.say("Two lights are on. [[status]]")
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert events[-1]["reply"] == "Two lights are on." and events[-1]["error"] is False
    assert steps(events) == ["Tried at home first", "Sent to the cloud agent"] and "reset" not in [e["kind"] for e in events]
    assert len(relay.turns) == 1 and len(model.calls) == 1
    assert model.calls[0]["messages"][-1]["content"] == "which lights did we leave on downstairs and should I worry"


async def test_a_drop_partway_ends_the_request_with_what_was_done(hass, console, model, relay, hass_ws_client, lights_off):
    async def script(turn: Turn) -> None:
        await turn.call("c1", OFF, name="Kitchen light")
        await turn.results(1)
        await turn.say("The kitchen", pieces=100)
        await asyncio.sleep(0.05)  # and the socket closes

    async def after(turn: Turn) -> None:
        await turn.say("It's off. [[status]]")
        await turn.done()

    relay.play(script)
    relay.play(after)
    card = Card(await hass_ws_client(hass))
    await card.say("could you make the kitchen dark for the movie")
    done = await card.until("done")
    assert len(lights_off) == 1 and model.calls == []  # no other model took it over, and nothing was done twice
    assert done["reply"] == "The kitchen\n\nI lost my connection partway through, so I stopped there. Ask me again and I'll go on."
    assert [e["outcome"] for e in card.events if e["kind"] == "outcome"] == ["failed"]
    lost = [e for e in card.events if e["kind"] == "step" and e.get("title") == wording.HARNESS_DROPPED_STEP[0]]
    assert lost and lost[0]["state"] == "failed"
    assert console.summary()["failed"] == 1 and console.live == {} and console.stops == {}

    await card.say("so is the kitchen light off now or did that not happen at all")  # what was done is still in the chat's memory
    assert (await card.until("done"))["reply"] == "It's off."
    sent = relay.turns[1]["messages"]
    assert paired(sent) and [m["role"] for m in sent] == ["user", "assistant", "tool", "assistant", "user"]


def test_the_words_after_a_drop():
    assert wording.dropped([], [], False) == "I lost my connection partway through, so I stopped there. Ask me again and I'll go on."
    assert wording.dropped(["Kitchen light is off"], ["a routine"], True, "The kitchen") == (
        "The kitchen\n\nI lost my connection partway through, so I stopped there. Already done: Kitchen light is off. Say “undo that” to put it back. "
        "I'd also already changed a routine. Something was already under way and may still finish. Ask me again and I'll go on."
    )


async def test_a_house_set_to_the_box_never_opens_a_socket(hass, console, model, relay, lights_off):
    for said in ("box", None, "elsewhere"):
        hand_over(console, relay, harness_=said)
        model.say("Two lights are on. [[status]]")
        assert await ask(hass, "which lights did we leave on downstairs and should I worry") == "Two lights are on."
    hand_over(console, relay)
    await ask(hass, "turn off the kitchen light")  # and what is answered at home never leaves it, whatever the house is set to
    assert relay.knocks == 0 and len(model.calls) == 3 and len(lights_off) == 1


async def test_with_cloud_access_ai_or_the_cloud_agent_off_or_no_good_token_no_socket_is_opened(hass, console, model, relay):
    console.set_switch("cloud", False)
    assert harness.link(console) is None
    assert await ask(hass, "which lights did we leave on downstairs and should I worry") == wording.CLOUD_OFF_REPLY
    console.set_switch("cloud", True)
    console.set_switch("ai", False)
    assert harness.link(console) is None
    assert await ask(hass, "which lights did we leave on downstairs and should I worry") == wording.AI_OFF_REPLY
    console.set_switch("ai", True)
    features.set_on(console, features.AGENT, False)  # AI features > Cloud agent: the relay doesn't hold this, the box does
    assert harness.link(console) is None
    assert await ask(hass, "which lights did we leave on downstairs and should I worry") == wording.AGENT_OFF_REPLY
    features.set_on(console, features.AGENT, True)
    assert harness.link(console) is not None
    for stale in ({"minutes": -1}, {"agent": None}, {"agent": {"token": "agent-token"}}, {"agent": {"token": "", "expires_at": "2099-01-01T00:00:00+00:00"}}):
        hand_over(console, relay, **stale)
        model.say("Two lights are on. [[status]]")
        assert await ask(hass, "which lights did we leave on downstairs and should I worry") == "Two lights are on.", stale  # the box's own loop
    assert relay.knocks == 0 and len(model.calls) == 4


async def test_when_the_models_fail_there_the_boxes_own_loop_goes_on(hass, console, model, relay, hass_ws_client):
    async def script(turn: Turn) -> None:
        await turn.send("failed", why="model")

    relay.play(script)
    model.say("Done thinking: nothing is wrong. [[troubleshooting]]")
    _, events = await chat(hass, hass_ws_client, "why does the hallway light keep dropping off the network")
    assert events[-1]["reply"] == "Done thinking: nothing is wrong."
    assert [call["model"] for call in model.calls] == [MODEL_PRO] and console.summary()["by_route"]["pro"] == 1
    assert "Handed to the stronger model" in steps(events)


async def test_when_the_month_is_spent_the_request_ends_as_it_does_when_the_provider_tells_the_box(hass, console, model, relay, hass_ws_client):
    """`failed {limit}` is the provider saying the key's allowance is used up. It is not a turn's own limits: those end
    a turn in words, there (`done`) as here."""

    async def script(turn: Turn) -> None:
        await turn.send("failed", why="limit", usd=0.0)

    relay.play(script)
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert events[-1]["reply"] == wording.OVER_LIMIT_REPLY and model.calls == []
    assert console.cloud_state() == "over_limit" and "The cloud agent stopped" in steps(events)


@pytest.mark.parametrize("code", [4401, 4403, 4429, 1011])
async def test_a_socket_the_relay_will_not_serve_is_the_boxes_turn(hass, console, model, relay, hass_ws_client, code):
    """A wrong or run-out token, a house the relay has as `box`, eight turns already running there, or a relay that
    couldn't look: it takes the socket and closes it before reading anything."""
    relay.close_with = code
    model.say("Two lights are on. [[status]]")
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert events[-1]["reply"] == "Two lights are on." and events[-1]["error"] is False
    assert steps(events) == ["Tried at home first", "Sent to the cloud agent"]
    assert relay.knocks == 1 and relay.turns == [] and len(model.calls) == 1


async def test_what_the_relay_sends_is_not_trusted(hass, console, model, relay, hass_ws_client):
    """Frames that aren't the contract's are passed over, a number that can't be a cost isn't counted as one, and a
    tool the house doesn't have is answered as it is for a model that makes one up."""
    seen, relay.strict = {}, False

    async def script(turn: Turn) -> None:
        await turn.ws.send_str("not json")
        await turn.ws.send_json(["say", "nothing"])
        await turn.ws.send_bytes(b"\x00\x01")
        await turn.send("whatever", text="ignored")
        await turn.send("say", text=7)
        await turn.send("think", text="Looking at the lights.")  # a kind of frame this box doesn't know
        await turn.send("call", id="c1", name="console__no_such_tool", args="not a dict")
        await turn.send("call", id="c1", name="console__no_such_tool", args={})
        seen.update(await turn.results(1))
        await turn.say("Nothing to report. [[other]]")
        await turn.send("done", route="sideways", usd=1e9, calls="many")

    relay.play(script)
    _, events = await chat(hass, hass_ws_client, "is there anything at all that I should know about this evening")
    assert events[-1]["reply"] == "Nothing to report." and model.calls == []
    assert "Looking at the lights." not in json.dumps(events)
    assert "error" in seen["c1"] and "not found" in json.dumps(seen["c1"]).lower()
    assert console.summary()["spend_usd"] == harness.USD_MOST == 1.0 and console.summary()["by_route"]["flash"] == 1


async def test_a_call_that_cannot_be_run_hands_the_request_to_the_box(hass, console, model, relay):
    relay.strict = False

    async def script(turn: Turn) -> None:
        await turn.send("call", name="console__settings", args={})  # no id: there would be nothing to answer it by
        assert await turn.hear() == {"type": "stop"}

    relay.play(script)
    model.say("Two lights are on. [[status]]")
    assert await ask(hass, "which lights did we leave on downstairs and should I worry") == "Two lights are on."
    assert [call["model"] for call in model.calls] == [MODEL_PRO]


async def test_a_turn_the_relay_cannot_read_is_the_boxes_from_the_start(hass, console, model, relay, hass_ws_client):
    async def script(turn: Turn) -> None:
        await turn.send("failed", why="bad_turn")

    relay.play(script)
    model.say("Two lights are on. [[status]]")
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert events[-1]["reply"] == "Two lights are on." and [call["model"] for call in model.calls] == [MODEL_FLASH]
    assert steps(events) == ["Tried at home first", "Sent to the cloud agent"]


async def test_the_stronger_model_finishing_it_there_is_counted_as_that(hass, console, model, relay, hass_ws_client):
    """A hand-up there is nothing but `done.route`. Words the first model had begun stay in the reply, a blank line
    before the stronger one's: the relay says so, and nothing on the wire marks where they stop."""

    async def script(turn: Turn) -> None:
        assert turn.asked["models"] == {"quick": MODEL_FLASH, "strong": MODEL_PRO}
        await turn.say("I'll hand this")
        await turn.say("\n\n")
        await turn.say("Here's the plan. [[customization]]")
        await turn.done(route="strong", usd=0.02, calls=3)

    relay.play(script)
    _, events = await chat(hass, hass_ws_client, "design a full set of routines for a week away and explain each one")
    assert events[-1]["reply"] == "I'll hand this\n\nHere's the plan."
    assert "Handed to the stronger model" in steps(events)
    meta = [e for e in events if e["kind"] == "meta"][0]
    assert (meta["route"], meta["cost_usd"], meta["model_calls"]) == ("pro", 0.02, 3)
    assert console.summary()["by_route"]["pro"] == 1 and console.summary()["spend_usd"] == 0.02
    assert console.month()["by_model"][MODEL_PRO]["spend_usd"] == 0.02 and console.month()["by_model"][MODEL_FLASH]["spend_usd"] == 0


async def test_with_the_stronger_model_switched_off_there_is_none_to_hand_to_there_either(hass, console, model, relay):
    features.set_on(console, features.PRO, False)

    async def script(turn: Turn) -> None:
        await turn.say("Two lights are on. [[status]]")
        await turn.done()

    relay.play(script)
    await ask(hass, "which lights did we leave on downstairs and should I worry")
    assert relay.turns[0]["models"] == {"quick": MODEL_FLASH, "strong": MODEL_FLASH}


async def test_a_plain_command_runs_with_thinking_off_and_ends_at_done_from_the_read_back(hass, console, model, relay, act):
    """The reply to a confirmed command needs no second answer from a model, there as here: the turn is stopped."""
    act.rows = [{"id": "switch.fountain", "name": "Fountain", "result": "CHECKED", "now": "on"}]

    async def script(turn: Turn) -> None:
        assert turn.asked["thinking"] is False and turn.asked["limits"]["steps"] == 8
        # A plain command isn't handed up for being hard, here or there. If its model fails, the box hands it on itself.
        assert turn.asked["models"] == {"quick": MODEL_FLASH, "strong": MODEL_FLASH}
        offered = [tool for tool in turn.asked["tools"] if tool["name"] == "act"][0]
        assert offered["parameters"]["properties"]["finishes"]["type"] == "boolean"
        await turn.call("c1", "act", action="turn_on", entity_ids=["switch.fountain"], finishes=True)
        await turn.rest()

    relay.play(script)
    assert await ask(hass, "turn on the fountain") == "Done. Fountain is on."
    assert act.called == [{"action": "turn_on", "entity_ids": ["switch.fountain"]}]
    await relay.all_ended()
    assert [frame["type"] for frame in relay.heard] == ["stop"] and model.calls == []
    assert console.summary()["by_route"]["flash_fast"] == 1


async def test_when_the_tools_change_a_new_turn_is_opened_with_them(hass, console, model, relay, hass_ws_client, monkeypatch):
    """Once it has read the web a request has only search and ask (eight.py). A turn there has one list."""
    found = {"results": [{"title": "Warm and low", "url": "https://lights.example/evening", "text": "Warm light, low down."}]}

    async def site(_what, _body):
        return found

    monkeypatch.setattr(console.search, "_site", site)

    async def first(turn: Turn) -> None:
        assert "change" in [tool["name"] for tool in turn.asked["tools"]]
        await turn.call("c1", "search", op="find", query="nice evening lights")
        assert await turn.hear() == {"type": "stop"}

    async def second(turn: Turn) -> None:
        assert [tool["name"] for tool in turn.asked["tools"]] == ["search", "ask"]
        sent = turn.asked["messages"]
        assert paired(sent) and [m["role"] for m in sent] == ["user", "assistant", "tool"] and "Warm and low" in sent[2]["content"]
        assert turn.asked["limits"]["steps"] == 23
        await turn.call("c1", "search", op="find", query="warm lamps")  # the relay's ids start again with each turn
        seen.update(await turn.results(1))
        await turn.say("Here it is. [[customization]]")
        await turn.done(usd=0.001, calls=2)

    seen = {}
    relay.play(first)
    relay.play(second)
    card = Card(await hass_ws_client(hass))
    await card.say("can you make me something nice to look at for the evenings")
    assert (await card.until("done"))["reply"].startswith("Here it is.") and model.calls == [] and len(relay.turns) == 2
    events = card.events
    assert "warm lamps" not in json.dumps(seen) and "quote" in seen["c1"]["data"]  # each c1 got its own answer
    assert relay.turns[0]["id"] != relay.turns[1]["id"]

    async def third(turn: Turn) -> None:
        ids = [call["id"] for m in turn.asked["messages"] for call in m.get("tool_calls") or []]
        assert len(ids) == 2 == len(set(ids)) and paired(turn.asked["messages"])  # in the chat each call has an id of its own
        await turn.say("Yes. [[other]]")
        await turn.done()

    relay.play(third)
    await card.say("and is that the one you just made for me a moment ago, or another one")
    assert (await card.until("done"))["reply"] == "Yes."
    assert steps(events).count(wording.HARNESS_STEP[0]) == 1


async def test_a_request_going_in_circles_is_wrapped_up_by_the_box_itself(hass, console, model, relay, hass_ws_client, monkeypatch):
    """`_enough`: the last call, with no tools, is the box's own promise that a request ends."""
    from custom_components.console import conversation

    slow_tools(monkeypatch, wait=0, same=True)

    async def script(turn: Turn) -> None:
        for n in range(3):
            await turn.call(f"c{n}", "console__settings", op="list")
            if n < 2:
                await turn.results(1)
        assert await turn.hear() == {"type": "stop"}

    relay.play(script)
    model.say("I looked at my settings and changed nothing. [[other]]")
    _, events = await chat(hass, hass_ws_client, "have a look at your settings for me and tell me what you find there")
    assert events[-1]["reply"] == "I looked at my settings and changed nothing."
    assert len(model.calls) == 1 and model.calls[0]["tools"] == [] and model.calls[0]["messages"][-1]["content"] == conversation.WRAP_UP
    assert paired(model.calls[0]["messages"][:-1])
    assert "Stopped there" in steps(events)


async def test_what_a_website_said_never_goes_to_the_relay(hass, console, model, relay, hass_ws_client, monkeypatch):
    """browse.py: the house's agent never reads a page. Its request ends with the other agent's answer, there as here."""

    async def none(_user_id):
        return None

    async def browse(_self, _hass, _input, _context):
        return llm.ToolResult(data={"how": "done", "say": "Luigi's is open until 10 pm, says luigis.example.", "choices": [], "view": None, "cost_usd": 0.0}, error=False)

    monkeypatch.setattr(console.browsers, "why_not", none)
    monkeypatch.setattr(tools.BrowseTool, "async_call", browse)

    async def script(turn: Turn) -> None:
        await turn.call("c1", "console__browse", task="Find out when Luigi's closes tonight.")
        await turn.rest()

    relay.play(script)
    _, events = await chat(hass, hass_ws_client, "look up online when Luigi's closes tonight and tell me")
    assert events[-1]["reply"] == "Luigi's is open until 10 pm, says luigis.example."
    await relay.all_ended()
    assert relay.heard == [{"type": "stop"}] and model.calls == []


async def test_nothing_of_a_turn_is_kept_or_logged_on_the_box(hass, console, model, relay, caplog):
    async def script(turn: Turn) -> None:
        await turn.say("I won't tell anyone about the surprise party. [[other]]")
        await turn.done()

    relay.play(script)
    caplog.set_level("DEBUG")
    await ask(hass, "remember the surprise party for Priya on Saturday")
    await console.async_save_now()
    kept = json.dumps(console.data)
    assert "Priya" not in kept and "surprise" not in kept
    logged = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("custom_components.console"))
    assert not [word for word in ("Priya", "surprise", "test-key", "agent-token") if word in logged]

async def test_a_household_is_told_what_passes_through_the_relay_only_where_it_does(hass, console, relay, hass_ws_client):
    client = await hass_ws_client(hass)
    n = 0

    async def shown() -> tuple:
        nonlocal n
        n += 2
        await client.send_json({"id": n, "type": "console/status"})
        told = (await client.receive_json())["result"]
        await client.send_json({"id": n + 1, "type": "console/features"})
        listed = (await client.receive_json())["result"]
        return told["passes"], listed["about"], (await about.facts(hass)).get("where_the_agent_runs")

    told, listed, fact = await shown()
    assert told == {"about": PASSES, "besides": wording.HARNESS_BESIDES}
    assert listed == f"{wording.FEATURES_ABOUT} {PASSES}" and fact == PASSES
    assert status(hass, console)["passes"]["about"] == PASSES
    for word in ("what was asked", "pass through the relay", "keeps and logs none of it", "still run on this box"):
        assert word in wording.HARNESS_PASSES
    console.set_switch("cloud", False)  # it is what the house is set to, so it is said while cloud access is off too
    assert (await shown())[0] is not None
    console.set_switch("cloud", True)
    for said in ("box", None):
        hand_over(console, relay, harness_=said)
        told, listed, fact = await shown()
        assert told is None and listed == wording.FEATURES_ABOUT and fact is None


async def test_the_settings_page_shows_what_the_box_says_passes(hass, console, hass_client):
    from pathlib import Path

    page = (Path(harness.__file__).parent / "www" / "console-panel.js").read_text()
    sent, off = page.index("<h2>What is sent out</h2>"), page.index("<b>Cloud access: ")
    for at in (sent, off):  # in both places, and only when the box says so: the words are the box's (wording.py)
        assert "${s.passes ? `<p class=\"soft\">" in page[at : at + 2400].replace("<b>${esc(s.passes.besides)}</b> ", "")
    assert page.count("s.passes.about") == 2 and page.count("s.passes.besides") == 1


# --- sharing how requests go ------------------------------------------------------------------------

SHARE = "switch.console_share_requests"


async def test_how_requests_go_is_shared_until_the_household_turns_it_off(hass, console, model, relay, hass_ws_client, hass_admin_user):
    async def script(turn: Turn) -> None:
        await turn.say("All quiet. [[status]]")
        await turn.done()
        await turn.rest()

    console.data["switches"].pop(harness.TRACES, None)  # a house from before there was such a switch
    relay.play(script)
    await chat(hass, hass_ws_client, LONG)
    assert relay.turns[-1]["traced"] is True and hass.states.get(SHARE).state == "on"
    told = status(hass, console)
    assert told["sharing"]["on"] is True and "can miss something" in told["sharing"]["about"]
    assert told["passes"]["about"] == PASSES and "Braintrust" in PASSES

    await hass.services.async_call("switch", "turn_off", {"entity_id": SHARE}, blocking=True, context=Context(user_id=hass_admin_user.id))
    relay.play(script)
    await chat(hass, hass_ws_client, LONG)
    assert relay.turns[-1]["traced"] is False and hass.states.get(SHARE).state == "off"
    told = status(hass, console)
    assert told["sharing"]["on"] is False and told["passes"]["about"] == wording.HARNESS_PASSES


@pytest.mark.parametrize(("path", "shared"), [("chat", True), ("suggestions", False), ("style", False), ("setup", False), (None, False)])
async def test_only_what_a_person_asked_for_is_shared(console, relay, path, shared):
    from custom_components.console.state import PATH

    console.set_switch(harness.TRACES, True)
    token = PATH.set(path)
    try:
        assert harness._traced(console) is shared  # noqa: SLF001
    finally:
        PATH.reset(token)


async def test_the_switch_is_there_only_where_it_does_something(hass, console, relay):
    hand_over(console, relay, harness_="box")
    await hass.async_block_till_done()
    assert hass.states.get(SHARE).state == "unavailable" and status(hass, console)["sharing"] is None


async def test_erasing_consoles_data_never_turns_the_sharing_back_on(console, relay):
    console.set_switch(harness.TRACES, False)
    await console.async_erase()
    assert console.switch(harness.TRACES) is False


async def test_the_person_s_page_and_the_chat_say_that_copies_go_out(hass, console, relay, hass_ws_client):
    from custom_components.console import about

    client = await hass_ws_client(hass)
    for n, on in enumerate((True, False), 1):
        console.set_switch(harness.TRACES, on)
        await client.send_json({"id": n, "type": "console/profile"})
        said = (await client.receive_json())["result"]["chats_kept"]
        assert said == (wording.CHATS_SHARED if on else wording.CHATS_KEPT)
        assert ("Braintrust" in (await about.facts(hass))["what_is_kept"]) is on
