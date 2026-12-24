"""One sign-in, for someone who already had a Home Assistant login here: they prove it's theirs once, and from
then on Google opens that same user. Console never ends it, and never changes what it may do."""

from __future__ import annotations

from custom_components.console.const import DOMAIN
from tests.test_allow import ASK, CLIENT, PATH, _owner
from tests.test_people import MOM, _allowed, _keep

TICKET = "/api/console/relay/link"
LINK = "/api/console/link"
PHONE = {"client_id": "https://home-assistant.io/android", "redirect_uri": "homeassistant://auth-callback"}


async def _had_one(hass, local_auth, username="rosa.old", group="system-users"):
    """A user the household made by hand, before Console, and an access token of theirs."""
    local_auth.data.add_auth(username, "their-own-password")
    credentials = await local_auth.async_get_or_create_credentials({"username": username})
    user = await hass.auth.async_get_or_create_user(credentials)
    await hass.auth.async_update_user(user, name="Rosa", group_ids=[group])
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT)
    return user, {"Authorization": f"Bearer {hass.auth.async_create_access_token(refresh)}"}


async def _ask(client, person=MOM):
    return (await (await client.get(PATH, params={"person": person["id"]})).json())["ask"]


async def _ticket(client, person=MOM):
    answer = await client.post(TICKET, json={"person": person["id"], "has_one": True})
    assert answer.status == 200
    return (await answer.json())["ticket"]


async def test_google_opens_the_login_they_already_had(
    hass, console, hass_client, hass_client_no_auth, local_auth, hass_admin_user
):
    await hass.auth.async_remove_user(hass_admin_user)  # the tests' own, which could be anyone's
    _, token = await _owner(hass, local_auth)
    client, theirs = await hass_client(token), await hass_client_no_auth()
    assert not await _ask(client)  # nobody here but the owner: nothing to ask
    user, bearer = await _had_one(hass, local_auth)
    assert await _ask(client)
    ticket = await _ticket(client)
    assert (await theirs.post(LINK, json={"ticket": ticket}, headers=bearer)).status == 200
    assert not await _ask(client)
    signed_in = await _allowed(hass, client, MOM)  # an admin on the site, a plain user here
    assert signed_in.user.id == user.id and not signed_in.user.is_admin
    local_auth.data.validate_login("rosa.old", "their-own-password")

    # Used once, and not for anyone else's.
    assert (await theirs.post(LINK, json={"ticket": ticket}, headers=bearer)).status == 410
    other = await _ticket(client, MOM | {"id": "n" * 32})
    assert (await theirs.post(LINK, json={"ticket": other}, headers=bearer)).status == 409

    # Leaving ends the link and nothing else.
    assert await _keep(client) == 0
    assert (await hass.auth.async_get_user(user.id)).is_active
    back = await _allowed(hass, client, MOM)
    assert back.user.id != user.id


async def test_chats_from_a_login_made_meanwhile_come_along(hass, console, hass_client, hass_client_no_auth, local_auth):
    _, token = await _owner(hass, local_auth)
    client, theirs = await hass_client(token), await hass_client_no_auth()
    made = (await _allowed(hass, client, MOM)).user
    user, bearer = await _had_one(hass, local_auth)
    history = hass.data[DOMAIN].history
    history.add(made.id, "you", "is the door shut?")
    history.add(user.id, "you", "good morning")
    assert await _ask(client)
    assert (await theirs.post(LINK, json={"ticket": await _ticket(client)}, headers=bearer)).status == 200
    assert {m["text"] for m in history.everything(user.id)} == {"is the door shut?", "good morning"}
    assert not history.everything(made.id)
    assert (await _allowed(hass, client, MOM)).user.id == user.id
    # An app still on the first login keeps working until they leave.
    assert await _keep(client, MOM) == 0 and await hass.auth.async_get_user(made.id)
    assert await _keep(client) == 1
    assert await hass.auth.async_get_user(made.id) is None and await hass.auth.async_get_user(user.id)


async def test_no_means_no_and_the_owner_is_never_linked(hass, console, hass_client, hass_client_no_auth, local_auth):
    _, token = await _owner(hass, local_auth)
    client, theirs = await hass_client(token), await hass_client_no_auth()
    _, bearer = await _had_one(hass, local_auth, group="system-admin")
    owner = {"Authorization": f"Bearer {token}"}
    assert (await theirs.post(LINK, json={"ticket": await _ticket(client)}, headers=owner)).status == 409
    assert (await client.post(TICKET, json={"person": MOM["id"], "has_one": False})).status == 200
    assert not await _ask(client) and await _ask(client, MOM | {"id": "n" * 32})
    # Only the hub, as the owner, makes a ticket; an administrator can't.
    assert (await theirs.post(TICKET, json={"person": MOM["id"], "has_one": True}, headers=bearer)).status == 403
    assert (await theirs.post(LINK, json={"ticket": "made up"}, headers=bearer)).status == 410
    assert (await theirs.post(LINK, json={"ticket": "made up"})).status == 401
    for wrong in ({}, {"person": "short", "has_one": True}, {"person": MOM["id"], "has_one": "yes"}):
        assert (await client.post(TICKET, json=wrong)).status == 400


async def test_a_linked_login_switched_off_or_deleted(hass, console, hass_client, hass_client_no_auth, local_auth):
    _, token = await _owner(hass, local_auth)
    client, theirs = await hass_client(token), await hass_client_no_auth()
    user, bearer = await _had_one(hass, local_auth)
    assert (await theirs.post(LINK, json={"ticket": await _ticket(client)}, headers=bearer)).status == 200
    await hass.auth.async_update_user(user, is_active=False)
    assert (await client.post(PATH, json=ASK | {"person": MOM})).status == 403
    await hass.auth.async_remove_user(user)
    assert (await _allowed(hass, client, MOM)).user.id != user.id


async def test_the_phone_app_gets_in_without_a_password(hass, console, hass_client, local_auth):
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    answer = await client.post(PATH, json=PHONE | {"person": MOM})
    assert answer.status == 200, await answer.text()
    form = {"grant_type": "authorization_code", "code": (await answer.json())["code"], "client_id": PHONE["client_id"]}
    assert (await client.post("/auth/token", data=form)).status == 200
    # Only to that app's own address, and nobody else goes without a challenge.
    for wrong in (PHONE | {"redirect_uri": "https://evil.example/"}, {k: v for k, v in ASK.items() if k != "code_challenge"}):
        assert (await client.post(PATH, json=wrong)).status == 400


async def test_a_console_from_before_never_sees_the_linked_login(hass, console, hass_client, hass_client_no_auth, local_auth, hass_storage):
    """Going back a version must not end it: the old one ends every user in its own store when they leave."""
    _, token = await _owner(hass, local_auth)
    client, theirs = await hass_client(token), await hass_client_no_auth()
    user, bearer = await _had_one(hass, local_auth)
    assert (await theirs.post(LINK, json={"ticket": await _ticket(client)}, headers=bearer)).status == 200
    assert user.id not in str(hass_storage.get("console_people"))
    assert user.id in str(hass_storage["console_people_own"])
