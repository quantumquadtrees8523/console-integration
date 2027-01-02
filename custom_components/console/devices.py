"""What is signed in to this house, person by person, and ending it: one device, or everything a person has
(owner, 2026-12-24: "admins should be able to clear access to a house on a per user per device basis", "either
clear the entire user or else clear individual devices"). The People list on Console's site shows it and asks for it.

A device is a sign-in Home Assistant keeps (a refresh token) or a phone with its app. A phone has two ways in: its
sign-in, and a webhook that needs none and can call services as the person. Ending a phone ends both. Home Assistant
doesn't say which sign-in is which phone's, so a person's other phones with the same app are signed out with it, and
`also` names them; they sign in again.

Each person sees and ends their own on their profile page (`mine`, `end_mine`; owner, 2026-12-25: "a singular profile
page"). Some can't be ended there, and say why (`kept`): the one they're holding, a phone that would take that one with
it, a browser that came through Console's site (which would let it straight back in: the site ends those), and the
site's own way into the house.

Nothing here says where a device was: no address leaves the house.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN, RefreshToken, User
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .people import Logins

PHONE = "phone_"  # before a phone's id, which is its config entry's; any other id is a sign-in's
HUB = "Console hub "  # what the hub calls the key it makes for itself (console-relay, hub/console/app/owner.py)
AT_HOME = "https://console-home.fly.dev/at-home"  # what the native apps' sign-ins at home are made for (at_home.py)
APPS = {"https://home-assistant.io/android": "android", "https://home-assistant.io/iOS": "apple"}


def _phones(hass: HomeAssistant, user: User) -> list[ConfigEntry]:
    return [entry for entry in hass.config_entries.async_entries("mobile_app") if entry.data.get("user_id") == user.id]


def _app(phone: ConfigEntry) -> str:
    return "android" if "android" in str(phone.data.get("app_id", "")).lower() else "apple"


def _sign_ins(user: User, spare: str | None) -> list[RefreshToken]:
    """`spare`: the sign-in this request came with. It's how the site reaches the house, not a device."""
    return [one for one in user.refresh_tokens.values() if one.id != spare]


def _named(one: RefreshToken) -> tuple[str, str]:
    """What kind of thing this is, and what to call it."""
    if one.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN:
        return "key", one.client_name or ""
    if (one.client_id or "").rstrip("/") in APPS:
        return "app", ""
    if one.client_id == AT_HOME:
        return "console", one.client_name or ""
    at = urlsplit(one.client_id or "")
    # Home Assistant's own pages sign in as the address they were opened at; an app has a page of its own there.
    return ("browser" if at.path in ("", "/") else "agent"), at.hostname or ""


def _seen(*sign_ins: RefreshToken) -> str | None:
    used = [one.last_used_at or one.created_at for one in sign_ins]
    return max(used).isoformat() if used else None


def _devices(hass: HomeAssistant, user: User, spare: str | None) -> list[dict[str, Any]]:
    phones, left, out = _phones(hass, user), _sign_ins(user, spare), []
    for phone in phones:
        same = [one for one in left if APPS.get((one.client_id or "").rstrip("/")) == _app(phone)]
        others = [_phone_name(other) for other in phones if other is not phone and _app(other) == _app(phone)]
        out.append({"id": PHONE + phone.entry_id, "kind": "phone", "name": _phone_name(phone), "seen": _seen(*same), "also": others})
    with_app = {_app(phone) for phone in phones}
    for one in left:
        if APPS.get((one.client_id or "").rstrip("/")) in with_app:
            continue
        kind, name = _named(one)
        out.append({"id": one.id, "kind": kind, "name": name, "seen": _seen(one), "also": []})
    return sorted(out, key=lambda device: device["seen"] or "", reverse=True)


def _phone_name(phone: ConfigEntry) -> str:
    return str(phone.data.get("device_name") or phone.title)


async def everyone(hass: HomeAssistant, logins: Logins, spare: str | None) -> list[dict[str, Any]]:
    """Everyone with a login here, and their devices. `person`: what the site knows them by, when it does."""
    whose = await logins.whose()
    return [
        {
            "user": user.id,
            "person": whose.get(user.id),
            "name": user.name or "",
            "owner": user.is_owner,
            "devices": _devices(hass, user, spare),
        }
        for user in await hass.auth.async_get_users()
        if not user.system_generated
    ]


async def end(hass: HomeAssistant, user: User, device: str, spare: str | None) -> bool:
    """End one device of this person's. False when they have no such device (any more)."""
    if device.startswith(PHONE):
        phone = next((one for one in _phones(hass, user) if PHONE + one.entry_id == device), None)
        if phone is None:
            return False
        ending = [one for one in _sign_ins(user, spare) if APPS.get((one.client_id or "").rstrip("/")) == _app(phone)]
        for one in ending:
            hass.auth.async_remove_refresh_token(one)
        await hass.config_entries.async_remove(phone.entry_id)
        return True
    found = next((one for one in _sign_ins(user, spare) if one.id == device), None)
    if found is None:
        return False
    hass.auth.async_remove_refresh_token(found)
    return True


def mine(hass: HomeAssistant, user: User, here: str | None, site: str | None, relay: str | None) -> list[dict[str, Any]]:
    """This person's own devices. `here`: the sign-in they're asking with; `site`: Console's site's address; `relay`: the
    sign-in the site itself uses. `kept` says why one can't be ended here: "here", "together", "site", "relay", or None."""
    holding = user.refresh_tokens.get(here or "")
    app = APPS.get((holding.client_id or "").rstrip("/")) if holding else None
    apps = {PHONE + phone.entry_id: _app(phone) for phone in _phones(hass, user)}
    host = urlsplit(site or "").hostname

    def kept(one: dict[str, Any]) -> str | None:
        if one["id"] == relay or (one["kind"] == "key" and one["name"].startswith(HUB)):
            return "relay"
        if one["id"] == here:
            return "here"
        if app and apps.get(one["id"]) == app:
            return "together" if one["also"] else "here"
        return "site" if host and one["kind"] == "browser" and one["name"] == host else None

    return [one | {"kept": kept(one)} for one in _devices(hass, user, None)]


async def end_mine(hass: HomeAssistant, user: User, device: str, here: str | None, site: str | None, relay: str | None) -> bool:
    """End one of their own. False when they have no such device, or it isn't one that ends here."""
    if not any(one["id"] == device and one["kept"] is None for one in mine(hass, user, here, site, relay)):
        return False
    return await end(hass, user, device, None)
