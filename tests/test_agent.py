"""One turn through Console's agent: local first, then the cloud agent, then the fallbacks."""

from __future__ import annotations

import json

from custom_components.console import openrouter, wording
from custom_components.console.const import MODEL_FLASH, MODEL_PRO

from .conftest import ask, link


async def test_a_command_the_local_agent_knows_makes_no_model_call(hass, console, model, lights_off):
    link(console)
    reply = await ask(hass, "turn off the kitchen light")
    assert model.calls == []
    assert len(lights_off) == 1 and lights_off[0].data["entity_id"] == ["light.kitchen"]
    assert reply
    month = console.summary()
    assert month["by_route"]["local"] == 1 and month["by_category"]["control"] == 1 and month["spend_usd"] == 0


async def test_anything_else_goes_to_flash_and_its_label_is_counted(hass, console, model):
    link(console)
    model.say("Two lights are on: the kitchen and the hall. [[status]]")
    reply = await ask(hass, "which lights did we leave on downstairs and should I worry")
    assert reply == "Two lights are on: the kitchen and the hall."
    assert [c["model"] for c in model.calls] == [MODEL_FLASH] and model.calls[0]["effort"] == "low"
    month = console.summary()
    assert month["by_route"]["flash"] == 1 and month["by_category"]["status"] == 1
    assert month["spend_usd"] == 0.001


async def test_a_plain_command_the_local_agent_missed_runs_with_thinking_off(hass, console, model):
    link(console)
    model.say("I couldn't find a fountain here. [[control]]")
    await ask(hass, "turn on the fountain")
    assert model.calls[0]["effort"] == "none" and console.summary()["by_route"]["flash_fast"] == 1


async def test_the_model_gets_the_exposed_things_only_with_sunrise(hass, console, model):
    """Without Sunrise the agent uses Home Assistant's own Assist tools, which list the house themselves."""
    link(console)
    model.say("Hello. [[other]]")
    await ask(hass, "tell me something nice about this house")
    names = [tool["function"]["name"] for tool in model.calls[0]["tools"]]
    assert "assist__intent__HassTurnOn" in names and {"look", "act", "change", "search", "hand_off", "ask"} <= set(names) and "console__dashboard" not in names
    assert model.calls[0]["messages"][0]["role"] == "system"


async def test_a_tool_call_is_run_and_its_result_goes_back_to_the_model(hass, console, model, lights_off):
    link(console)
    model.call_tool("assist__intent__HassTurnOff", {"name": "Kitchen light"})
    model.say("The kitchen light is off. [[control]]")
    reply = await ask(hass, "could you make the kitchen dark for the movie")
    assert reply == "The kitchen light is off."
    assert len(lights_off) == 1
    assert model.calls[1]["messages"][-1]["role"] == "tool"
    assert console.summary()["spend_usd"] == 0.002


async def test_when_flash_fails_pro_takes_the_turn(hass, console, model):
    link(console)
    model.fail(openrouter.ModelError("http 500"))
    model.say("Done thinking: nothing is wrong. [[troubleshooting]]")
    reply = await ask(hass, "why does the hallway light keep dropping off the network")
    assert reply == "Done thinking: nothing is wrong."
    assert [c["model"] for c in model.calls] == [MODEL_FLASH, MODEL_PRO]
    assert console.summary()["by_route"]["pro"] == 1


async def test_flash_can_hand_a_hard_case_up_to_pro(hass, console, model):
    link(console)
    model.call_tool("console_escalate", {"reason": "multi-step"})
    model.say("Here's the plan. [[customization]]")
    await ask(hass, "design a full set of routines for a week away and explain each one")
    assert [c["model"] for c in model.calls] == [MODEL_FLASH, MODEL_PRO]
    assert "console_escalate" not in [t["function"]["name"] for t in model.calls[1]["tools"]]


async def test_when_every_model_fails_the_person_is_told_and_nothing_is_claimed(hass, console, model):
    link(console)
    for _ in range(3):
        model.fail(openrouter.ModelError("timeout"))
    reply = await ask(hass, "what should I automate next in this house")
    assert reply == wording.MODEL_FAILED_REPLY
    assert console.summary()["failed"] == 1


async def test_at_eighty_percent_the_banner_names_the_next_tier(hass, console, model):
    link(console, cap=0.05, next={"name": "Standard", "price": "$6.50 a month"}, contact="Surya")
    console.add_spend(0.04)
    await hass.async_block_till_done()
    sensor = hass.states.get("sensor.console_cloud_agent")
    assert sensor.state == "near_limit" and sensor.attributes["banner_kind"] == "warn"
    assert sensor.attributes["banner"] == (
        "You've used 80% of this month's Console agent allowance. Need more? Standard is $6.50 a month: contact Surya."
    )
    model.say("Still here. [[other]]")
    assert await ask(hass, "are you still answering questions today") == "Still here."


async def test_at_the_cap_the_cloud_agent_stops_and_the_house_still_works(hass, console, model, lights_off):
    link(console, cap=0.05)
    console.add_spend(0.05)
    await hass.async_block_till_done()
    sensor = hass.states.get("sensor.console_cloud_agent")
    assert sensor.state == "over_limit" and sensor.attributes["banner_kind"] == "stop"
    assert "paused until" in sensor.attributes["banner"] and "Your house still works" in sensor.attributes["banner"]
    assert await ask(hass, "what should I automate next in this house") == wording.OVER_LIMIT_REPLY
    await ask(hass, "turn off the kitchen light")
    assert model.calls == [] and len(lights_off) == 1


async def test_the_top_tier_is_told_to_contact_surya(hass, console):
    link(console, cap=5.0, tier="pro", tier_name="Pro", next=None, contact="Surya")
    console.add_spend(4.5)
    assert wording.near_limit(90, console.plan).endswith("Need more? Contact Surya.")


async def test_when_the_provider_says_the_key_is_spent_the_agent_stops(hass, console, model):
    link(console)
    model.fail(openrouter.LimitReached("402"))
    assert await ask(hass, "what should I automate next in this house") == wording.OVER_LIMIT_REPLY
    assert console.cloud_state() == "over_limit"
    assert await ask(hass, "and what about the garden") == wording.OVER_LIMIT_REPLY
    assert len(model.calls) == 1


async def test_with_no_key_the_house_still_works(hass, console, model, lights_off):
    """Never linked, or the relay has been out of reach for longer than a key lasts."""
    assert console.cloud_state() == "not_linked"
    assert await ask(hass, "what should I automate next in this house") == wording.NOT_LINKED_REPLY
    await ask(hass, "turn off the kitchen light")
    assert model.calls == [] and len(lights_off) == 1


async def test_an_expired_key_is_not_used(hass, console, model, freezer):
    link(console)
    freezer.tick(7 * 3600)
    assert console.cloud_state() == "not_linked"
    assert await ask(hass, "what should I automate next in this house") == wording.NOT_LINKED_REPLY
    assert model.calls == []


async def test_a_new_month_starts_the_allowance_again(hass, console, freezer):
    freezer.move_to("2026-11-30T23:00:00+00:00")
    link(console, cap=0.05)
    console.add_spend(0.05)
    assert console.cloud_state() == "over_limit"
    freezer.move_to("2026-12-01T00:00:01+00:00")
    link(console, cap=0.05)
    assert console.used == 0 and console.cloud_state() == "ok"
    assert console.summary("2026-11")["spend_usd"] == 0.05


async def test_nothing_a_person_says_is_kept(hass, console, model):
    link(console)
    model.say("I won't tell anyone about the surprise party. [[other]]")
    await ask(hass, "remember the surprise party for Priya on Saturday")
    await console.async_save_now()
    kept = json.dumps(console.data)
    assert "Priya" not in kept and "surprise" not in kept
    assert set(console.summary()) == {"period", "spend_usd", "turns", "ok", "failed", "by_route", "by_category", "by_agent"}


async def test_a_house_runs_on_deepseek_or_glm_and_falls_back_on_the_other(hass, console, model):
    """Owner, 2026-12-23: "we are building around deepseek and glm"."""
    from custom_components.console import preferences
    from custom_components.console.const import GLM_FLASH, GLM_PRO

    link(console)
    for _ in range(2):
        model.fail(openrouter.ModelError("http 502"))
    model.say("Here's an idea. [[customization]]")
    assert await ask(hass, "what should I automate next in this house") == "Here's an idea."
    assert [c["model"] for c in model.calls] == [MODEL_FLASH, MODEL_PRO, GLM_FLASH]
    preferences.change(console, "models", "GLM")
    model.calls.clear()
    for _ in range(2):
        model.fail(openrouter.ModelError("http 502"))
    model.say("Another one. [[customization]]")
    assert await ask(hass, "what else should I automate in this house") == "Another one."
    assert [c["model"] for c in model.calls] == [GLM_FLASH, GLM_PRO, MODEL_FLASH]


async def test_what_one_model_already_did_the_next_does_not_do_again(hass, console, model, lights_off):
    """The light is off when both of the house's own models fail: the spare one finishes the reply, told what's done."""
    link(console)
    model.call_tool("assist__intent__HassTurnOff", {"name": "Kitchen light"})
    model.fail(openrouter.ModelError("http 502"))
    model.fail(openrouter.ModelError("http 502"))
    model.say("The kitchen light is off. [[control]]")
    said = await ask(hass, "please could you make the kitchen dark for me when you get a chance and explain why")
    assert len(lights_off) == 1 and "off" in said
    assert len(model.calls) == 4 and len({call["model"] for call in model.calls}) == 3
    for call in model.calls[2:]:  # both of the others were shown what had been done
        assert any(message["role"] == "tool" for message in call["messages"])


async def test_a_model_that_fails_before_doing_anything_leaves_a_clean_start(hass, console, model):
    link(console)
    model.fail(openrouter.ModelError("http 502"))
    model.say("Fine. [[other]]")
    await ask(hass, "why does the house feel so cold in the mornings lately")
    assert [message["role"] for message in model.calls[1]["messages"]] == [message["role"] for message in model.calls[0]["messages"]]


LONG = "please look through the whole house and tell me what I should tidy up and why"


async def test_a_request_going_in_circles_is_ended_with_what_it_found(hass, console, model):
    """GLM, 2026-12-23: 48 model calls for one request, 12 cents, and no answer."""
    link(console)
    for _ in range(3):
        model.call_tool("console__settings", {"op": "list"})
    model.say("I looked at the house and found nothing to tidy. [[status]]")
    said = await ask(hass, LONG)
    assert said == "I looked at the house and found nothing to tidy."
    assert len(model.calls) == 4 and len({call["model"] for call in model.calls}) == 1  # nobody starts it all over
    assert model.calls[2]["tools"] and model.calls[3]["tools"] == []  # the last call can only answer
    assert "what isn't" in model.calls[3]["messages"][-1]["content"]
    model.say("Yes. [[other]]")
    await ask(hass, "and is that everything you can think of, or is there something else to look at")
    assert "no tools any more" not in json.dumps(model.calls[-1]["messages"])  # said once, never kept in the chat


async def test_a_request_that_costs_too_much_or_takes_too_long_is_wrapped_up(hass, console, model, monkeypatch):
    from custom_components.console import conversation

    link(console)
    for limit in ("TURN_USD", "TURN_S"):
        with monkeypatch.context() as patched:
            patched.setattr(conversation, limit, 0.0)
            model.calls.clear()
            model.say("I'd need longer for that. [[other]]")
            assert await ask(hass, LONG) == "I'd need longer for that."
            assert [call["tools"] for call in model.calls] == [[]]


async def test_a_tool_that_never_comes_back_ends_the_request_and_says_some_may_be_done(hass, console, model, monkeypatch):
    import asyncio

    from custom_components.console import conversation, tools

    async def never(*_args):
        await asyncio.Event().wait()

    monkeypatch.setattr(tools.SettingsTool, "async_call", never)
    monkeypatch.setattr(conversation, "TOOL_S", 0.05)
    monkeypatch.setattr(conversation, "TURN_S", 1.5)  # room for a busy machine before the tool is even called
    monkeypatch.setattr(conversation, "WRAP_UP_S", 0.3)
    link(console)
    model.call_tool("console__settings", {"op": "list"})
    assert await ask(hass, LONG) == wording.MODEL_FAILED_PARTWAY
    assert len(model.calls) == 1  # no other model starts on it with half the answers missing


async def test_blinking_a_light_is_not_going_in_circles(hass, console, model, lights_off):
    link(console)
    for _ in range(5):
        model.call_tool("assist__intent__HassTurnOff", {"name": "Kitchen light"})
    model.say("Done. [[control]]")
    assert await ask(hass, "please could you blink the kitchen light five times so that everyone upstairs comes down") == "Done."
    assert len(lights_off) == 5
