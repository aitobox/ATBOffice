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

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from atboffice.drawing.compound_border import border_width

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
    side: str = ""


def shadow_strips(
    box: tuple[float, float, float, float], right_w: float, bottom_w: float
) -> list[tuple[float, float, float, float]]:
    """``(x, y, w, h)`` of the strips of a ``w:shadow`` right of and below ``box`` (#1047).

    ``box`` is the left, top, right and bottom of the border lines. A strip is as wide as its
    border and starts that far below or right of the corner; 0 leaves the side without one.
    """
    x0, y0, x1, y1 = box
    half_r, half_b = right_w / 2.0, bottom_w / 2.0
    strips = []
    if right_w:
        strips.append((x1 + half_r, y0 + half_r, right_w, y1 + half_b - (y0 + half_r)))
    if bottom_w:
        # Under the right strip too, so that the corner is filled.
        strips.append((x0 + half_b, y1 + half_b, x1 + half_r + right_w - (x0 + half_b), bottom_w))
    return strips


def frame_shadows(
    lines: list[FrameLine], width_of: Callable[[Any], float]
) -> list[tuple[float, float, float, float]]:
    """``(x, y, w, h)`` of the shadows of the boxes that ``lines`` draw (#1091).

    ``width_of`` is how wide a border is painted.
    """
    corners: dict[tuple[float, float], dict[str, FrameLine]] = {}
    for ln in lines:
        if ln.side in ("right", "bottom") and getattr(ln.border, "shadow", False):
            corners.setdefault((ln.x2, ln.y2), {})[ln.side] = ln
    out = []
    for (x2, y2), sides in corners.items():
        right, bottom = sides.get("right"), sides.get("bottom")
        out += shadow_strips(
            (bottom.x1 if bottom else x2, right.y1 if right else y2, x2, y2),
            width_of(right.border) if right else 0.0,
            width_of(bottom.border) if bottom else 0.0,
        )
    return out


def _visible(bp: Any) -> bool:
    return bp is not None and str(getattr(bp, "val", "none") or "none").lower() not in _NO_LINE


def _border_key(p_pr: Any) -> tuple:
    borders = getattr(p_pr, "borders", None) or {}
    return tuple(
        (side, bp.val, round(bp.sz, 3), bp.color, round(bp.space, 3), bool(bp.shadow))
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
            return (bp.space + border_width(bp) / 2.0) if _visible(bp) else 0.0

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
            lines.append(FrameLine(x1, y1, x2, y1, top_b, "top"))
        if _visible(bot_b):
            lines.append(FrameLine(x1, y2, x2, y2, bot_b, "bottom"))
        if _visible(left_b):
            lines.append(FrameLine(x1, y1, x1, y2, left_b, "left"))
        if _visible(right_b):
            lines.append(FrameLine(x2, y1, x2, y2, right_b, "right"))
        if _visible(between_b):
            for prev, nxt in zip(group, group[1:]):
                y = nxt.top - between_b.space - border_width(between_b) / 2.0
                y = max(y, prev.bottom)
                lines.append(FrameLine(x1, y, x2, y, between_b, "between"))
    return fills, lines
