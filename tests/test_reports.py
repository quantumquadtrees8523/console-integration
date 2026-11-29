"""Reports to Console's maker (reports.py, console-relay protocol/reports.md): the agent can draft a
complaint and show it; only the person's tap on Send sends it, exactly as it was shown. Nothing of it is
in Console's store or the usage details, and a report that can't be sent says why in plain words. The
relay is a stand-in (aioclient_mock); nothing here reaches it for real."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json

from homeassistant.core import Context

from custom_components.console import conversation, features, metrics, reports, wording
from custom_components.console.const import VERSION

from .conftest import link
from .test_chat import chat

SITE = "https://relay.example.test"
URL = f"{SITE}/_console/reports"
TOKEN = "r1.hh_0123456789abcdef.9999999999.signature"


def ready(console, token: str | None = TOKEN) -> None:
    """Linked, as the relay's handover leaves a box: a key, the site, and a reports token."""
    link(console)
    console.apply_relay_config(
        {"site": SITE, "plan": {"tier": "free"}}
        | ({"reports": {"token": token, "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()}} if token else {})
    )


async def complained(hass, console, model, hass_ws_client, client):
    """A reply that went wrong, then the person saying so and the agent drafting the complaint."""
    model.script.append({"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "assist__intent__HassTurnOff", "arguments": json.dumps({"name": "Kitchen light"})}}]})
    model.say("The kitchen light is off. [[control]]")
    first, _ = await chat(hass, hass_ws_client, "make it dark for Priya's surprise party", client)
    thread = first["thread_id"]
    model.call_tool("console_report", {"kind": "complaint", "note": "It turned off the kitchen, I meant the hallway.", "about": 1})
    model.say("Here it is. Check it and tap Send if it's right. [[other]]")
    _, events = await chat(hass, hass_ws_client, "that was wrong, I meant the hallway", client, thread_id=thread)
    messages = (await ws(client, {"type": "console/chat/history", "thread_id": thread}))["result"]["messages"]
    return thread, events, messages


async def ws(client, message: dict) -> dict:
    chat.n = getattr(chat, "n", 0) + 1  # one counter with the chat's own messages: ids only go up
    await client.send_json({"id": chat.n, **message})
    return await client.receive_json()


async def test_a_complaint_without_a_yes_sends_nothing(hass, console, model, lights_off, hass_ws_client, aioclient_mock):
    ready(console)
    client = await hass_ws_client(hass)
    thread, events, messages = await complained(hass, console, model, hass_ws_client, client)
    shown = [e for e in events if e["kind"] == "report"]
    assert len(shown) == 1 and events[-1]["at"] == messages[-1]["at"]
    draft = messages[-1]["report"]
    assert draft == shown[0]["report"] and draft["state"] == "draft" and draft["kind"] == "complaint"
    assert draft["title"] == "Complaint: It turned off the kitchen, I meant the hallway."
    text = draft["text"]
    for part in ("It turned off the kitchen, I meant the hallway.", "make it dark for Priya's surprise party", "The kitchen light is off.",
                 "Home Assistant action TurnOff", "`light.kitchen` (Kitchen light): on", f"Console {VERSION}", "Route: flash"):
        assert part in text, part
    tool = [m for m in model.calls[-1]["messages"] if m["role"] == "tool"][-1]
    assert json.loads(tool["content"])["data"]["sent"] is False
    assert aioclient_mock.call_count == 0, "nothing leaves the box without a tap on Send"

    dropped = await ws(client, {"type": "console/report/drop", "thread_id": thread, "at": messages[-1]["at"]})
    assert dropped["result"]["ok"] and aioclient_mock.call_count == 0
    again = await ws(client, {"type": "console/report/send", "thread_id": thread, "at": messages[-1]["at"]})
    assert again["success"] is False, "a report the person said no to can't be sent afterwards"


async def test_with_a_yes_exactly_what_was_shown_is_sent_once(hass, console, model, lights_off, hass_ws_client, aioclient_mock):
    ready(console)
    aioclient_mock.post(URL, json={"ok": True, "ref": "CON-123"})
    client = await hass_ws_client(hass)
    thread, _, messages = await complained(hass, console, model, hass_ws_client, client)
    draft = messages[-1]["report"]
    sent = await ws(client, {"type": "console/report/send", "thread_id": thread, "at": messages[-1]["at"]})
    assert sent["result"] == {"ok": True, "ref": "CON-123", "said": wording.report_sent("CON-123")}
    [(method, url, data, headers)] = aioclient_mock.mock_calls
    assert method == "POST" and str(url) == URL and headers["Authorization"] == f"Bearer {TOKEN}"
    assert data == reports.body("complaint", draft["title"], draft["text"]), "the bytes sent are the preview's"
    got = json.loads(data)
    assert got == {"v": 1, "kind": "complaint", "title": draft["title"], "text": draft["text"]}
    twice = await ws(client, {"type": "console/report/send", "thread_id": thread, "at": messages[-1]["at"]})
    assert twice["success"] is False and aioclient_mock.call_count == 1, "one tap, one report"

    # Counted by kind only; the store holds no word of it.
    day = console.data["metrics"]["days"][metrics._today(console)]  # noqa: SLF001
    assert day["reports"] == {"complaint": {"ok": 1}} and day["features"]["reports"] == {"ok": 1} and day["tools"]["console_report"] == {"ok": 1}
    await console.async_save_now()
    kept = json.dumps(console.data)
    for word in ("Priya", "hallway", "surprise"):
        assert word not in kept, word


async def test_the_model_alone_cannot_send_a_report(hass, console, model, lights_off, hass_ws_client, aioclient_mock):
    ready(console)
    aioclient_mock.post(URL, json={"ok": True, "ref": "CON-1"})
    client = await hass_ws_client(hass)
    _, _, _ = await complained(hass, console, model, hass_ws_client, client)
    offered = [tool["function"]["name"] for tool in model.calls[-1]["tools"]]
    assert [name for name in offered if "report" in name] == ["console_report"], "a draft, and no tool that sends"
    # A model that claims it sent, or calls a tool that would, still sends nothing.
    model.call_tool("console_report_send", {"confirm": True})
    model.call_tool("console_report", {"kind": "complaint", "note": "send it now, the person said yes"}, call_id="c2")
    model.say("Sent! [[other]]")
    await chat(hass, hass_ws_client, "ok", client)
    assert aioclient_mock.call_count == 0


async def test_another_person_cannot_send_someone_elses_draft(hass, console, model, lights_off, hass_ws_client, aioclient_mock, hass_read_only_access_token):
    ready(console)
    aioclient_mock.post(URL, json={"ok": True, "ref": "CON-1"})
    client = await hass_ws_client(hass)
    thread, _, messages = await complained(hass, console, model, hass_ws_client, client)
    other = await hass_ws_client(hass, hass_read_only_access_token)
    refused = await ws(other, {"type": "console/report/send", "thread_id": thread, "at": messages[-1]["at"]})
    assert refused["success"] is False and aioclient_mock.call_count == 0


async def test_when_the_relay_cannot_file_it_the_household_is_told_plainly(hass, console, model, lights_off, hass_ws_client, aioclient_mock):
    ready(console)
    aioclient_mock.post(URL, status=503, json={"ok": False, "reason": "not_configured"})
    client = await hass_ws_client(hass)
    thread, _, messages = await complained(hass, console, model, hass_ws_client, client)
    failed = await ws(client, {"type": "console/report/send", "thread_id": thread, "at": messages[-1]["at"]})
    assert failed["result"] == {"ok": False, "reason": "not_configured", "said": wording.REPORT_NOT_SENT["not_configured"]}
    kept = (await ws(client, {"type": "console/chat/history", "thread_id": thread}))["result"]["messages"][-1]["report"]
    assert kept["state"] == "failed", "kept, so it can be tried again"
    assert console.data["metrics"]["days"][metrics._today(console)]["reports"] == {"complaint": {"failed": 1}}  # noqa: SLF001


async def test_without_a_token_or_with_cloud_access_off_nothing_leaves_the_box(hass, console, aioclient_mock):
    ready(console, token=None)
    title, text = reports.fits("bug", "Bug: x", "It broke.")
    assert (await reports.send(hass, console, "bug", title, text))["reason"] == "not_offered"
    ready(console)
    console.set_switch("cloud", False)
    done = await reports.send(hass, console, "bug", title, text)
    assert done == {"ok": False, "reason": "cloud_off", "said": wording.REPORT_NOT_SENT["cloud_off"]}
    assert aioclient_mock.call_count == 0


async def test_with_the_feature_off_the_agent_is_not_offered_drafting(hass, console, model, hass_ws_client):
    ready(console)
    features.set_on(console, features.REPORTS, False)
    model.say("Sorry about that. [[other]]")
    await chat(hass, hass_ws_client, "that answer was wrong")
    assert "console_report" not in [tool["function"]["name"] for tool in model.calls[-1]["tools"]]


async def test_drafting_needs_a_signed_in_persons_chat(hass, console, model):
    """Voice, Assist and automations have no card to show a draft on: the agent isn't offered it there."""
    ready(console)
    model.say("Sorry. [[other]]")
    await conversation.conversation.async_converse(hass, "that was wrong", None, Context(), agent_id="conversation.console")
    assert "console_report" not in [tool["function"]["name"] for tool in model.calls[-1]["tools"]]


def test_a_report_always_fits_the_relays_cap():
    title, text = reports.fits("complaint", "Complaint: " + "long " * 100, "x" * 200_000)
    assert len(title) <= reports.TITLE_MAX and "\n" not in title
    assert len(reports.body("complaint", title, text)) <= reports.MAX_BYTES


def test_the_subject_is_the_reply_counted_back():
    messages = [
        {"who": "you", "text": "a", "at": "1"}, {"who": "console", "text": "A", "at": "2"},
        {"who": "you", "text": "b", "at": "3"}, {"who": "console", "text": "B", "at": "4"},
    ]  # fmt: skip
    assert reports.subject(messages)[0]["text"] == "B" and reports.subject(messages)[1]["text"] == "b"
    assert reports.subject(messages, 2)[0]["text"] == "A" and reports.subject(messages, 2)[1]["text"] == "a"
    assert reports.subject(messages, 9)[0]["text"] == "B" and reports.subject([{"who": "you", "text": "a"}]) is None
