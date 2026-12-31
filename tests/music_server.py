"""A stand-in for the Music Assistant server a box comes with, at the box's own address.

Only what Console uses, as Music Assistant 2.11.3's source has it: its first account and the short while it can
be made in, its password login, its "sign in with Home Assistant" (with PKCE), its commands at /api, the setup
of its Home Assistant plugin, and the setup of Spotify page by page. Nothing here was recorded from a real
server: it is what the source says, written down.
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from aiohttp import ClientConnectionError
import probatio as vol
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockModule, mock_config_flow, mock_integration, mock_platform
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from homeassistant import config_entries
from homeassistant.auth.models import Credentials
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.console import music_setup
from custom_components.console.const import DOMAIN

HERE = "http://127.0.0.1:8095"
ITS_OWN = "http://10.0.0.5:8095"  # how it names itself on the home's network: its OAuth client_id
VERIFIER = "v" * 43  # the PKCE verifier it keeps for a Home Assistant sign-in
SPOTIFY_PAGE = "https://accounts.spotify.com/authorize?client_id=shared&response_type=code&state=c3RhbmQtaW4"
KEY = "soloist-key-0123456789"


def challenge(verifier: str = VERIFIER) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def _jwt(name: str) -> str:
    return f"eyJhbGciOiJIUzI1NiJ9.{base64.urlsafe_b64encode(name.encode()).rstrip(b'=').decode()}.c2lnbmF0dXJl"


standing: list[Server] = []  # the stand-ins at the box's own address in this test (tests/conftest.py empties it)


class Server:
    """What it holds, and what it was sent. `at` is where it answers: the box's own address unless a test says."""

    def __init__(self, aioclient_mock, *, at: str = HERE, users: dict[str, str] | None = None, window: bool = True,
                 up: bool = True, slow: int = 0, linked: bool = False, schema: int = 133, pkce: bool = True) -> None:
        self.mock, self.at = aioclient_mock, at
        self.server_id = "stand-in"  # what it says it is: a real one keeps this for as long as it keeps its data
        if at == HERE:
            standing.append(self)
        self.users: dict[str, str] = dict(users or {})  # username -> password
        self.window, self.up, self.slow, self.linked, self.schema, self.pkce = window, up, slow, linked, schema, pkce
        self.onboard_done = False
        self.tokens: dict[str, str] = {}  # token -> whose
        self.sent: list[tuple[str, Any]] = []  # every request: its path or command, and its body
        self.plugin: dict[str, Any] | None = None  # what its Home Assistant plugin was set up with
        self.codes: list[dict[str, str]] = []  # what came back from Home Assistant's sign-in
        self.sources: list[str] = []  # the Spotify accounts it has
        self.spotify: dict[str, Any] | None = None  # the Spotify setup that is going
        self.agreed = False
        self.key: str | None = None
        self.unsupported = False  # Spotify's own player doesn't run on this kind of box
        for path, handler in (("/info", self._info), ("/auth/providers", self._providers), ("/auth/authorize", self._authorize),
                              ("/auth/callback", self._callback)):
            aioclient_mock.get(f"{at}{path}", side_effect=handler)
        for path, handler in (("/setup", self._setup), ("/auth/login", self._login), ("/api", self._api)):
            aioclient_mock.post(f"{at}{path}", side_effect=handler)

    # --- helpers ----------------------------------------------------------------------------------------

    def _reply(self, method, url, body: Any = None, status: int = 200, text: str | None = None):
        if text is not None:
            return AiohttpClientMockResponse(method, url, status=status, text=text)
        return AiohttpClientMockResponse(method, url, status=status, json=body)

    def token(self, name: str, kind: str = "session") -> str:
        made = _jwt(f"{name}:{kind}:{len(self.tokens)}")
        self.tokens[made] = name
        return made

    def commands(self, name: str) -> list[dict[str, Any]]:
        return [body["args"] for path, body in self.sent if path == name]

    def asked(self, path: str) -> int:
        return sum(1 for seen, _ in self.sent if seen == path)

    # --- its routes -------------------------------------------------------------------------------------

    async def _info(self, method, url, data):
        self.sent.append(("/info", None))
        if not self.up:
            raise ClientConnectionError
        if self.slow:  # started, but not answering yet
            self.slow -= 1
            return self._reply(method, url, status=503, text="Starting")
        return self._reply(method, url, {"server_id": self.server_id, "server_version": "2.11.3", "schema_version": self.schema,
                                         "min_supported_schema_version": 28, "base_url": ITS_OWN, "homeassistant_addon": False,
                                         "onboard_done": self.onboard_done})

    async def _setup(self, method, url, data):
        self.sent.append(("/setup", data))
        if self.users:
            return self._reply(method, url, {"success": False, "error": "Setup already completed"}, 409)
        if not self.window:
            return self._reply(method, url, {"success": False, "error": "Setup was not completed within 15 minutes"}, 403)
        if len(data["username"]) < 2 or len(data["password"]) < 8:
            return self._reply(method, url, {"success": False, "error": "too short"}, 400)
        self.users[data["username"]] = data["password"]
        return self._reply(method, url, {"success": True, "token": self.token(data["username"]), "user": {"username": data["username"], "role": "admin"}})

    async def _login(self, method, url, data):
        self.sent.append(("/auth/login", data))
        if not self.users:
            return self._reply(method, url, status=403, text="Setup required")
        given = data["credentials"]
        if self.users.get(given["username"]) != given["password"]:
            return self._reply(method, url, {"success": False, "error": "Invalid credentials"}, 401)
        return self._reply(method, url, {"success": True, "token": self.token(given["username"])})

    async def _providers(self, method, url, data):
        return self._reply(method, url, [{"provider_id": name} for name in ["builtin", *(["homeassistant"] if self.linked else [])]])

    async def _authorize(self, method, url, data):
        if not self.linked:
            return self._reply(method, url, {"error": "unknown provider"}, 400)
        query = {"response_type": "code", "client_id": ITS_OWN, "redirect_uri": f"{ITS_OWN}/auth/callback", "state": "st-1"}
        if self.pkce:
            query |= {"code_challenge": challenge(), "code_challenge_method": "S256"}
        return self._reply(method, url, {"authorization_url": f"http://127.0.0.1:8123/auth/authorize?{urlencode(query)}"})

    async def _callback(self, method, url, data):
        query = {key: value[0] for key, value in parse_qs(urlparse(str(url)).query).items()}
        self.codes.append(query)
        return self._reply(method, url, text=f'<script>const token = "{self.token("signed-in")}";</script>')

    async def _api(self, method, url, data):
        headers = self.mock.mock_calls[-1][3] or {}
        command, args = data["command"], data.get("args") or {}
        self.sent.append((command, data))
        if not self.users:
            return self._reply(method, url, status=503, text="Setup required")
        if headers.get("Authorization", "").removeprefix("Bearer ") not in self.tokens:
            return self._reply(method, url, {"error": "Authentication required"}, 401)
        handler = {
            "auth/me": lambda args: (200, {"username": "whoever"}), "config/onboard_complete": self._onboard, "auth/token/create": self._token_create, "config/providers/setup": self._provider_setup,
            "config/flows/submit": self._flow_submit, "config/flows/get": self._flow_get, "config/flows/abort": self._flow_abort,
            "config/providers": self._sources, "config/providers/remove": self._source_remove,
        }.get(command)
        if handler is None:
            return self._reply(method, url, {"error": f"unknown command {command}"}, 400)
        status, body = handler(args)
        return self._reply(method, url, body, status)

    # --- its commands -----------------------------------------------------------------------------------

    def _onboard(self, args):
        if self.onboard_done:
            return 400, {"error": "Onboarding already completed"}
        self.onboard_done = True
        return 200, None

    def _token_create(self, args):
        return 200, self.token(args["name"], "long-lived")

    def _sources(self, args):
        return 200, [{"domain": "spotify", "instance_id": name} for name in self.sources]

    def _source_remove(self, args):
        if args["instance_id"] not in self.sources:
            return 500, {"error": "unknown provider instance"}
        self.sources.remove(args["instance_id"])
        return 200, None

    def _provider_setup(self, args):
        if args["provider_domain"] == "hass":
            if self.plugin is not None:
                return 200, {"flow_id": "h0", "step_id": "abort", "type": "abort", "reason": "already_configured"}
            return 200, {"flow_id": "h1", "step_id": "user", "type": "form"}
        self.spotify = {"flow_id": "s1", "step_id": "authenticate", "type": "external", "url": SPOTIFY_PAGE}
        return 200, self.spotify

    def _flow_get(self, args):
        if self.spotify is None or args["flow_id"] != self.spotify["flow_id"]:
            return 500, {"error": "Unknown (or finished) setup flow"}
        return 200, self.spotify

    def _flow_abort(self, args):
        self.spotify = None
        return 200, None

    def _flow_submit(self, args):
        values = args["values"]
        if args["flow_id"] == "h1":
            self.plugin, self.linked = values, True
            return 200, {"flow_id": "h1", "step_id": "finish", "type": "finish"}
        if self.spotify is None or self.spotify["type"] != "form":
            return 500, {"error": "Unknown (or finished) setup flow"}
        return 200, self._spotify_next(self.spotify["step_id"], values)

    # --- Spotify's setup, page by page (providers/spotify/setup_flow.py) --------------------------------

    def _page(self, step_id: str, kind: str = "form", **more: Any) -> dict[str, Any]:
        self.spotify = {"flow_id": "s1", "step_id": step_id, "type": kind} | more
        return self.spotify

    def _end(self, kind: str, **more: Any) -> dict[str, Any]:
        last, self.spotify = {"flow_id": "s1", "step_id": kind, "type": kind} | more, None
        return last

    def signed_in(self, premium: bool = True) -> None:
        """The person signed in on Spotify's page, and Spotify sent them back to the box."""
        if not premium:
            self._end("abort", reason="A Spotify Premium account is required to use Spotify within Music Assistant.")
        else:
            self._page("playback_backend")

    def paired(self) -> None:
        """The person chose "Music Assistant Pairing" in their Spotify app."""
        self._page("developer_optin", last_step=True)

    def _spotify_next(self, step: str, values: dict[str, Any]) -> dict[str, Any]:
        if step == "playback_backend":
            if values["playback_backend"] == "librespot":
                return self._page("playback_auth")
            if self.unsupported:
                return self._page("playback_backend", errors={"base": "Spotify Soloist is not available for this system."})
            if self.key:  # a key an earlier account brought is taken over: no yes and no key are asked again
                return self._page("soloist_pairing", "progress", progress_text="Waiting for you")
            return self._page("soloist_terms")
        if step == "soloist_terms":
            self.agreed = bool(values.get("soloist_download_consent"))
            return self._page("soloist_api_key") if self.agreed else self._page("playback_backend", errors={"base": "consent"})
        if step == "soloist_api_key":
            if len(str(values.get("soloist_api_key") or "")) < 16:
                return self._page("soloist_api_key", errors={"soloist_api_key": "That key is not valid."})
            self.key = values["soloist_api_key"]
            return self._page("soloist_pairing", "progress", progress_text="Waiting for you")
        if step == "playback_auth":
            assert values["playback_auth_method"] == "spotify_app"
            return self._page("playback_pairing", "progress", progress_text="Waiting for you")
        if step == "developer_optin":
            assert values == {"use_developer_key": False}
            self.sources.append("spotify--1")
            return self._end("finish", result={"instance_id": "spotify--1"})
        raise AssertionError(step)


# --- Home Assistant's side, standing in too: the real music_assistant integration needs Music Assistant's client ---


class ItsSetup(config_entries.ConfigFlow):
    """Home Assistant's own setup of Music Assistant, as 2026.12.4 has it (and 2026.11.3): its first step takes no
    address, whatever it was started with, and asks for one on a page of its own; then a sign-in. It sends a person to
    Music Assistant's sign-in page when it was started from a browser, and asks for a token when not. What it finds
    on the network waits as a page for a person, under the server's own id."""

    VERSION = 1
    SIGN_IN_PAGE = False
    TAKES_ADDRESS_FIRST = False  # as 2026.10.4 had it: the first step takes the address it was started with
    server: Server

    async def async_step_user(self, user_input=None):
        return await self.async_step_manual(user_input if self.TAKES_ADDRESS_FIRST else None)

    async def async_step_manual(self, user_input=None):
        if user_input is None:
            return self.async_show_form(step_id="manual", data_schema=vol.Schema({vol.Required("url"): str}))
        self.url = user_input["url"]
        await self.async_set_unique_id(self.server.server_id, raise_on_progress=False)
        self._abort_if_unique_id_configured(updates={"url": self.url})
        return await self.async_step_auth()

    async def async_step_zeroconf(self, discovery_info):
        self.url = discovery_info["url"]
        await self.async_set_unique_id(discovery_info["server_id"])
        self._abort_if_unique_id_configured(updates={"url": self.url})
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(self, user_input=None):
        if user_input is None:
            return self.async_show_form(step_id="discovery_confirm", data_schema=vol.Schema({}))
        return await self.async_step_auth()

    async def async_step_auth(self, user_input=None):
        if user_input is not None and "code" in user_input:
            self.token = user_input["code"]
            return self.async_external_step_done(next_step_id="finish_auth")
        if not self.SIGN_IN_PAGE:
            return await self.async_step_auth_manual()
        return self.async_external_step(step_id="auth", url=f"{self.url}/login")

    async def async_step_finish_auth(self, user_input=None):
        return self._made(self.token)

    async def async_step_auth_manual(self, user_input=None):
        if user_input is not None:
            return self._made(user_input["token"])
        return self.async_show_form(step_id="auth_manual", data_schema=vol.Schema({vol.Required("token"): str}))

    def _made(self, token: str):
        if token not in self.server.tokens:  # its own check of the token, against the server
            return self.async_abort(reason="auth_failed")
        return self.async_create_entry(title="Music Assistant", data={"url": self.url, "token": token})


@contextmanager
def home_assistants_setup(hass: HomeAssistant):
    """Home Assistant's music_assistant integration, with the setup above. A test gives it its `server`."""

    async def fine(hass, entry):
        return True

    mock_integration(hass, MockModule("music_assistant", async_setup_entry=fine, async_unload_entry=fine))
    mock_platform(hass, "music_assistant.config_flow", None)
    flow = type("Flow", (ItsSetup,), {})
    with mock_config_flow("music_assistant", flow):
        yield flow


async def owner(hass: HomeAssistant, username: str = "sam", name: str = "Sam"):
    """The house's owner, as the hub makes one: a Home Assistant login under their first name."""
    user = await hass.auth.async_create_user(name, group_ids=["system-admin"])
    user.is_owner = True  # the first person made is; a test that already has a signed-in person says so here
    await hass.auth.async_link_user(user, Credentials(auth_provider_type="homeassistant", auth_provider_id=None, data={"username": username}, is_new=False))
    return user


SHIPPED = {DOMAIN: {"music": "shipped"}}  # what a box's configuration.yaml says when it was shipped with its music


async def console(hass: HomeAssistant, shipped: bool = True) -> music_setup.Linker:
    """Console starts, and has looked for music as often as it is going to. On a box that was shipped with its music
    unless the test says otherwise: marked here as Console's async_setup marks it, so that it looks once as a box
    does at its start. The tests of the mark itself go through configuration.yaml's own words (SHIPPED)."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    if shipped:
        hass.data[music_setup.SHIPPED] = True
    entry = MockConfigEntry(domain=DOMAIN, title="Console", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return await looked(hass)


async def looked(hass: HomeAssistant) -> music_setup.Linker:
    linker = music_setup.of(hass)
    if linker._task is not None:
        await linker._task
    await hass.async_block_till_done()
    return linker


def entries(hass: HomeAssistant):
    return hass.config_entries.async_entries("music_assistant")


async def found_on_the_network(hass: HomeAssistant, server_id: str = "stand-in", url: str = ITS_OWN) -> str:
    """Home Assistant hears a Music Assistant announce itself, and keeps a page about it for a person: its flow."""
    result = await hass.config_entries.flow.async_init(
        "music_assistant", context={"source": config_entries.SOURCE_ZEROCONF}, data={"server_id": server_id, "url": url})
    assert result["type"] == "form", result
    return result["flow_id"]


async def until(true, seconds: float = 5.0) -> None:
    """Wait for something Console does in the background."""
    import asyncio

    for _ in range(int(seconds / 0.01)):
        if true():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never happened")
