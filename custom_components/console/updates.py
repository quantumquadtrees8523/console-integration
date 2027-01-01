"""Update this house: install the latest release of every integration HACS manages that has one waiting
(Console, Sunrise, any other), then restart Home Assistant once so they load. Owner, 2026-11-28: "can we
get to a point where i simply just click update on the cloud or local machine and it updates with
whatever is most up to date on the integrations?"

An administrator at the house starts this: with Update now in Console settings, or by saying yes to what
Console's operator offered from the relay's admin page (offers.py), which installs only what was offered. Each run goes in the log the household reads. HACS downloads the releases;
Home Assistant itself and its built-in integrations are not touched.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import wording

_LOGGER = logging.getLogger(__name__)

# Who makes the update entities: HACS, and from Home Assistant 2026.11 the Marketplace it became.
STORES = ("hacs", "marketplace")
INSTALL_WAIT_S = 120.0  # one integration
CHECK_WAIT_S = 45.0  # asking GitHub about one integration
RESTART_AFTER_S = 3.0  # so the answer gets out before Home Assistant goes down


def hacs_updates(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every update entity HACS (or the Marketplace) made: what's installed, what's latest, whether one is waiting."""
    out = []
    for entry in er.async_get(hass).entities.values():
        if entry.platform not in STORES or entry.domain != "update":
            continue
        st = hass.states.get(entry.entity_id)
        a = st.attributes if st else {}
        out.append({"id": entry.entity_id, "name": a.get("title") or (st.name if st else entry.entity_id),
                    "version": a.get("installed_version"), "latest": a.get("latest_version"),
                    "waiting": bool(st and st.state == "on")})
    return sorted(out, key=lambda r: str(r["name"]).lower())


def _store(hass: HomeAssistant, platform: str) -> Any:
    """The store itself: the Marketplace keeps it on its config entry, HACS in hass.data."""
    entry = next(iter(hass.config_entries.async_loaded_entries(platform)), None)
    return getattr(entry, "runtime_data", None) or hass.data.get(platform)


async def refresh(hass: HomeAssistant) -> list[str]:
    """Have the store ask GitHub now, so a release published minutes ago is seen. Returns the names of the ones it
    couldn't ask about. By itself the store asks every 48 hours about a repository someone added by its address
    (Console and Sunrise are), and `homeassistant.update_entity` never makes it ask: its entities' `async_update`
    does nothing. This is what "Update information" in the store's own menu does. Ones on the store's own list
    are left to it: it reads that list every 6 hours."""
    names = {r["id"]: str(r["name"]) for r in hacs_updates(hass)}
    unchecked: list[str] = []

    async def ask(store: Any, entry: er.RegistryEntry) -> None:
        try:
            repository = store.repositories.get_by_id(entry.unique_id)
            if repository is None or store.repositories.is_default(entry.unique_id):
                return
            async with asyncio.timeout(CHECK_WAIT_S):
                await repository.update_repository(ignore_issues=True, force=True)
            missed = getattr(repository, "unreachable", False)
        except Exception as error:  # noqa: BLE001 - the store's own code: whatever it raises, the others still update
            _LOGGER.warning("Console: %s couldn't be checked for a newer release (%s)", names[entry.entity_id], type(error).__name__)
            missed = True
        if missed:
            unchecked.append(names[entry.entity_id])

    entries = [e for e in er.async_get(hass).entities.values() if e.entity_id in names]
    await asyncio.gather(*(ask(store, e) for e in entries if (store := _store(hass, e.platform)) is not None))
    if names and hass.services.has_service("homeassistant", "update_entity"):  # has each one write down what it now knows
        try:
            await hass.services.async_call("homeassistant", "update_entity", {"entity_id": list(names)}, blocking=True)
        except HomeAssistantError:
            pass
    return sorted(unchecked, key=str.lower)


async def update_all(hass: HomeAssistant, data, by: str, restart: bool = True, only: dict[str, Any] | None = None) -> dict[str, Any]:
    """Install every waiting HACS release, one at a time, reading each version back; restart once if any landed.
    `only`, entity id to version, holds it to what someone said yes to: a newer release since then waits."""
    unchecked = await refresh(hass)
    waiting = [r for r in hacs_updates(hass) if r["waiting"] and (only is None or only.get(r["id"]) == r["latest"])]
    updated, failed = [], []
    for row in waiting:
        try:
            async with asyncio.timeout(INSTALL_WAIT_S):
                await hass.services.async_call("update", "install", {"entity_id": row["id"]}, blocking=True, context=Context())
        except TimeoutError:
            failed.append({"name": row["name"], "why": "HACS didn't finish in time"})
            continue
        except (HomeAssistantError, ValueError) as exc:
            failed.append({"name": row["name"], "why": str(exc)[:200]})
            continue
        now = next((r for r in hacs_updates(hass) if r["id"] == row["id"]), row)
        if now["version"] and str(now["version"]) == str(row["latest"]):
            updated.append({"name": row["name"], "from": row["version"], "to": now["version"]})
        else:
            failed.append({"name": row["name"], "why": f"HACS finished, but it reads {now['version']}, not {row['latest']}"})
    restarting = bool(restart and updated)
    data.support.log(wording.updated(by, updated, failed, restarting, unchecked))
    if restarting:
        hass.loop.call_later(RESTART_AFTER_S, lambda: hass.async_create_task(
            hass.services.async_call("homeassistant", "restart", {}, context=Context())))
    # adapters.py: an update can change what an adapter was written for. After a restart they are proved at start.
    if not restarting and (adapters := getattr(data, "adapters", None)) is not None:
        adapters.prove_soon()
    return {"ok": not failed, "updated": updated, "failed": failed,
            "up_to_date": [r["name"] for r in hacs_updates(hass)
                           if not r["waiting"] and r["name"] not in {u["name"] for u in updated} | set(unchecked)],
            "unchecked": unchecked,
            "restarting": restarting}
