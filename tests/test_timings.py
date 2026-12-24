"""How long things take: every agent interaction leaves its times on the box, and never what was said."""

from __future__ import annotations

import json
import time

from custom_components.console import openrouter, router, toolbox
from custom_components.console.const import MAX_PRICE, MODEL_FLASH, MODEL_PRO, OPENROUTER_URL

from .conftest import ask, link


def _names(call) -> set[str]:
    return {t["function"]["name"].split("__")[-1] for t in call["tools"]}


async def test_a_turn_leaves_its_steps_and_times(hass, console, model, lights_off):
    link(console)
    model.call_tool("assist__intent__HassTurnOff", {"name": "Kitchen light"})
    model.say("The kitchen light is off. [[control]]")
    await ask(hass, "could you make the kitchen dark for the movie")
    [row] = console.timings.rows
    assert row["kind"] == "turn" and row["route"] == "flash" and row["ok"] is True
    assert len(row["models"]) == 2 and row["models"][0]["provider"] == "Test" and row["models"][0]["tools"] > 0
    assert len(row["tools"]) == 1 and row["ms"] >= 0 and row["home_ms"] >= 0
    report = console.timings.report()
    assert report["turns_by_route"]["flash"]["n"] == 1 and report["model_calls_per_turn"] == 2
    assert report["prompt_cached_share"] == 0.5


async def test_a_turn_handled_at_home_is_timed_too(hass, console, model, lights_off):
    await ask(hass, "turn off the kitchen light")
    [row] = console.timings.rows
    assert row["route"] == "local" and row["models"] == []


async def test_nothing_said_is_in_the_timings(hass, console, model, lights_off):
    link(console)
    model.call_tool("assist__intent__HassTurnOff", {"name": "Kitchen light"})
    model.say("The marmalade lamp is off. [[control]]")
    await ask(hass, "could you make the kitchen dark for the pelican movie")
    kept = json.dumps(console.timings.rows).lower()
    for word in ("kitchen", "pelican", "marmalade", "light.", "movie"):
        assert word not in kept, word


async def test_erasing_consoles_data_erases_the_timings(hass, console, model):
    from custom_components.console import wipe

    console.timings.add("say", ms=5)
    await wipe.erase_data(hass, wipe.WORDS_DATA)
    assert console.timings.rows == []


async def test_other_agents_tool_times_are_kept(hass, console, monkeypatch):
    now = time.time()
    calls = [{"ts": now + 1, "tool": "house_map", "args": {"room": "Den"}, "ms": 40}, {"ts": now + 3, "tool": "act", "args": {}, "ms": 900}]
    monkeypatch.setattr(console.others, "_calls", lambda: calls)
    assert console.others.scan(now + 500) == 1
    [row] = [r for r in console.timings.rows if r["kind"] == "other_agent"]
    assert [t["ms"] for t in row["tools"]] == [40, 900] and 2800 <= row["ms"] <= 3000
    assert "Den" not in json.dumps(row)


async def test_the_card_can_send_only_the_times_of_a_call(hass, console, hass_client):
    client = await hass_client()
    url = "/api/console/voice/timing"
    good = {"hear_ms": 300, "reply_ms": 1500, "say_ms": 400, "total_ms": 2200}
    assert (await client.post(url, json=good | {"text": "secret words"})).status == 200
    assert "secret" not in json.dumps(console.timings.rows) and console.timings.rows[-1]["total_ms"] == 2200
    for bad in ({}, [], good | {"hear_ms": "300"}, good | {"total_ms": -1}, good | {"say_ms": True}):
        assert (await client.post(url, json=bad)).status == 400


async def test_a_request_takes_only_the_tools_it_needs(hass, console, model):
    link(console)
    model.say("Two lights are on. [[status]]")
    await ask(hass, "which lights are on downstairs")
    names = _names(model.calls[0])
    assert {"music", "more_tools", "HassTurnOn"} <= names
    assert not names & {"dashboard", "settings", "about", "connect", "chat_history"}
    assert model.calls[0]["effort"] == "none"


async def test_the_model_can_ask_for_more_tools(hass, console, model):
    link(console)
    model.call_tool("more_tools", {"kind": "dashboards"})
    model.say("Here you are. [[customization]]")
    await ask(hass, "which lights are on downstairs")
    assert "dashboard" not in _names(model.calls[0]) and "dashboard" in _names(model.calls[1])


def test_the_words_of_a_request_choose_its_tools():
    assert "routines" in toolbox.for_text("turn the porch light on every night at sunset")
    assert "dashboards" in toolbox.for_text("add a dashboard for the kids")
    assert "devices" in toolbox.for_text("why is the hall light offline")
    assert "notes_and_skills" in toolbox.for_text("remember that I like it warm")
    assert toolbox.for_text("turn off the lamp") == set()
    assert toolbox.of_tool("get_skill") == toolbox.ALL and not toolbox.offered(toolbox.MORE, set(toolbox.ALL))
    assert toolbox.offered("some_other_integrations_tool", set()) and toolbox.offered("act", set())


def test_the_skill_index_is_left_out_until_needed():
    system = "Rules\n\nSkills (get_skill name=...):\n- welcome: x\n\nMemory (memory_read name=...):\n- people.md"
    assert "welcome" not in toolbox.instructions(system, set()) and "people.md" in toolbox.instructions(system, set())
    assert toolbox.instructions(system, {"notes_and_skills"}) == system


def test_only_requests_that_need_it_get_thinking():
    for text in ("what's on right now", "is the front door locked", "what's the temperature upstairs"):
        assert not router.needs_thought(text), text
    for text in ("why is the hall light offline", "every night at ten turn the porch off", "what should I automate next"):
        assert router.needs_thought(text), text


async def test_the_soonest_provider_is_asked_for_within_a_price(hass, aioclient_mock):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    aioclient_mock.post(
        f"{OPENROUTER_URL}/chat/completions",
        json={"provider": "Quick", "usage": {"cost": 0.001, "prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 4}},
              "choices": [{"message": {"role": "assistant", "content": "Hi"}}]},
    )  # fmt: skip
    inference = {"base_url": OPENROUTER_URL, "key": "k"}
    done = await openrouter.complete(async_get_clientsession(hass), inference, MODEL_FLASH, [], [], "none", chat="console-abc")
    sent = aioclient_mock.mock_calls[0][2]
    assert sent["provider"] == {"sort": "latency", "max_price": MAX_PRICE[MODEL_FLASH]} and MODEL_PRO in MAX_PRICE
    assert sent["session_id"] and "console-abc" not in sent["session_id"]
    assert done.stats["provider"] == "Quick" and done.stats["cached_tokens"] == 4


async def test_a_request_that_turns_out_long_gets_thinking_and_more_always_does(hass, console, model):
    link(console)
    for wanted, efforts in ((None, ["none", "none", "none", "low"]), ("more", ["high"] * 4)):
        if wanted:
            console.data["preferences"]["thinking"] = wanted
        model.calls.clear()
        for n in range(3):
            model.call_tool("more_tools", {"kind": "routines"}, f"call_{n}")
        model.say("Two lights are on. [[status]]")
        await ask(hass, "which lights are on downstairs")
        assert [c["effort"] for c in model.calls] == efforts
