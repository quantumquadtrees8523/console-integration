"""Updates (updates.py): one button, at the house (Console settings) or on Console's site (the relay asks
/api/console/relay/update), installs the latest release of every HACS integration that has one waiting and
restarts Home Assistant once. The household allows the site's button with switch.console_updates; every run
is in the log the household reads."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

LATEST = {"update.sunrise_update": ("Sunrise", "0.4.0", "0.6.0"), "update.console_update": ("Console", "0.14.0", "0.15.0"),
          "update.mushroom_update": ("Mushroom", "4.0.0", "4.0.0")}


def _hacs(hass: HomeAssistant, refuse: str | None = None) -> list[ServiceCall]:
    reg = er.async_get(hass)
    for eid, (name, now, latest) in LATEST.items():
        reg.async_get_or_create("update", "hacs", name, suggested_object_id=eid.split(".")[1])
        hass.states.async_set(eid, "on" if now != latest else "off",
                              {"title": name, "installed_version": now, "latest_version": latest})
    reg.async_get_or_create("update", "esphome", "fw", suggested_object_id="voice_firmware")
    hass.states.async_set("update.voice_firmware", "on", {"title": "Voice PE", "installed_version": "1", "latest_version": "2"})
    calls: list[ServiceCall] = []

    async def install(c: ServiceCall) -> None:
        calls.append(c)
        eid = c.data["entity_id"]
        if eid == refuse:
            raise __import__("homeassistant.exceptions", fromlist=["x"]).HomeAssistantError("GitHub said no")
        st = hass.states.get(eid)
        hass.states.async_set(eid, "off", {**st.attributes, "installed_version": st.attributes["latest_version"]})

    hass.services.async_register("update", "install", install)
    async_mock_service(hass, "homeassistant", "update_entity")
    return calls


async def _restarted(hass: HomeAssistant, restarts: list) -> int:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    return len(restarts)


async def test_the_sites_button_updates_every_waiting_hacs_integration_and_restarts_once(hass, console, hass_client):
    calls = _hacs(hass)
    restarts = async_mock_service(hass, "homeassistant", "restart")
    client = await hass_client()
    status = await (await client.get("/api/console/relay/status")).json()
    assert {u["name"]: u["waiting"] for u in status["updates"]} == {"Console": True, "Mushroom": False, "Sunrise": True}
    assert status["switches"]["updates"] is True and hass.states.get("switch.console_updates").state == "on"

    answer = await client.post("/api/console/relay/update", json={})
    assert answer.status == 200
    done = await answer.json()
    assert done["ok"] and done["restarting"] and done["up_to_date"] == ["Mushroom"]
    assert {(u["name"], u["from"], u["to"]) for u in done["updated"]} == {("Sunrise", "0.4.0", "0.6.0"), ("Console", "0.14.0", "0.15.0")}
    assert sorted(c.data["entity_id"] for c in calls) == ["update.console_update", "update.sunrise_update"]  # never the firmware
    assert not restarts and await _restarted(hass, restarts) == 1  # once, after answering
    line = console.data["support"]["log"][-1]["what"]
    assert line.startswith("Console's operator updated") and "Sunrise 0.4.0 → 0.6.0" in line and "restarted" in line

    again = await (await client.post("/api/console/relay/update", json={})).json()
    assert again["updated"] == [] and not again["restarting"]
    assert await _restarted(hass, restarts) == 1  # nothing new: no restart


async def test_the_household_can_turn_the_sites_button_off_and_only_admins_get_in(hass, console, hass_client, hass_read_only_access_token):
    _hacs(hass)
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.console_updates"}, blocking=True)
    client = await hass_client()
    refused = await client.post("/api/console/relay/update", json={})
    assert refused.status == 423 and "turned off" in (await refused.json())["message"]
    reader = await hass_client(hass_read_only_access_token)
    assert (await reader.post("/api/console/relay/update", json={})).status == 403
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.console_cloud_access"}, blocking=True)
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.console_updates"}, blocking=True)
    assert (await client.post("/api/console/relay/update", json={})).status == 423  # off the relay: nothing from outside


async def test_update_now_at_the_house_reports_what_failed_and_restarts_for_the_rest(hass, console, hass_ws_client):
    _hacs(hass, refuse="update.console_update")
    restarts = async_mock_service(hass, "homeassistant", "restart")
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/update/now"})
    done = (await ws.receive_json())["result"]
    assert [u["name"] for u in done["updated"]] == ["Sunrise"]
    assert done["failed"] == [{"name": "Console", "why": "GitHub said no"}] and done["restarting"]
    assert await _restarted(hass, restarts) == 1
    assert "Not updated: Console (GitHub said no)" in console.data["support"]["log"][-1]["what"]


async def test_a_home_assistant_with_the_marketplace_is_updated_the_same_way(hass, console):
    """Home Assistant 2026.11 made HACS its own Marketplace: the update entities are the Marketplace's, their
    versions carry a "v" and they have no title. Found on the first house, 2026-11-29: Update now said
    "everything was up to date" with Console and Sunrise both waiting."""
    from custom_components.console import updates

    reg = er.async_get(hass)
    for eid, name, now, latest in (("update.console", "Console", "v0.17.0", "v0.18.0"), ("update.sunrise_update", "Sunrise", "v0.6.0", "v0.7.0")):
        reg.async_get_or_create("update", "marketplace", name, suggested_object_id=eid.split(".")[1])
        hass.states.async_set(eid, "on", {"friendly_name": name, "title": None, "installed_version": now, "latest_version": latest})

    async def install(c: ServiceCall) -> None:
        st = hass.states.get(c.data["entity_id"])
        hass.states.async_set(c.data["entity_id"], "off", {**st.attributes, "installed_version": st.attributes["latest_version"]})

    hass.services.async_register("update", "install", install)
    async_mock_service(hass, "homeassistant", "update_entity")
    restarts = async_mock_service(hass, "homeassistant", "restart")
    assert [(r["name"], r["waiting"]) for r in updates.hacs_updates(hass)] == [("Console", True), ("Sunrise", True)]
    done = await updates.update_all(hass, console, "someone")
    assert done["ok"] and done["restarting"]
    assert done["updated"] == [{"name": "Console", "from": "v0.17.0", "to": "v0.18.0"}, {"name": "Sunrise", "from": "v0.6.0", "to": "v0.7.0"}]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert len(restarts) == 1


def _by_link(hass: HomeAssistant, sunrise: str = "v0.7.1", console: str = "v0.19.0", lands: bool = True) -> list[ServiceCall]:
    """Sunrise and Console in the Marketplace with no GitHub sign-in: it has no newer release to offer."""
    from custom_components.console.updates import OURS

    reg = er.async_get(hass)
    for key, now in (("sunrise", sunrise), ("console", console)):
        name, repo = OURS[key]
        reg.async_get_or_create("update", "marketplace", repo, suggested_object_id=key)
        hass.states.async_set(f"update.{key}", "off", {"friendly_name": name, "installed_version": now, "latest_version": now})
    reg.async_get_or_create("update", "marketplace", "42", suggested_object_id="mushroom")
    hass.states.async_set("update.mushroom", "off", {"friendly_name": "Mushroom", "installed_version": "v4.0.0", "latest_version": "v4.0.0"})
    calls: list[ServiceCall] = []

    async def install(c: ServiceCall) -> None:
        calls.append(c)
        st = hass.states.get(c.data["entity_id"])
        if lands:
            hass.states.async_set(c.data["entity_id"], "off", {**st.attributes, "installed_version": c.data["version"]})

    hass.services.async_register("update", "install", install)
    async_mock_service(hass, "homeassistant", "update_entity")
    return calls


async def test_the_relay_names_a_version_the_box_could_not_find_itself(hass, console, hass_client):
    calls = _by_link(hass)
    restarts = async_mock_service(hass, "homeassistant", "restart")
    client = await hass_client()
    nothing = await (await client.post("/api/console/relay/update", json={})).json()
    assert nothing["updated"] == [] and calls == []  # the gap this closes

    answer = await client.post("/api/console/relay/update", json={"versions": {"sunrise": "v0.7.2", "console": "v0.19.0"}})
    done = await answer.json()
    assert done["ok"] and done["restarting"] and done["updated"] == [{"name": "Sunrise", "from": "v0.7.1", "to": "v0.7.2"}]
    assert [dict(c.data) for c in calls] == [{"entity_id": "update.sunrise", "version": "v0.7.2"}]  # Console has it already
    assert await _restarted(hass, restarts) == 1
    assert "Sunrise v0.7.1 → v0.7.2" in console.data["support"]["log"][-1]["what"]


async def test_a_named_version_never_replaces_a_newer_one(hass, console, hass_client):
    calls = _by_link(hass, sunrise="v0.10.0")
    client = await hass_client()
    done = await (await client.post("/api/console/relay/update", json={"versions": {"sunrise": "v0.9.0"}})).json()
    assert done["ok"] and done["updated"] == [] and not done["restarting"] and calls == []


async def test_a_named_version_wins_over_the_latest_the_store_has(hass, console):
    from custom_components.console import updates

    calls = _by_link(hass)
    async_mock_service(hass, "homeassistant", "restart")
    st = hass.states.get("update.sunrise")
    hass.states.async_set("update.sunrise", "on", {**st.attributes, "latest_version": "v0.8.0"})
    done = await updates.update_all(hass, console, "someone", restart=False, versions={"sunrise": "v0.7.2"})
    assert done["updated"][0]["to"] == "v0.7.2" and len(calls) == 1


async def test_only_release_tags_of_sunrise_and_console_can_be_named(hass, console, hass_client):
    calls = _by_link(hass)
    client = await hass_client()
    for bad in ({"mushroom": "v4.0.1"}, {"sunrise": "main"}, {"sunrise": "0.7.2"}, {"sunrise": "v0.7.2\n"}, {"sunrise": 7}, ["sunrise"], "v0.7.2"):
        assert (await client.post("/api/console/relay/update", json={"versions": bad})).status == 400, bad
    assert calls == []


async def test_a_named_version_still_needs_the_households_switch(hass, console, hass_client):
    calls = _by_link(hass)
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.console_updates"}, blocking=True)
    client = await hass_client()
    assert (await client.post("/api/console/relay/update", json={"versions": {"sunrise": "v0.7.2"}})).status == 423
    assert calls == []


async def test_a_named_version_that_did_not_land_or_has_no_entry_is_a_failure(hass, console):
    from custom_components.console import updates

    _by_link(hass, console="a1b2c3d", lands=False)
    done = await updates.update_all(hass, console, "someone", versions={"sunrise": "v0.7.2", "console": "v0.20.0"})
    assert not done["ok"] and done["updated"] == [] and not done["restarting"]
    why = {f["name"]: f["why"] for f in done["failed"]}
    assert "reads v0.7.1, not v0.7.2" in why["Sunrise"] and "isn't a release" in why["Console"]

    er.async_get(hass).async_remove("update.sunrise")
    done = await updates.update_all(hass, console, "someone", versions={"sunrise": "v0.7.2"})
    assert done["failed"] == [{"name": "Sunrise", "why": "it isn't installed from the Marketplace or HACS here"}]
