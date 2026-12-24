"""Talking with Console's agent aloud: the two halves around a chat turn (www/console-call.js).

`hear` turns one spoken sentence into words, `say` turns a piece of a reply into sound. Both use the
household's own inference key, count towards its allowance and stop with the same switches as the agent.
The turn in between is an ordinary one in the chat (websocket_api.py), so a call reads back as a chat.
A recording is passed on and dropped: it is never written down or logged, and neither are the words.
When the person has saved their voice (voices.py), someone else's isn't even passed on: it's checked here first.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from typing import Any

import aiohttp
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import features, openrouter, timings, voices, wording
from .const import DOMAIN, PATH_CHAT

_LOGGER = logging.getLogger(__name__)

HEAR = "openai/whisper-large-v3-turbo"  # tells the language by itself
# (model, voice, format, dollars a character). The provider doesn't say what a clip of speech cost, so it is
# counted by its length, at the dearer of the prices listed on 2026-12-23.
SAY = ("hexgrad/kokoro-82m", "af_heart", "mp3", 4.0e-6)
SAY_ANY_LANGUAGE = ("google/gemini-3.8-flash-lite-tts", "Kore", "wav", 1.2e-5)

MOST_BYTES = 2_000_000  # a minute of what the card records (16 kHz, 16 bits)
MOST_LETTERS = 1000
TIMEOUT_S = 20

BRIEF = (
    "The person is on a voice call and hears your reply read aloud. Answer in one or two short spoken sentences, "
    "in the language they spoke. No lists, tables, links, code or symbols. If there is more to tell, say the main "
    "thing and offer the rest. What they said was transcribed, so a word may be misheard: if a request for "
    "something that matters is unclear, ask."
)


def refused(data) -> str | None:
    """Why a call can't happen now, in words for the person. None: it can."""
    state = data.cloud_state()
    why = {
        "ai_off": wording.AI_OFF,
        "cloud_off": wording.CLOUD_OFF,
        "over_limit": wording.CALL_OVER_LIMIT,
        "not_linked": wording.CALL_NOT_LINKED,
    }.get(state)
    return why or (None if data.feature(features.AGENT) else wording.AGENT_OFF)


def voice_for(text: str) -> tuple[str, str, str, float]:
    """The English voice for Latin letters, and one that speaks most languages for any other script."""
    letters = [c for c in text if c.isalpha()]
    return SAY_ANY_LANGUAGE if sum(ord(c) > 0x24F for c in letters) * 5 > len(letters) else SAY


async def _ask(hass: HomeAssistant, path: str, body: dict[str, Any], sound: bool) -> Any:
    inference = hass.data[DOMAIN].key()
    if inference is None:
        raise openrouter.KeyRejected("no key")
    headers = {"Authorization": f"Bearer {inference['key']}", "X-Title": "Console"}
    url = inference["base_url"].rstrip("/") + path
    try:
        async with asyncio.timeout(TIMEOUT_S):
            async with async_get_clientsession(hass).post(url, json=body, headers=headers) as answer:
                if sound and answer.status == 200:
                    return await answer.read()
                try:
                    data = await answer.json(content_type=None)
                except ValueError:
                    data = {}
                data = data if isinstance(data, dict) else {}
                openrouter._refuse(answer.status, data.get("error"))  # noqa: SLF001 (one provider, one meaning)
                return data
    except (aiohttp.ClientError, TimeoutError) as error:
        raise openrouter.ModelError(type(error).__name__) from error


async def hear(hass: HomeAssistant, wav: bytes) -> str:
    body = {"model": HEAR, "input_audio": {"data": base64.b64encode(wav).decode(), "format": "wav"}}
    started = time.monotonic()
    answer = await _ask(hass, "/audio/transcriptions", body, sound=False)
    hass.data[DOMAIN].timings.add("hear", model=HEAR, ms=timings.since(started), sound_ms=round((len(wav) - 44) / 32))
    usage = answer.get("usage")
    cost = float((usage.get("cost") if isinstance(usage, dict) else 0) or 0.0)
    hass.data[DOMAIN].add_spend(cost, path=PATH_CHAT, model=HEAR)
    return str(answer.get("text") or "").strip()


async def say(hass: HomeAssistant, text: str) -> tuple[bytes, str]:
    model, voice, kind, price = voice_for(text)
    body = {"model": model, "input": text, "voice": voice, "response_format": kind}
    started = time.monotonic()
    sound = await _ask(hass, "/audio/speech", body, sound=True)
    hass.data[DOMAIN].timings.add("say", model=model, ms=timings.since(started), letters=len(text))
    if not isinstance(sound, bytes) or not sound:
        raise openrouter.ModelError("no sound")
    hass.data[DOMAIN].add_spend(len(text) * price, path=PATH_CHAT, model=model)
    return sound, "audio/mpeg" if kind == "mp3" else "audio/wav"


class _View(HomeAssistantView):
    """Any signed-in person, like the chat."""

    def _no(self, hass: HomeAssistant) -> web.Response | None:
        why = refused(hass.data[DOMAIN])
        return self.json_message(why, 409) if why else None

    def _failed(self, hass: HomeAssistant, error: Exception) -> web.Response:
        if isinstance(error, openrouter.LimitReached):
            hass.data[DOMAIN].limit_reached()
            return self.json_message(wording.CALL_OVER_LIMIT, 409)
        if isinstance(error, openrouter.KeyRejected):
            return self.json_message(wording.CALL_NOT_LINKED, 409)
        _LOGGER.warning("Console: a voice call's %s failed (%s)", self.name.rsplit(":", 1)[-1], error)
        return self.json_message(wording.CALL_FAILED, 502)


    async def _recording(self, request: web.Request) -> bytes | web.Response:
        if (request.content_length or 0) > MOST_BYTES:
            return self.json_message("That was too long.", 413)
        wav = await request.read()
        if len(wav) > MOST_BYTES:
            return self.json_message("That was too long.", 413)
        if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            return self.json_message("Send a WAV recording.", 400)
        return wav

    async def _whose(self, request: web.Request, wav: bytes) -> voices.Heard | web.Response:
        """Whose voice it is, for an account that has one saved. If that can't be told, it isn't listened to."""
        data = request.app["hass"].data[DOMAIN]
        started = time.monotonic()
        try:
            heard = await data.voices.whose(request["hass_user"].id, wav)
        except (voices.Unavailable, ValueError):
            return self.json_message(wording.VOICE_CANT_CHECK, 409)
        if heard.who != voices.ANYONE:
            data.timings.add("whose", ms=timings.since(started))
        return heard


FAILURES = (openrouter.ModelError, openrouter.LimitReached, openrouter.KeyRejected)


class HearView(_View):
    url = "/api/console/voice/hear"
    name = "api:console:voice:hear"

    async def get(self, request: web.Request) -> web.Response:
        """Whether a call can start: asked when the person taps, before the microphone is."""
        hass: HomeAssistant = request.app["hass"]
        return self._no(hass) or self.json({"ok": True, "known": hass.data[DOMAIN].voices.made(request["hass_user"].id) is not None})

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        if no := self._no(hass):
            return no
        if isinstance(wav := await self._recording(request), web.Response):
            return wav
        if "anyone" not in request.query:  # they asked, on this call, for everyone to be heard: they could type it too
            if isinstance(heard := await self._whose(request, wav), web.Response):
                return heard
            if not heard.ok:
                return self.json({"text": "", "who": heard.who})
            wav = heard.wav
        try:
            return self.json({"text": await hear(hass, wav)})
        except FAILURES as error:
            return self._failed(hass, error)


class WhoseView(_View):
    """Someone spoke over a reply: is it the person whose call it is? Answered on this box; nothing is written down."""

    url = "/api/console/voice/whose"
    name = "api:console:voice:whose"

    async def post(self, request: web.Request) -> web.Response:
        if isinstance(wav := await self._recording(request), web.Response):
            return wav
        heard = await self._whose(request, wav)
        return heard if isinstance(heard, web.Response) else self.json({"who": heard.who})


class MineView(_View):
    """The signed-in person's own voice: whether it's saved, saving it a line at a time, and forgetting it. Only ever
    theirs, and never the numbers themselves."""

    url = "/api/console/voice/mine"
    name = "api:console:voice:mine"

    async def get(self, request: web.Request) -> web.Response:
        mine = request.app["hass"].data[DOMAIN].voices
        return self.json({"made": mine.made(request["hass_user"].id), "available": await mine.available(), "lines": wording.VOICE_LINES})

    async def post(self, request: web.Request) -> web.Response:
        if isinstance(wav := await self._recording(request), web.Response):
            return wav
        try:
            done = await request.app["hass"].data[DOMAIN].voices.learn(request["hass_user"].id, wav, first="first" in request.query)
        except voices.Again as error:
            return self.json({"again": str(error)})
        except voices.Unavailable:
            return self.json_message(wording.VOICE_UNAVAILABLE, 409)
        except ValueError:
            return self.json_message("Send a WAV recording.", 400)
        return self.json(done)

    async def delete(self, request: web.Request) -> web.Response:
        return self.json({"forgot": await request.app["hass"].data[DOMAIN].voices.forget(request["hass_user"].id)})


class SayView(_View):
    url = "/api/console/voice/say"
    name = "api:console:voice:say"

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        if no := self._no(hass):
            return no
        try:
            body = await request.json()
        except ValueError:
            body = None
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not (text := text.strip()) or len(text) > MOST_LETTERS:
            return self.json_message(f"Send text, up to {MOST_LETTERS} letters.", 400)
        try:
            sound, kind = await say(hass, text)
        except FAILURES as error:
            return self._failed(hass, error)
        return web.Response(body=sound, content_type=kind, headers={"Cache-Control": "no-store"})


class TimingView(_View):
    """What the person waited, as the card measured it: from the end of their words to the first sound back."""

    url = "/api/console/voice/timing"
    name = "api:console:voice:timing"

    async def post(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except ValueError:
            body = None
        steps = {k: body.get(k) for k in timings.CALL_STEPS} if isinstance(body, dict) else {}
        if not steps or any(type(v) is not int or not 0 <= v <= 600_000 for v in steps.values()):
            return self.json_message("Send " + ", ".join(timings.CALL_STEPS) + ".", 400)
        request.app["hass"].data[DOMAIN].timings.add("call", **steps)
        return self.json({"ok": True})


VIEWS = (HearView, WhoseView, MineView, SayView, TimingView)
