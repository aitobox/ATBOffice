# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The buttons on the headers of filtered lists, tables and PivotTables."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen


def paint_filter_button(
    painter: QPainter, bx: int, by: int, size: int, *, arrow: bool = True
) -> None:
    """A field header's filter drop-down button (Office 2003 bevel, black arrow)."""
    painter.fillRect(bx, by, size, size, QColor(236, 233, 216))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(128, 128, 128), 1))
    painter.drawRect(bx, by, size - 1, size - 1)
    painter.setPen(QPen(Qt.GlobalColor.white, 1))
    painter.drawLine(bx + 1, by + 1, bx + size - 2, by + 1)
    painter.drawLine(bx + 1, by + 1, bx + 1, by + size - 2)
    if not arrow:
        return
    painter.setBrush(QBrush(QColor(0, 0, 0)))
    painter.setPen(QPen(QColor(0, 0, 0), 1))
    cx, cy = bx + size // 2, by + size // 2
    painter.drawPolygon([QPoint(cx - 3, cy - 1), QPoint(cx + 3, cy - 1), QPoint(cx, cy + 2)])
    painter.setBrush(Qt.BrushStyle.NoBrush)


def paint_sort_arrow(painter: QPainter, bx: int, by: int, size: int, descending: bool) -> None:
    """An AutoFilter button of a sorted column: a small drop arrow beside an arrow that
    points up (ascending) or down (descending), as Excel draws it."""
    color = QColor(0, 0, 0)
    painter.save()
    painter.setPen(QPen(color, 1))
    painter.setBrush(QBrush(color))
    ax, ay = bx + 3, by + size // 2 - 1
    painter.drawPolygon([QPoint(ax, ay), QPoint(ax + 4, ay), QPoint(ax + 2, ay + 2)])
    _paint_direction(painter, bx + size - 5, by, size, descending)
    painter.restore()


def _paint_direction(painter: QPainter, x: int, by: int, size: int, descending: bool) -> None:
    """The arrow of a sorted column: up when ascending."""
    top, bottom = by + 3, by + size - 4
    painter.drawLine(x, top, x, bottom)
    if descending:
        painter.drawPolygon(
            [QPoint(x - 2, bottom - 2), QPoint(x + 2, bottom - 2), QPoint(x, bottom)]
        )
    else:
        painter.drawPolygon([QPoint(x - 2, top + 2), QPoint(x + 2, top + 2), QPoint(x, top)])


def paint_filter_funnel(
    painter: QPainter, bx: int, by: int, size: int, descending: bool | None = None
) -> None:
    """The button of a filtered column: Excel's funnel beside a small arrow, or beside the
    direction the column is sorted in too."""
    painter.save()
    painter.fillRect(bx, by, size, size, QColor(236, 233, 216))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(128, 128, 128), 1))
    painter.drawRect(bx, by, size - 1, size - 1)
    color = QColor(0, 0, 0)
    painter.setPen(QPen(color, 1))
    painter.setBrush(QBrush(color))
    # Small arrow on the left
    if descending is None:
        ax, ay = bx + 3, by + size // 2 - 1
        painter.drawPolygon([QPoint(ax, ay), QPoint(ax + 4, ay), QPoint(ax + 2, ay + 2)])
    else:
        _paint_direction(painter, bx + max(3, size // 2 - 4), by, size, descending)
    # Funnel on the right: a wide top narrowing to a short stem
    fx, fy = bx + size // 2 - 1, by + 3
    w = size // 2 - 1
    painter.drawPolygon(
        [
            QPoint(fx, fy),
            QPoint(fx + w, fy),
            QPoint(fx + w // 2 + 1, fy + w // 2 + 1),
            QPoint(fx + w // 2 + 1, by + size - 4),
            QPoint(fx + w // 2 - 1, by + size - 4),
            QPoint(fx + w // 2 - 1, fy + w // 2 + 1),
        ]
    )
    painter.restore()
