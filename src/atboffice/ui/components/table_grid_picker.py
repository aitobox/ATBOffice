# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The grid at the top of Insert > Table: point at the size, click to insert (#838)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeyEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QMenu, QWidget, QWidgetAction

from atboffice.core.i18n import safe_tr
from atboffice.ui.styles.luna_2003 import theme_tokens, ui_font

GRID_COLS = 10
GRID_ROWS = 8
_CELL = 18  # a cell and the gap after it, in pixels
_GAP = 3
_MARGIN = 6


class TableGridPicker(QWidget):
    """A 10 x 8 grid of cells; the ones up to the pointer light up.

    The arrow keys change the size as well and Enter inserts it. ``picked`` carries the
    number of rows and columns.
    """

    picked = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows = 0
        self._cols = 0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFont(ui_font())
        self.retranslate_ui()

    def dimensions(self) -> tuple[int, int]:
        """Rows and columns lit up now, (0, 0) for none."""
        return self._rows, self._cols

    def set_dimensions(self, rows: int, cols: int) -> None:
        if rows <= 0 or cols <= 0:
            rows = cols = 0
        rows, cols = min(rows, GRID_ROWS), min(cols, GRID_COLS)
        if (rows, cols) != (self._rows, self._cols):
            self._rows, self._cols = rows, cols
            self.retranslate_ui()
            self.update()

    def caption(self) -> str:
        if not self._rows:
            return safe_tr("插入表格")
        return safe_tr("{0} × {1} 表格").format(self._cols, self._rows)

    def retranslate_ui(self) -> None:
        self.setAccessibleName(self.caption())

    # -- geometry ----------------------------------------------------------------------

    def _caption_height(self) -> int:
        return QFontMetrics(self.font()).height() + _MARGIN

    def cell_rect(self, row: int, col: int) -> QRectF:
        top = _MARGIN + self._caption_height()
        side = _CELL - _GAP
        return QRectF(_MARGIN + col * _CELL, top + row * _CELL, side, side)

    def cell_at(self, pos: QPointF) -> tuple[int, int]:
        """Rows and columns up to the cell under ``pos``; (0, 0) outside the grid."""
        col = int((pos.x() - _MARGIN) // _CELL)
        row = int((pos.y() - _MARGIN - self._caption_height()) // _CELL)
        if 0 <= row < GRID_ROWS and 0 <= col < GRID_COLS:
            return row + 1, col + 1
        return 0, 0

    def sizeHint(self) -> QSize:
        return QSize(
            2 * _MARGIN + GRID_COLS * _CELL - _GAP,
            2 * _MARGIN + self._caption_height() + GRID_ROWS * _CELL - _GAP,
        )

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    # -- events ------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        tokens = theme_tokens()
        painter = QPainter(self)
        palette = self.palette()
        fill = QColor(tokens.highlight)
        fill.setAlpha(90)
        painter.setPen(palette.windowText().color())
        painter.drawText(
            QRectF(_MARGIN, _MARGIN, self.width() - 2 * _MARGIN, self._caption_height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            self.caption(),
        )
        for row in range(GRID_ROWS):
            for col in range(GRID_COLS):
                lit = row < self._rows and col < self._cols
                painter.setPen(QColor(tokens.highlight if lit else tokens.menu_border))
                painter.setBrush(fill if lit else palette.base())
                painter.drawRect(self.cell_rect(row, col))
        painter.end()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self.set_dimensions(*self.cell_at(event.position()))

    def leaveEvent(self, event: QEvent) -> None:
        self.set_dimensions(0, 0)
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()  # the menu must not take it as a click on a plain entry

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_dimensions(*self.cell_at(event.position()))
            self._pick()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        rows, cols = self._rows, self._cols
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and rows:
            self._pick()
            return
        step = {
            Qt.Key.Key_Right: (0, 1),
            Qt.Key.Key_Left: (0, -1),
            Qt.Key.Key_Down: (1, 0),
            Qt.Key.Key_Up: (-1, 0),
        }.get(Qt.Key(key))
        if step is None:
            super().keyPressEvent(event)
            return
        if not rows:
            self.set_dimensions(1, 1)
            return
        new_rows, new_cols = rows + step[0], cols + step[1]
        if not 1 <= new_rows <= GRID_ROWS:
            self.set_dimensions(0, 0)
            event.ignore()  # past the edge the menu moves on to its other entries
            return
        self.set_dimensions(new_rows, max(1, min(new_cols, GRID_COLS)))

    def _pick(self) -> None:
        rows, cols = self._rows, self._cols
        if rows and cols:
            self.picked.emit(rows, cols)


def add_table_grid(menu: QMenu, insert: Callable[[int, int], object]) -> TableGridPicker:
    """Put a size grid at the top of ``menu``; a pick closes the menu, then inserts."""
    picker = TableGridPicker(menu)
    action = QWidgetAction(menu)
    action.setDefaultWidget(picker)
    first = menu.actions()[0] if menu.actions() else None
    menu.insertAction(first, action)
    if first is not None:
        menu.insertSeparator(first)

    def on_picked(rows: int, cols: int) -> None:
        # Close every menu this one may be nested in (the toolbar's overflow chevron).
        owner: QWidget | None = menu
        while isinstance(owner, QMenu):
            owner.close()
            owner = owner.parentWidget()
        insert(rows, cols)

    picker.picked.connect(on_picked)
    menu.aboutToShow.connect(lambda: picker.set_dimensions(0, 0))
    menu.aboutToShow.connect(picker.retranslate_ui)
    return picker
