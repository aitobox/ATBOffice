# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Dates along the bottom of a chart, turned by 45 degrees when they do not fit (#1102)."""

from __future__ import annotations

import math
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainter

from atboffice.modules.presentation.chart.model import ChartData

SIN_45 = math.sqrt(0.5)
#: A day in figures, such as 1/5/2002, 2002-01-05 or 05.01.02, or with a name: 5-Jan-02.
_DATE = re.compile(r"\d{1,4}([-/.])\d{1,2}\1\d{1,4}|\d{1,2}-[^\W\d]+-\d{2,4}")
#: The painter leaves out labels that do not fit when there are more categories than this.
_MOST = 16
#: Pixels between the axis and the end of a turned label.
_GAP = 8.0


def turned_height(widths: list[float], fm: QFontMetricsF) -> float:
    """Height that turned labels take below the plot."""
    return _GAP + (max(widths) + fm.height()) * SIN_45


def turns_date_labels(
    chart: ChartData,
    widths: list[float],
    fm: QFontMetricsF,
    plot_width: float,
    height: float,
) -> bool:
    """Whether the dates under the plot are turned: one of them is wider than its slot.

    A date has no spaces to wrap at, so side by side they would run into each other. Where
    many dates are shown every k-th one is, and a low chart has no room for turned ones.
    """
    axis = chart.ax.get("c") or {}
    if axis.get("rot") is not None:  # the file says how they are turned
        return False
    if axis.get("delete") or chart.data_table or not widths:
        return False
    if len(widths) > _MOST or not all(_DATE.fullmatch(str(c)) for c in chart.cats):
        return False
    if turned_height(widths, fm) > height * 0.5:
        return False
    return max(widths) + 4.0 > plot_width / len(widths)


def _point_x(chart: ChartData, plot_rect: QRectF, ci: int, n_cats: int) -> float:
    """Where the points of category ``ci`` are."""
    mid_cat = chart.kind.startswith(("line", "combo")) and (chart.ax.get("v") or {}).get("midCat")
    if n_cats > 1 and (mid_cat or chart.kind.startswith("area")):
        return plot_rect.left() + ci * plot_rect.width() / (n_cats - 1)
    return plot_rect.left() + (ci + 0.5) * plot_rect.width() / n_cats


def draw_turned_dates(
    painter: QPainter, chart: ChartData, plot_rect: QRectF, fm: QFontMetricsF
) -> None:
    """Draw the categories rising to their points, every ``k``-th one when they are close."""
    n_cats = len(chart.cats)
    if not n_cats:
        return
    pitch = plot_rect.width() / n_cats
    step = max(1, math.ceil(fm.height() / SIN_45 / max(pitch, 1e-6)))
    flags = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    for ci in range(0, n_cats, step):
        text = str(chart.cats[ci])
        width = fm.horizontalAdvance(text)
        painter.save()
        painter.translate(QPointF(_point_x(chart, plot_rect, ci, n_cats), plot_rect.bottom()))
        painter.translate(0.0, _GAP + fm.height() * SIN_45 / 2.0)
        painter.rotate(-45.0)
        rect = QRectF(-width, -fm.height() / 2.0, width, fm.height())
        painter.drawText(rect, flags | int(Qt.TextFlag.TextDontClip), text)
        painter.restore()
