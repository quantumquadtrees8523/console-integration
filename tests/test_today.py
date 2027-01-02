"""The main screen's cards (what in this house is worth a tap right now) and the tip of the day."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import inspect
from types import SimpleNamespace

from homeassistant.components import recorder
from homeassistant.components.recorder import history
from homeassistant.core import State
from homeassistant.util import dt as dt_util
import pytest

from custom_components.console import kept, today as T, wording

from .test_suggestions import _switching, _thing

FRIDAY = datetime(2027, 1, 1, 21, 0)


def card(name: str, kind: str = "light", on: bool = False) -> T.Card:
    return T.Card(f"{kind}.{name.lower()}", kind, name, [f"{kind}.{name.lower()}"], on)


def now(used=None, at: datetime = FRIDAY, dark: bool = False) -> T.Now:
    return T.Now(at, dark, used or {}, at.date() - timedelta(days=28))


def test_what_is_usual_for_this_day_and_time_comes_first():
    fridays = [FRIDAY - timedelta(days=7 * n, minutes=20) for n in (1, 2, 3, 4)]
    mornings = [FRIDAY.replace(hour=7) - timedelta(days=n) for n in range(1, 28)]
    used = {"light.den": fridays, "light.bath": mornings}
    names = [(c.name, why) for c, why in T.choose([card("Bath"), card("Den"), card("Attic")], now(used))]
    assert names[0] == ("Den", "Usual for Fridays around now")
    morning = T.choose([card("Bath"), card("Den")], now(used, FRIDAY.replace(hour=7)))
    assert (morning[0][0].name, morning[0][1]) == ("Bath", "Usual for weekdays around now")
    saturday = T.choose([card("Den"), card("Attic")], now(used, FRIDAY + timedelta(days=1)))
    assert all("Usual" not in why for _, why in saturday)


def test_around_now_goes_past_midnight_and_one_day_is_not_a_habit():
    late = datetime(2027, 1, 1, 0, 10)
    used = {"light.den": [late - timedelta(days=7 * n, minutes=30) for n in (1, 2, 3)]}
    assert T._near(used["light.den"][0], late) and not T._near(late + timedelta(hours=2), late)
    assert T.habit(card("Den"), now({"light.den": [FRIDAY - timedelta(days=7)]})) is None


def test_on_dark_and_used_each_count_and_only_a_light_needs_no_reason():
    assert T.on_now(card("Den", on=True), now())[1] == ""
    assert T.on_now(card("Den", on=True), now(at=FRIDAY.replace(hour=23)))[1] == "Still on"
    assert T.dark(card("Den"), now(dark=True))[1] == "It's dark out" and T.dark(card("Fan", "fan"), now(dark=True)) is None
    chosen = T.choose([card("Plug", "switch"), card("Den")], now())
    assert [(c.name, why) for c, why in chosen] == [("Den", "")]


def test_at_most_four_and_a_mix_when_there_is_one():
    lights = [card(f"L{n}", on=True) for n in range(6)]
    assert len(T.choose(lights, now())) == 4
    chosen = T.choose([*lights, card("Plug", "switch", on=True)], now())
    assert [c.kind for c, _ in chosen].count("switch") == 1 and len(chosen) == 4


def test_another_signal_is_one_more_function(monkeypatch):
    monkeypatch.setattr(T, "SIGNALS", (*T.SIGNALS, lambda c, _now: (200, "Guests are coming") if c.name == "Porch" else None))
    assert [(c.name, why) for c, why in T.choose([card("Den", on=True), card("Porch")], now())][0] == ("Porch", "Guests are coming")


@pytest.mark.parametrize(("before", "after", "used"), [
    ("off", "on", True), ("on", "on", False), ("unavailable", "on", False), ("on", "off", False), (None, "on", False),
])  # fmt: skip
def test_only_really_turning_on_is_a_use(before, after, used):
    assert T.turned_on(State("light.den", before) if before else None, State("light.den", after)) is used


def test_a_scene_is_used_each_time_it_runs():
    assert T.turned_on(State("scene.a", "unknown"), State("scene.a", "2027-01-01T20:00:00+00:00"))
    assert not T.turned_on(State("scene.a", "2027-01-01T20:00:00+00:00"), State("scene.a", "unavailable"))


def test_a_new_tip_every_day_that_fits_the_house():
    everything = {need for t in wording.TIPS for need in t.get("needs", ())}
    days = [T.tip(date(2027, 1, 1) + timedelta(days=n), everything)["text"] for n in range(len(wording.TIPS))]
    assert len(set(days)) == len(wording.TIPS)
    bare = {T.tip(date(2027, 1, 1) + timedelta(days=n), set())["text"] for n in range(40)}
    assert bare == {t["text"] for t in wording.TIPS if not t.get("needs")} and len(bare) >= 3


async def test_the_screen_gets_cards_by_room_and_a_tap_switches_them(hass, console, hass_ws_client, hass_admin_user):
    calls = _switching(hass)
    _thing(hass, "light.den", "off", "Den lamp", "Den")
    _thing(hass, "light.desk", "on", "Desk", "Den")
    _thing(hass, "light.hall", "on", "Hall light", "Hall")
    _thing(hass, "switch.pump", "off", "Pump")
    _thing(hass, "lock.front", "unlocked", "Front door")
    client = await hass_ws_client()
    await client.send_json_auto_id({"type": "console/suggestions", "today": True})
    got = (await client.receive_json())["result"]
    assert [(c["id"].split(":")[0], c["name"], c["ids"]) for c in got["cards"]] == [("area", "Den lights", ["light.den", "light.desk"]), ("area", "Hall light", ["light.hall"]), ("light.kitchen", "Kitchen light", ["light.kitchen"])]
    assert got["tip"]["text"] and len(got["suggested"]) == 3
    den = got["cards"][0]["id"]
    for service in ("turn_off", "turn_on"):  # any of it on: off. All of it off: on
        await client.send_json_auto_id({"type": "console/today/press", "card_id": den})
        assert (await client.receive_json())["success"]
        assert calls[-1].service == service and calls[-1].data["entity_id"] == ["light.den", "light.desk"] and calls[-1].context.user_id == hass_admin_user.id
    await client.send_json_auto_id({"type": "console/today/press", "card_id": "lock.front"})
    assert (await client.receive_json())["error"]["message"] == wording.CARD_GONE
    await client.send_json_auto_id({"type": "console/suggestions"})
    assert "cards" not in (await client.receive_json())["result"]  # the settings page doesn't need them


async def test_what_the_house_rules_keep_from_someone_is_no_card_of_theirs(hass, console, monkeypatch):
    calls = _switching(hass)
    _thing(hass, "light.den", "on", "Den lamp", "Den")

    async def holds(_hass, user_id):
        return None if user_id == "admin" else lambda things, action=None: "kept" if "light.den" in things else None

    monkeypatch.setattr(kept, "holds", holds)
    mine = await console.today.listing(admin=True, agent=True, user_id="admin")
    theirs = await console.today.listing(admin=False, agent=True, user_id="kid")
    assert [c["name"] for c in mine["cards"]] == ["Den lamp", "Kitchen light"] and [c["name"] for c in theirs["cards"]] == ["Kitchen light"]
    with pytest.raises(T.Refused):
        await console.today.press(mine["cards"][0]["id"], "kid")
    assert not calls


async def test_habits_are_read_from_home_assistants_own_history(hass, console, monkeypatch):
    start = dt_util.utcnow() - timedelta(days=3)
    at = lambda state, **after: State("light.den", state, last_changed=start + timedelta(**after))  # noqa: E731
    rows = [at("off"), at("on", minutes=5), at("on", minutes=5), at("unavailable", days=1), at("on", days=1, minutes=1), at("off", days=2), at("on", days=2, minutes=5)]
    takes = inspect.signature(history.get_significant_states)

    def read(*args):
        asked = takes.bind(*args).arguments  # as Home Assistant really takes it
        assert asked["entity_ids"] == ["light.den"] and asked["no_attributes"] is True and asked["include_start_time_state"] is False
        return {"light.den": rows}

    monkeypatch.setattr(history, "get_significant_states", read)
    monkeypatch.setattr(recorder, "get_instance", lambda _hass: SimpleNamespace(async_add_executor_job=hass.async_add_executor_job))
    hass.config.components.add("recorder")
    await console.today._read(["light.den"])
    assert console.today._used == {"light.den": [dt_util.as_local(start + timedelta(minutes=5)), dt_util.as_local(start + timedelta(days=2, minutes=5))]}
    assert console.today._since == dt_util.as_local(start).date()
    monkeypatch.setattr(history, "get_significant_states", lambda *_: 1 / 0)  # a broken history never holds the screen up
    await console.today._read(["light.den"])
    assert console.today._used == {} and console.today._since is None
