# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""In-place rich text editor for a single Lectern table cell."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

if TYPE_CHECKING:
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem


class TableCellEditorItem(ShapeTextEditorItem):
    """Edits the text of cell (row, col) and commits it back into the table model.

    The base editor works on ``self.model.text`` sized to ``self.model.w/h``; here
    ``self.model`` is a proxy shape the size of the cell, and the editor is offset to
    the cell's position inside the table.
    """

    def __init__(self, shape_item: ShapeGraphicsItem, row: int, col: int) -> None:
        tbl = shape_item.model.tbl or {}
        table_ops.normalize(tbl)
        self.row, self.col = table_ops.origin_of(tbl, row, col)
        self.cell = table_ops.cell(tbl, self.row, self.col)
        self._cell_body = table_ops.ensure_tx(self.cell)
        self._cell_text = self.cell.get("text")
        x, y, w, h = table_ops.cell_rect(tbl, shape_item.model.w, self.row, self.col)
        self._cell_origin = QPointF(x, y)

        proxy_body = copy.deepcopy(self._cell_body)
        proxy_body.insets = table_ops.cell_insets(self.cell)
        self._proxy = Shape(
            id=f"{shape_item.model.id}#r{self.row}c{self.col}",
            type="text",
            w=w,
            h=h,
            text=proxy_body,
        )
        super().__init__(shape_item)
        # Re-point the base editor at the cell proxy
        self.model = self._proxy
        self._orig_text_body = copy.deepcopy(proxy_body)
        self.load_from_text_body(proxy_body)
        self._loaded = self.to_text_body().to_dict()
        self._sync_geometry_from_shape()
        # The text was filled in again, which is no edit either.
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)

    def _sync_geometry_from_shape(self) -> None:
        super()._sync_geometry_from_shape()
        origin = getattr(self, "_cell_origin", None)
        if origin is not None and self.model is getattr(self, "_proxy", None):
            self.setPos(self.pos() + origin)

    def apply_autofit(self, mode: str | None = None) -> None:
        """Cells grow with the row in PowerPoint; never shrink the text here."""

    def sync_to_model(self) -> None:
        """Persist in-progress cell text to the table model without ending editing."""
        self._store()

    def _store(self) -> bool:
        """Put the text into the cell; whether it differs from what the cell held.

        A cell that was only visited keeps its own text, so that nothing is left to undo.
        """
        body = self.to_text_body()
        if body.to_dict() == self._loaded:
            self.cell["tx"] = self._cell_body
            if self._cell_text is None:
                self.cell.pop("text", None)
            else:
                self.cell["text"] = self._cell_text
            return False
        body.insets = self._cell_body.insets
        self.cell["tx"] = body
        self.cell["text"] = body.plain_text
        return True

    def commit_and_finish(self) -> None:
        if self._is_finishing:
            return
        self._is_finishing = True

        import shiboken6

        if not shiboken6.isValid(self) or not shiboken6.isValid(self.shape_item):
            return
        sc = self.scene()
        if sc is None or getattr(sc, "_is_loading_slide", False):
            self.shape_item.is_editing_text = False
            self.shape_item._text_editor = None
            return

        changed = self._store()
        body = self.cell["tx"]
        if changed:
            self._grow_row_to_fit(body)
            self._follow_contents()
        self.editingFinished.emit(self.shape_item.model.id, body)
        self.shape_item.finish_text_editing()
        if hasattr(sc, "contentEdited"):
            sc.contentEdited.emit()

    def _follow_contents(self) -> None:
        """AutoFit to Contents: the columns take the width of the text just typed."""
        table = self.shape_item.model
        tbl = table.tbl or {}
        if tbl.get("fit") != table_ops.FIT_CONTENTS:
            return
        slide_rect = self.scene().sceneRect()
        room = max(table_ops.MIN_COL_W, slide_rect.right() - table.x)
        self.shape_item.prepareGeometryChange()
        table.w = table_ops.fit_to_contents(tbl, room)
        table.h = table_ops.table_height(tbl)

    def sceneEvent(self, event: QEvent) -> bool:
        """Hand Tab to :meth:`keyPressEvent`; Qt's text item would type a tab character."""
        if (
            event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
        ):
            self.keyPressEvent(event)
            return True
        return super().sceneEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Intercept Tab / Shift+Tab to step between table cells and append a row at end."""
        key = event.key()
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            step = (
                -1
                if (
                    key == Qt.Key.Key_Backtab
                    or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                )
                else 1
            )
            tbl = self.shape_item.model.tbl or {}
            table_ops.normalize(tbl)
            n_rows, n_cols = table_ops.dims(tbl)
            origins = table_ops._origins(tbl, (0, 0, max(0, n_rows - 1), max(0, n_cols - 1)))
            cur = (self.row, self.col)
            idx = origins.index(cur) if cur in origins else 0
            nxt_idx = idx + step
            sc = self.scene()
            if 0 <= nxt_idx < len(origins):
                tr, tc = origins[nxt_idx]
            elif nxt_idx >= len(origins):
                self.commit_and_finish()
                table_ops.insert_row(tbl, n_rows)
                self.shape_item.prepareGeometryChange()
                self.shape_item.model.h = table_ops.table_height(tbl)
                if sc is not None and hasattr(sc, "contentEdited"):
                    sc.contentEdited.emit()
                self.shape_item.start_cell_editing(n_rows, 0)
                event.accept()
                return
            else:
                tr, tc = origins[0] if origins else (0, 0)
            self.commit_and_finish()
            self.shape_item.start_cell_editing(tr, tc)
            event.accept()
            return
        super().keyPressEvent(event)

    def _grow_row_to_fit(self, body: object) -> None:
        """PowerPoint grows a row when a cell's text no longer fits."""
        tbl = self.shape_item.model.tbl or {}
        rows = tbl.get("rows") or []
        if not rows:
            return
        _r1, _c1, r2, _c2 = table_ops.span_of(tbl, self.row, self.col)
        _x, _y, _w, cell_h = table_ops.cell_rect(tbl, self.shape_item.model.w, self.row, self.col)
        _left, top, _right, bottom = table_ops.cell_insets(self.cell)
        needed = self.document().size().height() + top + bottom
        if needed > cell_h + 0.5:
            rows[r2]["h"] = float(rows[r2].get("h", 30.0)) + (needed - cell_h)
            new_h = table_ops.table_height(tbl)
            if new_h > self.shape_item.model.h:
                self.shape_item.prepareGeometryChange()
                self.shape_item.model.h = new_h
