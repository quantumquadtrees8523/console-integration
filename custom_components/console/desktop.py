"""Notices for Console's desktop app: what the household's phones are pushed (nudges.py), on the computers where
someone has the app open.

The app isn't registered with Home Assistant the way a phone is. It would be a phone nobody can reach whenever the
computer sleeps, and Home Assistant stops an automation at the step that notifies one it can't reach. So the app asks,
over the connection it already has:

- `console/desktop/notices` subscribes. Each event is `{type, notifications: {id: {title, message, created_at, url,
  actions}}}`, the shape of Home Assistant's own `persistent_notification/subscribe`: `current` (what still stands, once,
  at the start), `added` and `removed`. `actions` is a list of `{action, title}`.
- `console/desktop/tapped` `{action}` is one of those buttons. It does what the same button on a phone does, as the
  person signed in there.

What also goes to Home Assistant's own notifications isn't repeated here: the app shows those too.

What still stands is kept in memory only: the newest `MOST`, for `LIFE` at the longest. A computer that slept hears what
is still true when it wakes, and never of what is over."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send

from .const import DOMAIN

SUGGESTED = "console_suggestions"  # the tag nudges.py gives suggested routines
SIGNAL = "console_desktop_notices"  # by signal, so an open app goes on hearing after Console is reloaded
MOST = 10
LIFE = timedelta(hours=12)


class Desktops:
    def __init__(self, hass: HomeAssistant, now: Callable[[], datetime]) -> None:
        self.hass = hass
        self.now = now
        self._standing: dict[str, dict[str, Any]] = {}

    @callback
    def tell(self, note: dict[str, Any], *, stands: bool = False, user_id: str | None = None) -> None:
        """One notice to every open app, or to one person's. `stands`: it's true until it is taken back."""
        shown = {
            "title": note["title"],
            "message": note["message"],
            "created_at": self.now().isoformat(),
            "url": note.get("url"),
            "actions": note.get("actions") or [],
        }
        if stands:
            self._standing.pop(note["tag"], None)
            self._standing[note["tag"]] = shown
            for old in list(self._standing)[:-MOST]:
                del self._standing[old]
        async_dispatcher_send(self.hass, SIGNAL, {"type": "added", "notifications": {note["tag"]: shown}}, user_id)

    @callback
    def take_back(self, tag: str) -> None:
        self._standing.pop(tag, None)
        async_dispatcher_send(self.hass, SIGNAL, {"type": "removed", "notifications": {tag: {}}}, None)

    @callback
    def clear(self) -> None:
        for tag in list(self._standing):
            self.take_back(tag)

    def current(self) -> dict[str, Any]:
        oldest = self.now() - LIFE
        self._standing = {tag: note for tag, note in self._standing.items() if datetime.fromisoformat(note["created_at"]) > oldest}
        return {"type": "current", "notifications": dict(self._standing)}


@callback
def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_notices)
    websocket_api.async_register_command(hass, ws_tapped)


@websocket_api.websocket_command({vol.Required("type"): "console/desktop/notices"})
@callback
def ws_notices(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    @callback
    def pass_on(event: dict[str, Any], user_id: str | None) -> None:
        if user_id is None or user_id == connection.user.id:
            connection.send_message(websocket_api.event_message(msg["id"], event))

    data = hass.data[DOMAIN]
    if not data.suggestions.waiting():  # somebody has been through them since
        data.desktops.take_back(SUGGESTED)
    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL, pass_on)
    connection.send_result(msg["id"])
    connection.send_message(websocket_api.event_message(msg["id"], data.desktops.current()))


@websocket_api.websocket_command({vol.Required("type"): "console/desktop/tapped", vol.Required("action"): vol.All(str, vol.Length(max=300))})
@callback
def ws_tapped(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    from .nudges import FIX, HOW, TAPPED  # noqa: PLC0415 (nudges tells this module, and only this asks back)

    if not msg["action"].startswith((FIX, HOW)):  # Console's own buttons, and no other event on the house's bus
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That isn't one of Console's buttons.")
        return
    hass.bus.async_fire(TAPPED, {"action": msg["action"]}, context=connection.context(msg))
    connection.send_result(msg["id"])
