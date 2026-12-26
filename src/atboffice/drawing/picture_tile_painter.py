# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Brushes for tiled picture fills (``a:blipFill/a:tile``).

One unit of the painter is one point. A tile is as large as the picture prints at its own
resolution (96 dpi when the file names none), scaled by ``sx``/``sy``, and the first one is
placed by ``algn`` and the ``tx``/``ty`` offset.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QImage, QPainter, QPixmap, QTransform

from atboffice.drawing.picture_tile import DEFAULT_TILE, clean_tile

_MIN_TILE_PT = 0.5


def natural_size_pt(image: QImage) -> tuple[float, float]:
    """The size ``image`` prints at, in points."""
    # Qt reports the screen's resolution for a file without one; Office takes 96 dpi.
    unset = QImage(1, 1, QImage.Format.Format_ARGB32)
    dpm_x, dpm_y = image.dotsPerMeterX(), image.dotsPerMeterY()
    named = dpm_x > 0 and dpm_y > 0
    if not named or (dpm_x, dpm_y) == (unset.dotsPerMeterX(), unset.dotsPerMeterY()):
        return image.width() * 0.75, image.height() * 0.75
    per_metre = 72.0 / 0.0254
    return image.width() / dpm_x * per_metre, image.height() / dpm_y * per_metre


def _mirrored(pix: QPixmap, flip: str) -> QPixmap:
    """``pix`` followed by its mirror image along the flipped axes."""
    across, down = "x" in flip, "y" in flip
    w, h = pix.width(), pix.height()
    out = QPixmap(w * (2 if across else 1), h * (2 if down else 1))
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    for col in range(2 if across else 1):
        for row in range(2 if down else 1):
            cell = pix.transformed(QTransform.fromScale(-1 if col else 1, -1 if row else 1))
            painter.drawPixmap(col * w, row * h, cell)
    painter.end()
    return out


def tile_brush(
    pix: QPixmap,
    size_pt: tuple[float, float],
    rect: QRectF,
    attrs: Mapping[str, Any] | None = None,
) -> QBrush:
    """A brush that covers ``rect`` with ``pix`` tiles, as ``a:tile`` places them."""
    tile = {**DEFAULT_TILE, **clean_tile(attrs)}
    width = max(_MIN_TILE_PT, size_pt[0] * abs(int(tile["sx"])) / 100000.0)
    height = max(_MIN_TILE_PT, size_pt[1] * abs(int(tile["sy"])) / 100000.0)
    algn = tile["algn"]
    left, top = rect.left(), rect.top()
    if algn in ("t", "ctr", "b"):
        left += (rect.width() - width) / 2.0
    elif algn.endswith("r"):
        left += rect.width() - width
    if algn in ("l", "ctr", "r"):
        top += (rect.height() - height) / 2.0
    elif algn.startswith("b"):
        top += rect.height() - height
    left += int(tile["tx"]) / 12700.0
    top += int(tile["ty"]) / 12700.0

    cell = pix if tile["flip"] == "none" else _mirrored(pix, tile["flip"])
    brush = QBrush(cell)
    brush.setTransform(QTransform(width / pix.width(), 0.0, 0.0, height / pix.height(), left, top))
    return brush


__all__ = ["natural_size_pt", "tile_brush"]
