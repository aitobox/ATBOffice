# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paints the borders of tables, paragraphs and pages that have several lines (#1137)."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPainter

from atboffice.drawing.compound_border import compound_widths, device_bands


def _is_drawn(border: Any) -> bool:
    val = getattr(border, "val", None) if border is not None else None
    return val not in (None, "", "none", "nil", "hidden")


def paint_compound_border(
    painter: QPainter,
    border: Any,
    color: QColor,
    side: str,
    at: float,
    start: float,
    end: float,
    scale: float,
    ends: tuple[Any, Any] = (None, None),
) -> bool:
    """Paint the ``side`` border of a box; False, and nothing painted, for a single line.

    The middle of the border is at ``at`` and it runs from ``start`` to ``end``, with
    ``scale`` painter units to the point. ``ends`` are the borders it meets there: at a
    corner the outer line goes round the outside and the inner one stays inside.
    """
    widths = compound_widths(border)
    if not widths:
        return False
    matrix = painter.deviceTransform()
    device = math.sqrt(abs(matrix.determinant())) or 1.0
    bands = device_bands(widths, scale * device)
    if side not in ("top", "left"):
        bands.reverse()  # the outermost line first

    def reach(met: Any, first: bool, place: int) -> int:
        """How many pixels past the corner the line goes that is ``place`` from the outside."""
        if not _is_drawn(met):
            return 0
        other = device_bands(compound_widths(met), scale * device)
        if not other:
            return round(max(1.0, float(met.sz or 0.5) * scale * device) / 2.0)
        edges = [-low for low, _high in other] if first else [high for _low, high in other[::-1]]
        if len(edges) != len(bands):  # another style: its outermost or its innermost line
            return int(edges[0 if place * 2 < len(bands) else -1])
        return int(edges[place])

    middle = round(at * device)
    painter.save()
    # Lines of whole pixels: with soft edges the gaps of thin borders would close.
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for place, (low, high) in enumerate(bands):
        first = round(start * device) - reach(ends[0], True, place)
        last = round(end * device) + reach(ends[1], False, place)
        if last <= first:
            continue
        across, depth = (middle + low) / device, (high - low) / device
        along, length = first / device, (last - first) / device
        if side in ("left", "right"):
            painter.fillRect(QRectF(across, along, depth, length), color)
        else:
            painter.fillRect(QRectF(along, across, length, depth), color)
    painter.restore()
    return True


__all__ = ["paint_compound_border"]
