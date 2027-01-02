"""The agent's loop in the cloud (console-home protocol/harness.md; owner, 2026-12-30), for a house whose operator set it so.

With `harness: "cloud"` in the handover, asking the model, and deciding what to ask it next, happens at Console's relay.
The box opens one socket for a request, sends what the request is made from, and is then told what to say and which
tools to run. Everything else stays here and is the same code either way: what a request is made from (the
instructions, this chat, the tools this person may use), every tool behind its guards, the chat's memory, Stop, and how
a request ends.

So this stands where the model provider stands. `Cloud.complete` takes what `openrouter.complete` takes and gives back
what it gives: the relay's words, and the tool calls it is waiting on. The loop in conversation.py runs those calls as
it runs a model's, and asks again with their answers.

- **The box's own loop is the default and the fallback.** A socket that can't be opened, or that closes before a word
  or a call came through it, changes nothing anyone sees: the same question goes to the model provider from here. So
  does a request's last call with no tools (`_enough`), which is the box's own promise that a request ends, and
  whatever a second model is asked after the first one failed.
- **After that, a drop ends the request** with what was done (`Dropped`), in wording.py's words.
- **One socket is one turn there, made from one set of things.** When the tools a request has change (after a web search, conversation.py), or
  how much it thinks, that turn is stopped and another opened with the chat as it stands.
- **How requests go is shared with Console's makers** (owner, 2027-01-01: "default on"): with `TRACES` on, a turn
  somebody asked for says `traced`, and the relay writes a scrubbed trace of it. It is on unless an administrator turns
  it off (switch.py), and is said wherever the rest is (wording.HARNESS_SHARED).
- **What passes through the relay**: the household's model key, the instructions, this chat, the tools' descriptions
  and what the tools answer. It keeps and logs none of it, and the household is told (wording.HARNESS_PASSES). Nothing
  of it is logged here either: only that a turn couldn't be opened or was dropped, and the kind of error.
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime
import json
import logging
import math
import time
from typing import TYPE_CHECKING, Any
import uuid

import aiohttp

from homeassistant.components import conversation as ha_conversation
from homeassistant.core import HomeAssistant

from . import features, inference as own_or_console, openrouter, preferences, wording
from .const import EFFORT_FAST, MAX_TOOL_ROUNDS, MAX_TOOL_ROUNDS_FULL, MODEL_NAMES, MODEL_TIMEOUT_S, MUST_THINK, ROUTE_FAST, ROUTE_FULL, ROUTE_PRO, TURN_USD

if TYPE_CHECKING:
    from .conversation import ConsoleAgent, Turn
    from .state import ConsoleData
    from .trail import Trail

_LOGGER = logging.getLogger(__name__)

BOX, CLOUD = "box", "cloud"  # what the handover's `harness` can say (state.py keeps it)
V = 1  # the protocol's version, said in every turn
WHERE = "/_console/agent"
TRACES = "traces"  # the switch for sharing how requests go (state.py, switch.py)
OPEN_S = 4  # to open the socket and send the turn. Longer than this and the box asks the model itself
REST_S = 60  # after a turn couldn't be opened, the box's own loop takes every request for this long without trying
BEAT_S = 20  # a socket that doesn't answer a ping within this is a dropped one
TOGETHER_S = 0.05  # calls the relay sends one after another are run together: this much quiet means it's waiting on them
SETTLE_S = 3  # after `stop`, how long the relay has to say what the turn it cut off had cost
FRAME_MOST = 1 << 20  # bytes in one frame from the relay
FRAMES_MOST = 256  # frames waiting to be read, while tools run
USD_MOST = TURN_USD * 10  # the most one turn can be said to have cost: a wrong number mustn't use up the month
PROVIDER = "cloud harness"  # who answered, in timings.py
RESTING = "console_harness_resting"  # in hass.data: until when, on the monotonic clock
WHYS = ("model", "limit", "stopped", "bad_turn")
NOT_RUN = json.dumps({"data": None, "error": "This one wasn't run. If it's still needed, ask for it again, by itself."})
_LOST = (aiohttp.ClientError, ConnectionError, RuntimeError, TimeoutError)  # what a socket that has gone says


class Dropped(Exception):
    """The socket closed partway through a request: it ends here, with what was done."""


class _Unreached(Exception):
    """No turn in the cloud, and nothing lost: the box's own loop asks instead."""


class _Resting(_Unreached):
    """The same, without having tried: one couldn't be opened a moment ago."""


def link(data: ConsoleData) -> tuple[str, str] | None:
    """Where a turn is opened and the token that opens it. None: this house's loop runs on the box, or the cloud can't
    be used right now (cloud access, AI or the cloud agent is off, there's no site, the token ran out)."""
    got, site = data.data.get("agent"), data.data.get("site")
    if not data.plan_has_ai:
        return None  # the house's own key never goes to the relay (inference.py)
    if data.data.get("harness") != CLOUD or not isinstance(got, dict) or not got.get("token") or not isinstance(site, str):
        return None
    if not (data.switch("cloud") and data.switch("ai") and data.feature("agent")):
        return None  # the relay doesn't hold the household's switches: the box does, here
    try:
        fresh = datetime.fromisoformat(got["expires_at"]) > data.now()
    except (KeyError, TypeError, ValueError):
        return None
    return ("ws" + site.removeprefix("http") + WHERE, got["token"]) if fresh else None


def passes(data: ConsoleData) -> str | None:
    """What a household is told passes through the relay, in a house set to the cloud. None in any other."""
    if not can_share(data):
        return None
    return f"{wording.HARNESS_PASSES} {wording.HARNESS_SHARED}" if data.switch(TRACES) else wording.HARNESS_PASSES


def can_share(data: ConsoleData) -> bool:
    """Whether there is anything to share: only the relay makes traces, so only in a house set to it."""
    return data.data.get("harness") == CLOUD


def sharing(data: ConsoleData) -> dict[str, Any] | None:
    """The switch for sharing how requests go, in words, for the settings page. None where it would do nothing."""
    return {"on": data.switch(TRACES), **wording.TRACES} if can_share(data) else None


def shares(data: ConsoleData) -> bool:
    """Whether copies of what people here ask go to Console's makers."""
    return can_share(data) and data.switch(TRACES)


def _traced(data: ConsoleData) -> bool:
    """Whether the relay may write a trace of this request: the household has it on, and a person asked for it
    (suggestions, style and setup are Console's own asking, made from how the household lives)."""
    from .state import PATH  # noqa: PLC0415 (state.py comes first)

    return shares(data) and PATH.get() not in (None, *features.OWN_SWITCH)


def told(data: ConsoleData) -> dict[str, str] | None:
    """The same, for the settings page: under "What is sent out", where it is an exception, and under Cloud access."""
    about = passes(data)
    return {"about": about, "besides": wording.HARNESS_BESIDES} if about else None


def for_turn(hass: HomeAssistant, data: ConsoleData, turn: Turn, trail: Trail, strong: str | None) -> Cloud | None:
    """This request's link to the loop in the cloud, or None: the box's own loop asks the model itself. `strong` is the
    model that may take over from the first one, when one may."""
    return Cloud(hass, data, turn, trail, strong) if link(data) else None


def over(turn: Turn) -> None:
    """The request has ended, however it ended: a turn still open in the cloud is stopped and its socket closed."""
    if turn.cloud is not None:
        turn.cloud.end()


def dropped(agent: ConsoleAgent, user_input, chat_log, trail: Trail, turn: Turn, keep: int) -> ha_conversation.ConversationResult:
    """The reply after a drop. As after Stop, what was done stays in the chat's memory and is said, going only by what
    the house confirmed. It counts as a request that failed."""
    from . import conversation, router  # noqa: PLC0415 (conversation.py imports this file)

    _LOGGER.warning("Console: the link to the relay closed partway through a request")
    switched, changed, still = conversation.done_so_far(chat_log.content[keep:])
    if not any(isinstance(content, ha_conversation.ToolResultContent) for content in chat_log.content[keep:]):
        del chat_log.content[keep:]
    trail.step(*wording.HARNESS_DROPPED_STEP, ok=False)
    words = wording.dropped(switched, changed, still, "" if user_input.extra_system_prompt else turn.words)  # on a call, what was cut off isn't read out
    return agent._say(user_input, chat_log, words, turn.route, router.category_for_tools(turn.calls), False, trail, turn)  # noqa: SLF001


def _usd(frame: dict[str, Any]) -> float:
    """What the relay says a turn cost, if it says so in a way that can be counted."""
    usd = frame.get("usd")
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd):
        return 0.0
    return min(max(float(usd), 0.0), USD_MOST)


class _Line:
    """One open socket: one turn at the relay. Its frames are read as they come, so a close is noticed while tools run."""

    def __init__(self, hass: HomeAssistant, ws: aiohttp.ClientWebSocketResponse) -> None:
        self.ws = ws
        self.heard = False  # a word or a call has come through it
        self.asked = 0  # how often it has answered with a step
        self.name = uuid.uuid4().hex  # the box's own name for this turn
        self.waiting: dict[str, str] = {}  # the calls the relay is waiting on: this chat's id for each, by the relay's
        self._frames: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(FRAMES_MOST)
        self.reader = hass.async_create_background_task(self._read(), "console: a turn in the cloud")

    async def _read(self) -> None:
        try:
            async for message in self.ws:
                if message.type is not aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    frame = json.loads(message.data)
                except ValueError:
                    continue
                if isinstance(frame, dict):
                    await self._frames.put(frame)
        finally:
            with contextlib.suppress(asyncio.QueueFull):
                self._frames.put_nowait(None)

    async def frame(self, wait: float | None = None) -> dict[str, Any] | None:
        """The relay's next frame, or None once the socket has closed. TimeoutError after `wait` seconds without one."""
        if self._frames.empty() and self.reader.done():
            return None
        async with asyncio.timeout(wait):
            return await self._frames.get()

    async def send(self, kind: str, **fields: Any) -> None:
        await self.ws.send_json({"type": kind, **fields})


class Cloud:
    """One request's link to the loop in the cloud."""

    def __init__(self, hass: HomeAssistant, data: ConsoleData, turn: Turn, trail: Trail, strong: str | None) -> None:
        self.hass, self.data, self.turn, self.trail, self.strong = hass, data, turn, trail, strong
        self._line: _Line | None = None
        self._made_from: tuple | None = None  # the model, whether it thinks and the tools the open turn was sent with
        self._model: str | None = None  # the model this request began with: any other is the box's own loop taking over
        self._box = False  # the box's own loop has the request from here on
        self._told = False  # the trail says where this is being worked out

    async def complete(
        self,
        session: aiohttp.ClientSession,
        inference: dict[str, Any],
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        effort: str,
        timeout_s: float = MODEL_TIMEOUT_S,
        on_delta: openrouter.Delta | None = None,
        chat: str | None = None,
    ) -> openrouter.Completion:
        """The next step of the request, as `openrouter.complete` gives it: words, or the tool calls to run. From the
        relay while a turn there can be had; from the model provider itself otherwise."""
        from .conversation import ESCALATE  # noqa: PLC0415 (conversation.py imports this file)

        # Which model answers is the relay's to decide, where the box would let a stronger one take it over.
        offered = [tool["function"] for tool in tools]
        thinking = effort != EFFORT_FAST or model in MUST_THINK
        names = tuple(tool["function"]["name"] for tool in tools)
        made_from = (model, thinking, (*names, ESCALATE) if self.turn.handing else names)
        self._model = self._model or model
        if self._line is not None and made_from != self._made_from:
            self._hang_up()  # the turn there was made from something else
        self._box = self._box or model != self._model
        if not self._box and offered:
            try:
                if self._line is None:
                    await self._open(session, inference, made_from, messages, offered)
                else:
                    await self._answer(messages)
                return await self._next(model, on_delta)
            except _Unreached as why:
                # The relay couldn't be used. The box's own loop takes over while Console's site is there, and not otherwise.
                if not await own_or_console.present(self.hass, self.data, again=not isinstance(why, _Resting)):
                    if self.turn.calls:
                        raise Dropped("Console's site went out of reach partway") from why  # what was done is said
                    raise own_or_console.Away("Console's site can't be reached") from why
                _LOGGER.info("Console: this request runs on the box (%s)", why)
                self._box = True
                if not isinstance(why, _Resting):
                    self.hass.data[RESTING] = time.monotonic() + REST_S
        return await openrouter.complete(session, inference, model, messages, tools, effort, timeout_s=timeout_s, on_delta=on_delta, chat=chat)

    def end(self) -> None:
        """Nothing more is asked in the cloud for this request. A turn still open there is stopped."""
        self._box = True
        self._hang_up()

    async def _open(self, session: aiohttp.ClientSession, inference: dict[str, Any], made_from: tuple, messages: list[dict[str, Any]], offered: list[dict[str, Any]]) -> None:
        where = link(self.data)
        if where is None or time.monotonic() < self.hass.data.get(RESTING, 0.0):
            raise _Resting("no turn can be opened right now")
        try:
            async with asyncio.timeout(OPEN_S):
                ws = await session.ws_connect(where[0], headers={"Authorization": f"Bearer {where[1]}"}, heartbeat=BEAT_S, max_msg_size=FRAME_MOST)
                self._line, self._made_from = _Line(self.hass, ws), made_from
                await self._line.send("turn", **self._turn(self._line, inference, made_from, messages, offered))
        except (*_LOST, OSError) as error:
            self._hang_up()
            raise _Unreached(type(error).__name__) from error

    def _turn(self, line: _Line, inference: dict[str, Any], made_from: tuple, messages: list[dict[str, Any]], offered: list[dict[str, Any]]) -> dict[str, Any]:
        """What a turn there is made from. The stronger model is named only where the box's own loop would let the first
        one hand a request up (`Turn.handing`): a first model that fails is always handed on from here."""
        from .conversation import ESCALATE  # noqa: PLC0415 (conversation.py imports this file)

        model, thinking, names = made_from
        handing = ESCALATE in names and self.strong
        system = messages[0]["content"] if messages and messages[0].get("role") == "system" else ""
        rounds = MAX_TOOL_ROUNDS if self.turn.route == ROUTE_FAST else MAX_TOOL_ROUNDS_FULL
        return {
            "v": V,
            "id": line.name,
            "key": inference["key"],
            "base_url": inference["base_url"],
            "models": {"quick": model, "strong": self.strong if handing else model},
            "thinking": thinking,
            "traced": _traced(self.data),
            "system": system,
            "messages": messages[1:] if system else messages,
            "tools": [{"name": tool["name"], "description": tool.get("description") or "", "parameters": tool.get("parameters") or {"type": "object", "properties": {}}} for tool in offered],
            "limits": {
                "seconds": max(1, round(self.turn.until - time.monotonic())),
                "usd": round(max(0.0, TURN_USD - self.turn.cost_usd), 4),
                "steps": max(1, rounds - self.turn.model_calls),
            },
        }

    async def _answer(self, messages: list[dict[str, Any]]) -> None:
        """Give the relay what its calls came to: what the loop put in the chat for each, as the model reads it. A call
        the loop left for later (a website, while something else was wanted too) is answered as not run."""
        line, said = self._line, {}
        for message in reversed(messages):  # back to the calls themselves: an id may have been used earlier in the chat
            if message.get("role") == "assistant":
                break
            if message.get("role") == "tool":
                said[message.get("tool_call_id")] = message.get("content")
        try:
            for theirs, ours in line.waiting.items():
                await line.send("result", id=theirs, content=said.get(ours) or NOT_RUN)
        except _LOST as error:
            self._hang_up(stop=False)
            raise Dropped(type(error).__name__) from error
        line.waiting = {}

    async def _next(self, model: str, on_delta: openrouter.Delta | None) -> openrouter.Completion:
        """Read until the relay has said its words (`done`) or is waiting on the calls it sent."""
        line, began = self._line, time.monotonic()
        text, calls, first_ms = "", [], None
        while True:
            try:
                frame = await line.frame(TOGETHER_S if calls else None)
            except TimeoutError:
                break  # it has sent the calls it wants for now
            if frame is None:
                self._hang_up(stop=False)
                if not line.heard:
                    raise _Unreached("the socket closed before anything came through it")
                raise Dropped("the socket closed")
            kind = frame.get("type")
            if kind in ("say", "call") and first_ms is None:
                first_ms = round((time.monotonic() - began) * 1000)
            if kind in ("say", "call") and not line.heard:
                line.heard = True
                if not self._told:
                    self._told = True
                    self.trail.step(*wording.HARNESS_STEP)
            if kind == "say" and isinstance(frame.get("text"), str):
                text += frame["text"]
                if on_delta is not None:
                    on_delta("text", frame["text"])
            elif kind == "call":
                call, name, args = frame.get("id"), frame.get("name"), frame.get("args")
                if not isinstance(call, str) or not isinstance(name, str) or not name:
                    self._hang_up()
                    raise openrouter.ModelError("the cloud harness sent a call that can't be run")
                if call in line.waiting:
                    continue  # the same call twice is one call
                # The relay's ids start again with every turn (c1, c2, ...), and a chat holds many: here each is its own.
                ours = line.waiting[call] = f"{line.name[:12]}_{call}"[:64]
                calls.append({"id": ours, "type": "function", "function": {"name": name, "arguments": json.dumps(args if isinstance(args, dict) else {})}})
                if on_delta is not None:
                    on_delta("tool", name)  # what `console_ask` and `console_cannot` mean is heard at once
            elif kind == "done":
                usd = self._done(frame, model, line)
                return self._step(model, text, calls, usd, began, first_ms)
            elif kind == "failed":
                self._failed(frame, model, line)
        line.asked += 1
        return self._step(model, text, calls, 0.0, began, first_ms)

    @staticmethod
    def _step(model: str, text: str, calls: list[dict[str, Any]], usd: float, began: float, first_ms: int | None) -> openrouter.Completion:
        message: dict[str, Any] = {"role": "assistant", "content": text or None} | ({"tool_calls": calls} if calls else {})
        return openrouter.Completion(message=message, cost_usd=usd, model=model, stats={"provider": PROVIDER, "first_ms": first_ms})

    def _done(self, frame: dict[str, Any], model: str, line: _Line) -> float:
        """The turn ended there with its last words. What it cost is counted with them, by the loop, unless the stronger
        model finished it: then it's counted here, as that model's."""
        usd, turn = _usd(frame), self.turn
        self._hang_up(stop=False)
        self._box = True  # that turn is over: anything more this request needs is asked from here
        made = frame.get("calls")
        if isinstance(made, int) and not isinstance(made, bool):
            turn.model_calls += max(0, min(made, MAX_TOOL_ROUNDS_FULL) - line.asked - 1)  # those it made that weren't a step here
        if frame.get("route") != "strong" or not self.strong or self.strong == model:
            return usd
        mine = self.strong == preferences.models(self.data)[0]  # somebody picked another model, and the house's own took over
        turn.route = ROUTE_FULL if mine else ROUTE_PRO
        turn.model = MODEL_NAMES[self.strong] if turn.model else ""
        self.trail.step("Handed to the house's own model" if mine else "Handed to the stronger model", f"{MODEL_NAMES[self.strong]}: the first model didn't finish this one.")
        turn.cost_usd += usd
        self.data.add_spend(usd, model=self.strong)
        return 0.0

    def _failed(self, frame: dict[str, Any], model: str, line: _Line) -> None:
        """The turn ended there without an answer. Unless the month is spent, the box's own loop goes on from where it
        stands, by its own rules: every tool that ran, ran here. The provider tells it itself if the key is refused."""
        why = frame.get("why") if frame.get("why") in WHYS else "unknown"
        if usd := _usd(frame):
            self.turn.cost_usd += usd
            self.data.add_spend(usd, model=model)
        self._hang_up(stop=False)
        self._box = True
        if why == "limit":  # the month is spent: what the provider would say to the box itself, and it ends the same way
            raise openrouter.LimitReached("the relay says the key's allowance is used up")
        if why == "bad_turn" and not line.heard:
            _LOGGER.warning("Console: the relay couldn't read a turn this box sent (harness version %s)", V)
            raise _Unreached("the relay couldn't read the turn")
        raise openrouter.ModelError(f"the cloud harness gave up ({why})")

    def _hang_up(self, stop: bool = True) -> None:
        """Close the socket, without anybody waiting for it. `stop`: the turn there is still running, so say so first."""
        line, self._line = self._line, None
        if line is not None:
            self.hass.async_create_background_task(self._close(line, stop), "console: ending a turn in the cloud")

    async def _close(self, line: _Line, stop: bool) -> None:
        try:
            if stop:
                with contextlib.suppress(*_LOST):
                    async with asyncio.timeout(SETTLE_S):
                        await line.send("stop")
                        # What an answer cost comes at its end, and this one was cut off: the relay may say it now.
                        while (frame := await line.frame()) is not None:
                            if frame.get("type") in ("done", "failed"):
                                if usd := _usd(frame):
                                    self.turn.cost_usd += usd
                                    self.data.add_spend(usd, model=self._model)
                                break
        finally:
            line.reader.cancel()
            with contextlib.suppress(*_LOST):
                await line.ws.close()
