"""Picking the model and how much it thinks at the top of the chat (owner, 2026-12-24: "a model picker on the chat screen with
the last model i picked being the current default ... also let me add thinking levels as well")."""

from __future__ import annotations

import pytest

from custom_components.console import const, openrouter, preferences as P, wording

from .conftest import link
from .test_chat import chat, titles

THINK = "is anything odd going on in the garden tonight, and should I go and have a look at it"


async def picker(client, n: int, **change) -> dict:
    await client.send_json({"id": n, "type": "console/picker", **change})
    return await client.receive_json()


async def test_the_pick_answers_from_then_on_and_the_reply_says_which(hass, console, model, hass_ws_client):
    link(console)
    client = await hass_ws_client(hass)
    first = (await picker(client, 1))["result"]
    assert (first["model"], first["effort"]) == (const.MODEL_FLASH, "auto") and [m["id"] for m in first["models"]] == list(P.PICKS)
    got = (await picker(client, 2, model=const.MODEL_NEMOTRON, effort="high"))["result"]
    assert (got["model"], got["effort"]) == (const.MODEL_NEMOTRON, "high")
    for _ in range(2):
        model.say("All quiet. [[status]]")
        _, events = await chat(hass, hass_ws_client, THINK, client)
        assert (model.calls[-1]["model"], model.calls[-1]["effort"]) == (const.MODEL_NEMOTRON, "high")
        assert next(e for e in events if e["kind"] == "meta")["model"] == "Nemotron 3.5 Super"
    assert "console_escalate" not in str(model.calls[-1]["tools"])  # nothing is handed up: this is the model they wanted to try
    assert (await picker(client, 900))["result"]["model"] == const.MODEL_NEMOTRON


async def test_the_houses_own_model_on_auto_is_as_if_nothing_was_picked(hass, console, model, hass_ws_client):
    link(console)
    client = await hass_ws_client(hass)
    await picker(client, 1, model=const.MODEL_GPT_OSS, effort="low")
    await picker(client, 2, model=const.MODEL_FLASH, effort="auto")
    assert console.data["picks"] == {}
    model.say("All quiet. [[status]]")
    _, events = await chat(hass, hass_ws_client, THINK, client)
    assert model.calls[-1]["model"] == const.MODEL_FLASH and "model" not in next(e for e in events if e["kind"] == "meta")


@pytest.mark.parametrize("one", const.MUST_THINK)
async def test_a_model_that_must_think_is_never_asked_not_to(hass, console, model, hass_ws_client, one):
    link(console)
    client = await hass_ws_client(hass)
    got = (await picker(client, 1, model=one, effort="none"))["result"]
    assert got["effort"] == "auto" and "none" not in next(m for m in got["models"] if m["id"] == one)["efforts"]
    model.say("Two are on. [[status]]")
    await chat(hass, hass_ws_client, "how many of the upstairs ones are on", client)
    assert model.calls[-1]["effort"] == "low"


async def test_the_house_sends_its_glm_the_least_thinking_there_is(monkeypatch):
    sent = {}

    class Answer:
        status = 200

        async def json(self, content_type=None):
            return {"choices": [{"message": {"content": "ok"}}], "usage": {}}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

    class Session:
        def post(self, url, json, headers):
            sent.update(json)
            return Answer()

    key = {"key": "k", "base_url": "https://example.test"}
    await openrouter.complete(Session(), key, const.GLM_FLASH, [], [], const.EFFORT_FAST)
    assert sent["reasoning"] == {"effort": "low"}
    await openrouter.complete(Session(), key, const.MODEL_FLASH, [], [], const.EFFORT_FAST)
    assert sent["reasoning"] == {"effort": "none"}


async def test_a_pick_that_cant_be_reached_goes_to_the_houses_own_model(hass, console, model, hass_ws_client):
    link(console)
    client = await hass_ws_client(hass)
    await picker(client, 1, model=const.MODEL_GPT_OSS, effort="medium")
    model.fail(openrouter.ModelError("http 500"))
    model.say("All quiet. [[status]]")
    _, events = await chat(hass, hass_ws_client, THINK, client)
    assert [c["model"] for c in model.calls] == [const.MODEL_GPT_OSS, const.MODEL_FLASH]
    assert "Handed to the house's own model" in titles(events)
    assert next(e for e in events if e["kind"] == "meta")["model"] == "DeepSeek V4.1 Flash"


async def test_a_pick_is_one_persons_and_only_for_administrators(hass, console, model, hass_ws_client, hass_read_only_access_token, hass_admin_user):
    link(console)
    member = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await picker(member, 1, model=const.MODEL_GPT_OSS))["error"]["code"] == "unauthorized"
    client = await hass_ws_client(hass)
    assert (await picker(client, 1, model="someone/else", effort="low"))["error"]["message"] == wording.PICK_UNKNOWN
    await picker(client, 2, model=const.MODEL_GPT_OSS, effort="low")
    model.say("All quiet. [[status]]")
    await chat(hass, hass_ws_client, THINK, member)
    assert model.calls[-1]["model"] == const.MODEL_FLASH
    assert list(console.data["picks"]) == [hass_admin_user.id]


def test_every_model_to_pick_has_words_a_name_and_a_most_it_may_cost():
    for one in P.PICKS:
        assert const.MODEL_NAMES[one] in wording.PICK_MODELS and one in const.MAX_PRICE
    assert set(P.EFFORTS) == set(wording.PICK_THINKING)
