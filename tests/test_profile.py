"""One profile page (owner, 2026-12-25: "let's move all of this into a singular profile page tbh. i want it to be in
console settings"): what a person sees of their own, and what they can end from it (devices.py, www/console-profile.js)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from homeassistant.setup import async_setup_component

from custom_components.console import wording

from tests.test_devices import SITE, _phone, _switches, site  # noqa: F401
from tests.test_people import MOM, RAM, _allowed

AT = SITE.rstrip("/")


async def _asks(hass, hass_ws_client, sign_in, command: dict) -> dict:
    client = await hass_ws_client(hass, hass.auth.async_create_access_token(sign_in))
    await client.send_json({"id": 1, **command})
    return await client.receive_json()


async def _page(hass, hass_ws_client, sign_in) -> dict:
    return (await _asks(hass, hass_ws_client, sign_in, {"type": "console/profile"}))["result"]


async def _signs_in(hass, user, client_id=SITE):
    return await hass.auth.async_create_refresh_token(user, client_id, credential=user.credentials[0])


async def test_everyone_sees_who_they_are_here(hass, site, console, hass_ws_client):  # noqa: F811
    owner = next(one for one in await hass.auth.async_get_users() if one.is_owner)
    ram, mom = await _allowed(hass, site, RAM), await _allowed(hass, site, MOM)
    lives_here = await _allowed(hass, site, RAM | {"id": "l" * 32, "name": "Lee", "guest": False})
    seen = {}
    for sign_in in (await _signs_in(hass, owner), ram, mom, lives_here):
        page = await _page(hass, hass_ws_client, sign_in)
        assert page["words"] == wording.PROFILE_ROLES[page["role"]] and page["name"] == (sign_in.user.name or "")
        seen[page["role"]] = page["password"]
    assert seen == {"owner": "yes", "guest": "none", "admin": "none", "member": "none"}  # none: Console made it, Google opens it


async def test_the_devices_are_theirs_alone_and_say_which_one_this_is(hass, site, console, hass_ws_client):  # noqa: F811
    ram, mom = await _allowed(hass, site, RAM), await _allowed(hass, site, MOM)
    other = await _signs_in(hass, ram.user, "http://homeassistant.local:8123/")
    page = await _page(hass, hass_ws_client, ram)
    assert {one["id"]: one["kept"] for one in page["devices"]} == {ram.id: "here", other.id: None}
    assert "127.0.0.1" not in str(page)
    end = {"type": "console/profile/end"}
    for not_ending in (ram.id, mom.id, "nothing"):  # the one in their hand, somebody else's, none at all
        refused = await _asks(hass, hass_ws_client, ram, end | {"device": not_ending})
        assert refused["error"] == {"code": "not_found", "message": wording.PROFILE_NO_DEVICE}
    assert (await _asks(hass, hass_ws_client, ram, end | {"device": other.id}))["success"]
    assert hass.auth.async_get_refresh_token(other.id) is None
    assert hass.auth.async_get_refresh_token(ram.id) and hass.auth.async_get_refresh_token(mom.id)


async def test_a_phone_ends_whole_and_never_takes_the_one_in_hand(hass, site, console, hass_ws_client):  # noqa: F811
    ram = await _allowed(hass, site, RAM)
    iphone, _ = await _phone(hass, site, ram.user, "iPhone", "ios")
    pixel, webhook = await _phone(hass, site, ram.user, "Pixel")
    kept = {one["name"]: (one["id"], one["kept"]) for one in (await _page(hass, hass_ws_client, iphone))["devices"]}
    assert kept["iPhone"][1] == "here" and kept["Pixel"][1] is None
    assert (await _asks(hass, hass_ws_client, iphone, {"type": "console/profile/end", "device": kept["Pixel"][0]}))["success"]
    await hass.async_block_till_done()
    assert hass.auth.async_get_refresh_token(pixel.id) is None and not await _switches(site, webhook)
    await _phone(hass, site, ram.user, "Old iPhone", "ios")
    rows = {one["name"]: one["kept"] for one in (await _page(hass, hass_ws_client, iphone))["devices"]}
    assert rows["iPhone"] == rows["Old iPhone"] == "together"


@pytest.mark.parametrize("named", ["Console hub 1a2b3c", "a key someone made by hand"])
async def test_the_sites_own_way_in_is_shown_and_cant_be_ended(hass, site, console, hass_client, hass_ws_client, named):  # noqa: F811
    owner = next(one for one in await hass.auth.async_get_users() if one.is_owner)
    hub = await hass.auth.async_create_refresh_token(owner, client_name=named, token_type="long_lived_access_token", access_token_expiration=timedelta(days=9))
    script = await hass.auth.async_create_refresh_token(owner, client_name="Script", token_type="long_lived_access_token", access_token_expiration=timedelta(days=9))
    if not named.startswith("Console hub"):  # known by the handover, which comes with it
        relay = await hass_client(hass.auth.async_create_access_token(hub))
        assert (await relay.post("/api/console/relay/config", json={"site": AT})).status == 200
    at_home = await _signs_in(hass, owner, "http://homeassistant.local:8123/")
    rows = {one["id"]: one["kept"] for one in (await _page(hass, hass_ws_client, at_home))["devices"]}
    assert rows[hub.id] == "relay" and rows[script.id] is None and rows[at_home.id] == "here"
    assert not (await _asks(hass, hass_ws_client, at_home, {"type": "console/profile/end", "device": hub.id}))["success"]
    assert hass.auth.async_get_refresh_token(hub.id) is not None


async def test_a_browser_from_the_site_is_the_sites_to_end(hass, site, console, hass_ws_client):  # noqa: F811
    """The site would let it straight back in, so ending it here alone would be a lie."""
    console.data["site"] = AT
    ram = await _allowed(hass, site, RAM)
    away = await _signs_in(hass, ram.user)
    page = await _page(hass, hass_ws_client, ram)
    assert page["site"] == AT and {one["id"]: one["kept"] for one in page["devices"]}[away.id] == "site"
    assert not (await _asks(hass, hass_ws_client, ram, {"type": "console/profile/end", "device": away.id}))["success"]
    assert hass.auth.async_get_refresh_token(away.id) is not None


async def test_it_is_the_one_place(hass, console, hass_client):
    """Moved, not copied: no other tab of Console settings has these any more."""
    client = await hass_client()
    panel = await (await client.get("/console_static/console-panel.js")).text()
    profile = await (await client.get("/console_static/console-profile.js")).text()
    assert panel.index('["profile", "Your profile"]') < panel.index('["plan", "Plan and usage"]')
    for mine in ("/api/console/voice/mine", "console/chat/clear", "console/browser/forget"):
        assert mine in profile and mine not in panel


async def test_a_new_password_needs_the_old_one(hass, site, hass_ws_client):  # noqa: F811
    """The command the page sends is Home Assistant's own."""
    assert await async_setup_component(hass, "config", {})
    owner = next(one for one in await hass.auth.async_get_users() if one.is_owner)
    sign_in, change = await _signs_in(hass, owner), {"type": "config/auth_provider/homeassistant/change_password", "new_password": "another-long-one"}
    wrong = await _asks(hass, hass_ws_client, sign_in, change | {"current_password": "nope"})
    assert wrong["error"]["code"] == "invalid_current_password"
    assert (await _asks(hass, hass_ws_client, sign_in, change | {"current_password": "a-long-password"}))["success"]
