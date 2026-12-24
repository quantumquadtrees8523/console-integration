"""Console says it's on it when an answer is going to take a while, and only then (owner, 2026-12-24: "when the agent
begins thinking and it looks like the latency is about to boom we should send a small acknowledgement")."""

from __future__ import annotations

import asyncio
import json

import pytest

from custom_components.console import conversation, openrouter, router, wording

from .conftest import ask, link
from .test_chat import chat, kinds

WHY = "why does the hallway get so cold at night"  # needs thinking about
LOOK = "is the garden doing what the garden does"  # can be answered straight away
ALL = {words for some in wording.FIRST_WORDS.values() for words in some}


@pytest.fixture
async def slowly(hass, console, model, monkeypatch):
    """The model takes `slowly.wait` seconds before each answer, after the words in `slowly.words`, which it says once."""
    await ask(hass, "is the kitchen light on")  # the first request in a house that has just started takes longer at home
    monkeypatch.setattr(conversation, "FIRST_S", 0.1)
    monkeypatch.setattr(conversation, "FIRST_LATE_S", 0.3)

    class Slowly:
        wait, words = 0.2, ""

    async def complete(*args, on_delta=None, **kwargs):
        if on_delta:
            on_delta("text", Slowly.words)
            Slowly.words = ""
        await asyncio.sleep(Slowly.wait)
        return await model.complete(*args, on_delta=on_delta, **kwargs)

    monkeypatch.setattr(openrouter, "complete", complete)
    return Slowly


def first(events: list[dict]) -> list[str]:
    return [e["text"] for e in events if e["kind"] == "first"]


async def test_something_to_think_about_gets_a_word_first(hass, console, model, slowly, hass_ws_client, hass_admin_user):
    link(console)
    model.say("The window behind the sofa is open. [[troubleshooting]]")
    asked, events = await chat(hass, hass_ws_client, WHY)
    assert first(events) == ["Good question. Let me figure that out."]
    assert kinds(events).index("first") < kinds(events).index("text")
    assert events[-1]["reply"] == "The window behind the sofa is open."  # beside the answer, not a part of it
    kept = console.history.page(hass_admin_user.id, asked["thread_id"])["messages"][-1]
    assert kept["text"] == "The window behind the sofa is open." and kept["meta"]["first"] == first(events)[0]
    assert all(step["title"] != first(events)[0] for step in kept["steps"])
    row = console.timings.rows[-1]
    assert 100 <= row["first_words_ms"] < 300 and not any(words in json.dumps(console.timings.rows) for words in ALL)

    model.say("Close it at ten. [[status]]")  # and the model never reads that it said so
    await chat(hass, hass_ws_client, "and what should I do about it", thread_id=asked["thread_id"])
    assert not any(words in json.dumps(model.calls) for words in ALL)


async def test_a_quick_answer_comes_alone(hass, console, model, slowly, lights_off, hass_ws_client):
    link(console)
    slowly.wait = 0.02
    model.say("The window is open. [[status]]")
    _, thought = await chat(hass, hass_ws_client, WHY)
    _, home = await chat(hass, hass_ws_client, "turn off the kitchen light")
    slowly.wait = 0.2  # later than a hard one may be, and in time for an easy one
    model.say("It is. [[status]]")
    _, easy = await chat(hass, hass_ws_client, LOOK)
    assert first(thought) == first(home) == first(easy) == []
    assert "first_words_ms" not in console.timings.rows[-1]


async def test_an_easy_one_that_takes_too_long_gets_one_too(hass, console, model, slowly, hass_ws_client):
    link(console)
    slowly.wait = 0.45
    model.say("It is. [[status]]")
    _, events = await chat(hass, hass_ws_client, LOOK)
    assert first(events) == ["Let me check."]


async def test_on_a_call_it_is_said_at_once(hass, console, model, slowly, hass_ws_client):
    link(console)
    slowly.wait = 0.05  # sooner than a chat would say it
    model.say("The window is open. [[status]]")
    _, events = await chat(hass, hass_ws_client, WHY, spoken=True)
    assert len(first(events)) == 1 and console.timings.rows[-1]["first_words_ms"] < 100


async def test_not_while_there_is_something_to_read(hass, console, model, slowly, hass_ws_client):
    link(console)
    slowly.words = "The window "
    model.say("is open. [[status]]")
    _, events = await chat(hass, hass_ws_client, WHY)
    assert first(events) == []


async def test_words_that_turn_out_not_to_be_the_answer_dont_count(hass, console, model, slowly, hass_ws_client):
    link(console)
    slowly.words = "Let me see"
    model.call_tool("console_escalate", {"reason": "hard"})
    model.say("The window is open. [[status]]")
    _, events = await chat(hass, hass_ws_client, WHY)
    assert [kind for kind in kinds(events) if kind in ("reset", "first", "text")][:4] == ["text", "reset", "first", "text"]


@pytest.mark.parametrize("error", [openrouter.LimitReached("402"), openrouter.KeyRejected("401")])
async def test_not_together_with_bad_news(hass, console, model, slowly, hass_ws_client, error):
    link(console)
    slowly.words, slowly.wait = "Well", 0.2  # it was due while something was being written, which is then taken back
    model.fail(error)
    _, events = await chat(hass, hass_ws_client, WHY)
    assert first(events) == [] and events[-1]["reply"] in (wording.OVER_LIMIT_REPLY, wording.NOT_LINKED_REPLY)


async def test_not_after_stop(hass, console, model, slowly, hass_ws_client):
    link(console)
    slowly.wait = 5
    client = await hass_ws_client(hass)
    await client.send_json({"id": 7, "type": "console/chat", "text": WHY})
    thread = (await client.receive_json())["result"]["thread_id"]
    await client.send_json({"id": 8, "type": "console/chat/cancel", "thread_id": thread})
    seen = []
    while not seen or seen[-1].get("kind") != "done":
        seen.append((await client.receive_json()).get("event") or {})
    await asyncio.sleep(0.15)
    assert "first" not in [event.get("kind") for event in seen]


async def test_a_card_that_opens_the_chat_meanwhile_sees_it(hass, console, model, slowly, hass_ws_client, hass_admin_user):
    link(console)
    slowly.wait = 0.4
    model.say("The window is open. [[status]]")
    turn = asyncio.ensure_future(chat(hass, hass_ws_client, WHY))
    await asyncio.sleep(0.25)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 9, "type": "console/chat/watch", "thread_id": next(iter(console.live))})
    await client.receive_json()
    seen = []
    while not seen or seen[-1]["kind"] != "done":
        seen.append((await client.receive_json())["event"])
    await turn
    assert len(first(seen)) == 1


async def test_only_where_somebody_is_looking_or_listening(hass, console, model, slowly):
    link(console)
    model.say("The window is open. [[status]]")
    assert await ask(hass, WHY) == "The window is open."
    assert "first_words_ms" not in console.timings.rows[-1]


async def test_not_in_a_language_it_doesnt_have_them_in(hass, console, model, slowly, hass_ws_client):
    link(console)
    slowly.wait = 0.45
    model.say("Hace frío. [[status]]")
    _, events = await chat(hass, hass_ws_client, "por qué hace tanto frío en el pasillo por la noche")
    assert first(events) == []


async def test_they_are_taken_in_turn(hass, console, model, slowly, hass_ws_client):
    link(console)
    said = []
    for _ in range(len(wording.FIRST_WORDS["question"]) + 1):
        model.say("The window is open. [[status]]")
        said += first((await chat(hass, hass_ws_client, WHY))[1])
    assert tuple(said) == (*wording.FIRST_WORDS["question"], wording.FIRST_WORDS["question"][0])


def test_the_words_are_short_and_promise_nothing():
    assert set(wording.FIRST_WORDS) == {kind for kind, _ in router._ASKED} | {"do"}
    for words in ALL:
        assert len(words) <= 40, words  # a second or two, read aloud
        assert not any(claim in words.lower() for claim in ("done", "will", "i'll", "sure", "i can", "fixed", "of course")), words


@pytest.mark.parametrize(("text", "kind"), [
    ("why is the hallway so cold at night", "question"),
    ("how do I add a speaker", "question"),
    ("should I worry about the garage door", "question"),
    ("why is the smoke alarm beeping", "urgent"),  # never a "good question"
    ("I smell gas", "urgent"),
    ("mom fell in the bathroom", "urgent"),
    ("set an alarm for seven", "do"),
    ("turn on the fireplace", "do"),
    ("I fell asleep, turn everything off", "do"),
    ("the bedroom fan isn’t working", "trouble"),
    ("why doesn't the porch light come on", "trouble"),
    ("set up a bedtime routine", "make"),
    ("when I get home turn on the porch light", "make"),
    ("when did the front door open", "look"),
    ("can you check if the garage is closed", "look"),
    ("can you turn off the lights?", "do"),
    ("tell me a story", "do"),
    ("Enciende la luz del salón", None),
    ("mach das Licht im Wohnzimmer an", None),
    ("allume la lumière de la cuisine", None),
    ("schakel het licht in de keuken uit", None),
    ("रसोई की बत्ती बंद करो", None),
])  # fmt: skip
def test_the_words_fit_what_was_asked(text, kind):
    assert router.first_words(text) == kind
