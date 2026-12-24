"""Connecting something to the house by asking for it: the `connect` tool.

"Connect Spotify" ends in one link: Home Assistant's own setup for that service, already on the right page.
The chat shows it as a button and the person's own phone gets it as a notification, so the sign-in happens
wherever they are, on the maker's page. Console never sees a password and never fills one in.

The link only opens a page. Nothing is added until the person finishes there, signed in to their own house.
"""

from __future__ import annotations

from dataclasses import dataclass
import difflib
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.loader import async_get_application_credentials, async_get_integration_descriptions
from homeassistant.util import slugify

from . import wording
from .const import DOMAIN

ADD = "/config/integrations/dashboard/add?domain="
# Services that sign in through the maker's site and bring their own key for it. Every other one on Home
# Assistant's list needs a key somebody registers with the maker first.
OWN_KEY = frozenset({"gentex_homelink", "ondilo_ico", "overkiz", "teslemetry", "vicare", "willow"})
PHONES = frozenset({"phone", "iphone", "ipad", "android", "tablet", "mobile", "app"})
FILLER = frozenset({"my", "the", "a", "an", "our", "new", "this", "to", "home", "assistant"})
NEAREST = 5


@dataclass(frozen=True)
class Service:
    domain: str
    name: str
    config_flow: bool


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


async def _services(hass: HomeAssistant) -> list[Service]:
    """Everything Home Assistant knows how to add, brands opened up into what they hold."""
    found = await async_get_integration_descriptions(hass)
    out: dict[str, Service] = {}

    def add(domain: str, meta: dict[str, Any]) -> None:
        if "integrations" in meta:
            for inner, inner_meta in meta["integrations"].items():
                add(inner, inner_meta)
        elif meta.get("integration_type") == "virtual":  # a brand another integration runs (Fire TV, by Android TV)
            if by := meta.get("supported_by"):
                out[domain] = Service(by, meta.get("name") or domain, True)
        else:
            out[domain] = Service(domain, meta.get("name") or domain.replace("_", " ").title(), bool(meta.get("config_flow")))

    for half in ("core", "custom"):
        for domain, meta in (found.get(half) or {}).get("integration", {}).items():
            add(domain, meta)
    return list(out.values())


async def find(hass: HomeAssistant, what: str) -> tuple[Service | None, list[str]]:
    """The service a person means, or None and the closest names there are."""
    wanted = _plain(what)
    services = await _services(hass)
    if not wanted:
        return None, []
    for service in services:
        if wanted in (_plain(service.name), _plain(service.domain)):
            return service, []
    near = [s for s in services if len(wanted) > 2 and (wanted in _plain(s.name) or (len(_plain(s.name)) > 3 and _plain(s.name) in wanted))]
    if len(near) == 1:
        return near[0], []
    names = sorted({s.name for s in near}, key=len)
    if not names:
        by_plain = {_plain(s.name): s.name for s in services}
        names = [by_plain[key] for key in difflib.get_close_matches(wanted, by_plain, n=NEAREST, cutoff=0.6)]
    return None, names[:NEAREST]


async def needs_key(hass: HomeAssistant, domain: str) -> bool:
    """Whether the maker wants a key registered before anyone here can sign in to it."""
    if domain in OWN_KEY or domain not in await async_get_application_credentials(hass):
        return False
    try:
        return not await config_entry_oauth2_flow.async_get_implementations(hass, domain)
    except config_entry_oauth2_flow.ImplementationUnavailableError:
        return False  # there is one, and it isn't answering right now


def phones_of(hass: HomeAssistant, user_id: str | None) -> dict[str, str]:
    """This person's own phones and tablets with the Home Assistant app: the notify action, and its name."""
    known = hass.services.async_services().get("notify", {})
    out = {}
    for entry in hass.config_entries.async_entries("mobile_app"):
        name = str(entry.data.get("device_name") or entry.title)
        action = slugify(f"mobile_app_{name}")
        if user_id and entry.data.get("user_id") == user_id and action in known:
            out[action] = name
    return out


async def _to_phones(hass: HomeAssistant, user_id: str | None, service: Service) -> list[str]:
    """Send the link to the asker's own phones and nobody else's. They asked for it, so quiet hours don't hold it."""
    sent, link = [], ADD + service.domain
    for action, name in phones_of(hass, user_id).items():
        note = {"title": wording.connect_title(service.name), "message": wording.CONNECT_TAP,
                "data": {"tag": f"console_connect_{service.domain}", "group": "console", "url": link, "clickAction": link}}
        await hass.services.async_call("notify", action, note, blocking=False)
        sent.append(name)
    return sent


async def start(hass: HomeAssistant, what: str, user_id: str | None) -> dict[str, Any]:
    """Everything needed to connect one thing: the link, where it was sent, and what to tell the person."""
    site = hass.data[DOMAIN].data.get("site")
    words = set(re.findall(r"[a-z]+", what.lower())) - FILLER
    if words and words <= PHONES:
        return {"ok": bool(site), "connects": "phone", "steps": wording.connect_phone(site)} | (
            {"link": f"{site}/_console/", "label": wording.CONNECT_PHONE_LABEL} if site else {}
        )
    service, near = await find(hass, what)
    if service is None:
        return {"ok": False, "why": wording.connect_unknown(what, near), "closest": near}
    if not service.config_flow:
        return {"ok": False, "service": service.name, "why": wording.connect_by_hand(service.name)}
    out: dict[str, Any] = {"service": service.name}
    if service.domain in wording.CONNECT_GIVES:
        out["what_it_gives"] = wording.CONNECT_GIVES[service.domain]
    if have := [entry.title for entry in hass.config_entries.async_entries(service.domain)]:
        out["already_connected"] = have
    if await needs_key(hass, service.domain):
        return out | {"ok": False, "needs_key": True, "why": wording.connect_needs_key(service.name),
                      "link": f"https://www.home-assistant.io/integrations/{service.domain}/", "label": wording.connect_key_label(service.name)}
    return out | {"ok": True, "link": ADD + service.domain, "label": wording.connect_title(service.name),
                  "sent_to": await _to_phones(hass, user_id, service), "next": wording.CONNECT_NEXT}
