"""A Home Assistant login for each person the household invited on Console's site, so an app they allow there
(Claude's connector) acts as them and not as the owner.

The site names a person by an id that means nothing here. The login is an ordinary Home Assistant user with a
random password nobody is told: they get in through the site, or with a password an admin sets for them in
Settings → People. The site sends the list of who's still in the household after every change and each time
the house connects, and `keep` ends the logins of everyone who isn't on it. It only ever ends, or changes the
role of, logins this file made.

Someone who already had a Home Assistant login here keeps it. The site asks once; they log in with it, once, and
that proves whose it is (never a matching name). From then on their Google sign-in opens that same user, with its
chats, settings and rights, and its password still works. `keep` only forgets the link when they leave.

The site also says who is a guest, here for a stay. Home Assistant has no such thing, so a guest is an ordinary user to
it, and Sunrise, whose tools do what people ask, is told who they are and holds them to it (`tell_sunrise`). Someone
using a login they already had keeps its rights, so they are never a guest here.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
import unicodedata
from typing import Any

from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.auth.models import Credentials, User
from homeassistant.auth.providers import homeassistant as passwords
from homeassistant.components import person
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntry, ConfigEntryChange, ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.storage import Store

_LOGGER = logging.getLogger(__name__)
PERSON_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
TICKET_S = 600


class SwitchedOff(Exception):
    """An admin deactivated this login in Home Assistant. The site can't bring it back."""


class NotTheirs(Exception):
    """This login can't be linked: the owner's own, someone else's already, one made here, or no password."""


class Logins:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # Not part of Console's own data: a household that erases that still has these logins, and the
        # site must still be able to end them.
        self._store: Store[dict[str, str]] = Store(hass, 1, "console_people", private=True)
        self._users: dict[str, str] | None = None  # the site's id: Home Assistant's user id
        # Apart from the logins made here, on purpose: a Console from before this ends every user in that
        # store when its person leaves, and a login someone already had must never be in it.
        self._own_store: Store[dict[str, Any]] = Store(hass, 1, "console_people_own", private=True)
        # links: the site's id: user id. asked: who said they have none. guests: user ids made here for a stay
        self._own: dict[str, Any] | None = None
        self._tickets: dict[str, tuple[str, float]] = {}
        self._lock = asyncio.Lock()

    async def _known(self) -> dict[str, str]:
        if self._users is None:
            self._users = await self._store.async_load() or {}
        return self._users

    async def _kept(self) -> dict[str, Any]:
        if self._own is None:
            self._own = {"links": {}, "asked": [], "guests": []} | (await self._own_store.async_load() or {})
        return self._own

    async def async_load(self) -> None:
        await self._kept()

    def is_guest(self, user_id: str | None) -> bool:
        """Whether this Home Assistant user is here for a stay."""
        return self._own is not None and user_id in self._own["guests"]

    async def _guest(self, user_id: str, guest: bool) -> None:
        own = await self._kept()
        if (user_id in own["guests"]) is not guest:
            own["guests"] = [one for one in own["guests"] if one != user_id] + ([user_id] if guest else [])
            await self._own_store.async_save(own)
        await self.tell_sunrise(user_id)

    async def tell_sunrise(self, *user_ids: str) -> None:
        """Sunrise keeps its own list and is told of each change; an older one has no guests to tell."""
        for entry in self.hass.config_entries.async_entries("sunrise"):
            if guests := getattr(getattr(entry, "runtime_data", None), "guests", None):
                for user_id in user_ids:
                    await guests.mark(user_id, self.is_guest(user_id))

    @callback
    def listen(self) -> CALLBACK_TYPE:
        """Sunrise may be added, or updated, after a guest came: tell it who they are as soon as it's there."""

        @callback
        def changed(_change: ConfigEntryChange, entry: ConfigEntry) -> None:
            if entry.domain == "sunrise" and entry.state is ConfigEntryState.LOADED and self._own:
                self.hass.async_create_task(self.tell_sunrise(*self._own["guests"]), "console tells sunrise who is a guest")

        return async_dispatcher_connect(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, changed)

    async def _linked(self, person_id: str) -> User | None:
        """The login they already had. A user deleted in Home Assistant is a link to forget."""
        own = await self._kept()
        if (user_id := own["links"].get(person_id)) is None:
            return None
        if (user := await self.hass.auth.async_get_user(user_id)) is None:
            del own["links"][person_id]
            await self._own_store.async_save(own)
        return user

    async def should_ask(self, person_id: str) -> bool:
        """Whether to ask this person if they already have a login: once, and only where someone might."""
        async with self._lock:
            own = await self._kept()
            if person_id in own["asked"] or await self._linked(person_id):
                return False
            taken = {*own["links"].values(), *(await self._known()).values()}
            return any(user.id not in taken and _could_be_theirs(user) for user in await self.hass.auth.async_get_users())

    async def has_none(self, person_id: str) -> None:
        """They said they don't have one: don't ask again."""
        async with self._lock:
            own = await self._kept()
            if person_id not in own["asked"]:
                own["asked"].append(person_id)
                await self._own_store.async_save(own)

    def ticket(self, person_id: str) -> str:
        """One use, for ten minutes: whoever brings it, logged in here, is this person."""
        now = time.monotonic()
        self._tickets = {t: kept for t, kept in self._tickets.items() if kept[1] > now}
        ticket = secrets.token_urlsafe(24)
        self._tickets[ticket] = (person_id, now + TICKET_S)
        return ticket

    async def link(self, ticket: str, user: User) -> tuple[str | None, str] | None:
        """This user is the person the ticket was made for. Returns the login made here for them before, if
        any, and the one they have now; None when the ticket is used, old or unknown."""
        person_id, until = self._tickets.pop(ticket, ("", 0.0))
        if until < time.monotonic():
            return None
        async with self._lock:
            own, known = await self._kept(), await self._known()
            others = {one for person, one in own["links"].items() if person != person_id}
            if user.id in others or user.id in known.values() or not _could_be_theirs(user):
                raise NotTheirs
            own["links"][person_id] = user.id
            await self._own_store.async_save(own)
            return known.get(person_id), user.id

    async def login(self, person_id: str, name: str, admin: bool, guest: bool = False) -> Credentials:
        """This person's login, made the first time. Each step is kept before the next, so a cut in the
        middle is picked up here the next time."""
        async with self._lock:
            if (theirs := await self._linked(person_id)) and (credentials := _password_login(theirs)):
                if not theirs.is_active:
                    raise SwitchedOff
                return credentials  # their own login: its rights are the house's to change, not the site's
            known = await self._known()
            user = await self.hass.auth.async_get_user(known[person_id]) if person_id in known else None
            if user is None:
                user = await self.hass.auth.async_create_user(name, group_ids=[_group(admin)])
                known[person_id] = user.id
                await self._store.async_save(known)
            if not user.is_active:
                raise SwitchedOff
            await self._role(user, admin)
            await self._guest(user.id, guest)
            credentials = _password_login(user) or await self._add_password_login(user, name)
            await self._add_person(user, name)
            return credentials

    async def keep(self, people: dict[str, bool], guests: frozenset[str] = frozenset()) -> int:
        """The household now: each person's id, and whether they're an admin; and which of them are guests.
        Returns how many logins ended."""
        async with self._lock:
            own = await self._kept()
            gone = [one for one in {*own["links"], *own["asked"]} if one not in people]
            if gone:  # the login they already had stays: it was never this file's to end
                own["links"] = {one: user_id for one, user_id in own["links"].items() if one in people}
                own["asked"] = [one for one in own["asked"] if one in people]
                await self._own_store.async_save(own)
            known, ended = await self._known(), 0
            for person_id, user_id in list(known.items()):
                user = await self.hass.auth.async_get_user(user_id)
                if user and person_id in people:
                    await self._role(user, people[person_id])
                    await self._guest(user_id, person_id in guests)
                    continue
                if user:
                    await self._remove_person(user)
                    await self.hass.auth.async_remove_user(user)  # and every app signed in with it
                    ended += 1
                del known[person_id]
                await self._store.async_save(known)
                if self.is_guest(user_id):  # Sunrise hears from Home Assistant that they went, and tidies up
                    own["guests"].remove(user_id)
                    await self._own_store.async_save(own)
            if ended:
                _LOGGER.info("Console: ended %d login(s) of people who left the household", ended)
            return ended

    async def whose(self) -> dict[str, str]:
        """Home Assistant's user id: the site's id, for everyone the site knows."""
        async with self._lock:
            pairs = {**await self._known(), **(await self._kept())["links"]}
            return {user_id: person_id for person_id, user_id in pairs.items()}

    async def made_here(self, user_id: str) -> bool:
        """Whether Console made this login: it opens with Google, and nobody was ever told its password."""
        async with self._lock:
            return user_id in (await self._known()).values()

    async def user_of(self, person_id: str) -> User | None:
        """The login this person uses here now."""
        async with self._lock:
            if theirs := await self._linked(person_id):
                return theirs
            known = await self._known()
            return await self.hass.auth.async_get_user(known[person_id]) if person_id in known else None

    async def clear(self, user: User) -> None:
        """An administrator clears someone from the house: their login goes, with every device signed in with it,
        whoever made it. Not like `keep`, which leaves a login someone already had. Never the owner's."""
        if user.is_owner or user.system_generated:
            raise NotTheirs
        async with self._lock:
            own, known = await self._kept(), await self._known()
            theirs = {one for one, user_id in {**known, **own["links"]}.items() if user_id == user.id}
            # Someone with a login of their own may have one made here from before it, too.
            also = [known[one] for one in theirs if known.get(one, user.id) != user.id]
            for user_id in (user.id, *also):
                if one := await self.hass.auth.async_get_user(user_id):
                    await self._remove_person(one)
                    await self.hass.auth.async_remove_user(one)
            own["links"] = {one: user_id for one, user_id in own["links"].items() if one not in theirs}
            own["asked"] = [one for one in own["asked"] if one not in theirs]
            own["guests"] = [one for one in own["guests"] if one not in (user.id, *also)]
            await self._own_store.async_save(own)
            for one in theirs & known.keys():
                del known[one]
            await self._store.async_save(known)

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


def _could_be_theirs(user: User) -> bool:
    """A person's own login. Never the owner's: whoever owns the house gets in as themselves already."""
    return user.is_active and not user.is_owner and not user.system_generated and _password_login(user) is not None


def _people(hass: HomeAssistant):
    """Home Assistant's own list of people, which 2026.11 keeps by name and 2026.10 by place."""
    kept = hass.data.get(person.DOMAIN)
    return kept[1] if isinstance(kept, (tuple, list)) else getattr(kept, "storage_collection", None)
