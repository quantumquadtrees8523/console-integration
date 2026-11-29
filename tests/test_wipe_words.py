"""What the two wipes and Connect again say is what happens (CON-69)."""

from __future__ import annotations

from pathlib import Path

from custom_components.console import wipe, wording

from .test_settings import ws



async def test_erasing_data_says_what_stops_and_what_still_works(hass, console, hass_ws_client, hass_client, aioclient_mock):
    """After "erase my data" the site still reaches the house (the hub's tunnel isn't Console's); the cloud agent,
    usage details and reports stay off until Connect again. The words say exactly that, and nothing about the
    house being disconnected."""
    from custom_components.console import reports

    from .test_reports import ready

    ready(console)
    shown = (await ws(hass, hass_ws_client, {"type": "console/wipe/words"}))["result"]["words"]
    assert shown == wording.WIPE_PAGE
    for words in (wording.WIPE_PAGE["erase"], wording.WIPE_PAGE["erased"], wording.UNLINKED):
        assert "no longer connected" not in words and "isn't connected" not in words
        assert "through Console's site" in words and "Connect again" in words
    assert (await ws(hass, hass_ws_client, {"type": "console/wipe", "level": "data", "confirm": "erase my data"}))["success"]
    client = await hass_client()
    assert (await client.get("/api/console/relay/status")).status == 200, "the house still answers through the site"
    assert (await client.get("/api/console/relay/metrics")).status == 409, "usage details stay off"
    assert console.cloud_state() == "not_linked", "the cloud agent stays off"
    assert (await reports.send(hass, console, "bug", "Bug: x", "y"))["reason"] == "unlinked", "reports stay off"


def test_factory_reset_says_the_box_has_to_be_set_up_again_and_how():
    after = wording.WIPE_PAGE["factory_after"]
    for part in ("can't be reached through Console's site", "hub's sign-in", "new Home Assistant token", "HACS", "Sunrise and Console", "Tell Surya"):
        assert part in after, part
    assert "add-on" not in wording.WIPE_PAGE["factory"] and "HACS" in wording.WIPE_PAGE["factory"]
    assert "set up again" in wording.WIPE_PAGE["factory_done"]
    assert wipe.KEPT_IN_FACTORY_RESET == ("custom_components", "backups"), "the words name what is kept"
    page = (Path(wipe.__file__).parent / "www" / "console-panel.js").read_text()
    assert "this._ww.factory_after" in page and "this._ww.erase" in page and "no longer connected" not in page and "add-on integrations" not in page
