# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Simplified <-> Traditional Chinese conversion.

Characters are converted one for one from ``resources/dict/hans_hant.txt``. Where one
Simplified character stands for several Traditional ones, ``hans_hant_words.txt`` decides. The
length of the text never changes, so formatting can be kept character by character.
Vocabulary is not localized (``软件`` becomes ``軟件``, not ``軟體``).
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_DICT_DIR = Path(__file__).resolve().parent.parent / "resources" / "dict"

# Forms used instead of the table's in general text.
_DEFAULTS = {"准": "準", "松": "鬆", "采": "採", "占": "佔", "范": "範"}

# Traditional characters that are not the table's form, and their Simplified one.
_EXTRA_TRADITIONAL = (
    "裏里髮发乾干麵面隻只係系繫系製制複复儘尽曆历籤签註注鬆松採采佈布佔占誌志週周捨舍併并彙汇錶表"
    "沖冲鬍胡鬚须徵征遊游禦御臺台穀谷薑姜嶽岳範范準准託托瞭了鬨哄颳刮颱台籲吁噹当齣出鞦秋韆千緻致"
    "摺折訂订峯峰羣群牀床綫线衆众麽么啓启敍叙爲为僞伪説说閲阅册册銹锈讎雠"
)

# 著 is 着 as a particle, but stays in these words.
_KEEP_ZHU = (
    "著名|著作|著者|著称|著稱|显著|顯著|名著|巨著|专著|專著|原著|编著|編著|论著|論著|遗著|遺著|土著"
)


def _read(name: str) -> list[str]:
    """The entries of a dictionary file, without its comment lines."""
    lines = (_DICT_DIR / name).read_text(encoding="utf-8").splitlines()
    return [entry for line in lines if not line.startswith("#") for entry in line.split()]


@lru_cache(maxsize=1)
def _tables() -> tuple[dict[str, str], dict[str, str]]:
    chars = "".join(_read("hans_hant.txt"))
    to_hant = dict(zip(chars[::2], chars[1::2]))
    to_hans = {t: s for s, t in to_hant.items()}
    to_hant.update(_DEFAULTS)
    to_hans.update(zip(_EXTRA_TRADITIONAL[::2], _EXTRA_TRADITIONAL[1::2]))
    return to_hant, to_hans


@lru_cache(maxsize=1)
def _words() -> tuple[re.Pattern[str], dict[str, str]]:
    words = dict(pair.split("/") for pair in _read("hans_hant_words.txt"))
    longest_first = sorted(words, key=len, reverse=True)
    return re.compile("|".join(map(re.escape, longest_first))), words


def to_traditional(text: str) -> str:
    """``text`` in Traditional Chinese characters; its length is unchanged."""
    chars, _ = _tables()
    pattern, words = _words()
    out = []
    at = 0
    for match in pattern.finditer(text):
        out += [chars.get(c, c) for c in text[at : match.start()]]
        out.append(words[match[0]])
        at = match.end()
    out += [chars.get(c, c) for c in text[at:]]
    return "".join(out)


def to_simplified(text: str) -> str:
    """``text`` in Simplified Chinese characters; its length is unchanged."""
    _, chars = _tables()
    out = [chars.get(c, c) for c in text]
    for match in re.finditer(_KEEP_ZHU, text):
        for i in range(match.start(), match.end()):
            if text[i] == "著":
                out[i] = "著"
    return "".join(out)


def convert_pieces(texts: list[str], to: str) -> list[str]:
    """The pieces of one text converted ``to`` "traditional" or "simplified".

    The whole text decides, so a word split over two pieces converts right.
    """
    convert = {"traditional": to_traditional, "simplified": to_simplified}[to]
    whole = convert("".join(texts))
    out = []
    at = 0
    for text in texts:
        out.append(whole[at : at + len(text)])
        at += len(text)
    return out


__all__ = ["convert_pieces", "to_simplified", "to_traditional"]
