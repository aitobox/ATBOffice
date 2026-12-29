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
#: Pixels between the axis and the end of an upright label.
GAP = 6.0
#: The most that upright labels take of the height of the chart.
_SHARE = 0.4


def stands_labels(chart: ChartData, widths: list[float], plot_width: float) -> bool:
    """Whether the labels under the plot read upwards: the file says so, or they are crowded."""
    axis = chart.ax.get("c") or {}
    if axis.get("delete") or chart.data_table or not widths:
        return False
    if axis.get("rot") is not None:
        return bool(axis["rot"] == -90)
    return bool(axis.get("date")) and len(widths) > _FEW and max(widths) > plot_width / len(widths)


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
) -> None:
    """Draw ``labels`` upwards to ``top``, each in the middle of its place in ``centers``.

    Every k-th one is drawn when they are close, and one longer than ``room`` is shortened.
    """
    if not labels:
        return
    pitch = abs(centers[1] - centers[0]) if len(centers) > 1 else math.inf
    step = max(1, math.ceil(fm.height() / max(pitch, 1e-6)))
    flags = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    for ci in range(0, len(labels), step):
        painter.save()
        painter.translate(QPointF(centers[ci], top))
        painter.rotate(-90.0)
        rect = QRectF(-room, -fm.height() / 2.0, room, fm.height())
        text = fm.elidedText(labels[ci], Qt.TextElideMode.ElideRight, room)
        painter.drawText(rect, flags | int(Qt.TextFlag.TextDontClip), text)
        painter.restore()
