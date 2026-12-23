# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The sounds a slide transition can play, made here so that no recordings are shipped.

A presentation embeds the sound of a transition as a WAV file, so each name needs one.
"""

from __future__ import annotations

import io
import math
import random
import wave
from array import array
from collections.abc import Callable
from functools import cache

RATE = 22050

#: Name in the file -> the Chinese source text of its label, in menu order.
TRANSITION_SOUNDS: dict[str, str] = {
    "": "[无声音]",
    "applause": "鼓掌",
    "chime": "钟声",
    "click": "咔嗒声",
    "explosion": "爆炸",
    "laser": "激光",
    "whoosh": "嗖嗖声",
}


def _applause(t: float, noise: random.Random) -> float:
    clap = max(0.0, math.sin(2 * math.pi * 11 * t + 3 * math.sin(5 * t))) ** 6
    return noise.uniform(-1, 1) * (0.25 + 0.75 * clap) * min(1.0, 4 * t, 2 * (2.0 - t))


def _chime(t: float, _noise: random.Random) -> float:
    partials = ((880.0, 1.0), (1760.0, 0.5), (2637.0, 0.25))
    return sum(a * math.sin(2 * math.pi * f * t) for f, a in partials) / 1.75 * math.exp(-3 * t)


def _click(t: float, noise: random.Random) -> float:
    return noise.uniform(-1, 1) * math.exp(-160 * t)


def _explosion(t: float, noise: random.Random) -> float:
    rumble = math.sin(2 * math.pi * (70 - 20 * t) * t)
    return (0.6 * noise.uniform(-1, 1) + 0.4 * rumble) * math.exp(-3 * t)


def _laser(t: float, _noise: random.Random) -> float:
    return math.sin(2 * math.pi * (1800 - 1700 * t) * t) * math.exp(-5 * t)


def _whoosh(t: float, noise: random.Random) -> float:
    return noise.uniform(-1, 1) * math.sin(math.pi * t / 0.6) ** 2


_MAKERS: dict[str, tuple[Callable[[float, random.Random], float], float]] = {
    "applause": (_applause, 2.0),
    "chime": (_chime, 1.2),
    "click": (_click, 0.08),
    "explosion": (_explosion, 1.5),
    "laser": (_laser, 0.5),
    "whoosh": (_whoosh, 0.6),
}


@cache
def builtin_sound(name: str) -> bytes | None:
    """The WAV file of a built-in sound (16-bit mono), or None for another name."""
    maker = _MAKERS.get(name)
    if maker is None:
        return None
    make, seconds = maker
    noise = random.Random(name)  # the same bytes on every save
    samples = array("h")
    for i in range(int(RATE * seconds)):
        level = max(-1.0, min(1.0, make(i / RATE, noise)))
        samples.append(int(level * 0.6 * 32767))
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(samples.tobytes())
    return out.getvalue()


__all__ = ["TRANSITION_SOUNDS", "builtin_sound"]
