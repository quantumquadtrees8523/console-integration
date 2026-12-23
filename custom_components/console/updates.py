"""Update this house: install the latest release of every integration HACS manages that has one waiting
(Console, Sunrise, any other), then restart Home Assistant once so they load. Owner, 2026-11-28: "can we
get to a point where i simply just click update on the cloud or local machine and it updates with
whatever is most up to date on the integrations?"

Two buttons reach this: Update now in Console settings (an administrator at the house), and the relay's
admin page (POST /api/console/relay/update), which the household allows with switch.console_updates (on
unless they turn it off). Each run goes in the log the household reads. HACS downloads the releases;
Home Assistant itself and its built-in integrations are not touched.

The relay may name the version of Sunrise and Console to install (`versions`). Without a GitHub sign-in the
Marketplace never looks for new releases of a repository added by link, so the box can't find them itself.
Only these two can be named, and a named version never replaces a newer one.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from awesomeversion import AwesomeVersion

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import wording

# Who makes the update entities: HACS, and from Home Assistant 2026.11 the Marketplace it became.
STORES = ("hacs", "marketplace")
# What the relay may name a version of: its GitHub repository id, which both stores use as the update entity's
# unique id. An id survives a rename and can't be taken by another repository.
OURS = {"sunrise": ("Sunrise", "1472166609"), "console": ("Console", "1473658769")}
VERSION_RX = re.compile(r"v\d{1,4}\.\d{1,4}\.\d{1,4}")  # a release's tag, never a branch or a commit
INSTALL_WAIT_S = 120.0  # one integration
RESTART_AFTER_S = 3.0  # so the answer gets out before Home Assistant goes down


def hacs_updates(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every update entity HACS (or the Marketplace) made: what's installed, what's latest, whether one is waiting."""
    out = []
    for entry in er.async_get(hass).entities.values():
        if entry.platform not in STORES or entry.domain != "update":
            continue
        st = hass.states.get(entry.entity_id)
        a = st.attributes if st else {}
        out.append({"id": entry.entity_id, "repo": entry.unique_id, "name": a.get("title") or (st.name if st else entry.entity_id),
                    "version": a.get("installed_version"), "latest": a.get("latest_version"),
                    "waiting": bool(st and st.state == "on")})
    return sorted(out, key=lambda r: str(r["name"]).lower())


async def refresh(hass: HomeAssistant) -> None:
    """Ask HACS to look again, so a release published minutes ago is seen."""
    ids = [r["id"] for r in hacs_updates(hass)]
    if ids and hass.services.has_service("homeassistant", "update_entity"):
        try:
            await hass.services.async_call("homeassistant", "update_entity", {"entity_id": ids}, blocking=True)
        except HomeAssistantError:
            pass


def named(versions: Any) -> dict[str, str]:
    """The versions the relay named, checked. ValueError for anything but Sunrise's and Console's release tags."""
    if versions is None:
        return {}
    if not isinstance(versions, dict):
        raise ValueError("versions is an object")
    for key, version in versions.items():
        if key not in OURS or not isinstance(version, str) or not VERSION_RX.fullmatch(version):
            raise ValueError("versions names a release (v1.2.3) of sunrise or console, and nothing else")
    return versions


def _older(a: Any, b: str) -> bool:
    return AwesomeVersion(str(a).removeprefix("v")) < AwesomeVersion(b.removeprefix("v"))


def _plan(rows: list[dict[str, Any]], versions: dict[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What to install, and what can't be. A named version is the one installed, whatever the store has waiting;
    everything else gets the store's latest."""
    by_repo = {OURS[key][1]: version for key, version in versions.items()}
    todo, failed = [], []
    for row in rows:
        version = by_repo.pop(row["repo"], None)
        if version is None:
            if row["waiting"]:
                todo.append({**row, "named": False})
        elif not row["version"] or not VERSION_RX.fullmatch("v" + str(row["version"]).removeprefix("v")):
            failed.append({"name": row["name"], "why": "the installed version isn't a release, so it was left alone"})
        elif _older(row["version"], version):
            todo.append({**row, "latest": version, "named": True})
    names = {repo: name for name, repo in OURS.values()}
    failed += [{"name": names[repo], "why": "it isn't installed from the Marketplace or HACS here"} for repo in by_repo]
    return todo, failed


async def update_all(hass: HomeAssistant, data, by: str, restart: bool = True,
                     versions: dict[str, str] | None = None) -> dict[str, Any]:
    """Install every waiting HACS release, and the versions the relay named, one at a time, reading each version
    back; restart once if any landed."""
    await refresh(hass)
    todo, failed = _plan(hacs_updates(hass), versions or {})
    updated = []
    for row in todo:
        what = {"entity_id": row["id"], **({"version": row["latest"]} if row["named"] else {})}
        try:
            async with asyncio.timeout(INSTALL_WAIT_S):
                await hass.services.async_call("update", "install", what, blocking=True, context=Context())
        except TimeoutError:
            failed.append({"name": row["name"], "why": "HACS didn't finish in time"})
            continue
        except (HomeAssistantError, ValueError) as exc:
            failed.append({"name": row["name"], "why": str(exc)[:200]})
            continue
        now = next((r for r in hacs_updates(hass) if r["id"] == row["id"]), row)
        if now["version"] and str(now["version"]).removeprefix("v") == str(row["latest"]).removeprefix("v"):
            updated.append({"name": row["name"], "from": row["version"], "to": now["version"]})
        else:
            failed.append({"name": row["name"], "why": f"HACS finished, but it reads {now['version']}, not {row['latest']}"})
    restarting = bool(restart and updated)
    data.support.log(wording.updated(by, updated, failed, restarting))
    if restarting:
        hass.loop.call_later(RESTART_AFTER_S, lambda: hass.async_create_task(
            hass.services.async_call("homeassistant", "restart", {}, context=Context())))
    return {"ok": not failed, "updated": updated, "failed": failed,
            "up_to_date": [r["name"] for r in hacs_updates(hass) if not r["waiting"] and r["name"] not in {u["name"] for u in updated + failed}],
            "restarting": restarting}
