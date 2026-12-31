"""Spotify on the house's speakers, with as little for a person to do as Spotify itself allows (owner,
2026-12-30: "all i need to do is connect my spotify account to it. one step. dead simple").

"Connect Spotify", said in the chat or tapped on the Music page or the music shelf, starts Music Assistant's own
setup of Spotify, and Console walks its pages the way installer.py walks Home Assistant's: it answers what it
can, and hands over only what is truly a person's. It is one of the installer's setups, so the chat, the Add tab
and every screen that shows a setup show this one too.

What a person still does, and why each is theirs (read from Music Assistant 2.11.3,
providers/spotify/setup_flow.py). It is not one step, and nothing here pretends it is:

1. Signs in to Spotify. At home: Spotify sends the browser back to the box on the home's own network. It
   takes no developer key: Music Assistant brings its own for the sign-in.
2. Says yes to Spotify's own player being fetched onto the box. Spotify doesn't let Music Assistant carry
   it, and its source says "your permission is needed": that yes is nobody else's to give.
3. Gives a key for that player, which only their own Spotify account can make, on Spotify's developer page.
   `player_key` below is where Console's own agent does that for them instead (its browser and the vault):
   until it does, they paste it once, into a field no model sees.
4. Chooses "Music Assistant Pairing" in their Spotify app, on the same Wi-Fi. Spotify's player takes its
   permission from the app, not from the sign-in.

What Console answers by itself: which player (Spotify's own, as Music Assistant does for a new setup; the
older one, which Spotify is retiring, only where Spotify's own doesn't run), how the older one is paired
(through the Spotify app), and that no developer key of the person's is wanted.

The account is the house's: whoever manages the house connects it, and everyone plays from it. Each person
their own Spotify would need Music Assistant's setup run as that person, which Console doesn't do yet.

Fail safe: a page this wasn't read for is never guessed at. The setup stops, and its button opens the Music
page, where Music Assistant's own screens can finish it. A house whose music still has a password of its own
is told to press the one-time button on that page first.

Nothing a person types here is logged, kept or shown to a model. The key lives in this setup's memory until
Music Assistant has it, and Music Assistant keeps it encrypted.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback

from . import music_app, music_setup, wording
from .const import DOMAIN
from .installer import Setup

_LOGGER = logging.getLogger(__name__)

SPOTIFY = "spotify"
DATA = "console_music_spotify"
ADDED = "console_music_spotify_added"  # the accounts these setups added, for "Take it out again"
READ_FROM = music_setup.READ_FROM
POLL_S = 2.0  # how often a wait looks whether its person has done their part
KEEP_EVERY = 30  # while a person is reading or typing, how many of those go by before Music Assistant is asked to keep the setup
SIGN_IN_S = 600  # Music Assistant gives the sign-in ten minutes
PAIR_S = 330  # and the Spotify app five
WORK_S = 150  # and itself two, for fetching Spotify's player and starting up
PAGES = 30  # more than its setup has, twice over: one that goes round in circles stops here
OWN, OLDER = "soloist", "librespot"  # Spotify's own player, and the one it is retiring
PAIRING = ("soloist_pairing", "playback_pairing")
KEY_SITE = "developer.spotify.com"
KEY_PAGE = f"https://{KEY_SITE}/dashboard/soloist"
TERMS = "https://www.spotify.com/legal/end-user-agreement/"
TOO_LONG = object()  # why a wait ended, when it was Console that stopped waiting


async def player_key(hass: HomeAssistant, user_id: str | None) -> str | None:
    """THE PLACE WHERE GETTING THE KEY PLUGS IN.

    The key Spotify's own player needs, which only this person's Spotify account can make (on KEY_PAGE: sign in,
    Generate API Key). When the house keeps exactly one key for Spotify's developer site (vault.py: the person
    typed it under Keys, or Console's agent made it there with its browser and kept it unread), that is the
    key, and nobody is asked. With none, or more than one, or the vault locked, this returns None and the
    person is asked to paste the key once. Whatever this returns is never logged and goes only to Music
    Assistant: no model, event or store may be handed it.
    """
    vault = getattr(hass.data.get(DOMAIN), "vault", None)
    if vault is None or vault.locked:
        return None
    kept = [row for row in vault.for_site(KEY_SITE) if row["kind"] == "key"]
    return vault.secret(kept[0]["id"]) or None if len(kept) == 1 else None


class _Left(Exception):
    """The person stopped this setup, or it was put away."""


class Connect:
    """One Spotify being connected: Music Assistant's setup on one side, the installer's setup on the other."""

    def __init__(self, installer, setup: Setup, user) -> None:
        self.installer, self.hass, self.setup, self.user = installer, installer.hass, setup, user
        self.token: str | None = None
        self.flow_id: str | None = None
        self.before: set[str] = set()
        self.stage: str | None = None  # what its person was last asked to do: "sign_in", "pair"
        self.player = OWN
        self._key: str | None = None  # only until Music Assistant has it
        self._agent_asked = False
        self._again = 0  # how often a pairing that didn't happen was started over
        self._answer: asyncio.Future | None = None
        self._open = False  # whether Music Assistant still has this setup going
        self._task: asyncio.Task | None = None

    @callback
    def start(self) -> None:
        self._task = self.hass.async_create_background_task(self._run(), "console spotify")

    @callback
    def answer(self, values: dict[str, Any]) -> Setup:
        """What the person typed or tapped. A sign-in or a pairing moves on by itself."""
        setup = self.setup
        if setup.status == "yours" and setup.ask and setup.ask["kind"] in ("do", "fields") and self._answer and not self._answer.done():
            setup.ask, setup.status, setup.touched = None, "working", time.monotonic()
            self._answer.set_result(values)
            self.installer.changed(setup)
        return setup

    async def _run(self) -> None:
        try:
            await self._connect()
        except _Left:
            pass
        except Exception as error:  # noqa: BLE001 (whatever Music Assistant does, the person gets plain words)
            _LOGGER.warning("Console: connecting Spotify stopped (%s)", type(error).__name__)  # the kind only
            if not self.setup.over:
                self.installer._stop(self.setup, wording.MUSIC_SPOTIFY_STOPPED[None])
        finally:
            self._key = None
            drivers(self.hass).pop(self.setup.id, None)
            if self._open and self.flow_id and self.token:  # nothing half done stays open there
                try:
                    await self._rpc("config/flows/abort", flow_id=self.flow_id)
                except (music_app.Refused, OSError, TimeoutError, ValueError):
                    pass

    async def _connect(self) -> None:
        linker = music_setup.of(self.hass)
        self.token = await linker.token_for(self.user) if linker else None
        if not self.token:  # its Home Assistant login isn't on: the one-time button on its page comes first
            self._stop(wording.MUSIC_SPOTIFY_FIRST, by_hand=True)
            return
        self.before = await self._sources()
        step = await self._rpc("config/providers/setup", timeout=WORK_S, provider_domain=SPOTIFY)
        self.flow_id, self._open = (step or {}).get("flow_id"), True
        for _ in range(PAGES):
            if self.setup.over:
                raise _Left
            if not isinstance(step, dict):  # it ended while nobody was looking
                await self._ended()
                return
            kind, page = step.get("type"), step.get("step_id")
            if kind == "finish":
                self._done(str((step.get("result") or {}).get("instance_id") or ""))
                return
            if kind == "abort":
                self._aborted(step.get("reason") == TOO_LONG)
                return
            if kind == "external" and page == "authenticate" and step.get("url"):
                self._needs({"kind": "sign_in", "title": wording.MUSIC_SPOTIFY_SIGN_IN, "text": wording.MUSIC_SPOTIFY_SIGN_IN_TEXT,
                             "link": step["url"], "label": wording.MUSIC_SPOTIFY_SIGN_IN}, "sign_in")
                step = await self._changed(step, SIGN_IN_S)
                if isinstance(step, dict) and step.get("type") != "abort":
                    self.installer._say(self.setup, wording.MUSIC_SPOTIFY_SIGNED_IN)
            elif kind == "progress" and page in PAIRING:
                self._needs({"kind": "wait", "title": wording.MUSIC_SPOTIFY_PAIR, "text": wording.MUSIC_SPOTIFY_PAIR_TEXT, "links": []}, "pair")
                step = await self._changed(step, PAIR_S)
                if isinstance(step, dict) and step.get("type") == "form" and not step.get("errors"):
                    self.installer._say(self.setup, wording.MUSIC_SPOTIFY_PAIRED)
            elif kind == "progress":
                step = await self._changed(step, WORK_S)
            elif kind == "form":
                values = await self._fill(str(page), step.get("errors") or {})
                if values is None:
                    self._stop(wording.MUSIC_SPOTIFY_STOPPED["pair"] if self._again else wording.MUSIC_SPOTIFY_BY_HAND, by_hand=not self._again)
                    return
                step = await self._rpc("config/flows/submit", timeout=WORK_S, flow_id=self.flow_id, values=values)
            else:  # a page this wasn't read for
                self._stop(wording.MUSIC_SPOTIFY_BY_HAND, by_hand=True)
                return
        self._stop(wording.MUSIC_SPOTIFY_BY_HAND, by_hand=True)

    async def _fill(self, page: str, errors: dict[str, Any]) -> dict[str, Any] | None:
        """Console's answer to one of its pages, after asking the person when it is theirs. None: not a page it knows."""
        if page == "playback_backend":
            if errors and self.player == OLDER:
                return None
            if errors:  # Spotify's own player doesn't run on this kind of box: the older one, while Spotify still lets it
                self.player = OLDER
            return {"playback_backend": self.player}
        if page == "soloist_terms" and not errors:
            await self._ask({"kind": "do", "title": wording.MUSIC_SPOTIFY_PLAYER, "text": wording.MUSIC_SPOTIFY_PLAYER_TEXT,
                             "links": [TERMS], "label": wording.MUSIC_SPOTIFY_PLAYER_YES})
            self.installer._say(self.setup, wording.MUSIC_SPOTIFY_PLAYER_SAID)
            return {"soloist_download_consent": True}
        if page == "soloist_api_key":
            refused = "soloist_api_key" in errors
            if errors and not refused:  # the key was taken: the pairing after it didn't happen. Once more, then it's said.
                again, self._again = self._again, 1
                return None if again or not self._key else {"soloist_api_key": self._key}
            if not refused and not self._agent_asked:
                self._agent_asked, self._key = True, await player_key(self.hass, self.setup.user_id)
            if refused or not self._key:
                typed = await self._ask({
                    "kind": "fields", "title": wording.MUSIC_SPOTIFY_KEY, "text": wording.MUSIC_SPOTIFY_KEY_TEXT, "links": [KEY_PAGE],
                    "fields": [{"name": "key", "label": wording.MUSIC_SPOTIFY_KEY_LABEL, "help": "", "kind": "password", "required": True, "error": None}],
                    "secret": True, "error": wording.MUSIC_SPOTIFY_KEY_BAD if refused else None, "label": wording.SETUP_GO_ON})
                self._key = str(typed.get("key") or "").strip()
            return {"soloist_api_key": self._key}
        if page == "playback_auth":
            if errors and self._again:
                return None
            self._again = 1 if errors else 0
            return {"playback_auth_method": "spotify_app"}
        if page == "developer_optin" and not errors:
            return {"use_developer_key": False}
        return None

    # --- waiting ----------------------------------------------------------------------------------------

    @callback
    def _needs(self, ask: dict[str, Any], stage: str | None = None) -> None:
        self.stage = stage or self.stage
        self.installer._needs(self.setup, ask)

    async def _ask(self, ask: dict[str, Any]) -> dict[str, Any]:
        """Hand a page to the person, and wait for what they say."""
        self._answer = self.hass.loop.create_future()
        self._needs(ask)
        waited = 0
        while not self._answer.done():
            await asyncio.wait([self._answer], timeout=POLL_S)
            if self.setup.over:
                raise _Left
            waited += 1
            if not self._answer.done() and waited % KEEP_EVERY == 0:
                await self._rpc("config/flows/get", flow_id=self.flow_id)  # still wanted: it puts an idle setup away
        return self._answer.result()

    async def _changed(self, step: dict[str, Any], timeout: float) -> dict[str, Any] | None:
        """The next page, once Music Assistant has moved on by itself (a sign-in came back, the app was paired).
        None when its setup is over; an abort when it took too long."""
        was, until = _mark(step), time.monotonic() + timeout
        now: dict[str, Any] | None = {"type": "abort", "step_id": "abort", "reason": TOO_LONG}
        while time.monotonic() < until:
            await asyncio.sleep(POLL_S)
            if self.setup.over:
                raise _Left
            try:
                seen = await self._rpc("config/flows/get", flow_id=self.flow_id)
            except music_app.Refused:
                now = None
                break
            if _mark(seen) != was:
                now = seen
                break
        if self.setup.status == "yours":
            self.setup.ask, self.setup.status, self.setup.touched = None, "working", time.monotonic()
            self.installer.changed(self.setup)
        return now

    # --- how it ends ------------------------------------------------------------------------------------

    async def _ended(self) -> None:
        self._open = False
        if new := await self._sources() - self.before:
            self._done(sorted(new)[0])
        else:
            self._stop(wording.MUSIC_SPOTIFY_STOPPED.get(self.stage) or wording.MUSIC_SPOTIFY_STOPPED[None])

    @callback
    def _aborted(self, timed_out: bool) -> None:
        """Its own reason comes in its own words, for its own screens. Here it is said by where it stopped."""
        self._open = timed_out  # one that Console gave up waiting on is still going there
        self._stop(wording.MUSIC_SPOTIFY_STOPPED.get(self.stage) or wording.MUSIC_SPOTIFY_STOPPED[None])

    @callback
    def _done(self, account: str) -> None:
        setup = self.setup
        self._open = False
        added = self.hass.data.setdefault(ADDED, {})
        for gone in [known for known in added if known not in self.installer.setups]:  # as many as there are setups, no more
            del added[gone]
        if account:
            added[setup.id] = account
        setup.status, setup.ask = "done", None
        setup.result = {"working": True, "says": wording.MUSIC_SPOTIFY_DONE, "devices": [], "more": 0, "rooms": []}
        self.installer.changed(setup)

    @callback
    def _stop(self, why: str, by_hand: bool = False) -> None:
        if by_hand:
            self.installer._stop(self.setup, why, link=f"/{music_app.PANEL_URL}", label=wording.MUSIC_OPEN)
        else:
            self.installer._stop(self.setup, why)

    # --- talking to Music Assistant ---------------------------------------------------------------------

    async def _sources(self) -> set[str]:
        return await sources(self.hass, self.token)

    async def _rpc(self, command: str, timeout: float = 30, **args: Any) -> Any:
        return await music_app._rpc(self.hass, self.token, command, timeout=timeout, **args)  # noqa: SLF001


def _mark(step: dict[str, Any]) -> tuple[Any, Any, bool]:
    return step.get("type"), step.get("step_id"), bool(step.get("errors"))


async def sources(hass: HomeAssistant, token: str) -> set[str]:
    """The Spotify accounts the house's music has."""
    rows = await music_app._rpc(hass, token, "config/providers", provider_domain=SPOTIFY)  # noqa: SLF001
    return {str(row.get("instance_id")) for row in rows or [] if isinstance(row, dict) and row.get("domain", SPOTIFY) == SPOTIFY}


def drivers(hass: HomeAssistant) -> dict[str, Connect]:
    return hass.data.setdefault(DATA, {})


def driver_of(hass: HomeAssistant, setup_id: str) -> Connect | None:
    """The setup's own driver, when it is one of these and not one of Home Assistant's (installer.answer)."""
    return drivers(hass).get(setup_id)


def here(hass: HomeAssistant) -> bool:
    """Whether this house's music can take a Spotify account: Home Assistant knows a Music Assistant."""
    return bool(music_app.ma_url(hass))


async def takes(hass: HomeAssistant, domain: str) -> bool:
    """Whether "Spotify" means the house's music here, and not Home Assistant's own Spotify, which wants a key
    registered with Spotify first. Music a box came with that only has to be linked is linked now."""
    return domain == SPOTIFY and (here(hass) or await music_setup.asked(hass) == music_setup.LINKED)


def in_catalog(hass: HomeAssistant, rows: dict[str, dict[str, Any]]) -> dict[str, str]:
    """On the Add tab, where the house has its own music: Spotify is a sign-in, and what it gives is said as that."""
    if not here(hass) or SPOTIFY not in rows:
        return {}
    rows[SPOTIFY]["how"] = "online"
    return {SPOTIFY: wording.MUSIC_SPOTIFY_GIVES}


async def take_out(installer, setup_id: str) -> bool | None:
    """"Take it out again", on a Spotify these pages just connected: the account leaves the house's music
    (installer.remove). None when the setup isn't one of these."""
    hass = installer.hass
    account, setup = hass.data.get(ADDED, {}).get(setup_id), installer.setups.get(setup_id)
    if account is None or setup is None:
        return None
    linker = music_setup.of(hass)
    user = await hass.auth.async_get_user(setup.user_id) if setup.user_id else None
    token = await linker.token_for(user) if linker and user and user.is_admin else None
    if not token:
        return False
    try:
        await music_app._rpc(hass, token, "config/providers/remove", instance_id=account)  # noqa: SLF001
    except (music_app.Refused, OSError, TimeoutError, ValueError):
        return False
    hass.data[ADDED].pop(setup_id, None)
    installer.setups.pop(setup_id, None)
    return True


async def connected(hass: HomeAssistant, user, token: str | None = None) -> bool | None:
    """Whether the house's music has a Spotify account. None when that can't be known (its login isn't on)."""
    linker = music_setup.of(hass)
    token = token or (await linker.token_for(user) if linker else None)
    if not token:
        return None
    try:
        return bool(await sources(hass, token))
    except (music_app.Refused, OSError, TimeoutError, ValueError):
        if linker:
            linker.forget_token(user)
        return None


async def _music_itself(installer, user_id: str | None, language: str, found: bool = False) -> Setup | None:
    """Someone tapped Music Assistant on the music shelf, or among what was found (`found`: it is this box's own). On a
    box that came with it there is nothing to ask: it is linked now, or it will be at the box's next start, or in a
    minute. None anywhere else: Home Assistant's own pages, as before."""
    linker = music_setup.of(installer.hass)
    state = await linker.put_back() if linker else None
    # What only Console can finish never becomes Home Assistant's pages: they end at a sign-in no one here has.
    later = state in (music_setup.CLOSED, music_setup.UNSURE) or (found and state in (music_setup.ABSENT, music_setup.WAITING))
    if state != music_setup.LINKED and not later:
        return None
    setup = Setup(music_app.MA, "Music Assistant", user_id, language)
    installer.setups[setup.id] = setup
    if later:
        installer._stop(setup, wording.MUSIC_NOT_YET[state] if state == music_setup.CLOSED else wording.MUSIC_NO_SETUP)
    else:
        setup.status = "done"
        setup.entry_id = next((entry.entry_id for entry in installer.hass.config_entries.async_entries(music_app.MA)), None)  # for "Take it out again"
        setup.result = {"working": True, "says": wording.MUSIC_READY, "devices": [], "more": 0, "rooms": []}
        installer.changed(setup)
    return setup


@callback
def _found_own(hass: HomeAssistant, flow_id: str) -> bool:
    """Whether what was tapped is the box's own music. On a box that came with it, one that is gone is too: it was
    linked while the list was on somebody's screen."""
    flow = next((flow for flow in hass.config_entries.flow.async_progress_by_handler(music_app.MA) if flow["flow_id"] == flow_id), None)
    linker = music_setup.of(hass)
    return music_setup.finds_own(hass, flow) if flow else bool(linker and linker.shipped)


async def setup_for(installer, domain: str, user_id: str | None, language: str, flow_id: str | None = None) -> Setup | None:
    """The installer's setup of Spotify, when the house's own music takes it (installer.start). None: not this one.
    With `flow_id`, something found on the network was tapped: only the box's own music is Console's then."""
    hass = installer.hass
    if flow_id is not None:
        return await _music_itself(installer, user_id, language, found=True) if domain == music_app.MA and _found_own(hass, flow_id) else None
    if domain == music_app.MA and not hass.config_entries.async_entries(domain):
        return await _music_itself(installer, user_id, language)
    if not await takes(hass, domain):
        return None
    for going in installer.setups.values():
        if going.domain == SPOTIFY and going.user_id == user_id and going.status in ("working", "yours"):
            return going
    setup = Setup(SPOTIFY, "Spotify", user_id, language)
    installer.setups[setup.id] = setup
    user = await hass.auth.async_get_user(user_id) if user_id else None
    if user is None or not user.is_admin:
        installer._stop(setup, wording.SETUP_ADMIN)
        return setup
    installer._say(setup, wording.MUSIC_SPOTIFY_OPENING)
    driver = drivers(hass)[setup.id] = Connect(installer, setup, user)
    driver.start()
    return setup
