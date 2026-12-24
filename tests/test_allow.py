"""One tap lets Claude in: Console hands out Home Assistant's own login code, to the owner only."""

from __future__ import annotations

import base64
import hashlib
from unittest.mock import patch

PATH = "/api/console/relay/allow"
CLIENT = "https://claude.example/client"
BACK = "https://claude.example/callback"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
ASK = {"client_id": CLIENT, "redirect_uri": BACK, "code_challenge": CHALLENGE}


async def _owner(hass, local_auth):
    """The house's owner, with a Home Assistant login, and an access token of theirs."""
    await local_auth.async_initialize()
    local_auth.data.add_auth("sam", "a-long-password")
    credentials = await local_auth.async_get_or_create_credentials({"username": "sam"})
    user = await hass.auth.async_get_or_create_user(credentials)
    await hass.auth.async_update_user(user, group_ids=["system-admin"])
    user.is_owner = True
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT)
    return user, hass.auth.async_create_access_token(refresh)


async def _trade(client, code, verifier):
    form = {"grant_type": "authorization_code", "code": code, "client_id": CLIENT, "code_verifier": verifier}
    return await client.post("/auth/token", data=form)


async def test_the_owner_gets_a_code_only_the_asking_app_can_use(hass, console, hass_client, local_auth):
    user, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    assert await (await client.get(PATH)).json() == {"ok": True, "people": True, "phone_apps": True}
    code = (await (await client.post(PATH, json=ASK)).json())["code"]
    assert (await _trade(client, code, "w" * 64)).status == 400
    code = (await (await client.post(PATH, json=ASK)).json())["code"]
    answer = await _trade(client, code, VERIFIER)
    assert answer.status == 200
    refresh = hass.auth.async_get_refresh_token_by_token((await answer.json())["refresh_token"])
    assert refresh.user.id == user.id and refresh.client_id == CLIENT
    assert (await _trade(client, code, VERIFIER)).status == 400  # once


async def test_a_return_address_that_isnt_the_apps_is_refused(hass, console, hass_client, local_auth):
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    with patch("homeassistant.components.auth.indieauth.fetch_redirect_uris", return_value=[]):
        answer = await client.post(PATH, json=ASK | {"redirect_uri": "https://stranger.example/callback"})
    assert answer.status == 400 and "code" not in await answer.json()


async def test_no_code_without_a_real_challenge(hass, console, hass_client, local_auth):
    _, token = await _owner(hass, local_auth)
    client = await hass_client(token)
    for bad in ({"code_challenge": ""}, {"code_challenge": "short"}, {"code_challenge": None}, {"client_id": 5}):
        assert (await client.post(PATH, json=ASK | bad)).status == 400
    assert (await client.post(PATH, json=[])).status == 400
    assert (await client.post(PATH, json={"client_id": CLIENT, "redirect_uri": BACK})).status == 400


async def test_nobody_but_the_owner(hass, console, hass_client, hass_client_no_auth, hass_admin_user, hass_read_only_access_token):
    assert (await (await hass_client_no_auth()).post(PATH, json=ASK)).status == 401
    for token in (hass_read_only_access_token, None):
        hass_admin_user.is_owner = False
        client = await hass_client(token) if token else await hass_client()
        assert await (await client.get(PATH)).json() == {"ok": False, "people": True, "phone_apps": True}
        assert (await client.post(PATH, json=ASK)).status == 403
