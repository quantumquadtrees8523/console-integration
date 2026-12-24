"""How a request turned out is known before there are words for it, and a chat can have several requests at once
(owner, 2026-12-24)."""

from __future__ import annotations

import asyncio
import json

import probatio as vol
import pytest

from homeassistant.helpers import llm

from custom_components.console import conversation as agent, openrouter, tools

from .conftest import link
from .test_stop import Card, paired

LONG = "could you make the kitchen nice and dark for the movie we are about to start"


@pytest.fixture
async def card(hass, console, hass_ws_client) -> Card:
    link(console)
    return Card(await hass_ws_client(hass))


@pytest.fixture
def act(monkeypatch):
    """Sunrise's `act`, standing in: what it gives back, and what it was called with."""

    class Act(llm.Tool):
        name = "act"
        description = "Do something"
        parameters = vol.Schema({vol.Required("action"): str, vol.Required("entity_ids"): [str]})
        rows = [{"id": "light.kitchen", "name": "Kitchen light", "result": "CHECKED", "now": "off"}]
        called: list[dict] = []
        gate: asyncio.Event | None = None

        async def async_call(self, hass, tool_input, llm_context):
            self.called.append(tool_input.tool_args)
            if self.gate:
                await self.gate.wait()
            return llm.ToolResult(data={"results": self.rows})

    fake = Act()
    fake.called = []
    real = tools.ConsoleAPI.async_get_api_instance

    async def with_act(self, context):
        found = await real(self, context)
        found.tools.append(fake)
        return found

    monkeypatch.setattr(tools.ConsoleAPI, "async_get_api_instance", with_act)
    return fake


OFF = {"action": "turn_off", "entity_ids": ["light.kitchen"]}


def outcomes(card: Card) -> list[str]:
    return [e["outcome"] for e in card.events if e["kind"] == "outcome"]


async def test_a_change_that_is_everything_needs_no_second_model_call(hass, console, model, card, act):
    model.call_tool("console__act", OFF | {"finishes": True})
    await card.say(LONG)
    done = await card.until("done")
    assert done["reply"] == "Done. Kitchen light is off." and outcomes(card) == ["done"]
    assert len(model.calls) == 1
    assert act.called == [OFF]  # Console's own addition never reaches Sunrise
    offered = next(t["function"] for t in model.calls[0]["tools"] if t["function"]["name"].endswith("act"))
    assert offered["parameters"]["properties"]["finishes"]["type"] == "boolean"


@pytest.mark.parametrize("said", [{}, {"finishes": False}])
async def test_the_rest_of_a_request_is_never_dropped(hass, console, model, card, act, said):
    model.call_tool("console__act", OFF | said)
    model.say("The kitchen is dark, and it's raining. [[control]]")
    await card.say("make the kitchen dark for the movie and tell me about the weather")
    assert (await card.until("done"))["reply"] == "The kitchen is dark, and it's raining."
    assert outcomes(card) == [] and len(model.calls) == 2


async def test_another_alphabet_gets_the_models_own_words(hass, console, model, card, act):
    model.call_tool("console__act", OFF | {"finishes": True})
    model.say("వంటగది లైట్ ఆపేశాను. [[control]]")
    await card.say("వంటగదిలో లైట్ ఆపేయి, సినిమా చూడబోతున్నాం")
    assert (await card.until("done"))["reply"].startswith("వంటగది")


async def test_a_failure_is_known_before_the_words_for_it(hass, console, model, card, act):
    act.rows = [{"id": "light.kitchen", "name": "Kitchen light", "result": "UNREACHABLE"}]
    model.call_tool("console__act", OFF | {"finishes": True})
    model.say("The kitchen light isn't answering. Is it switched off at the wall? [[control]]")
    await card.say(LONG)
    done = await card.until("done")
    assert done["reply"].startswith("The kitchen light isn't answering") and outcomes(card) == ["failed"]
    kinds = [e["kind"] for e in card.events]
    assert kinds.index("outcome") < kinds.index("text")


async def test_a_question_is_heard_first_and_ends_the_turn(hass, console, model, card):
    model.call_tool("console_ask", {"question": "The big light or the lamp?"})
    await card.say(LONG)
    done = await card.until("done")
    assert done["reply"] == "The big light or the lamp?" and outcomes(card) == ["asks"] and not done["error"]
    model.say("The lamp it is. [[control]]")
    await card.say("the lamp of course, like it was when we watched one last week")
    await card.until("done")
    assert {"role": "assistant", "content": "The big light or the lamp?"} in model.calls[-1]["messages"]


async def test_done_at_home_and_failed_are_told_too(hass, console, model, card, lights_off):
    await card.say("turn off the kitchen light")
    await card.until("done")
    assert outcomes(card) == ["done"] and model.calls == []
    for _ in range(3):
        model.fail(openrouter.ModelError("timeout"))
    await card.say("what should I automate next in this house")
    assert (await card.until("done"))["error"] is False
    assert outcomes(card) == ["failed"]


async def test_an_early_name_is_heard_while_the_words_are_written(hass, console, model, card, monkeypatch):
    gate = asyncio.Event()

    async def slow(*args, on_delta=None, **kwargs):
        on_delta("tool", "console_ask")
        await gate.wait()
        call = {"id": "c", "type": "function", "function": {"name": "console_ask", "arguments": '{"question": "Which room?"}'}}
        return openrouter.Completion(message={"role": "assistant", "content": None, "tool_calls": [call]}, cost_usd=0, model="m")

    monkeypatch.setattr(openrouter, "complete", slow)
    await card.say(LONG)
    assert (await card.until("outcome"))["outcome"] == "asks"
    assert not [e for e in card.events if e["kind"] == "done"]
    gate.set()
    assert (await card.until("done"))["reply"] == "Which room?"


class Two:
    """One chat, two requests at once: each connection hears only its own."""

    def __init__(self, first: Card, second: Card) -> None:
        self.first, self.second = first, second

    async def beside(self, text: str) -> dict:
        self.second.n += 1
        await self.second.client.send_json({"id": self.second.n, "type": "console/chat", "text": text, "thread_id": self.first.thread, "overlap": True})
        self.second.events = []
        return await self.second._answer(self.second.n)


@pytest.fixture
async def two(hass, card, hass_ws_client) -> Two:
    return Two(card, Card(await hass_ws_client(hass)))


class Closing:
    """A model whose second call, the one that finds the words, waits."""

    def __init__(self, model, monkeypatch, hold: int = 2) -> None:
        self.model, self.hold, self.n = model, hold, 0
        self.held, self.go = asyncio.Event(), asyncio.Event()
        self.real = model.complete
        monkeypatch.setattr(openrouter, "complete", self.complete)

    async def complete(self, *args, **kwargs):
        self.n += 1
        if self.n == self.hold:
            self.held.set()
            args = (*args[:3], list(args[3]), *args[4:])
            await self.go.wait()
        return await self.real(*args, **kwargs)


async def test_a_second_request_gets_what_the_first_ones_words_are_written_from(hass, console, model, two, act, monkeypatch):
    act.rows = [{"id": "light.kitchen", "name": "Kitchen light", "result": "UNREACHABLE"}]
    closing = Closing(model, monkeypatch)
    model.call_tool("console__act", OFF)
    model.say("Then I'd try the lamp. [[control]]")
    await two.first.say(LONG)
    await closing.held.wait()
    assert (await two.beside("alright then, what else could we use to make it dark in there"))["success"]
    assert (await two.second.until("done"))["reply"] == "Then I'd try the lamp."

    seen = model.calls[1]["messages"]
    assert paired(seen)
    assert [m["role"] for m in seen] == ["system", "user", "assistant", "tool", "user", "user"]
    assert "UNREACHABLE" in seen[3]["content"] and "answered separately" in seen[4]["content"]

    model.say("The kitchen light isn't answering. [[control]]")
    closing.go.set()
    assert (await two.first.until("done"))["reply"] == "The kitchen light isn't answering."
    assert console.live == {} and console.stops == {} and console.streams == {} and console.earlier == {}

    model.say("Yes. [[other]]")  # the next one has both, in the order they were asked, and no note about being beside
    await two.first.say("ok, and did you get all of that or do I have to say it again")
    await two.first.until("done")
    after = model.calls[-1]["messages"]
    assert paired(after) and "answered separately" not in json.dumps(after)
    assert [m["content"] for m in after if m["role"] == "assistant"] == [None, "The kitchen light isn't answering.", "Then I'd try the lamp."]
    [user] = console.history.people
    kept = console.history.page(user, two.first.thread)["messages"]
    assert [m["who"] for m in kept] == ["you", "console"] * 3 and kept[1]["text"] == "The kitchen light isn't answering."


async def test_a_call_still_under_way_is_named_not_sent(hass, console, model, two, act, monkeypatch):
    act.gate = asyncio.Event()
    model.call_tool("console__act", OFF | {"finishes": True})
    await two.first.say(LONG)
    while not act.called:
        await asyncio.sleep(0)
    model.say("It's on its way. [[status]]")
    await two.beside("is the kitchen getting dark now or is something wrong with the light")
    await two.second.until("done")
    seen = model.calls[1]["messages"]
    assert paired(seen) and "Under way: act" in seen[-2]["content"] and "light.kitchen" in seen[-2]["content"]
    act.gate.set()
    assert (await two.first.until("done"))["reply"] == "Done. Kitchen light is off."


async def test_no_more_than_a_few_at_once_and_stop_ends_them_all(hass, console, model, two, monkeypatch):
    closing = Closing(model, monkeypatch, hold=1)

    async def wait(*args, **kwargs):
        closing.held.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(openrouter, "complete", wait)
    await two.first.say(LONG)
    assert (await two.beside("and how about the hallway, is anything odd there tonight"))["success"]
    assert (await two.beside("and the garden, is there something odd going on out there"))["success"]
    refused = await two.beside("and the garage, what's going on out there at this hour")
    assert refused["error"]["code"] == "busy"
    await closing.held.wait()
    assert await two.first.stop() is True
    assert (await two.first.until("done"))["stopped"]
    await hass.async_block_till_done()
    assert console.live == {}


async def test_one_of_several_can_be_stopped_alone(hass, console, model, two, monkeypatch):
    async def wait(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(openrouter, "complete", wait)
    await two.first.say(LONG)
    assert (await two.beside("and how about the hallway, is anything odd there tonight"))["success"]
    [one, other] = console.live[two.first.thread]
    turn = (await two.first.until("thread"))["turn"]
    assert turn in (one.id, other.id) and one.id != other.id
    got = await two.first._answer(await two.first._send({"type": "console/chat/cancel", "thread_id": two.first.thread, "turn": turn}))
    assert got["result"]["stopping"] is True
    assert (await two.first.until("done"))["stopped"]
    await hass.async_block_till_done(wait_background_tasks=False)
    [left] = console.live[two.first.thread]
    assert left.id != turn
    assert await two.first.stop() is True  # and the box's Stop still ends whatever is left
    assert (await two.second.until("done"))["stopped"]


async def test_english_is_near_enough():
    assert agent.in_english("make it cosy, s'il vous plaît") and not agent.in_english("రండి")
