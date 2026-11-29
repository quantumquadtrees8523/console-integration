"""Console's Home dashboard follows the house (CON-65): after the builder renames something, adds or removes a
device, or changes what's exposed, and once the house has settled, an untouched Home dashboard is built again, a
hand-edited one gets the renamed ids rewritten in place, and quick actions and learned sentences keep up."""

from __future__ import annotations

from datetime import timedelta

from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.console import dashboard


async def lamps(hass, *names: str) -> None:
    """Real lights (template lights, with ids in the entity registry), exposed to Assist."""
    lights = [{"name": name, "unique_id": name.lower().replace(" ", "_"), "turn_on": [], "turn_off": []} for name in names]
    assert await async_setup_component(hass, "template", {"template": [{"light": lights}]})
    await hass.async_block_till_done()
    for name in names:
        async_expose_entity(hass, "conversation", "light." + name.lower().replace(" ", "_"), True)


async def settled(hass) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=dashboard.FOLLOW_S + 1))
    await hass.async_block_till_done()


async def home(hass) -> dict:
    return await hass.data[LOVELACE_DATA].dashboards[dashboard.URL_PATH].async_load(False)


def tiles(config: dict) -> list[str]:
    return [c["entity"] for s in config["views"][0].get("sections", []) for c in s["cards"] if c.get("type") == "tile"]


async def test_after_a_rename_the_untouched_home_dashboard_shows_the_new_id(hass, console):
    await lamps(hass, "Kitchen lights")
    await dashboard.ensure(hass, console)
    assert "light.kitchen_lights" in tiles(await home(hass))
    er.async_get(hass).async_update_entity("light.kitchen_lights", new_entity_id="light.kitchen_main")
    await hass.async_block_till_done()
    assert "light.kitchen_lights" in tiles(await home(hass)), "not at once: it waits for the house to settle"
    await settled(hass)
    shown = tiles(await home(hass))
    assert "light.kitchen_main" in shown and "light.kitchen_lights" not in shown


async def test_a_hand_edited_dashboard_gets_the_new_id_in_place_and_keeps_the_rest(hass, console):
    await lamps(hass, "Kitchen lights")
    await dashboard.ensure(hass, console)
    board = hass.data[LOVELACE_DATA].dashboards[dashboard.URL_PATH]
    mine = {"views": [{"title": "Mine", "cards": [{"type": "tile", "entity": "light.kitchen_lights", "name": "Big light"},
                                                  {"type": "entities", "entities": ["light.kitchen_lights", "sun.sun"]}]}]}
    await board.async_save(mine)
    er.async_get(hass).async_update_entity("light.kitchen_lights", new_entity_id="light.kitchen_main")
    await settled(hass)
    after = await board.async_load(False)
    assert after["views"][0]["title"] == "Mine" and after["views"][0]["cards"][0] == {"type": "tile", "entity": "light.kitchen_main", "name": "Big light"}
    assert after["views"][0]["cards"][1]["entities"] == ["light.kitchen_main", "sun.sun"]
    assert (await dashboard.ensure(hass, console))["did"].startswith("left alone"), "still the household's own"


async def test_a_new_device_appears_without_a_restart(hass, console):
    await lamps(hass, "Kitchen lights")
    await dashboard.ensure(hass, console)
    hass.states.async_set("light.porch", "off", {"friendly_name": "Porch light"})
    async_expose_entity(hass, "conversation", "light.porch", True)  # what adding and exposing a device does
    await settled(hass)
    assert "light.porch" in tiles(await home(hass))


async def test_quick_actions_and_learned_sentences_follow_a_rename(hass, console):
    await lamps(hass, "Kitchen lights")
    await dashboard.ensure(hass, console)
    console.suggestions.state["home"]["off:light.kitchen_lights"] = {"name": "Turn off Kitchen lights", "taps": 4, "quick": True}
    console.suggestions.state["rest"]["on:light.kitchen_lights"] = "2026-12-30T00:00:00+00:00"
    console.data["learned"].append({"id": "s1", "sentence": "kitchen off", "action": "light.turn_off", "entity_ids": ["light.kitchen_lights"], "data": {}})
    er.async_get(hass).async_update_entity("light.kitchen_lights", new_entity_id="light.kitchen_main")
    await settled(hass)
    assert console.suggestions.state["home"] == {"off:light.kitchen_main": {"name": "Turn off Kitchen lights", "taps": 4, "quick": True}}
    assert "on:light.kitchen_main" in console.suggestions.state["rest"]
    assert console.data["learned"][-1]["entity_ids"] == ["light.kitchen_main"]


def test_renames_in_a_row_end_at_the_last_id():
    assert dashboard.settle({"light.a": "light.b", "light.b": "light.c"}) == {"light.a": "light.c", "light.b": "light.c"}
    assert dashboard.settle({"light.a": "light.b", "light.b": "light.a"}) == {}  # renamed and back: nothing to rewrite
