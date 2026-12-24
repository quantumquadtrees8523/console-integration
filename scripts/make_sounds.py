"""The three sounds a call makes (custom_components/console/www/sounds), from sums alone: ours, no recording of anyone's.

done: two notes going up. asks: two notes left hanging. failed: two low, soft notes going down. Run it to make them again.
"""

from array import array
from math import exp, pi, sin
from pathlib import Path
import sys
import wave

RATE = 24000
OUT = Path(__file__).parents[1] / "custom_components/console/www/sounds"
SOUNDS = {  # (starts at, pitch, how long it rings), in seconds and Hz
    "done": [(0.0, 659.3, 0.10), (0.08, 987.8, 0.16)],
    "asks": [(0.0, 587.3, 0.10), (0.11, 784.0, 0.10), (0.22, 784.0, 0.14)],
    "failed": [(0.0, 392.0, 0.13), (0.13, 293.7, 0.18)],
}


def sound(notes: list[tuple[float, float, float]]) -> array:
    length = max(at + 2.2 * ring for at, _, ring in notes)
    out = array("h")
    for n in range(int(length * RATE)):
        t, level = n / RATE, 0.0
        for at, pitch, ring in notes:
            if (since := t - at) >= 0:
                shape = min(1.0, since / 0.006) * exp(-since * 3 / ring)
                level += shape * (sin(2 * pi * pitch * since) + 0.18 * sin(4 * pi * pitch * since))
        out.append(int(32767 * 0.28 * level * min(1.0, (length - t) / 0.02)))
    return out


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, notes in SOUNDS.items():
        samples = sound(notes)
        if sys.byteorder == "big":
            samples.byteswap()
        with wave.open(str(OUT / f"{name}.wav"), "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", ""))
            file.writeframes(samples.tobytes())
