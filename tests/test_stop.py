"""Stop (CON-80; owner, 2026-12-23: "all chats should be cancelable"): it ends the request within two seconds, says
what was already done, never cuts a command to a device in half, and the next message just works."""

from __future__ import annotations

import asyncio
import time

import pytest

from homeassistant.helpers import llm

from custom_components.console import openrouter, tools, wording

from .conftest import link

LONG = "is anything odd going on in the garden tonight, and should I go and have a look at it"


class Card:
    """The chat card's side of one chat."""

    def __init__(self, client) -> None:
        self.client, self.n, self.thread, self.events = client, 0, None, []

    async def _send(self, message: dict) -> int:
        self.n += 1
        await self.client.send_json({"id": self.n, **message})
        return self.n

    async def _answer(self, n: int) -> dict:
        while (got := await self.client.receive_json())["type"] != "result" or got["id"] != n:
            self.events.append(got["event"])
        return got

    async def say(self, text: str) -> None:
        self.events = []
        n = await self._send({"type": "console/chat", "text": text} | ({"thread_id": self.thread} if self.thread else {}))
        got = await self._answer(n)
        assert got["success"], got
        self.thread = got["result"]["thread_id"]

    async def until(self, kind: str) -> dict:
        while not (found := [e for e in self.events if e["kind"] == kind]):
            self.events.append((await self.client.receive_json())["event"])
        return found[-1]

    async def stop(self, thread: str | None = None) -> bool:
        return (await self._answer(await self._send({"type": "console/chat/cancel", "thread_id": thread or self.thread})))["result"]["stopping"]


@pytest.fixture
async def card(hass, console, hass_ws_client) -> Card:
    link(console)
    return Card(await hass_ws_client(hass))


class Thinking:
    """A model that starts on its answer and then thinks until it's cut off."""

    def __init__(self, model, monkeypatch, words: str = "", generation: str = "gen-1") -> None:
        self.model, self.words, self.generation = model, words, generation
        self.entered, self.cut = asyncio.Event(), 0
        self.real = model.complete
        monkeypatch.setattr(openrouter, "complete", self.complete)

    async def complete(self, *args, **kwargs):
        if self.model.script:
            return await self.real(*args, **kwargs)
        self.model.calls.append({"model": args[2], "messages": args[3], "tools": args[4]})
        if on_delta := kwargs.get("on_delta"):  # nobody watches a speaker's request or a run
            on_delta("id", self.generation)
            if self.words:
                on_delta("text", self.words)
        self.entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cut += 1
            raise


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


async def test_stop_while_it_thinks_ends_it_at_once_and_the_next_message_works(hass, console, model, card, monkeypatch):
    costs = []

    async def cost_of(_session, inference, generation):
        costs.append((inference["key"], generation))
        return 0.004

    monkeypatch.setattr(openrouter, "cost_of", cost_of)
    thinking = Thinking(model, monkeypatch)
    before = console.summary()["spend_usd"]
    await card.say(LONG)
    await thinking.entered.wait()
    started = time.monotonic()
    assert await card.stop() is True
    done = await card.until("done")
    assert time.monotonic() - started < 1
    assert (done["reply"], done["stopped"], done["error"]) == ("Stopped.", True, False)
    assert [e["kind"] for e in card.events].count("stopping") == 1
    assert thinking.cut == 1 and len(model.calls) == 1  # the model was cut off, and no stronger one took over
    await hass.async_block_till_done(wait_background_tasks=True)
    assert costs == [("test-key", "gen-1")] and console.summary()["spend_usd"] == pytest.approx(before + 0.004)
    assert console.live == {} and console.stops == {} and console.streams == {}

    model.say("All quiet. [[status]]")
    await card.say("ok, and is the garden light doing what it should be doing right now or not")
    done = await card.until("done")
    assert done["reply"] == "All quiet." and done["stopped"] is False
    assert paired(model.calls[-1]["messages"])


async def test_what_it_had_written_stays(hass, console, model, card, monkeypatch):
    monkeypatch.setattr(openrouter, "cost_of", _free)
    thinking = Thinking(model, monkeypatch, words="The garden is quiet. The gate")
    await card.say(LONG)
    await thinking.entered.wait()
    await card.stop()
    assert (await card.until("done"))["reply"] == "The garden is quiet. The gate\n\nStopped."


async def _free(*_args):
    return None


def _a_tool(monkeypatch, wait: float, data: dict) -> list[str]:
    """The settings tool, standing in for something in the house that takes a while."""
    log: list[str] = []

    async def call(_self, _hass, _input, _context):
        log.append("began")
        try:
            await asyncio.sleep(wait)
        except asyncio.CancelledError:
            log.append("cut in half")
            raise
        log.append("finished")
        return llm.ToolResult(data=data, error=False)

    monkeypatch.setattr(tools.SettingsTool, "async_call", call)
    return log


async def _running(log: list[str]) -> None:
    while not log:
        await asyncio.sleep(0.01)


async def test_stop_lets_a_tool_finish_and_says_what_it_did(hass, console, model, card, monkeypatch):
    log = _a_tool(monkeypatch, 0.3, {"ok": True})
    model.call_tool("console__settings", {"op": "set", "setting": "thinking", "value": "more"})
    await card.say(LONG)
    await _running(log)
    await card.stop()
    done = await card.until("done")
    assert log == ["began", "finished"]
    assert done["reply"] == "Stopped. I'd already changed one of my settings." and done["stopped"] is True
    assert len(model.calls) == 1  # nothing new was started
    model.say("Yes. [[other]]")
    await card.say("so is that how it is going to stay from now on, or does it go back to how it was")
    assert (await card.until("done"))["reply"] == "Yes."
    assert paired(model.calls[-1]["messages"]) and "tool" in [m["role"] for m in model.calls[-1]["messages"]]


async def test_a_slow_tool_is_not_waited_for_nor_cut_in_half(hass, console, model, card, monkeypatch):
    from custom_components.console import conversation

    monkeypatch.setattr(conversation, "GRACE_S", 0.05)
    log = _a_tool(monkeypatch, 0.6, {"ok": True})
    model.call_tool("console__settings", {"op": "set", "setting": "thinking", "value": "more"})
    await card.say(LONG)
    await _running(log)
    started = time.monotonic()
    await card.stop()
    done = await card.until("done")
    assert time.monotonic() - started < 0.5 and log == ["began"]
    assert done["reply"] == "Stopped. Something was already under way and may still finish."
    for _ in range(2):  # before it finishes, and after: its late answer mustn't break the chat
        model.say("Yes. [[other]]")
        await card.say("so is that how it is going to stay from now on, or does it go back to how it was")
        assert (await card.until("done"))["reply"] == "Yes."
        assert paired(model.calls[-1]["messages"])
        await asyncio.sleep(0.7)
    assert log == ["began", "finished"]


async def test_stop_ends_a_command_handled_at_home_too(hass, console, model, card, monkeypatch):
    from custom_components.console import conversation

    began = asyncio.Event()

    async def slow(_call):
        began.set()
        await asyncio.sleep(3)

    hass.services.async_register("light", "turn_off", slow)
    monkeypatch.setattr(conversation, "GRACE_S", 0.05)
    await card.say("turn off the kitchen light")
    await began.wait()
    await card.stop()
    assert (await card.until("done"))["reply"] == "Stopped. Something was already under way and may still finish."
    assert model.calls == []


async def test_an_agent_that_does_not_come_back_is_ended_from_outside(hass, console, model, card, monkeypatch):
    from custom_components.console import conversation, websocket_api

    async def stuck(*_args):
        entered.set()
        await asyncio.Event().wait()

    entered = asyncio.Event()
    monkeypatch.setattr(conversation.ConsoleAgent, "_handle", stuck)
    monkeypatch.setattr(websocket_api, "BACK_S", 0.05)
    await card.say(LONG)
    await entered.wait()
    await card.stop()
    done = await card.until("done")
    assert done["reply"].startswith("Stopped.") and done["stopped"] and console.live == {}


async def test_only_its_person_or_an_administrator_can_stop_it(hass, console, model, card, monkeypatch, hass_ws_client, hass_read_only_access_token):
    monkeypatch.setattr(openrouter, "cost_of", _free)
    thinking = Thinking(model, monkeypatch)
    await card.say(LONG)
    await thinking.entered.wait()
    other = Card(await hass_ws_client(hass, hass_read_only_access_token))
    assert await other.stop(card.thread) is False and thinking.cut == 0
    assert await card.stop("console-nobodys") is False
    assert await Card(await hass_ws_client(hass)).stop(card.thread) is True  # the same administrator, on another screen
    assert (await card.until("done"))["reply"] == "Stopped."
    assert await card.stop() is False  # nothing left to stop


async def test_an_assist_request_that_is_given_up_ends_the_model_call(hass, console, model, monkeypatch):
    """A speaker or Home Assistant's own Assist box has no Stop of Console's: Home Assistant ends the request itself."""
    from homeassistant.components import conversation
    from homeassistant.core import Context

    link(console)
    entered, cut = asyncio.Event(), []

    async def never(*_args, **_kwargs):
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cut.append(1)
            raise

    monkeypatch.setattr(openrouter, "complete", never)
    asked = hass.async_create_task(conversation.async_converse(hass, LONG, None, Context(), agent_id="conversation.console"))
    await entered.wait()
    asked.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asked
    assert cut == [1]


async def test_a_streamed_answer_gives_its_id_and_its_cost_can_be_asked_later(monkeypatch):
    monkeypatch.setattr(openrouter, "SETTLE_S", (0, 0))

    class Answer:
        def __init__(self, status, data):
            self.status, self.data = status, data

        async def json(self, content_type=None):
            return self.data

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

    class Session:
        def __init__(self, *answers):
            self.answers, self.asked = list(answers), []

        def get(self, url, params, headers):
            self.asked.append((url, params))
            return self.answers.pop(0)

    inference = {"key": "k", "base_url": "https://example.test/api/v1"}
    session = Session(Answer(404, {}), Answer(200, {"data": {"total_cost": 0.0021}}))
    assert await openrouter.cost_of(session, inference, "gen-7") == 0.0021
    assert session.asked == [("https://example.test/api/v1/generation", {"id": "gen-7"})] * 2
    assert await openrouter.cost_of(Session(Answer(404, {}), Answer(500, {})), inference, "gen-7") is None


def test_the_words_after_a_stop():
    assert wording.stopped([], [], False) == "Stopped."
    assert wording.stopped(["Kitchen light is off", "Hall is off"], ["a routine"], False) == (
        "Stopped. Already done: Kitchen light is off, Hall is off. Say “undo that” to put it back. I'd also already changed a routine."
    )


async def test_what_was_done_goes_by_what_the_house_confirmed(hass, console):
    from homeassistant.components import conversation as ha

    from custom_components.console.conversation import done_so_far

    def used(n: str, name: str, args: dict, data: dict, error: bool = False):
        return [
            ha.AssistantContent(agent_id="a", content=None, tool_calls=[llm.ToolInput(id=n, tool_name=name, tool_args=args)]),
            ha.ToolResultContent(agent_id="a", tool_call_id=n, tool_name=name, result=llm.ToolResult(data=data, error=error)),
        ]

    rows = [{"id": "light.a", "name": "Hall", "result": "CHECKED", "now": "off"}, {"id": "light.b", "name": "Den", "result": "UNREACHABLE"}]
    log = [
        *used("1", "sunrise__act", {}, {"results": rows}), *used("2", "sunrise__routine", {"op": "list"}, {"ok": True}),
        *used("3", "sunrise__routine", {"op": "save"}, {"ok": True}), *used("4", "console__music", {"op": "play"}, {"error": "x"}, True),
        *used("5", "sunrise__registry_edit", {"op": "rename"}, {"ok": False}),
    ]  # fmt: skip
    assert done_so_far(log) == (["Hall is off"], ["a routine"], False)


async def test_every_way_of_chatting_has_a_stop(hass, console, hass_client):
    client = await hass_client()
    script = await (await client.get("/console_static/console-chat-card.js")).text()
    call = await (await client.get("/console_static/console-call.js")).text()
    assert 'class="halt" type="button" aria-label="Stop"' in script and "console/chat/cancel" in script
    assert "this._running && halts(text)" in script and "halt: () => this._halt()" in script
    assert 'class="halt"' in call and "busy && halts(heard)" in call  # a button, and the word


