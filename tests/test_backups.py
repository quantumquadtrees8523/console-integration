"""Backups and the recovery code."""

from __future__ import annotations

import re

from homeassistant.setup import async_setup_component

from custom_components.console import backups


async def ws(hass, hass_ws_client, command: dict, token=None) -> dict:
    client = await hass_ws_client(hass, token) if token else await hass_ws_client(hass)
    await client.send_json({"id": 1, **command})
    return await client.receive_json()


def test_a_recovery_code_is_long_and_typeable():
    code = backups.new_code()
    assert re.fullmatch(r"([A-HJ-NP-Z2-9]{4}-){6}[A-HJ-NP-Z2-9]{4}", code)
    assert backups.new_code() != code


async def test_the_first_ask_makes_the_code_and_sets_it_as_the_backup_key(hass, console, hass_ws_client):
    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()
    before = (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]
    assert before["available"] is True and before["encrypted"] is False and before["copies_go_to"] == ["backup.local"]

    made = (await ws(hass, hass_ws_client, {"type": "console/backup/recovery_code"}))["result"]
    assert made["created"] is True and len(made["code"]) == 34
    again = (await ws(hass, hass_ws_client, {"type": "console/backup/recovery_code"}))["result"]
    assert again == {"code": made["code"], "created": False}  # the same code every time after
    assert (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]["encrypted"] is True
    info = (await ws(hass, hass_ws_client, {"type": "backup/config/info"}))["result"]
    assert info["config"]["create_backup"]["password"] == made["code"]  # Home Assistant's own setting


async def test_a_key_the_household_already_has_is_their_recovery_code(hass, console, hass_ws_client):
    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()
    await ws(hass, hass_ws_client, {"type": "backup/config/update", "create_backup": {"password": "their-own-key"}})
    got = (await ws(hass, hass_ws_client, {"type": "console/backup/recovery_code"}))["result"]
    assert got == {"code": "their-own-key", "created": False}


async def test_only_an_administrator_sees_the_code_or_starts_a_backup(hass, console, hass_ws_client, hass_read_only_access_token):
    assert await async_setup_component(hass, "backup", {})
    for command in ({"type": "console/backup/recovery_code"}, {"type": "console/backup/now"}):
        answer = await ws(hass, hass_ws_client, command, hass_read_only_access_token)
        assert answer["success"] is False and answer["error"]["code"] == "unauthorized"


async def test_back_up_now_encrypts_with_the_code(hass, console, hass_ws_client, monkeypatch):
    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()
    asked = {}

    class Started:
        backup_job_id = "job1"

    async def create(**kwargs):
        asked.update(kwargs)
        return Started()

    monkeypatch.setattr(backups._manager(hass), "async_create_backup", create)
    done = (await ws(hass, hass_ws_client, {"type": "console/backup/now"}))["result"]
    code = (await backups.recovery_code(hass))["code"]
    assert done["ok"] and done["job"] == "job1" and done["copies_go_to"] == ["backup.local"]
    assert asked["password"] == code and asked["agent_ids"] == ["backup.local"] and asked["include_database"] is True


async def test_the_code_is_never_in_what_the_relay_reads(hass, console, hass_client):
    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()
    code = (await backups.recovery_code(hass))["code"]
    client = await hass_client()
    seen = await (await client.get("/api/console/relay/status")).text()
    assert code not in seen


async def test_the_new_key_is_on_disk_at_once(hass, console, hass_storage):
    """A backup started straight after the code is made must already carry it."""
    assert await async_setup_component(hass, "backup", {})
    await hass.async_block_till_done()
    code = (await backups.recovery_code(hass))["code"]
    assert hass_storage["backup"]["data"]["config"]["create_backup"]["password"] == code


# --- on by default, and only true words (CON-63) ------------------------------------------------------


async def backed(hass):
    assert await async_setup_component(hass, "backup", {})
    assert await async_setup_component(hass, "persistent_notification", {})
    await hass.async_block_till_done()
    return backups._manager(hass)


async def test_a_house_that_hasnt_set_up_backups_gets_a_daily_locked_one(hass, console, hass_ws_client):
    from custom_components.console import wording

    manager = await backed(hass)
    assert manager.config.data.automatic_backups_configured is False and backups._local(manager) == ["backup.local"]
    assert await backups.on_by_default(hass, console) is True
    config = manager.config.data
    assert config.automatic_backups_configured is True and str(config.schedule.recurrence) == "daily"
    assert config.retention.copies == backups.KEEP and config.create_backup.agent_ids == ["backup.local"]
    assert config.create_backup.include_database is True and len(config.create_backup.password) == 34
    shown = (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]
    assert shown["locked"] is True and shown["automatic"] is True and shown["every"] == "daily" and shown["keep"] == backups.KEEP
    assert shown["places"] == ["this box"] and shown["save_code"] is True and shown["words"] == wording.BACKUPS_PAGE
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications

    assert "console_backups" in _async_get_or_create_notifications(hass), "the household is told an administrator should save the code"

    # An administrator sees the code (Show or Download): the "save it now" note goes.
    await ws(hass, hass_ws_client, {"type": "console/backup/recovery_code"})
    assert (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]["save_code"] is False

    # Once only: an administrator who turns them off later is left alone at the next start.
    from homeassistant.components.backup.config import ScheduleRecurrence

    manager.config.update(schedule={"recurrence": ScheduleRecurrence.NEVER})
    assert await backups.on_by_default(hass, console) is False
    assert str(manager.config.data.schedule.recurrence) == "never"
    assert (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]["automatic"] is False


async def test_a_household_that_set_up_its_own_backups_is_left_alone(hass, console, hass_ws_client):
    manager = await backed(hass)
    manager.config.update(automatic_backups_configured=True, create_backup={"password": "their-own-key"})
    assert await backups.on_by_default(hass, console) is False
    assert manager.config.data.create_backup.password == "their-own-key" and str(manager.config.data.schedule.recurrence) == "never"


async def test_without_backups_loaded_it_tries_again_at_the_next_start(hass, console):
    assert await backups.on_by_default(hass, console) is False
    assert not (console.data.get("backups") or {}).get("by_default")


async def test_settings_only_say_locked_when_it_is(hass, console, hass_ws_client):
    from custom_components.console import wording

    manager = await backed(hass)
    fresh = (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]
    assert fresh["locked"] is False and fresh["open_here"] is False  # no code: "aren't encrypted yet"
    manager.config.update(create_backup={"password": "k"})
    assert (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]["locked"] is True
    manager.config.update(agents={"backup.local": {"protected": False}})  # Home Assistant keeps local backups unencrypted
    shown = (await ws(hass, hass_ws_client, {"type": "console/backup/status"}))["result"]
    assert shown["locked"] is False and shown["open_here"] is True
    page = (backups.__file__.rsplit("/", 1)[0] + "/www/console-panel.js")
    text = open(page).read()
    assert "is locked with your recovery code. Console's relay" not in text, "the claim is no longer printed whatever the settings"
    assert 'b.locked ? "locked" : b.open_here ? "open_here" : "not_locked"' in text
    assert "Sunrise's checkpoints" in wording.BACKUPS_PAGE["locked"] and "before then stays as it was" in wording.BACKUPS_PAGE["locked"]
