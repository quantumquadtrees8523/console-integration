"""Sharing your own chats with Console's operator (owner, 2027-01-01: "we should expand this to the actual agent chats
too"): each request someone makes in the chat goes, whole, to the operator's project at Braintrust, so a wrong or slow
answer can be looked into step by step. The contract is console-home's protocol/traces.md.

It is off for everyone until they turn it on for themselves, in Your profile, and only someone who manages the house can:
what the model reads holds things about the whole house. Only the chat is ever shared: no calls, Assist, routines,
suggestions or other agents. What goes is what the model read and said, and what each tool was asked and gave back as the
model read it, so nothing typed on a screen of Console's own (a password, a key) is in it: no model sees those.

It goes through Console's site after the person has their reply. Nothing here can slow a reply down or break one, nothing
is kept on the box, and one that can't be sent is gone.
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from functools import wraps
import json
import logging
import time
from typing import TYPE_CHECKING, Any
import uuid

import aiohttp

from homeassistant.auth import EVENT_USER_REMOVED, EVENT_USER_UPDATED
from homeassistant.components import conversation
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.json import json_dumps

from . import wording
from .const import PATH_CHAT, VERSION

if TYPE_CHECKING:
    from .state import ConsoleData

V = 1
MOST = 768 * 1024  # bytes in one, as the site takes them
STEPS = 120
TEXT = 200_000  # characters of what was asked, or of the reply
WAIT_S = 20
AT_ONCE = 3  # on their way at a time; while that many are, a new one isn't shared
_LOGGER = logging.getLogger(__name__)


class Refused(ValueError):
    """It can't be turned on, in words for the person."""


def _extra(note: Callable[..., None]) -> Callable[..., None]:
    """Noting a request for sharing is never worth the request: if it goes wrong, the request goes on and isn't shared."""

    @wraps(note)
    def quietly(self: Shared, *args: Any, **kwargs: Any) -> None:
        try:
            note(self, *args, **kwargs)
        except Exception as error:  # noqa: BLE001
            self.lost = True
            _LOGGER.warning("Console: a chat couldn't be noted for sharing (%s)", type(error).__name__)

    return quietly


class Shared:
    """One request, while it runs: what the model read and said, and what the tools did."""

    def __init__(self, user_id: str, chat: str, asked: str) -> None:
        self.user_id, self.chat, self.asked = user_id, chat, asked
        self.at, self._began = time.time(), time.monotonic()
        self.reply = ""
        self.steps: list[dict[str, Any]] = []
        self._unread: dict[str, dict[str, Any]] = {}  # a tool call's id -> its step, until what the model reads of it is known
        self.lost = False  # something in it couldn't be noted: it isn't sent

    def _step(self, kind: str, began: float, **facts: Any) -> None:
        now = time.monotonic()
        self.steps.append({"kind": kind, "at": self.at + began - self._began, "ms": round((now - began) * 1000), **facts})

    @_extra
    def model(self, began: float, model: str, effort: str, messages: list[dict[str, Any]], offered: list[dict[str, Any]],
              done: Any = None, error: str | None = None) -> None:
        """A call to a model that began at `began` (time.monotonic) and has just ended, with its answer or why there is none."""
        self._step(
            "model", began, model=model, effort=effort, messages=messages, tools=[tool["function"]["name"] for tool in offered],
            answer=done.message if done else None, stats={**done.stats, "cost_usd": done.cost_usd} if done else {}, error=error,
        )

    @_extra
    def tools(self, began: float, calls: list[Any], results: list[Any]) -> None:
        """Tools asked for together, and whether they worked. What they gave back isn't taken from here: it can hold what the
        model mustn't read (a screen for the person, a website's own words). `read` takes what was left of it."""
        back = {one.tool_call_id: one.result for one in results}
        for call in calls:
            result = back.get(call.id)
            data = result.data if result else None
            failed = result is None or bool(result.error) or (isinstance(data, dict) and data.get("ok") is False)
            self._step("tool", began, name=call.tool_name, args=call.tool_args, result=None, failed=failed)
            self._unread[call.id] = self.steps[-1]

    @_extra
    def read(self, contents: list[Any]) -> None:
        """What the tools gave back, as it stands in the chat's memory: what the model reads, and nothing it doesn't."""
        for content in contents:
            if isinstance(content, conversation.ToolResultContent) and content.tool_call_id in self._unread:
                self._unread[content.tool_call_id]["result"] = content.result.data
        self._unread = {}

    def body(self, route: str | None) -> bytes | None:
        """The trace as it's sent. Every call to a model reads all the one before it did, so when it's too long the earlier
        calls' messages go first. None when it's still too long with none of them."""
        said = {
            "v": V, "id": uuid.uuid4().hex, "chat": self.chat[:200], "at": self.at, "ms": round((time.monotonic() - self._began) * 1000),
            "asked": self.asked[:TEXT], "reply": self.reply[:TEXT], "route": route or "", "console": VERSION,
        }
        steps = [json.loads(json_dumps(step)) for step in self.steps[-STEPS:]]
        sizes = [len(json_dumps(step).encode()) for step in steps]
        left = MOST - len(json_dumps(said).encode()) - 64 - len(steps)
        for n, step in enumerate(steps):
            if sum(sizes) <= left:
                break
            if step["kind"] == "model":
                step["messages"] = None
                sizes[n] = len(json_dumps(step).encode())
        return json_dumps(said | {"steps": steps}).encode() if sum(sizes) <= left else None


SHARED: ContextVar[Shared | None] = ContextVar("console_shared", default=None)  # the running request's, when it's being shared


class Sharing:
    def __init__(self, hass: HomeAssistant, data: ConsoleData) -> None:
        self.hass, self.data = hass, data
        self._going = 0

    def listen(self) -> Callable[[], None]:
        """Sharing ends when somebody goes or stops managing the house, and doesn't come back by itself if they do."""

        async def changed(event: Event) -> None:
            user_id = event.data["user_id"]
            if self.is_on(user_id) and not await self._may(user_id):
                await self.choose(user_id, False)

        stops = [self.hass.bus.async_listen(kind, changed) for kind in (EVENT_USER_UPDATED, EVENT_USER_REMOVED)]
        return lambda: [stop() for stop in stops] and None

    def anyone(self) -> str | None:
        """For the page that says what is sent out, which everyone here can read: that someone shares, and not who."""
        return wording.SHARING_SENT if self.data.data.get("sharing") else None

    async def _may(self, user_id: str | None) -> bool:
        """Whether this person can share at all: someone who manages the house."""
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        return bool(user and user.is_active and user.is_admin and not self.data.logins.is_guest(user.id))

    def _open(self) -> str | None:
        """What lets this box send one right now, or None."""
        return self.data.handed("traces") if self.data.switch("cloud") else None

    def is_on(self, user_id: str | None) -> bool:
        return (self.data.data.get("sharing") or {}).get(user_id) is True

    async def page(self, user_id: str) -> dict[str, Any] | None:
        """The part of Your profile about this, or None when there's nothing for this person to choose."""
        on = self.is_on(user_id)
        if not await self._may(user_id) or not (on or self._open()):
            return None
        return {"on": on, "about": wording.SHARING_ON if on else wording.SHARING_OFF, "ask": wording.SHARING_ASK, "gone": wording.SHARING_GONE}

    async def choose(self, user_id: str, on: bool) -> None:
        """Turn it on or off for this person's own chats. Raises Refused. Turning it off always works."""
        if on and not await self._may(user_id):
            raise Refused(wording.SHARING_NOT_YOURS)
        if on and self.data.support.on():  # then it may be Console's operator asking, and this is never theirs to turn on
            raise Refused(wording.SHARING_SUPPORT)
        if on and not self._open():
            raise Refused(wording.SHARING_NOWHERE)
        here = {user.id for user in await self.hass.auth.async_get_users()}
        kept = {one: True for one in self.data.data.get("sharing") or {} if one in here and one != user_id}
        self.data.data["sharing"] = kept | ({user_id: True} if on else {})
        self.data.changed()

    async def begin(self, path: str | None, user_id: str | None, chat: str, asked: str, *, spoken: bool) -> Shared | None:
        """This request, to be shared when it's over, or None: almost always. `spoken` is a voice call, which comes in by the
        chat too: whoever is in the room can be heard on one, so it never is."""
        if path != PATH_CHAT or spoken or not self.is_on(user_id) or not self._open() or self.data.support.on():
            return None
        return Shared(user_id, chat, asked) if await self._may(user_id) else None

    @callback
    def finish(self, shared: Shared | None, route: str | None) -> None:
        """The request is over, however it ended: send it, unless sharing was turned off meanwhile."""
        if shared is None or shared.lost or self._going >= AT_ONCE or not self.is_on(shared.user_id):
            return
        self._going += 1
        self.hass.async_create_background_task(self._send(shared, route), "console: a shared chat")

    async def _send(self, shared: Shared, route: str | None) -> None:
        try:
            body, token = await self.hass.async_add_executor_job(shared.body, route), self._open()
            if body is None or token is None or not self.is_on(shared.user_id):
                return
            async with async_get_clientsession(self.hass).post(
                f"{self.data.data['site']}/_console/traces", data=body,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                timeout=aiohttp.ClientTimeout(total=WAIT_S), allow_redirects=False,
            ) as answer:
                if answer.status != 200:
                    _LOGGER.info("Console: a shared chat wasn't taken (%s)", answer.status)
        except Exception as error:  # noqa: BLE001 (it's extra: whatever went wrong, the person has their reply)
            _LOGGER.info("Console: a shared chat couldn't be sent (%s)", type(error).__name__)
        finally:
            self._going -= 1
