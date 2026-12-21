# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Approximate a picture-filled text run (``a:rPr/a:blipFill``) as a gradient.

Decorative titles often fill their glyphs with a picture (gold foil, a texture).
Lectern paints run gradients but not picture brushes, so the picture is sampled
in horizontal bands top to bottom and turned into a vertical gradient. The text
then shows the picture's colours instead of falling back to black (issue #724).
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtGui import QColor, QImage

logger = logging.getLogger(__name__)

_BANDS = 5


def picture_text_gradient(data: bytes | None) -> dict[str, Any] | None:
    """Return a run gradient (``{"stops", "ang"}``) sampled from picture bytes."""
    if not data:
        return None
    img = QImage.fromData(data)
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        logger.debug("Text picture fill could not be decoded; keeping the run colour")
        return None
    img = img.scaled(16, _BANDS * 4).convertToFormat(QImage.Format.Format_ARGB32)
    stops: list[list[Any]] = []
    rows_per_band = img.height() // _BANDS
    for band in range(_BANDS):
        r = g = b = n = 0
        for y in range(band * rows_per_band, (band + 1) * rows_per_band):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.alpha() < 16:
                    continue
                r, g, b, n = r + c.red(), g + c.green(), b + c.blue(), n + 1
        if n:
            hex_color = QColor(r // n, g // n, b // n).name().upper()
            stops.append([band / (_BANDS - 1), hex_color])
    if not stops:
        return None
    if len(stops) == 1:
        stops.append([1.0, stops[0][1]])
        stops[0][0] = 0.0
    return {"stops": stops, "ang": 90.0}
