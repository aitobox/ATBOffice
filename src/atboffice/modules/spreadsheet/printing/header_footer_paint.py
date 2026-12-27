# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paint a header or footer section in its ``&K`` colours, on screen and on paper (#1131)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter

from atboffice.modules.spreadsheet.printing.header_footer import TextRun


def draw_section(
    painter: QPainter,
    rect: QRect | QRectF,
    align: Qt.AlignmentFlag,
    runs: list[TextRun],
    default: QColor,
) -> None:
    """Draw ``runs`` in ``rect``, centred vertically; text without a colour takes ``default``."""
    painter.save()
    if len({color for _, color in runs}) <= 1:
        color = runs[0][1] if runs else None
        painter.setPen(QColor(color) if color else default)
        text = "".join(text for text, _ in runs)
        painter.drawText(rect, int(align | Qt.AlignmentFlag.AlignVCenter), text)
        painter.restore()
        return
    lines: list[list[TextRun]] = [[]]
    for text, color in runs:
        for i, part in enumerate(text.split("\n")):
            if i:
                lines.append([])
            lines[-1].append((part, color))
    box = QRectF(rect)
    metrics = painter.fontMetrics()
    step = metrics.lineSpacing()
    base = box.center().y() - (step * (len(lines) - 1) + metrics.height()) / 2.0 + metrics.ascent()
    for line in lines:
        width = sum(metrics.horizontalAdvance(text) for text, _ in line)
        x = box.left()
        if align == Qt.AlignmentFlag.AlignRight:
            x = box.right() - width
        elif align == Qt.AlignmentFlag.AlignHCenter:
            x = box.center().x() - width / 2.0
        for text, color in line:
            painter.setPen(QColor(color) if color else default)
            painter.drawText(QPointF(x, base), text)
            x += metrics.horizontalAdvance(text)
        base += step
    painter.restore()
