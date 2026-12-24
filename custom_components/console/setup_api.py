"""What the browse-and-add screen asks of the box: the catalogue, and a setup's start, answers and end.

A setup starts and is answered over plain HTTP, the way Home Assistant's own setup window does it, for two
reasons. Some makers' sign-ins need to know the address the person has the house open at, which only comes
with such a request. And Home Assistant's WebSocket writes the messages it receives to its log when that is
turned up, and a password must never be in one.
"""

from __future__ import annotations

from typing import Any

from aiohttp import web
import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant, callback

from . import catalog, extras, wording
from .const import DOMAIN


@callback
def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_catalog, ws_follow, ws_stop, ws_remove, ws_room):
        websocket_api.async_register_command(hass, command)
    hass.http.register_view(StartView())
    hass.http.register_view(AnswerView())


@websocket_api.websocket_command({vol.Required("type"): "console/catalog"})
@websocket_api.async_response
async def ws_catalog(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    listing = await catalog.listing(hass)
    if not connection.user.is_admin:  # what's on the network is for whoever manages the house, as in Home Assistant itself
        listing["found"] = []
    connection.send_result(msg["id"], listing | {"is_admin": connection.user.is_admin})


@websocket_api.websocket_command({vol.Required("type"): "console/setup/follow", vol.Exclusive("setup_id", "which"): str, vol.Exclusive("what", "which"): str})
@websocket_api.require_admin
@callback
def ws_follow(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Follow a setup that's going: each change arrives as an event. By its name, it finds this person's own one
    that's still open, and starts nothing: opening a link never sets anything up by itself."""
    installer = hass.data[DOMAIN].installer
    setup = installer.setups.get(msg["setup_id"]) if "setup_id" in msg else installer.open_for(msg.get("what", ""), connection.user.id)

    @callback
    def send(view: dict[str, Any] | None) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], view))

    connection.subscriptions[msg["id"]] = installer.follow(setup.id, send) if setup else lambda: None
    connection.send_result(msg["id"])
    send(setup.view() if setup else None)  # where it is now, or that there's none


@websocket_api.websocket_command({vol.Required("type"): "console/setup/stop", vol.Required("setup_id"): str})
@websocket_api.require_admin
@callback
def ws_stop(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    hass.data[DOMAIN].installer.cancel(msg["setup_id"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "console/setup/remove", vol.Required("setup_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"ok": await hass.data[DOMAIN].installer.remove(msg["setup_id"])})


@websocket_api.websocket_command(
    {vol.Required("type"): "console/setup/room", vol.Required("setup_id"): str, vol.Required("device_id"): str, vol.Required("area_id"): str}
)
@websocket_api.require_admin
@callback
def ws_room(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"ok": hass.data[DOMAIN].installer.room(msg["setup_id"], msg["device_id"], msg["area_id"])})


async def _asked(view: HomeAssistantView, request: web.Request) -> dict[str, Any] | web.Response:
    """What was sent, or the reply that says why it can't be used."""
    if not request["hass_user"].is_admin:
        return view.json_message(wording.SETUP_ADMIN, 403)
    try:
        values = await request.json()
    except ValueError:
        values = None
    return values if isinstance(values, dict) else view.json_message("That wasn't an answer.", 400)


class StartView(HomeAssistantView):
    """Set something up."""

    url = "/api/console/setup"
    name = "api:console:setup"

    async def post(self, request: web.Request) -> web.Response:
        asked = await _asked(self, request)
        if isinstance(asked, web.Response):
            return asked
        hass = request.app["hass"]
        what, language, flow_id, extra_id = (str(asked.get(key) or "") for key in ("what", "language", "flow_id", "extra"))
        installer, user_id, language = hass.data[DOMAIN].installer, request["hass_user"].id, language or hass.config.language
        if extra_id:  # the tap on "Yes, add it", under what it is and what it can do
            if extra := await extras.get(hass, extra_id):
                return self.json(installer.fetch(extra, user_id, language).view())
            if not extras.here(hass, extra_id):  # else it was fetched a moment ago: this is another try at setting it up
                return self.json_message(wording.EXTRA_NO_STORE, 404)
        return self.json((await installer.start(what, user_id, language, flow_id or None)).view())


class AnswerView(HomeAssistantView):
    """What the person typed, chose or did on the page a setup is waiting at."""

    url = "/api/console/setup/{setup_id}"
    name = "api:console:setup:answer"

    async def post(self, request: web.Request, setup_id: str) -> web.Response:
        values = await _asked(self, request)
        if isinstance(values, web.Response):
            return values
        installer = request.app["hass"].data[DOMAIN].installer
        if setup_id not in installer.setups:
            return self.json_message(wording.SETUP_OVER, 404)
        return self.json((await installer.answer(setup_id, values)).view())
