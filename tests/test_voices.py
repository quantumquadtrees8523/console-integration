"""Whose voice it is (voices.py, voiceprint.py), with the real network and two real people.

voices.npz is a few seconds each of speakers 5731 and 5678 from VOiCES (Lab41 and SRI, CC BY 4.0, iqtlabs.github.io/voices),
people reading books aloud, recorded across a room; cut and stored as numbers here. The two are about as different as two
people usually are. How often it's wrong over many people is in voices.py: that takes more recordings than belong here.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from homeassistant.helpers.storage import STORAGE_DIR

from custom_components.console import voiceprint, voices, wording
from custom_components.console.const import DOMAIN, OPENROUTER_URL

from .conftest import link

HEAR, WHOSE, MINE = (f"/api/console/voice/{name}" for name in ("hear", "whose", "mine"))
SOUNDS = {name: sound.astype(np.float32) / 32768 for name, sound in np.load(Path(__file__).with_name("voices.npz")).items()}


def said(*names: str) -> bytes:
    gap = np.zeros(voiceprint.RATE * 3 // 10, np.float32)
    return voiceprint.wav(np.concatenate([part for name in names for part in (SOUNDS[name], gap)]))


@pytest.fixture
async def client(console, hass_client, aioclient_mock):
    link(console)
    aioclient_mock.post(f"{OPENROUTER_URL}/audio/transcriptions", json={"text": "Lights on.", "usage": {"cost": 0.001}})
    return await hass_client()


async def teach(client, who: str = "one") -> None:
    for n in range(4):
        answer = await (await client.post(MINE, params={"first": "1"} if n == 0 else {}, data=said(f"{who}_line{n}"))).json()
        assert answer == {"line": n + 1, "of": 4, "saved": n == 3}


async def test_until_a_voice_is_saved_anyone_is_listened_to(client, aioclient_mock):
    assert (await (await client.get(HEAR)).json())["known"] is False
    for who in ("one", "two"):
        assert (await (await client.post(HEAR, data=said(f"{who}_later"))).json())["text"] == "Lights on."


async def test_once_it_is_only_that_person_is_and_nobody_else_leaves_the_house(client, aioclient_mock):
    await teach(client)
    mine = await (await client.get(MINE)).json()
    assert mine["made"] and mine["available"] and len(mine["lines"]) == 4
    assert (await (await client.get(HEAR)).json())["known"] is True
    assert not aioclient_mock.mock_calls  # the lines themselves went nowhere
    assert (await (await client.post(HEAR, data=said("one_later"))).json())["text"] == "Lights on."
    assert len(aioclient_mock.mock_calls) == 1
    assert await (await client.post(HEAR, data=said("two_later"))).json() == {"text": "", "who": "other"}
    assert len(aioclient_mock.mock_calls) == 1


async def test_talking_over_a_reply_is_told_apart_without_being_heard(client, aioclient_mock):
    assert await (await client.post(WHOSE, data=said("two_later"))).json() == {"who": "anyone"}
    await teach(client)
    assert [(await (await client.post(WHOSE, data=said(f"{who}_later"))).json())["who"] for who in ("one", "two")] == ["you", "other"]
    assert not aioclient_mock.mock_calls


async def test_everyone_can_be_let_in_on_one_call(client, aioclient_mock):
    await teach(client)
    assert (await (await client.post(HEAR, params={"anyone": "1"}, data=said("two_later"))).json())["text"] == "Lights on."
    assert (await (await client.post(HEAR, data=said("two_later"))).json())["who"] == "other"  # and only that once


async def test_when_two_people_took_turns_only_the_owners_part_goes_on(hass, console, client, hass_admin_user):
    await teach(client)
    for order in (("one_later", "two_later"), ("two_later", "one_later")):
        heard = await console.voices.whose(hass_admin_user.id, said(*order))
        assert heard.who == voices.YOU
        kept = voiceprint.samples(heard.wav)
        whole = voiceprint.samples(said(*order))
        half = len(whole) // 2
        mine, theirs = (whole[:half], whole[half:]) if order[0] == "one_later" else (whole[half:], whole[:half])
        frames = {tuple(row) for row in kept[: len(kept) // 160 * 160].reshape(-1, 160)[:, :8].tolist()}
        share = [np.mean([tuple(row) in frames for row in part[: len(part) // 160 * 160].reshape(-1, 160)[:, :8].tolist() if any(row)]) for part in (mine, theirs)]
        assert share[0] > 0.8 and share[1] < 0.4, (order, share)


async def test_nothing_that_could_play_the_voice_back_is_kept_and_nothing_answers_with_the_numbers(hass, hass_storage, client, console, hass_admin_user, caplog):
    await teach(client)
    kept = hass_storage["console_voices"]["data"]
    assert set(kept) == {hass_admin_user.id} and set(kept[hass_admin_user.id]) == {"print", "made"}
    numbers = kept[hass_admin_user.id]["print"]
    assert len(numbers) < 3000  # 512 numbers, whatever was read
    assert numbers not in json.dumps(await (await client.get(MINE)).json()) and not any(numbers in r.getMessage() for r in caplog.records if r.name.startswith("custom_components"))
    assert numbers not in json.dumps(hass_storage.get("console", {}), default=str) and numbers not in json.dumps(console.timings.report(), default=str)
    assert not list(Path(hass.config.path(STORAGE_DIR)).glob("**/*.wav"))


async def test_each_account_has_its_own(hass, client, console, hass_admin_user):
    await teach(client)
    other = await hass.auth.async_create_user("Robin Doe", group_ids=["system-users"])
    assert (await console.voices.whose(other.id, said("two_later"))).who == voices.ANYONE  # Robin hasn't taught it one
    for n in range(4):
        await console.voices.learn(other.id, said(f"two_line{n}"), first=n == 0)
    for user, owner in ((hass_admin_user, "one"), (other, "two")):
        assert [(await console.voices.whose(user.id, said(f"{who}_later"))).ok for who in ("one", "two")] == [owner == "one", owner == "two"]


async def test_a_voice_is_forgotten_when_asked_and_when_the_account_goes(hass, hass_storage, client, console, hass_admin_user):
    await teach(client)
    assert await (await client.delete(MINE)).json() == {"forgot": True}
    assert hass_storage["console_voices"]["data"] == {} and (await (await client.get(MINE)).json())["made"] is None
    assert (await (await client.post(HEAR, data=said("two_later"))).json())["text"] == "Lights on."
    robin = await hass.auth.async_create_user("Robin Doe", group_ids=["system-users"])
    for n in range(4):
        await console.voices.learn(robin.id, said(f"two_line{n}"), first=n == 0)
    assert console.voices.made(robin.id)
    await hass.auth.async_remove_user(robin)
    await hass.async_block_till_done()
    assert console.voices.made(robin.id) is None and hass_storage["console_voices"]["data"] == {}


async def test_it_is_still_there_after_a_restart(hass, client, hass_admin_user):
    await teach(client)
    again = voices.Voices(hass)
    await again.async_load()
    assert (await again.whose(hass_admin_user.id, said("two_later"))).who == voices.OTHER


async def test_a_line_that_wont_do_is_asked_for_again_and_doesnt_count(client):
    first = {"params": {"first": "1"}}
    assert await (await client.post(MINE, **first, data=voiceprint.wav(SOUNDS["one_line0"][:8000]))).json() == {"again": wording.VOICE_TOO_SHORT}
    assert await (await client.post(MINE, **first, data=voiceprint.wav(np.zeros(48000, np.float32)))).json() == {"again": wording.VOICE_TOO_SHORT}
    assert (await (await client.post(MINE, **first, data=said("one_line0"))).json())["line"] == 1
    assert await (await client.post(MINE, data=said("two_line1"))).json() == {"again": wording.VOICE_NOT_ALIKE}
    assert (await (await client.post(MINE, data=said("one_line1"))).json())["line"] == 2
    assert (await client.post(MINE, data=b"not a recording")).status == 400


async def test_when_it_cant_be_checked_nobody_is_listened_to(client, aioclient_mock, monkeypatch):
    await teach(client)

    def gone():
        raise voices.Unavailable

    monkeypatch.setattr(voices, "_model", gone)
    assert (await (await client.get(MINE)).json())["available"] is False
    for path in (HEAR, WHOSE):
        answer = await client.post(path, data=said("one_later"))
        assert answer.status == 409 and (await answer.json())["message"] == wording.VOICE_CANT_CHECK
    assert not aioclient_mock.mock_calls


async def test_silence_and_a_word_too_short_to_tell_are_not_passed_on(client, aioclient_mock):
    await teach(client)
    assert (await (await client.post(HEAR, data=voiceprint.wav(np.zeros(16000, np.float32)))).json()) == {"text": "", "who": "unsure"}
    assert not aioclient_mock.mock_calls


async def test_only_someone_signed_in_and_only_their_own(hass_client_no_auth, client):
    stranger = await hass_client_no_auth()
    for asked in (stranger.get(MINE), stranger.post(MINE, data=said("one_line0")), stranger.delete(MINE), stranger.post(WHOSE, data=said("one_line0"))):
        assert (await asked).status == 401


async def test_only_the_time_it_took_is_noted(hass, client):
    await teach(client)
    await client.post(HEAR, data=said("one_later"))
    row = next(r for r in hass.data[DOMAIN].timings.report(recent=20)["recent"] if r["kind"] == "whose")
    assert set(row) <= {"kind", "ms", "at", "when", "v"}, row
