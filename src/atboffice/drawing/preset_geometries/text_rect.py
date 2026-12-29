# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The part of a preset shape that holds its text, where that is not the whole box (#1147)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF

#: Left, top, right and bottom of the ``a:rect`` of ECMA-376's presets, as parts of the box.
_CLOUD = (2977 / 21600, 3262 / 21600, 17087 / 21600, 17337 / 21600)
_TEXT_RECTS: dict[str, tuple[float, float, float, float]] = {
    "cloud": _CLOUD,
    "cloudCallout": _CLOUD,
    "rtTriangle": (1 / 12, 7 / 12, 7 / 12, 11 / 12),
}

# The text rectangles Word keeps to as well (#1267). ``preset_text_rect`` leaves them alone:
# slides lay their text out in the whole box of these shapes.
_ARC = 0.5 - 0.5 * 2**-0.5  # where the diagonal of the box meets the ellipse in it
_ROUND = (_ARC, _ARC, 1.0 - _ARC, 1.0 - _ARC)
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


def preset_text_rect(
    geom: str | None, w: float, h: float, flip_h: bool = False, flip_v: bool = False
) -> QRectF:
    """Where the text of a ``w`` x ``h`` shape goes, before the insets of its text body."""
    left, top, right, bottom = _TEXT_RECTS.get(geom or "", (0.0, 0.0, 1.0, 1.0))
    if flip_h:
        left, right = 1.0 - right, 1.0 - left
    if flip_v:
        top, bottom = 1.0 - bottom, 1.0 - top
    return QRectF(left * w, top * h, (right - left) * w, (bottom - top) * h)


__all__ = ["inscribed_text_rect", "preset_text_rect"]
