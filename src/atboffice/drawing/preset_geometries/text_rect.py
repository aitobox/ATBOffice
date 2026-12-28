# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The part of a preset shape that holds its text, where that is not the whole box (#1147)."""

from __future__ import annotations

from PySide6.QtCore import QRectF

#: Left, top, right and bottom of the ``a:rect`` of ECMA-376's presets, as parts of the box.
_CLOUD = (2977 / 21600, 3262 / 21600, 17087 / 21600, 17337 / 21600)
_TEXT_RECTS: dict[str, tuple[float, float, float, float]] = {
    "cloud": _CLOUD,
    "cloudCallout": _CLOUD,
    "rtTriangle": (1 / 12, 7 / 12, 7 / 12, 11 / 12),
}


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


__all__ = ["preset_text_rect"]
