"""What the relay may ask of this box, over the tunnel, as a Home Assistant administrator.

- POST /api/console/relay/config: hand over the household's inference key, plan and spend, and the tokens for what
  this box asks of the site itself: `browser`, `vault`, `search` and `adapters`, each {token, expires_at}. The answer
  carries this month's usage summary, so one round trip does both.
  It also says where the agent's loop runs (`harness`: "box" or "cloud", the operator's choice) and brings what opens
  a turn in the cloud (`agent`: a token and when it ends, like `browser`). state.py keeps both; harness.py uses them.
- GET  /api/console/relay/status: versions, the cloud agent's state and the usage summary, and the
  batch of topic counts waiting to go (labels from a fixed list; the relay adds them to one total for
  all houses and tells this box in the next handover that it can forget the batch).
- GET  /api/console/relay/access: the hub asks whether to stay connected: what the household chose for cloud access, and
  whether Console's operator has this house turned off (state.operator_says), when it does stay.
- POST /api/console/relay/notify: show the household a notification.
- POST /api/console/relay/update: install the latest release of each HACS integration that has one waiting,
  then restart Home Assistant once (updates.py). Refused while switch.console_updates is off.
- GET/POST /api/console/relay/allow: the owner, or someone they invited, allowed an app on Console's site;
  answer with a login code.
- POST /api/console/relay/link: someone invited says whether they already have a login here; if so, a one-use
  ticket their browser brings to POST /api/console/link, logged in with it (people.py).
- POST /api/console/relay/people: who is in the household now; the logins of people who left end (people.py).
- GET/POST /api/console/relay/devices: what is signed in to this house, by person; end one device, or a person's
  login with everything signed in with it (devices.py).

- GET  /api/console/relay/metrics: usage details (metrics.py): counts by day of what was used, from fixed
  lists, with a story in words made from those counts. The household sees the same bytes and has a switch.

The usage summary is counts and labels only (see state.ConsoleData.summary). No message, device name or
room ever goes in it.
"""

from __future__ import annotations

import inspect
import re
from typing import Any

from aiohttp import web

from homeassistant.auth.models import Credentials
from homeassistant.components.auth import DATA_STORE, indieauth
from homeassistant.components.http import KEY_HASS_REFRESH_TOKEN_ID, HomeAssistantView
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant

from . import devices, metrics, wording
from .const import DOMAIN, VERSION
from .offers import NotAnOffer
from .people import PERSON_ID, NotTheirs, SwitchedOff
from .state import ConsoleData
from .status import status
from .updates import hacs_updates

# Home Assistant's own phone apps, and the one address each comes back to. They send no challenge, to Home
# Assistant's login either; Home Assistant knows both addresses by heart.
PHONE_APPS = {f"https://home-assistant.io/{kind}": "homeassistant://auth-callback" for kind in ("iOS", "android")}
CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
# Home Assistant 2026.11 wants to know which address it was asked at; 2026.10 doesn't take it.
ASKS_WHERE = "request_scheme" in inspect.signature(indieauth.verify_redirect_uri).parameters


def _admin(request: web.Request) -> bool:
    user = request.get("hass_user")
    return bool(user and user.is_admin)


def _report(hass: HomeAssistant, data: ConsoleData) -> dict[str, Any]:
    sunrise = hass.data.get("integrations", {}).get("sunrise")
    return {
        "console": VERSION,
        "home_assistant": HA_VERSION,
        "sunrise": str(sunrise.version) if sunrise and sunrise.version else None,
        "cloud_agent": data.cloud_state(),
        "usage": data.summary(),
        "support": {"on": data.support.on(), "until": data.data["support"].get("until")},
        "unlinked": bool(data.data.get("unlinked")),
        # The operator's switch as this box holds it, and below it what the household chose, which it leaves alone.
        "operator_access": "off" if data.turned_off else "on",
        "switches": {"cloud": data.chosen("cloud"), "ai": data.chosen("ai"), "updates": data.switch("updates"),
                     "metrics": data.switch("metrics")},
        "offer": data.offers.for_hub(),
        "updates": [{k: r[k] for k in ("name", "version", "latest", "waiting")} for r in hacs_updates(hass)],
    }


class ConfigView(HomeAssistantView):
    url = "/api/console/relay/config"
    name = "api:console:relay:config"

    async def post(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        hass: HomeAssistant = request.app["hass"]
        try:
            body = await request.json()
        except ValueError:
            return self.json_message("That wasn't JSON.", 400)
        if not isinstance(body, dict):
            return self.json_message("Send an object.", 400)
        inference = body.get("inference")
        if inference is not None and not (
            isinstance(inference, dict) and inference.get("key") and inference.get("base_url")
        ):
            return self.json_message("inference needs key and base_url.", 400)
        # What people ask, and the house's answers to the model's tools, go to this address with the household's key.
        # Never in the clear: like the site's own address (state.apply_relay_config), it is https or it isn't taken.
        if inference is not None and not (
            isinstance(inference["key"], str) and isinstance(inference["base_url"], str) and inference["base_url"].startswith("https://")
        ):
            return self.json_message("inference's base_url has to be an https address.", 400)
        data: ConsoleData = hass.data[DOMAIN]
        # The operator's word comes before everything else here. While it's off nothing else in a handover is taken, and
        # only "on" lifts it: a relay that doesn't know the word yet (rolled back) leaves it as it was.
        if (word := body.get("operator_access")) == "on" and data.turned_off:
            data.operator_says(on=True)
            await data.async_save_now()
        elif word == "off" and not data.turned_off:
            if not data.chosen("cloud"):
                return self.json_message("Cloud access is turned off for this house.", 423)
            data.operator_says(on=False)
            await data.async_save_now()
        if data.turned_off:
            return self.json(_report(hass, data))
        if data.data.get("unlinked"):
            return self.json_message("This house erased its link to Console. Someone here has to connect it again.", 409)
        if not data.switch("cloud"):
            return self.json_message("Cloud access is turned off for this house.", 423)
        data.apply_relay_config(body)
        data.data["site_sign_in"] = request.get(KEY_HASS_REFRESH_TOKEN_ID)
        await data.nudges.point_home_at_the_site()
        await data.async_save_now()
        hass.async_create_task(data.browsers.settle_owed(), "console: saved website sign-ins still to erase")
        hass.async_create_task(data.vault.settle(), "console: the vault's sealed copy")
        return self.json(_report(hass, data))


class AccessView(HomeAssistantView):
    """Whether the hub stays connected. It does when the household's own cloud access is on, and also while Console's
    operator has the house turned off: otherwise nobody could turn it on again. A hub that doesn't know this asks for
    the state of switch.console_cloud_access instead (switch.py)."""

    url = "/api/console/relay/access"
    name = "api:console:relay:access"

    async def get(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        data: ConsoleData = request.app["hass"].data[DOMAIN]
        data.hub_asked()
        return self.json({"cloud": data.chosen("cloud"), "operator": "off" if data.turned_off else "on"})


class StatusView(HomeAssistantView):
    url = "/api/console/relay/status"
    name = "api:console:relay:status"

    async def get(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        hass: HomeAssistant = request.app["hass"]
        data: ConsoleData = hass.data[DOMAIN]
        report = _report(hass, data) | {"detail": status(hass, data), "setup": await data.nudges.setup()}
        if batch := data.topics_batch():
            report["topics"] = batch
        return self.json(report)


class MetricsView(HomeAssistantView):
    """Usage details, for Console's relay (console-relay protocol/metrics.md). The answer is metrics.body():
    the same text Console settings shows the household, to the byte. Nothing is logged here."""

    url = "/api/console/relay/metrics"
    name = "api:console:relay:metrics"

    async def get(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        hass: HomeAssistant = request.app["hass"]
        data: ConsoleData = hass.data[DOMAIN]
        if data.data.get("unlinked"):
            return self.json_message("This house erased its link to Console. Someone here has to connect it again.", 409)
        if not data.switch("cloud"):
            return self.json_message("Cloud access is turned off for this house.", 423)
        return web.Response(text=metrics.body(hass, data), content_type="application/json")


class NotifyView(HomeAssistantView):
    url = "/api/console/relay/notify"
    name = "api:console:relay:notify"

    async def post(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        hass: HomeAssistant = request.app["hass"]
        try:
            body = await request.json()
            title, message = str(body["title"])[:120], str(body["message"])[:1000]
        except (ValueError, KeyError, TypeError):
            return self.json_message("Send title and message.", 400)
        await hass.services.async_call(
            "persistent_notification", "create", {"title": title, "message": message}, blocking=True
        )
        pushed = 0
        for service in hass.services.async_services().get("notify", {}):
            if service.startswith("mobile_app_"):
                await hass.services.async_call("notify", service, {"title": title, "message": message})
                pushed += 1
        return self.json({"ok": True, "phones": pushed})


class SupportView(HomeAssistantView):
    """Support mode, from the relay: a household member turning it on or off at Console's site
    (`set`), or the operator opening or closing the house (`event`), which is refused unless it's on."""

    url = "/api/console/relay/support"
    name = "api:console:relay:support"

    async def post(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        hass: HomeAssistant = request.app["hass"]
        data: ConsoleData = hass.data[DOMAIN]
        try:
            body = await request.json()
        except ValueError:
            return self.json_message("That wasn't JSON.", 400)
        if "set" in body:
            return self.json(data.support.set(bool(body["set"]), "someone in the household, at Console's site"))
        event = body.get("event")
        if event not in ("opened", "closed"):
            return self.json_message("Send set or event.", 400)
        if event == "opened" and not data.support.on():
            return self.json_message("Support mode is off for this house.", 409)
        data.support.log(f"Console's operator {event} this house.")
        return self.json({"ok": True, "on": data.support.on(), "until": data.data["support"].get("until")})


class TokenView(HomeAssistantView):
    """Whether a Home Assistant grant is this house's own. The relay asks with a grant's id (the `iss`
    of an access token, which isn't a secret) to find which house a Claude connector's request belongs
    to. It never sends a token here, and this never returns one."""

    url = "/api/console/relay/token"
    name = "api:console:relay:token"

    async def get(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        hass: HomeAssistant = request.app["hass"]
        iss = request.query.get("iss", "")
        known = bool(iss) and hass.auth.async_get_refresh_token(iss) is not None
        return self.json({"known": known})


class AllowView(HomeAssistantView):
    """Someone allowed an app (Claude's connector) on Console's site: an authorization code, the same kind
    Home Assistant's login gives, so no second login is shown. It's for the owner, or with `person` for
    someone they invited, as a login of that person's own (people.py). Only for the owner's own token,
    only to a return address Home Assistant itself accepts for that app, and only with a PKCE challenge,
    so the code is useless to anyone but the app that asked. Home Assistant's own phone apps can't send one:
    they get the same code its login page would give them, to their one address."""

    url = "/api/console/relay/allow"
    name = "api:console:relay:allow"

    async def get(self, request: web.Request) -> web.Response:
        """Whether this house can do it, so the site knows to offer it. With `person`: also whether to ask them
        if they already have a login here."""
        owner, person_id = _owner_login(request) is not None, request.query.get("person", "")
        answer = {"ok": owner, "people": True, "phone_apps": True}
        if owner and PERSON_ID.fullmatch(person_id):
            answer["ask"] = await request.app["hass"].data[DOMAIN].logins.should_ask(person_id)
        return self.json(answer)

    async def post(self, request: web.Request) -> web.Response:
        credentials = _owner_login(request)
        if credentials is None:
            return self.json_message("The owner only.", 403)
        hass: HomeAssistant = request.app["hass"]
        if hass.data[DOMAIN].turned_off:
            return self.json_message(wording.OPERATOR_OFF, 423)
        try:
            body = await request.json()
            client_id, returns_to, challenge = body["client_id"], body["redirect_uri"], body.get("code_challenge")
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.json_message("Send client_id, redirect_uri and code_challenge.", 400)
        phone = isinstance(client_id, str) and challenge is None and PHONE_APPS.get(client_id) == returns_to
        whole = all(isinstance(v, str) for v in (client_id, returns_to, challenge)) and CHALLENGE.fullmatch(challenge)
        if not phone and not whole:
            return self.json_message("Send client_id, redirect_uri and code_challenge.", 400)
        if not await indieauth.verify_redirect_uri(
            hass,
            client_id,
            returns_to,
            allow_loopback_port_change=True,
            **({"request_scheme": request.scheme, "request_netloc": request.host} if ASKS_WHERE else {}),
        ):
            return self.json_message("That isn't this app's own return address.", 400)
        if (person := body.get("person")) is not None:
            if not _is_person(person) or not isinstance(person.get("name"), str) or not person["name"].strip():
                return self.json_message("person needs id, name and admin.", 400)
            logins = hass.data[DOMAIN].logins
            try:
                credentials = await logins.login(person["id"], person["name"].strip()[:60], person["admin"], person.get("guest", False))
            except SwitchedOff:
                return self.json_message("That login is switched off in this house.", 403)
        # Home Assistant's create_auth_code() takes no challenge, so this calls what it calls.
        code = hass.data[DATA_STORE](client_id, credentials, *(() if phone else (challenge, "S256")))
        return self.json({"code": code}, headers={"Cache-Control": "no-store"})


class PeopleView(HomeAssistantView):
    """Who is in the household on Console's site now. Everyone who left loses the login made for them here."""

    url = "/api/console/relay/people"
    name = "api:console:relay:people"

    async def post(self, request: web.Request) -> web.Response:
        if _owner_login(request) is None:
            return self.json_message("The owner only.", 403)
        try:
            people = (await request.json())["people"]
        except (ValueError, KeyError, TypeError):
            return self.json_message("Send people.", 400)
        if not isinstance(people, list) or not all(_is_person(one) for one in people):
            return self.json_message("Each of people needs id and admin.", 400)
        logins = request.app["hass"].data[DOMAIN].logins
        guests = frozenset(one["id"] for one in people if one.get("guest"))
        ended = await logins.keep({one["id"]: one["admin"] for one in people}, guests)
        return self.json({"ok": True, "ended": ended})


class LinkTicketView(HomeAssistantView):
    """Someone invited said on Console's site whether they already have a login in this house."""

    url = "/api/console/relay/link"
    name = "api:console:relay:link"

    async def post(self, request: web.Request) -> web.Response:
        if _owner_login(request) is None:
            return self.json_message("The owner only.", 403)
        if request.app["hass"].data[DOMAIN].turned_off:
            return self.json_message(wording.OPERATOR_OFF, 423)
        try:
            body = await request.json()
            person_id, has_one = body["person"], body["has_one"]
        except (ValueError, KeyError, TypeError):
            return self.json_message("Send person and has_one.", 400)
        if not isinstance(person_id, str) or not PERSON_ID.fullmatch(person_id) or not isinstance(has_one, bool):
            return self.json_message("Send person and has_one.", 400)
        logins = request.app["hass"].data[DOMAIN].logins
        if has_one:
            return self.json({"ticket": logins.ticket(person_id)}, headers={"Cache-Control": "no-store"})
        await logins.has_none(person_id)
        return self.json({"ok": True})


class LinkView(HomeAssistantView):
    """Their browser, logged in with the login they already had, brings the ticket: that login is theirs."""

    url = "/api/console/link"
    name = "api:console:link"

    async def post(self, request: web.Request) -> web.Response:
        try:
            ticket = (await request.json())["ticket"]
        except (ValueError, KeyError, TypeError):
            ticket = None
        if not isinstance(ticket, str):
            return self.json_message("Send ticket.", 400)
        data: ConsoleData = request.app["hass"].data[DOMAIN]
        try:
            linked = await data.logins.link(ticket, request["hass_user"])
        except NotTheirs:
            return self.json_message(wording.LINK_NOT_THEIRS, 409)
        if linked is None:
            return self.json_message(wording.LINK_TOO_LATE, 410)
        before, now = linked
        if before:
            data.history.move(before, now)
        return self.json({"ok": True})


class DevicesView(HomeAssistantView):
    """What is signed in to this house, for the People list on Console's site (devices.py)."""

    url = "/api/console/relay/devices"
    name = "api:console:relay:devices"

    async def get(self, request: web.Request) -> web.Response:
        if _owner_login(request) is None:
            return self.json_message("The owner only.", 403)
        hass: HomeAssistant = request.app["hass"]
        people = await devices.everyone(hass, hass.data[DOMAIN].logins, request.get(KEY_HASS_REFRESH_TOKEN_ID))
        return self.json({"people": people}, headers={"Cache-Control": "no-store"})

    async def post(self, request: web.Request) -> web.Response:
        """End one `device` of a `user`'s, or, without `device`, everything: the login itself. `person` in place of
        `user`: whoever the site knows by that id."""
        if _owner_login(request) is None:
            return self.json_message("The owner only.", 403)
        try:
            body = await request.json()
            user_id, person_id, device = body.get("user"), body.get("person"), body.get("device")
        except (ValueError, AttributeError):
            return self.json_message("Send user or person, and device.", 400)
        if not isinstance(user_id or person_id, str) or not (device is None or isinstance(device, str)):
            return self.json_message("Send user or person, and device.", 400)
        hass: HomeAssistant = request.app["hass"]
        logins = hass.data[DOMAIN].logins
        user = await (hass.auth.async_get_user(user_id) if user_id else logins.user_of(person_id))
        if user is None or user.system_generated:
            return self.json_message("Nobody here by that id.", 404)
        if device is not None:
            if not await devices.end(hass, user, device, request.get(KEY_HASS_REFRESH_TOKEN_ID)):
                return self.json_message("They have no such device.", 404)
            return self.json({"ok": True})
        try:
            await logins.clear(user)
        except NotTheirs:
            return self.json_message("The owner's login can't be cleared.", 409)
        return self.json({"ok": True})


def _is_person(one: Any) -> bool:
    return (
        isinstance(one, dict)
        and isinstance(one.get("id"), str)
        and bool(PERSON_ID.fullmatch(one["id"]))
        and isinstance(one.get("admin"), bool)
        and isinstance(one.get("guest", False), bool)  # a site from before 0.28.0 doesn't say
        and not (one["admin"] and one.get("guest"))
    )


def _owner_login(request: web.Request) -> Credentials | None:
    """The Home Assistant login of the owner whose token this request carries."""
    user = request.get("hass_user")
    if not (user and user.is_owner and user.is_active):
        return None
    return next((c for c in user.credentials if c.auth_provider_type == "homeassistant"), None)


class UpdateView(HomeAssistantView):
    """Console's operator pressed Update for this house: ask the household about every waiting HACS release
    (offers.py). Nothing is installed here. The household can turn being asked off (switch.console_updates)."""

    url = "/api/console/relay/update"
    name = "api:console:relay:update"

    async def post(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        hass: HomeAssistant = request.app["hass"]
        data: ConsoleData = hass.data[DOMAIN]
        if not data.chosen("cloud"):  # their own choice: an update is also for a house the operator has turned off
            return self.json_message("Cloud access is turned off for this house.", 423)
        if not data.switch("updates"):
            return self.json_message(wording.UPDATES_OFF, 423)
        return self.json(await data.offers.store())


class OfferView(HomeAssistantView):
    """The relay offers this house a release, or takes the offer back (offers.py, console-home
    protocol/releases.md). The answer is given on a person's own screen, never here."""

    url = "/api/console/relay/offer"
    name = "api:console:relay:offer"

    async def post(self, request: web.Request) -> web.Response:
        if not _admin(request):
            return self.json_message("Administrators only.", 403)
        data: ConsoleData = request.app["hass"].data[DOMAIN]
        try:
            body = await request.json()
        except ValueError:
            return self.json_message("That wasn't JSON.", 400)
        if not isinstance(body, dict):
            return self.json_message("Send an object.", 400)
        if body.get("release") is not None:  # taking an offer back is always fine
            if data.data.get("unlinked"):
                return self.json_message("This house erased its link to Console. Someone here has to connect it again.", 409)
            if not data.chosen("cloud"):  # the household's own: updates go on in a house the operator turned off
                return self.json_message("Cloud access is turned off for this house.", 423)
            if not data.switch("updates"):
                return self.json_message(wording.UPDATES_OFF, 423)
        try:
            await data.offers.release(body)
        except NotAnOffer as error:
            return self.json_message(str(error), 400)
        return self.json({"ok": True})
