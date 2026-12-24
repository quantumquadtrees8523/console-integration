"""The voice that goes with each account, so a call on it listens to that person and nobody else.

Someone reads a few lines once, in the app they're signed in to. voiceprint.py turns each into numbers, and only
their average is kept: 512 numbers in a file of its own on this box (.storage/console_voices, readable by Home
Assistant alone). The recordings are dropped, never sent and never turned into words. The numbers aren't shown to
anyone, sent anywhere, or in Console's usage details; a Home Assistant backup has them, like everything else in
.storage. They go when the person says so, when their account goes, and with "Erase Console and Sunrise data".

From then on every recording from that account is checked here first (voice.py), before anything leaves the box:
someone else's voice is dropped, and when two people took turns in one recording only the owner's part goes on.

What it is not: a lock. A good recording or a copied voice can pass, so what an account may do still rests on the
sign-in, and what always asks for a yes still asks.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from datetime import UTC, datetime
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import wording

LINES = len(wording.VOICE_LINES)
ENOUGH_S = 1.5  # speech in a line, to learn from it
ALIKE = 0.45  # how close each line has to be to those before it: at this, about 1 person in 60 is asked to read one again
# How close a recording has to be, 1 being the same. Measured on 193 people through one microphone across a room, with
# music, television and other talk (VOiCES): strangers pass SURE about 3 times in 100, and it misses its owner about 1 in
# 20 at two seconds; on 98 others, the same. Shorter is harder, for anyone.
SURE = 0.40  # the recording as a whole is the owner
PART = 0.50  # a stretch of it is, though the whole isn't: they took turns with someone
LEAVE = 0.35  # a moment this far off is somebody else's, and isn't passed on
NOT = 0.25  # further than this, it's someone else; between here and SURE, it can't tell
STRETCH_S, STEP_S = 1.6, 0.4  # of speech
FORGET_AFTER_S = 600  # lines read and not finished

ANYONE, YOU, OTHER, UNSURE = "anyone", "you", "other", "unsure"


@dataclass(frozen=True)
class Heard:
    who: str
    wav: bytes | None = None  # what may be passed on: all of it, or only the owner's part

    @property
    def ok(self) -> bool:
        return self.who in (ANYONE, YOU)


class Again(ValueError):
    """That line can't be learned from; the words are for the person."""


class Unavailable(RuntimeError):
    """This Home Assistant has no numpy, so there's nothing to compare voices with."""


def _model():
    try:
        from . import voiceprint  # noqa: PLC0415 (numpy, and 16 MB once used: only for a house that uses this)
    except ImportError as error:
        raise Unavailable from error
    return voiceprint


def _line(wav: bytes) -> Any:
    model = _model()
    voice = model.Voice(model.samples(wav))
    if voice.seconds < ENOUGH_S or (said := voice.of()) is None:
        raise Again(wording.VOICE_TOO_SHORT)
    return said


def _whose(wav: bytes, print_: bytes) -> Heard:
    """Is this the owner, and which part of it?"""
    model = _model()
    np = model.np
    owner = np.frombuffer(print_, "<f4")
    sound = model.samples(wav)
    voice = model.Voice(sound)
    if (all_of_it := voice.of()) is None:
        return Heard(UNSURE)  # too little speech to be anyone's
    whole = float(all_of_it @ owner)
    starts = np.arange(0, max(voice.seconds - STRETCH_S, 0) + STEP_S / 2, STEP_S)
    parts = [(start, float(said @ owner)) for start in starts if (said := voice.of(start, start + STRETCH_S)) is not None]
    best = max((score for _, score in parts), default=whole)
    if whole < SURE and best < PART:
        return Heard(OTHER if whole < NOT else UNSURE)
    # Each moment, by the stretches it's in: most by the one it's in the middle of.
    frames = int(voice.speech.sum())
    total, weight = np.zeros(frames), np.zeros(frames)
    middle = 1 - np.abs(np.linspace(-1, 1, round(STRETCH_S * 100))) * 0.95
    for start, score in parts:
        at = round(start * 100)
        part = middle[: max(0, frames - at)]
        total[at : at + len(part)] += part * score
        weight[at : at + len(part)] += part
    moments = np.where(weight > 0, total / np.maximum(weight, 1e-6), parts[-1][1] if parts else whole)
    if moments.min() >= LEAVE or len(parts) < 2:
        return Heard(YOU, wav)
    owners = np.zeros(len(voice.speech), bool)
    owners[voice.speech] = moments >= LEAVE
    spoken = np.maximum.accumulate(np.where(voice.speech, np.arange(len(voice.speech)), 0))  # a pause goes with what came before it
    keep = np.repeat(owners[spoken], model.HOP)[: len(sound)]
    return Heard(YOU, model.wav(sound[: len(keep)][keep])) if keep.any() else Heard(UNSURE)


def _middle(lines: list[Any]) -> Any:
    total = sum(lines)
    return total / float((total @ total) ** 0.5)


class Voices:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, dict[str, str]]] = Store(hass, 1, "console_voices", private=True)
        self._people: dict[str, dict[str, str]] = {}
        self._reading: dict[str, tuple[float, list[Any]]] = {}
        self._one = asyncio.Lock()  # one recording at a time: a small board has other things to do

    async def async_load(self) -> None:
        self._people = await self._store.async_load() or {}

    async def async_erase(self) -> int:
        gone, self._people, self._reading = len(self._people), {}, {}
        await self._store.async_remove()
        return gone

    def made(self, user_id: str) -> str | None:
        """When this person's voice was learned. None: it wasn't."""
        return (self._people.get(user_id) or {}).get("made")

    async def available(self) -> bool:
        try:
            await self.hass.async_add_executor_job(_model)
        except Unavailable:
            return False
        return True

    async def forget(self, user_id: str) -> bool:
        self._reading.pop(user_id, None)
        if self._people.pop(user_id, None) is None:
            return False
        await self._store.async_save(self._people)
        return True

    async def learn(self, user_id: str, wav: bytes, first: bool = False) -> dict[str, Any]:
        """One of the lines, read aloud. The last one saves the voice."""
        started, lines = self._reading.get(user_id, (0.0, []))
        if first or time.monotonic() - started > FORGET_AFTER_S:
            lines = []
        async with self._one:
            said = await self.hass.async_add_executor_job(_line, wav)
        if lines and float(_middle(lines) @ said) < ALIKE:
            raise Again(wording.VOICE_NOT_ALIKE)
        lines = [*lines, said]
        if len(lines) < LINES:
            self._reading[user_id] = (time.monotonic(), lines)
            return {"line": len(lines), "of": LINES, "saved": False}
        self._reading.pop(user_id, None)
        self._people[user_id] = {"print": base64.b64encode(_middle(lines).astype("<f4").tobytes()).decode(), "made": datetime.now(UTC).isoformat(timespec="seconds")}
        await self._store.async_save(self._people)
        return {"line": LINES, "of": LINES, "saved": True}

    async def whose(self, user_id: str | None, wav: bytes) -> Heard:
        """Whether this recording is the account's own person. An account with no voice saved hears anyone."""
        kept = self._people.get(user_id or "")
        if kept is None:
            return Heard(ANYONE, wav)
        async with self._one:
            return await self.hass.async_add_executor_job(_whose, wav, base64.b64decode(kept["print"]))
