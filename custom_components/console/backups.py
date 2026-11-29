"""Backups and the recovery code.

Console doesn't store backups anywhere of its own. It uses Home Assistant's backups, which can be
copied off the box (Home Assistant Cloud, a network drive, and so on, under Settings → System →
Backups), and makes sure every one of them is encrypted with a key only the household holds: the
recovery code. The code is made on this box. Console's relay never keeps it: it isn't in any request
the box sends, and the relay stores nothing it carries. A backup can be restored on a new Home
Assistant with the file and the recovery code alone.

Backups are on by default (CON-63): once per house, where Home Assistant's backups can run by themselves (it has a
location on this box: backup.local in a Container install, hassio.local on Home Assistant OS) and the household
hasn't set them up itself, Console turns on a daily backup that keeps the newest few, locked with the recovery code
(made then, if there's none), and tells the household that an administrator should save the code. Whatever an
administrator chooses afterwards stands. What Console settings says is worked out from the settings as they are:
"locked" only when there is a code and Home Assistant isn't set to keep backups on this box unencrypted. A backup made
before the code existed stays as it was, Sunrise's checkpoints included (they are Home Assistant backups too).
"""

from __future__ import annotations

from datetime import datetime
import secrets
from typing import Any

from homeassistant.core import HomeAssistant

from . import wording

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I: it gets typed from paper
LOCAL = "backup.local"
KEEP = 3  # automatic backups kept, when Console turns them on
NOTIFICATION = "console_backups"


class Unavailable(ValueError):
    """Home Assistant's backups aren't loaded."""


def new_code() -> str:
    """A recovery code: seven groups of four, about 140 bits."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(7))


def _manager(hass: HomeAssistant):
    from homeassistant.components.backup.const import DATA_MANAGER  # noqa: PLC0415

    manager = hass.data.get(DATA_MANAGER)
    if manager is None:
        raise Unavailable("Home Assistant's backups aren't set up on this box.")
    return manager


def _local(manager) -> list[str]:
    """Home Assistant's backup locations on this box (backup.local, or hassio.local on Home Assistant OS)."""
    return list(getattr(manager, "local_backup_agents", {}) or {})


def _place(agent_id: str, local: list[str]) -> str:
    if agent_id in local or agent_id in (LOCAL, "hassio.local"):
        return wording.BACKUPS_PAGE["this_box"]
    return wording.BACKUP_PLACES.get(agent_id, agent_id)


def status(hass: HomeAssistant, data=None) -> dict[str, Any]:
    try:
        manager = _manager(hass)
    except Unavailable:
        return {"available": False, "words": wording.BACKUPS_PAGE}
    config = manager.config.data
    last = config.last_completed_automatic_backup
    local = _local(manager)
    where = list(config.create_backup.agent_ids) or local[:1] or [LOCAL]
    encrypted = bool(config.create_backup.password)
    # Home Assistant can be set to keep the backups on this box unencrypted even with a key (Locations → This system).
    open_here = any(not getattr(config.agents.get(agent_id), "protected", True) for agent_id in where if agent_id in local or agent_id == LOCAL)
    schedule = getattr(config.schedule, "recurrence", None)
    by_default = ((data.data.get("backups") or {}) if data is not None else {})
    return {
        "available": True,
        "encrypted": encrypted,
        "locked": encrypted and not open_here,  # what settings may call "locked with your recovery code"
        "open_here": encrypted and open_here,
        "automatic": bool(config.automatic_backups_configured) and str(getattr(schedule, "value", schedule)) != "never",
        "every": str(getattr(schedule, "value", schedule) or "never"),
        "keep": getattr(config.retention, "copies", None),
        "copies_go_to": where,
        "places": [_place(agent_id, local) for agent_id in where],
        "last_automatic": last.isoformat() if last else None,
        "save_code": bool(by_default.get("made_code")) and not by_default.get("code_seen"),  # Console made a code nobody has seen
        "words": wording.BACKUPS_PAGE,
    }


async def on_by_default(hass: HomeAssistant, data) -> bool:
    """Turn automatic backups on for a house that hasn't set them up (CON-63), once. Returns whether it did."""
    kept = data.data.setdefault("backups", {})
    if kept.get("by_default"):
        return False
    try:
        manager = _manager(hass)
    except Unavailable:
        return False  # Home Assistant's backups aren't loaded: try again at the next start
    local = _local(manager)
    if not local:
        return False
    config = manager.config.data
    kept["by_default"] = True
    if config.automatic_backups_configured:  # the household chose for itself
        data.changed()
        return False
    made = not config.create_backup.password
    code = config.create_backup.password or new_code()
    from homeassistant.components.backup.config import ScheduleRecurrence  # noqa: PLC0415

    manager.config.update(
        create_backup={"agent_ids": list(config.create_backup.agent_ids) or local[:1], "include_database": True, "password": code},
        retention={"copies": KEEP, "days": None},
        schedule={"recurrence": ScheduleRecurrence.DAILY, "time": None, "days": []},
        automatic_backups_configured=True,
    )
    await _write_now(manager)
    kept["made_code"] = made
    data.changed()
    await hass.services.async_call(
        "persistent_notification", "create",
        {"notification_id": NOTIFICATION, "title": wording.BACKUPS_ON_TITLE, "message": wording.backups_on(KEEP)}, blocking=False,
    )  # fmt: skip
    return True


def code_seen(data) -> None:
    """An administrator was shown, or downloaded, the recovery code."""
    kept = data.data.setdefault("backups", {})
    if kept.get("made_code") and not kept.get("code_seen"):
        kept["code_seen"] = True
        data.changed()


async def recovery_code(hass: HomeAssistant) -> dict[str, Any]:
    """The household's recovery code. If Home Assistant's backups already have an encryption key, that
    is the code; otherwise one is made here and set as the key for every backup from now on."""
    manager = _manager(hass)
    existing = manager.config.data.create_backup.password
    if existing:
        return {"code": existing, "created": False}
    code = new_code()
    manager.config.update(create_backup={"password": code})
    await _write_now(manager)
    return {"code": code, "created": True}


async def _write_now(manager) -> None:
    """Home Assistant saves its backup settings a little after they change. A backup started in that
    gap wouldn't carry the new key, so the settings are written to disk at once."""
    try:
        store = manager.store
        await store._store.async_save(store._data_to_save())  # noqa: SLF001 (no public way to flush it)
    except Exception:  # noqa: BLE001 (it is saved a moment later either way)
        pass


async def backup_now(hass: HomeAssistant) -> dict[str, Any]:
    """An encrypted backup now, to the places the household chose (this box only, if they chose none)."""
    manager = _manager(hass)
    code = (await recovery_code(hass))["code"]
    where = list(manager.config.data.create_backup.agent_ids) or [LOCAL]
    name = f"Console backup {datetime.now().strftime('%Y-%m-%d %H:%M')}"
    started = await manager.async_create_backup(
        agent_ids=where,
        include_addons=None,
        include_all_addons=False,
        include_database=True,
        include_folders=None,
        include_homeassistant=True,
        name=name,
        password=code,
    )
    return {"ok": True, "name": name, "job": started.backup_job_id, "copies_go_to": where}
