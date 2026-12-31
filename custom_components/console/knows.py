"""What the house knows about you: everything Console, Sunrise and Home Assistant keep about the
people here, in one place, each thing editable or deletable.

- Sunrise's memory: the notes the agents keep (files under <config>/sunrise/memory).
- Presence: who Home Assistant thinks is home.
- Assist history: the last few voice requests Home Assistant keeps in memory for debugging.
- Learned sentences: the phrasings Console taught the local agent.
- The monthly usage summary: exactly what is sent to Console's relay.
"""

from __future__ import annotations

import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import wording
from .state import ConsoleData

AUTHOR = "user"
REASON = "edited on the Console page"


def sunrise_store(hass: HomeAssistant):
    for entry in hass.config_entries.async_entries("sunrise"):
        runtime = getattr(entry, "runtime_data", None)
        if runtime is not None and getattr(runtime, "store", None) is not None:
            return runtime.store
    return None


def _assist_runs(hass: HomeAssistant) -> int:
    """How many voice requests Home Assistant is holding in memory right now (it keeps the last few per
    assistant for its own debug view, and loses them on restart)."""
    data = hass.data.get("assist_pipeline")
    debug = getattr(data, "pipeline_debug", None)
    if not debug:
        return 0
    return sum(len(runs) for runs in debug.values())


def clear_assist_runs(hass: HomeAssistant) -> int:
    data = hass.data.get("assist_pipeline")
    debug = getattr(data, "pipeline_debug", None)
    if not debug:
        return 0
    cleared = sum(len(runs) for runs in debug.values())
    for runs in debug.values():
        runs.clear()
    return cleared


async def everything(hass: HomeAssistant, data: ConsoleData) -> dict[str, Any]:
    store = sunrise_store(hass)
    memory = await hass.async_add_executor_job(store.memory_list) if store else []
    presence = [
        {
            "entity_id": state.entity_id,
            "name": state.name,
            "state": state.state,
            "since": state.last_changed.isoformat(),
        }
        for state in hass.states.async_all("person")
    ]
    return {
        "sunrise": store is not None,
        "memory": memory,
        "presence": presence,
        "assist_runs": _assist_runs(hass),
        "learned": [
            {k: item.get(k) for k in ("id", "sentence", "names", "action", "learned_at", "uses")}
            for item in data.data["learned"]
        ],
        "usage": data.summary(),
        "topics": data.topics_waiting(),
        "chat_messages": data.history.total(),
    }


async def memory_read(hass: HomeAssistant, name: str) -> str | None:
    store = sunrise_store(hass)
    return await hass.async_add_executor_job(store.memory_read, name) if store else None


async def memory_write(hass: HomeAssistant, name: str, text: str) -> None:
    store = sunrise_store(hass)
    if store is None:
        raise ValueError("Sunrise isn't installed, so there's no memory to change.")
    await hass.async_add_executor_job(lambda: store.memory_write(name, text, author=AUTHOR, reason=REASON))


async def memory_delete(hass: HomeAssistant, name: str) -> None:
    store = sunrise_store(hass)
    if store is None:
        raise ValueError("Sunrise isn't installed, so there's no memory to change.")
    await hass.async_add_executor_job(lambda: store.memory_delete(name, author=AUTHOR, reason=REASON))


def _stage(line: str) -> int:
    """The last stage of the welcome that was finished, from Sunrise's note ("Onboarding: stage 2 of 4 done, ...")."""
    found = re.search(r"stage (\d+) of \d+", line.lower())
    return int(found.group(1)) if found else 0


async def onboarding(hass: HomeAssistant, data: ConsoleData, user: Any = None) -> dict[str, Any]:
    """How far Sunrise's welcome got, read from the first line of its own note (onboarding.md), whether the
    chat card has offered it yet, and who is setting the house up. The welcome is for the people who look after
    the house, one of them at a time: `user` is who is looking, and it's only theirs to start when they're one."""
    store = sunrise_store(hass)
    line = ""
    if store is not None:
        files = await hass.async_add_executor_job(store.memory_list)
        line = next((f.get("first_line") or "" for f in files if f.get("name") == "onboarding.md"), "")
    lowered = line.lower()
    state = "finished" if "finished" in lowered else "started" if lowered.startswith("onboarding") else "new"
    kept = data.data["onboarding"]
    holder = await hass.auth.async_get_user(kept["by"]) if kept.get("by") else None
    if kept.get("by") and (state == "finished" or holder is None):  # it's over, or they've left: nobody holds it
        kept.update(by=None, name="", at=None)
        data.changed()
        holder = None
    admin = user is None or bool(user.is_admin)
    return {
        "available": store is not None and admin,
        "offered": bool(kept.get("offered")),
        "state": state,
        "progress": line,
        "done": state == "finished",
        "stage": _stage(line),
        "by": {"name": kept.get("name") or wording.ONBOARDING["someone"], "you": bool(user and user.id == holder.id)} if holder and admin else None,
    }


async def hold_onboarding(hass: HomeAssistant, data: ConsoleData, user: Any, take_over: bool = False) -> dict[str, Any]:
    """Start the welcome, go on with it, or take it over from the person who began: one person sets the house up
    at a time (BUILD.md, 3). Free, already theirs or taken over: {"ok": True, "say"}, where `say` is what the chat
    sends for them, so the welcome carries on from the stage Sunrise's note has. Someone else's, and not taken over:
    {"ok": False, "by"}. A hold never ends by itself: only the welcome finishing, or a take-over, ends it."""
    seen = await onboarding(hass, data, user)
    if not seen["available"] or seen["done"]:
        return {"ok": False, "by": None, "why": wording.ONBOARDING["admins"]}
    theirs = seen["by"] is not None and not seen["by"]["you"]
    if theirs and not take_over:
        return {"ok": False, "by": seen["by"], "why": wording.onboarding_held(seen["by"]["name"])}
    data.data["onboarding"].update(by=user.id, name=user.name or "", stage=seen["stage"], at=dt_util.utcnow().isoformat(), offered=True)
    data.changed()
    return {"ok": True, "took_over": theirs, "stage": seen["stage"], "say": wording.onboarding_resume(seen["stage"]),
            **({"said": wording.ONBOARDING["took_over"]} if theirs else {})}
