"""Anything an agent does outside a chat is listed while it runs and can be stopped (owner, 2026-12-24: "make sure that i
can cancel any agent task with a simple click")."""

from __future__ import annotations

import pytest

from homeassistant.core import Context

from custom_components.console import nudges as N, style as S, tasks, wording

from .conftest import link
from .test_nudges import LAMP, _midday, _phone
from .test_stop import LONG, Thinking, _free
from .test_style import chat
from .test_suggestions import _sunrise


@pytest.fixture
def thinking(model, monkeypatch) -> Thinking:
    from custom_components.console import openrouter

    monkeypatch.setattr(openrouter, "cost_of", _free)
    return Thinking(model, monkeypatch)


async def _follow(client) -> list[dict]:
    await client.send_json({"id": 1, "type": "console/tasks"})
    assert (await client.receive_json())["success"]
    return (await client.receive_json())["event"]["tasks"]


async def _stop(client, n: int, **which) -> bool:
    await client.send_json({"id": n, "type": "console/tasks/stop", **which})
    while (got := await client.receive_json())["type"] != "result":
        pass
    return got["result"]["stopping"]


async def test_a_request_from_assist_is_listed_and_stopped(hass, console, thinking, hass_ws_client):
    from homeassistant.components import conversation

    link(console)
    asked = hass.async_create_task(conversation.async_converse(hass, LONG, None, Context(), agent_id="conversation.console"))
    await thinking.entered.wait()
    client = await hass_ws_client(hass)
    [row] = await _follow(client)
    assert row["title"] == wording.TASKS["automations"] and LONG not in str(row)
    assert await _stop(client, 2, task_id="nobodys") is False and thinking.cut == 0
    assert await _stop(client, 3, task_id=row["id"]) is True
    assert (await asked).response.speech["plain"]["speech"] == "Stopped."
    assert thinking.cut == 1 and console.tasks.running == [] and console.stops == {}


async def test_the_suggestions_run_is_stopped_from_the_settings_page(hass, console, thinking, hass_ws_client, monkeypatch):
    _sunrise(hass, monkeypatch)
    link(console)
    client = await hass_ws_client(hass)
    run = hass.async_create_task(console.suggestions.run(force=True))
    await thinking.entered.wait()
    assert [r["title"] for r in await _follow(client)] == [wording.TASKS["suggestions"]]
    assert await _stop(client, 2, kind="suggestions") is True
    done = await run
    assert done["ran"] is False and done["why"] == "stopped"
    assert thinking.cut == 1 and console.tasks.running == [] and console.stops == {} and not console.suggestions.running


async def test_stopping_the_style_run_stops_everybody_after_too(hass, console, thinking, hass_admin_user, hass_read_only_user):
    link(console)
    for user in (hass_admin_user, hass_read_only_user):
        chat(console, user.id, S.MIN_MESSAGES)
    run = hass.async_create_task(console.style.run())
    await thinking.entered.wait()
    [task] = console.tasks.running
    assert console.tasks.stop(hass_admin_user.id, True, task.id) is True
    assert await run == {"ran": False, "why": "stopped", "people": 0}
    assert len(thinking.model.calls) == 1 and console.tasks.running == [] and console.stops == {}


async def test_a_fix_from_a_notification_is_its_persons_to_stop(hass, console, thinking, hass_admin_user, hass_read_only_user, freezer):
    await _midday(hass, freezer)
    link(console)
    pushes = _phone(hass)
    hass.bus.async_fire(N.PROBLEM, LAMP)
    await hass.async_block_till_done()
    hass.bus.async_fire(N.TAPPED, {"action": "CONSOLE_FIX__device_abc"}, context=Context(user_id=hass_admin_user.id))
    await thinking.entered.wait()
    [row] = console.tasks.view(hass_admin_user.id, False)  # one row, not one for the push and one for its request
    assert row["title"] == wording.TASKS[tasks.FIX]
    assert console.tasks.view(hass_read_only_user.id, False) == []
    assert console.tasks.stop(hass_read_only_user.id, False, row["id"]) is False
    assert console.tasks.stop(hass_admin_user.id, False, row["id"]) is True
    await hass.async_block_till_done()
    assert pushes[-1]["message"] == "Stopped." and console.tasks.running == [] and console.stops == {}


async def test_a_chat_has_its_own_stop_and_isnt_listed_twice(hass, console, thinking, hass_ws_client):
    from .test_stop import Card

    link(console)
    card = Card(await hass_ws_client(hass))
    await card.say(LONG)
    await thinking.entered.wait()
    assert console.tasks.running == []
    assert await card.stop() is True
    await card.until("done")


async def test_a_setup_that_is_working_can_be_stopped_by_an_administrator(hass, console, hass_admin_user, hass_read_only_user):
    from custom_components.console.installer import Setup

    setup = Setup("hue", "Philips Hue", hass_admin_user.id, "en")
    console.installer.setups[setup.id] = setup
    told = []
    console.tasks.listen(lambda: told.append(1))
    [row] = console.tasks.view(hass_admin_user.id, True)
    assert row["title"] == "Setting up Philips Hue"
    assert console.tasks.view(hass_read_only_user.id, False) == [] and not console.tasks.stop(hass_read_only_user.id, False, setup.id)
    assert console.tasks.stop(hass_admin_user.id, True, setup.id) is True
    assert setup.over and console.tasks.view(hass_admin_user.id, True) == [] and told


async def test_the_card_and_the_page_show_a_stop(hass, console, hass_client):
    client = await hass_client()
    card = await (await client.get("/console_static/console-chat-card.js")).text()
    page = await (await client.get("/console_static/console-panel.js")).text()
    assert "console/tasks/stop" in card and "Stop this" in card and "sugg-stop" in page
