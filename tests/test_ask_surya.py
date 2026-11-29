""""Need more?" reaches Surya in one tap (CON-57): the allowance banner's link and the Plan tab's button open a
request for more credits, shown exactly as it would go (what they'd like and the plan, nothing about the house or
its people) and sent only on a tap on Send, through the report path (reports.py) as a feature request."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.console import metrics, reports, wording

from .test_reports import TOKEN, URL, ready, ws

WWW = Path(reports.__file__).parent / "www"


async def test_asking_for_more_credits_is_shown_first_and_sent_only_on_a_tap(hass, console, hass_ws_client, aioclient_mock, hass_read_only_access_token):
    ready(console)
    console.apply_relay_config({"plan": {"tier": "free", "tier_name": "Free", "cap_usd": 1.0, "next": {"name": "Standard", "price": "$6.50 a month"}}})
    console.add_spend(0.82)
    aioclient_mock.post(URL, json={"ok": True, "ref": "CON-99"})
    client = await hass_ws_client(hass)
    shown = (await ws(client, {"type": "console/report/plan"}))["result"]
    assert shown["title"] == f"{wording.REPORT['plan_title']}: {wording.REPORT['plan_default']}"
    for part in (f"> {wording.REPORT['plan_default']}", "Free: 100 credits a month, 82 used this month (82%), starting again on", "The next plan is Standard, $6.50 a month."):
        assert part in shown["text"], part
    assert aioclient_mock.call_count == 0, "nothing goes before the tap"

    other = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await ws(other, {"type": "console/report/send", "draft_id": shown["id"]}))["success"] is False, "only the person who asked"
    sent = (await ws(client, {"type": "console/report/send", "draft_id": shown["id"]}))["result"]
    assert sent == {"ok": True, "ref": "CON-99", "said": wording.report_sent("CON-99")}
    [(_, url, data, headers)] = aioclient_mock.mock_calls
    assert str(url) == URL and headers["Authorization"] == f"Bearer {TOKEN}"
    assert data == reports.body("feature", shown["title"], shown["text"]), "the bytes sent are the preview's"
    assert json.loads(data)["kind"] == "feature"  # a kind the relay already files (protocol/reports.md)
    day = console.data["metrics"]["days"][metrics._today(console)]  # noqa: SLF001
    assert day["reports"] == {"feature": {"ok": 1}}


async def test_their_own_words_replace_the_pre_written_ask(hass, console, hass_ws_client):
    ready(console)
    client = await hass_ws_client(hass)
    shown = (await ws(client, {"type": "console/report/plan", "note": "We use it a lot for the kids' music."}))["result"]
    assert shown["title"] == f"{wording.REPORT['plan_title']}: We use it a lot for the kids' music."
    assert "> We use it a lot for the kids' music." in shown["text"] and wording.REPORT["plan_default"] not in shown["text"]


def test_need_more_is_a_tap_away_wherever_it_is_said():
    banner = wording.near_limit(82, {"next": {"name": "Standard", "price": "$6.50 a month"}, "contact": "Surya"})
    assert "contact" not in banner.lower()
    card = (WWW / "console-chat-card.js").read_text()
    assert 'r.askSurya(this._hass)' in card and "plan_link" in card
    assert "export function askSurya" in (WWW / "console-report.js").read_text() and '"console/report/plan"' in (WWW / "console-report.js").read_text()
    panel = (WWW / "console-panel.js").read_text()
    assert "askSuryaButton(" in panel and "contact ${esc(plan.contact)}" not in panel
    assert wording.REPORT_CARD["plan_link"] and wording.REPORT_CARD["plan"]
