# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The outline a table's shadow has: its filled cells and its borders, as in PowerPoint (#1146)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker

from atboffice.drawing.dml_painter import DASH_PATTERNS


def _is_filled(fill: Any) -> bool:
    if isinstance(fill, dict):
        return fill.get("t") == "solid" and fill.get("a", 1.0) != 0.0
    return bool(getattr(fill, "color", None))


def table_silhouette(cells: Iterable[tuple[dict[str, Any], QRectF]], styled: bool) -> QPainterPath:
    """What ``cells`` and their borders cover; the text casts no shadow.

    Without a table style, cells with no borders of their own show a thin grid
    (``styled`` is False for them), which casts one too.
    """
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    for cell, rect in cells:
        if _is_filled(cell.get("fill")):
            path.addRect(rect)
        borders = cell.get("bd") or {}
        if not borders and not styled:
            borders = dict.fromkeys("lrtb", {"w": 1.0, "c": "tx1"})
        for side, start, end in (
            ("l", rect.topLeft(), rect.bottomLeft()),
            ("r", rect.topRight(), rect.bottomRight()),
            ("t", rect.topLeft(), rect.topRight()),
            ("b", rect.bottomLeft(), rect.bottomRight()),
        ):
            line = borders.get(side)
            if not isinstance(line, dict) or not line.get("c"):
                continue
            width = float(line.get("w") or 0.0)
            if width <= 0.0:
                continue
            stroker = QPainterPathStroker()
            stroker.setWidth(width)
            stroker.setCapStyle(Qt.PenCapStyle.FlatCap)
            pattern = DASH_PATTERNS.get(str(line.get("dash") or "solid"))
            if pattern is not None:
                stroker.setDashPattern(pattern)
            edge = QPainterPath(start)
            edge.lineTo(end)
            path.addPath(stroker.createStroke(edge))
    return path


__all__ = ["table_silhouette"]
