"""Thumbs up and down on Console's replies (CON-35): kept on the reply in the person's thread, counted in
usage details by who answered and the route with no reply text, and a thumbs down opens the complaint
thread (reports.py), where nothing is sent without a tap on Send."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from custom_components.console import conversation, features, metrics, wording

from .test_chat import chat
from .test_reports import ready, ws

VALID = Draft202012Validator(json.loads((Path(__file__).parent / "metrics.schema.json").read_text()))


async def answered(hass, console, model, hass_ws_client, client):
    model.say("Two lights are on: the hall and the zanzibar lamp. [[status]]")
    result, events = await chat(hass, hass_ws_client, "which lights are on upstairs right now", client)
    return result["thread_id"], events[-1]["at"]


def today(console) -> dict:
    return console.data["metrics"]["days"].get(metrics._today(console), {})  # noqa: SLF001


async def test_a_rating_is_kept_on_the_reply_and_counted_without_its_text(hass, console, model, hass_ws_client, hass_client):
    ready(console)
    client = await hass_ws_client(hass)
    thread, at = await answered(hass, console, model, hass_ws_client, client)
    rated = await ws(client, {"type": "console/chat/rate", "thread_id": thread, "at": at, "rating": "up"})
    assert rated["result"] == {"rating": "up"}
    reply = (await ws(client, {"type": "console/chat/history", "thread_id": thread}))["result"]["messages"][-1]
    assert reply["rating"] == "up"
    assert today(console)["rating_agents"] == {"cloud_agent": {"up": 1}} and today(console)["rating_routes"] == {"flash": {"up": 1}}

    sent = await (await (await hass_client()).get("/api/console/relay/metrics")).text()
    made = json.loads(sent)
    VALID.validate(made)
    assert metrics.check(made) is None
    day = made["days"][metrics._today(console)]  # noqa: SLF001
    assert day["rating_agents"] == {"cloud_agent": {"up": 1}} and day["rating_routes"] == {"flash": {"up": 1}}
    assert "zanzibar" not in sent and "upstairs" not in sent, "a rating sends no reply text"


async def test_the_same_tap_again_takes_it_back_and_a_change_moves_the_count(hass, console, model, hass_ws_client):
    ready(console)
    client = await hass_ws_client(hass)
    thread, at = await answered(hass, console, model, hass_ws_client, client)
    await ws(client, {"type": "console/chat/rate", "thread_id": thread, "at": at, "rating": "up"})
    cleared = await ws(client, {"type": "console/chat/rate", "thread_id": thread, "at": at, "rating": None})
    assert cleared["result"] == {"rating": None}
    assert "rating_agents" not in metrics._clean_day(today(console))  # noqa: SLF001
    reply = (await ws(client, {"type": "console/chat/history", "thread_id": thread}))["result"]["messages"][-1]
    assert "rating" not in reply
    features.set_on(console, features.REPORTS, False)  # so a thumbs down only counts here
    await ws(client, {"type": "console/chat/rate", "thread_id": thread, "at": at, "rating": "up"})
    moved = await ws(client, {"type": "console/chat/rate", "thread_id": thread, "at": at, "rating": "down"})
    assert "ask" not in moved["result"], "with complaints switched off, a thumbs down only counts"
    assert metrics._clean_day(today(console))["rating_routes"] == {"flash": {"down": 1}}  # noqa: SLF001


async def test_a_thumbs_down_opens_the_complaint_thread(hass, console, model, lights_off, hass_ws_client, aioclient_mock):
    ready(console)
    client = await hass_ws_client(hass)
    thread, at = await answered(hass, console, model, hass_ws_client, client)
    down = (await ws(client, {"type": "console/chat/rate", "thread_id": thread, "at": at, "rating": "down"}))["result"]
    assert down["rating"] == "down" and down["ask"]["text"] == wording.COMPLAINT_ASK and down["ask"]["asks"] == "complaint"
    refused = await ws(client, {"type": "console/chat/rate", "thread_id": thread, "at": down["ask"]["at"], "rating": "down"})
    assert refused["success"] is False, "Console's own question can't be rated"

    # The answer is a complaint, not a command: the house isn't touched, and the draft is about the rated reply.
    model.call_tool("console_report", {"kind": "complaint", "note": "turn off the kitchen light is what I asked, it said the hall"})
    model.say("Here it is. Tap Send if it's right. [[other]]")
    _, events = await chat(hass, hass_ws_client, "turn off the kitchen light is what I asked, it said the hall", client, thread_id=thread)
    assert not lights_off, "Home Assistant's own agent didn't act on the complaint's words"
    assert conversation.COMPLAINT_TURN in model.calls[1]["messages"][0]["content"]
    draft = [e for e in events if e["kind"] == "report"][0]["report"]
    assert "Two lights are on: the hall and the zanzibar lamp." in draft["text"] and wording.COMPLAINT_ASK not in draft["text"]
    assert "which lights are on upstairs right now" in draft["text"]
    assert aioclient_mock.call_count == 0, "nothing is sent without a tap on Send"
    assert thread not in console.complaints

    # The next message in the chat is an ordinary one again.
    await chat(hass, hass_ws_client, "turn off the kitchen light", client, thread_id=thread)
    assert lights_off


async def test_only_ones_own_replies_can_be_rated(hass, console, model, hass_ws_client, hass_read_only_access_token):
    ready(console)
    client = await hass_ws_client(hass)
    thread, at = await answered(hass, console, model, hass_ws_client, client)
    other = await hass_ws_client(hass, hass_read_only_access_token)
    refused = await ws(other, {"type": "console/chat/rate", "thread_id": thread, "at": at, "rating": "down"})
    assert refused["success"] is False and "rating_agents" not in today(console)
