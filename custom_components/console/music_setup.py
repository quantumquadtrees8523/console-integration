"""Music with nothing to set up (owner, 2026-12-30: "i should have it pre-installed on the box and all i need to
do is connect my spotify account to it").

A new box comes with a Music Assistant server running beside Home Assistant. Nobody is asked anything about it.
When Console starts, when a person has just been added to the house (the owner is the first), and when someone
asks for music, Console looks for that server at the box's own address. If it answers and Home Assistant has no
music_assistant entry, Console links the two itself.

ONLY ON A BOX THAT WAS SHIPPED WITH ITS MUSIC. Linking hands whatever answers at that address a long-lived
Home Assistant token for the owner (music_app.link), so it must never happen because something merely answers
there: any program on the box can listen on a port. The box's starting configuration.yaml says it:

    console:
      music: shipped

and nothing else can (`says_shipped`, read once in __init__.py's async_setup). On every other house, and with a
bare `console:` line, Console asks that address nothing, links nothing by itself and makes no token: adding
Music Assistant is then a person's own act, through Home Assistant's setup and the one-time button on the Music
page (music_app.py). A shipped box also remembers the first server it saw there, before sending it anything
(`first` in its store). If a different one answers later, the state is "changed" and nothing goes to it: no
password, no sign-in, no token. That catches a server that was swapped, not one that copies the first one's
name, which anything on the box can read.

The steps:

1. Music Assistant's first account is made, as soon as the server is seen: under the owner's own Home
   Assistant username when the house has an owner by then (the owner's house login is that account from then
   on), and as the house's own account ("console") when it has none yet. The owner, like everyone else who
   manages the house, then gets an account of their own the first time they open the Music page.
2. Music Assistant's welcome pages are marked done: nobody here needs them.
3. Music Assistant is connected to Home Assistant (music_app.link), which turns on its "sign in with Home
   Assistant". Every other person who manages the house gets their own account there the first time they
   open the Music page, with no password.
4. Home Assistant's own music_assistant integration is set up, through its own setup pages, with the box's
   own address and a token made for it. No address is ever asked of a person.
5. The Music page appears, without a restart, with a button to it on the House screen for the people who
   manage the house (Home Assistant's sidebar, which also lists it, is hidden: www/console-shell.js).

The speakers need nothing: Music Assistant finds AirPlay, Chromecast, DLNA, Sonos and the like by itself.

What is left alone: a Music Assistant that already has an account. Its first account can be made only once,
and its password is somebody's. Such a house keeps the one-time button on the Music page (music_app.py).

What can stop it, quietly: Music Assistant lets its first account be made only in the first 15 minutes after
it starts (its SETUP_WINDOW_MINUTES). After that it says no until it is started again. A house is often
claimed later than that, and Console is only set up once it is. So there are two ways in, and either is enough:

- The two lines above in the box's starting configuration.yaml. Home Assistant then loads Console at every
  start, before the house is claimed, and step 1 alone runs then (`async_setup` in __init__.py): the account
  is Console's from the box's first minutes, and the rest follows whenever the owner is made.
- Whatever can start Music Assistant again (the hub) does so, and asks for another look at
  /api/console/music/setup.

Without either, Console waits: the next time the box starts, both start together and this runs in time.
`state` says "closed" meanwhile, and nobody is told anything technical.

What is kept (.storage/console_music, private to Home Assistant): which server the box first saw, the name
and password of that first account, written before they are used so a start cut short can still get in, and
whether the link is Console's. Nothing here is logged above its kind: never a name, a password or a token.

Every step can be run again: each looks at what is there first.

Until that is done, Home Assistant finds the box's own server on the network like any other device. Nobody is
offered it (`finds_own`; owner, 2026-12-31: "we shouldn't need to set up music assistant here"): its pages would send
them to Music Assistant's sign-in, whose "Sign in with Home Assistant" opens the address Music Assistant itself uses
for Home Assistant, the box's own 127.0.0.1, which is nothing on their phone or computer.

Read against Music Assistant server 2.11.3 (API schema 133) and the music_assistant integration of Home Assistant
2026.10.4 and 2026.12.4, whose pages differ. A real box (2026.12.4, 31 December 2026) took every step up to
Home Assistant's own setup, which had a page this didn't know then: see AGENTS.md.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
import logging
import secrets
import time
from typing import Any

from aiohttp import ClientError, ClientTimeout, web

from homeassistant.auth import EVENT_USER_ADDED
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store

from . import music_app, wording

_LOGGER = logging.getLogger(__name__)

READ_FROM = "2.11.3"  # the Music Assistant server whose source these steps were read from
MA = music_app.MA
HERE = "http://127.0.0.1:8095"  # the box's own address: Music Assistant's default port, on the host's network
LOGINS_SINCE = 28  # the API schema from which Music Assistant has accounts (Home Assistant's AUTH_SCHEMA_VERSION)
DATA = "console_music_setup"
SHIPPED = "console_music_shipped"  # in hass.data, from the box's configuration.yaml and nowhere else
MARK = "shipped"  # `console:` / `  music: shipped`
VIEW = "console_music_setup_view"
DEVICE = "Console"
TOKEN_NAME = "Home Assistant"  # what Home Assistant's own setup calls the token it makes
SPARE_NAME = "console"  # the first account's name when the owner's own can't be used
ANSWER_S = 5  # how long the box's own address gets to answer
GAPS_S = (15, 30, 60, 120, 240, 480)  # tries after the first, while it isn't there or isn't answering yet: about a quarter of an hour
RENEW_S = 300 * 86400  # Music Assistant's long-lived tokens end after a year and aren't renewed by use
TOKEN_S = 3600  # how long a sign-in made for Console's own calls is used again
PAGES = 5  # more than Home Assistant's setup of it has

LINKED = "linked"  # Home Assistant knows it
ABSENT = "absent"  # nothing answered at the box's own address
THEIRS = "theirs"  # it has an account that isn't Console's: left alone
CLOSED = "closed"  # no account yet, and its window for the first one is over until it starts again
WAITING = "waiting"  # its first account is Console's; the rest waits for the house's owner
OUT = "out"  # Console had linked it, and somebody took it out again: it stays out until they add it
CHANGED = "changed"  # what answers isn't the server this box first saw: nothing is sent to it
UNSURE = "unsure"  # something didn't go as read: nothing is guessed, and it's tried again later
AGAIN = (ABSENT, CLOSED, UNSURE)  # worth another look in a while


class Linker:
    """The one thing in this house that links Music Assistant, and remembers how far it got."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.shipped = bool(hass.data.get(SHIPPED))  # whether this box was shipped with its music: read once, never set from outside
        self.whole = False  # until Console itself is set up, only the first account is made (the house isn't claimed yet)
        self._show_panel: Callable[[], Awaitable[None]] | None = None
        self._store: Store[dict[str, Any]] = Store(hass, 1, "console_music", private=True)
        self._kept: dict[str, Any] | None = None
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._asked = False  # somebody asked for a look while one was going on
        self._tokens: dict[str, tuple[float, str]] = {}  # in memory only: person -> when, their Music Assistant sign-in
        self.state: str | None = None

    # --- when it runs -----------------------------------------------------------------------------------

    @callback
    def watch(self, _event: Any = None) -> None:
        """Look now, and a few more times if it isn't there yet. One run at a time: asked meanwhile, it looks once more."""
        self._asked = True
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(self._watch(), "console music setup")

    @callback
    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()

    async def _watch(self) -> None:
        while self._asked:
            self._asked = False
            for gap in (0, *GAPS_S):
                await asyncio.sleep(gap)
                if await self.ensure() not in AGAIN:
                    break

    async def put_back(self) -> str:
        """Somebody asked for the music they had taken out (its tile on the Add tab): link it again."""
        kept = await self._load()
        if kept.pop("out", None):
            await self._store.async_save(kept)
        return await self.ensure()

    async def ensure(self) -> str:
        """Link it if it's there and isn't linked. Safe to call at any time, as often as wanted."""
        async with self._lock:
            try:
                self.state = await self._ensure()
            except Exception as error:  # noqa: BLE001 (music that can't be linked mustn't stop anything else)
                _LOGGER.debug("Console: music wasn't linked (%s)", type(error).__name__)  # the kind only: its words can hold a token
                self.state = UNSURE
        if self.state in (LINKED, OUT) and self._show_panel is not None:
            await self._show_panel()  # its page, and the way to it: there when music is, gone when it was taken out
        return self.state

    @callback
    def is_own(self, server_id: str | None) -> bool:
        """Whether a Music Assistant found on the network is the one this box came with, which is Console's to link and
        nobody's to add. Not one that has somebody's own account: only a person can sign in to that."""
        if not self.shipped or self.state == THEIRS:
            return False
        first = (self._kept or {}).get("first") or (self._kept or {}).get("server")
        return server_id == first if first else self.state is None  # before the first look, it can't be told apart

    # --- the steps --------------------------------------------------------------------------------------

    async def _ensure(self) -> str:
        entries = self.hass.config_entries.async_entries(MA)
        if not self.shipped:
            # Not a box that was shipped with its music: whatever answers at the box's own address is not asked, not
            # trusted and given nothing. Linking it is a person's own act (Home Assistant's setup, then the one-time button).
            return LINKED if entries else ABSENT
        kept = await self._load()
        if entries and not kept.get("ours"):
            return LINKED  # set up by a person: it stays theirs, with the one-time button on its page
        if not entries and kept.get("ours"):  # Console linked it, and somebody took it out again: that was their choice
            kept.update(ours=False, out=True)
            await self._store.async_save(kept)
        if not entries and kept.get("out"):
            return OUT
        info = await self._info()
        if info is None:
            return LINKED if entries else ABSENT
        first = kept.get("first") or kept.get("server")
        if first is None:  # the server this box started with: remembered before anything is sent to it
            kept["first"] = info["server_id"]
            await self._store.async_save(kept)
        elif first != info["server_id"]:
            return CHANGED  # another server answers there now: no password, sign-in or token goes to it
        if entries:
            await self._keep_well(entries[0], kept)
            return LINKED
        if int(info["schema_version"]) < LOGINS_SINCE:
            return UNSURE  # older than the one this was read from: left to a person
        if kept.get("theirs") == info["server_id"]:
            return THEIRS
        owner = await self.hass.auth.async_get_owner()
        token = await self._first_account(kept, info, owner)  # now, while it still can be: it needs no owner
        if token in (THEIRS, CLOSED, UNSURE):
            return token
        if owner is None or not self.whole:
            return WAITING  # the rest is the owner's: it's looked at again when one is made, and when Console is set up
        if not info.get("onboard_done"):
            try:
                await self._rpc(token, "config/onboard_complete")
            except music_app.Refused:
                pass  # done already
        if not (await music_app.link(self.hass, owner, token, HERE)).get("ok"):
            return UNSURE
        for_home_assistant = await self._rpc(token, "auth/token/create", name=TOKEN_NAME)
        if not isinstance(for_home_assistant, str) or not for_home_assistant:
            return UNSURE
        if await self._add_entry(for_home_assistant) is None:
            return UNSURE
        kept.update(ours=True, server=info["server_id"], token_at=time.time())
        await self._store.async_save(kept)
        _LOGGER.info("Console: this box's music is linked to the house")
        return LINKED

    async def _first_account(self, kept: dict[str, Any], info: dict[str, Any], owner) -> str:
        """A sign-in as Music Assistant's first account, made now if it has none. Or why not, as a state."""
        login = kept.get("login")
        if login:  # made on an earlier try, or about to be when that try was cut short
            status, body = await self._post("/auth/login", {"provider_id": "builtin", "credentials": login, "device_name": DEVICE})
            if status == 200 and body.get("token"):
                return str(body["token"])
            if status != 403:  # 403 is "no accounts yet": go on and make it. Anything else: it isn't ours any more
                return await self._is_theirs(kept, info)
        else:
            login = kept["login"] = {"username": _name_for(owner), "password": secrets.token_urlsafe(24)}
            await self._store.async_save(kept)  # before it's used
        named = (owner.name if owner else None) or DEVICE
        status, body = await self._post("/setup", login | {"display_name": named, "device_name": DEVICE})
        if status == 200 and body.get("token"):
            return str(body["token"])
        if status == 409:  # "Setup already completed": somebody's account is there
            return await self._is_theirs(kept, info)
        return CLOSED if status == 403 else UNSURE

    async def _is_theirs(self, kept: dict[str, Any], info: dict[str, Any]) -> str:
        kept.pop("login", None)
        kept["theirs"] = info["server_id"]
        await self._store.async_save(kept)
        return THEIRS

    async def _add_entry(self, token: str) -> ConfigEntry | None:
        """Home Assistant's own setup of Music Assistant, answered here: the box's own address, and the token."""
        flows = self.hass.config_entries.flow
        result = await flows.async_init(MA, context={"source": SOURCE_USER}, data={"url": HERE})
        for _ in range(PAGES):
            kind, step = result["type"], result.get("step_id")
            if kind is FlowResultType.CREATE_ENTRY:
                return result["result"]
            if kind is FlowResultType.ABORT:
                return next(iter(self.hass.config_entries.async_entries(MA)), None)
            if kind is FlowResultType.FORM and step == "manual" and not result.get("errors"):
                # Home Assistant from 2026.11 at the latest: it drops the address it was started with, and asks for it here.
                result = await flows.async_configure(result["flow_id"], {"url": HERE})
            elif kind is FlowResultType.FORM and step == "auth_manual" and not result.get("errors"):
                result = await flows.async_configure(result["flow_id"], {"token": token})
            elif kind is FlowResultType.EXTERNAL_STEP and step == "auth":  # it would send a person to sign in: the token is that
                result = await flows.async_configure(result["flow_id"], {"code": token})
            elif kind is FlowResultType.EXTERNAL_STEP_DONE:
                result = await flows.async_configure(result["flow_id"])
            else:
                break
        _LOGGER.debug("Console: music wasn't linked (Home Assistant's setup stopped at %s)", result.get("step_id"))
        flows.async_abort(result["flow_id"])  # a page this wasn't read for: nothing is guessed
        return None

    async def _keep_well(self, entry: ConfigEntry, kept: dict[str, Any]) -> None:
        """What Console linked stays linked: the token Home Assistant holds is made again before its year is over,
        or when Home Assistant says it was refused."""
        refused = any(self.hass.config_entries.flow.async_progress_by_handler(MA, match_context={"source": SOURCE_REAUTH}))
        if not refused and time.time() - float(kept.get("token_at") or 0) < RENEW_S:
            return
        owner = await self.hass.auth.async_get_owner()
        admin = await self.token_for(owner) if owner else None
        if admin is None and (login := kept.get("login")):
            status, body = await self._post("/auth/login", {"provider_id": "builtin", "credentials": login, "device_name": DEVICE})
            admin = str(body["token"]) if status == 200 and body.get("token") else None
        if admin is None:
            return
        fresh = await self._rpc(admin, "auth/token/create", name=TOKEN_NAME)
        if not isinstance(fresh, str) or not fresh:
            return
        for flow in self.hass.config_entries.flow.async_progress_by_handler(MA, match_context={"source": SOURCE_REAUTH}):
            self.hass.config_entries.flow.async_abort(flow["flow_id"])
        self.hass.config_entries.async_update_entry(entry, data={**entry.data, "token": fresh})
        kept["token_at"] = time.time()
        await self._store.async_save(kept)
        self.hass.config_entries.async_schedule_reload(entry.entry_id)

    # --- talking to it ----------------------------------------------------------------------------------

    async def token_for(self, user) -> str | None:
        """This person's own sign-in to Music Assistant, through its Home Assistant login. None when that isn't on
        (a house that still has the one-time button to press)."""
        if user is None or not music_app.ma_url(self.hass):
            return None
        held = self._tokens.get(user.id)
        if held and time.monotonic() - held[0] < TOKEN_S:
            return held[1]
        try:
            token = await music_app.sign_in(self.hass, user)
        except (ClientError, TimeoutError, ValueError):
            token = None
        if token:
            self._tokens[user.id] = (time.monotonic(), token)
        return token

    @callback
    def forget_token(self, user) -> None:
        self._tokens.pop(user.id, None)

    async def _load(self) -> dict[str, Any]:
        if self._kept is None:
            self._kept = await self._store.async_load() or {}
        return self._kept

    async def _info(self) -> dict[str, Any] | None:
        """What answers at the box's own address, if it is a Music Assistant."""
        try:
            async with async_get_clientsession(self.hass).get(f"{HERE}/info", timeout=ClientTimeout(total=ANSWER_S)) as resp:
                body = await resp.json(content_type=None) if resp.status == 200 else None
        except (ClientError, TimeoutError, ValueError):
            return None
        if not isinstance(body, dict) or not body.get("server_id") or not isinstance(body.get("schema_version"), int):
            return None
        return body

    async def _post(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        async with async_get_clientsession(self.hass).post(f"{HERE}{path}", json=body, timeout=ClientTimeout(total=20)) as resp:
            try:
                came = await resp.json(content_type=None)
            except ValueError:
                came = None
            return resp.status, came if isinstance(came, dict) else {}

    async def _rpc(self, token: str, command: str, **args: Any) -> Any:
        return await music_app._rpc(self.hass, token, command, HERE, **args)  # noqa: SLF001 (the same file's other half)


def _name_for(owner) -> str:
    """The owner's own Home Assistant username: Music Assistant gives a Home Assistant login the account of that
    name. Its shortest is two letters."""
    for credential in owner.credentials if owner else ():
        if credential.auth_provider_type == "homeassistant" and len(name := str(credential.data.get("username") or "").strip()) >= 2:
            return name
    return SPARE_NAME


def says_shipped(config: Any) -> bool:
    """Whether what is under `console:` in configuration.yaml says this box was shipped with its music. Only
    `music: shipped` does: a bare `console:` (nothing under it), any other value and any other shape don't."""
    return isinstance(config, dict) and config.get("music") == MARK


def of(hass: HomeAssistant) -> Linker | None:
    return hass.data.get(DATA)


@callback
def finds_own(hass: HomeAssistant, flow: Mapping[str, Any]) -> bool:
    """Whether something Home Assistant found on the network is this box's own music (`Linker.is_own`)."""
    linker = of(hass)
    return flow["handler"] == MA and linker is not None and linker.is_own((flow.get("context") or {}).get("unique_id"))


async def asked(hass: HomeAssistant) -> str | None:
    """Somebody asked for music and Home Assistant has none: look once, now."""
    linker = of(hass)
    return await linker.ensure() if linker is not None else None


def not_yet(hass: HomeAssistant) -> str:
    """Why music can't be played by name here, in words for a household."""
    linker = of(hass)
    return wording.MUSIC_NOT_YET.get(linker.state if linker else None) or wording.MUSIC_NOT_YET[None]


class MusicSetupView(HomeAssistantView):
    """Look for this box's music again now (for whoever just started it again), and say how it stands. No secrets."""

    url = "/api/console/music/setup"
    name = "api:console:music_setup"

    async def post(self, request: web.Request) -> web.Response:
        user = request.get("hass_user")
        linker = of(request.app["hass"])
        if user is None or not user.is_admin or linker is None:
            return web.json_response({"error": wording.MUSIC_ADMINS_ONLY}, status=403)
        return web.json_response({"state": await linker.ensure()})


@callback
def start(hass: HomeAssistant, entry: ConfigEntry | None = None, show_panel: Callable[[], Awaitable[None]] | None = None) -> None:
    """On a box that was shipped with its music (its configuration.yaml says so: `says_shipped`), look once Home
    Assistant is up, and again whenever a person is added (the owner is the first).

    With Console's own entry, all of it. Without one (before the house is claimed), only the first account: the one
    step that can't wait. On any other box nothing is looked for: this only keeps what the Music page needs.
    """
    linker = hass.data.get(DATA)
    if linker is None:
        linker = hass.data[DATA] = Linker(hass)
    if entry is not None:
        linker.whole, linker._show_panel = True, show_panel
    # Only a box that was shipped with its music is looked at by itself. Anywhere else nothing is watched for.
    stops = [hass.bus.async_listen(EVENT_USER_ADDED, linker.watch), async_at_started(hass, linker.watch)] if linker.shipped else []
    if entry is None:
        return
    if not hass.data.get(VIEW):
        hass.data[VIEW] = True
        hass.http.register_view(MusicSetupView())

    @callback
    def unloaded() -> None:
        linker.whole, linker._show_panel = False, None
        linker.stop()

    for stop in (*stops, unloaded):
        entry.async_on_unload(stop)
