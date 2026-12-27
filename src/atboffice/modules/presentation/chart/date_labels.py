# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Dates along the bottom of a chart, turned by 45 degrees when they do not fit (#1102)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainter

from atboffice.modules.presentation.chart.model import ChartData

SIN_45 = math.sqrt(0.5)
#: Pixels between the axis and the end of a turned label.
_GAP = 8.0


def turns_date_labels(chart: ChartData, widths: list[float], plot_width: float) -> bool:
    """Whether the dates under the plot are turned: one of them is wider than its slot.

    A date has no spaces to wrap at, so side by side they would run into each other.
    """
    c_ax = chart.ax.get("c") or {}
    if not c_ax.get("dates") or c_ax.get("delete") or chart.data_table or not widths:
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
