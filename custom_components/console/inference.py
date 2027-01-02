"""Whose key Console's agent runs on, and whether it may run now (owner, 2027-01-01: "no ai when the cloud is not
present", and "you need to pay for cloud access or else use your own key").

- **A paid plan**: on Console's key, which the relay hands over, and only while Console's site can be reached.
- **The Free plan**: no AI, unless someone who manages the house adds the house's own OpenRouter key here. Then this box
  asks OpenRouter itself, and Console's site has no part in it: the key is never sent there, and nothing here waits for it.

The house's own key is one of the house's keys (vault.py), so it is encrypted on the box, and it shows in the Keys tab
without its secret. It comes in over a web request of its own, never the websocket, whose debug log writes every message.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

import aiohttp
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import openrouter, wording
from .const import DOMAIN, OPENROUTER_URL

if TYPE_CHECKING:
    from .state import ConsoleData

_LOGGER = logging.getLogger(__name__)
LOOK_S = 3  # how long Console's site has to answer
HERE_S, AWAY_S = 60, 10  # how long a yes and a no are good for
KEY_MAX = 200
CHECK_S = 15


class Away(openrouter.KeyRejected):
    """Console's site can't be reached, so its key isn't used."""


async def present(hass: HomeAssistant, data: ConsoleData, again: bool = False) -> bool:
    """Whether the key in use may be used now. The house's own always may. Console's may while its site answers: asked at
    most once a minute, and only when somebody wants the agent. `again`: something just went wrong there, so ask anew."""
    site = data.data.get("site")
    if data.own_key() or not site:
        return True
    at, here = data.site_seen
    if not again and time.monotonic() - at < (HERE_S if here else AWAY_S):
        return here
    here = await _answers(hass, site)
    data.site_seen = (time.monotonic(), here)
    if not here:
        _LOGGER.info("Console: its site can't be reached, so the cloud agent isn't used")
    return here


async def _answers(hass: HomeAssistant, site: str) -> bool:
    """Whether the relay says it's well (`GET /health`). Anything else at that address, like a Wi-Fi sign-in page, isn't it."""
    try:
        async with asyncio.timeout(LOOK_S), async_get_clientsession(hass).get(f"{site}/health", allow_redirects=False) as answer:
            said = await answer.json(content_type=None) if answer.status == 200 else None
    except (aiohttp.ClientError, OSError, TimeoutError, ValueError):
        return False
    return isinstance(said, dict) and said.get("ok") is True


async def key(hass: HomeAssistant, data: ConsoleData) -> dict[str, Any]:
    """The key to ask a model with, now. Raises KeyRejected when there is none, and Away when Console's may not be used."""
    if (found := data.key()) is None:
        raise openrouter.KeyRejected("no key")
    if not await present(hass, data):
        raise Away("Console's site can't be reached")
    return found


async def _wrong_with(hass: HomeAssistant, secret: str) -> str | None:
    """Why OpenRouter wouldn't take this key for asking a model, in words. None: it would."""
    try:
        async with asyncio.timeout(CHECK_S), async_get_clientsession(hass).get(
            f"{OPENROUTER_URL}/key", headers={"Authorization": f"Bearer {secret}"}, allow_redirects=False
        ) as answer:
            status = answer.status
            said = await answer.json(content_type=None) if status == 200 else {}
    except (aiohttp.ClientError, OSError, TimeoutError, ValueError):
        return wording.OWN_KEY_UNCHECKED
    if status in (401, 403):
        return wording.OWN_KEY_WRONG
    facts = said.get("data") if isinstance(said, dict) else None
    if status != 200 or not isinstance(facts, dict):
        return wording.OWN_KEY_UNCHECKED
    if facts.get("is_management_key") or facts.get("is_provisioning_key"):
        return wording.OWN_KEY_MANAGES
    return None


class OwnKeyView(HomeAssistantView):
    """Adding the house's own OpenRouter key (`{"do": "add", "key": ...}`) and taking it away (`{"do": "remove"}`)."""

    url = "/api/console/own_key"
    name = "api:console:own_key"

    async def post(self, request: web.Request) -> web.Response:
        from .vault import Refused  # noqa: PLC0415 (vault.py is loaded after this file)

        if not request["hass_user"].is_admin:
            return self.json_message(wording.VAULT_ADMINS, 403)
        try:
            asked = await request.json()
        except ValueError:
            asked = None
        hass: HomeAssistant = request.app["hass"]
        data: ConsoleData = hass.data[DOMAIN]
        do = asked.get("do") if isinstance(asked, dict) else None
        kept = data.data.get("own_key")
        try:
            if do == "remove":
                if kept:
                    await data.vault.forget(kept)
                data.set_own_key(None)
                return self.json({"own_key": False})
            secret = asked.get("key") if do == "add" else None
            if not isinstance(secret, str) or not (secret := secret.strip()) or len(secret) > KEY_MAX or not secret.isascii() or not secret.isprintable():
                return self.json_message(wording.OWN_KEY_WRONG, 400)
            if why := await _wrong_with(hass, secret):
                return self.json_message(why, 400)
            if kept and data.vault.row(kept):
                await data.vault.change(kept, secret=secret)
            else:
                kept = (await data.vault.add(label=wording.OWN_KEY_LABEL, secret=secret))["id"]
        except Refused as refused:
            return self.json_message(str(refused), 400)
        data.set_own_key(kept)
        return self.json({"own_key": True})
