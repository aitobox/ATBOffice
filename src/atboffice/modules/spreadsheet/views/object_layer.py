# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Worksheet floating object layer (SpreadsheetObjectLayer) and DrawingML models.

Enables placing, selecting, moving, resizing, and rendering floating graphic objects
(shapes, textboxes, images, charts) over the spreadsheet grid, with full two-cell
anchoring and DrawingML synchronization.
"""

from __future__ import annotations

import copy
import logging
import math
from enum import Enum
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCoreApplication, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetricsF,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QPolygon,
    QTextCursor,
)
from PySide6.QtWidgets import QFrame, QMenu, QPlainTextEdit, QWidget

from atboffice.core.fault_guard import guard_qt_event
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.modules.spreadsheet.views.object_interaction import (
    ObjectInteractionMixin,
    rotated_contains,
)
from atboffice.modules.spreadsheet.views.object_painting import (
    child_rect,
    fill_brush,
    paint_form_control,
    paint_geometry,
    paint_image,
    paint_slicer,
)
from atboffice.platform.cursors import get_safe_cursor

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.sheet_model import (
        SheetDataModel,
        SheetGeometry,
    )


logger = logging.getLogger(__name__)


#: DrawingML's default text margins (bodyPr lIns/tIns/rIns/bIns: 0.1in, 0.05in) in sheet px.
DEFAULT_TEXT_INSETS = (9.6, 4.8, 9.6, 4.8)


def shape_text_font(obj: FloatingObject, dpi: float = 96.0) -> QFont:
    """The font of a shape's text, sized in sheet pixels (96 dpi) whatever the screen DPI.

    Rows, columns and shapes are laid out in 96-dpi sheet pixels; a point size taken at a
    higher screen DPI would draw the text larger than its box (#780).
    """
    font = QFont(obj.font_family)
    font.setPointSizeF(max(6.0, float(obj.font_size or 11)) * 96.0 / float(dpi or 96))
    font.setBold(bool(obj.text_bold))
    font.setItalic(bool(obj.text_italic))
    return font


def shape_text_rect(obj: FloatingObject, rect: QRect | QRectF, font: QFont) -> QRectF:
    """The rectangle a shape's text is laid out in: the box less its text margins.

    A one-line label the box was sized for in Office stays on one line when the face
    drawn here is a little wider than the author's: it may run into the side margins
    before it wraps (#780).
    """
    box = QRectF(rect)
    insets = obj.text_insets if obj.text_insets is not None else DEFAULT_TEXT_INSETS
    text_rect = box.adjusted(insets[0], insets[1], -insets[2], -insets[3])
    if text_rect.width() <= 0 or text_rect.height() <= 0:
        return box
    if getattr(obj, "text_wrap", True) and obj.text and "\n" not in obj.text:
        natural = QFontMetricsF(font).horizontalAdvance(obj.text)
        if text_rect.width() < natural <= box.width():
            text_rect = QRectF(box.left(), text_rect.top(), box.width(), text_rect.height())
    return text_rect


class HandleType(Enum):
    """Selection bounding box resize handle types."""

    NONE = 0
    NW = 1
    N = 2
    NE = 3
    E = 4
    SE = 5
    S = 6
    SW = 7
    W = 8
    BODY = 9
    ROTATE = 10


def object_to_rect(
    obj: FloatingObject,
    geometry: SheetGeometry,
    scroll_x: int = 0,
    scroll_y: int = 0,
    row_header_width: int = 46,
    col_header_height: int = 22,
    freeze_rows: int = 0,
    freeze_cols: int = 0,
) -> QRect:
    """Calculate widget viewport bounding rectangle for a floating object."""
    if not obj.anchor_resolved:
        # Imported twoCellAnchor with editAs oneCell/absolute: derive the frame from
        # its cells once, then keep it fixed (absolute) or sized (oneCell).
        sx1 = geometry.col_pos(obj.from_point.col) + obj.from_point.col_off
        sy1 = geometry.row_pos(obj.from_point.row) + obj.from_point.row_off
        sx2 = geometry.col_pos(obj.to_point.col) + obj.to_point.col_off
        sy2 = geometry.row_pos(obj.to_point.row) + obj.to_point.row_off
        obj.abs_rect = (
            int(min(sx1, sx2)),
            int(min(sy1, sy2)),
            int(max(4, abs(sx2 - sx1))),
            int(max(4, abs(sy2 - sy1))),
        )
        obj.anchor_resolved = True

    eff_sx = 0 if (freeze_cols > 0 and obj.from_point.col < freeze_cols) else scroll_x
    eff_sy = 0 if (freeze_rows > 0 and obj.from_point.row < freeze_rows) else scroll_y

    if obj.anchor_type == AnchorType.TWO_CELL:
        # Sheet relative X and Y
        x1 = geometry.col_pos(obj.from_point.col) + obj.from_point.col_off
        y1 = geometry.row_pos(obj.from_point.row) + obj.from_point.row_off
        x2 = geometry.col_pos(obj.to_point.col) + obj.to_point.col_off
        y2 = geometry.row_pos(obj.to_point.row) + obj.to_point.row_off

        # Normalize in case coordinates were reversed during drag
        min_x, max_x = min(x1, x2), max(x1, x2)
        min_y, max_y = min(y1, y2), max(y1, y2)

        vx = row_header_width + min_x - eff_sx
        vy = col_header_height + min_y - eff_sy
        vw = max(4, max_x - min_x)
        vh = max(4, max_y - min_y)
        return QRect(int(vx), int(vy), int(vw), int(vh))

    elif obj.anchor_type == AnchorType.ONE_CELL:
        x1 = geometry.col_pos(obj.from_point.col) + obj.from_point.col_off
        y1 = geometry.row_pos(obj.from_point.row) + obj.from_point.row_off
        vx = row_header_width + x1 - eff_sx
        vy = col_header_height + y1 - eff_sy
        _, _, w, h = obj.abs_rect
        return QRect(int(vx), int(vy), int(max(4, w)), int(max(4, h)))

    else:  # ABSOLUTE
        x, y, w, h = obj.abs_rect
        vx = row_header_width + x - scroll_x
        vy = col_header_height + y - scroll_y
        return QRect(int(vx), int(vy), int(max(4, w)), int(max(4, h)))


def rect_to_anchor(
    rect: QRect,
    geometry: SheetGeometry,
    scroll_x: int = 0,
    scroll_y: int = 0,
    row_header_width: int = 46,
    col_header_height: int = 22,
) -> tuple[CellAnchorPoint, CellAnchorPoint]:
    """Convert widget viewport bounding rectangle into start and end CellAnchorPoints."""
    # Convert widget viewport position back to sheet-relative pixels
    sheet_x1 = max(0, rect.x() - row_header_width + scroll_x)
    sheet_y1 = max(0, rect.y() - col_header_height + scroll_y)
    sheet_x2 = max(sheet_x1 + 4, sheet_x1 + rect.width())
    sheet_y2 = max(sheet_y1 + 4, sheet_y1 + rect.height())

    # Map start position
    c1 = geometry.find_col_at(sheet_x1)
    col_x1 = geometry.col_pos(c1)
    off_c1 = max(0, sheet_x1 - col_x1)

    r1 = geometry.find_row_at(sheet_y1)
    row_y1 = geometry.row_pos(r1)
    off_r1 = max(0, sheet_y1 - row_y1)

    # Map end position
    c2 = geometry.find_col_at(sheet_x2)
    col_x2 = geometry.col_pos(c2)
    off_c2 = max(0, sheet_x2 - col_x2)

    r2 = geometry.find_row_at(sheet_y2)
    row_y2 = geometry.row_pos(r2)
    off_r2 = max(0, sheet_y2 - row_y2)

    from_point = CellAnchorPoint(col=c1, col_off=off_c1, row=r1, row_off=off_r1)
    to_point = CellAnchorPoint(col=c2, col_off=off_c2, row=r2, row_off=off_r2)
    return from_point, to_point


def object_sheet_rect(obj: FloatingObject, geometry: SheetGeometry) -> tuple[int, int, int, int]:
    """The object's frame (x, y, w, h) in sheet pixels, whatever its anchor type."""
    if obj.anchor_type == AnchorType.ABSOLUTE:
        x, y, w, h = obj.abs_rect
        return (int(x), int(y), int(w), int(h))
    x1 = geometry.col_pos(obj.from_point.col) + obj.from_point.col_off
    y1 = geometry.row_pos(obj.from_point.row) + obj.from_point.row_off
    if obj.anchor_type == AnchorType.ONE_CELL:
        return (int(x1), int(y1), int(obj.abs_rect[2]), int(obj.abs_rect[3]))
    x2 = geometry.col_pos(obj.to_point.col) + obj.to_point.col_off
    y2 = geometry.row_pos(obj.to_point.row) + obj.to_point.row_off
    return (int(min(x1, x2)), int(min(y1, y2)), int(abs(x2 - x1)), int(abs(y2 - y1)))


def _sheet_point(geometry: SheetGeometry, x: int, y: int) -> CellAnchorPoint:
    c = geometry.find_col_at(x)
    r = geometry.find_row_at(y)
    return CellAnchorPoint(
        col=c,
        col_off=max(0, x - geometry.col_pos(c)),
        row=r,
        row_off=max(0, y - geometry.row_pos(r)),
    )


def set_object_sheet_rect(
    obj: FloatingObject, geometry: SheetGeometry, x: int, y: int, w: int, h: int
) -> None:
    """Place the object at sheet pixels (x, y, w, h), keeping anchors and abs_rect in step.

    All three representations stay consistent, so changing the anchor type later
    (Format Object > Properties) never moves the object.
    """
    x, y, w, h = max(0, int(x)), max(0, int(y)), max(4, int(w)), max(4, int(h))
    obj.from_point = _sheet_point(geometry, x, y)
    obj.to_point = _sheet_point(geometry, x + w, y + h)
    obj.abs_rect = (x, y, w, h)
    obj.anchor_resolved = True


class _ObjectTextEditor(QPlainTextEdit):
    """In-place text editor shown over a shape while its text is edited."""

    finished = Signal(bool)  # True: keep the text, False: cancel

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.Box)
        self._done = False

    def _finish(self, commit: bool) -> None:
        if not self._done:
            self._done = True
            self.finished.emit(commit)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._finish(False)
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self._finish(True)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: Any) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self._finish(True)


class SpreadsheetObjectLayer(ObjectInteractionMixin, QWidget):
    """Transparent interactive canvas overlay rendering and managing floating objects."""

    object_selected = Signal(object)
    object_modified = Signal(object)
    insert_drawn = Signal(str, str, QRect)

    HANDLE_SIZE: int = 8
    HANDLE_HALF: int = 4

    def __init__(
        self,
        model: SheetDataModel | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.model: SheetDataModel | None = model
        self.internal_objects: list[FloatingObject] = []
        if model is not None and hasattr(model, "drawings"):
            self.internal_objects = model.drawings

        self.selected_object: FloatingObject | None = None
        self.extra_selected: list[FloatingObject] = []
        self._insert_end: QPoint | None = None
        self._clipboard_object: FloatingObject | None = None

        # Coordinate mapper properties
        self.row_header_width: int = 46
        self.col_header_height: int = 22
        self.scroll_x: int = 0
        self.scroll_y: int = 0
        # View zoom of the owning grid; object geometry is in unzoomed grid
        # pixels, scaled when painting and un-scaled for mouse input.
        self.zoom: float = 1.0

        # Mouse interaction drag state
        self._drag_mode: HandleType = HandleType.NONE
        self._drag_start_pos: QPoint | None = None
        self._drag_start_rect: QRect | None = None
        self._drag_start_snapshot: list[FloatingObject] | None = None

        self.setMouseTracking(True)
        # Never take focus on its own: the layer covers the whole grid viewport, so
        # click focus would trap every keystroke meant for the grid. Focus is given
        # explicitly when a floating object is selected (see mousePressEvent).
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Transparent background for non-object regions
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

    @property
    def objects(self) -> list[FloatingObject]:
        """Return all floating objects sorted by z_index."""
        if self.model is not None and hasattr(self.model, "drawings"):
            self.internal_objects = self.model.drawings
        self.internal_objects.sort(key=lambda o: o.z_index)
        return self.internal_objects

    def set_model(self, model: SheetDataModel | None) -> None:
        """Bind a new SheetDataModel to the object layer."""
        self.model = model
        self.selected_object = None
        if model is not None:
            if not hasattr(model, "drawings"):
                model.drawings = []
            self.internal_objects = model.drawings
        else:
            self.internal_objects = []
        self.update()

    def set_scroll_offset(self, scroll_x: int, scroll_y: int) -> None:
        """Update viewport scroll offsets and repaint."""
        self.scroll_x = scroll_x
        self.scroll_y = scroll_y
        self.update()

    def set_zoom(self, zoom: float) -> None:
        """Set the view zoom factor (1.0 = 100%) and repaint."""
        self.zoom = zoom if zoom > 0 else 1.0
        self.update()

    def _grid_pos(self, pos: QPoint) -> QPoint:
        """Map a widget-pixel point to unzoomed grid coordinates."""
        z = self.zoom
        if z == 1.0:
            return QPoint(pos)
        return QPoint(math.floor(pos.x() / z), math.floor(pos.y() / z))

    def set_header_dimensions(self, row_header_w: int, col_header_h: int) -> None:
        """Update header dimensions and repaint."""
        self.row_header_width = row_header_w
        self.col_header_height = col_header_h
        self.update()

    def retranslate_ui(self) -> None:
        """Update UI localized text and trigger repaint."""
        self.update()

    def add_object(self, obj: FloatingObject) -> None:
        """Add a floating object to the active sheet."""
        if self.model is not None and hasattr(self.model, "drawings"):
            if obj not in self.model.drawings:
                self.model.drawings.append(obj)
            self.internal_objects = self.model.drawings
        else:
            if obj not in self.internal_objects:
                self.internal_objects.append(obj)
        self.update()

    def remove_object(self, obj: FloatingObject) -> None:
        """Remove a floating object from the active sheet."""
        if self.selected_object is obj:
            self.selected_object = None
            self.object_selected.emit(None)

        if self.model is not None and hasattr(self.model, "drawings"):
            if obj in self.model.drawings:
                self.model.drawings.remove(obj)
        if obj in self.internal_objects:
            self.internal_objects.remove(obj)
        self.update()

    @property
    def selected_objects(self) -> list[FloatingObject]:
        """Every selected object: the primary one first, then those added with Shift/Ctrl."""
        extra = [o for o in getattr(self, "extra_selected", []) if o is not self.selected_object]
        return ([self.selected_object] if self.selected_object is not None else []) + extra

    def add_to_selection(self, obj: FloatingObject) -> None:
        """Shift/Ctrl+click: add ``obj`` to the selection (or remove it again)."""
        extra: list[FloatingObject] = getattr(self, "extra_selected", [])
        if self.selected_object is None:
            self.select_object(obj)
            return
        if obj is self.selected_object:
            return
        if obj in extra:
            extra.remove(obj)
        else:
            extra.append(obj)
        self.extra_selected = extra
        self.object_selected.emit(self.selected_object)  # selection-dependent commands
        self.update()

    def select_object(self, obj: FloatingObject | None) -> None:
        """Set the currently selected floating object (a single selection)."""
        self.extra_selected = []
        if self.selected_object is not obj:
            self.selected_object = obj
            self.object_selected.emit(obj)
            self.update()

    def get_object_rect(self, obj: FloatingObject) -> QRect:
        """Calculate QRect for given object using current geometry and scroll offsets."""
        geom = self.model.geometry if self.model is not None else None
        if geom is None:
            # Fallback geometry if none bound
            from atboffice.modules.spreadsheet.models.sheet_model import SheetGeometry

            geom = SheetGeometry()

        return object_to_rect(
            obj=obj,
            geometry=geom,
            scroll_x=self.scroll_x,
            scroll_y=self.scroll_y,
            row_header_width=self.row_header_width,
            col_header_height=self.col_header_height,
            freeze_rows=getattr(self.model, "freeze_rows", 0) if self.model else 0,
            freeze_cols=getattr(self.model, "freeze_cols", 0) if self.model else 0,
        )

    def _get_handles(self, rect: QRect) -> dict[HandleType, QRect]:
        """Compute 8 control handle bounding boxes for a selected rectangle."""
        sz = self.HANDLE_SIZE
        half = self.HANDLE_HALF

        x1, y1 = rect.left(), rect.top()
        x2, y2 = rect.right(), rect.bottom()
        xc = rect.center().x()
        yc = rect.center().y()

        return {
            HandleType.NW: QRect(x1 - half, y1 - half, sz, sz),
            HandleType.N: QRect(xc - half, y1 - half, sz, sz),
            HandleType.NE: QRect(x2 - half, y1 - half, sz, sz),
            HandleType.E: QRect(x2 - half, yc - half, sz, sz),
            HandleType.SE: QRect(x2 - half, y2 - half, sz, sz),
            HandleType.S: QRect(xc - half, y2 - half, sz, sz),
            HandleType.SW: QRect(x1 - half, y2 - half, sz, sz),
            HandleType.W: QRect(x1 - half, yc - half, sz, sz),
            # Green rotation knob above the top edge
            HandleType.ROTATE: QRect(xc - half, y1 - 20 - half, sz, sz),
        }

    def hit_test(self, x: int, y: int) -> tuple[FloatingObject | None, HandleType]:
        """Hit test mouse position (x, y) against handles and object bodies."""
        pt = QPoint(x, y)

        # 1. If an object is selected, test its handles first
        if self.selected_object is not None:
            rect = self.get_object_rect(self.selected_object)
            handles = self._get_handles(rect)
            for handle_type, handle_rect in handles.items():
                if handle_rect.contains(pt):
                    return self.selected_object, handle_type

        # 2. Test object bodies in reverse Z-order (topmost painted object first)
        for obj in reversed(self.objects):
            rect = self.get_object_rect(obj)
            if rotated_contains(rect, obj.rotation, pt.x(), pt.y()):
                return obj, HandleType.BODY

        return None, HandleType.NONE

    # Z-Order Operations
    def bring_to_front(self, obj: FloatingObject) -> None:
        """Move object to the topmost Z-index position."""
        objs = self.objects
        if not objs or obj not in objs:
            return
        before = copy.deepcopy(getattr(self.model, "drawings", []))
        objs.remove(obj)
        objs.append(obj)
        for i, o in enumerate(objs):
            o.z_index = i
        self._record_layer_snapshot(before, "调整对象叠放次序")
        self.update()

    def send_to_back(self, obj: FloatingObject) -> None:
        """Move object to the bottommost Z-index position."""
        objs = self.objects
        if not objs or obj not in objs:
            return
        before = copy.deepcopy(getattr(self.model, "drawings", []))
        objs.remove(obj)
        objs.insert(0, obj)
        for i, o in enumerate(objs):
            o.z_index = i
        self._record_layer_snapshot(before, "调整对象叠放次序")
        self.update()

    def bring_forward(self, obj: FloatingObject) -> None:
        """Move object forward by one Z-index position."""
        objs = self.objects
        if not objs or obj not in objs:
            return
        idx = objs.index(obj)
        if idx < len(objs) - 1:
            before = copy.deepcopy(getattr(self.model, "drawings", []))
            objs[idx], objs[idx + 1] = objs[idx + 1], objs[idx]
            for i, o in enumerate(objs):
                o.z_index = i
            self._record_layer_snapshot(before, "调整对象叠放次序")
            self.update()

    def send_backward(self, obj: FloatingObject) -> None:
        """Move object backward by one Z-index position."""
        objs = self.objects
        if not objs or obj not in objs:
            return
        idx = objs.index(obj)
        if idx > 0:
            before = copy.deepcopy(getattr(self.model, "drawings", []))
            objs[idx], objs[idx - 1] = objs[idx - 1], objs[idx]
            for i, o in enumerate(objs):
                o.z_index = i
            self._record_layer_snapshot(before, "调整对象叠放次序")
            self.update()

    # Clipboard & Editing
    def copy_selected(self) -> None:
        """Copy the selected floating object to clipboard."""
        if self.selected_object is not None:
            self._clipboard_object = self.selected_object.clone()
            self._clipboard_cut = False

    def cut_selected(self) -> bool:
        """Cut: copy the selected object, then delete it (one undo step)."""
        if self.selected_object is None:
            return False
        self.copy_selected()
        self._clipboard_cut = True
        before = copy.deepcopy(getattr(self.model, "drawings", []))
        target = self.selected_object
        self.remove_object(target)
        self._record_layer_snapshot(before, "剪切对象")
        self.object_modified.emit(target)
        return True

    @property
    def has_clipboard_object(self) -> bool:
        return self._clipboard_object is not None

    def clear_clipboard(self) -> None:
        self._clipboard_object = None

    def paste(self) -> FloatingObject | None:
        """Paste clipboard object onto the active sheet with a slight offset."""
        if self._clipboard_object is None:
            return None

        pasted = self._clipboard_object.clone()
        max_id = max([o.id for o in self.objects], default=0)
        pasted.id = max_id + 1
        if getattr(self, "_clipboard_cut", False):
            # The first paste after Cut puts the object back where it was.
            self._clipboard_cut = False
        else:
            pasted.name = f"{pasted.name} (Copy)"
            # Shift slightly so the copy does not hide the original
            pasted.from_point.col += 1
            pasted.from_point.row += 1
            pasted.to_point.col += 1
            pasted.to_point.row += 1
            if pasted.anchor_type == AnchorType.ABSOLUTE:
                x, y, w, h = pasted.abs_rect
                pasted.abs_rect = (x + 20, y + 20, w, h)
        pasted.z_index = len(self.objects)

        before = copy.deepcopy(getattr(self.model, "drawings", []))
        self.add_object(pasted)
        self.select_object(pasted)
        self._record_layer_snapshot(before, "粘贴对象")
        self.object_modified.emit(pasted)
        return pasted

    def _record_layer_snapshot(self, before: list[FloatingObject], label: str) -> None:
        sheet = self.model
        win = self.window()
        svc = win.undo_service() if hasattr(win, "undo_service") else None
        if sheet is None or svc is None or not svc.is_recording:
            return
        after = copy.deepcopy(getattr(sheet, "drawings", []))
        if len(after) == len(before) and repr(after) == repr(before):
            return

        def _restore(snap: list[FloatingObject]) -> None:
            sheet.drawings = copy.deepcopy(snap)
            if self.model is sheet:
                self.set_model(sheet)
            grid = self._owner_grid()
            if grid is not None:
                grid.viewport().update()

        svc.record(
            safe_tr(label),
            lambda s=before: _restore(s),
            lambda s=after: _restore(s),
        )
        if hasattr(win, "set_modified"):
            win.set_modified(True)

    def delete_selected(self) -> bool:
        """Delete every selected object (one undo step)."""
        targets = self.selected_objects
        if not targets:
            return False
        before = copy.deepcopy(getattr(self.model, "drawings", []))
        for target in targets:
            self.remove_object(target)
        self.extra_selected = []
        self._record_layer_snapshot(before, "删除对象")
        for target in targets:
            self.object_modified.emit(target)
        return True

    @staticmethod
    def _pre_rotation_rect(obj: FloatingObject, rect: QRect) -> QRect:
        """Recover pre-rotation frame when a twoCellAnchor stores the post-rotation AABB."""
        if not obj.rotation or obj.anchor_type != AnchorType.TWO_CELL or obj.xfrm_size is None:
            return rect
        pw, ph = obj.xfrm_size
        if pw <= 0 and ph <= 0:
            return rect
        rad = math.radians(obj.rotation)
        cos_a = abs(math.cos(rad))
        sin_a = abs(math.sin(rad))
        exp_w = pw * cos_a + ph * sin_a
        exp_h = pw * sin_a + ph * cos_a
        if exp_w <= 0 or exp_h <= 0:
            return rect
        if pw <= 0:
            w_pre = 0
            h_pre = max(1, round(rect.width() / sin_a if sin_a >= cos_a else rect.height() / cos_a))
        elif ph <= 0:
            h_pre = 0
            w_pre = max(1, round(rect.height() / sin_a if sin_a >= cos_a else rect.width() / cos_a))
        elif cos_a < 1e-3:
            w_pre = max(1, rect.height())
            h_pre = max(1, rect.width())
        elif sin_a < 1e-3:
            w_pre = max(1, rect.width())
            h_pre = max(1, rect.height())
        else:
            scale = min(rect.width() / exp_w, rect.height() / exp_h)
            w_pre = max(1, round(pw * scale))
            h_pre = max(1, round(ph * scale))
        c = QRectF(rect).center()
        return QRect(round(c.x() - w_pre / 2.0), round(c.y() - h_pre / 2.0), w_pre, h_pre)

    # Painting
    @guard_qt_event("spreadsheet_object_layer", "paint")
    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            z = self.zoom
            if z != 1.0:
                painter.scale(z, z)
            visible = QRect(0, 0, math.ceil(self.width() / z), math.ceil(self.height() / z))
            cells = self._cell_area(visible)

            # Draw objects sorted by Z-index
            for obj in self.objects:
                rect = self.get_object_rect(obj)
                # Only draw if intersects visible widget region
                margin = max(rect.width(), rect.height()) if obj.rotation else 0
                if not rect.adjusted(-margin, -margin, margin, margin).intersects(visible):
                    continue
                # Objects never paint over the row and column headers, and those in the
                # scrolling part never over frozen rows or columns, as in Excel.
                painter.setClipRect(self._object_clip(obj, cells))
                if obj.rotation:
                    paint_rect = self._pre_rotation_rect(obj, rect)
                    painter.save()
                    c = QRectF(rect).center()
                    painter.translate(c)
                    painter.rotate(obj.rotation)
                    painter.translate(-c)
                    self._paint_object(
                        painter,
                        obj,
                        paint_rect,
                        draw_text=not obj.text_upright,
                    )
                    painter.restore()
                    if obj.text_upright and obj.text:
                        self._paint_object_text(painter, obj, rect)
                else:
                    self._paint_object(painter, obj, rect)

            # Form controls from the file sit above the drawings, as in Excel
            for ctrl in getattr(self.model, "form_controls", None) or []:
                rect = self.get_object_rect(ctrl)
                if rect.intersects(visible):
                    painter.setClipRect(self._object_clip(ctrl, cells))
                    paint_form_control(painter, ctrl, rect)
            painter.setClipRect(cells)

            # Draw selection adornments if an object is selected
            for sel in self.selected_objects:
                self._paint_selection(painter, self.get_object_rect(sel))
            if self._insert_start is not None and self._insert_end is not None:
                painter.setPen(QPen(QColor(33, 115, 70), 1.0, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRect(self._insert_start, self._insert_end).normalized())
        finally:
            painter.end()

    def _cell_area(self, visible: QRect) -> QRect:
        """The part of the layer that shows cells: right of the row and below the column headers."""
        rhw, chh = self.row_header_width, self.col_header_height
        return QRect(rhw, chh, max(0, visible.width() - rhw), max(0, visible.height() - chh))

    def _object_clip(self, obj: Any, cells: QRect) -> QRect:
        """Where ``obj`` may paint: the cell area, less the frozen panes it scrolls under."""
        model = self.model
        fr = int(getattr(model, "freeze_rows", 0) or 0) if model is not None else 0
        fc = int(getattr(model, "freeze_cols", 0) or 0) if model is not None else 0
        geom = getattr(model, "geometry", None)
        if geom is None or (fr <= 0 and fc <= 0):
            return cells
        start = getattr(obj, "from_point", None)
        absolute = getattr(obj, "anchor_type", None) == AnchorType.ABSOLUTE
        left, top = cells.left(), cells.top()
        if fc > 0 and (absolute or start is None or start.col >= fc):
            left += geom.col_pos(fc)
        if fr > 0 and (absolute or start is None or start.row >= fr):
            top += geom.row_pos(fr)
        return QRect(left, top, max(0, cells.right() + 1 - left), max(0, cells.bottom() + 1 - top))

    def _paint_object(
        self,
        painter: QPainter,
        obj: FloatingObject,
        rect: QRect,
        *,
        draw_text: bool = True,
    ) -> None:
        """Render a single floating object on canvas."""
        if obj.kind == "group":
            if obj.glow or obj.shadow:
                from atboffice.modules.spreadsheet.views.object_painting import (
                    group_outline,
                    paint_outer_effects,
                )

                painter.save()
                paint_outer_effects(painter, obj, group_outline(obj, rect))
                painter.restore()
            for sub in sorted(obj.children, key=lambda o: o.z_index):
                sub_rect = child_rect(rect, sub.group_frac)
                if sub.rotation:
                    painter.save()
                    c = QRectF(sub_rect).center()
                    painter.translate(c)
                    painter.rotate(sub.rotation)
                    painter.translate(-c)
                    self._paint_object(painter, sub, sub_rect, draw_text=not sub.text_upright)
                    painter.restore()
                    if sub.text_upright and sub.text:
                        self._paint_object_text(painter, sub, sub_rect)
                else:
                    self._paint_object(painter, sub, sub_rect)
            return

        line_col = QColor(obj.line_color)
        # fill_brush honours no fill, gradients, patterns and transparency.
        brush = fill_brush(obj, QRectF(rect))
        pen = (
            QPen(line_col, max(0.5, obj.line_width))
            if obj.line_visible
            else QPen(Qt.PenStyle.NoPen)
        )
        painter.setPen(pen)
        painter.setBrush(brush)

        if obj.kind == "image":
            paint_image(painter, obj, rect)
        elif obj.geometry and obj.kind != "chart":
            paint_geometry(painter, obj, rect)
        elif obj.kind in ("rect", "textbox"):
            painter.drawRect(rect)
        elif obj.kind == "roundRect":
            painter.drawRoundedRect(rect, 8.0, 8.0)
        elif obj.kind == "oval":
            painter.drawEllipse(rect)
        elif obj.kind in ("line", "arrow"):
            # Flips choose which corners the line joins.
            x1, x2 = (rect.right(), rect.left()) if obj.flip_h else (rect.left(), rect.right())
            y1, y2 = (rect.bottom(), rect.top()) if obj.flip_v else (rect.top(), rect.bottom())
            painter.drawLine(QPoint(x1, y1), QPoint(x2, y2))
            if obj.kind == "arrow":
                sx = -1 if x2 >= x1 else 1
                sy = -1 if y2 >= y1 else 1
                tip = QPoint(x2, y2)
                head = QPolygon([tip, tip + QPoint(8 * sx, 4 * sy), tip + QPoint(4 * sx, 8 * sy)])
                painter.drawPolygon(head)
        elif obj.kind == "slicer":
            paint_slicer(painter, obj, rect)
            return
        elif obj.kind == "chart":
            try:
                from atboffice.modules.presentation.chart.model import ChartData
                from atboffice.modules.presentation.chart.painter import ChartPainter

                if obj.chart_data:
                    cdata = (
                        ChartData.from_dict(obj.chart_data)
                        if isinstance(obj.chart_data, dict)
                        else obj.chart_data
                    )
                else:
                    cdata = ChartData.create_sample()
                ChartPainter.paint_chart(painter, cdata, QRectF(rect))
            except Exception:
                logger.exception("Failed to render chart via ChartPainter, falling back")
                painter.drawRect(rect)
                painter.drawText(
                    rect,
                    int(Qt.AlignmentFlag.AlignCenter),
                    safe_tr("[图表: {0}]", obj.name),
                )

        # Draw textbox or shape text
        if draw_text and obj.text:
            self._paint_object_text(painter, obj, rect)

    @staticmethod
    def _paint_object_text(painter: QPainter, obj: FloatingObject, rect: QRect) -> None:
        """Draw shape/textbox text with alignment, vertical anchor, insets, and vert mode."""
        painter.save()
        try:
            text_col = QColor(obj.text_color)
            painter.setPen(QPen(text_col))
            # Sheet pixels are 96 dpi: size the text in pixels, as the grid sizes rows and
            # columns, so a screen at another DPI does not enlarge it relative to its box.
            device = painter.device()
            font = shape_text_font(obj, device.logicalDpiY() if device is not None else 96)
            painter.setFont(font)
            text_rect = shape_text_rect(obj, rect, font)
            h_align = {
                "center": Qt.AlignmentFlag.AlignHCenter,
                "right": Qt.AlignmentFlag.AlignRight,
            }.get(obj.text_align, Qt.AlignmentFlag.AlignLeft)
            v_align = {
                "center": Qt.AlignmentFlag.AlignVCenter,
                "bottom": Qt.AlignmentFlag.AlignBottom,
            }.get(getattr(obj, "text_valign", "top"), Qt.AlignmentFlag.AlignTop)
            flags = int(h_align) | int(v_align)
            if getattr(obj, "text_wrap", True):
                flags |= int(Qt.TextFlag.TextWordWrap)
            else:
                # wrap="none": the box was sized to the text in Office; a slightly wider
                # fallback face must not push the last character onto a hidden line.
                flags |= int(Qt.TextFlag.TextDontClip)

            vert = getattr(obj, "text_vert", "horz") or "horz"
            if vert in ("vert", "eaVert", "vert270"):
                angle = -90.0 if vert == "vert270" else 90.0
                c = QRectF(text_rect).center()
                painter.translate(c)
                painter.rotate(angle)
                swapped = QRectF(
                    -text_rect.height() / 2.0,
                    -text_rect.width() / 2.0,
                    float(text_rect.height()),
                    float(text_rect.width()),
                )
                painter.drawText(swapped, flags, obj.text)
            elif getattr(obj, "text_effects", None):
                from atboffice.modules.spreadsheet.views.object_painting import paint_wordart_text

                paint_wordart_text(painter, obj, text_rect, font, flags)
            else:
                painter.drawText(text_rect, flags, obj.text)
        finally:
            painter.restore()

    def _paint_selection(self, painter: QPainter, rect: QRect) -> None:
        """Render selection rectangle and 8 directional control handles."""
        # Dashed bounding frame
        outline_pen = QPen(QColor(33, 115, 70), 1.5, Qt.PenStyle.DashLine)  # Excel green accent
        painter.setPen(outline_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

        # 8 Square handles
        handle_pen = QPen(QColor(33, 115, 70), 1.0)
        handle_brush = QBrush(QColor(255, 255, 255))
        painter.setPen(handle_pen)
        painter.setBrush(handle_brush)

        handles = self._get_handles(rect)
        for kind, handle_rect in handles.items():
            if kind == HandleType.ROTATE:
                painter.drawLine(QPoint(rect.center().x(), rect.top()), handle_rect.center())
                painter.setBrush(QBrush(QColor(33, 115, 70)))
                painter.drawEllipse(handle_rect)
                painter.setBrush(handle_brush)
            else:
                painter.drawRect(handle_rect)

    # Mouse & Keyboard Events
    @guard_qt_event("spreadsheet_object_layer", "mouse_press")
    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = self._grid_pos(event.pos())
        if event.button() == Qt.MouseButton.LeftButton and self.pending_insert is not None:
            self.begin_insert_drag(pos)
            self._insert_end = QPoint(pos)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            hit_obj, handle = self.hit_test(pos.x(), pos.y())
            multi = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
            if hit_obj is not None and event.modifiers() & multi:
                self.add_to_selection(hit_obj)
                event.accept()
                return
            if hit_obj is not None:
                if hit_obj not in self.selected_objects:
                    self.select_object(hit_obj)
                elif hit_obj is not self.selected_object:
                    # Dragging another member of a multi-selection: it leads the drag.
                    extra = [o for o in self.extra_selected if o is not hit_obj]
                    if self.selected_object is not None:
                        extra.insert(0, self.selected_object)
                    self.selected_object = hit_obj
                    self.extra_selected = extra
                    self.object_selected.emit(hit_obj)
                self._drag_mode = handle
                self._drag_start_pos = pos
                self._drag_start_rect = self.get_object_rect(hit_obj)
                self._drag_start_snapshot = copy.deepcopy(getattr(self.model, "drawings", []))
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                event.accept()
                return
            else:
                # Clicked empty grid space: deselect and ignore event so grid viewport handles it
                if self.selected_object is not None:
                    self.select_object(None)
                self._return_focus_to_grid()
                event.ignore()
                super().mousePressEvent(event)
        elif event.button() == Qt.MouseButton.RightButton:
            hit_obj, _ = self.hit_test(pos.x(), pos.y())
            if hit_obj is not None:
                self.select_object(hit_obj)
                event.accept()
                return
            else:
                event.ignore()
                super().mousePressEvent(event)
        else:
            super().mousePressEvent(event)

    @guard_qt_event("spreadsheet_object_layer", "mouse_move")
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._insert_start is not None:
            self._insert_end = self._grid_pos(event.pos())
            self.update()
            event.accept()
            return
        pos = self._grid_pos(event.pos())

        # If currently in a drag operation
        if (
            self._drag_mode != HandleType.NONE
            and self.selected_object is not None
            and self._drag_start_pos is not None
            and self._drag_start_rect is not None
        ):
            dx = pos.x() - self._drag_start_pos.x()
            dy = pos.y() - self._drag_start_pos.y()
            orig = self._drag_start_rect

            if self._drag_mode == HandleType.ROTATE:
                c = QRectF(orig).center()
                ang = math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x())) + 90.0
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    ang = round(ang / 15.0) * 15.0  # Shift snaps to 15 degrees
                self.selected_object.rotation = ang % 360.0
                self.update()
                self.object_modified.emit(self.selected_object)
                event.accept()
                return

            new_x, new_y = orig.x(), orig.y()
            new_w, new_h = orig.width(), orig.height()

            if self._drag_mode == HandleType.BODY:
                new_x += dx
                new_y += dy
            elif self._drag_mode == HandleType.SE:
                new_w = max(10, orig.width() + dx)
                new_h = max(10, orig.height() + dy)
            elif self._drag_mode == HandleType.E:
                new_w = max(10, orig.width() + dx)
            elif self._drag_mode == HandleType.S:
                new_h = max(10, orig.height() + dy)
            elif self._drag_mode == HandleType.NW:
                new_x = min(orig.right() - 10, orig.x() + dx)
                new_y = min(orig.bottom() - 10, orig.y() + dy)
                new_w = orig.right() - new_x
                new_h = orig.bottom() - new_y
            elif self._drag_mode == HandleType.N:
                new_y = min(orig.bottom() - 10, orig.y() + dy)
                new_h = orig.bottom() - new_y
            elif self._drag_mode == HandleType.W:
                new_x = min(orig.right() - 10, orig.x() + dx)
                new_w = orig.right() - new_x
            elif self._drag_mode == HandleType.NE:
                new_y = min(orig.bottom() - 10, orig.y() + dy)
                new_w = max(10, orig.width() + dx)
                new_h = orig.bottom() - new_y
            elif self._drag_mode == HandleType.SW:
                new_x = min(orig.right() - 10, orig.x() + dx)
                new_w = orig.right() - new_x
                new_h = max(10, orig.height() + dy)

            new_rect = QRect(int(new_x), int(new_y), int(new_w), int(new_h))

            # Viewport -> sheet pixels (ABSOLUTE objects store sheet pixels too).
            if self.model is not None:
                set_object_sheet_rect(
                    self.selected_object,
                    self.model.geometry,
                    new_rect.x() - self.row_header_width + self.scroll_x,
                    new_rect.y() - self.col_header_height + self.scroll_y,
                    new_rect.width(),
                    new_rect.height(),
                )

            self.update()
            self.object_modified.emit(self.selected_object)
            event.accept()
            return

        # Update mouse cursor based on hover target
        _, handle = self.hit_test(pos.x(), pos.y())
        if handle == HandleType.ROTATE:
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif handle in (HandleType.NW, HandleType.SE):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif handle in (HandleType.NE, HandleType.SW):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif handle in (HandleType.N, HandleType.S):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif handle in (HandleType.W, HandleType.E):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif handle == HandleType.BODY:
            self.setCursor(get_safe_cursor(Qt.CursorShape.SizeAllCursor))
        else:
            self.unsetCursor()

        event.ignore()
        super().mouseMoveEvent(event)

    @guard_qt_event("spreadsheet_object_layer", "mouse_release")
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._insert_start is not None:
            self.finish_insert_drag(self._grid_pos(event.pos()))
            self._insert_end = None
            self.update()
            event.accept()
            return
        if self._drag_mode != HandleType.NONE:
            before = self._drag_start_snapshot
            self._drag_mode = HandleType.NONE
            self._drag_start_pos = None
            self._drag_start_rect = None
            self._drag_start_snapshot = None
            if before is not None:
                self._record_layer_snapshot(before, "调整对象")
            if self.selected_object is not None:
                self.object_modified.emit(self.selected_object)
            event.accept()
            return
        event.ignore()
        super().mouseReleaseEvent(event)

    def _owner_grid(self) -> QWidget | None:
        """Return the grid viewport widget whose viewport hosts this layer."""
        widget = self.parentWidget()
        while widget is not None:
            if getattr(widget, "object_layer", None) is self:
                return widget
            widget = widget.parentWidget()
        return None

    def _return_focus_to_grid(self) -> QWidget | None:
        """Give keyboard focus back to the owning grid if this layer holds it."""
        grid = self._owner_grid()
        if grid is not None and self.hasFocus():
            grid.setFocus(Qt.FocusReason.OtherFocusReason)
        return grid

    @guard_qt_event("spreadsheet_object_layer", "key_press")
    def keyPressEvent(self, event: QKeyEvent) -> None:
        arrows = {
            Qt.Key.Key_Left: (-1, 0),
            Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_Up: (0, -1),
            Qt.Key.Key_Down: (0, 1),
        }
        if self.selected_object is not None and event.key() in arrows:
            self.nudge_selected(*arrows[event.key()])
            event.accept()
            return
        if self.pending_insert is not None and event.key() == Qt.Key.Key_Escape:
            self.pending_insert = None
            event.accept()
            return
        if self.selected_object is not None:
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                if self.delete_selected():
                    event.accept()
                    return
            elif event.matches(QKeySequence.StandardKey.Copy):
                self.copy_selected()
                event.accept()
                return
            elif event.matches(QKeySequence.StandardKey.Cut):
                self.cut_selected()
                self._return_focus_to_grid()
                event.accept()
                return
            elif event.matches(QKeySequence.StandardKey.Paste):
                if self.paste() is not None:
                    event.accept()
                    return
            elif event.key() == Qt.Key.Key_Escape:
                self.select_object(None)
                self._return_focus_to_grid()
                event.accept()
                return

        # Anything the layer does not handle belongs to the grid (typing, navigation,
        # cell copy/paste): hand focus back and forward the keystroke.
        grid = self._return_focus_to_grid()
        if grid is not None:
            QCoreApplication.sendEvent(grid, event)
            return
        super().keyPressEvent(event)

    @guard_qt_event("spreadsheet_object_layer", "context_menu")
    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        grid_pos = self._grid_pos(event.pos())
        hit_obj, _ = self.hit_test(grid_pos.x(), grid_pos.y())
        if hit_obj is not None:
            self.select_object(hit_obj)
        else:
            event.ignore()
            return

        menu = QMenu(self)

        act_cut = menu.addAction(safe_tr("剪切(&T)"))
        act_copy = menu.addAction(safe_tr("复制(&C)"))
        act_paste = menu.addAction(safe_tr("粘贴(&P)"))
        act_delete = menu.addAction(safe_tr("删除(&D)"))
        menu.addSeparator()

        act_chart_type = None
        act_chart_source = None
        act_chart_options = None
        act_edit_text = None

        if hit_obj.kind == "chart":
            act_chart_type = menu.addAction(safe_tr("图表类型(&Y)..."))
            act_chart_source = menu.addAction(safe_tr("源数据(&S)..."))
            act_chart_options = menu.addAction(safe_tr("图表选项(&O)..."))
            menu.addSeparator()
        elif hit_obj.kind in ("rect", "roundRect", "oval", "textbox", "shape"):
            act_edit_text = menu.addAction(safe_tr("编辑文字(&X)"))
            menu.addSeparator()

        order_menu = menu.addMenu(safe_tr("叠放次序(&R)"))
        act_front = order_menu.addAction(safe_tr("置于顶层(&T)"))
        act_back = order_menu.addAction(safe_tr("置于底层(&K)"))
        act_forward = order_menu.addAction(safe_tr("上移一层(&F)"))
        act_backward = order_menu.addAction(safe_tr("下移一层(&B)"))
        menu.addSeparator()

        act_format = menu.addAction(safe_tr("设置对象格式(&O)..."))

        has_sel = self.selected_object is not None
        act_cut.setEnabled(has_sel)
        act_copy.setEnabled(has_sel)
        act_delete.setEnabled(has_sel)
        act_front.setEnabled(has_sel)
        act_forward.setEnabled(has_sel)
        act_backward.setEnabled(has_sel)
        act_back.setEnabled(has_sel)
        act_format.setEnabled(has_sel)
        act_paste.setEnabled(self._clipboard_object is not None)

        action = menu.exec(event.globalPos())
        if not action:
            return

        sel = self.selected_object
        if action == act_paste:
            self.paste()
            return

        if not sel:
            return

        if action == act_cut:
            self.run_context_command("cut")
        elif action == act_copy:
            self.copy_selected()
        elif action == act_delete:
            self.delete_selected()
        elif act_chart_type is not None and action == act_chart_type:
            self.open_chart_type_dialog(sel)
        elif act_chart_source is not None and action == act_chart_source:
            self.open_chart_source_dialog(sel)
        elif act_chart_options is not None and action == act_chart_options:
            self.open_chart_options_dialog(sel)
        elif act_edit_text is not None and action == act_edit_text:
            self.start_text_editing(sel)
        elif action == act_front:
            self.bring_to_front(sel)
        elif action == act_forward:
            self.bring_forward(sel)
        elif action == act_backward:
            self.send_backward(sel)
        elif action == act_back:
            self.send_to_back(sel)
        elif action == act_format:
            self.open_format_dialog(sel)

    TEXT_KINDS = ("rect", "roundRect", "oval", "textbox", "shape")

    def start_text_editing(self, obj: FloatingObject | None = None) -> bool:
        """Edit the text of a shape or text box in place, over the object.

        Clicking elsewhere (focus out) or Ctrl+Enter keeps the text; Esc cancels.
        The change is one undo step.
        """
        target = obj or self.selected_object
        if target is None or (target.kind not in self.TEXT_KINDS and not target.geometry):
            return False
        if target.kind in ("chart", "image", "group", "line", "arrow"):
            return False
        self.finish_text_editing(commit=True)
        z = self.zoom
        rect = self.get_object_rect(target)
        editor = _ObjectTextEditor(self)
        editor.setPlainText(target.text or "")
        font = QFont(target.font_family, max(6, target.font_size))
        if z != 1.0:
            font.setPointSizeF(font.pointSizeF() * z)
        editor.setFont(font)
        editor.setGeometry(
            QRect(
                round(rect.x() * z),
                round(rect.y() * z),
                round(rect.width() * z),
                round(rect.height() * z),
            )
        )
        editor.finished.connect(self.finish_text_editing)
        self._text_editor = editor
        self._text_target = target
        editor.show()
        editor.setFocus()
        editor.moveCursor(QTextCursor.MoveOperation.End)
        return True

    @property
    def is_editing_text(self) -> bool:
        return getattr(self, "_text_editor", None) is not None

    def finish_text_editing(self, commit: bool = True) -> None:
        editor = getattr(self, "_text_editor", None)
        target = getattr(self, "_text_target", None)
        if editor is None or target is None:
            return
        self._text_editor = None
        self._text_target = None
        new_text = editor.toPlainText()
        editor.hide()
        editor.deleteLater()
        if commit and new_text != (target.text or ""):
            before = copy.deepcopy(getattr(self.model, "drawings", []))
            idx = next((i for i, o in enumerate(before) if o.id == target.id), None)
            if idx is not None:
                before[idx].text = target.text
            target.text = new_text
            self._record_layer_snapshot(before, "编辑文字")
            self.mark_dirty()
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = self._grid_pos(event.pos())
        hit, _handle = self.hit_test(pos.x(), pos.y())
        if hit is not None:
            self.select_object(hit)
            if hit.kind == "chart":
                self.open_chart_options_dialog(hit)
            elif not self.start_text_editing(hit):
                self.open_format_dialog(hit)
            event.accept()
            return
        event.ignore()
        super().mouseDoubleClickEvent(event)

    def open_format_dialog(self, obj: FloatingObject | None = None) -> None:
        """Open Format Object dialog for the target floating object."""
        target = obj or self.selected_object
        if target is None:
            return
        from atboffice.modules.spreadsheet.dialogs.format_object_dialog import (
            FormatObjectDialog,
        )

        before = copy.deepcopy(getattr(self.model, "drawings", []))
        geometry = self.model.geometry if self.model is not None else None
        dlg = FormatObjectDialog(target, parent=self, geometry=geometry)
        if dlg.exec():
            self._record_layer_snapshot(before, "设置对象格式")
            self.update()
            self.mark_dirty()

    def _workbook(self) -> Any:
        w: Any = self.parentWidget()
        while w is not None:
            wb = getattr(w, "workbook", None)
            if wb is not None and hasattr(wb, "sheets"):
                return wb
            w = w.parentWidget()
        return None

    def _open_chart_dialog(self, obj: FloatingObject | None = None, step: int = 0) -> bool:
        """Edit the chart in place with the Chart Wizard, starting at ``step``; one undo step."""
        target = obj or self.selected_object
        if target is None or target.kind != "chart":
            return False
        from atboffice.modules.spreadsheet.dialogs.chart_wizard import ChartWizardDialog

        before = copy.deepcopy(getattr(self.model, "drawings", []))
        dlg = ChartWizardDialog(
            sheet_model=self.model,
            workbook_model=self._workbook(),
            parent=self,
            edit_chart=target,
            start_step=step,
        )
        if not dlg.exec():
            return False
        self._record_layer_snapshot(before, safe_tr("更改图表"))
        self.update()
        self.mark_dirty()
        return True

    def open_chart_type_dialog(self, obj: FloatingObject | None = None) -> bool:
        """Chart > Chart Type: change the type of the selected chart."""
        return self._open_chart_dialog(obj, 0)

    def open_chart_source_dialog(self, obj: FloatingObject | None = None) -> bool:
        """Chart > Source Data: change the ranges the chart plots."""
        return self._open_chart_dialog(obj, 1)

    def open_chart_options_dialog(self, obj: FloatingObject | None = None) -> bool:
        """Chart > Chart Options: titles, axes, gridlines, legend, labels, data table."""
        return self._open_chart_dialog(obj, 2)

    def mark_dirty(self) -> None:
        """Mark parent window and document dirty."""
        win = self.window()
        if hasattr(win, "set_modified"):
            win.set_modified(True)
        elif hasattr(win, "is_dirty"):
            win.is_dirty = True
