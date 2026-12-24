"""Things Home Assistant doesn't come with: one yes, and Console fetches the add-on and sets it up (owner,
2026-12-23: "simply asking the user if they consent should have the agent properly download things").

Volunteers make add-ons for thousands of devices and services, and Home Assistant's own Marketplace (built in since
2026.11) lists them. No account is needed to get one from it. An add-on is somebody's program, and once it's in it can
do anything in the house that Home Assistant can, so:

- Console only offers ones on the Marketplace's own list that many people use (`PEOPLE`) and somebody still looks after
  (`FRESH`), never one that would take the place of a part of Home Assistant, and none whose job is letting people or
  programs in (`NEVER`).
- Nothing is fetched without a yes to exactly that one, from somebody who manages the house, after they were told what
  it is (`wording.extra_ask`). On the screen that's their tap. In the chat, this file reads it in the person's own
  words: no model says it for them. Another agent (Claude) asks its person and passes it on, and only for something it
  was told about first.
- It can be taken out again completely. One whose setup was left half done is kept for another try, and goes at the
  next start: taken out while Home Assistant runs, it couldn't be tried again without a restart.

What the add-on's makers wrote about it is shown to the person, and never given to a model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
import logging
from pathlib import Path
import re
import time
from typing import TYPE_CHECKING, Any

from homeassistant import components
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.loader import IntegrationNotFound, async_get_integration
from homeassistant.util import dt as dt_util

from . import wording

if TYPE_CHECKING:
    from .state import ConsoleData

_LOGGER = logging.getLogger(__name__)

STORE = "marketplace"
PEOPLE = 100  # how many must have marked it as a favourite where it's made: enough that a broken or a bad one gets noticed
FRESH = timedelta(days=550)
ASKED_S = 10 * 60  # how long an offer stands
CHAT, AGENT = "chat", "agent"  # who made an offer: an answer to one is never taken as an answer to the other
# These open the house to somebody or something else, or run whatever they're given. A person can still add them by hand.
NEVER = frozenset({
    "auth_oidc", "auth_header", "browser_mod", "extended_openai_conversation", "ha_mcp_tools", "hacs", "hass_ingress", "ingress", "nodered",
    "pyscript", "python_script_pro", "remote_homeassistant", "shell_command", "sunrise", "console", "webhook_service",
})  # fmt: skip
TAIL = re.compile(r"(_?(custom|intg|integration|component|api|alt|ha|hass|homeassistant))+$")

YES = frozenset("yes yeah yep yup sure ok okay absolutely definitely approved approve agreed agree".split())
YES_TOO = ("go ahead", "do it", "add it", "go for it", "sounds good", "of course", "please do", "get it", "install it")
WITH_YES = YES | frozenset(
    "please do it that this one go ahead for add sounds good of course get install download set up let's lets the a an i want would like to "
    "you can may thanks thank great perfect cool fine now and then hey console my".split()
)
NO = frozenset("no nope nah don't dont not cancel skip never".split())
WITH_NO = NO | frozenset("now thanks thank you it that this one add do please later mind maybe leave i want to get install right i'm good we're".split())


@dataclass(frozen=True)
class Extra:
    id: str  # the Marketplace's own
    domain: str
    name: str
    by: str
    people: int
    updated: datetime
    about: str = field(repr=False)  # its makers' own words: for the person's eyes only

    def row(self) -> dict[str, Any]:
        """For the screen that shows everything there is to add."""
        return {"domain": self.domain, "name": self.name, "how": "extra", "extra": self.id, "about": self.about, "ask": wording.extra_what(self.name, self.by, self.people)}


@dataclass
class Offer:
    extra: Extra
    at: float = field(default_factory=time.monotonic)


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _named(domain: str) -> str:
    """Its name, from the one it goes by inside Home Assistant (the list has the name of its project, "Ha Bambulab").
    It holds letters and digits only, so it can carry nothing to a model."""
    return (TAIL.sub("", domain) or domain).replace("_", " ").title().replace(" And ", " and ")


def _store(hass: HomeAssistant):
    """The Marketplace, or None where there's none: before Home Assistant 2026.11, or switched off."""
    entry = next(iter(hass.config_entries.async_loaded_entries(STORE)), None)
    return getattr(entry, "runtime_data", None)


def _when(value: Any) -> datetime:
    if isinstance(value, (int, float)):
        return dt_util.utc_from_timestamp(value)
    return dt_util.parse_datetime(str(value)) or dt_util.utc_from_timestamp(0)


@cache
def _built_in() -> frozenset[str]:
    return frozenset(path.parent.name for path in Path(components.__file__).parent.glob("*/manifest.json"))


async def listing(hass: HomeAssistant) -> list[Extra]:
    """Every add-on Console would offer here, the most used first, without the ones this house has."""
    if (store := _store(hass)) is None:
        return []
    built_in = await hass.async_add_executor_job(_built_in)
    oldest, out = dt_util.utcnow() - FRESH, {}
    for repository in store.repositories.list_all:
        data = repository.data
        if (data.stargazers_count < PEOPLE or str(data.category) != "integration" or not data.domain or data.installed or data.hide
                or data.domain in NEVER or data.domain in built_in or not store.repositories.is_default(data.id)
                or store.repositories.is_removed(data.full_name) or not repository.can_install or (updated := _when(data.last_updated)) < oldest):
            continue
        extra = Extra(str(data.id), data.domain, _named(data.domain), re.sub(r"[^\w.-]", "", data.full_name.split("/")[0])[:40],
                      int(data.stargazers_count), updated, str(data.description or "")[:300])
        if extra.domain not in out or out[extra.domain].people < extra.people:  # two made from the same one: the one people use
            out[extra.domain] = extra
    return sorted(out.values(), key=lambda e: -e.people)


async def search(hass: HomeAssistant, what: str, loosely: bool = True) -> Extra | None:
    """The add-on a person most likely means. By its name first; loosely also by what its makers say it's for."""
    wanted, words = _plain(what), [w for w in re.findall(r"[a-z0-9]+", what.lower()) if len(w) > 2]
    best, score = None, 0
    if len(wanted) < 3:
        return None
    for extra in await listing(hass):  # the most used first: it wins among equals
        names = {_plain(extra.name), _plain(extra.domain)}
        if wanted in names:
            now = 4
        elif any(name.startswith(wanted) or (len(name) > 3 and wanted.startswith(name)) for name in names):
            now = 3
        elif len(wanted) > 3 and any(wanted in name for name in names):
            now = 2
        elif loosely and words and all(re.search(rf"\b{w}", extra.about.lower()) for w in words):
            now = 1
        else:
            continue
        if now > score:
            best, score = extra, now
    return best


async def get(hass: HomeAssistant, extra_id: str) -> Extra | None:
    """One of the ones Console offers, by its id. Nothing else can be fetched."""
    return next((e for e in await listing(hass) if e.id == extra_id), None)


def here(hass: HomeAssistant, extra_id: str) -> bool:
    """Whether it's been fetched already."""
    repository = (store := _store(hass)) and store.repositories.get_by_id(extra_id)
    return bool(repository and repository.data.installed)


def said(text: str) -> bool | None:
    """Whether a person's whole message is a yes, a no, or something else. Anything more than a plain yes ("yes, but not
    in the kitchen", "yes, turn on the lights") is something else: it goes to the model, and nothing is fetched."""
    line = re.sub(r"[^a-z' ]", " ", text.lower().replace("’", "'"))
    words = line.split()
    if not words or "?" in text:
        return None
    if any(w in NO for w in words):
        return False if all(w in WITH_NO for w in words) else None
    if all(w in WITH_YES for w in words) and (any(w in YES for w in words) or any(p in " ".join(words) for p in YES_TOO)):
        return True
    return None


class Extras:
    """The offers that are open: at most one to each person from the chat, and one from their other agents."""

    def __init__(self, hass: HomeAssistant, data: ConsoleData) -> None:
        self.hass, self.data = hass, data
        self._offers: dict[tuple[str, str], Offer] = {}

    @callback
    def offer(self, user_id: str, maker: str, extra: Extra) -> None:
        self._offers[user_id, maker] = Offer(extra)

    @callback
    def _open(self, user_id: str | None, maker: str) -> Extra | None:
        offer = self._offers.pop((user_id or "", maker), None)
        return offer.extra if offer and time.monotonic() - offer.at < ASKED_S else None

    @callback
    def answered(self, user_id: str | None, text: str) -> tuple[Extra, bool] | None:
        """What a person said right after the chat offered them something. An offer is only for the very next thing they
        say: a "yes" two messages later is a yes to something else."""
        extra, yes = self._open(user_id, CHAT), said(text)
        return (extra, yes) if extra and yes is not None else None

    @callback
    def agreed(self, user_id: str | None, extra: Extra) -> bool:
        """Whether another agent was told about exactly this one before it says its person agreed."""
        return (told := self._open(user_id, AGENT)) is not None and told.id == extra.id


    @callback
    def half_done(self, extra: Extra) -> None:
        """An add-on is here, and its setup is about to start: whether it was finished is looked at the next time Home Assistant starts."""
        self.data.data["extras"][extra.id] = extra.domain
        self.data.changed()

    async def tidy(self, _hass: HomeAssistant | None = None) -> None:
        """At a start: take out the add-ons fetched since the last one that nobody finished setting up. One that's in use stays."""
        if not self.data.data["extras"] or _store(self.hass) is None:
            return
        for extra_id in list(self.data.data["extras"]):
            try:
                await take_out(self.hass, extra_id)
            except HomeAssistantError as error:
                _LOGGER.warning("Console: an add-on that was never set up couldn't be taken out (%s)", type(error).__name__)
                continue
            del self.data.data["extras"][extra_id]
            self.data.changed()


async def download(hass: HomeAssistant, extra: Extra) -> str | None:
    """Get it from its makers. None when it's here and ready to set up, or why not, in words."""
    store = _store(hass)
    repository = store and store.repositories.get_by_id(extra.id)
    if not repository:
        return wording.EXTRA_NO_STORE
    # Only here: before Home Assistant 2026.11 there's no such part to import.
    from homeassistant.components.marketplace.const import SIGNAL_REPOSITORY_INSTALLED  # noqa: PLC0415
    from homeassistant.components.marketplace.exceptions import GitHubRateLimitError, MarketplaceError  # noqa: PLC0415

    was = repository.data.installed
    try:
        await repository.async_install_repository()
    except GitHubRateLimitError:
        return wording.EXTRA_BUSY
    except MarketplaceError as error:
        _LOGGER.warning("Console: %s couldn't be fetched (%s)", extra.domain, error)
        return wording.extra_failed(extra.name)
    finally:
        if not was and repository.data.installed:
            async_dispatcher_send(hass, SIGNAL_REPOSITORY_INSTALLED, repository)
    try:
        integration = await async_get_integration(hass, extra.domain)
    except IntegrationNotFound:
        return wording.extra_restart(extra.name)
    if not integration.config_flow:
        await take_out(hass, extra.id)
        return wording.extra_by_hand(extra.name)
    return wording.extra_restart(extra.name) if repository.pending_restart else None


async def take_out(hass: HomeAssistant, extra_id: str) -> bool:
    """Remove an add-on's own files, once nothing here is set up with it."""
    store = _store(hass)
    repository = store and store.repositories.get_by_id(extra_id)
    if not repository or not repository.data.installed or hass.config_entries.async_entries(repository.data.domain):
        return False
    await repository.uninstall()
    return True
