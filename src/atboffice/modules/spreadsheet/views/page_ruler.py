# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Ruler: the rulers over and beside the page in Page Layout view (#768, #990).

Like Excel's, they stand on the grey desk along the page that holds the active cell, or
the page in view once that one has scrolled away: its margins are shaded, its printable
part is white with the selected cells marked, and they count centimetres (inches where the
system measures in inches) from the page's margin.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QLocale, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from atboffice.ui.styles.luna_2003 import active_theme_and_style, theme_tokens, ui_font

#: Thickness of a ruler in widget pixels.
RULER_HEIGHT = 16


def ruler_unit_px() -> tuple[float, int]:
    """(grid pixels per ruler unit, minor ticks per unit): centimetres or inches."""
    if QLocale.system().measurementSystem() == QLocale.MeasurementSystem.ImperialUSSystem:
        return 96.0, 8
    return 96.0 / 2.54, 4


class PageRuler(QWidget):
    """A ruler painted from the grid's Page Layout pages, in the grid's viewport margin."""

    def __init__(
        self,
        grid: Any,
        parent: QWidget | None = None,
        orientation: Qt.Orientation = Qt.Orientation.Horizontal,
    ) -> None:
        super().__init__(parent if parent is not None else grid)
        self.grid = grid
        self.vertical = orientation == Qt.Orientation.Vertical
        self.setObjectName("pageLayoutVerticalRuler" if self.vertical else "pageLayoutRuler")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        grid.viewport().installEventFilter(self)
        self.place()

    def place(self) -> None:
        """Lie along the viewport; the vertical ruler has the corner as well."""
        area = self.grid.viewport().geometry()
        if self.vertical:
            self.setGeometry(area.left() - RULER_HEIGHT, 0, RULER_HEIGHT, area.bottom() + 1)
        else:
            self.setGeometry(area.left(), area.top() - RULER_HEIGHT, area.width(), RULER_HEIGHT)

    def eventFilter(self, watched: Any, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.place()
        return False

    def _active_span(self) -> tuple[int, int, int, int] | None:
        """Paper start, printable start and end, and paper end of the measured page, in
        this widget's pixels.

        That is the page with the active cell, or the one in the middle of the view when
        that page has scrolled out of it (a file may open with its cell far down, #1026).
        """
        g = self.grid
        if getattr(g, "view_mode", "normal") != "page_layout":
            return None
        r, c = g.selection.active_cell
        span = self._span_of(r, c)
        header = g.col_header_height if self.vertical else g.row_header_width
        shown_from = self._origin() + round(header * g.zoom)
        shown_to = self.height() if self.vertical else self.width()
        if span is not None and span[0] < shown_to and span[3] > shown_from:
            return span
        middle = (shown_from + shown_to) / 2 - self._origin()
        bar = g.verticalScrollBar() if self.vertical else g.horizontalScrollBar()
        at = round(middle / g.zoom) - header + bar.value()
        geo = g.geometry_mapper
        if self.vertical:
            return self._span_of(geo.find_row_at(at), c)
        return self._span_of(r, geo.find_col_at(at))

    def _span_of(self, r: int, c: int) -> tuple[int, int, int, int] | None:
        """:meth:`_active_span` for the page that holds the cell ``r, c``."""
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        g = self.grid
        geo = g.geometry_mapper
        row_page = geo.rows.pages(max(r, geo.rows.starts[0]), max(r, geo.rows.starts[0]))
        col_page = geo.cols.pages(max(c, geo.cols.starts[0]), max(c, geo.cols.starts[0]))
        if not row_page or not col_page:
            return None
        rect = g._page_layout_rect(
            row_page[0][1:],
            col_page[0][1:],
            g.horizontalScrollBar().value(),
            g.verticalScrollBar().value(),
        )
        m = get_print_setup(g.model).margins
        if self.vertical:
            lo, hi, before, after = rect.top(), rect.bottom() + 1, m["top"], m["bottom"]
        else:
            lo, hi, before, after = rect.left(), rect.right() + 1, m["left"], m["right"]
        z = g.zoom
        origin = self._origin()
        return (
            round(origin + lo * z),
            round(origin + (lo + before * 4 / 3) * z),
            round(origin + (hi - after * 4 / 3) * z),
            round(origin + hi * z),
        )

    def _origin(self) -> int:
        """Where the viewport starts along this ruler."""
        area = self.grid.viewport().geometry()
        return area.top() - self.y() if self.vertical else area.left() - self.x()

    def page_spans(self) -> list[tuple[int, int, int]]:
        """(page start, printable start, printable end) of the page the ruler measures, in
        this widget's pixels; empty outside Page Layout view."""
        span = self._active_span()
        return [span[:3]] if span is not None else []

    def _selected_span(self) -> tuple[int, int] | None:
        """Start and end of the selected cells along this ruler."""
        g = self.grid
        ranges = g.selection.ranges
        if not ranges:
            return None
        rg, geo = ranges[-1], g.geometry_mapper
        if self.vertical:
            lo, hi = geo.row_pos(rg.min_r), geo.row_end(min(rg.max_r, geo.max_rows - 1))
            shift = g.col_header_height - g.verticalScrollBar().value()
        else:
            lo, hi = geo.col_pos(rg.min_c), geo.col_end(min(rg.max_c, geo.max_cols - 1))
            shift = g.row_header_width - g.horizontalScrollBar().value()
        origin = self._origin()
        return round(origin + (lo + shift) * g.zoom), round(origin + (hi + shift) * g.zoom)

    def paintEvent(self, event: Any) -> None:
        tok = theme_tokens(active_theme_and_style(self)[0])
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(tok.page_desk))
        span = self._active_span()
        if span is None:
            return
        # Nothing shows beside the grid's own headers, where the page has scrolled away.
        g = self.grid
        header = g.col_header_height if self.vertical else g.row_header_width
        start = self._origin() + round(header * g.zoom)
        end = self.height() if self.vertical else self.width()
        p.setClipRect(self._band(start, end))
        page, lo, hi, page_end = span
        p.fillRect(self._band(page, page_end), QColor(tok.ruler_margin))
        p.fillRect(self._band(lo, hi), QColor(tok.ruler_page))
        selected = self._selected_span()
        if selected is not None:
            a, b = max(lo, selected[0]), min(hi, selected[1])
            if b > a:
                p.fillRect(self._band(a, b), QColor(tok.ruler_selected))
        self._paint_ticks(p, tok, page, lo, page_end, (start, end))
        p.setPen(QPen(QColor(tok.ruler_edge), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(self._band(page, page_end).adjusted(0, 0, -1, -1))

    def _band(self, a: int, b: int) -> QRect:
        """The part of the ruler from ``a`` to ``b``."""
        if self.vertical:
            return QRect(0, a, RULER_HEIGHT, max(0, b - a))
        return QRect(a, 0, max(0, b - a), RULER_HEIGHT)

    def _paint_ticks(
        self, p: QPainter, tok: Any, page: int, zero: int, page_end: int, shown: tuple[int, int]
    ) -> None:
        """Lines across at whole units with the number before them, short ones between.

        Counts both ways from the margin as far as the paper reaches and is in view.
        """
        unit, minor = ruler_unit_px()
        step = unit * self.grid.zoom / minor
        first = int((max(page, shown[0]) - zero) // step)
        last = int((min(page_end, shown[1]) - zero) // step) + minor
        p.setFont(ui_font(6.5))
        fm = p.fontMetrics()
        line, text = QPen(QColor(tok.ruler_tick), 1), QPen(QColor(tok.ruler_text), 1)
        # Numbers with no room between two lines are left out.
        numbered = fm.horizontalAdvance("00") + 3 < step * minor
        p.save()
        if self.vertical:
            # Along a vertical ruler x runs up the page, so numbers read bottom to top.
            p.rotate(-90)
        for i in range(first, last + 1):
            at = round(zero + i * step)
            across = RULER_HEIGHT if i % minor == 0 else 4 if i % minor == minor // 2 else 2
            x = -at if self.vertical else at
            if not page < at < page_end:
                continue
            p.setPen(line)
            p.drawLine(x, 0, x, across - 1)
            if i % minor == 0 and i and numbered:
                label = str(abs(i // minor))
                p.setPen(text)
                width = fm.horizontalAdvance(label)
                p.drawText(x - width - 2, fm.ascent(), label)
        p.restore()
