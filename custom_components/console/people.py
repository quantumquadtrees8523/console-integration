"""A Home Assistant login for each person the household invited on Console's site, so an app they allow there
(Claude's connector) acts as them and not as the owner.

The site names a person by an id that means nothing here. The login is an ordinary Home Assistant user with a
random password nobody is told: they get in through the site, or with a password an admin sets for them in
Settings → People. The site sends the list of who's still in the household after every change and each time
the house connects, and `keep` ends the logins of everyone who isn't on it. It only ever touches logins this
file made.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import unicodedata

from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.auth.models import Credentials, User
from homeassistant.auth.providers import homeassistant as passwords
from homeassistant.components import person
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)
PERSON_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")


class SwitchedOff(Exception):
    """An admin deactivated this login in Home Assistant. The site can't bring it back."""


class Logins:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # Not part of Console's own data: a household that erases that still has these logins, and the
        # site must still be able to end them.
        self._store: Store[dict[str, str]] = Store(hass, 1, "console_people", private=True)
        self._users: dict[str, str] | None = None  # the site's id: Home Assistant's user id
        self._lock = asyncio.Lock()

    async def _known(self) -> dict[str, str]:
        if self._users is None:
            self._users = await self._store.async_load() or {}
        return self._users

    async def login(self, person_id: str, name: str, admin: bool) -> Credentials:
        """This person's login, made the first time. Each step is kept before the next, so a cut in the
        middle is picked up here the next time."""
        async with self._lock:
            known = await self._known()
            user = await self.hass.auth.async_get_user(known[person_id]) if person_id in known else None
            if user is None:
                user = await self.hass.auth.async_create_user(name, group_ids=[_group(admin)])
                known[person_id] = user.id
                await self._store.async_save(known)
            if not user.is_active:
                raise SwitchedOff
            await self._role(user, admin)
            credentials = _password_login(user) or await self._add_password_login(user, name)
            await self._add_person(user, name)
            return credentials

    async def keep(self, people: dict[str, bool]) -> int:
        """The household now: each person's id, and whether they're an admin. Returns how many logins ended."""
        async with self._lock:
            known, ended = await self._known(), 0
            for person_id, user_id in list(known.items()):
                user = await self.hass.auth.async_get_user(user_id)
                if user and person_id in people:
                    await self._role(user, people[person_id])
                    continue
                if user:
                    await self._remove_person(user)
                    await self.hass.auth.async_remove_user(user)  # and every app signed in with it
                    ended += 1
                del known[person_id]
                await self._store.async_save(known)
            if ended:
                _LOGGER.info("Console: ended %d login(s) of people who left the household", ended)
            return ended

    async def _role(self, user: User, admin: bool) -> None:
        if [group.id for group in user.groups] != [_group(admin)]:
            await self.hass.auth.async_update_user(user, group_ids=[_group(admin)])

    async def _add_password_login(self, user: User, name: str) -> Credentials:
        provider = passwords.async_get_provider(self.hass)
        await provider.async_initialize()
        first = unicodedata.normalize("NFKD", name.split(" ")[0]).encode("ascii", "ignore").decode().lower()
        base, number = re.sub(r"[^a-z0-9]", "", first) or "guest", 1
        while True:
            username = base if number == 1 else f"{base}{number}"
            try:
                await provider.async_add_auth(username, secrets.token_urlsafe(24))
                break
            except passwords.InvalidUsername:
                number += 1
        credentials = await provider.async_get_or_create_credentials({"username": username})
        await self.hass.auth.async_link_user(user, credentials)
        return credentials

    async def _add_person(self, user: User, name: str) -> None:
        """So they show under Settings → People, where an admin can set them a password. Nice to have."""
        people = _people(self.hass)
        if people is None or any(one.get("user_id") == user.id for one in people.async_items()):
            return
        try:
            await person.async_create_person(self.hass, name, user_id=user.id)
        except ValueError as error:
            _LOGGER.warning("Console: couldn't list a new login under People (%s)", type(error).__name__)

    async def _remove_person(self, user: User) -> None:
        for one in list(people.async_items()) if (people := _people(self.hass)) else ():
            if one.get("user_id") == user.id:
                await people.async_delete_item(one["id"])


def _group(admin: bool) -> str:
    return GROUP_ID_ADMIN if admin else GROUP_ID_USER


def _password_login(user: User) -> Credentials | None:
    return next((c for c in user.credentials if c.auth_provider_type == "homeassistant"), None)


def _people(hass: HomeAssistant):
    """Home Assistant's own list of people, which 2026.11 keeps by name and 2026.10 by place."""
    kept = hass.data.get(person.DOMAIN)
    return kept[1] if isinstance(kept, (tuple, list)) else getattr(kept, "storage_collection", None)
