"""Notices for Console's desktop app: the phones' pushes, over the connection the app has open, and their buttons."""

from __future__ import annotations

from datetime import timedelta

import pytest

from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.console import desktop as D, nudges as N, wording

from .conftest import link
from .test_nudges import LAMP, LOCK, _phone

GONE = "console_problem_device_abc"


@pytest.fixture
async def app(hass: HomeAssistant, console, hass_ws_client):
    """The app, listening. Nothing stands yet, and it's no quiet hour."""
    console.nudges.set_quiet("00:00", "00:00")
    socket = await hass_ws_client(hass)
    return socket, await _listen(socket)


async def _listen(socket) -> dict:
    await socket.send_json_auto_id({"type": "console/desktop/notices"})
    answer = await socket.receive_json()
    assert answer["success"], answer
    first = await socket.receive_json()
    assert first["event"]["type"] == "current"
    return first["event"]["notifications"]


async def _next(socket) -> dict:
    return (await socket.receive_json(timeout=5))["event"]


async def _quiet(socket) -> None:
    """Nothing was sent: the next thing heard is the answer to a ping."""
    await socket.send_json_auto_id({"type": "ping"})
    assert (await socket.receive_json(timeout=5))["type"] == "pong"


async def test_a_problem_comes_with_its_buttons_and_goes_when_its_over(hass, app):
    socket, standing = app
    assert standing == {}
    hass.bus.async_fire(N.PROBLEM, LAMP)
    (tag, note), = (await _next(socket))["notifications"].items()
    assert tag == GONE and note["title"] == "Hall lamp stopped answering" and note["url"] == N.HOME
    assert note["actions"] == [{"action": "CONSOLE_FIX__device_abc", "title": "Try to fix"}, {"action": "CONSOLE_HOW__device_abc", "title": "Show me how"}]
    hass.bus.async_fire(N.CLEARED, {"id": "device_abc"})
    assert await _next(socket) == {"type": "removed", "notifications": {GONE: {}}}
    assert [n["title"] for n in (await _next(socket))["notifications"].values()] == ["Hall lamp is back"]


async def test_a_lock_only_ever_gets_show_me_how(hass, app):
    socket, _ = app
    hass.bus.async_fire(N.PROBLEM, LOCK)
    (note,) = (await _next(socket))["notifications"].values()
    assert [one["title"] for one in note["actions"]] == ["Show me how"]


async def test_a_computer_that_slept_hears_what_is_still_true_and_not_what_is_over(hass, console, hass_ws_client, freezer):
    console.nudges.set_quiet("00:00", "00:00")
    for problem in (LAMP, LOCK):
        hass.bus.async_fire(N.PROBLEM, problem)
    await hass.async_block_till_done()
    hass.bus.async_fire(N.CLEARED, {"id": "device_abc"})
    await hass.async_block_till_done()
    socket = await hass_ws_client(hass)
    assert [note["title"] for note in (await _listen(socket)).values()] == ["Side door lock stopped answering"]
    freezer.tick(D.LIFE + timedelta(minutes=1))
    assert console.desktops.current()["notifications"] == {}  # and nothing from yesterday


async def test_quiet_hours_hold_these_too(hass, console, hass_ws_client):
    now = dt_util.now()
    console.nudges.set_quiet(*(f"{now + timedelta(hours=h):%H:%M}" for h in (-1, 1)))
    socket = await hass_ws_client(hass)
    await _listen(socket)
    hass.bus.async_fire(N.PROBLEM, LAMP)
    await hass.async_block_till_done()
    await _quiet(socket)
    await console.nudges._morning()  # noqa: SLF001
    assert list((await _next(socket))["notifications"]) == [GONE]


async def test_try_to_fix_runs_as_the_person_and_the_answer_isnt_said_twice(hass, console, app, model, hass_admin_user):
    socket, _ = app
    link(console)
    pushes = _phone(hass)
    whose = []
    hass.bus.async_listen(N.TAPPED, lambda event: whose.append(event.context.user_id))
    hass.bus.async_fire(N.PROBLEM, LAMP)
    await _next(socket)
    model.say("I reloaded it and it answers now. [[troubleshooting]]")
    await socket.send_json_auto_id({"type": "console/desktop/tapped", "action": "CONSOLE_FIX__device_abc"})
    assert (await socket.receive_json())["success"]
    await hass.async_block_till_done()
    assert whose == [hass_admin_user.id] and len(model.calls) == 1
    assert pushes[-1]["title"] == "Hall lamp: what I found"
    from homeassistant.components import persistent_notification

    assert "console_answer_device_abc" in persistent_notification._async_get_or_create_notifications(hass)  # noqa: SLF001
    await _quiet(socket)  # the app shows Home Assistant's own notifications by itself


async def test_an_answer_that_is_nowhere_else_is_sent(hass, app):
    socket, _ = app
    await socket.send_json_auto_id({"type": "console/desktop/tapped", "action": "CONSOLE_FIX__device_abc"})
    heard = [await socket.receive_json(timeout=5) for _ in range(2)]
    (note,) = next(one["event"] for one in heard if one["type"] == "event")["notifications"].values()
    assert note["message"] == wording.NUDGE_GONE


async def test_only_consoles_own_buttons_are_passed_on(hass, app):
    socket, _ = app
    seen = []
    hass.bus.async_listen(N.TAPPED, seen.append)
    await socket.send_json_auto_id({"type": "console/desktop/tapped", "action": "UNLOCK_THE_DOOR"})
    assert (await socket.receive_json())["error"]["code"] == "not_found"
    await hass.async_block_till_done()
    assert seen == []


async def test_a_link_someone_asked_for_goes_to_them_alone(hass, console, app, hass_admin_user):
    socket, _ = app
    note = {"tag": "console_connect_hue", "title": "Hue needs you", "message": "Tap", "url": "/console-home/add?setup=hue"}
    console.desktops.tell(note, user_id="somebody else")
    await _quiet(socket)
    console.desktops.tell(note, user_id=hass_admin_user.id)
    assert list((await _next(socket))["notifications"]) == ["console_connect_hue"]


async def test_what_is_kept_has_an_end(hass, console, freezer):
    for n in range(D.MOST + 5):
        console.desktops.tell({"tag": f"t{n}", "title": "x", "message": "y"}, stands=True)
    kept = console.desktops.current()["notifications"]
    assert list(kept) == [f"t{n}" for n in range(5, D.MOST + 5)]
    console.desktops.clear()
    assert console.desktops.current()["notifications"] == {}


async def test_an_open_app_goes_on_hearing_after_console_is_reloaded(hass, console, app):
    socket, _ = app
    (entry,) = hass.config_entries.async_entries("console")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    hass.bus.async_fire(N.PROBLEM, LAMP, context=Context())
    assert GONE in (await _next(socket))["notifications"]


async def test_routines_somebody_has_been_through_are_not_brought_up_again(hass, console, app, hass_ws_client, monkeypatch):
    socket, _ = app
    monkeypatch.setattr(console.suggestions, "waiting", lambda: 1)
    console.nudges.suggested(["Hall light at dusk"], 1)
    assert list((await _next(socket))["notifications"]) == [D.SUGGESTED]
    assert list(await _listen(await hass_ws_client(hass))) == [D.SUGGESTED]
    monkeypatch.setattr(console.suggestions, "waiting", lambda: 0)
    assert await _listen(await hass_ws_client(hass)) == {}
