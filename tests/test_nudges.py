"""Nudges: what Console tells the phones without being asked (a problem Sunrise heard, with Try to fix and
Show me how), quiet hours, how far the setup has got, and Home Assistant's outside address."""

from __future__ import annotations

from datetime import timedelta

from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.core import Context, HomeAssistant

from custom_components.console import nudges as N, wording

from .conftest import link

LAMP = {"id": "device_abc", "kind": "device", "name": "Hall lamp", "area": "Hall", "minutes": 10, "guarded": False}
LOCK = {"id": "device_lock", "kind": "device", "name": "Side door lock", "area": None, "minutes": 10, "guarded": True}


def _phone(hass: HomeAssistant) -> list[dict]:
    got: list[dict] = []

    async def phone(call):
        got.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_pixel", phone)
    return got


async def _midday(hass, freezer) -> None:
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-11-29 12:00:00+00:00")


def test_quiet_hours_may_run_past_midnight():
    from datetime import datetime

    at = lambda h, m=0: datetime(2026, 11, 29, h, m)  # noqa: E731
    assert N.in_quiet(at(23), N.QUIET) and N.in_quiet(at(3), N.QUIET) and N.in_quiet(at(6, 59), N.QUIET)
    assert not N.in_quiet(at(7), N.QUIET) and not N.in_quiet(at(21, 59), N.QUIET)
    assert N.in_quiet(at(13), ("12:00", "14:00")) and not N.in_quiet(at(15), ("12:00", "14:00"))


async def test_a_problem_is_one_push_with_two_buttons_and_a_lock_only_gets_show_me_how(hass, console, freezer):
    await _midday(hass, freezer)
    pushes = _phone(hass)
    hass.bus.async_fire(N.PROBLEM, LAMP)
    hass.bus.async_fire(N.PROBLEM, LAMP)  # said twice: told once
    hass.bus.async_fire(N.PROBLEM, LOCK)
    await hass.async_block_till_done()
    lamp, lock = pushes
    assert lamp["title"] == "Hall lamp stopped answering" and "10 minutes in the Hall" in lamp["message"]
    assert [a["title"] for a in lamp["data"]["actions"]] == ["Try to fix", "Show me how"]
    assert lamp["data"]["actions"][0]["action"] == "CONSOLE_FIX__device_abc" and lamp["data"]["tag"] == "console_problem_device_abc"
    assert lamp["data"]["push"]["badge"] == 1 and lock["data"]["push"]["badge"] == 2  # what's waiting, on the app's badge
    assert [a["title"] for a in lock["data"]["actions"]] == ["Show me how"] and "locks, alarms or garage doors" in lock["message"]


async def test_when_it_answers_again_the_push_is_taken_back_and_a_short_one_says_so(hass, console, freezer):
    await _midday(hass, freezer)
    pushes = _phone(hass)
    hass.bus.async_fire(N.PROBLEM, LAMP)
    await hass.async_block_till_done()
    hass.bus.async_fire(N.CLEARED, {"id": "device_abc"})
    await hass.async_block_till_done()
    assert pushes[1]["message"] == "clear_notification" and pushes[1]["data"]["tag"] == "console_problem_device_abc"
    assert pushes[2]["title"] == "Hall lamp is back" and pushes[2]["data"]["push"]["badge"] == 0
    assert console.nudges.state["problems"] == {}


async def test_nothing_is_pushed_in_quiet_hours_and_what_was_held_goes_out_once_in_the_morning(hass, console, freezer):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-11-29 23:30:00+00:00")
    pushes = _phone(hass)
    hass.bus.async_fire(N.PROBLEM, LAMP)
    hass.bus.async_fire(N.PROBLEM, LOCK)
    await hass.async_block_till_done()
    assert pushes == [] and len(console.nudges.state["held"]) == 2
    hass.bus.async_fire(N.CLEARED, {"id": "device_abc"})  # it came back in the night: nobody is told either thing
    await hass.async_block_till_done()
    assert [p for p in pushes if p["message"] != "clear_notification"] == []
    freezer.move_to("2026-11-30 07:00:00+00:00")
    await console.nudges._morning()  # noqa: SLF001
    await hass.async_block_till_done()
    told = [p for p in pushes if p["message"] != "clear_notification"]
    assert [p["title"] for p in told] == ["Side door lock stopped answering"] and console.nudges.state["held"] == {}


async def test_try_to_fix_is_one_turn_of_the_cloud_agent_and_its_answer_comes_back(hass, console, model, hass_admin_user, freezer):
    await _midday(hass, freezer)
    link(console)
    pushes = _phone(hass)
    hass.bus.async_fire(N.PROBLEM, LAMP)
    await hass.async_block_till_done()
    assert model.calls == []  # watching and telling cost nothing
    model.say("It had dropped off the Wi-Fi. I reloaded it and it answers now. [[troubleshooting]]")
    hass.bus.async_fire(N.TAPPED, {"action": "CONSOLE_FIX__device_abc"}, context=Context(user_id=hass_admin_user.id))
    await hass.async_block_till_done()
    asked = model.calls[0]["messages"][-1]["content"]
    assert "Hall lamp" in asked and "get_skill name=device-diagnosis" in asked and "Never touch a lock" in asked
    answer = pushes[-1]
    assert answer["title"] == "Hall lamp: what I found" and answer["message"].startswith("It had dropped off the Wi-Fi.")
    from homeassistant.components import persistent_notification

    notes = persistent_notification._async_get_or_create_notifications(hass)  # noqa: SLF001
    assert "console_answer_device_abc" in notes  # the whole answer, in Home Assistant's notifications too

    model.say("1. Check its plug. 2. Switch it off and on at the wall. [[troubleshooting]]")
    hass.bus.async_fire(N.TAPPED, {"action": "CONSOLE_HOW__device_abc"}, context=Context(user_id=hass_admin_user.id))
    await hass.async_block_till_done()
    assert "Change nothing in the house." in model.calls[-1]["messages"][-1]["content"]
    assert pushes[-1]["title"] == "Hall lamp: what to check"


async def test_a_button_pressed_when_the_agent_cant_be_used_or_the_problem_is_gone_still_gets_an_answer(hass, console, model, freezer):
    await _midday(hass, freezer)
    pushes = _phone(hass)
    hass.bus.async_fire(N.PROBLEM, LAMP)
    await hass.async_block_till_done()
    hass.bus.async_fire(N.TAPPED, {"action": "CONSOLE_FIX__device_abc"})  # this house isn't linked: no cloud agent
    await hass.async_block_till_done()
    assert pushes[-1]["message"] == wording.NUDGE_NO_AGENT and model.calls == []
    hass.bus.async_fire(N.TAPPED, {"action": "CONSOLE_FIX__something_else"})
    hass.bus.async_fire(N.TAPPED, {"action": "SOMEONE_ELSES_BUTTON"})
    await hass.async_block_till_done()
    assert pushes[-1]["title"] == "That's sorted" and len(pushes) == 3


async def test_the_setup_report_is_counts_and_yes_or_no(hass, console, freezer):
    """What the relay passes to the household's owner as the site's steps: no names, nothing said."""
    await _midday(hass, freezer)
    setup = await console.nudges.setup()
    assert setup == {"welcome": "new", "stage": 0, "claude": False, "phones": 0, "suggestions": 0, "external_url": False}
    link(console)
    _phone(hass)
    console.count_turn("other_agent", "setup", True, agent="other_agents", path="claude")  # Claude used the house's tools
    setup = await console.nudges.setup()
    assert setup["claude"] is True and setup["phones"] == 1
    freezer.tick(timedelta(days=40))  # a new month: Claude having connected is remembered, not counted again
    assert (await console.nudges.setup())["claude"] is True


async def test_nobody_in_the_house_is_asked_to_connect_or_download_anything(hass, console, freezer):
    """Home Assistant shows a notification to everyone who lives there. Owner, 2026-12-23: someone who was
    invited just uses the house, and "should not be asked to download anything"."""
    from homeassistant.components import persistent_notification

    await _midday(hass, freezer)
    for _ in range(3):
        freezer.tick(timedelta(minutes=5))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    said = [str(note) for note in persistent_notification._async_get_or_create_notifications(hass).values()]  # noqa: SLF001
    assert not [note for note in said if "Claude" in note or "app" in note.split()]


async def test_home_assistants_outside_address_becomes_the_site_unless_the_household_set_one(hass, console):
    """Owner, 2026-11-29: "the home assistant local app should point to the fly relay in this configuration"."""
    assert hass.config.external_url is None
    link(console)
    console.apply_relay_config({"site": "https://console.example/"})
    assert await console.nudges.point_home_at_the_site() is True
    assert hass.config.external_url == "https://console.example"
    assert (await console.nudges.setup())["external_url"] is True
    await hass.config.async_update(external_url="https://my-own.example")
    assert await console.nudges.point_home_at_the_site() is False and hass.config.external_url == "https://my-own.example"
