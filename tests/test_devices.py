"""Clearing access: one device of a person's, or the person with everything they had (devices.py)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.setup import async_setup_component

from tests.test_allow import ASK, CLIENT, PATH, _owner
from tests.test_people import MOM, RAM, _allowed, _told

DEVICES = "/api/console/relay/devices"
SITE, ANDROID, IPHONE = "https://site.example/", "https://home-assistant.io/android", "https://home-assistant.io/iOS"


@pytest.fixture
async def site(hass, console, hass_client, local_auth):
    """The site, asking with the owner's token."""
    assert await async_setup_component(hass, "person", {})
    assert await async_setup_component(hass, "mobile_app", {})
    _, token = await _owner(hass, local_auth)
    return await hass_client(token)


async def _phone(hass, client, user, name="Ram's Pixel", os="android"):
    """The app, signed in and registered as it does it: its sign-in, and the webhook that needs none."""
    sign_in = await hass.auth.async_create_refresh_token(user, ANDROID if os == "android" else IPHONE, credential=user.credentials[0])
    answer = await client.post("/api/mobile_app/registrations", headers={"Authorization": f"Bearer {hass.auth.async_create_access_token(sign_in)}"}, json={
        "app_id": "io.homeassistant.companion.android" if os == "android" else "io.robbie.HomeAssistant", "app_name": "Home Assistant",
        "app_version": "1", "device_name": name, "device_id": name, "manufacturer": "x", "model": "x", "os_name": os, "os_version": "1",
        "supports_encryption": False})
    assert answer.status == 201, await answer.text()
    await hass.async_block_till_done()
    return sign_in, (await answer.json())["webhook_id"]


async def _switches(client, webhook) -> bool:
    """Whether the phone still gets through on its webhook, with no sign-in at all."""
    answer = await client.post(f"/api/webhook/{webhook}", json={"type": "get_zones"})
    return answer.status == 200 and await answer.text() not in ("", "{}")


async def _of(client, user) -> dict:
    people = (await (await client.get(DEVICES)).json())["people"]
    return next(one for one in people if one["user"] == user.id)


async def _end(client, **what) -> int:
    return (await client.post(DEVICES, json=what)).status


async def test_everyone_and_what_is_signed_in(hass, site):
    ram = (await _allowed(hass, site, RAM)).user
    await _phone(hass, site, ram)
    await hass.auth.async_create_refresh_token(ram, SITE, credential=ram.credentials[0])
    await hass.auth.async_create_refresh_token(ram, client_name="Script", token_type="long_lived_access_token", access_token_expiration=timedelta(days=9))
    row = await _of(site, ram)
    assert (row["person"], row["name"], row["owner"]) == (RAM["id"], "Ram Doe", False)
    assert sorted((one["kind"], one["name"]) for one in row["devices"]) == [
        ("agent", "claude.example"), ("browser", "site.example"), ("key", "Script"), ("phone", "Ram's Pixel")]
    assert "127.0.0.1" not in str(row)  # never where from


async def test_the_way_the_site_itself_gets_in_is_never_a_device(hass, site):
    owner = next(one for one in await hass.auth.async_get_users() if one.is_owner)
    ours = next(iter(owner.refresh_tokens))
    assert (await _of(site, owner))["devices"] == []
    assert await _end(site, user=owner.id, device=ours) == 404
    assert (await site.get(DEVICES)).status == 200


async def test_ending_a_phone_ends_its_sign_in_and_its_webhook_and_nothing_else(hass, site):
    ram = await _allowed(hass, site, RAM)
    sign_in, webhook = await _phone(hass, site, ram.user)
    mom = await _allowed(hass, site, MOM)
    _, moms = await _phone(hass, site, mom.user, "Rosa's phone")
    assert await _switches(site, webhook)
    phone = next(one for one in (await _of(site, ram.user))["devices"] if one["kind"] == "phone")
    assert await _end(site, user=mom.user.id, device=phone["id"]) == 404  # not hers
    assert await _end(site, user=ram.user.id, device=phone["id"]) == 200
    await hass.async_block_till_done()
    assert hass.auth.async_get_refresh_token(sign_in.id) is None and not await _switches(site, webhook)
    assert hass.auth.async_get_refresh_token(ram.id) is not None  # their Claude stays
    assert await _switches(site, moms)
    assert await _end(site, user=ram.user.id, device=phone["id"]) == 404


async def test_another_phone_with_the_same_app_is_named_and_signed_out_too(hass, site):
    ram = (await _allowed(hass, site, RAM)).user
    await _phone(hass, site, ram, "Old Pixel")
    kept, _ = await _phone(hass, site, ram, "iPhone", "ios")
    second, webhook = await _phone(hass, site, ram, "New Pixel")
    rows = {one["name"]: one for one in (await _of(site, ram))["devices"] if one["kind"] == "phone"}
    assert rows["Old Pixel"]["also"] == ["New Pixel"] and rows["iPhone"]["also"] == []
    assert await _end(site, user=ram.id, device=rows["Old Pixel"]["id"]) == 200
    assert hass.auth.async_get_refresh_token(second.id) is None and await _switches(site, webhook)
    assert hass.auth.async_get_refresh_token(kept.id) is not None


async def test_ending_one_sign_in(hass, site):
    ram = await _allowed(hass, site, RAM)
    other = await hass.auth.async_create_refresh_token(ram.user, SITE, credential=ram.user.credentials[0])
    token = hass.auth.async_create_access_token(other)
    assert await _end(site, user=ram.user.id, device=other.id) == 200
    assert hass.auth.async_validate_access_token(token) is None and hass.auth.async_get_refresh_token(ram.id) is not None


async def test_clearing_a_person_ends_everything_they_had(hass, site, console):
    ram = await _allowed(hass, site, RAM)
    _, webhook = await _phone(hass, site, ram.user)
    assert await _end(site, person=RAM["id"]) == 200
    await hass.async_block_till_done()
    assert await hass.auth.async_get_user(ram.user.id) is None and not await _switches(site, webhook)
    assert not console.logins.is_guest(ram.user.id) and await console.logins.whose() == {}
    assert await _end(site, person=RAM["id"]) == 404
    again = await _allowed(hass, site, RAM)  # invited again: a new login, with nothing of the old one
    assert again.user.id != ram.user.id


async def test_clearing_someone_ends_the_login_they_already_had_and_the_one_made_here(hass, site, console):
    made = (await _allowed(hass, site, MOM)).user
    theirs = (await _allowed(hass, site, MOM | {"id": "t" * 32, "name": "Rosa"})).user  # stands in for a login of her own
    del (await console.logins._known())["t" * 32]
    (await console.logins._kept())["links"][MOM["id"]] = theirs.id
    await _told(site, MOM)
    assert await _end(site, person=MOM["id"]) == 200
    assert await hass.auth.async_get_user(theirs.id) is None and await hass.auth.async_get_user(made.id) is None


async def test_a_login_made_by_hand_can_be_cleared_and_the_owners_cant(hass, site):
    by_hand = await hass.auth.async_create_user("Made by hand", group_ids=["system-users"])
    assert (await _of(site, by_hand))["person"] is None
    assert await _end(site, user=by_hand.id) == 200 and await hass.auth.async_get_user(by_hand.id) is None
    owner = next(one for one in await hass.auth.async_get_users() if one.is_owner)
    assert await _end(site, user=owner.id) == 409 and await hass.auth.async_get_user(owner.id)
    system = await hass.auth.async_create_system_user("Supervisor")
    assert await _end(site, user=system.id) == 404 and await hass.auth.async_get_user(system.id)


async def test_only_the_site_may_ask(hass, site, hass_client):
    mom = await _allowed(hass, site, MOM)  # an administrator, but not the owner
    hers = await hass_client(hass.auth.async_create_access_token(mom))
    assert (await hers.get(DEVICES)).status == 403 and await _end(hers, person=MOM["id"]) == 403
    for bad in ({}, {"user": 5}, {"user": mom.user.id, "device": 5}):
        assert await _end(site, **bad) == 400, bad
    assert (await site.post(DEVICES, json=[])).status == 400
    assert (await site.post(PATH, json=ASK)).status == 200 and CLIENT
