"""The native apps' way into this house on its own network, for when Console's site can't be reached
(console-home's protocol/nearby.md, "The house at home").

- POST /api/console/at_home `{key, name}`: whoever is signed in has this house know a device of theirs by its public
  key. It's asked through Console's site, so the answer holds nothing secret: where the hub serves the house at home, and
  the certificate to hold it to. Guests can't: they keep nothing here.
- POST /api/console/at_home/box `{hub_id, port, cert}`: the hub says where that is.
- POST /api/console/at_home/sign_in `{key}`: the hub, after it checked that the device holds the key, asks for the
  device's sign-in, and gives it to the device over the home's network. It never crosses Console's site.

A device's sign-in is an ordinary one of Home Assistant's, made when its key is added. So the People list shows it, an
admin ends it there (devices.py), and it goes when the person's login does. A key whose sign-in ended opens nothing,
until someone signed in through Console's site on that device has it added again.

The operator's switch (`turned_off`) doesn't come into it: this is neither the agent nor the cloud.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
from typing import Any

from aiohttp import web

from homeassistant.auth import InvalidAuthError
from homeassistant.auth.models import RefreshToken, User
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import wording
from .const import DOMAIN
from .devices import AT_HOME

MOST = 20  # devices of one person's: the newest pushes out the oldest
HUB_ID = re.compile(r"hub_[0-9a-f]{20}")
CERT_MAX = 4096


def _is_bytes(text: Any, least: int, most: int) -> bool:
    try:
        return isinstance(text, str) and least <= len(base64.b64decode(text, validate=True)) <= most
    except (binascii.Error, ValueError):
        return False


class AtHome:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, "console_at_home", private=True)
        self._lock = asyncio.Lock()
        self.box: dict[str, Any] | None = None  # {hub_id, port, cert}, as the hub last said
        self._keys: dict[str, str] = {}  # a device's public key: the id of its sign-in, oldest first

    async def async_load(self) -> None:
        kept = await self._store.async_load() or {}
        self.box, self._keys = kept.get("box"), kept.get("keys", {})

    async def _save(self) -> None:
        await self._store.async_save({"box": self.box, "keys": self._keys})

    def _sign_in(self, key: str) -> RefreshToken | None:
        return self.hass.auth.async_get_refresh_token(self._keys.get(key, ""))

    async def heard(self, box: dict[str, Any]) -> None:
        async with self._lock:
            if box != self.box:
                self.box = box
                await self._save()

    async def add(self, user: User, key: str, name: str) -> None:
        """This device is this person's. Asked again, the sign-in it has stays; someone else's of before ends."""
        async with self._lock:
            before = self._sign_in(key)
            if before and before.user.id == user.id:
                return
            if before:
                self.hass.auth.async_remove_refresh_token(before)
            login = next((one for one in user.credentials if one.auth_provider_type == "homeassistant"), None)
            made = await self.hass.auth.async_create_refresh_token(user, AT_HOME, client_name=name, credential=login)
            self._keys.pop(key, None)
            self._keys = {one: kept for one, kept in self._keys.items() if self._sign_in(one)} | {key: made.id}
            theirs = [one for one in self._keys if (kept := self._sign_in(one)) and kept.user.id == user.id]
            for old in theirs[:-MOST]:
                self.hass.auth.async_remove_refresh_token(self._sign_in(old))
                del self._keys[old]
            await self._save()

    def sign_in(self, key: str) -> dict[str, Any] | None:
        """What Home Assistant's frontend keeps of a sign-in. None when this device has none (any more)."""
        kept = self._sign_in(key)
        if kept is None or not kept.user.is_active or self.hass.data[DOMAIN].logins.is_guest(kept.user.id):
            return None
        try:
            access = self.hass.auth.async_create_access_token(kept)
        except InvalidAuthError:
            return None
        seconds = int(kept.access_token_expiration.total_seconds())
        return {"access_token": access, "refresh_token": kept.token, "token_type": "Bearer", "expires_in": seconds, "client_id": AT_HOME}


async def _body(request: web.Request) -> dict[str, Any]:
    try:
        said = await request.json()
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


class DeviceView(HomeAssistantView):
    """The app, through the house's own page, as whoever is signed in there."""

    url = "/api/console/at_home"
    name = "api:console:at_home"

    async def post(self, request: web.Request) -> web.Response:
        data, user = request.app["hass"].data[DOMAIN], request["hass_user"]
        if data.logins.is_guest(user.id):
            return self.json_message(wording.AT_HOME_GUEST, 403)
        said = await _body(request)
        key, name = said.get("key"), said.get("name")
        if not _is_bytes(key, 32, 32) or not isinstance(name, str) or not (name := name.strip()[:60]):
            return self.json_message("Send key and name.", 400)
        if data.at_home.box is None:
            return self.json_message("This house's hub doesn't serve it at home.", 409)
        await data.at_home.add(user, key, name)
        return self.json(data.at_home.box)


class BoxView(HomeAssistantView):
    url = "/api/console/at_home/box"
    name = "api:console:at_home:box"

    async def post(self, request: web.Request) -> web.Response:
        if not request["hass_user"].is_owner:
            return self.json_message("The owner only.", 403)
        said = await _body(request)
        hub_id, port, cert = said.get("hub_id"), said.get("port"), said.get("cert")
        fits = isinstance(hub_id, str) and HUB_ID.fullmatch(hub_id) and type(port) is int and 0 < port < 65536
        if not fits or not _is_bytes(cert, 1, CERT_MAX):
            return self.json_message("Send hub_id, port and cert.", 400)
        await request.app["hass"].data[DOMAIN].at_home.heard({"hub_id": hub_id, "port": port, "cert": cert})
        return self.json({"ok": True})


class SignInView(HomeAssistantView):
    url = "/api/console/at_home/sign_in"
    name = "api:console:at_home:sign_in"

    async def post(self, request: web.Request) -> web.Response:
        if not request["hass_user"].is_owner:
            return self.json_message("The owner only.", 403)
        key = (await _body(request)).get("key")
        found = request.app["hass"].data[DOMAIN].at_home.sign_in(key) if isinstance(key, str) else None
        if found is None:
            return self.json_message("This device has no sign-in here.", 403)
        return self.json(found, headers={"Cache-Control": "no-store"})


VIEWS = (DeviceView, BoxView, SignInView)
