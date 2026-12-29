# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Category labels along the bottom of a chart that read upwards when they are crowded."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainter

from atboffice.modules.presentation.chart.model import ChartData

#: Up to this many labels stay as they are, however long.
_FEW = 16
#: Labels shorter than this many of their heights save no room by reading upwards.
_LONG = 2.0
#: Pixels between the axis and the end of an upright label.
GAP = 6.0
#: The most that upright labels take of the height of the chart.
_SHARE = 0.4


def stands_labels(
    chart: ChartData, widths: list[float], fm: QFontMetricsF, plot_width: float
) -> bool:
    """Whether the labels under the plot read upwards: the file says so, or they are crowded.

    Many short ones, such as numbers, stay level, and every k-th one is shown.
    """
    axis = chart.ax.get("c") or {}
    if axis.get("delete") or chart.data_table or not widths:
        return False
    if axis.get("rot") is not None:
        return bool(axis["rot"] == -90)
    if max(widths) <= plot_width / len(widths):
        return False
    if chart.cat_groups:
        return True
    return len(widths) > _FEW and max(widths) > fm.height() * _LONG


def upright_height(widths: list[float], height: float) -> float:
    """Height that upright labels take below the plot, in a chart area ``height`` high."""
    return GAP + min(max(widths) + 2.0, height * _SHARE)


def draw_upright(
    painter: QPainter,
    labels: list[str],
    centers: list[float],
    top: float,
    room: float,
    fm: QFontMetricsF,
    skip: int = 1,
) -> None:
    """Draw ``labels`` upwards to ``top``, each in the middle of its place in ``centers``.

    One that would touch the last one drawn is left out, as are those between every
    ``skip``-th one, and one longer than ``room`` is shortened.
    """
    last = -math.inf
    flags = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    for ci in range(0, len(labels), max(1, skip)):
        if centers[ci] - last < fm.height() - 1e-6:
            continue
        last = centers[ci]
        painter.save()
        painter.translate(QPointF(centers[ci], top))
        painter.rotate(-90.0)
        rect = QRectF(-room, -fm.height() / 2.0, room, fm.height())
        text = fm.elidedText(labels[ci], Qt.TextElideMode.ElideRight, room)
        painter.drawText(rect, flags | int(Qt.TextFlag.TextDontClip), text)
        painter.restore()
