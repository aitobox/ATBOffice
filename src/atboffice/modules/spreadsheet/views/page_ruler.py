# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Ruler: the horizontal ruler over the pages in Page Layout view (#768).

Like Excel, the ruler follows each page across the sheet: its margins are shaded,
its printable width is white, and it counts centimetres (inches where the system
measures in inches) from the page's left margin.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QLocale, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from atboffice.ui.styles.luna_2003 import active_theme_and_style, theme_tokens, ui_font

#: Ruler height in widget pixels.
RULER_HEIGHT = 18

_MARGIN_SHADE = QColor(200, 206, 218)
_TICK = QColor(70, 70, 70)


def ruler_unit_px() -> tuple[float, int]:
    """(grid pixels per ruler unit, minor ticks per unit): centimetres or inches."""
    if QLocale.system().measurementSystem() == QLocale.MeasurementSystem.ImperialUSSystem:
        return 96.0, 8
    return 96.0 / 2.54, 4


class PageRuler(QWidget):
    """A horizontal ruler painted from the grid's Page Layout pages."""

    def __init__(self, grid: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.grid = grid
        self.setObjectName("pageLayoutRuler")
        self.setFixedHeight(RULER_HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def set_grid(self, grid: Any) -> None:
        self.grid = grid
        self.update()

    def page_spans(self) -> list[tuple[int, int, int]]:
        """(page left, printable left, printable right) in this widget's pixels, per
        page column, left to right."""
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        g = self.grid
        if g is None or getattr(g, "view_mode", "normal") != "page_layout":
            return []
        sx = g.horizontalScrollBar().value()
        sy = g.verticalScrollBar().value()
        vw, vh = g._view_size()
        clip = QRect(
            g.row_header_width,
            g.col_header_height,
            max(0, vw - g.row_header_width),
            max(0, vh - g.col_header_height),
        )
        rects = [r for r, *_ in g._page_layout_pages(sx, sy)]
        rects += g._page_layout_blank_pages(clip, sx, sy)
        m = get_print_setup(g.model).margins
        left_m = m["left"] * 4 / 3
        right_m = m["right"] * 4 / 3
        origin = (
            g.viewport().mapTo(self.window(), QPoint(0, 0)).x()
            - self.mapTo(self.window(), QPoint(0, 0)).x()
        )
        z = g.zoom
        spans: dict[int, tuple[int, int, int]] = {}
        for rect in rects:
            if rect.left() in spans:
                continue
            x0 = origin + rect.left() * z
            spans[rect.left()] = (
                round(x0),
                round(x0 + left_m * z),
                round(origin + (rect.right() + 1 - right_m) * z),
            )
        return [spans[k] for k in sorted(spans)]

    def paintEvent(self, event: Any) -> None:
        tok = theme_tokens(active_theme_and_style(self)[0])
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(tok.face))
        g = self.grid
        if g is None:
            return
        unit, minor = ruler_unit_px()
        step = unit * g.zoom
        h = self.height()
        font = ui_font(7.0)
        p.setFont(font)
        p.setPen(QPen(_TICK, 1))
        for page_left, left, right in self.page_spans():
            p.fillRect(QRect(page_left, 2, max(0, left - page_left), h - 4), _MARGIN_SHADE)
            p.fillRect(QRect(left, 2, max(0, right - left), h - 4), QColor("white"))
            page_right = right + (left - page_left)
            p.fillRect(QRect(right, 2, max(0, page_right - right), h - 4), _MARGIN_SHADE)
            # Ticks from the left margin, both ways, as far as the paper reaches.
            n_left = int((left - page_left) / (step / minor)) + 1
            n_right = int((page_right - left) / (step / minor)) + 1
            for i in range(-n_left, n_right):
                x = round(left + i * step / minor)
                if x < page_left or x > page_right:
                    continue
                if i % minor == 0:
                    if i:
                        label = str(abs(i // minor))
                        fm = p.fontMetrics()
                        p.drawText(x - fm.horizontalAdvance(label) // 2, h - 5, label)
                else:
                    tick = 4 if (minor % 2 == 0 and i % (minor // 2) == 0) else 2
                    p.drawLine(x, h // 2 - tick // 2, x, h // 2 + tick // 2)
        p.setPen(QPen(QColor(tok.tb_border), 1))
        p.drawLine(0, h - 1, self.width(), h - 1)
