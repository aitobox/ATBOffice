# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The part of a preset shape that holds its text, where that is not the whole box (#1147)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF

#: Left, top, right and bottom of the ``a:rect`` of ECMA-376's presets, as parts of the box.
_CLOUD = (2977 / 21600, 3262 / 21600, 17087 / 21600, 17337 / 21600)
_ARC = 0.5 - 0.5 * 2**-0.5  # where the diagonal of the box meets the ellipse in it
_ROUND = (_ARC, _ARC, 1.0 - _ARC, 1.0 - _ARC)
_TEXT_RECTS: dict[str, tuple[float, float, float, float]] = {
    "pie": _ROUND,  # whatever piece there is of it (#1371)
    "cloud": _CLOUD,
    "cloudCallout": _CLOUD,
    "rtTriangle": (1 / 12, 7 / 12, 7 / 12, 11 / 12),
}

# The text rectangles Word keeps to as well (#1267). ``preset_text_rect`` leaves them alone:
# slides lay their text out in the whole box of these shapes.
_DIAMOND = (0.25, 0.25, 0.75, 0.75)
_INSCRIBED: dict[str, tuple[float, float, float, float]] = {
    **_TEXT_RECTS,
    "ellipse": _ROUND,
    "flowChartConnector": _ROUND,
    "diamond": _DIAMOND,
    "flowChartDecision": _DIAMOND,
}


def inscribed_text_rect(
    geom: str | None,
    adjustments: Mapping[str, Any] | None = None,
    flip_v: bool = False,
) -> tuple[float, float, float, float]:
    """Left, top, right and bottom of the text of a shape, as parts of its box.

    Text is not mirrored with its shape, but in one turned upside down it stays inside.
    """
    if geom == "triangle":
        apex = max(0.0, min(1.0, float((adjustments or {}).get("adj", 50000.0)) / 100000.0))
        left, top, right, bottom = apex / 2.0, 0.5, apex / 2.0 + 0.5, 1.0
    else:
        left, top, right, bottom = _INSCRIBED.get(geom or "", (0.0, 0.0, 1.0, 1.0))
    if flip_v:
        top, bottom = 1.0 - bottom, 1.0 - top
    return left, top, right, bottom


#: The least width and height of the area text is laid out in, in points.
_SMALLEST_AREA = 10.0

#: Arrows along one axis: whether they stand upright, and have a head at the start and the end.
_ARROWS: dict[str, tuple[bool, bool, bool]] = {
    "rightArrow": (False, False, True),
    "leftArrow": (False, True, False),
    "leftRightArrow": (False, True, True),
    "downArrow": (True, False, True),
    "upArrow": (True, True, False),
    "upDownArrow": (True, True, True),
}


#: Callouts with one arrow: whether they stand upright, and have the arrow at the start.
_ARROW_CALLOUTS: dict[str, tuple[bool, bool]] = {
    "rightArrowCallout": (False, False),
    "leftArrowCallout": (False, True),
    "downArrowCallout": (True, False),
    "upArrowCallout": (True, True),
}


def _callout_text_rect(
    callout: tuple[bool, bool], adjustments: Mapping[str, Any] | None
) -> tuple[float, float, float, float]:
    """The box of an arrow callout, without its arrow (#1304)."""
    upright, at_start = callout
    value = (adjustments or {}).get("adj4")
    box = float(value) / 100000.0 if isinstance(value, (int, float)) else 0.65
    box = max(0.3, min(0.85, box))  # as ``arrows.arrow_path`` draws it
    start, end = (1.0 - box, 1.0) if at_start else (0.0, box)
    return (0.0, start, 1.0, end) if upright else (start, 0.0, end, 1.0)


def _arrow_text_rect(
    arrow: tuple[bool, bool, bool], w: float, h: float, adjustments: Mapping[str, Any] | None
) -> tuple[float, float, float, float]:
    """The shaft of an arrow, prolonged into its heads as far as they are as thick (#1279)."""

    def guide(name: str) -> float:
        value = (adjustments or {}).get(name)
        return float(value) / 100000.0 if isinstance(value, (int, float)) else 0.5

    upright, at_start, at_end = arrow
    length = h if upright else w
    if length <= 0.0:
        return 0.0, 0.0, 1.0, 1.0
    thickness = max(0.0, min(1.0, guide("adj1")))
    longest = 0.5 if at_start and at_end else 1.0
    head = max(0.0, min(longest, guide("adj2") * min(w, h) / length))
    beyond = head * thickness  # the part of a head that is thinner than the shaft
    start, end = beyond if at_start else 0.0, 1.0 - beyond if at_end else 1.0
    side = (1.0 - thickness) / 2.0
    if upright:
        return side, start, 1.0 - side, end
    return start, side, end, 1.0 - side


def preset_text_rect(
    geom: str | None,
    w: float,
    h: float,
    flip_h: bool = False,
    flip_v: bool = False,
    adjustments: Mapping[str, Any] | None = None,
) -> QRectF:
    """Where the text of a ``w`` x ``h`` shape goes, before the insets of its text body."""
    arrow = _ARROWS.get(geom or "")
    callout = _ARROW_CALLOUTS.get(geom or "")
    if arrow is not None:
        left, top, right, bottom = _arrow_text_rect(arrow, w, h, adjustments)
    elif callout is not None:
        left, top, right, bottom = _callout_text_rect(callout, adjustments)
    else:
        left, top, right, bottom = _TEXT_RECTS.get(geom or "", (0.0, 0.0, 1.0, 1.0))
    if flip_h:
        left, right = 1.0 - right, 1.0 - left
    if flip_v:
        top, bottom = 1.0 - bottom, 1.0 - top
    return QRectF(left * w, top * h, (right - left) * w, (bottom - top) * h)


def lies_across(rotation: float) -> bool:
    """True when a shape turned by ``rotation`` degrees lies more on its side than level."""
    return 45.0 <= rotation % 180.0 < 135.0


def upright_text_rect(frame: QRectF, rotation: float) -> QRectF:
    """``frame`` for text that stays level in a shape turned by ``rotation`` (#1304).

    The text is turned back about the middle of ``frame``. Where the shape lies on its side
    the width and the height change places, as in PowerPoint.
    """
    if not lies_across(rotation):
        return QRectF(frame)
    center = frame.center()
    w, h = frame.height(), frame.width()
    return QRectF(center.x() - w / 2.0, center.y() - h / 2.0, w, h)


def text_area(
    frame: QRectF, insets: tuple[float, float, float, float], w: float, h: float
) -> QRectF:
    """``frame``, the text rectangle of a ``w`` x ``h`` shape, without the insets of the text.

    It keeps a smallest size. Where the preset leaves less than its box for text, as in a thin
    arrow, the area grows from its middle, so that centred text stays in the middle (#1279).
    """

    def side(start: float, length: float, before: float, after: float, whole: float) -> Any:
        room = length - before - after
        start += before
        if room < _SMALLEST_AREA and length < whole - 1e-6:
            start -= (_SMALLEST_AREA - room) / 2.0
        return start, max(_SMALLEST_AREA, room)

    left, top, right, bottom = insets
    x, width = side(frame.x(), frame.width(), left, right, w)
    y, height = side(frame.y(), frame.height(), top, bottom, h)
    return QRectF(x, y, width, height)


__all__ = [
    "inscribed_text_rect",
    "lies_across",
    "preset_text_rect",
    "text_area",
    "upright_text_rect",
]
