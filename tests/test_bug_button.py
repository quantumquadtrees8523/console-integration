"""The bug button on each of Console's pages (CON-38): a short optional note, the page, the versions and
Console's own recent errors without message text, shown exactly as it would go, and sent only on a tap
(reports.py). The relay is a stand-in."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re

from custom_components.console import metrics, reports, wording
from custom_components.console.const import VERSION

from .test_reports import TOKEN, URL, ready, ws

WWW = Path(reports.__file__).parent / "www"


def test_every_console_page_has_the_bug_button():
    pages = {
        "console-chat-card.js": ['"chat_card"'],
        "console-panel.js": ["`settings_${"],
        "console-music-panel.js": ['"music_panel"'],
    }
    for name, ids in pages.items():
        script = (WWW / name).read_text()
        assert "console-report.js" in script and "bugButton(" in script, name
        for page in ids:
            assert page in script, (name, page)
    tabs = re.search(r"const TABS = (\[.*?\]);", (WWW / "console-panel.js").read_text()).group(1)
    for key in re.findall(r'\["(\w+)", "', tabs):
        assert f"settings_{'general' if key == 'settings' else key}" in metrics.PLAIN["screens"], key
    assert "console/report/bug" in (WWW / "console-report.js").read_text()


async def test_the_shared_module_is_served(hass, console, hass_client):
    script = await (await (await hass_client()).get("/console_static/console-report.js")).text()
    assert "export function bugButton" in script


async def test_a_bug_report_is_shown_first_and_carries_no_message_text(hass, console, hass_ws_client, aioclient_mock):
    ready(console)
    log = logging.getLogger("custom_components.console.conversation")
    log.warning("Console: a chat turn failed (%s)", "the surprise party for Priya")
    try:
        raise TimeoutError("zanzibar")
    except TimeoutError:
        log.exception("Console: the local agent failed")
    logging.getLogger("homeassistant.core").warning("not Console's: %s", "quokka")
    client = await hass_ws_client(hass)
    shown = (await ws(client, {"type": "console/report/bug", "page": "settings_plan", "note": "The pie chart is empty."}))["result"]
    assert shown["title"] == "Bug: The pie chart is empty."
    text = shown["text"]
    for part in ("> The pie chart is empty.", "the Plan tab (`settings_plan`)", f"Console {VERSION}",
                 "`console.conversation`: Console: a chat turn failed (%s)", "`console.conversation`: Console: the local agent failed (TimeoutError)"):
        assert part in text, part
    for secret in ("Priya", "surprise", "zanzibar", "quokka"):
        assert secret not in text, secret
    assert aioclient_mock.call_count == 0, "shown, not sent"


async def test_with_a_tap_on_send_exactly_the_preview_goes_once(hass, console, hass_ws_client, aioclient_mock, hass_read_only_access_token):
    ready(console)
    aioclient_mock.post(URL, json={"ok": True, "ref": "CON-9"})
    client = await hass_ws_client(hass)
    shown = (await ws(client, {"type": "console/report/bug", "page": "chat_card"}))["result"]
    assert shown["title"] == "Bug: the chat card" and wording.REPORT["no_note"] in shown["text"]
    other = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await ws(other, {"type": "console/report/send", "draft_id": shown["id"]}))["success"] is False
    sent = (await ws(client, {"type": "console/report/send", "draft_id": shown["id"]}))["result"]
    assert sent == {"ok": True, "ref": "CON-9", "said": wording.report_sent("CON-9")}
    [(_, url, data, headers)] = aioclient_mock.mock_calls
    assert str(url) == URL and headers["Authorization"] == f"Bearer {TOKEN}"
    assert data == reports.body("bug", shown["title"], shown["text"]) and json.loads(data)["kind"] == "bug"
    assert (await ws(client, {"type": "console/report/send", "draft_id": shown["id"]}))["success"] is False, "one tap, one report"
    day = console.data["metrics"]["days"][metrics._today(console)]  # noqa: SLF001
    assert day["reports"] == {"bug": {"ok": 1}} and "features" not in day, "a bug report isn't a use of AI"


async def test_a_bug_that_cannot_go_says_why_and_can_be_tried_again(hass, console, hass_ws_client, aioclient_mock):
    ready(console)
    aioclient_mock.post(URL, status=429, json={"ok": False, "reason": "too_many"})
    client = await hass_ws_client(hass)
    shown = (await ws(client, {"type": "console/report/bug", "page": "music_panel", "note": "It won't load."}))["result"]
    failed = (await ws(client, {"type": "console/report/send", "draft_id": shown["id"]}))["result"]
    assert failed == {"ok": False, "reason": "too_many", "said": wording.REPORT_NOT_SENT["too_many"]}
    assert shown["id"] in console.bug_drafts, "kept for another try"


async def test_only_consoles_own_pages_can_be_named(hass, console, hass_ws_client):
    client = await hass_ws_client(hass)
    refused = await ws(client, {"type": "console/report/bug", "page": "the bedroom dashboard"})
    assert refused["success"] is False and not console.bug_drafts
