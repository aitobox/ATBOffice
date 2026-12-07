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
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCoreApplication, QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QFont,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QPolygon,
)
from PySide6.QtWidgets import QMenu, QWidget

from atboffice.core.fault_guard import guard_qt_event
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.views.object_painting import (
    child_rect,
    paint_geometry,
    paint_image,
)
from atboffice.platform.cursors import get_safe_cursor

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.sheet_model import (
        SheetDataModel,
        SheetGeometry,
    )


logger = logging.getLogger(__name__)


class AnchorType(Enum):
    """DrawingML anchor binding mode."""

    TWO_CELL = "twoCell"
    ONE_CELL = "oneCell"
    ABSOLUTE = "absolute"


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


@dataclass
class CellAnchorPoint:
    """Cell anchor coordinate: 0-based column & row plus pixel offsets."""

    col: int = 0
    col_off: int = 0  # pixel offset from column left edge
    row: int = 0
    row_off: int = 0  # pixel offset from row top edge

    def to_dict(self) -> dict[str, int]:
        return {
            "col": self.col,
            "col_off": self.col_off,
            "row": self.row,
            "row_off": self.row_off,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CellAnchorPoint:
        if not data:
            return cls()
        return cls(
            col=int(data.get("col", 0)),
            col_off=int(data.get("col_off", 0)),
            row=int(data.get("row", 0)),
            row_off=int(data.get("row_off", 0)),
        )


@dataclass
class FloatingObject:
    """Floating graphic element anchored over a worksheet."""

    id: int = 1
    name: str = "Shape 1"
    kind: str = "rect"  # "rect", "roundRect", "oval", "arrow", "line", "textbox", "image", "chart"
    anchor_type: AnchorType = AnchorType.TWO_CELL
    from_point: CellAnchorPoint = field(default_factory=CellAnchorPoint)
    to_point: CellAnchorPoint = field(default_factory=CellAnchorPoint)
    abs_rect: tuple[int, int, int, int] = (0, 0, 120, 80)  # (x, y, w, h)
    fill_color: str = "#4F81BD"
    fill_alpha: float = 1.0
    line_color: str = "#385D8A"
    line_width: float = 1.0
    text: str = ""
    text_color: str = "#000000"
    font_size: int = 11
    font_family: str = "Calibri"
    image_data: bytes | None = None
    image_mime: str = "image/png"
    z_index: int = 0
    chart_data: dict[str, Any] | None = None
    # DrawingML shape details (populated by the XLSX reader)
    geometry: str = ""  # preset name ("rightArrow", "ellipse"...) or "custom"
    geometry_adj: dict[str, Any] = field(default_factory=dict)
    custom_path: dict[str, Any] | None = None
    fill_type: str = "solid"  # "solid", "none", "gradient", "pattern"
    gradient_stops: list[tuple[float, str, float]] = field(default_factory=list)
    gradient_angle: float = 0.0
    pattern: str = ""
    pattern_bg: str = "#FFFFFF"
    line_visible: bool = True
    head_end: str = ""
    tail_end: str = ""
    flip_h: bool = False
    flip_v: bool = False
    lock_aspect: bool = False
    # Group shapes: children are laid out in fractions of the parent frame.
    children: list[FloatingObject] = field(default_factory=list)
    group_frac: tuple[float, float, float, float] | None = None
    # False until the layer has derived abs_rect from from/to cells (twoCellAnchor
    # with editAs="oneCell"/"absolute"); the layer caches the result in abs_rect.
    anchor_resolved: bool = True

    def clone(self) -> FloatingObject:
        """Create a deep copy of this floating object."""
        return copy.deepcopy(self)

    def to_dict(self) -> dict[str, Any]:
        """Serialize object metadata to dictionary."""
        d = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "anchor_type": self.anchor_type.value,
            "from_point": self.from_point.to_dict(),
            "to_point": self.to_point.to_dict(),
            "abs_rect": list(self.abs_rect),
            "fill_color": self.fill_color,
            "fill_alpha": self.fill_alpha,
            "line_color": self.line_color,
            "line_width": self.line_width,
            "text": self.text,
            "text_color": self.text_color,
            "font_size": self.font_size,
            "font_family": self.font_family,
            "image_mime": self.image_mime,
            "z_index": self.z_index,
        }
        if self.chart_data is not None:
            d["chart_data"] = self.chart_data
        if self.geometry:
            d["geometry"] = self.geometry
            d["geometry_adj"] = dict(self.geometry_adj)
        if self.custom_path is not None:
            d["custom_path"] = self.custom_path
        if self.fill_type != "solid":
            d["fill_type"] = self.fill_type
            d["gradient_stops"] = [list(s) for s in self.gradient_stops]
            d["gradient_angle"] = self.gradient_angle
            d["pattern"] = self.pattern
            d["pattern_bg"] = self.pattern_bg
        if not self.line_visible:
            d["line_visible"] = False
        for key in ("head_end", "tail_end"):
            if getattr(self, key):
                d[key] = getattr(self, key)
        for key in ("flip_h", "flip_v", "lock_aspect"):
            if getattr(self, key):
                d[key] = True
        if self.children:
            d["children"] = [c.to_dict() for c in self.children]
        if self.group_frac is not None:
            d["group_frac"] = list(self.group_frac)
        if not self.anchor_resolved:
            d["anchor_resolved"] = False
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FloatingObject:
        """Construct FloatingObject from dictionary representation."""
        anchor_type_str = data.get("anchor_type", "twoCell")
        try:
            anchor_type = AnchorType(anchor_type_str)
        except ValueError:
            anchor_type = AnchorType.TWO_CELL

        return cls(
            id=int(data.get("id", 1)),
            name=str(data.get("name", "Shape")),
            kind=str(data.get("kind", "rect")),
            anchor_type=anchor_type,
            from_point=CellAnchorPoint.from_dict(data.get("from_point")),
            to_point=CellAnchorPoint.from_dict(data.get("to_point")),
            abs_rect=tuple(data.get("abs_rect", [0, 0, 120, 80])),  # type: ignore
            fill_color=str(data.get("fill_color", "#4F81BD")),
            fill_alpha=float(data.get("fill_alpha", 1.0)),
            line_color=str(data.get("line_color", "#385D8A")),
            line_width=float(data.get("line_width", 1.0)),
            text=str(data.get("text", "")),
            text_color=str(data.get("text_color", "#000000")),
            font_size=int(data.get("font_size", 11)),
            font_family=str(data.get("font_family", "Calibri")),
            image_mime=str(data.get("image_mime", "image/png")),
            z_index=int(data.get("z_index", 0)),
            chart_data=data.get("chart_data"),
            geometry=str(data.get("geometry", "")),
            geometry_adj=dict(data.get("geometry_adj") or {}),
            custom_path=data.get("custom_path"),
            fill_type=str(data.get("fill_type", "solid")),
            gradient_stops=[
                (float(p), str(c), float(a)) for p, c, a in data.get("gradient_stops") or []
            ],
            gradient_angle=float(data.get("gradient_angle", 0.0)),
            pattern=str(data.get("pattern", "")),
            pattern_bg=str(data.get("pattern_bg", "#FFFFFF")),
            line_visible=bool(data.get("line_visible", True)),
            head_end=str(data.get("head_end", "")),
            tail_end=str(data.get("tail_end", "")),
            flip_h=bool(data.get("flip_h", False)),
            flip_v=bool(data.get("flip_v", False)),
            lock_aspect=bool(data.get("lock_aspect", False)),
            children=[cls.from_dict(c) for c in data.get("children") or []],
            group_frac=tuple(data["group_frac"]) if data.get("group_frac") else None,  # type: ignore
            anchor_resolved=bool(data.get("anchor_resolved", True)),
        )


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


class SpreadsheetObjectLayer(QWidget):
    """Transparent interactive canvas overlay rendering and managing floating objects."""

    object_selected = Signal(object)
    object_modified = Signal(object)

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

    def select_object(self, obj: FloatingObject | None) -> None:
        """Set the currently selected floating object."""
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
            if rect.contains(pt):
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

    def paste(self) -> FloatingObject | None:
        """Paste clipboard object onto the active sheet with a slight offset."""
        if self._clipboard_object is None:
            return None

        pasted = self._clipboard_object.clone()
        max_id = max([o.id for o in self.objects], default=0)
        pasted.id = max_id + 1
        pasted.name = f"{pasted.name} (Copy)"

        # Shift anchor slightly
        pasted.from_point.col += 1
        pasted.from_point.row += 1
        pasted.to_point.col += 1
        pasted.to_point.row += 1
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
        """Delete currently selected object."""
        if self.selected_object is not None:
            before = copy.deepcopy(getattr(self.model, "drawings", []))
            target = self.selected_object
            self.remove_object(target)
            self._record_layer_snapshot(before, "删除对象")
            self.object_modified.emit(target)
            return True
        return False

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

            # Draw objects sorted by Z-index
            for obj in self.objects:
                rect = self.get_object_rect(obj)
                # Only draw if intersects visible widget region
                if not rect.intersects(visible):
                    continue
                self._paint_object(painter, obj, rect)

            # Draw selection adornments if an object is selected
            if self.selected_object is not None:
                sel_rect = self.get_object_rect(self.selected_object)
                self._paint_selection(painter, sel_rect)
        finally:
            painter.end()

    def _paint_object(self, painter: QPainter, obj: FloatingObject, rect: QRect) -> None:
        """Render a single floating object on canvas."""
        if obj.kind == "group":
            for sub in sorted(obj.children, key=lambda o: o.z_index):
                self._paint_object(painter, sub, child_rect(rect, sub.group_frac))
            return

        fill_col = QColor(obj.fill_color)
        fill_col.setAlphaF(max(0.0, min(1.0, obj.fill_alpha)))
        line_col = QColor(obj.line_color)

        pen = QPen(line_col, max(0.5, obj.line_width))
        brush = QBrush(fill_col)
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
        elif obj.kind == "line":
            painter.drawLine(rect.topLeft(), rect.bottomRight())
        elif obj.kind == "arrow":
            painter.drawLine(rect.topLeft(), rect.bottomRight())
            # Arrow head
            br = rect.bottomRight()
            head = QPolygon([br, br + QPoint(-8, -4), br + QPoint(-4, -8)])
            painter.drawPolygon(head)
        elif obj.kind == "chart":
            try:
                from PySide6.QtCore import QRectF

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
                    f"[Chart: {obj.name}]",
                )

        # Draw textbox or shape text
        if obj.text:
            text_col = QColor(obj.text_color)
            painter.setPen(QPen(text_col))
            font = QFont(obj.font_family, max(6, obj.font_size))
            painter.setFont(font)

            pad = 4
            text_rect = rect.adjusted(pad, pad, -pad, -pad)
            flags = (
                int(Qt.AlignmentFlag.AlignLeft)
                | int(Qt.AlignmentFlag.AlignTop)
                | int(Qt.TextFlag.TextWordWrap)
            )
            painter.drawText(text_rect, flags, obj.text)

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
        for handle_rect in handles.values():
            painter.drawRect(handle_rect)

    # Mouse & Keyboard Events
    @guard_qt_event("spreadsheet_object_layer", "mouse_press")
    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = self._grid_pos(event.pos())
        if event.button() == Qt.MouseButton.LeftButton:
            hit_obj, handle = self.hit_test(pos.x(), pos.y())
            if hit_obj is not None:
                self.select_object(hit_obj)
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

            # Update object anchors
            if self.model is not None:
                p1, p2 = rect_to_anchor(
                    rect=new_rect,
                    geometry=self.model.geometry,
                    scroll_x=self.scroll_x,
                    scroll_y=self.scroll_y,
                    row_header_width=self.row_header_width,
                    col_header_height=self.col_header_height,
                )
                self.selected_object.from_point = p1
                self.selected_object.to_point = p2
                self.selected_object.abs_rect = (
                    new_x,
                    new_y,
                    new_w,
                    new_h,
                )

            self.update()
            self.object_modified.emit(self.selected_object)
            event.accept()
            return

        # Update mouse cursor based on hover target
        _, handle = self.hit_test(pos.x(), pos.y())
        if handle in (HandleType.NW, HandleType.SE):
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
        if self.selected_object is not None:
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                if self.delete_selected():
                    event.accept()
                    return
            elif event.matches(QKeySequence.StandardKey.Copy):
                self.copy_selected()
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
        act_chart_options = None
        act_edit_text = None

        if hit_obj.kind == "chart":
            act_chart_type = menu.addAction(safe_tr("图表类型(&Y)..."))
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
            self.copy_selected()
            self.delete_selected()
        elif action == act_copy:
            self.copy_selected()
        elif action == act_delete:
            self.delete_selected()
        elif act_chart_type is not None and action == act_chart_type:
            self.open_chart_type_dialog(sel)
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

    def start_text_editing(self, obj: FloatingObject | None = None) -> None:
        """Edit text content of the selected shape or textbox."""
        target = obj or self.selected_object
        if target is None:
            return
        from PySide6.QtWidgets import QInputDialog

        before = copy.deepcopy(getattr(self.model, "drawings", []))
        new_text, ok = QInputDialog.getMultiLineText(
            self,
            safe_tr("编辑文字"),
            safe_tr("输入文本内容:"),
            target.text or "",
        )
        if ok:
            target.text = new_text
            self._record_layer_snapshot(before, "编辑文字")
            self.update()
            self.mark_dirty()

    def open_format_dialog(self, obj: FloatingObject | None = None) -> None:
        """Open Format Object dialog for the target floating object."""
        target = obj or self.selected_object
        if target is None:
            return
        from atboffice.modules.spreadsheet.dialogs.format_object_dialog import (
            FormatObjectDialog,
        )

        before = copy.deepcopy(getattr(self.model, "drawings", []))
        dlg = FormatObjectDialog(target, parent=self)
        if dlg.exec():
            self._record_layer_snapshot(before, "设置对象格式")
            self.update()
            self.mark_dirty()

    def _open_chart_dialog(self, obj: FloatingObject | None = None) -> None:
        """Open Chart Wizard dialog and record an undo snapshot on acceptance."""
        target = obj or self.selected_object
        if target is None:
            return
        try:
            from atboffice.modules.spreadsheet.dialogs.chart_wizard import (
                ChartWizardDialog,
            )

            before = copy.deepcopy(getattr(self.model, "drawings", []))
            dlg = ChartWizardDialog(parent=self)
            if dlg.exec():
                self._record_layer_snapshot(before, "更改图表类型")
                self.update()
                self.mark_dirty()
        except ImportError:
            pass

    def open_chart_type_dialog(self, obj: FloatingObject | None = None) -> None:
        """Open Chart Type dialog."""
        self._open_chart_dialog(obj)

    def open_chart_options_dialog(self, obj: FloatingObject | None = None) -> None:
        """Open Chart Options dialog."""
        self._open_chart_dialog(obj)

    def mark_dirty(self) -> None:
        """Mark parent window and document dirty."""
        win = self.window()
        if hasattr(win, "set_modified"):
            win.set_modified(True)
        elif hasattr(win, "is_dirty"):
            win.is_dirty = True
