"""Updates (updates.py): one button, at the house (Console settings) or on Console's site (the relay asks
/api/console/relay/update), installs the latest release of every HACS integration that has one waiting and
restarts Home Assistant once. The site's button only asks: someone who manages the house says yes first
(offers.py). switch.console_updates turns being asked off; every run is in the log the household reads."""

from __future__ import annotations

from datetime import timedelta

import pytest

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


async def test_the_sites_button_asks_and_a_yes_updates_what_was_asked_about_and_restarts_once(hass, console, hass_client, hass_ws_client):
    calls = _hacs(hass)
    restarts = async_mock_service(hass, "homeassistant", "restart")
    client = await hass_client()
    status = await (await client.get("/api/console/relay/status")).json()
    assert {u["name"]: u["waiting"] for u in status["updates"]} == {"Console": True, "Mushroom": False, "Sunrise": True}
    assert status["switches"]["updates"] is True and hass.states.get("switch.console_updates").state == "on"

    answer = await client.post("/api/console/relay/update", json={})
    assert answer.status == 200
    done = await answer.json()
    assert done["ok"] and done["asked"] and done["up_to_date"] == ["Mushroom"]
    assert {(u["name"], u["from"], u["to"]) for u in done["waiting"]} == {("Sunrise", "0.4.0", "0.6.0"), ("Console", "0.14.0", "0.15.0")}
    await hass.async_block_till_done()
    assert calls == [] and done["updated"] == [] and not done["restarting"] and await _restarted(hass, restarts) == 0

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/status"})
    (offer,) = (await ws.receive_json())["result"]["offers"]
    assert offer["kind"] == "store" and offer["answer"] is None
    # A newer Sunrise comes out before anyone answers: it isn't what they said yes to.
    hass.states.async_set("update.sunrise_update", "on", {"title": "Sunrise", "installed_version": "0.4.0", "latest_version": "0.7.0"})
    await ws.send_json({"id": 2, "type": "console/update/answer", "kind": "store", "asked_at": offer["asked_at"], "answer": "now"})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in calls] == ["update.console_update"]  # never the firmware, never what nobody was asked about
    assert await _restarted(hass, restarts) == 1  # once, after answering
    line = console.data["support"]["log"][-1]["what"]
    assert "Console 0.14.0 → 0.15.0" in line and "restarted" in line and "operator" not in line
    assert console.data["offers"]["store"] is None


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


class _Repository:
    """One repository in a pretend store. `published` is what's on GitHub; the store knows only what it last read."""

    def __init__(self, hass: HomeAssistant, eid: str, published: str, default: bool = False, error: Exception | None = None) -> None:
        self.hass, self.eid, self.published, self.default, self.error = hass, eid, published, default, error
        self.unreachable, self.asked = False, 0

    async def update_repository(self, ignore_issues: bool = False, force: bool = False) -> None:
        assert ignore_issues and force  # as the store's own "Update information" asks
        self.asked += 1
        if self.error:
            raise self.error
        if self.unreachable:
            return
        st = self.hass.states.get(self.eid)
        waiting = st.attributes["installed_version"] != self.published
        self.hass.states.async_set(self.eid, "on" if waiting else "off", {**st.attributes, "latest_version": self.published})


def _stale(hass: HomeAssistant, platform: str, **published: str) -> dict[str, _Repository]:
    """A store that thinks everything is up to date, while GitHub has newer releases."""
    from types import SimpleNamespace

    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from homeassistant.config_entries import ConfigEntryState

    reg, made = er.async_get(hass), {}
    for n, (name, latest) in enumerate(published.items()):
        eid = f"update.{name.lower()}"
        reg.async_get_or_create("update", platform, str(n), suggested_object_id=name.lower())
        hass.states.async_set(eid, "off", {"title": name, "installed_version": "v1.0.0", "latest_version": "v1.0.0"})
        made[str(n)] = _Repository(hass, eid, latest)
    store = SimpleNamespace(repositories=SimpleNamespace(get_by_id=made.get, is_default=lambda i: made[i].default))
    if platform == "hacs":
        hass.data["hacs"] = store
    else:
        entry = MockConfigEntry(domain=platform, state=ConfigEntryState.LOADED)
        entry.runtime_data = store
        entry.add_to_hass(hass)

    async def install(c: ServiceCall) -> None:
        st = hass.states.get(c.data["entity_id"])
        hass.states.async_set(c.data["entity_id"], "off", {**st.attributes, "installed_version": st.attributes["latest_version"]})

    hass.services.async_register("update", "install", install)
    async_mock_service(hass, "homeassistant", "update_entity")  # as the real one: it never makes the store look
    return {r.eid.removeprefix("update."): r for r in made.values()}


@pytest.mark.parametrize("platform", ["marketplace", "hacs"])
async def test_a_release_published_minutes_ago_is_seen(hass, console, platform):
    """The first house, 2026-12-24: Update now was tapped with Console and Sunrise released that evening, and the
    store, which looks every 48 hours, still showed the older ones."""
    from custom_components.console import updates

    repositories = _stale(hass, platform, Console="v1.1.0", Sunrise="v1.2.0", Mushroom="v1.3.0")
    repositories["mushroom"].default = True  # on the store's own list, which it reads by itself
    restarts = async_mock_service(hass, "homeassistant", "restart")
    assert not any(r["waiting"] for r in updates.hacs_updates(hass))
    done = await updates.update_all(hass, console, "someone")
    assert {(u["name"], u["to"]) for u in done["updated"]} == {("Console", "v1.1.0"), ("Sunrise", "v1.2.0")}
    assert done["ok"] and done["restarting"] and done["unchecked"] == [] and done["up_to_date"] == ["Mushroom"]
    assert [repositories[n].asked for n in ("console", "sunrise", "mushroom")] == [1, 1, 0]
    assert await _restarted(hass, restarts) == 1


async def test_one_the_store_couldnt_check_is_never_called_up_to_date(hass, console):
    from custom_components.console import updates

    repositories = _stale(hass, "marketplace", Console="v1.1.0", Sunrise="v1.2.0")
    repositories["console"].error = RuntimeError("rate limited")
    repositories["sunrise"].unreachable = True
    restarts = async_mock_service(hass, "homeassistant", "restart")
    done = await updates.update_all(hass, console, "someone")
    assert done["unchecked"] == ["Console", "Sunrise"] and done["up_to_date"] == [] and not done["restarting"]
    line = console.data["support"]["log"][-1]["what"]
    assert "Couldn't check for a newer release of: Console, Sunrise" in line and "up to date" not in line

    repositories["console"].error = None  # one gets through: it's updated, and the other is still named
    done = await updates.update_all(hass, console, "someone")
    assert [u["name"] for u in done["updated"]] == ["Console"] and done["unchecked"] == ["Sunrise"]
    assert await _restarted(hass, restarts) == 1
