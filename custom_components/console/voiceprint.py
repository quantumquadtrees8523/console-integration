"""Whose voice a recording is, worked out on this box: a recording in, 512 numbers out, close for the same person.

The numbers come from CAM++, a small network made to tell people apart: WeSpeaker's version, learned from VoxCeleb
(github.com/wenet-e2e/wespeaker, voxceleb_CAM++, CC BY 4.0, changed here: 8 bits, and only the parts this needs). It
runs in plain numpy, because the libraries that usually run it have no build for the system Home Assistant's container
uses. voiceprint.npz is its weights. Nothing here keeps a recording, sends one, or knows who anyone is; voices.py does
the remembering.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16000
HOP, WINDOW, FFT, BANDS = 160, 400, 512, 80  # 10 ms steps, 25 ms windows: what the network learned from
WEIGHTS = Path(__file__).with_name("voiceprint.npz")
BELOW_LOUDEST = 35.0  # dB. A frame this much quieter than the recording's loud ones is a pause, and says nothing of who
SILENCE = 55.0  # dB, the same scale: only the last bits of the recording move
BLOCKS = ((12, 1), (24, 2), (16, 2))  # layers in each block, and how far apart the frames they compare are
FEWEST = 20  # frames of speech, 0.2 s


@lru_cache(1)
def _weights() -> dict[str, Any]:
    kept = dict(np.load(WEIGHTS, allow_pickle=False))
    out = {}
    for name, value in kept.items():
        if name.endswith(".s"):
            continue
        scale = kept[f"{name}.s"].reshape(-1, *[1] * (value.ndim - 1)) if value.dtype == np.int8 else 1
        out[name] = value.astype(np.float32) * scale
    return out


@lru_cache(1)
def _bands() -> tuple[Any, Any]:
    """The mel filters and the window (Kaldi's), as the network's training made them."""

    def mel(hz: Any) -> Any:
        return 1127 * np.log(1 + hz / 700)

    marks, bins = np.linspace(mel(20), mel(RATE / 2), BANDS + 2), mel(np.linspace(0, RATE / 2, FFT // 2 + 1))
    up, down = (bins - marks[:-2, None]) / np.diff(marks)[:-1, None], (marks[2:, None] - bins) / np.diff(marks)[1:, None]
    return np.maximum(0, np.minimum(up, down)).astype(np.float32), (np.hanning(WINDOW) ** 0.85).astype(np.float32)


def samples(wav: bytes) -> Any:
    """The sound in a 16 kHz, 16-bit, one-channel WAV: the kind the card records. ValueError for any other."""
    at, form, sound = 12, None, None
    while at + 8 <= len(wav) and sound is None:
        size = int.from_bytes(wav[at + 4 : at + 8], "little")
        body = wav[at + 8 : at + 8 + size]
        if wav[at : at + 4] == b"fmt ":
            form = body[:16]
        elif wav[at : at + 4] == b"data":
            sound = body
        at += 8 + size + size % 2
    if form is None or sound is None or np.frombuffer(form[:4], "<u2").tolist() != [1, 1] or int.from_bytes(form[4:8], "little") != RATE \
            or form[14:16] != b"\x10\x00":  # fmt: skip
        raise ValueError("a 16 kHz, 16-bit, one-channel WAV, please")
    return np.frombuffer(sound[: len(sound) // 2 * 2], "<i2").astype(np.float32) / 32768


def wav(sound: Any) -> bytes:
    """The same kind of WAV as `samples` reads."""
    data = np.round(np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes()
    size, rate = (lambda n: n.to_bytes(4, "little")), RATE.to_bytes(4, "little")
    return b"RIFF" + size(36 + len(data)) + b"WAVEfmt " + size(16) + b"\x01\x00\x01\x00" + rate + size(RATE * 2) + b"\x02\x00\x10\x00data" + size(len(data)) + data


def _square(name: str, x: Any, skip: int = 1) -> Any:
    """A 3 by 3 (or 1 by 1) convolution over bands and time; `skip` halves the bands."""
    w = _weights()
    kernel, side = w[name], w[name].shape[-1] // 2
    padded = np.pad(x, ((0, 0), (side, side), (side, side))) if side else x
    bands, time = x.shape[1], x.shape[2]
    out = 0
    for i in range(kernel.shape[2]):
        for j in range(kernel.shape[3]):
            out = out + kernel[:, :, i, j] @ padded[:, i : i + bands : skip, j : j + time].reshape(x.shape[0], -1)
    return (out + w[f"{name}.b"][:, None]).reshape(kernel.shape[0], -1, time)


def _along(name: str, x: Any, apart: int = 1, skip: int = 1) -> Any:
    """A convolution over time."""
    w = _weights()
    kernel = w[name] if w[name].ndim == 3 else w[name][:, :, None]
    side = kernel.shape[2] // 2 * apart
    padded = np.pad(x, ((0, 0), (side, side))) if side else x
    out = 0
    for i in range(kernel.shape[2]):
        out = out + kernel[:, :, i] @ padded[:, i * apart : i * apart + x.shape[1] : skip]
    return out + w[f"{name}.b"][:, None] if f"{name}.b" in w else out


def _relu(x: Any) -> Any:
    return np.maximum(x, 0, out=x)


def _through(x: Any) -> Any:
    """The network, up to the last layer before it sums over time: bands by frames in, 512 by half as many out."""
    w = _weights()
    x = _relu(_square("h0", x[None]))
    for one, two in (("h1", "h2"), ("h3", "h4")):
        x = _relu(_square(f"{one}b", _relu(_square(f"{one}a", x, 2))) + _square(f"{one}s", x, 2))
        x = _relu(_square(f"{two}b", _relu(_square(f"{two}a", x))) + x)
    x = _relu(_square("h5", x, 2))
    x = _relu(_along("t", x.reshape(-1, x.shape[2]), skip=2))
    time = x.shape[1]
    starts = np.arange(0, time, 100)
    long = np.diff(np.append(starts, time))
    for block, (layers, apart) in enumerate(BLOCKS, 1):
        wide = np.empty((x.shape[0] + 32 * layers, time), np.float32)  # each layer adds 32 rows to what the next one sees
        wide[: x.shape[0]] = x
        have = x.shape[0]
        for layer in range(layers):
            name = f"{block}.{layer}"
            y = _relu(_along(f"{name}.in", _relu(wide[:have] * w[f"{name}.n"][:, None] + w[f"{name}.n.b"][:, None])))
            around = np.add.reduceat(y, starts, axis=1) / long + y.mean(1, keepdims=True)  # the second around each frame, and all of it
            gate = 1 / (1 + np.exp(-_along(f"{name}.gate", _relu(_along(f"{name}.sum", around)))))
            wide[have : have + 32] = _along(f"{name}.own", y, apart) * np.repeat(gate, long, axis=1)
            have += 32
        x = _along(f"{block}.out", _relu(wide * w[f"{block}.out.n"][:, None] + w[f"{block}.out.n.b"][:, None]))
    return _relu(x)


class Voice:
    """One recording, listened to once. `of()` is whose voice the whole of it sounds like; `of(a, b)` a part, in seconds
    of speech (pauses are taken out first)."""

    def __init__(self, sound: Any) -> None:
        filters, window = _bands()
        frames = np.lib.stride_tricks.sliding_window_view(np.pad(sound, (WINDOW // 2 - HOP // 2, WINDOW)), WINDOW)[::HOP]
        frames = frames[: max(1, len(sound) // HOP)] * np.float32(32768)
        frames = frames - frames.mean(1, keepdims=True)
        frames = np.concatenate([frames[:, :1] * 0.03, frames[:, 1:] - 0.97 * frames[:, :-1]], 1) * window
        power = np.abs(np.fft.rfft(frames, FFT, axis=1)).astype(np.float32) ** 2
        level = 10 * np.log10(power.sum(1) + 1)
        self.speech = level > max(np.percentile(level, 95) - BELOW_LOUDEST, SILENCE)
        self.seconds = float(self.speech.sum()) * HOP / RATE
        self._seen = None
        if self.speech.sum() >= FEWEST:
            bands = np.log(np.maximum(filters @ power[self.speech].T, 1.2e-7))
            self._seen = _through(bands - bands.mean(1, keepdims=True))

    def of(self, start: float = 0.0, end: float | None = None) -> Any | None:
        """None: there's too little speech in it to say anything."""
        if self._seen is None:
            return None
        rate = RATE / HOP / 2
        part = self._seen[:, round(start * rate) : None if end is None else round(end * rate)]
        if part.shape[1] < FEWEST // 2:
            return None
        w = _weights()
        said = w["e"] @ np.concatenate([part.mean(1), np.sqrt(part.var(1, ddof=1) + 1e-7)]) + w["e.b"]
        return said / np.linalg.norm(said)
