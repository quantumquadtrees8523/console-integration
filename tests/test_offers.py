"""An update needs two yeses (offers.py): Console's operator offers it, and someone who manages the house answers.
The hub reads the answer from the status report and installs nothing without it (console-home
protocol/releases.md, "The household's yes")."""

from __future__ import annotations

from datetime import timedelta

import pytest

from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

VERSIONS = {"console": "99.0.0", "sunrise": "98.0.0", "hub": "0.20.0"}
OFFER = {"release": 7, "versions": VERSIONS, "behind": ["console", "hub"], "notes": "One menu."}
SITE = "/api/console/relay/offer"


@pytest.fixture
async def site(hass, console, hass_client):
    client = await hass_client()

    async def offer(**more) -> int:
        answer = await client.post(SITE, json=OFFER | more)
        await hass.async_block_till_done()
        return answer.status

    return offer


async def _hubs_view(hass_client) -> dict | None:
    return (await (await (await hass_client()).get("/api/console/relay/status")).json())["offer"]


async def _say(ws, number: int, asked_at: str, answer: str, kind: str = "release") -> dict:
    await ws.send_json({"id": number, "type": "console/update/answer", "kind": kind, "asked_at": asked_at, "answer": answer})
    return await ws.receive_json()


async def test_an_offer_waits_for_someone_who_manages_the_house(hass, console, site, hass_client, hass_ws_client):
    assert await _hubs_view(hass_client) is None  # the key is there: this Console asks
    assert await site() == 200
    seen = await _hubs_view(hass_client)
    assert (seen["release"], seen["versions"], seen["answer"], seen["answered_at"]) == (7, VERSIONS, None, None)

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/status"})
    (card,) = (await ws.receive_json())["result"]["offers"]
    assert card["notes"] == "One menu." and [r["name"] for r in card["rows"]] == ["Console", "Console's hub"]

    assert (await _say(ws, 2, card["asked_at"], "tonight"))["success"]
    seen = await _hubs_view(hass_client)
    assert seen["answer"] == "tonight" and seen["answered_at"] and "by" not in seen
    assert (await _say(ws, 3, card["asked_at"], "no"))["success"]  # they can change their mind
    assert (await _hubs_view(hass_client))["answer"] == "no"
    assert [line["what"] for line in console.data["support"]["log"]][-3:] == [
        "Console's operator offered an update: Console 99.0.0, Console's hub 0.20.0. Nothing goes in until someone here says yes.",
        "Mock User said yes to the update, for tonight.", "Mock User said not now to the update."]  # fmt: skip


async def test_a_yes_is_for_one_offer_only(hass, console, site, hass_client, hass_ws_client):
    await site()
    ws = await hass_ws_client(hass)
    first = (await _hubs_view(hass_client))["asked_at"]
    assert (await _say(ws, 1, first, "now"))["success"]
    await site()  # the relay says the same thing again: the answer stands
    assert (await _hubs_view(hass_client))["answer"] == "now"
    await site(again=True)
    assert (await _hubs_view(hass_client))["answer"] is None
    await _say(ws, 2, (await _hubs_view(hass_client))["asked_at"], "now")
    await site(release=8)
    assert (await _hubs_view(hass_client))["answer"] is None
    late = await _say(ws, 3, first, "now")  # a page still showing the old one
    assert not late["success"] and (await _hubs_view(hass_client))["answer"] is None
    await site(release=None)
    assert await _hubs_view(hass_client) is None


async def test_members_cannot_say_yes_and_the_site_can_but_not_in_support_mode(hass, console, site, hass_client, hass_ws_client, hass_access_token, hass_read_only_access_token):
    await site()
    asked = (await _hubs_view(hass_client))["asked_at"]
    member = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _say(member, 1, asked, "now"))["error"]["code"] == "unauthorized"
    console.data["site_sign_in"] = hass.auth.async_validate_access_token(hass_access_token).id  # the hub's own
    the_site = await hass_ws_client(hass, hass_access_token)
    console.support.set(True, "Mock User")  # now it could be Console's operator
    refused = (await _say(the_site, 1, asked, "now"))["error"]
    assert refused["code"] == "not_allowed" and "Support mode is on" in refused["message"]
    assert (await _hubs_view(hass_client))["answer"] is None
    console.support.set(False, "Mock User")
    assert (await _say(the_site, 2, asked, "now"))["success"]  # the owner, in a browser on Console's site
    assert (await _hubs_view(hass_client))["answer"] == "now"
    reader = await hass_client(hass_read_only_access_token)
    assert (await reader.post(SITE, json=OFFER)).status == 403


async def test_a_house_that_turned_it_off_is_not_asked(hass, console, site, hass_client):
    for switch in ("switch.console_updates", "switch.console_cloud_access"):
        await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
        assert await site() == 423
        await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    for bad in ({"release": "7"}, {"release": True}, {"versions": {}}, {"versions": {"mushroom": "1.2.3"}}, {"versions": {"console": "main"}}):
        assert await site(**bad) == 400, bad
    assert await _hubs_view(hass_client) is None


async def test_only_the_people_who_manage_the_house_are_told(hass, console, site, hass_client, hass_ws_client, monkeypatch, hass_admin_user):
    console.data.setdefault("nudges", {})["quiet"] = ["00:00", "00:00"]
    theirs, childs = (async_mock_service(hass, "notify", f"mobile_app_{who}") for who in ("manager", "child"))
    bell, unbell = (async_mock_service(hass, "persistent_notification", do) for do in ("create", "dismiss"))
    monkeypatch.setattr("custom_components.console.connect.phones_of",
                        lambda _hass, user: {"mobile_app_manager": "x"} if user == hass_admin_user.id else {"mobile_app_child": "y"} if user == "child" else {})
    await site()
    assert [c.data["title"] for c in theirs] == ["An update is ready"] and childs == []
    assert bell[0].data["notification_id"] == "console_update_offer" and not unbell
    await _say(await hass_ws_client(hass), 1, (await _hubs_view(hass_client))["asked_at"], "no")
    await hass.async_block_till_done()
    assert unbell and theirs[-1].data["message"] == "clear_notification"


async def test_tonight_for_what_the_store_has_waits_for_the_night(hass, console, hass_ws_client, monkeypatch):
    ran = []

    async def update_all(_hass, _data, by, only=None):
        ran.append((by, only))

    monkeypatch.setattr("custom_components.console.updates.update_all", update_all)
    console.offers.state["store"] = {"rows": [{"id": "update.x", "name": "X", "from": "1", "to": "2"}], "asked_at": "a", "answer": None, "answered_at": None}
    ws = await hass_ws_client(hass)
    assert (await _say(ws, 1, "a", "tonight", "store"))["success"]
    await hass.async_block_till_done()
    assert ran == []
    night = dt_util.now().replace(hour=3, minute=10, second=0, microsecond=0) + timedelta(days=1)
    async_fire_time_changed(hass, night)
    await hass.async_block_till_done()
    assert ran == [("This house, as agreed for tonight,", {"update.x": "2"})]
    async_fire_time_changed(hass, night + timedelta(days=1))
    await hass.async_block_till_done()
    assert len(ran) == 1  # one yes, one run
