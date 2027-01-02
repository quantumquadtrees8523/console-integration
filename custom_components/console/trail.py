"""What the agent is doing, told to the chat card while it does it.

A turn's trail is a list of small events: a step (where the request went and why, a tool being used and
what came back, a hand-up to the stronger model), a piece of the model's thinking, a piece of its reply. When
the reply is going to take a while, it starts with a few words of Console's own ("Let me check.").
They go to the cards showing that chat, and the steps are kept with the reply in that person's chat
history on the box (history.py), so the work is still in the thread when it is opened again. Nothing
here is logged, and none of it is in Console's store or anything the relay reads.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import time
from typing import Any
import uuid

from . import eight
from .stop import Stop

DETAIL_MAX = 600
STEPS_KEPT = 40  # steps kept with one reply
THINKING_KEPT = 2000  # characters of one stretch of thinking kept with a reply


class Trail:
    def __init__(self, send: Callable[[dict[str, Any]], None] | None) -> None:
        self._send = send
        self._n = 0
        self.came: str | None = None  # how it turned out, once that's known
        self.first_at: float | None = None  # when the first words were said, if they were
        self._first: tuple[str, Stop] | None = None  # what to say when it takes a while, until it's said or not needed
        self._timer: asyncio.TimerHandle | None = None
        self._writing = False  # some of the reply is there to read

    @property
    def live(self) -> bool:
        """Whether a chat card is listening (a voice request or another client has no trail)."""
        return self._send is not None

    def _emit(self, event: dict[str, Any]) -> None:
        if self._send is not None:
            try:
                self._send(event)
            except Exception:  # noqa: BLE001 (a card that went away mustn't break the turn)
                self._send = None

    def first(self, words: str, after: float, stop: Stop) -> None:
        """Say `words` if there is nothing to read yet `after` seconds from now, so nobody wonders whether they were
        heard. Once at most, and never after the reply has begun or how it went is known."""
        if self.live:
            self._first = (words, stop)
            self._timer = asyncio.get_running_loop().call_later(max(0, after), self._late)

    def _late(self) -> None:
        self._timer = None
        if self._first is None or self._writing:
            return
        (words, stop), self._first = self._first, None
        if not stop.pressed:
            self.first_at = time.monotonic()
            self._emit({"kind": "first", "text": words})

    def _gone(self) -> None:
        """What was written is no longer the reply. If the first words were due meanwhile, now is the time, unless the
        turn is ending this moment."""
        self._writing = False
        if self._first is not None and self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(0, self._late)

    def settled(self) -> None:
        """The reply is here, or about to be: the first words aren't needed any more."""
        self._first = None
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def step(self, title: str, detail: str = "", ok: bool = True) -> None:
        """Something that happened, already finished."""
        self._n += 1
        self._emit({"kind": "step", "key": self._n, "title": title, "detail": detail[:DETAIL_MAX], "state": "done" if ok else "failed"})

    def begin(self, title: str, detail: str = "") -> int:
        """Something that has started; `end` finishes it."""
        self._n += 1
        self._emit({"kind": "step", "key": self._n, "title": title, "detail": detail[:DETAIL_MAX], "state": "running"})
        return self._n

    def end(self, key: int, result: Any, failed: bool) -> None:
        self._emit({"kind": "step", "key": key, "result": summary(result), "state": "failed" if failed else "done"})

    def thinking(self, piece: str) -> None:
        self._emit({"kind": "thinking", "text": piece})

    def text(self, piece: str) -> None:
        self._writing = self._writing or bool(piece.strip())
        self._emit({"kind": "text", "text": piece})

    def said(self, words: str) -> None:
        """Words the model said before going on to use a tool: they move from the reply into the steps."""
        self._n += 1
        self._emit({"kind": "said", "key": self._n, "text": words[:DETAIL_MAX]})
        self._gone()

    def reset(self) -> None:
        """The reply so far is void (another model is starting the request again)."""
        self._emit({"kind": "reset"})
        self._gone()

    def outcome(self, how: str) -> None:
        """How it turned out, the moment it's known and before there are words for it: "done", "failed" or "asks" (it
        needs something from the person). A call plays a sound for each (www/console-call.js)."""
        self.settled()
        if how != self.came:
            self.came = how
            self._emit({"kind": "outcome", "outcome": how})

    def browser(self, id: str, state: str) -> None:
        """The web browser (browse.py) or the house's phone (phone.py) that's in use for this person, and who has it now.
        Never its address."""
        self._emit({"kind": "browser", "id": id, "state": state})

    def meta(self, **facts: Any) -> None:
        self._emit({"kind": "meta", **facts})


class LabelGate:
    """Lets a streamed reply through while holding back its trailing [[label]], which people never see."""

    def __init__(self) -> None:
        self.text = ""
        self.sent = 0

    def feed(self, piece: str) -> str:
        self.text += piece
        end = len(self.text)
        mark = self.text.rfind("[[", self.sent)
        if mark != -1:
            close = self.text.find("]]", mark)
            if close == -1 or not self.text[close + 2 :].strip():
                end = mark  # an open label, or a closed one with nothing after it: hold it back
        elif self.text.endswith("["):
            end -= 1
        end = max(end, self.sent)
        shown, self.sent = self.text[self.sent : end], end
        return shown


_TITLES = {
    "browse": "Using a website",
    "phone": "Using an app",
    "house_map": "Looked at the house",
    "audit": "Checked the house for problems",
    "changes": "Looked at recent changes",
    "usage": "Looked at how things are used",
    "memory_list": "Looked through its notes",
    "list_skills": "Looked at its guides",
    "network_check": "Checked the network",
    "log_run": "Wrote down what it did",
    "house_rules": "Looked at the house rules",
    "GetDateTime": "Checked the date and time",
    "GetLiveContext": "Read what's on right now",
    "about": "Looked up Console's own facts",
    "settings": "Looked at its own settings",
    "how_to": "Checked how that works",
    "timings": "Looked at how long things take",
    "search": "Searched the web",
    "vault": "Went to the house's keys",
}


def tool_step(name: str, args: Any) -> tuple[str, str]:
    """A tool call as a step: a plain title, and the details for whoever opens it."""
    a = args if isinstance(args, dict) else {}
    if name == "act":
        title = f"Doing {a.get('action', 'something')} on {len(a.get('entity_ids') or [])} thing(s)"
    elif name == "get_skill":
        title = f"Read the guide “{eight.guide_name(str(a.get('name', '')))}”"
    elif name == "describe":
        title = f"Looked at {a.get('name') or a.get('app') or 'the apps here'}"
    elif name in ("memory_read", "memory_write", "memory_delete"):
        verb = {"memory_read": "Read", "memory_write": "Saved", "memory_delete": "Deleted"}[name]
        title = f"{verb} the note {a.get('name', '')}"
    elif name == "music":
        what = a.get("query") or a.get("what") or a.get("room") or ""
        title = f"Music: {a.get('op', '')} {what}".strip()
    elif name == "dashboard":
        title = f"Dashboard: {a.get('op', '')} {a.get('title', '')}".strip()
    elif name == "connect":
        title = f"Looking up how to connect {a.get('what') or 'it'}"
    elif name == "house_rules" and a.get("op") in ("add", "remove"):
        title = "Added a house rule" if a["op"] == "add" else "Took a house rule away"
    elif name == "settings" and a.get("op") == "set":
        title = f"Changing its own setting: {str(a.get('setting', '')).replace('_', ' ')}"
    elif name in ("routine", "registry_edit", "backup", "diagnose_device", "fix_device", "undo", "discovered"):
        title = f"{name.replace('_', ' ').capitalize()}: {a.get('op') or a.get('target') or ''}".strip(": ")
    elif name.startswith("Hass"):
        title = f"Home Assistant action {name[4:]}"
    else:
        title = _TITLES.get(name, f"Used {name.replace('_', ' ')}")
    return title, json.dumps(a, ensure_ascii=False, default=str) if a else ""


def summary(result: Any) -> str:
    """What a tool gave back, short enough to read in the card."""
    if isinstance(result, dict) and isinstance(result.get("results"), list) and result["results"]:
        rows = [f"{r.get('name') or r.get('id')}: {r.get('result')}" for r in result["results"] if isinstance(r, dict)]
        if rows:
            return "; ".join(rows)[:DETAIL_MAX]
    if isinstance(result, dict) and result.get("error"):
        return str(result["error"])[:DETAIL_MAX]
    try:
        text = json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(result)
    return text if len(text) <= DETAIL_MAX else text[: DETAIL_MAX - 1] + "…"


class Kept:
    """A turn's trail boiled down to what is kept with the reply: its steps in order, and the turn's facts."""

    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []
        self.meta: dict[str, Any] = {}
        self.first = ""  # what was said before the answer was there
        self._by_key: dict[Any, dict[str, Any]] = {}
        self._thinking: dict[str, Any] | None = None

    def _add(self, step: dict[str, Any]) -> dict[str, Any]:
        if len(self.steps) < STEPS_KEPT:
            self.steps.append(step)
        return step

    def feed(self, event: dict[str, Any]) -> None:
        kind = event.get("kind")
        if kind == "thinking":
            if self._thinking is None:
                self._thinking = self._add({"kind": "think", "title": "Thinking", "detail": ""})
            self._thinking["detail"] = (self._thinking["detail"] + str(event.get("text") or ""))[:THINKING_KEPT]
            return
        if kind in ("step", "said", "text"):
            self._thinking = None  # the next thinking is a new stretch
        if kind == "step":
            step = self._by_key.get(event.get("key"))
            if step is None:
                step = self._by_key[event.get("key")] = self._add({"title": event.get("title") or "Step", "detail": event.get("detail") or ""})
            if event.get("result"):
                step["result"] = str(event["result"])[:DETAIL_MAX]
            if event.get("state") == "failed":
                step["failed"] = True
        elif kind == "first":
            self.first = str(event.get("text") or "")
        elif kind == "said":
            self._add({"title": "Said", "detail": str(event.get("text") or "")[:DETAIL_MAX]})
        elif kind == "meta":
            self.meta = {k: v for k, v in event.items() if k != "kind"}


class LiveTurn:
    """A turn in flight: what has happened so far and who is watching. A card that opens the chat while
    the turn runs (a reload, a phone waking up, a second screen) is told everything so far, then the rest.
    Held in memory for the length of the turn only."""

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id
        self.id = uuid.uuid4().hex  # to stop this one alone when its chat has several
        self.stop = Stop()
        self.kept = Kept()
        self._events: list[dict[str, Any]] = []
        self._listeners: list[Callable[[dict[str, Any]], None]] = []

    def emit(self, event: dict[str, Any]) -> None:
        self.kept.feed(event)
        last = self._events[-1] if self._events else None
        if last is not None and event.get("kind") in ("text", "thinking") and last["kind"] == event["kind"]:
            last["text"] += event.get("text") or ""  # pieces of one stretch are replayed as one
        else:
            self._events.append(dict(event))
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001 (a card that went away mustn't break the turn)
                self.detach(listener)

    def attach(self, listener: Callable[[dict[str, Any]], None]) -> None:
        for event in self._events:
            listener(dict(event))
        self._listeners.append(listener)

    def detach(self, listener: Callable[[dict[str, Any]], None]) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)
