"""The native apps' way in on the home's own network: a device's key, and the sign-in the hub asks for (at_home.py)."""

from __future__ import annotations

import base64

import pytest

from homeassistant.setup import async_setup_component

from custom_components.console.const import DOMAIN

from tests.test_allow import _owner
from tests.test_devices import DEVICES
from tests.test_people import MOM, _allowed, _keep

ADD, BOX, SIGN_IN = "/api/console/at_home", "/api/console/at_home/box", "/api/console/at_home/sign_in"
HERE = {"hub_id": "hub_" + "a" * 20, "port": 8125, "cert": base64.b64encode(b"a certificate").decode()}


def key(n: int = 1) -> str:
    return base64.b64encode(bytes([n]) * 32).decode()


@pytest.fixture
async def hub(hass, console, hass_client, local_auth):
    """The hub, asking with the owner's token, and the house it has told where it is."""
    assert await async_setup_component(hass, "person", {})
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    assert (await client.post(BOX, json=HERE)).status == 200
    return client


async def _as(hass, hass_client, hub, person=MOM):
    """Someone invited, in the house through Console's site."""
    sign_in = await _allowed(hass, hub, person)
    return sign_in.user, await hass_client(hass.auth.async_create_access_token(sign_in))


async def _asked(client, n: int = 1):
    answer = await client.post(SIGN_IN, json={"key": key(n)})
    return await answer.json() if answer.status == 200 else answer.status


async def test_a_device_gets_a_sign_in_that_home_assistant_takes_and_renews(hass, hub, hass_client, hass_client_no_auth):
    user, mom = await _as(hass, hass_client, hub)
    assert await _asked(hub) == 403  # nobody added it
    added = await mom.post(ADD, json={"key": key(), "name": "Rosa's iPhone"})
    assert (added.status, await added.json()) == (200, HERE)  # and nothing that opens the house
    got = await _asked(hub)
    assert hass.auth.async_validate_access_token(got["access_token"]).user.id == user.id
    # As Home Assistant's frontend does it, half an hour later.
    renewed = await (await hass_client_no_auth()).post("/auth/token", data={
        "grant_type": "refresh_token", "refresh_token": got["refresh_token"], "client_id": got["client_id"]})
    assert renewed.status == 200 and hass.auth.async_validate_access_token((await renewed.json())["access_token"])


async def test_added_again_it_keeps_its_sign_in_and_another_person_gets_their_own(hass, hub, hass_client):
    _, mom = await _as(hass, hass_client, hub)
    await mom.post(ADD, json={"key": key(), "name": "iPad"})
    first = (await _asked(hub))["refresh_token"]
    await mom.post(ADD, json={"key": key(), "name": "iPad"})
    assert (await _asked(hub))["refresh_token"] == first
    son, sam = await _as(hass, hass_client, hub, MOM | {"id": "s" * 32, "name": "Sam"})
    await sam.post(ADD, json={"key": key(), "name": "iPad"})
    now = await _asked(hub)
    assert hass.auth.async_get_refresh_token_by_token(first) is None
    assert hass.auth.async_get_refresh_token_by_token(now["refresh_token"]).user.id == son.id


async def test_an_admin_ends_it_and_it_goes_with_the_person(hass, hub, hass_client):
    user, mom = await _as(hass, hass_client, hub)
    for n, name in ((1, "iPhone"), (2, "Mac")):
        await mom.post(ADD, json={"key": key(n), "name": name})
    people = (await (await hub.get(DEVICES)).json())["people"]
    theirs = {one["name"]: one for one in next(one for one in people if one["user"] == user.id)["devices"]}
    assert theirs["iPhone"]["kind"] == theirs["Mac"]["kind"] == "console"
    access = (await _asked(hub))["access_token"]
    assert (await hub.post(DEVICES, json={"user": user.id, "device": theirs["iPhone"]["id"]})).status == 200
    assert await _asked(hub) == 403 and hass.auth.async_validate_access_token(access) is None
    assert isinstance(await _asked(hub, 2), dict)
    assert await _keep(hub) == 1  # she left the household
    assert await _asked(hub, 2) == 403


async def test_a_guest_has_no_way_in_at_home(hass, hub, hass_client):
    _, guest = await _as(hass, hass_client, hub, MOM | {"admin": False, "guest": True})
    assert (await guest.post(ADD, json={"key": key(), "name": "Phone"})).status == 403
    person = MOM | {"id": "g" * 32, "admin": False}
    _, member = await _as(hass, hass_client, hub, person)
    await member.post(ADD, json={"key": key(), "name": "Phone"})
    assert isinstance(await _asked(hub), dict)
    await _allowed(hass, hub, person | {"guest": True})  # a guest from now on
    assert await _asked(hub) == 403


async def test_only_the_hub_asks_for_a_sign_in_or_says_where_the_house_is(hass, hub, hass_client, hass_client_no_auth):
    _, mom = await _as(hass, hass_client, hub)  # an administrator, and not the owner
    await mom.post(ADD, json={"key": key(), "name": "iPhone"})
    nobody = await hass_client_no_auth()
    for path, body in ((SIGN_IN, {"key": key()}), (BOX, HERE | {"port": 1})):
        assert (await mom.post(path, json=body)).status == 403
        assert (await nobody.post(path, json=body)).status == 401
    assert (await nobody.post(ADD, json={"key": key(), "name": "x"})).status == 401


@pytest.mark.parametrize("bad", [{}, {"key": "AAAA", "name": "x"}, {"key": 5, "name": "x"}, {"key": key(), "name": " "}, {"key": key()}])
async def test_what_isnt_a_key_and_a_name_is_refused(hass, hub, hass_client, bad):
    assert (await hub.post(ADD, json=bad)).status == 400


@pytest.mark.parametrize("bad", [{"hub_id": "x"}, {"port": "8125"}, {"port": 0}, {"port": True}, {"cert": "%"}, {"cert": ""}])
async def test_what_isnt_a_place_is_refused(hub, bad):
    assert (await hub.post(BOX, json=HERE | bad)).status == 400


async def test_a_house_whose_hub_doesnt_serve_it_says_so(hass, console, hass_client, local_auth):
    _, token = await _owner(hass, local_auth)
    assert (await (await hass_client(token)).post(ADD, json={"key": key(), "name": "x"})).status == 409


async def test_it_is_all_there_after_a_restart_and_the_oldest_device_makes_room(hass, hub, hass_client):
    from custom_components.console.at_home import MOST, AtHome

    _, mom = await _as(hass, hass_client, hub)
    for n in range(1, MOST + 2):
        await mom.post(ADD, json={"key": key(n), "name": f"Device {n}"})
    assert await _asked(hub, 1) == 403 and isinstance(await _asked(hub, 2), dict)
    again = AtHome(hass)
    await again.async_load()
    assert again.box == HERE and again.sign_in(key(2)) and again.sign_in(key(1)) is None


async def test_the_operators_switch_leaves_the_home_itself_alone(hass, hub, hass_client):
    _, mom = await _as(hass, hass_client, hub)
    await mom.post(ADD, json={"key": key(), "name": "iPhone"})
    hass.data[DOMAIN].data["operator_access"] = "off"
    assert isinstance(await _asked(hub), dict)
