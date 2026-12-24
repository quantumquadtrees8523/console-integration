"""Stop: a person ends what Console is doing in one of their chats (CON-80; owner, 2026-12-23: "all chats should be
cancelable").

The model is cut off at once, which also ends what it costs. Something already on its way to a device gets a moment to
finish, so the reply can say what happened, and is never cut in half: when it needs longer, the reply comes without it
and it finishes by itself. Nothing new starts.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

GRACE_S = 1.5  # what's already under way gets this long to finish
BACK_S = 2.5  # and the whole request this long to come back by itself, before it's ended from outside


class Stopped(Exception):  # noqa: N818 (nothing went wrong)
    """The person pressed Stop."""


def _heard(task: asyncio.Task) -> None:
    """Nobody waits for what was left to finish by itself, so its error, if any, ends here."""
    if not task.cancelled():
        task.exception()


class Stop:
    """One request's Stop."""

    def __init__(self) -> None:
        self._pressed = asyncio.Event()
        self.worked = False  # the request ended because of it, not by itself in the same moment

    @property
    def pressed(self) -> bool:
        return self._pressed.is_set()

    def press(self) -> None:
        self._pressed.set()

    async def race(self, work: Coroutine[Any, Any, Any], grace: float = 0, leave: bool = False) -> Any:
        """What the work gives back, or Stopped once Stop is pressed and the grace is over. `leave`: work that isn't
        finished by then goes on by itself, where otherwise it's cancelled."""
        if self.pressed:
            work.close()
            raise Stopped
        task, pressed = asyncio.ensure_future(work), asyncio.ensure_future(self._pressed.wait())
        left = False
        try:
            await asyncio.wait({task, pressed}, return_when=asyncio.FIRST_COMPLETED)
            if not task.done() and grace:
                await asyncio.wait({task}, timeout=grace)
            if task.done():
                return task.result()
            left = leave
            raise Stopped
        finally:
            pressed.cancel()
            if not task.done():
                task.add_done_callback(_heard)
                if not left:
                    task.cancel()
