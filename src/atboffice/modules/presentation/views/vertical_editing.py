# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""In-place editing of text that is set in vertical columns (#1370).

Qt lays a document out in level lines only. Its document still holds the text, the cursor and
the undo steps, but what is seen and clicked are the columns :mod:`vertical_layout` draws on
the slide, so that opening a text for editing does not turn it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QInputMethodEvent,
    QKeyEvent,
    QPainter,
    QPalette,
    QTextCursor,
)
from PySide6.QtWidgets import QApplication, QGraphicsSceneMouseEvent, QGraphicsTextItem

from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.vertical_layout import (
    COLUMN_MODES,
    PlacedColumn,
    paint_columns,
    place_columns,
)

_CARET_WIDTH = 1.0
_SELECTION_ALPHA = 90


def _caret_in(column: PlacedColumn, index: int) -> float:
    """How far down the caret in front of the character ``index`` stands."""
    bottom = column.top
    for cell, box in column.cells:
        if cell.index >= index:
            return box.top()
        bottom = box.bottom()
    return bottom


def caret_rect(columns: list[PlacedColumn], paragraph: int, index: int) -> QRectF:
    """The caret in front of the character ``index`` of ``paragraph``: a level line."""
    found = next(
        (c for c in reversed(columns) if c.paragraph == paragraph and c.begin <= index),
        columns[0] if columns else None,
    )
    if found is None:
        return QRectF()
    return QRectF(found.x, _caret_in(found, index), found.width, _CARET_WIDTH)


def place_at(columns: list[PlacedColumn], at: QPointF) -> tuple[int, int]:
    """The paragraph and the place in it nearest to the point ``at``."""
    if not columns:
        return 0, 0
    column = min(columns, key=lambda c: abs(c.x + c.width / 2.0 - at.x()))
    index = column.begin
    for cell, box in column.cells:
        if cell.index < 0:
            continue
        if at.y() < box.center().y():
            return column.paragraph, cell.index
        index = cell.after
    return column.paragraph, index


if TYPE_CHECKING:
    _Base = QGraphicsTextItem
else:
    _Base = object


class VerticalEditing(_Base):
    """What a :class:`ShapeTextEditorItem` does otherwise when its text stands in columns."""

    model: Any
    shape_item: Any
    to_text_body: Callable[[], TextBody]  # what the editor holds, as the model has it

    def is_vertical(self) -> bool:
        """Whether the text being edited is set in columns."""
        text = getattr(getattr(self, "model", None), "text", None)
        return text is not None and text.vert in COLUMN_MODES

    def _text_rect(self) -> QRectF:
        """The room of the text, in the coordinates of this item."""
        w, h = getattr(self, "_column_room", (10.0, 10.0))
        return QRectF(0.0, 0.0, w, h)

    def _shown_body(self) -> TextBody:
        """The text with what an input method is composing in it."""
        body = self.to_text_body()
        block = self.textCursor().block()
        layout = block.layout()
        composing = layout.preeditAreaText() if layout is not None else ""
        for number, para in enumerate(body.paragraphs):
            # A field shows its name as long as it is edited, as in level text.
            para.runs = [replace(run, field=None) for run in para.runs]
            if not composing or number != block.blockNumber():
                continue
            left = layout.preeditAreaPosition()
            for run in para.runs:
                if left <= len(run.text) or run is para.runs[-1]:
                    run.text = run.text[:left] + composing + run.text[left:]
                    break
                left -= len(run.text)
        return body

    def columns(self) -> list[PlacedColumn]:
        """The columns as they are seen now."""
        resolve = getattr(self.shape_item, "_resolve_color", None)
        return place_columns(self._shown_body(), self._text_rect(), resolve)

    def column_bounds(self) -> QRectF:
        """All that the columns take up; text may run out of its box."""
        bounds = self._text_rect()
        for column in self.columns():
            bounds = bounds.united(QRectF(column.x, column.top, column.width, 1.0))
            for _cell, box in column.cells[-1:]:
                bounds = bounds.united(box)
        return bounds.adjusted(-4.0, -4.0, 4.0, 4.0)

    def boundingRect(self) -> QRectF:
        return self._column_bounds if self.is_vertical() else super().boundingRect()

    _column_bounds = QRectF()

    def _refresh_columns(self) -> None:
        """Show an edit, or the cursor at another place."""
        bounds = self.column_bounds()
        if bounds != self._column_bounds:
            self.prepareGeometryChange()
            self._column_bounds = bounds
        self.update()

    def caret(self, columns: list[PlacedColumn] | None = None) -> QRectF:
        """Where the caret stands, in the coordinates of this item."""
        cursor = self.textCursor()
        layout = cursor.block().layout()
        composing = len(layout.preeditAreaText()) if layout is not None else 0
        columns = self.columns() if columns is None else columns
        return caret_rect(columns, cursor.blockNumber(), cursor.positionInBlock() + composing)

    def paint_vertical(self, painter: QPainter) -> None:
        columns = self.columns()
        cursor = self.textCursor()
        color = QApplication.palette().color(QPalette.ColorRole.Highlight)
        color.setAlpha(_SELECTION_ALPHA)
        doc = self.document()
        if cursor.hasSelection():
            for column in columns:
                start = doc.findBlockByNumber(column.paragraph).position()
                for cell, box in column.cells:
                    at = start + cell.index
                    if cell.index >= 0 and cursor.selectionStart() <= at < cursor.selectionEnd():
                        painter.fillRect(box, color)
        paint_columns(painter, columns)
        if self.hasFocus() and not cursor.hasSelection():
            ink = QColor(cursor.charFormat().foreground().color())
            painter.fillRect(self.caret(columns), ink)

    # -- mouse -----------------------------------------------------------------------------
    def _move_cursor_to(self, at: QPointF, keep_anchor: bool) -> None:
        paragraph, index = place_at(self.columns(), at)
        block = self.document().findBlockByNumber(paragraph)
        if not block.isValid():
            return
        cursor = self.textCursor()
        mode = QTextCursor.MoveMode
        place = block.position() + min(index, block.length() - 1)
        cursor.setPosition(place, mode.KeepAnchor if keep_anchor else mode.MoveAnchor)
        self.setTextCursor(cursor)

    def setTextCursor(self, cursor: QTextCursor) -> None:
        super().setTextCursor(cursor)
        if self.is_vertical():
            self.update()

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if not self.is_vertical() or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        extend = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._move_cursor_to(event.pos(), extend)
        event.accept()

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if not self.is_vertical():
            super().mouseMoveEvent(event)
        elif event.buttons() & Qt.MouseButton.LeftButton:
            self._move_cursor_to(event.pos(), True)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if not self.is_vertical():
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if not self.is_vertical():
            super().mouseDoubleClickEvent(event)
            return
        self._move_cursor_to(event.pos(), False)
        cursor = self.textCursor()
        cursor.select(QTextCursor.SelectionType.WordUnderCursor)
        self.setTextCursor(cursor)
        event.accept()

    # -- keys ------------------------------------------------------------------------------
    def move_in_columns(self, event: QKeyEvent) -> bool:
        """Move the cursor the way an arrow key points; False for other keys."""
        keys, move = Qt.Key, QTextCursor.MoveOperation
        modifiers = event.modifiers()
        by_word = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        along = {
            keys.Key_Down: move.NextWord if by_word else move.NextCharacter,
            keys.Key_Up: move.PreviousWord if by_word else move.PreviousCharacter,
        }
        key = Qt.Key(event.key())
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if key in along:
            cursor = self.textCursor()
            mode = QTextCursor.MoveMode
            cursor.movePosition(along[key], mode.KeepAnchor if shift else mode.MoveAnchor)
            self.setTextCursor(cursor)
        elif key in (keys.Key_Left, keys.Key_Right, keys.Key_Home, keys.Key_End) and not by_word:
            self._cross_columns(key, shift)
        else:
            return False
        event.accept()
        return True

    def _cross_columns(self, key: Qt.Key, keep_anchor: bool) -> None:
        columns = self.columns()
        caret = self.caret(columns)
        if not columns:
            return
        here = min(columns, key=lambda c: abs(c.x - caret.x()))
        y = caret.top()
        if key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            y = -1e6 if key == Qt.Key.Key_Home else 1e6
        else:
            left = key == Qt.Key.Key_Left
            beside = [c for c in columns if (c.x < here.x if left else c.x > here.x)]
            if not beside:
                return
            here = min(beside, key=lambda c: abs(c.x - caret.x()))
        self._move_cursor_to(QPointF(here.x + here.width / 2.0, y), keep_anchor)

    def inputMethodQuery(self, query: Qt.InputMethodQuery) -> Any:
        if query == Qt.InputMethodQuery.ImCursorRectangle and self.is_vertical():
            return self.caret()  # the input method opens its window beside it
        return super().inputMethodQuery(query)

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        super().inputMethodEvent(event)
        if self.is_vertical():
            self._refresh_columns()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        if self.is_vertical():
            self.update()


__all__ = ["VerticalEditing", "caret_rect", "place_at"]
