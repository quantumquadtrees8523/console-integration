"""People invited on Console's site: a login of their own the first time they allow an app, gone when they leave."""

from __future__ import annotations

from homeassistant.setup import async_setup_component

from tests.test_allow import ASK, CLIENT, PATH, VERIFIER, _owner, _trade

PEOPLE = "/api/console/relay/people"
MOM = {"id": "m" * 32, "name": "Rosa Maple", "admin": True}


async def _allowed(hass, client, person):
    """The person's login, after their app traded its code."""
    answer = await client.post(PATH, json=ASK | {"person": person})
    assert answer.status == 200, await answer.text()
    traded = await _trade(client, (await answer.json())["code"], VERIFIER)
    assert traded.status == 200
    return hass.auth.async_get_refresh_token_by_token((await traded.json())["refresh_token"])


def _listed(hass):
    from custom_components.console.people import _people

    return [(one["name"], one["user_id"]) for one in _people(hass).async_items()]


async def _keep(client, *people):
    answer = await client.post(PEOPLE, json={"people": [{"id": p["id"], "admin": p["admin"]} for p in people]})
    assert answer.status == 200
    return (await answer.json())["ended"]


async def test_an_invited_person_gets_one_login_of_their_own(hass, console, hass_client, local_auth):
    assert await async_setup_component(hass, "person", {})
    owner, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    assert await (await client.get(PATH)).json() == {"ok": True, "people": True, "phone_apps": True}
    first = await _allowed(hass, client, MOM)
    assert first.user.id != owner.id and first.user.name == "Rosa Maple" and first.client_id == CLIENT
    assert first.user.is_admin and not first.user.is_owner
    assert first.user.credentials[0].data["username"] == "rosa"
    assert _listed(hass) == [("Rosa Maple", first.user.id)]
    again = await _allowed(hass, client, MOM)
    assert again.user.id == first.user.id and len(_listed(hass)) == 1
    same_name = await _allowed(hass, client, MOM | {"id": "n" * 32})
    assert same_name.user.credentials[0].data["username"] == "rosa2"
    unspellable = await _allowed(hass, client, MOM | {"id": "o" * 32, "name": "అమ్మ"})
    assert unspellable.user.credentials[0].data["username"] == "guest"


async def test_leaving_ends_the_login_and_the_apps_signed_in_with_it(hass, console, hass_client, local_auth):
    assert await async_setup_component(hass, "person", {})
    owner, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    by_hand = await hass.auth.async_create_user("Made by hand", group_ids=["system-users"])
    mom, son = await _allowed(hass, client, MOM), await _allowed(hass, client, MOM | {"id": "s" * 32, "name": "Sam"})
    access = hass.auth.async_create_access_token(mom)
    assert await _keep(client, MOM, MOM | {"id": "s" * 32}) == 0
    assert await _keep(client, MOM | {"id": "s" * 32}) == 1
    assert hass.auth.async_get_refresh_token(mom.id) is None and hass.auth.async_validate_access_token(access) is None
    assert await hass.auth.async_get_user(mom.user.id) is None
    assert [name for name, _ in _listed(hass)] == ["Sam"]
    assert hass.auth.async_get_refresh_token(son.id) is not None
    assert await _keep(client) == 1 and await _keep(client) == 0
    assert await hass.auth.async_get_user(owner.id) and await hass.auth.async_get_user(by_hand.id)
    back = await _allowed(hass, client, MOM)
    assert back.user.id != mom.user.id


async def test_the_role_follows_the_household(hass, console, hass_client, local_auth):
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    mom = await _allowed(hass, client, MOM | {"admin": False})
    assert not mom.user.is_admin
    await _keep(client, MOM)
    assert mom.user.is_admin
    await _allowed(hass, client, MOM | {"admin": False})
    assert not mom.user.is_admin


async def test_a_login_switched_off_in_the_house_stays_off(hass, console, hass_client, local_auth):
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    mom = await _allowed(hass, client, MOM)
    await hass.auth.async_deactivate_user(mom.user)
    assert (await client.post(PATH, json=ASK | {"person": MOM})).status == 403
    await _keep(client, MOM)
    assert not mom.user.is_active


async def test_a_cut_in_the_middle_is_picked_up(hass, console, hass_client, local_auth):
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    logins = console.logins if hasattr(console, "logins") else hass.data["console"].logins
    half = await hass.auth.async_create_user("Rosa Maple", group_ids=["system-admin"])
    (await logins._known())[MOM["id"]] = half.id
    assert (await _allowed(hass, client, MOM)).user.id == half.id


async def test_only_the_owner_and_only_real_people(hass, console, hass_client, hass_client_no_auth, local_auth):
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    mom = await _allowed(hass, client, MOM)
    assert (await (await hass_client_no_auth()).post(PEOPLE, json={"people": []})).status == 401
    hers = await hass_client(hass.auth.async_create_access_token(mom))  # an admin, but not the owner
    assert (await hers.post(PEOPLE, json={"people": []})).status == 403
    assert (await hers.post(PATH, json=ASK | {"person": MOM | {"id": "x" * 32}})).status == 403
    for bad in ({"id": "short"}, {"id": 5}, {"admin": "yes"}, {"name": " "}, {"name": None}):
        assert (await client.post(PATH, json=ASK | {"person": MOM | bad})).status == 400
    for bad in ({}, [], {"people": {}}, {"people": [{"id": MOM["id"]}]}, {"people": ["x"]}):
        assert (await client.post(PEOPLE, json=bad)).status == 400
    assert hass.auth.async_get_refresh_token(mom.id) is not None
