# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Distributed alignment (w:jc="distribute"): the letters of a line spread over it (#1159)."""

from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atboffice.modules.writer.layout.portions import Portion

_TEXTUAL = ("text", "blank")
#: Scripts whose letters join: space between them would tear the words apart.
_JOINED = ((0x0600, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))


def _letters(text: str) -> int:
    """How many letters ``text`` shows; marks belong to the letter before them."""
    return sum(1 for ch in text if unicodedata.category(ch) not in ("Mn", "Me", "Cf"))


def _is_joined(text: str) -> bool:
    return any(low <= ord(ch) <= high for ch in text for low, high in _JOINED)


def distribute_line(portions: list[Portion], slack: float) -> bool:
    """Share ``slack`` points out between the letters and spaces of a line.

    ``portions`` are those of the line without its trailing blanks. Returns False, with
    nothing changed, for a line that cannot be spread: one with a single letter, with joined
    letters, or with text set by a centred, right or decimal tab. Text before a tab stays
    where it is.
    """
    start = 0
    for i, po in enumerate(portions):
        if po.type.value == "tab":
            if (getattr(po.data, "align", None) or "left") not in ("left", "num", "start"):
                return False
            start = i + 1
    shown = [po for po in portions[start:] if po.width > 0.0]
    if slack <= 0.0 or any(_is_joined(po.text) for po in shown):
        return False
    # Ruby, composed text, list numbers and note marks are drawn as they are.
    spread = [
        po
        for po in shown
        if po.type.value in _TEXTUAL
        and po.text
        and po.length == len(po.text)
        and not po.pieces
        and not po.ruby_text
    ]
    gaps = sum(_letters(po.text) for po in spread)
    ends_spread = bool(spread) and spread[-1] is shown[-1]
    if ends_spread:
        gaps -= 1  # nothing follows the last letter
    if gaps <= 0:
        return False
    gap = slack / gaps
    for po in spread:
        po.letter_spacing += gap
        po.width += gap * _letters(po.text)
    if ends_spread:
        spread[-1].tail_spacing = gap
        spread[-1].width -= gap
    return True


__all__ = ["distribute_line"]
