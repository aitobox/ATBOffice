# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Titles of the category and value axes (``c:catAx/c:title``, ``c:valAx/c:title``) (#879).

``ChartData.ax["c"]`` and ``ax["v"]`` hold them as ``"title"`` (the text) and ``"titleTx"``
(size, bold, colour, and ``"flat"`` for a value title written horizontally).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainter, QPen

from atboffice.modules.presentation.chart.renderers.common import chart_font, resolve_color

_GAP = 4.0

#: Chart kinds whose value axis runs along the bottom.
_HORIZONTAL = frozenset({"bar", "barStacked", "barPct"})
_NO_AXES = frozenset({"pie", "doughnut", "radar", "radarFilled", "radarMarkers", "surface"})


def draw_axis_titles(painter: QPainter, chart: Any, area: QRectF, default_color: str) -> QRectF:
    """Draw the axis titles along the edges of ``area``; returns what is left for the plot."""
    if chart.kind in _NO_AXES:
        return area
    rest = QRectF(area)
    side, below = ("c", "v") if chart.kind in _HORIZONTAL else ("v", "c")
    jobs = []
    for key in (below, side):
        axis = chart.ax.get(key) or {}
        text = str(axis.get("title") or "")
        if not text or axis.get("delete"):
            continue
        props = axis.get("titleTx") or {}
        font = chart_font()
        font.setPointSizeF(max(1.0, float(props.get("sz") or chart.fsz or 10.0)))
        font.setBold(bool(props.get("b", True)))
        metrics = QFontMetricsF(font)
        lines = text.split("\n")
        long = max(metrics.horizontalAdvance(line) for line in lines) + 2.0
        thick = metrics.lineSpacing() * len(lines)
        turned = key == side and not props.get("flat")
        jobs.append((key, text, font, long, thick, turned, props.get("color")))
        if key == below:
            rest.setBottom(rest.bottom() - thick - _GAP)
        else:
            rest.setLeft(rest.left() + (thick if turned else long) + _GAP)
    if rest.width() < 20.0 or rest.height() < 20.0:
        return area  # no room: the plot matters more than its titles
    center = int(Qt.AlignmentFlag.AlignCenter)
    for key, text, font, long, thick, turned, color in jobs:
        painter.save()
        painter.setFont(font)
        painter.setPen(QPen(resolve_color(color or default_color, default_color)))
        if key == below:
            box = QRectF(rest.left(), area.bottom() - thick, rest.width(), thick)
            painter.drawText(box, center, text)
        elif turned:
            painter.translate(area.left() + thick / 2.0, rest.center().y())
            painter.rotate(-90.0)
            painter.drawText(QRectF(-long / 2.0, -thick / 2.0, long, thick), center, text)
        else:
            box = QRectF(area.left(), rest.center().y() - thick / 2.0, long, thick)
            painter.drawText(box, center, text)
        painter.restore()
    return rest
