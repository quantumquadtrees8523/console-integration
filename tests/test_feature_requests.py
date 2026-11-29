"""Feature requests through the agent (CON-37): the agent writes the request up in a sentence or two, the
person sees exactly that, and it goes only when they tap Send. Their words and nothing about the house,
unless they ask for it. Same path as a complaint (reports.py)."""

from __future__ import annotations

import json

from custom_components.console import reports
from custom_components.console.const import VERSION

from .test_chat import chat
from .test_reports import TOKEN, URL, ready, ws

ASKED = "I wish it could tell me when the washing machine is done, like a ping on my phone."
DRAFTED = "Tell me on my phone when the washing machine has finished."


async def requested(hass, model, hass_ws_client, client, **extra):
    model.call_tool("console_report", {"kind": "feature", "note": DRAFTED} | extra)
    model.say("I've written it up. Tap Send if that's it. [[other]]")
    result, events = await chat(hass, hass_ws_client, ASKED, client)
    message = (await ws(client, {"type": "console/chat/history", "thread_id": result["thread_id"]}))["result"]["messages"][-1]
    return result["thread_id"], events, message


async def test_a_request_without_a_yes_sends_nothing(hass, console, model, hass_ws_client, aioclient_mock):
    ready(console)
    client = await hass_ws_client(hass)
    _, events, message = await requested(hass, model, hass_ws_client, client)
    draft = message["report"]
    assert [e["report"] for e in events if e["kind"] == "report"] == [draft]
    assert draft["kind"] == "feature" and draft["state"] == "draft"
    assert draft["title"] == f"Feature request: {DRAFTED}"
    assert draft["text"] == f"**The request, in their words**\n\n> {DRAFTED}", "the person's words, and no house snapshot"
    assert "console_report" in [t["function"]["name"] for t in model.calls[0]["tools"]]
    assert aioclient_mock.call_count == 0


async def test_a_request_with_a_yes_files_the_agreed_text(hass, console, model, hass_ws_client, aioclient_mock):
    ready(console)
    aioclient_mock.post(URL, json={"ok": True, "ref": "CON-77"})
    client = await hass_ws_client(hass)
    thread, _, message = await requested(hass, model, hass_ws_client, client)
    draft = message["report"]
    sent = await ws(client, {"type": "console/report/send", "thread_id": thread, "at": message["at"]})
    assert sent["result"]["ok"] is True and sent["result"]["ref"] == "CON-77"
    [(_, url, data, headers)] = aioclient_mock.mock_calls
    assert str(url) == URL and headers["Authorization"] == f"Bearer {TOKEN}"
    assert data == reports.body("feature", draft["title"], draft["text"])
    assert json.loads(data)["text"] == draft["text"] and json.loads(data)["kind"] == "feature"
    day = console.data["metrics"]["days"][max(console.data["metrics"]["days"])]
    assert day["reports"] == {"feature": {"ok": 1}} and day["features"]["reports"] == {"ok": 1}
    await console.async_save_now()
    assert "washing machine" not in json.dumps(console.data)


async def test_the_house_goes_with_it_only_when_they_ask(hass, console, model, lights_off, hass_ws_client):
    ready(console)
    client = await hass_ws_client(hass)
    model.call_tool("assist__intent__HassTurnOff", {"name": "Kitchen light"})
    model.say("The kitchen light is off. [[control]]")
    first, _ = await chat(hass, hass_ws_client, "could you make the kitchen dark for the movie", client)
    model.call_tool("console_report", {"kind": "feature", "note": DRAFTED, "add_house": True})
    model.say("Written up, with your house added. [[other]]")
    _, events = await chat(hass, hass_ws_client, "send that idea about the washing machine, and add what my house looks like", client, thread_id=first["thread_id"])
    text = [e for e in events if e["kind"] == "report"][0]["report"]["text"]
    assert "**The house now, which they chose to add**" in text and f"Console {VERSION}" in text
    assert "`light.kitchen` (Kitchen light): on" in text
