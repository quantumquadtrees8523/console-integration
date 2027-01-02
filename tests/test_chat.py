"""The chat card's own channel: a turn told as it happens, kept on the box in the thread it belongs to
with the steps behind each reply, and a plain answer when the chat can't do it."""

from __future__ import annotations

import json
import re
from pathlib import Path

from homeassistant.helpers import llm

from custom_components.console import openrouter, wording
from custom_components.console.credits import credits
from custom_components.console.trail import LabelGate

from .conftest import link


async def chat(hass, hass_ws_client, text: str, client=None, **extra) -> tuple[dict, list[dict]]:
    """Send one message the way the card does: the command's answer, then every event up to `done`."""
    client = client or await hass_ws_client(hass)
    chat.n = getattr(chat, "n", 100) + 1  # above the ids a test sends by hand
    await client.send_json({"id": chat.n, "type": "console/chat", "text": text, **extra})
    answer = await client.receive_json()
    assert answer["success"], answer
    events = []
    while True:
        event = (await client.receive_json())["event"]
        events.append(event)
        if event["kind"] == "done":
            return answer["result"], events


def kinds(events: list[dict]) -> list[str]:
    return [e["kind"] for e in events]


def titles(events: list[dict]) -> list[str]:
    return [e["title"] for e in events if e["kind"] == "step" and e.get("title")]


async def test_a_local_turn_says_it_was_answered_at_home(hass, console, model, lights_off, hass_ws_client):
    link(console)
    result, events = await chat(hass, hass_ws_client, "turn off the kitchen light")
    assert result["conversation_id"].startswith("console-")
    assert titles(events) == ["Answered at home"]
    done = events[-1]
    assert done["reply"] and done["error"] is False and done["conversation_id"] == result["conversation_id"]
    assert [e for e in events if e["kind"] == "meta"][0]["route"] == "local"
    assert model.calls == []


async def test_a_cloud_turn_streams_its_route_its_thinking_and_its_words(hass, console, model, hass_ws_client):
    link(console)
    model.say("Two lights are on: the kitchen and the hall. [[status]]", thinking="They asked which lights. I can read that from the list.")
    _, events = await chat(hass, hass_ws_client, "which lights did we leave on downstairs and should I worry")
    assert titles(events) == ["Tried at home first", "Sent to the cloud agent"]
    route = [e for e in events if e["kind"] == "step" and e.get("title") == "Sent to the cloud agent"][0]
    assert "DeepSeek V4.1 Flash" in route["detail"] and "a little thinking" in route["detail"]
    assert "".join(e["text"] for e in events if e["kind"] == "thinking") == "They asked which lights. I can read that from the list."
    streamed = "".join(e["text"] for e in events if e["kind"] == "text")
    assert streamed.strip() == "Two lights are on: the kitchen and the hall."  # the label never reaches the card
    assert events[-1]["reply"] == "Two lights are on: the kitchen and the hall."
    meta = [e for e in events if e["kind"] == "meta"][0]
    assert meta["route"] == "flash" and meta["cost_usd"] == 0.001 and meta["model_calls"] == 1


async def test_each_tool_shows_as_a_step_with_what_came_back(hass, console, model, lights_off, hass_ws_client):
    link(console)
    model.script.append({"role": "assistant", "content": "Let me do that.", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "assist__intent__HassTurnOff", "arguments": json.dumps({"name": "Kitchen light"})}}]})
    model.say("The kitchen light is off. [[control]]")
    _, events = await chat(hass, hass_ws_client, "could you make the kitchen dark for the movie")
    steps = [e for e in events if e["kind"] == "step"]
    started = [e for e in steps if e.get("title") == "Home Assistant action TurnOff"][0]
    assert started["state"] == "running" and "Kitchen light" in started["detail"]
    finished = [e for e in steps if e["key"] == started["key"] and "result" in e][0]
    assert finished["state"] == "done" and finished["result"]
    said = [e for e in events if e["kind"] == "said"][0]
    assert said["text"] == "Let me do that."  # words before a tool move into the steps
    assert events[-1]["reply"] == "The kitchen light is off."


async def test_a_hand_up_to_the_stronger_model_is_a_step_and_voids_what_was_written(hass, console, model, hass_ws_client):
    link(console)
    model.call_tool("console_escalate", {"reason": "multi-step"})
    model.say("Here's the plan. [[customization]]")
    _, events = await chat(hass, hass_ws_client, "design a full set of routines for a week away and explain each one")
    assert "reset" in kinds(events)
    handed = [e for e in events if e["kind"] == "step" and e.get("title") == "Handed to the stronger model"][0]
    assert "DeepSeek V4 Pro" in handed["detail"] and "asked for help" in handed["detail"]
    assert events[-1]["reply"] == "Here's the plan."


async def test_the_label_is_held_back_however_the_stream_is_cut():
    for size in (1, 2, 3, 5, 50):
        gate, shown = LabelGate(), ""
        text = "It has [[two]] modes. Done [[control]]"
        for start in range(0, len(text), size):
            shown += gate.feed(text[start : start + size])
        assert shown.strip() == "It has [[two]] modes. Done", size


async def test_what_the_chat_cannot_do_is_said_plainly_with_what_the_person_can_do(hass, console, model, hass_ws_client):
    link(console)
    model.call_tool("console_cannot", {
        "why": "it needs the router's own settings page.",
        "found": "The hallway light drops off every few hours; token eyJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJhYmMifQ.abcdefghijklmnop was in the log",
        "steps": ["Open your router's app.", "Move 2.4 GHz to channel 1, 6 or 11.", 7],
    })
    _, events = await chat(hass, hass_ws_client, "can you change my router's wifi channel")
    reply = events[-1]["reply"]
    assert reply.startswith("I can't do that one yet: it needs the router's own settings page.\n\nThe hallway light drops off")
    assert reply.endswith("1. Open your router's app.\n2. Move 2.4 GHz to channel 1, 6 or 11.")
    assert "eyJhbGci" not in reply and "[removed]" in reply  # nothing token-shaped gets through
    assert "Can't be done from here" in titles(events)
    assert len(model.calls) == 1  # no second model call: that is the reply


def test_nothing_a_household_reads_sends_them_to_another_companys_assistant():
    """Owner, 2026-12-23: Console is built on open models, and nobody in the house is asked to get anything else."""
    folder = Path(__file__).parent.parent / "custom_components/console"
    for file in (folder / "wording.py", folder / "about.py", folder / "tools.py", *(folder / "www").glob("*.js")):
        said = [line for line in file.read_text().splitlines() if re.search(r"\b(Claude|Gemini|ChatGPT|GPT-\d)\b", line) and not line.strip().startswith(("#", "//", "*"))]
        assert not said, (file.name, said[:3])


def test_every_model_console_uses_is_an_open_one():
    from custom_components.console import const, voice

    models = {value for name, value in vars(const).items() if isinstance(value, str) and re.fullmatch(r"[a-z0-9-]+/[a-z0-9.-]+", value) and name.isupper() and "MODEL" in name or name.startswith("GLM")}
    assert models and all(str(model).split("/")[0] in ("deepseek", "z-ai") or model in (const.MODEL_GPT_OSS, const.MODEL_NEMOTRON) for model in models), models
    assert voice.HEAR.startswith("openai/whisper") and voice.SAY.startswith("hexgrad/kokoro")


async def test_a_chat_is_a_thread_kept_on_the_box_and_comes_back_ten_at_a_time(hass, console, model, hass_ws_client):
    link(console)
    client = await hass_ws_client(hass)
    thread = None
    for n in range(12):
        model.say(f"Answer {n}. [[other]]")
        result, _ = await chat(hass, hass_ws_client, f"question number {n} about the garden", client, **({"thread_id": thread} if thread else {}))
        thread = thread or result["thread_id"]
        assert result["thread_id"] == thread  # every message went into the one chat
    await client.send_json({"id": 900, "type": "console/chat/history", "thread_id": thread})
    newest = (await client.receive_json())["result"]
    assert newest["total"] == 24 and len(newest["messages"]) == 10 and newest["more"] is True and newest["working"] is False
    assert newest["title"] == "question number 0 about the garden"  # a chat is called what it was started with
    assert [m["who"] for m in newest["messages"][-2:]] == ["you", "console"]
    assert newest["messages"][-1]["text"] == "Answer 11."
    await client.send_json({"id": 901, "type": "console/chat/history", "thread_id": thread, "before": newest["from"]})
    earlier = (await client.receive_json())["result"]
    assert len(earlier["messages"]) == 10 and earlier["messages"][-1]["text"] == "Answer 6."
    assert earlier["from"] == 4 and earlier["more"] is True

    # It is in its own file, never in Console's store or in anything the relay reads.
    await console.async_save_now()
    assert "garden" not in json.dumps(console.data) and "garden" not in json.dumps(console.summary())

    await client.send_json({"id": 902, "type": "console/chat/clear"})
    assert (await client.receive_json())["result"] == {"deleted": 24}
    await client.send_json({"id": 903, "type": "console/profile"})
    assert (await client.receive_json())["result"]["chat_messages"] == 0


async def test_the_work_behind_a_reply_is_kept_in_its_thread(hass, console, model, lights_off, hass_ws_client):
    """Owner, 2026-11-28: show each chat and the agent's work within the thread of a chat. So a reply is
    stored with its steps (where it went, the thinking, each tool and what came back) and its facts."""
    link(console)
    model.script.append({"role": "assistant", "content": "Let me do that.", "thinking": "They want it dark. Turn the kitchen light off.", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "assist__intent__HassTurnOff", "arguments": json.dumps({"name": "Kitchen light"})}}]})
    model.say("The kitchen light is off. [[control]]")
    client = await hass_ws_client(hass)
    result, _ = await chat(hass, hass_ws_client, "could you make the kitchen dark for the movie", client)
    await client.send_json({"id": 950, "type": "console/chat/history", "thread_id": result["thread_id"]})
    you, reply = (await client.receive_json())["result"]["messages"]
    assert you == {"at": you["at"], "who": "you", "text": "could you make the kitchen dark for the movie"}  # nothing extra on a person's own message
    steps = reply["steps"]
    assert [s["title"] for s in steps] == ["Tried at home first", "Sent to the cloud agent", "Thinking", "Said", "Home Assistant action TurnOff"]
    assert steps[2] == {"kind": "think", "title": "Thinking", "detail": "They want it dark. Turn the kitchen light off."}
    assert steps[3]["detail"] == "Let me do that." and "Kitchen light" in steps[4]["detail"] and steps[4]["result"]
    assert reply["meta"]["route"] == "flash" and reply["meta"]["cost_usd"] == 0.002 and reply["meta"]["ms"] >= 0
    # Still on the box only: the steps are in the chat file, not in Console's store.
    assert "make the kitchen dark" not in json.dumps(console.data) and "Tried at home first" not in json.dumps(console.data)


async def test_chats_are_listed_newest_first_and_one_can_be_deleted(hass, console, model, hass_ws_client):
    link(console)
    client = await hass_ws_client(hass)
    model.say("Roses like sun. [[other]]")
    first, _ = await chat(hass, hass_ws_client, "where should the roses go in the garden", client)
    model.say("Tuesday. [[other]]")
    second, _ = await chat(hass, hass_ws_client, "when is the recycling collected on our street", client)
    assert first["thread_id"] != second["thread_id"]  # a message with no chat named starts a new one
    await client.send_json({"id": 960, "type": "console/chat/threads"})
    threads = (await client.receive_json())["result"]["threads"]
    assert [t["title"] for t in threads] == ["when is the recycling collected on our street", "where should the roses go in the garden"]
    assert threads[0]["count"] == 2 and threads[0]["last"] == "Tuesday." and threads[0]["working"] is False
    await client.send_json({"id": 961, "type": "console/chat/history"})  # no chat named: the one used last
    assert (await client.receive_json())["result"]["thread_id"] == second["thread_id"]
    await client.send_json({"id": 962, "type": "console/chat/thread/delete", "thread_id": second["thread_id"]})
    assert (await client.receive_json())["result"] == {"deleted": 2}
    await client.send_json({"id": 963, "type": "console/chat/threads"})
    assert [t["id"] for t in (await client.receive_json())["result"]["threads"]] == [first["thread_id"]]


async def test_the_feed_is_every_chat_in_order_each_with_its_opening_and_its_replies_counted(hass, console, model, hass_ws_client):
    """Owner, 2026-11-28: "one macro history with nested chats inside ... a feed of chats and each chat has
    its own mini history. i should be able to reply within that thread and only that thread's convo is
    added to context"."""
    link(console)
    client = await hass_ws_client(hass)
    model.say("Roses like sun. [[other]]")
    roses, _ = await chat(hass, hass_ws_client, "where should the roses go in the garden", client)
    model.say("Tuesday. [[other]]")
    bins, _ = await chat(hass, hass_ws_client, "when is the recycling collected on our street", client)
    model.say("By the south wall. [[other]]")
    await chat(hass, hass_ws_client, "and which wall is sunniest", client, thread_id=roses["thread_id"])  # a reply in the first chat

    await client.send_json({"id": 970, "type": "console/chat/feed"})
    feed = (await client.receive_json())["result"]
    assert [c["id"] for c in feed["chats"]] == [roses["thread_id"], bins["thread_id"]]  # the order they were started: a reply moves nothing
    first, second = feed["chats"]
    assert [m["text"] for m in first["opening"]] == ["where should the roses go in the garden", "Roses like sun."]
    assert (first["count"], first["replies"], first["working"]) == (4, 2, False) and (second["count"], second["replies"]) == (2, 0)
    assert feed["total"] == 2 and feed["more"] is False
    # The reply's turn was given its own chat and nothing of the other one.
    sent = [m["content"] for m in model.calls[-1]["messages"] if m["role"] in ("user", "assistant")]
    assert "and which wall is sunniest" in sent and not [text for text in sent if "recycling" in str(text) or "Tuesday" in str(text)]
    # The replies are the chat's own page, after its opening.
    await client.send_json({"id": 971, "type": "console/chat/history", "thread_id": roses["thread_id"], "limit": 50})
    page = (await client.receive_json())["result"]
    assert [m["text"] for m in page["messages"][2:]] == ["and which wall is sunniest", "By the south wall."]
    # A page at a time from the newest.
    await client.send_json({"id": 972, "type": "console/chat/feed", "limit": 1})
    newest = (await client.receive_json())["result"]
    assert [c["id"] for c in newest["chats"]] == [bins["thread_id"]] and newest["more"] is True and newest["from"] == 1
    await client.send_json({"id": 973, "type": "console/chat/feed", "limit": 1, "before": newest["from"]})
    assert [c["id"] for c in (await client.receive_json())["result"]["chats"]] == [roses["thread_id"]]


async def test_a_history_from_before_threads_becomes_one_chat(hass, console):
    from custom_components.console.history import EARLIER, ChatHistory

    old = [{"at": "2026-11-01T10:00:00+00:00", "who": "you", "text": "hello"}, {"at": "2026-11-01T10:00:02+00:00", "who": "console", "text": "Hi."}]
    [thread] = ChatHistory._threads(old)  # noqa: SLF001
    assert thread["title"] == EARLIER and thread["messages"] == old and thread["id"].startswith("console-")
    assert ChatHistory._threads([thread]) == [thread]  # noqa: SLF001 (already threads: left as they are)


async def test_each_person_has_their_own_chats(hass, console, model, hass_ws_client, hass_read_only_access_token):
    link(console)
    model.say("Hello. [[other]]")
    mine, _ = await chat(hass, hass_ws_client, "this is the owner speaking")
    other = await hass_ws_client(hass, hass_read_only_access_token)
    await other.send_json({"id": 1, "type": "console/chat/history"})
    assert (await other.receive_json())["result"]["total"] == 0
    await other.send_json({"id": 2, "type": "console/chat/history", "thread_id": mine["thread_id"]})
    assert (await other.receive_json())["result"]["total"] == 0  # naming someone's chat shows nothing of it
    model.say("Hi. [[other]]")
    theirs, _ = await chat(hass, hass_ws_client, "let me into that chat please", other, thread_id=mine["thread_id"])
    assert theirs["thread_id"] != mine["thread_id"]  # nor can they write into it: they get a chat of their own
    assert "owner speaking" not in json.dumps(model.calls[-1]["messages"])


async def test_a_thread_picked_up_later_gives_the_model_what_was_said_in_it(hass, console, model, hass_ws_client):
    from homeassistant.helpers.chat_session import DATA_CHAT_SESSION

    link(console)
    client = await hass_ws_client(hass)
    model.say("Her name is Priya. [[other]]")
    first, _ = await chat(hass, hass_ws_client, "my sister is called Priya", client)
    model.say("Something else. [[other]]")
    await chat(hass, hass_ws_client, "this is a different chat about the boiler", client)
    for session in list(hass.data[DATA_CHAT_SESSION].values()):  # Home Assistant forgets its conversations (a restart)
        session.async_cleanup()
    model.say("Priya. [[other]]")
    await chat(hass, hass_ws_client, "what is my sister called", client, thread_id=first["thread_id"])
    sent = [m["content"] for m in model.calls[-1]["messages"] if m["role"] in ("user", "assistant")]
    assert sent == ["my sister is called Priya", "Her name is Priya.", "what is my sister called"]  # that thread, and only it


async def test_a_card_that_opens_a_chat_mid_turn_watches_the_turn_and_the_reply_is_kept_without_it(hass, console, model, hass_ws_client):
    """The streaming bugs (2026-11-28): a card that reloaded or reconnected mid-turn waited for ever, and
    its reconnect sent the message again. Now the turn runs whoever is listening, a card that opens the
    chat meanwhile is told everything so far and then the rest, and one message is one turn."""
    import asyncio

    link(console)
    gate, entered = asyncio.Event(), asyncio.Event()
    real = model.complete

    async def slow(*args, **kwargs):
        on_delta = kwargs.get("on_delta")
        if on_delta:
            on_delta("thinking", "Let me look.")
        entered.set()
        await gate.wait()
        kwargs["on_delta"] = None
        return await real(*args, **kwargs)

    model.complete = slow
    from custom_components.console import openrouter as provider

    provider.complete = slow
    model.say("All quiet in the garden. [[status]]")
    asker = await hass_ws_client(hass)
    await asker.send_json({"id": 1, "type": "console/chat", "text": "is anything odd going on in the garden tonight"})
    thread = (await asker.receive_json())["result"]["thread_id"]
    await entered.wait()

    await asker.send_json({"id": 2, "type": "console/chat", "text": "and again", "thread_id": thread})
    while (busy := await asker.receive_json())["id"] != 2:
        pass
    assert busy["success"] is False and busy["error"]["code"] == "busy"  # one turn at a time in a chat

    late = await hass_ws_client(hass)
    await late.send_json({"id": 1, "type": "console/chat/history", "thread_id": thread})
    page = (await late.receive_json())["result"]
    assert page["working"] is True and [m["who"] for m in page["messages"]] == ["you"]
    await late.send_json({"id": 2, "type": "console/chat/watch", "thread_id": thread})
    assert (await late.receive_json())["result"] == {"working": True}
    caught_up = [(await late.receive_json())["event"] for _ in range(4)]
    assert caught_up[0].pop("turn")  # to stop this one alone
    assert caught_up[0] == {"kind": "thread", "thread_id": thread}
    assert [e.get("title") or e["kind"] for e in caught_up[1:]] == ["Tried at home first", "Sent to the cloud agent", "thinking"]

    await asker.close()  # the card that asked goes away mid-turn
    await hass.async_block_till_done()
    gate.set()
    while (event := (await late.receive_json())["event"])["kind"] != "done":
        pass
    assert event["reply"] == "All quiet in the garden." and event["thread_id"] == thread
    assert console.live == {} and console.streams == {}
    replies = [m for m in console.history.page(late_user(console), thread)["messages"] if m["who"] == "console"]
    assert len(replies) == 1 and replies[0]["text"] == "All quiet in the garden." and len(model.calls) == 1

    await late.send_json({"id": 3, "type": "console/chat/watch", "thread_id": thread})
    assert (await late.receive_json())["result"] == {"working": False}  # nothing running any more
    assert (await late.receive_json())["event"] == {"kind": "gone"}  # so a card that was waiting reads the thread instead


def late_user(console) -> str:
    [user_id] = list(console.history.people)
    return user_id


async def test_the_card_is_also_a_dashboard_resource_for_the_phone_apps(hass, console):
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.console import dashboard

    urls = [item["url"] for item in hass.data[LOVELACE_DATA].resources.async_items()]
    assert len(urls) == 2 and urls[0].endswith("/console-chat-card.js") and urls[1].endswith("/console.js")
    assert await dashboard.ensure_resource(hass, urls[0]) == "unchanged"
    assert await dashboard.ensure_resource(hass, "/console_static/console-chat-card.js?v=0.24.0") == "updated"  # how it was before
    assert await dashboard.ensure_resource(hass, "/console_static/0123456789ab/console-chat-card.js") == "updated"
    assert len(hass.data[LOVELACE_DATA].resources.async_items()) == 2


def test_usage_is_counted_in_credits_one_cent_each():
    assert credits(1.0) == 100 and credits(0.1201) == 12 and credits(0.05) == 5.0 and credits(0.0006) == 0.06


async def test_the_status_shows_credits_and_never_needs_dollars(hass, console, hass_ws_client):
    link(console, cap=2.0)
    console.add_spend(0.25)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "console/status"})
    assert (await client.receive_json())["result"]["credits"] == {"used": 25, "allowed": 200}


class _Lines:
    def __init__(self, lines: list[str]) -> None:
        self._lines = [line.encode() + b"\n" for line in lines]

    def __aiter__(self):
        return self

    async def __anext__(self) -> bytes:
        if not self._lines:
            raise StopAsyncIteration
        return self._lines.pop(0)


class _Answer:
    def __init__(self, status: int, lines: list[str]) -> None:
        self.status, self.content = status, _Lines(lines)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> None:
        return None

    async def json(self, content_type=None):
        return {"error": {"code": self.status}}


class _Session:
    def __init__(self, status: int, lines: list[str]) -> None:
        self.status, self.lines, self.sent = status, lines, None

    def post(self, url, json=None, headers=None):
        self.sent = json
        return _Answer(self.status, self.lines)


def _chunk(**delta) -> str:
    return "data: " + json.dumps({"model": "deepseek/deepseek-v4.1-flash", "choices": [{"delta": delta}]})


async def test_a_streamed_answer_is_put_back_together():
    heard = []
    session = _Session(200, [
        ": OPENROUTER PROCESSING", "",
        _chunk(reasoning="Kitchen. "), _chunk(reasoning="Play it."),
        _chunk(content="Playing "), _chunk(content="now."),
        _chunk(tool_calls=[{"index": 0, "id": "call_9", "function": {"name": "console__music", "arguments": '{"op":'}}]),
        _chunk(tool_calls=[{"index": 0, "function": {"arguments": '"play"}'}}]),
        "data: " + json.dumps({"choices": [], "usage": {"cost": 0.0007}}),
        "data: [DONE]",
    ])
    done = await openrouter.complete(session, {"key": "k", "base_url": "https://example.test/api/v1"}, "m", [], [], "low", on_delta=lambda kind, piece: heard.append((kind, piece)))
    assert session.sent["stream"] is True
    assert heard == [("thinking", "Kitchen. "), ("thinking", "Play it."), ("text", "Playing "), ("text", "now."), ("tool", "console__music")]
    assert done.message["content"] == "Playing now." and done.thinking == "Kitchen. Play it." and done.cost_usd == 0.0007
    assert done.message["tool_calls"] == [{"id": "call_9", "type": "function", "function": {"name": "console__music", "arguments": '{"op":"play"}'}}]


async def test_a_spent_key_and_a_broken_stream_are_told_apart():
    import pytest

    inference = {"key": "k", "base_url": "https://example.test/api/v1"}
    with pytest.raises(openrouter.LimitReached):
        await openrouter.complete(_Session(402, []), inference, "m", [], [], "low", on_delta=lambda *_: None)
    with pytest.raises(openrouter.KeyRejected):
        await openrouter.complete(_Session(401, []), inference, "m", [], [], "low", on_delta=lambda *_: None)
    broken = _Session(200, [_chunk(content="Half"), "data: " + json.dumps({"error": {"code": 502}, "choices": []})])
    with pytest.raises(openrouter.ModelError):
        await openrouter.complete(broken, inference, "m", [], [], "low", on_delta=lambda *_: None)


async def test_the_wording_of_the_off_replies_names_cloud_access(hass, console):
    assert "cloud access is turned off" in wording.CLOUD_OFF_REPLY
    assert "only be turned back on from inside the house" in wording.CLOUD_OFF
    assert llm  # the tools module is importable alongside


async def test_the_card_is_not_in_the_pages_start_up_list(hass, console, hass_client):
    """Loaded from there it can register before Home Assistant swaps its element registry, and be lost:
    the 'Configuration error' the phone and tablet apps showed. It re-registers itself if dropped."""
    from homeassistant.components import frontend

    assert not [url for url in hass.data[frontend.DATA_EXTRA_MODULE_URL].urls if "console-chat-card" in url]
    client = await hass_client()
    script = await (await client.get("/console_static/console-chat-card.js")).text()
    assert "setTimeout(register" in script and "class extends ConsoleChatCard" in script


async def test_the_card_shows_thinking_as_one_line_with_the_rest_a_tap_away(hass, console, hass_client):
    """Owner, 2026-11-27: the model's whole thinking, streamed, was too noisy. Each thinking step shows its
    first sentence (at most GIST characters); "Show all" opens the full text."""
    client = await hass_client()
    script = await (await client.get("/console_static/console-chat-card.js")).text()
    assert "const gist = (text)" in script and "thinking.d.textContent = gist(thinking.full)" in script
    assert '"Show all"' in script and "thinking.d.textContent += event.text" not in script


async def test_the_card_keeps_one_turn_one_message_and_shows_a_feed_of_chats_to_reply_in(hass, console, hass_client):
    """What the card must do for the server's promises to hold: never send a message again when its
    connection comes back, pick a running turn up by watching it, draw the feed, open a chat's replies in
    place, and send a reply into its own chat (and a new ask into none)."""
    client = await hass_client()
    script = await (await client.get("/console_static/console-chat-card.js")).text()
    assert "resubscribe: false" in script  # Home Assistant would otherwise send the chat command again on reconnect
    assert '"console/chat/watch"' in script and 'addEventListener("ready"' in script
    assert '"console/chat/feed"' in script and '"console/chat/thread/delete"' in script
    assert '"console/chat/history", thread_id: post.id' in script  # a chat's replies, read when it's opened
    assert "this._send(text, post)" in script  # a thread's own reply box writes into that chat
    assert "this._postFor(into || null, text)" in script and "thread_id: post.id }" in script
    assert 'el("span", "who"' in script and '"Reply"' in script  # drawn as comments: a name on each, Reply under it
    assert '"console/chat/threads"' not in script  # no switcher: the feed is the one history
    assert '"console/suggestions/seen"' in script and "_drawSuggested" in script and "_drawQuick" in script


async def test_a_chats_opening_message_does_not_borrow_the_feeds_centred_strip(hass, console, hass_client):
    """The feed's "Load earlier chats" strip is `.top` and centred. A chat's ask once sat in a holder of the
    same name, so it was pushed to the middle and its replies looked like they came before it."""
    client = await hass_client()
    script = await (await client.get("/console_static/console-chat-card.js")).text()
    assert 'top = el("div", "ask")' in script and 'el("div", "top")' not in script
    assert script.count('class="top"') == 1  # the feed's strip, and only that


async def test_the_chat_is_the_main_screen_with_three_ways_in(hass, console, hass_client):
    """Owner, 2026-12-23: "the chat screen with the audio should be the main interface", "extremely basic".
    As the main screen the card opens on a greeting, already listening, then shows one chat at a time and
    goes on with it. Typing, speaking into the box and a call are all there; one microphone serves both."""
    client = await hass_client()
    script = await (await client.get("/console_static/console-chat-card.js")).text()
    for button in ("ears", "dictate", "call", "send"):
        assert f'class="{button}" type=' in script
    assert "this._send(text, this._on())" in script and "let post = this._on();" in script  # it goes on with the chat on screen
    assert 'await this._dictation.stop()' in script  # sending waits for the last words said
    call = await (await client.get("/console_static/console-call.js")).text()
    assert "export class Dictation" in call and call.count("getUserMedia(") == 1
    assert "this.mic.close()" in call  # the microphone never stays on


async def test_muted_is_the_persons_own_and_every_open_screen_hears_of_it(hass, console, hass_ws_client):
    """Owner, 2027-01-01: "that button's setting should persist across sessions and apps". Home Assistant keeps it for the card."""
    phone, laptop = await hass_ws_client(), await hass_ws_client()
    await laptop.send_json_auto_id({"type": "frontend/subscribe_user_data", "key": "console_listens"})
    assert (await laptop.receive_json())["event"] == {"value": None}  # never said: it listens
    assert (await laptop.receive_json())["success"]
    await phone.send_json_auto_id({"type": "frontend/set_user_data", "key": "console_listens", "value": False})
    assert (await laptop.receive_json())["event"] == {"value": False}
    assert (await phone.receive_json())["success"]


async def test_a_links_own_line_is_a_button_and_only_this_houses_pages_open_in_place(hass, console, hass_client):
    client = await hass_client()
    script = await (await client.get("/console_static/console-chat-card.js")).text()
    assert 'p.firstChild.className = "tap"' in script
    assert "https?:" in script and "con(?:fig|sole)" in script and "javascript:" not in script  # no other kind of address is a link


async def test_a_phone_never_mixes_a_file_it_kept_with_a_new_one(hass, console, hass_client, tmp_path):
    """2026-12-23, on a real phone: the new page asked an old file it had kept for something that wasn't in it."""
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    from custom_components.console import SERVED, _served_from

    client, served = await hass_client(), hass.data[SERVED]
    urls = [item["url"] for item in hass.data[LOVELACE_DATA].resources.async_items()]
    panel = hass.data["frontend_panels"]["console"].config["_panel_custom"]["module_url"]
    assert all(url.startswith(f"{served}/") for url in [*urls, panel])
    for name in ("console.js", "console-hearth.js", "fonts/figtree-latin-wght-normal.woff2"):
        kept, still = await client.get(f"{served}/{name}"), await client.get(f"/console_static/{name}")
        assert kept.status == 200 and "max-age" in kept.headers["Cache-Control"]
        assert still.status == 200  # a page that has been open since before the update
    (tmp_path / "a.js").write_text("one")
    before = _served_from(tmp_path)
    assert _served_from(tmp_path) == before
    (tmp_path / "a.js").write_text("two")
    assert _served_from(tmp_path) != before


def test_every_file_a_page_loads_is_the_one_beside_it():
    import re

    www = Path(__file__).parent.parent / "custom_components/console/www"
    for path in www.glob("*.js"):
        found = re.findall(r"""^import (?:.* from )?"(.+?)";|await import\((.+?)\)""", path.read_text(), re.MULTILINE)
        for named in (first or later.strip('"') for first, later in found):
            assert re.fullmatch(r"\./[\w-]+\.js", named) and (www / named).exists(), (path.name, named)
