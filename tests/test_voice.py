"""A voice call: speech in, speech out, and the chat turn between them."""

from __future__ import annotations

import base64

import pytest

from custom_components.console import voice, wording
from custom_components.console.const import DOMAIN, OPENROUTER_URL

from .conftest import link

HEAR, SAY = "/api/console/voice/hear", "/api/console/voice/say"
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 24


@pytest.fixture
async def client(console, hass_client):
    link(console)
    return await hass_client()


async def test_a_recording_becomes_words_and_counts_towards_the_allowance(hass, client, aioclient_mock, caplog):
    aioclient_mock.post(f"{OPENROUTER_URL}/audio/transcriptions", json={"text": " Zebra lamp on. ", "usage": {"cost": 0.002}})
    data = hass.data[DOMAIN]
    before = data.month()["spend_usd"]
    assert (await client.get(HEAR)).status == 200
    answer = await client.post(HEAR, data=WAV)
    assert answer.status == 200 and (await answer.json())["text"] == "Zebra lamp on."
    sent = aioclient_mock.mock_calls[-1]
    assert sent[2]["model"] == voice.HEAR and base64.b64decode(sent[2]["input_audio"]["data"]) == WAV
    assert sent[3]["Authorization"].startswith("Bearer ")
    assert data.month()["spend_usd"] == pytest.approx(before + 0.002)
    assert "Zebra" not in caplog.text


async def test_a_reply_becomes_sound_in_a_voice_that_can_say_it(hass, client, aioclient_mock):
    aioclient_mock.post(f"{OPENROUTER_URL}/audio/speech", content=b"sound")
    data = hass.data[DOMAIN]
    before = data.month()["spend_usd"]
    answer = await client.post(SAY, json={"text": "The café lights are on."})
    assert answer.status == 200 and await answer.read() == b"sound" and answer.content_type == "audio/mpeg"
    assert aioclient_mock.mock_calls[-1][2] | {"input": ""} == {"model": voice.SAY, "input": "", "voice": "af_heart", "response_format": "mp3"}
    assert data.month()["spend_usd"] > before
    for text, its in (("रसोई की बत्ती जल रही है।", "hf_alpha"), ("キッチンの電気をつけました", "jf_alpha"), ("厨房的灯开了", "zf_xiaoxiao")):
        assert (await client.post(SAY, json={"text": text})).status == 200 and aioclient_mock.mock_calls[-1][2]["voice"] == its


@pytest.mark.parametrize(("text", "language"), [("వంటగది లైట్లు ఆన్ చేశాను.", "te"), ("Свет на кухне включён.", "ru"), ("부엌 불을 켰어요.", "ko"), ("የወጥ ቤት መብራት", "")])
async def test_a_language_the_voice_cant_speak_is_left_to_the_phones_own(hass, client, aioclient_mock, text, language):
    answer = await client.post(SAY, json={"text": text})
    assert answer.status == 200 and await answer.json() == {"own_voice": language}
    assert not aioclient_mock.mock_calls and hass.data[DOMAIN].month()["spend_usd"] == 0


@pytest.mark.parametrize(
    ("status", "answer", "words"),
    [(402, 409, wording.CALL_OVER_LIMIT), (401, 409, wording.CALL_NOT_LINKED), (500, 502, wording.CALL_FAILED)],
)
async def test_a_refusal_is_said_plainly(client, aioclient_mock, status, answer, words):
    aioclient_mock.post(f"{OPENROUTER_URL}/audio/speech", status=status, json={"error": {"code": status}})
    refused = await client.post(SAY, json={"text": "Hello"})
    assert refused.status == answer and (await refused.json())["message"] == words


async def test_nothing_is_sent_while_ai_or_cloud_access_is_off(hass, client, aioclient_mock):
    for switch, words in (("ai", wording.AI_OFF), ("cloud", wording.CLOUD_OFF)):
        hass.data[DOMAIN].set_switch(switch, False)
        for asked in (client.get(HEAR), client.post(HEAR, data=WAV), client.post(SAY, json={"text": "Hello"})):
            refused = await asked
            assert refused.status == 409 and (await refused.json())["message"] == words
        hass.data[DOMAIN].set_switch(switch, True)
    assert not aioclient_mock.mock_calls


async def test_only_recordings_and_short_text_from_someone_signed_in(client, hass_client_no_auth, aioclient_mock):
    assert (await client.post(HEAR, data=b"not a recording")).status == 400
    assert (await client.post(HEAR, data=WAV + b"\x00" * voice.MOST_BYTES)).status == 413
    for body in ({}, {"text": " "}, {"text": 5}, {"text": "a" * 1001}, []):
        assert (await client.post(SAY, json=body)).status == 400
    stranger = await hass_client_no_auth()
    assert (await stranger.post(HEAR, data=WAV)).status == 401 and (await stranger.post(SAY, json={"text": "Hi"})).status == 401
    assert not aioclient_mock.mock_calls


async def test_a_spoken_turn_is_told_it_will_be_heard(hass, console, model, hass_ws_client):
    link(console)
    ws = await hass_ws_client(hass)
    for number, spoken in enumerate((True, False), 1):
        model.say("It's warm.")
        await ws.send_json({"id": number, "type": "console/chat", "text": "how does the house feel today?"} | ({"spoken": True} if spoken else {}))
        while (event := await ws.receive_json()).get("event", {}).get("kind") != "done":
            assert event.get("success", True)
        assert (voice.BRIEF in model.calls[-1]["messages"][0]["content"]) is spoken


async def test_a_short_reply_said_before_is_not_made_or_paid_for_again(hass, client, aioclient_mock):
    link(hass.data[DOMAIN])
    aioclient_mock.post("https://openrouter.ai/api/v1/audio/speech", content=b"ID3sound")
    for _ in range(3):
        answer = await client.post(SAY, json={"text": "Kitchen lights off."})
        assert answer.status == 200 and await answer.read() == b"ID3sound"
    assert len(aioclient_mock.mock_calls) == 1
    long = "The kitchen lights are off, and everything else in the house is just as you left it this morning, I think."
    for _ in range(2):
        await client.post(SAY, json={"text": long})
    assert len(aioclient_mock.mock_calls) == 3  # only short ones are kept
    await hass.data[DOMAIN].async_erase()
    assert not hass.data[DOMAIN].sounds
