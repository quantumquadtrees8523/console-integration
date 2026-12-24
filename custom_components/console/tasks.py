"""What agents are doing in the house right now, outside a chat, each with a Stop (owner, 2026-12-24: "make sure that i can
cancel any agent task with a simple click").

A chat's own requests have their Stop in the chat. This is the rest: suggested routines, the reply-style run, a fix started
from a notification, a request from a speaker, from Assist or an automation, and something being set up. People see their own
and administrators see all, by a fixed name: never what was said. In memory only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import time
from typing import Any
import uuid

from homeassistant.core import callback

from . import wording
from .stop import Stop

FIX = "fix"  # started from a notification's button (nudges.py)


@dataclass(eq=False)
class Task:
    kind: str
    user_id: str | None
    stop: Stop
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.monotonic)


class Tasks:
    def __init__(self, data) -> None:
        self.data = data
        self.running: list[Task] = []
        self._listeners: list[Callable[[], None]] = []

    @callback
    def begin(self, kind: str, user_id: str | None, stop: Stop) -> Task:
        task = Task(kind, user_id, stop)
        self.running.append(task)
        self.changed()
        return task

    @callback
    def end(self, task: Task | None) -> None:
        if task in self.running:
            self.running.remove(task)
            self.changed()

    @callback
    def changed(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    def _setups(self, admin: bool) -> list:
        return [s for s in self.data.installer.setups.values() if s.status == "working"] if admin else []

    def view(self, user_id: str, admin: bool) -> list[dict[str, Any]]:
        now = time.monotonic()
        rows = [
            {"id": t.id, "title": wording.TASKS.get(t.kind, wording.TASK), "ms": round((now - t.started) * 1000), "stopping": t.stop.pressed}
            for t in self.running if admin or t.user_id == user_id
        ]
        return rows + [{"id": s.id, "title": wording.task_setup(s.name), "ms": round((now - s.touched) * 1000), "stopping": False} for s in self._setups(admin)]

    @callback
    def stop(self, user_id: str, admin: bool, task_id: str | None = None, kind: str | None = None) -> bool:
        """End one task by its id, or every one of a kind. False: there was none this person may stop."""
        found = [t for t in self.running if (admin or t.user_id == user_id) and (t.id == task_id if task_id else t.kind == kind)]
        for task in found:
            task.stop.press()
        setups = [s.id for s in self._setups(admin) if s.id == task_id]
        for setup_id in setups:
            self.data.installer.cancel(setup_id)
        if found:
            self.changed()
        return bool(found or setups)
