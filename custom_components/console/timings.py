"""How long Console takes, step by step, for every agent interaction: a chat or Assist turn, each model call and
tool in it, hearing and speaking on a voice call, and what other agents (Claude) do with the house's tools.

Numbers and names of tools, models and providers only: never what was said, a device, a room or an argument
(`test_nothing_said_is_in_the_timings` holds that line). A file of its own on the box
(.storage/console_timings), the newest KEEP rows, erased with Console's data. Nothing sends it anywhere: agents
read it with the `console__timings` tool (llm.py).
"""

from __future__ import annotations

from collections import defaultdict
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from math import ceil
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

KEEP = 1000
# The silence before it knew they had finished, the recording's way to the box and back, and from their last word: to the
# sound that says how it went, and to Console's first words, when the answer took a while.
CALL_MORE = ("quiet_ms", "way_ms", "sound_ms", "first_words_ms")
CALL_STEPS = ("hear_ms", "reply_ms", "say_ms", "total_ms")  # what the card measures on a voice call (www/console-call.js)


def since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


class Clock:
    """One turn, while it runs."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.row: dict[str, Any] = {"kind": "turn", "models": [], "tools": []}

    def note(self, **facts: Any) -> None:
        self.row.update({k: v for k, v in facts.items() if v is not None})

    def model(self, **facts: Any) -> None:
        self.row["models"].append({k: v for k, v in facts.items() if v is not None})

    def tool(self, names: list[str], ms: int, failed: bool) -> None:
        """Tools asked for together run together, so they share one time."""
        self.row["tools"].append({"names": names, "ms": ms} | ({"failed": True} if failed else {}))


CLOCK: ContextVar[Clock | None] = ContextVar("console_clock", default=None)


def _spread(values: list[float]) -> dict[str, Any]:
    ordered = sorted(values)
    return {"n": len(ordered), "median_ms": ordered[(len(ordered) - 1) // 2], "p90_ms": ordered[ceil(len(ordered) * 0.9) - 1], "worst_ms": ordered[-1]}


def _by(pairs) -> dict[str, Any]:
    found: dict[str, list[float]] = defaultdict(list)
    for name, ms in pairs:
        if ms is not None:
            found[str(name)].append(ms)
    return {name: _spread(values) for name, values in sorted(found.items())}


class Timings:
    def __init__(self, hass: HomeAssistant, now=None) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, "console_timings", private=True)
        self.rows: list[dict[str, Any]] = []
        self._now = now or (lambda: datetime.now(UTC))

    async def async_load(self) -> None:
        self.rows = (await self._store.async_load() or {}).get("rows", [])

    async def async_erase(self) -> None:
        self.rows = []
        await self._store.async_remove()

    @callback
    def add(self, kind: str, **facts: Any) -> None:
        self.rows.append({"at": self._now().isoformat(timespec="seconds"), "kind": kind} | {k: v for k, v in facts.items() if v is not None})
        del self.rows[:-KEEP]
        self._store.async_delay_save(lambda: {"rows": self.rows}, 10)

    @callback
    def finish(self, clock: Clock, path: str | None) -> None:
        facts = {k: v for k, v in clock.row.items() if k != "kind"}
        self.add("turn", path=path, **facts, ms=since(clock.started))

    def report(self, days: int = 7, recent: int = 10) -> dict[str, Any]:
        """The typical, slow and worst times of each kind of thing, and the newest turns step by step."""
        start = (self._now() - timedelta(days=max(1, days))).isoformat(timespec="seconds")
        rows = [r for r in self.rows if r["at"] >= start]
        turns = [r for r in rows if r["kind"] == "turn"]
        calls = [m for r in turns for m in r.get("models", [])]
        asked = sum(m.get("prompt_tokens") or 0 for m in calls)
        return {
            "days": days,
            "turns_by_route": _by((r.get("route", "unknown"), r["ms"]) for r in turns),
            "turns_by_path": _by((r.get("path") or "unknown", r["ms"]) for r in turns),
            "model_calls": _by((m["model"], m["ms"]) for m in calls),
            "model_first_word": _by((m["model"], m.get("first_ms")) for m in calls),
            "providers": _by((m.get("provider", "unknown"), m["ms"]) for m in calls),
            "model_calls_per_turn": round(len(calls) / with_model, 2) if (with_model := sum(1 for r in turns if r.get("models"))) else 0,
            "prompt_tokens_per_call": round(asked / len(calls)) if calls else 0,
            "prompt_cached_share": round(sum(m.get("cached_tokens") or 0 for m in calls) / asked, 2) if asked else 0,
            "tools": _by(("+".join(t["names"]), t["ms"]) for r in turns for t in r.get("tools", [])),
            "voice": _by((f"{r['kind']}: {step}", r.get(step)) for r in rows for step in ("ms", *CALL_STEPS, *CALL_MORE) if r["kind"] in ("whose", "hear", "say", "call")),
            "other_agents": _by((t["name"], t.get("ms")) for r in rows if r["kind"] == "other_agent" for t in r.get("tools", [])),
            "recent": rows[-max(0, min(recent, 100)):] if recent > 0 else [],
        }
