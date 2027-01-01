"""One page in a rented web browser, driven over the DevTools protocol: open an address, read it, press, type.

Only this file talks to the browser, over the one-time address Console's site gave (browse.py). That address is
control of the whole browser, so it's never logged, kept or put in an error. What may be read and pressed is
decided in `page.js`, inside the browser.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from functools import cache
import json
from pathlib import Path
import re
import time
from typing import Any
from urllib.parse import urlsplit

import aiohttp

ANSWER_S = 15  # for one thing asked of the browser
LOAD_S = 12  # the longest a page gets to settle
STILL_S = 0.6  # nothing moved for this long: it has settled
WORLD = "console"
SIZE = {"width": 1280, "height": 860}  # a laptop's window. A rented one opens far wider, too small to read in the chat
PICTURE = {"format": "jpeg", "quality": 50, "optimizeForSpeed": True}  # of a window of that size: far below MOST_BYTES
MOST_BYTES = 1024 * 1024  # of one answer from the browser: a part of a page is far less (page.js)


class Gone(Exception):
    """The browser can't be reached any more: closed, out of time, or the connection dropped."""


class PageError(Exception):
    """The page didn't do it. The words are for the model."""


@cache
def _script() -> str:
    return (Path(__file__).parent / "page.js").read_text(encoding="utf-8")


async def ready(hass) -> None:
    """Read the script once, off the event loop."""
    await hass.async_add_executor_job(_script)


class Page:
    def __init__(self, socket: aiohttp.ClientWebSocketResponse) -> None:
        self._socket = socket
        self._n = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._target = ""
        self._session = ""
        self._reader = asyncio.create_task(self._read())
        self.sized = False  # its window is SIZE, so a picture of it is small
        self.dialog = ""  # what a pop-up said, until the page is read next
        # Whether a pop-up gets OK: only while pressing what the person said yes to, or, when Console may press it by
        # itself, unless the pop-up's own words match this.
        self.agree: bool | re.Pattern[str] = False

    @classmethod
    async def connect(cls, http: aiohttp.ClientSession, address: str) -> Page:
        where = urlsplit(address)
        try:
            async with asyncio.timeout(ANSWER_S):
                async with http.get(where._replace(path="/json/version").geturl()) as answer:
                    socket_url = (await answer.json(content_type=None))["webSocketDebuggerUrl"]
                socket = await http.ws_connect(socket_url, max_msg_size=MOST_BYTES, heartbeat=20)
        except (aiohttp.ClientError, TimeoutError, KeyError, TypeError, ValueError):
            raise Gone("no connection") from None  # its own words would carry the address
        page = cls(socket)
        try:
            await page._newest()
            await page._sized()
        except BaseException:
            await page.close()
            raise
        return page

    async def close(self) -> None:
        self._reader.cancel()
        try:
            await self._socket.close()
        except (aiohttp.ClientError, OSError):
            pass

    async def _read(self) -> None:
        try:
            async for raw in self._socket:
                if raw.type is not aiohttp.WSMsgType.TEXT:
                    break
                said = json.loads(raw.data)
                if (waiting := self._waiting.pop(said.get("id"), None)) and not waiting.done():
                    waiting.set_result(said)
                elif said.get("method") == "Page.javascriptDialogOpening":
                    asked = said["params"]
                    self.dialog = str(asked.get("message") or "")[:300]
                    fine = not self.agree.search(self.dialog) if isinstance(self.agree, re.Pattern) else self.agree
                    yes = fine or asked.get("type") in ("alert", "beforeunload")
                    await self._send("Page.handleJavaScriptDialog", {"accept": yes}, said.get("sessionId", ""))
        finally:
            for waiting in self._waiting.values():
                if not waiting.done():
                    waiting.set_exception(Gone("closed"))
                    waiting.exception()
            self._waiting.clear()

    async def _send(self, method: str, params: dict[str, Any] | None, session: str) -> int:
        self._n += 1
        message = {"id": self._n, "method": method, "params": params or {}} | ({"sessionId": session} if session else {})
        await self._socket.send_str(json.dumps(message))
        return self._n

    async def _ask(self, method: str, params: dict[str, Any] | None = None, whole: bool = False) -> dict[str, Any]:
        """One thing asked of the page, or of the `whole` browser."""
        if self._reader.done() or self._socket.closed:
            raise Gone("closed")
        future = asyncio.get_running_loop().create_future()
        self._waiting[self._n + 1] = future
        try:
            async with asyncio.timeout(ANSWER_S):
                await self._send(method, params, "" if whole else self._session)
                said = await future
        except (aiohttp.ClientError, ConnectionError):
            raise Gone("closed") from None
        except TimeoutError:
            raise PageError("the page didn't answer") from None
        if "error" in said:
            raise PageError("the page couldn't do that")
        return said.get("result") or {}

    async def _newest(self) -> None:
        """Be on the page in front: the one from before, or the newest when a link opened another or that one closed."""
        found = [t["targetId"] for t in (await self._ask("Target.getTargets", whole=True))["targetInfos"] if t["type"] == "page"]
        if not hasattr(self, "_known"):
            self._known: set[str] = set(found)
        new = [target for target in found if target not in self._known]
        self._known |= set(found)
        wanted = new[0] if new else self._target if self._target in found else found[0] if found else None
        if wanted is None:
            wanted = (await self._ask("Target.createTarget", {"url": "about:blank"}, whole=True))["targetId"]
            self._known.add(wanted)
        if wanted != self._target:
            self._session = (await self._ask("Target.attachToTarget", {"targetId": wanted, "flatten": True}, whole=True))["sessionId"]
            self._target = wanted
            await self._ask("Page.enable")
            await self._ask("Target.activateTarget", {"targetId": wanted}, whole=True)

    async def _sized(self) -> None:
        """The window at a size a person can watch. A browser that won't change is used as it is."""
        try:
            window = (await self._ask("Browser.getWindowForTarget", {"targetId": self._target}, whole=True))["windowId"]
            for bounds in ({"windowState": "normal"}, SIZE):  # a full-screen one takes no size
                await self._ask("Browser.setWindowBounds", {"windowId": window, "bounds": bounds}, whole=True)
            self.sized = True
        except PageError:
            pass

    async def _run(self, call: str) -> Any:
        """One of page.js's own functions, in a world the page's scripts can't reach."""
        for last in (False, True):
            try:
                frame = (await self._ask("Page.getFrameTree"))["frameTree"]["frame"]["id"]
                world = (await self._ask("Page.createIsolatedWorld", {"frameId": frame, "worldName": WORLD}))["executionContextId"]
                await self._ask("Runtime.evaluate", {"expression": _script(), "contextId": world})
                said = await self._ask("Runtime.evaluate", {"expression": f"__console.{call}", "contextId": world, "returnByValue": True})
            except PageError:
                if last:
                    raise
                await asyncio.sleep(0.3)  # it was going to another page that very moment
                continue
            if "exceptionDetails" in said:
                raise PageError("the page couldn't be read")
            return said["result"].get("value")
        return None

    async def _on(self, call: str, ref: Any, *more: Any) -> dict[str, Any]:
        said = await self._run(f"{call}({', '.join(json.dumps(a) for a in (ref, *more))})")
        if said.get("error"):
            raise PageError(said["error"])
        return said

    async def settle(self) -> None:
        """Wait until the page has loaded and stopped changing, but never for long."""
        until, before, since = time.monotonic() + LOAD_S, None, time.monotonic()
        await asyncio.sleep(0.15)
        while time.monotonic() < until:
            await self._newest()
            now = await self._run("settled()")
            if now != before:
                before, since = now, time.monotonic()
            elif time.monotonic() - since >= STILL_S and not str(now).startswith("loading"):
                return
            await asyncio.sleep(0.2)

    async def go(self, address: str) -> None:
        said = await self._ask("Page.navigate", {"url": address})
        if said.get("errorText"):
            raise PageError("that page couldn't be opened")
        await self.settle()

    async def back(self) -> None:
        past = await self._ask("Page.getNavigationHistory")
        if past["currentIndex"] < 1:
            raise PageError("there's no page before this one")
        await self._ask("Page.navigateToHistoryEntry", {"entryId": past["entries"][past["currentIndex"] - 1]["id"]})
        await self.settle()

    async def picture(self) -> bytes | None:
        """What the page looks like now, for the person watching. Never for a model, and kept nowhere. None when there's
        none to be had this moment."""
        if not self.sized:  # one of a far larger window could be more than is taken from the browser at once
            return None
        try:
            return base64.b64decode((await self._ask("Page.captureScreenshot", PICTURE))["data"])
        except (PageError, KeyError, binascii.Error):
            return None

    async def read(self, start: int = 0) -> dict[str, Any]:
        await self._newest()
        return await self._run(f"read({int(start)})")

    async def look(self, ref: int) -> dict[str, Any]:
        return await self._on("look", ref)

    async def filled(self) -> list[list[str]]:
        return await self._run("filled()") or []

    async def fill(self, ref: int, value: str) -> None:
        """Put something the house keeps (vault.py) into a field that asks for a password or a key. Nothing reads it back."""
        await self._on("fill", ref, value)
        await self.settle()

    async def keep(self, ref: int) -> str:
        """What the page shows there and no model was given: for the vault, and nowhere else."""
        return str((await self._on("keep", ref)).get("value") or "")

    async def press(self, ref: int) -> None:
        at = await self._on("point", ref)
        for _ in range(10):  # a page may still be moving, as when the person gives the browser back and it changes size: wait for it
            await asyncio.sleep(0.05)
            was, at = at, await self._on("point", ref)
            if (was["x"], was["y"]) == (at["x"], at["y"]):
                break
        where = {"x": at["x"], "y": at["y"], "button": "left", "clickCount": 1}
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            await self._ask("Input.dispatchMouseEvent", {"type": kind, **where, "button": "none" if kind == "mouseMoved" else "left"})
        await self.settle()

    async def write(self, ref: int, text: str) -> None:
        for _ in range(3):  # a website may swap the field for another while it's being used
            if (await self._on("focus", ref)).get("set"):
                await self._on("set", ref, text)
            else:
                await self._ask("Input.insertText", {"text": text})
            await self.settle()
            if (await self._on("wrote", ref))["ok"] or not text:
                return
        raise PageError("it didn't take that")

    async def enter(self) -> None:
        key = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"}
        for kind in ("keyDown", "keyUp"):
            await self._ask("Input.dispatchKeyEvent", {"type": kind, **key})
        await self.settle()

    async def choose(self, ref: int, option: str) -> None:
        await self._on("choose", ref, option)
        await self.settle()
