# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Geometry of paragraph borders (``w:pBdr``) and paragraph shading (``w:pPr/w:shd``).

Pure functions in points, so the painter only turns the result into Qt calls.
Consecutive paragraphs with identical borders form one box, as in Word: the top
border is drawn above the first paragraph only, the bottom border below the last,
``between`` separates the paragraphs inside the box, and the left/right borders
and the shading run unbroken through the spacing between them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_NO_LINE = ("none", "nil", "hidden", "")


@dataclass
class FrameEntry:
    """One laid-out paragraph fragment, in points on the page."""

    p_pr: Any
    left: float  # text box left (after indents)
    right: float  # text box right (after indents)
    top: float  # top of the fragment's first line
    bottom: float  # bottom of the fragment's last line
    starts_paragraph: bool = True
    ends_paragraph: bool = True


@dataclass
class FrameFill:
    x: float
    y: float
    w: float
    h: float
    color: str


@dataclass
class FrameLine:
    x1: float
    y1: float
    x2: float
    y2: float
    border: Any


def _visible(bp: Any) -> bool:
    return bp is not None and str(getattr(bp, "val", "none") or "none").lower() not in _NO_LINE


def _border_key(p_pr: Any) -> tuple:
    borders = getattr(p_pr, "borders", None) or {}
    return tuple(
        (side, bp.val, round(bp.sz, 3), bp.color, round(bp.space, 3))
        for side, bp in sorted(borders.items())
        if _visible(bp)
    )


def _fill_of(p_pr: Any) -> str | None:
    shd = getattr(p_pr, "shd", None)
    return shd.effective_fill() if shd is not None else None


def _groups(entries: list[FrameEntry]) -> list[list[FrameEntry]]:
    groups: list[list[FrameEntry]] = []
    prev_key: tuple | None = None
    for e in entries:
        key = _border_key(e.p_pr)
        fill = _fill_of(e.p_pr)
        if not key and not fill:
            prev_key = None
            continue
        if key and groups and key == prev_key:
            groups[-1].append(e)
        else:
            groups.append([e])
        prev_key = key or None
    return groups


def paragraph_frame_ops(entries: list[FrameEntry]) -> tuple[list[FrameFill], list[FrameLine]]:
    """Return the shading fills and border lines for consecutive paragraph fragments."""
    fills: list[FrameFill] = []
    lines: list[FrameLine] = []
    for group in _groups(entries):
        first, last = group[0], group[-1]
        borders = getattr(first.p_pr, "borders", None) or {}
        top_b = borders.get("top") if first.starts_paragraph else None
        bot_b = borders.get("bottom") if last.ends_paragraph else None
        left_b, right_b = borders.get("left"), borders.get("right")
        between_b = borders.get("between")

        def pad(bp: Any) -> float:
            return (bp.space + bp.sz / 2.0) if _visible(bp) else 0.0

        x1 = min(e.left for e in group) - pad(left_b)
        x2 = max(e.right for e in group) + pad(right_b)
        y1 = first.top - pad(top_b)
        y2 = last.bottom + pad(bot_b)

        for i, e in enumerate(group):
            color = _fill_of(e.p_pr)
            if not color:
                continue
            # Shading runs on through the gap to the next paragraph of the box.
            e_top = y1 if i == 0 else e.top
            e_bottom = y2 if i == len(group) - 1 else group[i + 1].top
            fills.append(FrameFill(x1, e_top, x2 - x1, e_bottom - e_top, color))

        if _visible(top_b):
            lines.append(FrameLine(x1, y1, x2, y1, top_b))
        if _visible(bot_b):
            lines.append(FrameLine(x1, y2, x2, y2, bot_b))
        if _visible(left_b):
            lines.append(FrameLine(x1, y1, x1, y2, left_b))
        if _visible(right_b):
            lines.append(FrameLine(x2, y1, x2, y2, right_b))
        if _visible(between_b):
            for prev, nxt in zip(group, group[1:]):
                y = nxt.top - between_b.space - between_b.sz / 2.0
                y = max(y, prev.bottom)
                lines.append(FrameLine(x1, y, x2, y, between_b))
    return fills, lines
