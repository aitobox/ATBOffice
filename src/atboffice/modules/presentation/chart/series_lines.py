# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drop lines, high-low lines and up/down bars of line and area charts (#905).

They join the series at each category: a drop line runs from the highest point to the
axis, a high-low line from the highest to the lowest point, and an up or down bar from
the first series to the last one.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen

from atboffice.vfs import etree as ET

LINE_KINDS = frozenset({"line", "lineMarkers"})
AREA_KINDS = frozenset({"area", "areaStacked", "areaPct"})

#: Office's gap between two up/down bars, in percent of a bar's width.
_GAP_WIDTH = 150


def series_lines_xml(chart: Any) -> str:
    """``c:dropLines``, ``c:hiLowLines`` and ``c:upDownBars`` of a plot, in schema order."""
    xml = ""
    if chart.drop_lines and chart.kind in LINE_KINDS | AREA_KINDS:
        xml += "<c:dropLines/>"
    if chart.kind in LINE_KINDS:
        if chart.high_low_lines:
            xml += "<c:hiLowLines/>"
        if chart.up_down_bars:
            xml += f'<c:upDownBars><c:gapWidth val="{_GAP_WIDTH}"/><c:upBars/><c:downBars/>'
            xml += "</c:upDownBars>"
    return xml


def parse_series_lines(chart: Any, plot: ET.Element, ns: dict[str, str]) -> None:
    """Set the three switches of ``chart`` from its first ``c:lineChart`` or ``c:areaChart``."""
    if chart.kind not in LINE_KINDS | AREA_KINDS | {"combo"}:
        return
    for tag in ("lineChart", "areaChart"):
        group = plot.find(f"c:{tag}", ns)
        if group is not None:
            chart.drop_lines = group.find("c:dropLines", ns) is not None
            chart.high_low_lines = group.find("c:hiLowLines", ns) is not None
            chart.up_down_bars = group.find("c:upDownBars", ns) is not None
            return


def draw_series_lines(
    painter: QPainter,
    chart: Any,
    plot: QRectF,
    values: Sequence[Sequence[float]],
    cat_x: Callable[[int], float],
    val_y: Callable[[float], float],
) -> None:
    """Draw what ``chart`` has of them; ``values`` holds the plotted values per series,
    ``nan`` for a blank."""
    if not (chart.drop_lines or chart.high_low_lines or chart.up_down_bars):
        return
    n_cats = max((len(vals) for vals in values), default=0)
    painter.save()
    painter.setPen(QPen(QBrush(QColor("#404040")), 1.0))
    for ci in range(n_cats):
        here = [vals[ci] for vals in values if ci < len(vals) and not math.isnan(vals[ci])]
        if not here:
            continue
        x = cat_x(ci)
        top = val_y(max(here))
        if chart.drop_lines:
            painter.drawLine(QPointF(x, top), QPointF(x, plot.bottom()))
        if chart.high_low_lines:
            painter.drawLine(QPointF(x, top), QPointF(x, val_y(min(here))))
        if chart.up_down_bars and len(here) > 1:
            width = plot.width() / max(1, n_cats) / (1 + _GAP_WIDTH / 100)
            first, last = val_y(here[0]), val_y(here[-1])
            rising = here[-1] >= here[0]
            painter.setBrush(Qt.GlobalColor.white if rising else QColor("#404040"))
            painter.drawRect(
                QRectF(x - width / 2, min(first, last), width, max(1.0, abs(first - last)))
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.restore()
