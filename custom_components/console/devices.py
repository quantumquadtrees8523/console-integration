"""What is signed in to this house, person by person, and ending it: one device, or everything a person has
(owner, 2026-12-24: "admins should be able to clear access to a house on a per user per device basis", "either
clear the entire user or else clear individual devices"). The People list on Console's site shows it and asks for it.

A device is a sign-in Home Assistant keeps (a refresh token) or a phone with its app. A phone has two ways in: its
sign-in, and a webhook that needs none and can call services as the person. Ending a phone ends both. Home Assistant
doesn't say which sign-in is which phone's, so a person's other phones with the same app are signed out with it, and
`also` names them; they sign in again. Console's own apps say which sign-in is theirs, so ending one ends just that.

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
APPS = {"https://home-assistant.io/android": "android", "https://home-assistant.io/iOS": "apple"}


def _phones(hass: HomeAssistant, user: User) -> list[ConfigEntry]:
    return [entry for entry in hass.config_entries.async_entries("mobile_app") if entry.data.get("user_id") == user.id]


def _app(phone: ConfigEntry) -> str:
    return "android" if "android" in str(phone.data.get("app_id", "")).lower() else "apple"


def _ways_in(phone: ConfigEntry, sign_ins: list[RefreshToken]) -> list[RefreshToken]:
    """The sign-ins that are this phone's. Console's own apps say which one they registered with; Home Assistant's
    don't, so for those it's every sign-in from the same app."""
    if own := _own(phone):
        return [one for one in sign_ins if one.id == own]
    return [one for one in sign_ins if APPS.get((one.client_id or "").rstrip("/")) == _app(phone)]


def _own(phone: ConfigEntry) -> str | None:
    return (phone.data.get("app_data") or {}).get("console_sign_in")


def _sign_ins(user: User, spare: str | None) -> list[RefreshToken]:
    """`spare`: the sign-in this request came with. It's how the site reaches the house, not a device."""
    return [one for one in user.refresh_tokens.values() if one.id != spare]


def _named(one: RefreshToken) -> tuple[str, str]:
    """What kind of thing this is, and what to call it."""
    if one.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN:
        return "key", one.client_name or ""
    if (one.client_id or "").rstrip("/") in APPS:
        return "app", ""
    at = urlsplit(one.client_id or "")
    # Home Assistant's own pages sign in as the address they were opened at; an app has a page of its own there.
    return ("browser" if at.path in ("", "/") else "agent"), at.hostname or ""


def _seen(*sign_ins: RefreshToken) -> str | None:
    used = [one.last_used_at or one.created_at for one in sign_ins]
    return max(used).isoformat() if used else None


def _devices(hass: HomeAssistant, user: User, spare: str | None) -> list[dict[str, Any]]:
    phones, left, out = _phones(hass, user), _sign_ins(user, spare), []
    theirs = [phone for phone in phones if not _own(phone)]
    for phone in phones:
        same = _ways_in(phone, left)
        others = [] if _own(phone) else [_phone_name(other) for other in theirs if other is not phone and _app(other) == _app(phone)]
        out.append({"id": PHONE + phone.entry_id, "kind": "phone", "name": _phone_name(phone), "seen": _seen(*same), "also": others})
    shown = {one.id for phone in phones for one in _ways_in(phone, left)}
    for one in left:
        if one.id in shown:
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
        for one in _ways_in(phone, _sign_ins(user, spare)):
            hass.auth.async_remove_refresh_token(one)
        await hass.config_entries.async_remove(phone.entry_id)
        return True
    found = next((one for one in _sign_ins(user, spare) if one.id == device), None)
    if found is None:
        return False
    hass.auth.async_remove_refresh_token(found)
    return True
