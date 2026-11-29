"""Support mode's log says what Console's operator did (CON-64), as the relay reports it."""

from __future__ import annotations

from pathlib import Path

from custom_components.console import wipe, wording

from .test_settings import ws



async def test_what_the_operator_did_goes_in_the_log_in_words(hass, console, hass_client):
    client = await hass_client()
    assert (await client.post("/api/console/relay/support", json={"set": True})).status == 200
    lines = [
        {"at": "2026-11-28T21:00:00Z", "kind": "page", "what": "/config/integrations", "times": 1},
        {"at": "2026-11-28T21:01:00Z", "kind": "action", "what": "light.turn_off", "times": 3},
        {"at": "2026-11-28T21:02:00Z", "kind": "change", "what": "config/entity_registry/update", "times": 1},
        {"at": "2026-11-28T21:03:00Z", "kind": "secret", "what": "dropped: not a kind the contract has", "times": 1},
        {"at": "2026-11-28T21:04:00Z", "kind": "change", "what": "more not listed", "times": 40},
    ]
    answer = await client.post("/api/console/relay/support", json={"event": "did", "lines": lines})
    assert answer.status == 200 and (await answer.json())["kept"] == 4
    log = console.data["support"]["log"][-4:]
    assert [line["what"] for line in log] == [
        "Console's operator opened /config/integrations",
        "Console's operator ran light.turn_off (3 times)",
        "Console's operator changed config/entity_registry/update",
        "Console's operator did more that isn't listed (40 times)",
    ]
    assert log[0]["at"] == "2026-11-28T21:00:00+00:00", "when it was first done"

    # A session's last lines can come after support mode was turned off: taken, never refused.
    await client.post("/api/console/relay/support", json={"set": False})
    late = await client.post("/api/console/relay/support", json={"event": "did", "lines": [{"at": "2026-11-28T21:10:00Z", "kind": "page", "what": "/history", "times": 1}]})
    assert late.status == 200 and console.data["support"]["log"][-1]["what"] == "Console's operator opened /history"
    assert (await client.post("/api/console/relay/support", json={"event": "did", "lines": "nonsense"})).status == 200


async def test_settings_say_whose_name_the_operators_changes_carry(hass, console, hass_ws_client):
    status = (await ws(hass, hass_ws_client, {"type": "console/status"}))["result"]
    assert status["support"]["as"] == wording.SUPPORT_AS[False]
    await hass.auth.async_create_user("Console support", group_ids=["system-admin"])
    status = (await ws(hass, hass_ws_client, {"type": "console/status"}))["result"]
    assert status["support"]["as"] == wording.SUPPORT_AS[True]
    page = (Path(wipe.__file__).parent / "www" / "console-panel.js").read_text()
    assert "s.support.as" in page
