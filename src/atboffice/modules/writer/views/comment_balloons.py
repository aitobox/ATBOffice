# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""How much of each comment its margin balloon shows, and the mark of a cut one (#1021)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter


def fit_balloon_texts(
    fixed: list[float], texts: list[float], line: float, room: float, gap: float
) -> list[float]:
    """Height of the text each balloon shows, so that all balloons fit in ``room``.

    ``fixed`` is what a balloon needs besides its text of height ``texts``. As in Word
    2010, the longest comments give way first: all of them are cut to the same number of
    whole lines, at least one, and shorter comments stay whole.
    """
    if not texts or line <= 0:
        return list(texts)
    left = room - sum(fixed) - gap * (len(texts) - 1)
    if sum(texts) <= left:
        return list(texts)

    def cut(lines: int) -> list[float]:
        return [min(h, lines * line) for h in texts]

    low, high = 1, max(1, math.ceil(max(texts) / line))
    while low < high:  # the most lines that still fit
        middle = (low + high + 1) // 2
        if sum(cut(middle)) <= left:
            low = middle
        else:
            high = middle - 1
    return cut(low)


def paint_overflow_pill(
    painter: QPainter, balloon: QRectF, border: QColor, fill: QColor, zoom: float
) -> None:
    """The "..." in the lower right corner of a balloon with more text than it shows."""
    w, h = 16.0 * zoom, 8.0 * zoom
    pill = QRectF(balloon.right() - w - 3.0 * zoom, balloon.bottom() - h - 2.0 * zoom, w, h)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(border)
    painter.setBrush(fill)
    painter.drawRoundedRect(pill, h / 2.0, h / 2.0)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(border)
    for i in (-1, 0, 1):
        painter.drawEllipse(pill.center() + QPointF(i * 3.5 * zoom, 0.0), 0.9 * zoom, 0.9 * zoom)
    painter.restore()
