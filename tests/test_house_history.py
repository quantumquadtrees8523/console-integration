"""The house's own history on the box: what is kept and what isn't, its fixed size, and that it's forgotten when asked."""

from __future__ import annotations

from datetime import timedelta
import inspect
from types import SimpleNamespace

from homeassistant.components import recorder
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.recorder import history
from homeassistant.core import Context, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest

from custom_components.console import house_history as H, wipe
from custom_components.console.const import DOMAIN

from .test_suggestions import _thing


def rows(kept: H.HouseHistory) -> list[tuple[str, str, int, int]]:
    """Oldest first: the thing, its state, who, the value."""
    return [(kept.things[t], H.STATES[s], who, value) for _, t, s, who, value in kept.newest_first()][::-1]


@pytest.mark.parametrize(("before", "after", "kept"), [
    (State("light.a", "off"), State("light.a", "on", {"brightness": 128}), ("on", 128)),
    (State("light.a", "on", {"brightness": 9}), State("light.a", "on", {"brightness": 128}), None),
    (State("light.a", "unavailable"), State("light.a", "on"), None), (State("light.a", "on"), State("light.a", "unavailable"), None),
    (None, State("light.a", "on"), None),
    (State("cover.a", "open"), State("cover.a", "closing"), None), (State("cover.a", "closing"), State("cover.a", "closed"), ("closed", 0)),
    (State("scene.a", "unknown"), State("scene.a", "2027-01-01T20:00:00+00:00"), ("ran", 0)),
    (State("climate.a", "heat", {"temperature": 20}), State("climate.a", "heat", {"temperature": 21.5}), ("heat", 215)),
    (State("climate.a", "heat", {"temperature": 20}), State("climate.a", "heat", {"temperature": 20, "current_temperature": 19}), None),
    (State("media_player.a", "off"), State("media_player.a", "something new"), ("other", 0)),
])  # fmt: skip
def test_only_something_really_switched_is_kept(before, after, kept):
    got = H.what(before, after)
    assert (got and (H.STATES[got[0]], got[1])) == kept


async def test_it_keeps_who_did_what_and_only_what_the_house_shares(hass, console):
    kept = console.house_history
    _thing(hass, "light.den", "off", "Den lamp")
    hass.states.async_set("light.secret", "off")
    async_expose_entity(hass, "conversation", "light.secret", False)
    hass.states.async_set("binary_sensor.door", "off")
    await hass.async_block_till_done()
    hass.states.async_set("light.den", "on", context=Context(user_id="ada"))
    hass.states.async_set("light.den", "off", context=Context(parent_id="a routine"))
    hass.states.async_set("light.den", "on")
    hass.states.async_set("light.secret", "on")
    hass.states.async_set("binary_sensor.door", "on")
    await hass.async_block_till_done()
    assert rows(kept) == [("light.den", "on", 2, 0), ("light.den", "off", H.ROUTINE, 0), ("light.den", "on", H.SOMEBODY, 0)]
    await kept.forget("ada")
    assert kept.people == [""] and len(kept) == 3

    er.async_get(hass).async_update_entity("light.den", new_entity_id="light.study")
    await hass.async_block_till_done()
    assert kept.things == ["light.study"]


async def test_it_is_there_after_a_restart_and_only_what_is_new_is_written(hass, console, monkeypatch):
    kept = console.house_history
    _thing(hass, "light.den", "off", "Den lamp")
    hass.states.async_set("light.den", "on")
    await hass.async_block_till_done()
    await kept.save()
    wrote = []
    write = kept._write_file
    monkeypatch.setattr(kept, "_write_file", lambda header, new, whole: (wrote.append((len(new), whole)), write(header, new, whole)))
    await kept.save()
    hass.states.async_set("light.den", "off")
    await hass.async_block_till_done()
    await kept.save()
    assert wrote == [(1, None)]  # nothing the first time, one record the second
    assert kept._path.stat().st_mode & 0o077 == 0

    again = H.HouseHistory(hass, console.now)
    await again.async_load()
    assert rows(again) == rows(kept) and len(again) == 2
    kept._path.write_bytes(b"cut short")
    await again.async_load()
    broken = H.HouseHistory(hass, console.now)
    await broken.async_load()
    assert len(broken) == 0  # a file that isn't whole is left out, and it starts again


async def test_ten_years_of_a_busy_house_is_the_same_size(hass, console):
    kept = console.house_history
    now = dt_util.utcnow().timestamp()
    for i in range(H.SLOTS + 1000):
        kept._add(now - (H.SLOTS + 1000 - i) * 290, f"light.l{i % 60}", 2, 0, 0)
    for i in range(H.THINGS_MOST + 500):
        kept._add(now, f"switch.s{i}", 1, 0, 0)
    assert len(kept) == H.SLOTS and len(kept.things) == H.THINGS_MOST
    await kept.save()
    assert kept._path.stat().st_size == H.HEADER.size + H.SLOTS * 12 < 3_200_000
    at = dt_util.as_local(dt_util.utcnow())
    uses = kept.uses(at, 60, 56, 28)
    assert uses.since == at.date() - timedelta(days=56) and uses.often["light.l1"] > 100 and uses.near["light.l1"]


async def test_what_routines_do_is_no_habit(hass, console):
    kept, at = console.house_history, dt_util.as_local(dt_util.utcnow())
    for day in (14, 7):
        when = (at - timedelta(days=day)).timestamp()
        kept._add(when, "light.den", 2, H.SOMEBODY, 0)
        kept._add(when, "light.hall", 2, H.ROUTINE, 0)
        kept._add(when + 7200, "light.late", 2, H.SOMEBODY, 0)
        kept._add(when, "light.off", 1, H.SOMEBODY, 0)
    uses = kept.uses(at, 60, 56, 28)
    assert {k: len(v) for k, v in uses.near.items()} == {"light.den": 2}
    assert uses.often == {"light.den": 2, "light.late": 2}


async def test_it_starts_with_what_home_assistant_has_and_later_only_with_what_it_missed(hass, console, monkeypatch):
    _thing(hass, "light.den", "on", "Den lamp")
    start = dt_util.utcnow() - timedelta(days=3)
    at = lambda state, **after: State("light.den", state, last_changed=start + timedelta(**after))  # noqa: E731
    past = [at("off"), at("on", minutes=5), at("on", minutes=5), at("unavailable", days=1), at("on", days=1, minutes=1), at("off", days=2)]
    takes, asked = inspect.signature(history.get_significant_states), []

    def read(*args):
        asked.append(takes.bind(*args).arguments)  # as Home Assistant really takes it
        assert "light.den" in asked[-1]["entity_ids"] and asked[-1]["no_attributes"] is True
        return {"light.den": past}

    monkeypatch.setattr(history, "get_significant_states", read)
    monkeypatch.setattr(recorder, "get_instance", lambda _hass: SimpleNamespace(async_add_executor_job=hass.async_add_executor_job))
    hass.config.components.add("recorder")
    kept = H.HouseHistory(hass, console.now)
    kept._waiting = [(dt_util.utcnow().timestamp(), "light.den", 2, 0, 0)]  # happened while the past was being read
    await kept._catch_up(hass)
    assert rows(kept) == [("light.den", "on", 0, 0), ("light.den", "off", 0, 0), ("light.den", "on", 0, 0)]
    last = next(kept.newest_first())[0]
    kept._waiting = []
    await kept._catch_up(hass)
    assert asked[-1]["start_time"].timestamp() == last + 1 and len(kept) == 3
    monkeypatch.setattr(history, "get_significant_states", lambda *_: 1 / 0)  # without a past it goes on from now
    kept._waiting = []
    await kept._catch_up(hass)
    assert kept._waiting is None and len(kept) == 3


async def test_erasing_consoles_data_erases_it_and_the_past_isnt_read_back_in(hass, console):
    kept = console.house_history
    _thing(hass, "light.den", "off", "Den lamp")
    hass.states.async_set("light.den", "on", context=Context(user_id="ada"))
    await hass.async_block_till_done()
    await kept.save()
    assert kept._path.is_file()
    await wipe.erase_data(hass, wipe.WORDS_DATA)
    assert len(kept) == 0 and not kept._path.exists() and kept.things == [] and kept.people == []
    again = H.HouseHistory(hass, console.now)
    await again.async_load()
    assert again._erased > 0
    hass.states.async_set("light.den", "off")  # and it goes on from here
    await hass.async_block_till_done()
    assert len(kept) == 1


async def test_what_is_new_is_saved_when_console_stops(hass, console):
    _thing(hass, "light.den", "off", "Den lamp")
    hass.states.async_set("light.den", "on")
    await hass.async_block_till_done()
    kept = console.house_history
    assert await hass.config_entries.async_unload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    assert kept._path.is_file() and kept._saved == 1
