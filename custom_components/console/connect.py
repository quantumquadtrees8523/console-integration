"""Connecting something to the house by asking for it: the `connect` tool.

"Connect Ring" starts the setup right away (installer.py). Console goes as far as it can by itself. When it needs
the person, the reply has one button that opens exactly where they're needed, and their own phone gets the same
as a notification. What they type there never reaches the chat or a model.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import difflib
import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.loader import async_get_application_credentials, async_get_custom_components, async_get_integration_descriptions
from homeassistant.util import slugify

from . import adapters, extras, vault, wording
from .const import DOMAIN, PATH_CHAT
from .state import PATH

if TYPE_CHECKING:
    from .installer import Setup

_LOGGER = logging.getLogger(__name__)

ADD = "/config/integrations/dashboard/add?domain="  # Home Assistant's own setup window
ENTRY = "/config/integrations/integration/"  # and its own page of one thing that's already here
SCREEN = "/console-home/add?setup="  # Console's: it only opens a setup that's already going, or offers to start one
CREDENTIALS = "application_credentials"  # where Home Assistant keeps the keys somebody saved
PROVIDER_S = 5  # how long Home Assistant's cloud has to say which services it signs in to
SOON_S = 8  # how long a reply waits to see whether a setup finishes by itself
FETCH_S = 25  # the same when an add-on is fetched first
# Services that sign in through the maker's site and bring their own key for it. Every other one on Home
# Assistant's list needs a key somebody registers with the maker first.
OWN_KEY = frozenset({"gentex_homelink", "ondilo_ico", "overkiz", "teslemetry", "vicare", "willow"})
PHONES = frozenset({"phone", "iphone", "ipad", "android", "tablet", "mobile", "app"})
FILLER = frozenset({"my", "the", "a", "an", "our", "new", "this", "to", "home", "assistant"})
NEAREST = 5


@dataclass(frozen=True)
class Service:
    domain: str  # whose setup it is
    name: str
    config_flow: bool
    brand: str = ""  # its own id: the same as domain, but for a brand another integration runs


def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


async def services(hass: HomeAssistant) -> list[Service]:
    """Everything Home Assistant knows how to add, brands opened up into what they hold."""
    found = await async_get_integration_descriptions(hass)
    out: dict[str, Service] = {}

    def add(domain: str, meta: dict[str, Any]) -> None:
        if "integrations" in meta:
            for inner, inner_meta in meta["integrations"].items():
                add(inner, inner_meta)
        elif meta.get("integration_type") == "virtual":  # a brand another integration runs (Fire TV, by Android TV)
            if by := meta.get("supported_by"):
                out[domain] = Service(by, meta.get("name") or domain, True, domain)
        else:
            out[domain] = Service(domain, meta.get("name") or domain.replace("_", " ").title(), bool(meta.get("config_flow")), domain)

    for half in ("core", "custom"):
        for domain, meta in (found.get(half) or {}).get("integration", {}).items():
            add(domain, meta)
    return list(out.values())


async def find(hass: HomeAssistant, what: str) -> tuple[Service | None, list[str]]:
    """The service a person means, or None and the closest names there are."""
    wanted = plain(what)
    known = await services(hass)
    if not wanted:
        return None, []
    for told_by in (lambda s: s.brand, lambda s: s.name):
        for service in known:
            if wanted == plain(told_by(service)):
                return service, []
    near = [s for s in known if len(wanted) > 2 and (wanted in plain(s.name) or (len(plain(s.name)) > 3 and plain(s.name) in wanted))]
    if len(near) == 1:
        return near[0], []
    names = sorted({s.name for s in near}, key=len)
    if not names:
        by_plain = {plain(s.name): s.name for s in known}
        names = [by_plain[key] for key in difflib.get_close_matches(wanted, by_plain, n=NEAREST, cutoff=0.6)]
    return None, names[:NEAREST]


async def needing_keys(hass: HomeAssistant) -> set[str]:
    """The services whose maker wants a key registered before anyone here can sign in to them.

    It's told from what this house holds: a key somebody saved, a way in that something here registered, or one
    that Home Assistant's own cloud offers. No service's code is loaded for it, so it's quick for all of them.
    """
    # An add-on says it can use a key even when it doesn't need one, so for those the setup itself is asked.
    need = set(await async_get_application_credentials(hass)) - OWN_KEY - set(await async_get_custom_components(hass))
    if saved := hass.data.get(CREDENTIALS):
        need -= {item["domain"] for item in saved.async_items()}
    need -= {domain for domain, ways in hass.data.get(config_entry_oauth2_flow.DATA_IMPLEMENTATIONS, {}).items() if ways}
    for name, ways_in in list(hass.data.get(config_entry_oauth2_flow.DATA_PROVIDERS, {}).items()):
        if name == CREDENTIALS:
            continue  # the saved keys, counted above
        try:
            async with asyncio.timeout(PROVIDER_S):
                need -= {domain for domain in sorted(need) if await ways_in(hass, domain)}
        except Exception:  # whatever it is, it isn't answering: a setup that needs it says so itself
            _LOGGER.debug("%s couldn't say which services it signs in to", name, exc_info=True)
    return need


async def needs_key(hass: HomeAssistant, domain: str) -> bool:
    return domain in await needing_keys(hass)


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


async def _to_phones(hass: HomeAssistant, setup: Setup) -> list[str]:
    """Send the link to the asker's own phones and nobody else's. They asked for it, so quiet hours don't hold it."""
    sent, link = [], f"{SCREEN}{setup.domain}&at={setup.id}"
    title, tag = wording.setup_needs_you(setup.name), f"console_connect_{setup.domain}"
    if setup.user_id:
        hass.data[DOMAIN].desktops.tell({"tag": tag, "title": title, "message": wording.CONNECT_TAP, "url": link}, user_id=setup.user_id)
    for action, name in phones_of(hass, setup.user_id).items():
        note = {"title": title, "message": wording.CONNECT_TAP,
                "data": {"tag": tag, "group": "console", "url": link, "clickAction": link}}
        await hass.services.async_call("notify", action, note, blocking=False)
        sent.append(name)
    return sent


async def start(hass: HomeAssistant, what: str, user_id: str | None, agent: bool = False, confirmed: bool = False,
                fill: dict[str, Any] | None = None) -> dict[str, Any]:
    """Everything needed to connect one thing: the link, where it was sent, and what to tell the person. `agent` is
    another agent than Console's own (Claude), and `confirmed` its word that its person said yes to an add-on. `fill` is
    Console's own agent answering the page a setup waits on from the vault: field -> "vault:<id>" (installer.fill)."""
    site = hass.data[DOMAIN].data.get("site")
    words = set(re.findall(r"[a-z]+", what.lower())) - FILLER
    if words and words <= PHONES:
        return {"ok": bool(site), "connects": "phone", "steps": wording.connect_phone(site)} | (
            {"link": f"{site}/_console/", "label": wording.CONNECT_PHONE_LABEL} if site else {}
        )
    from . import guide  # noqa: PLC0415 (it goes on into this one)

    if user_id and (kind := guide.kind_only(what)):  # "my speakers": whose they are comes first
        open_ = hass.data[DOMAIN].guide
        said = await open_.open(user_id, kind)
        if agent:
            open_.forget(user_id)
        return {"ok": True, "status": "ask_which", "ask": said.words, "choices": said.choices}
    service, near = await find(hass, what)
    if (service is None or not service.config_flow) and (extra := await extras.search(hass, service.name if service else what, loosely=not near)):
        maker = extras.AGENT if agent else extras.CHAT
        if agent and confirmed and hass.data[DOMAIN].extras.agreed(user_id, extra):
            return await fetch(hass, extra, user_id, agent)
        if not user_id:
            return {"ok": False, "why": wording.SETUP_ADMIN}
        hass.data[DOMAIN].extras.offer(user_id, maker, extra)
        return {"ok": True, "status": "ask_first", "service": extra.name, "ask": wording.extra_ask(extra.name, extra.by, extra.people)}
    if service is None:
        return {"ok": False, "why": wording.connect_unknown(what, near), "closest": near}
    if not service.config_flow:
        return {"ok": False, "service": service.name, "why": wording.connect_by_hand(service.name)}
    out: dict[str, Any] = {"service": service.name}
    if service.domain in wording.CONNECT_GIVES:
        out["what_it_gives"] = wording.CONNECT_GIVES[service.domain]
    if have := [entry.title for entry in hass.config_entries.async_entries(service.domain)]:
        out["already_connected"] = have
    # --- the house's own music (music_spotify.py): there, Spotify is a sign-in, and no key of anyone's to register ---
    from . import music_spotify  # noqa: PLC0415 (it reads the installer, which reads this file)

    if await music_spotify.takes(hass, service.domain):
        setup = await hass.data[DOMAIN].installer.start(service.domain, user_id, hass.config.language)
        return await _came_of(hass, setup, out | {"what_it_gives": wording.MUSIC_SPOTIFY_GIVES}, SOON_S, agent)
    if await needs_key(hass, service.domain):
        why, link = adapters.key_from(hass, service.domain, service.name)  # the app's own record may say where its key comes from
        return out | {"ok": False, "needs_key": True, "why": why, "link": link, "label": wording.connect_key_label(service.name)}
    installer = hass.data[DOMAIN].installer
    setup = await installer.start(service.domain, user_id, hass.config.language)
    if fill and not agent:
        await installer.settled(setup, SOON_S)
        if why := await installer.fill(setup.id, fill):
            return await _came_of(hass, setup, out | {"not_filled": why}, SOON_S, agent)
    return await _came_of(hass, setup, out, SOON_S, agent)


async def fetch(hass: HomeAssistant, extra: extras.Extra, user_id: str | None, agent: bool = False) -> dict[str, Any]:
    """Get an add-on its person said yes to, and set it up."""
    setup = hass.data[DOMAIN].installer.fetch(extra, user_id, hass.config.language)
    return await _came_of(hass, setup, {"service": extra.name}, FETCH_S, agent)


async def _came_of(hass: HomeAssistant, setup: Setup, out: dict[str, Any], wait: float, agent: bool) -> dict[str, Any]:
    """What a setup came to, once it's over, needs its person, or has taken as long as a reply can wait."""
    name, screen = out["service"], f"{SCREEN}{setup.domain}&at={setup.id}"
    # In Console's own chat the question is shown under the reply (screens.py), so nothing is sent to a phone.
    here = PATH.get() == PATH_CHAT and not agent
    needs = wording.SETUP_NEEDS_HERE if here else wording.SETUP_NEEDS
    shown = {"screen": {"show": "setup", "domain": setup.domain, "title": name}} if here else {}
    if agent:  # opened from another app, so with the house's own address in front
        screen = f"{hass.data[DOMAIN].data.get('site') or ''}{screen}"
    await hass.data[DOMAIN].installer.settled(setup, wait)
    did = [line["text"] for line in setup.log]
    if setup.status == "done":
        return out | {"ok": True, "status": "done", "did": did, "says": setup.result["says"]}
    if setup.status == "stopped" and setup.result.get("broke"):  # a few only start from a page (Plex): the button opens it there
        return out | {"ok": True, "status": "needs_person", "needs": needs["start"], "kind": "start"} | (shown or {"link": screen, "label": wording.setup_start(name)})
    if setup.status == "stopped":
        return out | {"ok": False, "status": "stopped", "why": setup.result["why"]} | {k: setup.result[k] for k in ("link", "label") if k in setup.result}
    waiting = setup.status == "yours"
    if waiting and not agent and setup.ask["kind"] == "fields":  # what the vault could answer: names only, never a value
        from .installer import asked_as_passwords  # noqa: PLC0415 (it reads this file)

        dots = asked_as_passwords(setup)
        out = out | {"fields": [{"field": row["name"], "label": row["label"], "takes": takes} for row in setup.ask["fields"]
                                if row["kind"] in ("text", "password") and (takes := vault.takes(row["name"], row["name"] in dots))]}
    to_tap = {} if here and waiting else {"link": screen, "label": wording.setup_go_on_with(name) if waiting else wording.setup_watch(name)}
    return out | {"ok": True, "status": "needs_person" if waiting else "working", "did": did, **to_tap,
                  **({"needs": needs[setup.ask["kind"]], "kind": setup.ask["kind"], "sent_to": [] if here else await _to_phones(hass, setup),
                      **({"screen": shown["screen"] | {"id": setup.id}} if here else {})} if waiting else {})}


async def start_found(hass: HomeAssistant, domain: str, flow_id: str, name: str, user_id: str | None) -> dict[str, Any]:
    """Set up something that had already shown up on the network."""
    setup = await hass.data[DOMAIN].installer.start(domain, user_id, hass.config.language, flow_id)
    return await _came_of(hass, setup, {"service": name}, SOON_S, False)


def says(came: dict[str, Any], fetched: bool = True) -> str:
    """What a setup came to, in words for its person: what Console answers when no model does."""
    if came["status"] == "done":
        return came["says"]
    if came["status"] == "stopped":
        return came["why"]
    if came["status"] == "needs_person":
        now = wording.SETUP_HERE if PATH.get() == PATH_CHAT and came.get("screen") else wording.SETUP_NOW
        return f"{(wording.setup_is_in if fetched else wording.setup_is_ready)(came['service'])} {now[came['kind']]}"
    return wording.setup_still(came["service"])
