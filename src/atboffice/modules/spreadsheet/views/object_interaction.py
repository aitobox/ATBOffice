# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drawing-object interaction for the Ledger object layer (issue 607, L35).

Rotation-aware hit testing, arrow-key nudging of every selected object, drag-to-draw
insertion of shapes and text boxes, and context-menu commands that behave exactly like
their keyboard shortcuts.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Signal
from PySide6.QtGui import QTransform

from atboffice.core.read_only import edits


def rotated_contains(rect: QRect, rotation: float, x: float, y: float) -> bool:
    """Whether (x, y) lies in ``rect`` turned ``rotation`` degrees about its centre."""
    if not rotation:
        return rect.contains(QPoint(int(x), int(y)))
    cx, cy = rect.x() + rect.width() / 2, rect.y() + rect.height() / 2
    a = math.radians(-rotation)
    dx, dy = x - cx, y - cy
    lx = dx * math.cos(a) - dy * math.sin(a)
    ly = dx * math.sin(a) + dy * math.cos(a)
    # A line has no width of its own; give it the few pixels an anchor always covers.
    return abs(lx) <= max(4, rect.width()) / 2 and abs(ly) <= max(4, rect.height()) / 2


def turned_point(rect: QRect, rotation: float, x: float, y: float) -> QPoint:
    """(x, y) where it would be if ``rect`` were not turned ``rotation`` degrees."""
    c = QRectF(rect).center()
    at = QTransform().rotate(-rotation).map(QPointF(x, y) - c) + c
    return QPoint(round(at.x()), round(at.y()))


def resized_in_place(old: QRect, new: QRect, rotation: float) -> QRect:
    """``new``, a resize of ``old`` in its own axes, placed so that the side of the turned
    object that was not dragged stays where it is."""
    centre, moved = QRectF(old).center(), QRectF(new).center()
    at = QTransform().rotate(rotation).map(moved - centre) + centre
    return QRect(
        round(at.x() - new.width() / 2),
        round(at.y() - new.height() / 2),
        new.width(),
        new.height(),
    )


class ObjectInteractionMixin:
    """Mixed into ``SpreadsheetObjectLayer``."""

    # (kind, preset) waiting for the next drag on the sheet, or None.
    pending_insert: tuple[str, str] | None = None
    _insert_start: QPoint | None = None
    # Emitted with (kind, preset, rect in layer pixels) when a drag-to-draw finishes.
    insert_drawn: Signal

    def _sheet_rect_of(self, rect: QRect) -> tuple[int, int, int, int]:
        x, y = self.sheet_point(rect.x(), rect.y())  # type: ignore[attr-defined]
        return x, y, rect.width(), rect.height()

    def move_objects_by(self, objs: list[Any], dx: int, dy: int) -> None:
        from atboffice.modules.spreadsheet.views.object_layer import set_object_sheet_rect

        for obj in objs:
            rect = self.object_frame(obj).translated(dx, dy)  # type: ignore[attr-defined]
            if self.model is not None:  # type: ignore[attr-defined]
                set_object_sheet_rect(obj, self.model.geometry, *self._sheet_rect_of(rect))  # type: ignore[attr-defined]
        self.update()  # type: ignore[attr-defined]

    @edits(False)
    def nudge_selected(self, dx: int, dy: int) -> bool:
        """Arrow keys move every selected object by one pixel (one undo step)."""
        objs = self.selected_objects  # type: ignore[attr-defined]
        if not objs:
            return False
        before = copy.deepcopy(getattr(self.model, "drawings", []))  # type: ignore[attr-defined]
        self.move_objects_by(objs, dx, dy)
        self._record_layer_snapshot(before, "移动对象")  # type: ignore[attr-defined]
        for obj in objs:
            self.object_modified.emit(obj)  # type: ignore[attr-defined]
        return True

    # -- drag to draw ---------------------------------------------------------

    @edits()
    def arm_insert(self, kind: str, preset: str = "") -> None:
        """Insert > AutoShape / Text Box: the next drag on the sheet draws it."""
        self.pending_insert = (kind, preset)
        self.setMouseTracking(True)  # type: ignore[attr-defined]

    def begin_insert_drag(self, pos: QPoint) -> None:
        self._insert_start = QPoint(pos)

    def finish_insert_drag(self, pos: QPoint) -> QRect | None:
        """End the drag: a click draws a default 2 x 3-cell object at that point."""
        start, pending = self._insert_start, self.pending_insert
        self._insert_start = None
        self.pending_insert = None
        if start is None or pending is None:
            return None
        rect = QRect(start, pos).normalized()
        if rect.width() < 5 and rect.height() < 5:
            rect = QRect(start.x(), start.y(), 128, 60)
        self.insert_drawn.emit(pending[0], pending[1], rect)
        return rect

    # -- context menu ---------------------------------------------------------

    def run_context_command(self, command: str) -> None:
        """Context-menu Cut/Copy/Paste/Delete: the same as Ctrl+X/C/V and Delete."""
        if command == "cut":
            self.cut_selected()  # type: ignore[attr-defined]
        elif command == "copy":
            self.copy_selected()  # type: ignore[attr-defined]
        elif command == "paste":
            self.paste()  # type: ignore[attr-defined]
        elif command == "delete":
            self.delete_selected()  # type: ignore[attr-defined]
