# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Virtualized custom-painted spreadsheet grid viewport based on QAbstractScrollArea."""

from __future__ import annotations

import logging
import math
import time
import weakref
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Final

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QPoint,
    QRect,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QContextMenuEvent,
    QFocusEvent,
    QFont,
    QInputMethodEvent,
    QKeyEvent,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QToolTip,
    QWidget,
)

from atboffice.core.editor_window import editor_window
from atboffice.core.fault_guard import guard_qt_event
from atboffice.core.i18n import safe_tr
from atboffice.core.read_only import edits
from atboffice.core.undo import UndoService
from atboffice.modules.spreadsheet.commands.session import SpreadsheetDiffRecorder
from atboffice.modules.spreadsheet.models.cell_diff import (  # noqa: F401  re-exported
    copy_styles as _copy_styles,
)
from atboffice.modules.spreadsheet.models.cell_diff import (  # noqa: F401  re-exported
    geometry_state as _geometry_state,
)
from atboffice.modules.spreadsheet.models.selection_model import (
    SelectionModel,
    SelectionRange,
)
from atboffice.modules.spreadsheet.models.sheet_model import (
    CellData,
    SheetDataModel,
)
from atboffice.modules.spreadsheet.tools.tables import blank_heading
from atboffice.utils.font_registry import worksheet_family

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.views.editor_controller import (
        EditorController,
    )
from atboffice.modules.spreadsheet.views.grid_cell_commands import GridCellCommandsMixin
from atboffice.modules.spreadsheet.views.grid_clipboard import GridClipboardMixin
from atboffice.modules.spreadsheet.views.grid_data_commands import GridDataMixin
from atboffice.modules.spreadsheet.views.grid_drop import GridDropMixin
from atboffice.modules.spreadsheet.views.grid_menus import GridMenuMixin
from atboffice.modules.spreadsheet.views.grid_mouse import GridMouseMixin
from atboffice.modules.spreadsheet.views.grid_navigation import GridNavigationMixin
from atboffice.modules.spreadsheet.views.grid_paint import GridPaintMixin
from atboffice.modules.spreadsheet.views.grid_paint_overlays import GridOverlayPaintMixin
from atboffice.modules.spreadsheet.views.grid_types import (  # noqa: F401  re-exported
    DragSnapshot,
    HitResult,
    HitZone,
    _copy_comments,
    _copy_links,
    cell_delta,
    page_bounds,
)
from atboffice.modules.spreadsheet.views.page_geometry import paged_geometry

logger = logging.getLogger(__name__)

#: The diff engine shared with ``LedgerSession``; it holds no state.
_RECORDER = SpreadsheetDiffRecorder()

# Keystrokes closer together than this are one attempt to type into a cell.
TYPING_PAUSE_S = 2.0


def _outside(a: SelectionRange, b: SelectionRange) -> list[tuple[int, int, int, int]]:
    """The parts of ``a`` above, below, left and right of ``b``."""
    parts = [
        (a.min_r, a.min_c, min(a.max_r, b.min_r - 1), a.max_c),
        (max(a.min_r, b.max_r + 1), a.min_c, a.max_r, a.max_c),
        (a.min_r, a.min_c, a.max_r, min(a.max_c, b.min_c - 1)),
        (a.min_r, max(a.min_c, b.max_c + 1), a.max_r, a.max_c),
    ]
    return [p for p in parts if p[0] <= p[2] and p[1] <= p[3]]


class GridViewport(
    GridOverlayPaintMixin,
    GridPaintMixin,
    GridMouseMixin,
    GridMenuMixin,
    GridClipboardMixin,
    GridDataMixin,
    GridCellCommandsMixin,
    GridNavigationMixin,
    GridDropMixin,
    QAbstractScrollArea,
):
    """High-performance virtualized 2D grid viewport for ATBOffice Ledger.

    Renders hundreds of thousands of cells at 60 FPS using double-buffered QPainter,
    drawing only the cells within the current visible viewport rectangle.
    """

    cell_selected = Signal(int, int)
    cell_double_clicked = Signal(int, int)
    header_dimensions_changed = Signal(int, int)
    view_mode_changed = Signal(str)
    pivot_refresh_requested = Signal(object)
    pivot_field_list_requested = Signal(object)
    pivot_selection_changed = Signal(object)
    zoom_changed = Signal(float)

    # Classic Office / Luna color palette
    # Colours follow ledger/js/render.js COL (Excel 2007-style headers and grid).
    COLOR_HDR_BG: Final[QColor] = QColor("#E4ECF7")
    COLOR_HDR_TOP: Final[QColor] = QColor("#FFFFFF")
    COLOR_HDR_SEL_BG: Final[QColor] = QColor("#F8C55E")
    COLOR_HDR_SEL_TOP: Final[QColor] = QColor("#FFE7A2")
    COLOR_HDR_BORDER: Final[QColor] = QColor("#9EB6CE")
    COLOR_HDR_SEL_BORDER: Final[QColor] = QColor("#D7A43C")
    COLOR_HDR_TEXT: Final[QColor] = QColor(0, 0, 0)
    # Numbers of the rows an active AutoFilter lets through (#1086)
    COLOR_HDR_FILTERED: Final[QColor] = QColor(0, 0, 255)
    COLOR_ACTIVE_BORDER: Final[QColor] = QColor("#000000")
    # Header geometry minimums (logical px), as in render.js RD.frame.
    MIN_ROW_HEADER_WIDTH: Final[int] = 25
    MIN_COL_HEADER_HEIGHT: Final[int] = 17
    COLOR_FILL_HANDLE: Final[QColor] = QColor(0, 0, 0)

    def __init__(
        self,
        model: SheetDataModel | None = None,
        selection: SelectionModel | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.model = model if model is not None else SheetDataModel()
        self.selection = selection if selection is not None else SelectionModel()
        self.geometry_mapper = self.model.geometry
        self.editor_controller: EditorController | None = None
        self._point_anchor: tuple[int, int] | None = None
        self.object_layer: Any | None = None
        self._internal_clipboard: dict[str, Any] | None = None

        # Recomputed from the visible rows by update_header_dimensions().
        self.row_header_width: int = self.MIN_ROW_HEADER_WIDTH
        self.col_header_height: int = max(
            self.MIN_COL_HEADER_HEIGHT, int(self.geometry_mapper.default_row_height)
        )

        # Interaction drag state
        self._drag_mode: HitZone = HitZone.NONE
        self._drag_start_pos: QPoint | None = None
        self._drag_moved: bool = False
        self._drag_threshold: int = 3
        self._drag_snapshot: DragSnapshot | None = None
        self._last_mouse_pos: QPoint = QPoint(0, 0)
        self._auto_scroll_timer: QTimer | None = None
        self._auto_scroll_delta: tuple[int, int] = (0, 0)
        self._swallow_secondary_button: bool = False

        self._resize_index: int = -1
        self._resize_start_pos: int = 0
        self._resize_orig_size: int = 0
        self._resize_targets: list[int] = []
        self._resize_orig_sizes: dict[int, int] = {}
        self._resize_preview_pos: int | None = None
        self._resize_preview_size: int = 0
        self._header_drag_anchor: int = -1
        self._last_modifiers: Qt.KeyboardModifiers = Qt.KeyboardModifier.NoModifier
        self._fill_preview_range: SelectionRange | None = None
        self._fill_start_src: SelectionRange | None = None
        self._fill_ctrl_pressed: bool = False
        self._move_src_range: SelectionRange | None = None
        self._move_grab_cell: tuple[int, int] | None = None
        self._move_preview_range: SelectionRange | None = None
        self._move_ctrl_pressed: bool = False
        # Undo / redo history of the whole workbook; entries remember their sheet.
        self.history = UndoService(self)
        self._read_only: bool = False
        # Files, text and images can be dropped on the grid (issue 607, L30).
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self._edit_depth = 0
        # Where typing was last refused by protection, and when (see refuse_typing)
        self._refused_typing: tuple[tuple[int, tuple[int, int]], float] | None = None
        self._dv_dropdown_rect: QRect | None = None
        self._format_painter_window: Any | None = None
        self._view_mode: str = "normal"  # "normal" | "page_break"
        self._page_break_welcome_shown: bool = False
        self._zoom: float = 1.0
        self._page_break_drag: dict[str, Any] | None = None
        self._view_state_applied: weakref.WeakSet[SheetDataModel] = weakref.WeakSet()
        # (sheet, active cell) to scroll into view at the next paint (see _apply_sheet_view_state)
        self._reveal_on_paint: tuple[Any, tuple[int, int]] | None = None
        self._initial_active_reveal: tuple[Any, tuple[int, int]] | None = None
        self._merge_row_cache: (
            tuple[
                int,
                int,
                Any,
                Any,
                dict[int, list[tuple[int, int]]],
                list[tuple[int, int, int, int]],
            ]
            | None
        ) = None
        self._hover_comment_cell: tuple[int, int] | None = None
        # Top left corner of the empty page under the pointer, in scrolled grid pixels
        self._hover_blank_page: QPoint | None = None
        self.last_status_message: str = ""
        self._updating_scrollbars: bool = False

        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.viewport().installEventFilter(self)

        from atboffice.ui.styles.luna_2003 import grid_scrollbar_stylesheet

        self.setStyleSheet(grid_scrollbar_stylesheet())

        self.horizontalScrollBar().valueChanged.connect(self._on_scroll)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

        self._ensure_zero_height_content_rows()
        self._update_scrollbars()
        self._apply_sheet_view_state()
        self.retranslate_ui()

    @property
    def hover_comment_cell(self) -> tuple[int, int] | None:
        """Active hovered comment cell coordinates (row, col) or None."""
        return self._hover_comment_cell

    def show_comment_hover(self, r: int, c: int) -> None:
        """Explicitly set or clear comment hover on cell (r, c)."""
        if r < 0 or c < 0:
            new_hover = None
        else:
            cm = self.model.get_comment(r, c) if hasattr(self.model, "get_comment") else None
            new_hover = (r, c) if cm is not None else None
        if self._hover_comment_cell != new_hover:
            self._hover_comment_cell = new_hover
            self.viewport().update()

    @property
    def view_mode(self) -> str:
        """Current view mode ('normal', 'page_break' or 'page_layout')."""
        return self._view_mode

    def set_view_mode(self, mode: str, prompt_welcome: bool = True) -> None:
        """Switch view mode between 'normal', 'page_break' and 'page_layout'."""
        if mode not in ("normal", "page_break", "page_layout"):
            mode = "normal"
        if self._view_mode != mode:
            self._view_mode = mode
            self._sync_page_geometry()
            if mode == "page_break" and prompt_welcome and not self._page_break_welcome_shown:
                self.show_page_break_welcome_dialog()
            self._update_scrollbars()
            if mode == "page_layout":
                # Open on the first page with its top and left margins in view.
                self.horizontalScrollBar().setValue(self.horizontalScrollBar().minimum())
                self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())
            self.view_mode_changed.emit(self._view_mode)
            self.viewport().update()

    # Page Layout view: the desk above the first page and left of it, and between two pages.
    PAGE_LAYOUT_GAP: Final = 6
    PAGE_LAYOUT_GUTTER: Final = 5

    def _sync_page_geometry(self) -> None:
        """Place the cells for the view mode: Page Layout view parts them into pages."""
        base = self.model.geometry
        paged = None
        if self._view_mode == "page_layout":
            rows, cols, avail_w, avail_h = self._page_layout_bounds()
            m = self.page_layout_margins()
            lead = [
                round(m[a] * 4 / 3) + round(m[b] * 4 / 3) + self.page_layout_gutter()
                for a, b in (("left", "right"), ("top", "bottom"))
            ]
            paged = paged_geometry(base, rows, cols, (avail_w, avail_h), (lead[0], lead[1]))
        self.geometry_mapper = paged or base
        layer = getattr(self, "object_layer", None)
        if layer is not None:
            layer.paged_geometry = paged

    @property
    def shows_white_space(self) -> bool:
        """Whether Page Layout view shows the margins of the pages (``showWhiteSpace``)."""
        return self._view_flag("show_white_space", True)

    def page_layout_margins(self) -> dict[str, float]:
        """The page margins as Page Layout view shows them, in points: 0 while hidden."""
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        margins = get_print_setup(self.model).margins
        return dict(margins) if self.shows_white_space else dict.fromkeys(margins, 0.0)

    def page_layout_gutter(self) -> int:
        """Grid pixels between two pages; without margins, only a line parts them."""
        return self.PAGE_LAYOUT_GUTTER if self.shows_white_space else 1

    def set_ruler_margins(self, thickness: int) -> None:
        """Leave room above and left of the viewport for the rulers of Page Layout view."""
        if self.viewportMargins().top() != thickness:
            self.setViewportMargins(thickness, thickness, 0, 0)

    def page_layout_inset(self) -> tuple[int, int]:
        """(left, top) grid pixels before the first cell in Page Layout view, else (0, 0)."""
        if self._view_mode != "page_layout" or not self.shows_white_space:
            return 0, 0
        m = self.page_layout_margins()
        return (
            self.PAGE_LAYOUT_GAP + round(m["left"] * 4 / 3),
            self.PAGE_LAYOUT_GAP + round(m["top"] * 4 / 3),
        )

    def show_page_break_welcome_dialog(self) -> None:
        """Show classic Excel 2003 'Welcome to Page Break Preview' dialog."""
        self._page_break_welcome_shown = True
        QMessageBox.information(
            self,
            safe_tr("Ledger"),
            safe_tr("欢迎使用分页符预览。\n\n可以通过用鼠标拖动分页符来调整其位置。"),
            QMessageBox.StandardButton.Ok,
        )

    @property
    def is_dragging(self) -> bool:
        """Whether a mouse drag interaction is actively in progress."""
        return self._drag_mode != HitZone.NONE

    @property
    def has_drag_moved(self) -> bool:
        """Whether the pointer has moved beyond the 3px threshold during drag."""
        return self._drag_moved

    @property
    def has_autofill_preview(self) -> bool:
        """Whether an active autofill preview rectangle is being displayed."""
        return (
            self._fill_preview_range is not None
            and self._fill_preview_range != self._fill_start_src
        )

    @property
    def has_move_preview(self) -> bool:
        """Whether an active selection border move/copy preview rectangle is being displayed."""
        return (
            self._move_preview_range is not None
            and self._move_preview_range != self._move_src_range
        )

    @property
    def is_auto_scrolling(self) -> bool:
        """Whether the boundary auto-scroll timer is currently active."""
        return self._auto_scroll_timer is not None and self._auto_scroll_timer.isActive()

    @property
    def freeze_rows(self) -> int:
        """Number of frozen rows pinned at the top of the grid.

        Page Layout view has none: Excel does not freeze panes there.
        """
        if self._view_mode == "page_layout":
            return 0
        return getattr(self.model, "freeze_rows", 0)

    @property
    def freeze_cols(self) -> int:
        """Number of frozen columns pinned at the left of the grid (see freeze_rows)."""
        if self._view_mode == "page_layout":
            return 0
        return getattr(self.model, "freeze_cols", 0)

    def set_freeze_panes(self, rows: int, cols: int) -> None:
        """Set freeze panes for rows and columns."""
        if hasattr(self.model, "freeze_rows"):
            self.model.freeze_rows = max(0, rows)
            self.model.freeze_cols = max(0, cols)
        self._update_scrollbars()
        self.viewport().update()

    def cols_for_resize(self, col: int) -> list[int]:
        """If col is in a whole-columns selection, return all selected columns; otherwise [col]."""
        for rg in self.selection.ranges:
            if (
                rg.min_r == 0
                and rg.max_r >= self.geometry_mapper.max_rows - 1
                and rg.min_c <= col <= rg.max_c
            ):
                cols: list[int] = []
                for x in self.selection.ranges:
                    if x.min_r == 0 and x.max_r >= self.geometry_mapper.max_rows - 1:
                        cols.extend(range(x.min_c, x.max_c + 1))
                return sorted(list(set(cols)))
        return [col]

    def rows_for_resize(self, row: int) -> list[int]:
        """If row is in a whole-rows selection, return all selected rows; otherwise [row]."""
        for rg in self.selection.ranges:
            if (
                rg.min_c == 0
                and rg.max_c >= self.geometry_mapper.max_cols - 1
                and rg.min_r <= row <= rg.max_r
            ):
                rows: list[int] = []
                for x in self.selection.ranges:
                    if x.min_c == 0 and x.max_c >= self.geometry_mapper.max_cols - 1:
                        rows.extend(range(x.min_r, x.max_r + 1))
                return sorted(list(set(rows)))
        return [row]

    def _get_fill_handle_rect(self) -> QRect | None:
        """Return the visible QRect for the autofill handle, or None if not applicable."""
        if self._read_only or len(self.selection.ranges) != 1:
            return None
        pr = self.selection.primary_range
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        fx = self.row_header_width + self.geometry_mapper.col_end(pr.max_c) - scroll_x
        fy = self.col_header_height + self.geometry_mapper.row_end(pr.max_r) - scroll_y
        return QRect(fx - 4, fy - 4, 9, 9)

    @property
    def zoom(self) -> float:
        """Current view zoom factor (1.0 = 100%)."""
        return getattr(self, "_zoom", 1.0)

    def set_zoom(self, zoom: float) -> None:
        """Set the sheet's view zoom (1.0 = 100%, clamped to 10%..400%).

        Like ledger/js/grid.js ``G.setZoom`` the zoom belongs to the sheet: it is
        stored in ``model.extra["zoom"]`` / ``view_state.zoom_scale`` so a sheet
        keeps its own zoom across tab switches and is saved as ``zoomScale``.
        """
        pct = max(10, min(400, round(float(zoom) * 100)))
        # A drag measured at the old zoom is meaningless at the new one.
        self.cancel_drag(why="api")
        self._zoom = pct / 100.0
        model = self.model
        extra = getattr(model, "extra", None)
        if isinstance(extra, dict) and extra.get("zoom", 100) != pct:
            if pct == 100:
                extra.pop("zoom", None)
            else:
                extra["zoom"] = pct
            vs = getattr(model, "view_state", None)
            if vs is not None:
                vs.zoom_scale = None if pct == 100 else pct
        if self.object_layer is not None and hasattr(self.object_layer, "set_zoom"):
            self.object_layer.set_zoom(self._zoom)
        if self.editor_controller is not None:
            self.editor_controller.reposition_editor()
        self._update_scrollbars()
        self._redo_initial_reveal()
        self.viewport().update()
        self.zoom_changed.emit(self._zoom)

    # ---- zoom coordinate mapping ------------------------------------------
    # Every grid computation (cell_rect, hit_test, scroll values, header sizes)
    # works in unzoomed "grid" pixels; the paint path scales the painter by the
    # zoom (render.js multiplies the same geometry by ``z``) and mouse input is
    # divided by it, so only the boundary to real widget pixels needs mapping.

    def _view_size(self) -> tuple[int, int]:
        """Viewport width/height in grid (unzoomed) pixels."""
        vp = self.viewport()
        z = self.zoom
        return math.ceil(vp.width() / z), math.ceil(vp.height() / z)

    def map_from_device(self, x: float, y: float) -> tuple[int, int]:
        """Map a viewport (widget pixel) point to grid coordinates."""
        z = self.zoom
        return math.floor(x / z), math.floor(y / z)

    def map_to_device(self, point: QPoint) -> QPoint:
        """Map a grid-coordinate point to viewport (widget pixel) coordinates."""
        z = self.zoom
        return QPoint(round(point.x() * z), round(point.y() * z))

    def map_rect_to_device(self, rect: QRect) -> QRect:
        """Map a grid-coordinate rect to viewport (widget pixel) coordinates."""
        z = self.zoom
        x1, y1 = round(rect.x() * z), round(rect.y() * z)
        x2 = round((rect.x() + rect.width()) * z)
        y2 = round((rect.y() + rect.height()) * z)
        return QRect(x1, y1, x2 - x1, y2 - y1)

    def device_cell_rect(self, r: int, c: int) -> QRect:
        """Viewport (widget pixel) rect of cell (r, c) at the current zoom."""
        return self.map_rect_to_device(self.cell_rect(r, c))

    def _global_pos(self, point: QPoint) -> QPoint:
        """Screen position of a grid-coordinate point."""
        return self.viewport().mapToGlobal(self.map_to_device(point))

    def clear_undo_stack(self) -> None:
        """Clear all undo and redo history and reset transient interaction states."""
        self.history.clear()
        self._internal_clipboard = None
        self._reset_transient_state()

    def _reset_transient_state(self) -> None:
        """Drop drag previews (another sheet is shown).

        The internal clipboard stays: it records its source sheet, so a block
        copied or cut on one sheet can be pasted on another.
        """
        self._fill_preview_range = None
        self._move_preview_range = None
        self._move_src_range = None
        self._drag_snapshot = None
        self._dv_dropdown_rect = None

    def _ensure_zero_height_content_rows(self) -> None:
        """Give styled/used non-hidden rows visible height on zeroHeight sheets."""
        model = self.model
        geo = self.geometry_mapper
        if not getattr(geo, "zero_height", False) or geo.default_row_height > 0:
            return
        from atboffice.modules.spreadsheet.models.excel_units import font_row_pt
        from atboffice.modules.spreadsheet.models.row_heights import record_auto

        def_fam = getattr(model, "default_font_family", "Arial")
        def_sz = getattr(model, "default_font_size", 10)
        fallback_h = max(
            19,
            int(round(font_row_pt(def_fam, def_sz) / 0.75)),
            int((getattr(model, "extra", None) or {}).get("header_row_height") or 0),
        )
        rows: set[int] = set()
        for r, _c in getattr(model, "cells", None) or ():
            rows.add(r)
        for r in getattr(model, "row_fills", None) or ():
            rows.add(r)
        for r in getattr(model, "row_styles", None) or ():
            rows.add(r)
        for m in getattr(model, "merges", None) or ():
            r1, _c1, r2, _c2 = self._normalize_merge(m)
            rows.update(range(r1, r2 + 1))
        for d in list(getattr(model, "drawings", None) or ()) + list(
            getattr(model, "form_controls", None) or ()
        ):
            fp = getattr(d, "from_point", None)
            tp = getattr(d, "to_point", None)
            if fp is not None:
                r1 = int(getattr(fp, "row", 0))
                r2 = int(getattr(tp, "row", r1)) if tp is not None else r1
                rows.update(range(min(r1, r2), max(r1, r2) + 1))
        hidden = geo.hidden_rows
        custom = geo.custom_row_heights
        for r in rows:
            if 0 <= r < geo.max_rows and r not in hidden and r not in custom:
                geo.set_row_height(r, fallback_h)
                record_auto(model, r, fallback_h)

    def set_model_and_selection(self, model: SheetDataModel, selection: SelectionModel) -> None:
        """Switch active SheetDataModel and SelectionModel."""
        self.cancel_drag(why="api")
        # The history is kept: each entry switches back to its own sheet.
        self._reset_transient_state()
        # Hover state refers to the previous sheet's cells; never carry it over.
        self._hover_comment_cell = None
        self._hover_blank_page = None
        self._merge_row_cache = None
        self._initial_active_reveal = None
        QToolTip.hideText()
        self.model = model
        self.selection = selection
        self.geometry_mapper = model.geometry
        self._sync_page_geometry()
        self._ensure_zero_height_content_rows()
        self.update_header_dimensions()
        self._apply_sheet_view_state()
        self._update_scrollbars()
        self._relayout_outline_gutter()
        self.viewport().update()

    # ---- outline grouping gutter -----------------------------------------------
    def _relayout_outline_gutter(self) -> None:
        from atboffice.modules.spreadsheet.models import outline

        has = bool(outline.levels(self.model, "row") or outline.levels(self.model, "col"))
        gutter = getattr(self, "outline_gutter", None)
        if gutter is None:
            if not has:
                return
            from atboffice.modules.spreadsheet.views.outline_gutter import OutlineGutter

            gutter = self.outline_gutter = OutlineGutter(self)
        gutter.relayout()

    def outline_changed(self) -> None:
        """Call after grouping changes or a group was expanded / collapsed."""
        self._relayout_outline_gutter()
        self._update_scrollbars()
        self.mark_dirty()
        self.viewport().update()

    # Tools > Options > Edit: cell drag-and-drop and the fill handle (issue 603).
    allow_drag_drop: bool = True
    # Borders toolbar Draw Border / Erase Border mode: "draw", "erase" or None.
    border_pen: str | None = None
    # Tools > Options > View: dashed page-break lines in Normal view.
    show_page_breaks: bool = False
    # Tools > Options > Error Checking: background error indicators.
    error_checking: bool = True

    def _view_flag(self, name: str, default: bool) -> bool:
        vs = getattr(self.model, "view_state", None)
        return bool(getattr(vs, name, default)) if vs is not None else default

    @property
    def show_formulas(self) -> bool:
        """Formulas instead of their results (``showFormulas``, Ctrl+`)."""
        return self._view_flag("show_formulas", False)

    @property
    def show_zero_values(self) -> bool:
        """Whether zero values are shown (``showZeros``)."""
        return self._view_flag("show_zeros", True)

    @property
    def show_headers(self) -> bool:
        """Whether row and column headers are shown (``showRowColHeaders``)."""
        return self._view_flag("show_headers", True) and not self.model.is_chartsheet

    @property
    def show_grid_lines(self) -> bool:
        """Whether cell gridlines are painted for the current sheet (``showGridLines``)."""
        vs = getattr(self.model, "view_state", None)
        return (vs.show_grid_lines if vs is not None else True) and not self.model.is_chartsheet

    SPLIT_BAR_SIZE: Final[int] = 6

    def split_pane_info(self) -> dict[str, Any] | None:
        """Return saved non-frozen split-pane metadata when active in normal view."""
        if self.freeze_rows > 0 or self.freeze_cols > 0 or self._view_mode != "normal":
            return None
        extra = getattr(self.model, "extra", None)
        sp = extra.get("split_pane") if isinstance(extra, dict) else None
        if not isinstance(sp, dict):
            return None
        xs = float(sp.get("x_split", 0) or 0)
        ys = float(sp.get("y_split", 0) or 0)
        if xs <= 0 and ys <= 0:
            return None
        return sp

    def _split_pane_geometry(self) -> tuple[int, int, int, int, int, int]:
        """Return ``(sp_c_w, sp_r_h, bar_w, bar_h, tl_sx, tl_sy)`` in grid pixels."""
        sp = self.split_pane_info()
        if sp is None:
            return (0, 0, 0, 0, 0, 0)
        vw, vh = self._view_size()
        xs = float(sp.get("x_split", 0) or 0)
        ys = float(sp.get("y_split", 0) or 0)
        sp_c_w = max(0, round(xs / 15.0) - self.row_header_width) if xs > 0 else 0
        sp_r_h = max(0, round(ys / 15.0) - self.col_header_height) if ys > 0 else 0
        max_w = max(0, vw - self.row_header_width - self.SPLIT_BAR_SIZE - 16)
        max_h = max(0, vh - self.col_header_height - self.SPLIT_BAR_SIZE - 16)
        sp_c_w = min(sp_c_w, max_w) if sp_c_w > 0 else 0
        sp_r_h = min(sp_r_h, max_h) if sp_r_h > 0 else 0
        bar_w = self.SPLIT_BAR_SIZE if sp_c_w > 0 else 0
        bar_h = self.SPLIT_BAR_SIZE if sp_r_h > 0 else 0

        vs = getattr(self.model, "view_state", None)
        tl_rc = vs.top_left_rc() if vs is not None else None
        tl_sx = self.geometry_mapper.col_pos(tl_rc[1]) if tl_rc else 0
        tl_sy = self.geometry_mapper.row_pos(tl_rc[0]) if tl_rc else 0
        return (sp_c_w, sp_r_h, bar_w, bar_h, tl_sx, tl_sy)

    def _sync_object_layer_offset(self) -> None:
        if self.object_layer is not None and hasattr(self.object_layer, "set_scroll_offset"):
            self.object_layer.set_scroll_offset(
                self.horizontalScrollBar().value(),
                self.verticalScrollBar().value(),
            )

    def _apply_sheet_view_state(self) -> None:
        """Apply the sheet's saved zoom; on first display also its view mode and scroll origin."""
        model = self.model
        zoom_pct: Any = 100
        if hasattr(model, "extra") and "zoom" in model.extra:
            zoom_pct = model.extra["zoom"]
        else:
            vs_init = getattr(model, "view_state", None)
            if vs_init is not None and getattr(vs_init, "zoom_scale", None):
                zoom_pct = vs_init.zoom_scale
        try:
            self.set_zoom(float(zoom_pct) / 100.0)
        except (TypeError, ValueError):
            self.set_zoom(1.0)
        vs = getattr(model, "view_state", None)
        if vs is None or model in self._view_state_applied:
            return
        self._view_state_applied.add(model)
        mode = {"pageBreakPreview": "page_break", "pageLayout": "page_layout"}.get(
            vs.view, "normal"
        )
        self.set_view_mode(mode, prompt_welcome=False)

        sp = self.split_pane_info()
        if sp is not None:
            from atboffice.modules.spreadsheet.calc.references import parse_cell

            tl_rc = vs.top_left_rc()
            sp_tl_raw = sp.get("top_left_cell")
            sp_tl_parsed = parse_cell(sp_tl_raw) if isinstance(sp_tl_raw, str) else None
            sp_tl_rc = (sp_tl_parsed["r"], sp_tl_parsed["c"]) if sp_tl_parsed else None
            target_x = (
                self.geometry_mapper.col_pos(sp_tl_rc[1])
                if (float(sp.get("x_split", 0) or 0) > 0 and sp_tl_rc is not None)
                else (self.geometry_mapper.col_pos(tl_rc[1]) if tl_rc else 0)
            )
            target_y = (
                self.geometry_mapper.row_pos(sp_tl_rc[0])
                if (float(sp.get("y_split", 0) or 0) > 0 and sp_tl_rc is not None)
                else (self.geometry_mapper.row_pos(tl_rc[0]) if tl_rc else 0)
            )
            view_w, view_h = self._view_size()
            vw = max(1, view_w - self.row_header_width)
            vh = max(1, view_h - self.col_header_height)
            self._update_scrollbars(min_bottom=target_y + vh, min_right=target_x + vw)
            self._updating_scrollbars = True
            try:
                self.verticalScrollBar().setValue(target_y)
                self.horizontalScrollBar().setValue(target_x)
            finally:
                self._updating_scrollbars = False
            self._sync_object_layer_offset()
            return

        top_left = vs.top_left_rc()
        fz_r, fz_c = self.freeze_rows, self.freeze_cols
        # With frozen panes the scrolling pane keeps its own first cell (<pane topLeftCell>);
        # the sheet view's topLeftCell is then the corner of the frozen panes.
        pane_tl = vs.pane_top_left_rc() if (fz_r > 0 or fz_c > 0) else None
        if top_left is None and pane_tl is None:
            # Without a saved scroll origin Excel opens at A1 and does not scroll to
            # the active cell. The row of a cell that Excel's own (often larger) window
            # showed from A1 is kept in view here, at the first paint, when the viewport
            # has its real size; one outside that window is left where Excel leaves it. Page Layout
            # view opens on the first page.
            active = vs.active_cell_rc()
            if (
                active is not None
                and active != (0, 0)
                and mode != "page_layout"
                and self._shown_in_saved_window(vs, active)
            ):
                self._reveal_on_paint = (weakref.ref(model), active)
                self._initial_active_reveal = self._reveal_on_paint
            return
        r, c = top_left or (0, 0)
        if pane_tl is None and top_left is not None:
            r, c = self._top_left_with_selection(vs, r, c)
        if pane_tl is not None:
            r = pane_tl[0] if fz_r > 0 else r
            c = pane_tl[1] if fz_c > 0 else c
        fz_h = self.geometry_mapper.row_pos(fz_r) if fz_r > 0 else 0
        fz_w = self.geometry_mapper.col_pos(fz_c) if fz_c > 0 else 0
        target_y = max(0, self.geometry_mapper.row_pos(r) - fz_h) if r >= fz_r else 0
        target_x = max(0, self.geometry_mapper.col_pos(c) - fz_w) if c >= fz_c else 0
        # Page Layout view: a first row or column keeps the page's margin in view.
        inset_x, inset_y = self.page_layout_inset()
        target_y = -inset_y if r == 0 else target_y
        target_x = -inset_x if c == 0 else target_x
        view_w, view_h = self._view_size()
        vw = max(1, view_w - self.row_header_width)
        vh = max(1, view_h - self.col_header_height)
        self._update_scrollbars(min_bottom=target_y + vh, min_right=target_x + vw)
        self._updating_scrollbars = True
        try:
            if r >= fz_r:
                self.verticalScrollBar().setValue(target_y)
            if c >= fz_c:
                self.horizontalScrollBar().setValue(target_x)
        finally:
            self._updating_scrollbars = False
        self._sync_object_layer_offset()

    @staticmethod
    def _top_left_with_selection(vs: Any, r: int, c: int) -> tuple[int, int]:
        """The first visible cell, moved back to keep a selection that runs past it in view.

        A saved range that starts above (or left of) the saved scroll origin with its
        active cell there and runs on past the origin opens in Excel 2010 with the
        active cell in view: a sheet saved at B6 with D1:Q26 selected opens at row 1
        (#781). A selection wholly above or left of the origin keeps the origin.
        """
        active = vs.active_cell_rc()
        if active is None:
            return r, c
        ar, ac = active
        for r1, c1, r2, c2 in vs.selection_ranges():
            if not (r1 <= ar <= r2 and c1 <= ac <= c2):
                continue
            if ar < r <= r2:
                r = ar
            if ac < c <= c2:
                c = ac
            break
        return r, c

    #: Points of Excel's workbook window that are not grid: column headers above,
    #: the sheet tabs and horizontal scroll bar below; row headers and the vertical
    #: scroll bar beside.
    EXCEL_WINDOW_CHROME_PT: tuple[float, float] = (42.0, 40.0)

    def _shown_in_saved_window(self, vs: Any, cell: tuple[int, int]) -> bool:
        """Whether Excel's saved workbook window showed ``cell`` when scrolled to A1.

        True when the file records no window size, so the active cell is kept in view.
        """
        window = getattr(vs, "excel_window_pt", None)
        if not window:
            return True
        chrome_w, chrome_h = self.EXCEL_WINDOW_CHROME_PT
        zoom = self._zoom or 1.0
        # grid pixels are 96 dpi at 100% zoom
        grid_w = max(0.0, window[0] - chrome_w) * (4.0 / 3.0) / zoom
        grid_h = max(0.0, window[1] - chrome_h) * (4.0 / 3.0) / zoom
        r, c = cell
        geo = self.geometry_mapper
        bottom = geo.row_pos(r) + geo.row_size(r)
        right = geo.col_pos(c) + geo.col_size(c)
        return bottom <= grid_h and right <= grid_w

    def retranslate_ui(self) -> None:
        """Update localized UI text and trigger repaint."""
        self.viewport().update()

    def _on_scroll(self, _: int) -> None:
        if self.editor_controller is not None:
            self.editor_controller.reposition_editor()
        if not getattr(self, "_updating_scrollbars", False):
            self._initial_active_reveal = None
            self._update_scrollbars()
        self._sync_object_layer_offset()
        self.viewport().update()
        gutter = getattr(self, "outline_gutter", None)
        if gutter is not None:
            gutter.update()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self.object_layer is not None:
            # The view's own resize comes before its layout has sized the viewport.
            self.object_layer.setGeometry(self.viewport().rect())
        gutter = getattr(self, "outline_gutter", None)
        if gutter is not None:
            gutter.relayout()
        self._update_scrollbars()
        self._redo_initial_reveal()
        if self.editor_controller is not None:
            self.editor_controller.reposition_editor()

    def _redo_initial_reveal(self) -> None:
        """Bring the opened sheet's active cell into view again, from A1.

        Until the person scrolls or selects, a resize or zoom leaves the sheet where it
        would have opened at that size: scrolled no further than the active cell needs
        (#879). Scrolling on from the old position would hide rows for no reason.
        """
        if self._initial_active_reveal is None:
            return
        self._updating_scrollbars = True
        try:
            self.verticalScrollBar().setValue(0)
            self.horizontalScrollBar().setValue(0)
        finally:
            self._updating_scrollbars = False
        self._reveal_on_paint = self._initial_active_reveal

    def _used_scroll_extent(self) -> tuple[int, int]:
        """Return (bottom_y, right_x) grid coordinates for used cells, merges, and drawings."""
        model = self.model
        geo = self.geometry_mapper
        cells = getattr(model, "cells", None) or {}
        max_r = 0
        max_c = 0
        for r, c in cells:
            if r > max_r:
                max_r = r
            if c > max_c:
                max_c = c
        for m in getattr(model, "merges", None) or ():
            try:
                _r1, _c1, r2, c2 = self._normalize_merge(m)
            except (TypeError, ValueError):
                continue
            max_r = max(max_r, r2)
            max_c = max(max_c, c2)

        extra_h = 0
        extra_w = 0
        for d in getattr(model, "drawings", None) or ():
            anchor = getattr(d, "anchor_type", None)
            anchor_val = getattr(anchor, "value", anchor)
            abs_rect = getattr(d, "abs_rect", None)
            if anchor_val == "absolute":
                if abs_rect is not None and len(abs_rect) >= 4:
                    extra_w = max(extra_w, int(abs_rect[0]) + int(abs_rect[2]))
                    extra_h = max(extra_h, int(abs_rect[1]) + int(abs_rect[3]))
            elif anchor_val == "oneCell":
                from_pt = getattr(d, "from_point", None)
                if from_pt is not None:
                    fr = max(0, min(geo.max_rows - 1, int(getattr(from_pt, "row", 0))))
                    fc = max(0, min(geo.max_cols - 1, int(getattr(from_pt, "col", 0))))
                    w_px = int(abs_rect[2]) if abs_rect is not None and len(abs_rect) >= 4 else 0
                    h_px = int(abs_rect[3]) if abs_rect is not None and len(abs_rect) >= 4 else 0
                    row_off = int(getattr(from_pt, "row_off", 0))
                    col_off = int(getattr(from_pt, "col_off", 0))
                    extra_h = max(extra_h, geo.row_pos(fr) + row_off + h_px)
                    extra_w = max(extra_w, geo.col_pos(fc) + col_off + w_px)
            else:
                to_pt = getattr(d, "to_point", None)
                if to_pt is not None:
                    max_r = max(max_r, int(getattr(to_pt, "row", 0)))
                    max_c = max(max_c, int(getattr(to_pt, "col", 0)))

        r_idx = min(geo.max_rows - 1, max(0, max_r + 1))
        c_idx = min(geo.max_cols - 1, max(0, max_c + 1))
        return (
            max(geo.row_pos(r_idx), extra_h),
            max(geo.col_pos(c_idx), extra_w),
        )

    def _update_scrollbars(self, min_bottom: int = 0, min_right: int = 0) -> None:
        """Synchronize Qt scrollbars with used sheet extent plus one viewport page."""
        view_w, view_h = self._view_size()
        vw = max(1, view_w - self.row_header_width)
        vh = max(1, view_h - self.col_header_height)

        used_h, used_w = self._used_scroll_extent()
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()

        max_total_h = self.geometry_mapper.row_pos(self.geometry_mapper.max_rows - 1)
        max_total_w = self.geometry_mapper.col_pos(self.geometry_mapper.max_cols - 1)

        total_h = min(max_total_h, max(used_h, scroll_y + vh, min_bottom) + vh)
        total_w = min(max_total_w, max(used_w, scroll_x + vw, min_right) + vw)

        self._updating_scrollbars = True
        try:
            inset_x, inset_y = self.page_layout_inset()
            self.horizontalScrollBar().setRange(-inset_x, max(0, total_w - vw))
            self.horizontalScrollBar().setPageStep(vw)
            self.verticalScrollBar().setRange(-inset_y, max(0, total_h - vh))
            self.verticalScrollBar().setPageStep(vh)
        finally:
            self._updating_scrollbars = False

    def hit_test(self, x: int, y: int) -> HitResult:
        """Determine hit zone and target under grid point (x, y).

        (x, y) are grid (unzoomed) coordinates; mouse handlers map widget
        pixels with :meth:`map_from_device`.  Grab tolerances are kept
        constant in screen pixels, as in ledger/js/grid.js ``zone()``.
        A read-only view has only cells and headers: no edges, handles or buttons.
        """
        z = self.zoom
        tol2, tol3, tol5 = 2 / z, 3 / z, 5 / z
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()

        fz_r = self.freeze_rows
        fz_c = self.freeze_cols
        fz_r_h = self.geometry_mapper.row_pos(fz_r) if fz_r > 0 else 0
        fz_c_w = self.geometry_mapper.col_pos(fz_c) if fz_c > 0 else 0
        sp_c_w, sp_r_h, bar_w, bar_h, tl_sx, tl_sy = self._split_pane_geometry()

        def _map_x(x_rel: int) -> tuple[int, bool]:
            if fz_c > 0 and x_rel < fz_c_w:
                return x_rel, True
            if sp_c_w > 0:
                if x_rel < sp_c_w:
                    return tl_sx + x_rel, True
                if x_rel < sp_c_w + bar_w:
                    return -1, False
                return scroll_x + (x_rel - sp_c_w - bar_w), True
            return scroll_x + x_rel, True

        def _map_y(y_rel: int) -> tuple[int, bool]:
            if fz_r > 0 and y_rel < fz_r_h:
                return y_rel, True
            if sp_r_h > 0:
                if y_rel < sp_r_h:
                    return tl_sy + y_rel, True
                if y_rel < sp_r_h + bar_h:
                    return -1, False
                return scroll_y + (y_rel - sp_r_h - bar_h), True
            return scroll_y + y_rel, True

        # 1. Corner box
        if x < self.row_header_width and y < self.col_header_height:
            return HitResult(HitZone.CORNER)

        # 2. Column Header area
        if y < self.col_header_height:
            x_rel = x - self.row_header_width
            sheet_x, ok_x = _map_x(x_rel)
            if not ok_x:
                return HitResult(HitZone.NONE)
            col = self.geometry_mapper.find_col_at(sheet_x)
            col_end = self.geometry_mapper.col_pos(col) + self.geometry_mapper.col_size(col)
            # Check resize boundary (+/- 3px)
            if self._read_only:
                return HitResult(HitZone.COL_HEADER, col=col)
            if abs(sheet_x - col_end) <= tol3:
                return HitResult(HitZone.COL_RESIZE, col=col, pos=x)
            if col > 0 and abs(sheet_x - self.geometry_mapper.col_pos(col)) <= tol3:
                return HitResult(HitZone.COL_RESIZE, col=col - 1, pos=x)
            return HitResult(HitZone.COL_HEADER, col=col)

        # 3. Row Header area
        if x < self.row_header_width:
            y_rel = y - self.col_header_height
            sheet_y, ok_y = _map_y(y_rel)
            if not ok_y:
                return HitResult(HitZone.NONE)
            row = self.geometry_mapper.find_row_at(sheet_y)
            row_end = self.geometry_mapper.row_pos(row) + self.geometry_mapper.row_size(row)
            if self._read_only:
                return HitResult(HitZone.ROW_HEADER, row=row)
            if abs(sheet_y - row_end) <= tol2:
                return HitResult(HitZone.ROW_RESIZE, row=row, pos=y)
            if row > 0 and abs(sheet_y - self.geometry_mapper.row_pos(row)) <= tol2:
                return HitResult(HitZone.ROW_RESIZE, row=row - 1, pos=y)
            return HitResult(HitZone.ROW_HEADER, row=row)

        # 4. AutoFill Handle & Selection Border area (active when single selection range)
        if len(self.selection.ranges) == 1 and not self._read_only:
            pr = self.selection.primary_range
            is_editing = self.editor_controller is not None and self.editor_controller.is_active
            is_whole_rows = pr.min_c == 0 and pr.max_c >= self.geometry_mapper.max_cols - 1
            is_whole_cols = pr.min_r == 0 and pr.max_r >= self.geometry_mapper.max_rows - 1

            r_tl = self.cell_rect(pr.min_r, pr.min_c)
            r_br = self.cell_rect(pr.max_r, pr.max_c)
            bx1 = r_tl.left()
            by1 = r_tl.top()
            bx2 = r_br.right() + 1
            by2 = r_br.bottom() + 1

            # AutoFill Handle has priority (+/- 5px at bottom-right)
            if self.allow_drag_drop and abs(x - bx2) <= tol5 and abs(y - by2) <= tol5:
                return HitResult(HitZone.FILL_HANDLE, row=pr.max_r, col=pr.max_c)

            # Selection Border (+/- 2px along perimeter)
            if self.allow_drag_drop and not is_editing and not is_whole_rows and not is_whole_cols:
                on_v = (abs(x - bx1) <= tol2 or abs(x - bx2) <= tol2) and (
                    by1 - tol2 <= y <= by2 + tol2
                )
                on_h = (abs(y - by1) <= tol2 or abs(y - by2) <= tol2) and (
                    bx1 - tol2 <= x <= bx2 + tol2
                )
                if on_v or on_h:
                    x_rel = x - self.row_header_width
                    y_rel = y - self.col_header_height
                    sx = x_rel if (fz_c > 0 and x_rel < fz_c_w) else max(0, scroll_x + x_rel)
                    sy = y_rel if (fz_r > 0 and y_rel < fz_r_h) else max(0, scroll_y + y_rel)
                    hit_r = self.geometry_mapper.find_row_at(sy)
                    hit_c = self.geometry_mapper.find_col_at(sx)
                    return HitResult(HitZone.BORDER, row=hit_r, col=hit_c)

        # 4.5 AutoFilter Button area (sheet AutoFilter and table header rows)
        bands: list[tuple[int, int, int, set[int]]] = []
        af = getattr(self.model, "auto_filter", None)
        if af is not None and hasattr(af, "r1") and hasattr(af, "c1") and hasattr(af, "c2"):
            bands.append((af.r1, af.c1, af.c2, set()))
        for tbl in getattr(self.model, "tables", None) or ():
            if tbl.has_auto_filter and tbl.has_header:
                bands.append((tbl.r1, tbl.c1, tbl.c2, tbl.hidden_buttons))
        for r1, band_c1, band_c2, hidden in [] if self._read_only else bands:
            r_af_top = self.cell_rect(r1, band_c1)
            row_y = r_af_top.top()
            row_h = self.geometry_mapper.row_size(r1)
            btn_size = min(16, max(12, row_h - 2))
            if row_y <= y <= row_y + row_h:
                for c in range(band_c1, band_c2 + 1):
                    if c - band_c1 in hidden:
                        continue
                    c_cell_rect = self.cell_rect(r1, c)
                    col_x = c_cell_rect.left()
                    col_w = c_cell_rect.width()
                    bx = col_x + col_w - btn_size - 1
                    by = row_y + row_h - btn_size - 1
                    if bx <= x <= bx + btn_size and by <= y <= by + btn_size:
                        return HitResult(HitZone.FILTER_BUTTON, row=r1, col=c)

        # 4.6 PivotTable Filter Dropdown Button area
        for report in [] if self._read_only else getattr(self.model, "pivot_reports", []):
            meta = getattr(report, "meta", None)
            if meta is None:
                continue
            for r_cell, c_cell in getattr(meta, "filter_dropdown_cells", {}):
                c_rect = self.cell_rect(r_cell, c_cell)
                if not c_rect.isValid():
                    continue
                btn_size = min(16, max(12, c_rect.height() - 2))
                bx = c_rect.left() + c_rect.width() - btn_size - 1
                by = c_rect.top() + c_rect.height() - btn_size - 1
                if bx <= x <= bx + btn_size and by <= y <= by + btn_size:
                    return HitResult(HitZone.PIVOT_FILTER_BUTTON, row=r_cell, col=c_cell)

        # 5. Cell area
        x_rel = x - self.row_header_width
        y_rel = y - self.col_header_height
        sheet_x, ok_x = _map_x(x_rel)
        sheet_y, ok_y = _map_y(y_rel)
        if not ok_x or not ok_y:
            return HitResult(HitZone.NONE)

        row = self.geometry_mapper.find_row_at(sheet_y)
        col = self.geometry_mapper.find_col_at(sheet_x)
        return HitResult(HitZone.CELL, row=row, col=col)

    def cell_at_pos(self, x: int, y: int) -> tuple[int, int] | None:
        """Return (row, col) cell index at widget coordinates, or None if in headers."""
        hit = self.hit_test(x, y)
        if hit.zone == HitZone.CELL and hit.row is not None and hit.col is not None:
            return (hit.row, hit.col)
        return None

    @staticmethod
    def _normalize_unwrapped_text(text: str, wrap_text: bool) -> str:
        """Drop line breaks when wrap_text is disabled: Excel shows "Hello\nWorld" as HelloWorld."""
        if wrap_text:
            return text
        if "\n" not in text and "\r" not in text:
            return text
        return text.replace("\r", "").replace("\n", "")

    @staticmethod
    def _normalize_merge(m: Any) -> tuple[int, int, int, int]:
        """Normalize a merge entry (4-tuple or SelectionRange) to (r1, c1, r2, c2)."""
        if hasattr(m, "min_r"):
            return (int(m.min_r), int(m.min_c), int(m.max_r), int(m.max_c))
        r1, c1, r2, c2 = m
        return (
            min(int(r1), int(r2)),
            min(int(c1), int(c2)),
            max(int(r1), int(r2)),
            max(int(c1), int(c2)),
        )

    def _is_merged_cell(self, r: int, c: int) -> bool:
        """Return True if (r, c) lies inside any merged region on the sheet."""
        merges = getattr(self.model, "merges", None)
        if not merges:
            return False
        cache = getattr(self, "_merge_row_cache", None)
        sig = (id(merges), len(merges), merges[0], merges[-1])
        if cache is None or cache[:4] != sig:
            row_map: dict[int, list[tuple[int, int]]] = {}
            large: list[tuple[int, int, int, int]] = []
            for m in merges:
                r1, c1, r2, c2 = self._normalize_merge(m)
                if r2 - r1 > 2048:
                    large.append((r1, c1, r2, c2))
                else:
                    span = (c1, c2)
                    for rr in range(r1, r2 + 1):
                        row_map.setdefault(rr, []).append(span)
            cache = (*sig, row_map, large)
            self._merge_row_cache = cache
        row_map = cache[4]
        spans = row_map.get(r)
        if spans:
            for c1, c2 in spans:
                if c1 <= c <= c2:
                    return True
        for r1, c1, r2, c2 in cache[5]:
            if r1 <= r <= r2 and c1 <= c <= c2:
                return True
        return False

    def _is_empty_for_spill(
        self,
        r: int,
        c: int,
        merge_by_cell: dict[tuple[int, int], tuple[int, int, int, int]] | None = None,
    ) -> bool:
        """Return True if neighbor cell (r, c) can accept spilled text."""
        if c < 0 or c >= self.geometry_mapper.max_cols:
            return False
        if merge_by_cell is not None:
            if (r, c) in merge_by_cell:
                return False
        elif self._is_merged_cell(r, c):
            return False
        return self.model.is_empty(r, c) and not blank_heading(self.model, r, c)

    def _measure_rich_runs_width(self, cell: CellData) -> float:
        """Measure total horizontal width of rich text runs."""
        runs = cell.rich_runs or []
        if not runs:
            return 0.0

        max_line_w = 0.0
        curr_line_w = 0.0

        for r in runs:
            fam = r.font_family or cell.font_family or "Arial"
            sz = r.font_size if r.font_size is not None else (cell.font_size or 10)
            if r.vert_align in ("subscript", "superscript"):
                sz = max(1.0, sz * 0.7)

            rf = QFont(worksheet_family(fam), int(sz) if isinstance(sz, int) else round(sz))
            if isinstance(sz, float):
                rf.setPointSizeF(sz * self._print_font_factor)
            rf.setBold(r.bold if r.bold is not None else cell.bold)
            rf.setItalic(r.italic if r.italic is not None else cell.italic)
            rfm = self._fm(rf)

            run_text = self._normalize_unwrapped_text(r.text, cell.wrap_text)
            parts = run_text.split("\n")
            for idx, part in enumerate(parts):
                if idx > 0:
                    if curr_line_w > max_line_w:
                        max_line_w = curr_line_w
                    curr_line_w = 0.0
                curr_line_w += rfm.horizontalAdvance(part)

        if curr_line_w > max_line_w:
            max_line_w = curr_line_w

        return max_line_w

    def auto_fit_column(self, col: int) -> None:
        """Auto-fit one column to its widest used cell (see ``autofit_columns``)."""
        self.autofit_columns([col])

    def calculate_overflow_span(self, r: int, c: int, text_width: int, col_width: int) -> int:
        """Calculate how many consecutive empty neighbor columns text can overflow right."""
        _, right_c = self.calculate_spill_bounds(r, c, text_width, col_width, eff_h="left")
        return right_c - c + 1

    def calculate_spill_bounds(
        self,
        r: int,
        c: int,
        text_width: float,
        col_width: int,
        eff_h: str,
        indent_px: int = 0,
        min_col: int = 0,
        max_col: int | None = None,
        merge_by_cell: dict[tuple[int, int], tuple[int, int, int, int]] | None = None,
    ) -> tuple[int, int]:
        """Calculate inclusive (left_col, right_col) spill bounds for unwrapped text."""
        avail = col_width - 6 - indent_px
        if text_width <= avail:
            return (c, c)

        upper_col = (
            self.geometry_mapper.max_cols - 1
            if max_col is None
            else min(max_col, self.geometry_mapper.max_cols - 1)
        )
        lower_col = max(0, min_col)
        left_c = c
        right_c = c

        if eff_h in ("left", "general"):
            accumulated = col_width
            curr_c = c + 1
            steps = 0
            while (
                accumulated < text_width + 6 + indent_px
                and curr_c <= upper_col
                and steps < 200
                and self._is_empty_for_spill(r, curr_c, merge_by_cell)
            ):
                accumulated += self.geometry_mapper.col_size(curr_c)
                right_c = curr_c
                curr_c += 1
                steps += 1
        elif eff_h == "right":
            accumulated = col_width
            curr_c = c - 1
            steps = 0
            while (
                accumulated < text_width + 6 + indent_px
                and curr_c >= lower_col
                and steps < 200
                and self._is_empty_for_spill(r, curr_c, merge_by_cell)
            ):
                accumulated += self.geometry_mapper.col_size(curr_c)
                left_c = curr_c
                curr_c -= 1
                steps += 1
        elif eff_h in ("center", "centerContinuous"):
            need = max(0.0, (text_width - max(0, col_width - 6)) / 2.0)
            extra_r = 0
            curr_c = c + 1
            steps = 0
            while (
                extra_r < need + 3
                and curr_c <= upper_col
                and steps < 200
                and self._is_empty_for_spill(r, curr_c, merge_by_cell)
            ):
                extra_r += self.geometry_mapper.col_size(curr_c)
                right_c = curr_c
                curr_c += 1
                steps += 1

            extra_l = 0
            curr_c = c - 1
            steps = 0
            while (
                extra_l < need + 3
                and curr_c >= lower_col
                and steps < 200
                and self._is_empty_for_spill(r, curr_c, merge_by_cell)
            ):
                extra_l += self.geometry_mapper.col_size(curr_c)
                left_c = curr_c
                curr_c -= 1
                steps += 1

        return (left_c, right_c)

    def consume_pending_reveal(self) -> None:
        """Scroll down to the opened sheet's active cell once (first paint after load).

        Excel 2010 scrolls such a sheet by rows (#968) but keeps column A in view, however
        far to the right the active cell is (#1083).
        """
        pending, self._reveal_on_paint = self._reveal_on_paint, None
        if pending is None:
            return
        model_ref, (r, _c) = pending
        if model_ref() is self.model:
            self.reveal(r, self.freeze_cols)
            self._snap_scroll_to_cells()

    def _snap_scroll_to_cells(self) -> None:
        """Scroll on to the next whole row and column, where Excel's scrolling stops."""
        geo = self.geometry_mapper
        fz_h = geo.row_pos(self.freeze_rows) if self.freeze_rows > 0 else 0
        fz_w = geo.col_pos(self.freeze_cols) if self.freeze_cols > 0 else 0
        self._updating_scrollbars = True  # not a scroll of the person's
        try:
            for bar, frozen, line_at, pos in (
                (self.verticalScrollBar(), fz_h, geo.find_row_at, geo.row_pos),
                (self.horizontalScrollBar(), fz_w, geo.find_col_at, geo.col_pos),
            ):
                at = bar.value() + frozen
                if bar.value() <= 0:
                    continue
                line = line_at(at)
                if pos(line) < at:
                    bar.setValue(pos(line + 1) - frozen)
        finally:
            self._updating_scrollbars = False
        self._sync_object_layer_offset()

    def reveal(self, r: int, c: int) -> None:
        """Ensure cell (r, c) is visible in the viewport by scrolling if needed."""
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        view_w, view_h = self._view_size()
        vw = max(1, view_w - self.row_header_width)
        vh = max(1, view_h - self.col_header_height)

        fz_r = self.freeze_rows
        fz_c = self.freeze_cols
        fz_r_h = self.geometry_mapper.row_pos(fz_r) if fz_r > 0 else 0
        fz_c_w = self.geometry_mapper.col_pos(fz_c) if fz_c > 0 else 0

        cell_top = self.geometry_mapper.row_pos(r)
        cell_bottom = cell_top + self.geometry_mapper.row_size(r)
        cell_left = self.geometry_mapper.col_pos(c)
        cell_right = cell_left + self.geometry_mapper.col_size(c)

        self._update_scrollbars(
            min_bottom=cell_bottom
            if (fz_r == 0 or r >= fz_r) and cell_bottom > self.verticalScrollBar().maximum() + vh
            else 0,
            min_right=cell_right
            if (fz_c == 0 or c >= fz_c) and cell_right > self.horizontalScrollBar().maximum() + vw
            else 0,
        )
        self._updating_scrollbars = True
        try:
            if fz_r > 0 and r < fz_r:
                # Pinned row: already visible at the top
                pass
            else:
                if cell_top < scroll_y + fz_r_h:
                    self.verticalScrollBar().setValue(max(0, cell_top - fz_r_h))
                elif cell_bottom > scroll_y + vh:
                    self.verticalScrollBar().setValue(cell_bottom - vh)

            if fz_c > 0 and c < fz_c:
                # Pinned column: already visible at the left
                pass
            else:
                if cell_left < scroll_x + fz_c_w:
                    self.horizontalScrollBar().setValue(max(0, cell_left - fz_c_w))
                elif cell_right > scroll_x + vw:
                    self.horizontalScrollBar().setValue(cell_right - vw)
        finally:
            self._updating_scrollbars = False
        self._update_scrollbars()
        self._sync_object_layer_offset()

    def cell_rect(self, r: int, c: int) -> QRect:
        """Return the visible QRect coordinates for cell (r, c) within the viewport."""
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        sp = self.split_pane_info()
        sp_c_w, sp_r_h, bar_w, bar_h, tl_sx, tl_sy = self._split_pane_geometry()

        if self.freeze_cols > 0 and c < self.freeze_cols:
            x = self.row_header_width + self.geometry_mapper.col_pos(c)
        elif sp is not None and sp_c_w > 0:
            active_pane = sp.get("active_pane")
            c_pos = self.geometry_mapper.col_pos(c)
            if active_pane in ("topLeft", "bottomLeft") and tl_sx <= c_pos < tl_sx + sp_c_w:
                x = self.row_header_width + c_pos - tl_sx
            else:
                x = self.row_header_width + sp_c_w + bar_w + c_pos - scroll_x
        else:
            x = self.row_header_width + self.geometry_mapper.col_pos(c) - scroll_x

        if self.freeze_rows > 0 and r < self.freeze_rows:
            y = self.col_header_height + self.geometry_mapper.row_pos(r)
        elif sp is not None and sp_r_h > 0:
            active_pane = sp.get("active_pane")
            r_pos = self.geometry_mapper.row_pos(r)
            if active_pane in ("topLeft", "topRight") and tl_sy <= r_pos < tl_sy + sp_r_h:
                y = self.col_header_height + r_pos - tl_sy
            else:
                y = self.col_header_height + sp_r_h + bar_h + r_pos - scroll_y
        else:
            y = self.col_header_height + self.geometry_mapper.row_pos(r) - scroll_y

        w = self.geometry_mapper.col_size(c)
        h = self.geometry_mapper.row_size(r)
        return QRect(x, y, w, h)

    # ---- printing -----------------------------------------------------------
    _printing: bool = False
    _print_gridlines: bool = False
    _print_font_factor: float = 1.0
    _print_device: Any = None

    _COMMENT_NOTE_BG = QColor(0xFF, 0xFF, 0xE1)
    _COMMENT_GAP = 14

    # -------------------------------------------------------------------------
    # Keyboard Navigation & IME Subsystem
    # -------------------------------------------------------------------------
    def inputMethodQuery(self, query: Qt.InputMethodQuery) -> Any:
        """Report IME enablement and active cell rect for OS candidate window placement."""
        if query == Qt.InputMethodQuery.ImEnabled:
            return not self._read_only
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            r, c = self.selection.active_cell
            rect = self.cell_rect(r, c)
            if rect.isNull() or rect.width() <= 0 or rect.height() <= 0:
                rect = QRect(self.row_header_width, self.col_header_height, 80, 22)
            return QRect(rect.left() + 2, rect.top() + 2, 2, max(16, rect.height() - 4)).translated(
                self.viewport().pos()
            )
        return super().inputMethodQuery(query)

    @guard_qt_event("spreadsheet_grid", "input_method")
    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        """Start inline editing on the active cell and forward IME composition."""
        if self.editor_controller is None:
            super().inputMethodEvent(event)
            return
        if not (event.preeditString() or event.commitString()):
            super().inputMethodEvent(event)
            return
        if self.refuse_typing():
            event.accept()
            return
        from atboffice.modules.spreadsheet.views.editor_controller import EditorMode

        r, c = self.selection.active_cell
        if not self.editor_controller.is_active:
            self.editor_controller.begin_edit(r, c, mode=EditorMode.ENTER, initial_text="")
        editor = self.editor_controller.in_cell_editor
        editor.setFocus()
        QCoreApplication.sendEvent(editor, event)
        event.accept()

    @guard_qt_event("spreadsheet_grid", "key_press")
    def excel_shortcut_command(self, event: QKeyEvent) -> Callable[[], Any] | None:
        """Return the grid command an Excel shortcut key runs, or None.

        Every shortcut shown in the grid's context menus is handled here (or by a
        window action), so a hint never advertises a key that does nothing.
        """
        if self.editor_controller is not None and self.editor_controller.is_active:
            return None
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        K = Qt.Key
        if alt and not ctrl and key == K.Key_Down:
            return self.pick_list
        if not ctrl and not alt and shift and key == K.Key_F2:

            def comment() -> None:
                r, c = self.selection.active_cell
                if self.model.get_comment(r, c) is not None:
                    self.edit_comment(r, c)
                else:
                    self.insert_comment(r, c)

            return comment
        if not ctrl or alt:
            return None
        if key in (K.Key_ParenLeft,) or (shift and key == K.Key_9):
            return self.unhide_selected_rows
        if key in (K.Key_ParenRight,) or (shift and key == K.Key_0):
            return self.unhide_selected_cols
        if shift:
            if key in (K.Key_Plus, K.Key_Equal):
                return self.insert_cells_dialog
            return None
        table: dict[Any, Callable[[], Any]] = {
            K.Key_D: self.fill_down,
            K.Key_R: self.fill_right,
            K.Key_L: self.create_list,
            K.Key_0: self.hide_selected_cols,
            K.Key_9: self.hide_selected_rows,
            K.Key_Minus: self.delete_cells_dialog,
            K.Key_Plus: self.insert_cells_dialog,
        }
        return table.get(key)

    @staticmethod
    def _is_reading_key(event: QKeyEvent) -> bool:
        """Keys that select, move, copy or open the menu: all a read-only view has."""
        K, mods = Qt.Key, event.modifiers()
        if event.matches(QKeySequence.StandardKey.Copy):
            return True
        if mods & Qt.KeyboardModifier.AltModifier:
            return False
        chord = mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        shift = mods & Qt.KeyboardModifier.ShiftModifier
        key = event.key()
        if key in (K.Key_Up, K.Key_Down, K.Key_Left, K.Key_Right, K.Key_Home, K.Key_End):
            return True
        if key in (K.Key_PageUp, K.Key_PageDown, K.Key_Escape):
            return True
        if key in (K.Key_Return, K.Key_Enter, K.Key_Tab, K.Key_Backtab):
            return not chord
        if key == K.Key_A:
            return bool(chord)
        return bool((key == K.Key_Space and (chord or shift)) or (key == K.Key_F10 and shift))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        self._initial_active_reveal = None
        key = event.key()
        modifiers = event.modifiers()
        r, c = self.selection.active_cell

        # Esc cancels active drag or armed format painter
        if key == Qt.Key.Key_Escape:
            if self.border_pen is not None:
                win = editor_window(self)
                if hasattr(win, "set_border_pen"):
                    win.set_border_pen(None)
                event.accept()
                return
            if getattr(self, "_format_painter_window", None) is not None:
                self._format_painter_window._cancel_format_painter()
                event.accept()
                return
            if self._drag_mode != HitZone.NONE:
                self.cancel_drag(why="esc")
                event.accept()
                return

        if self._read_only and not self._is_reading_key(event):
            event.ignore()  # the window around a read-only view may have a use for it
            return
        if self._read_only and event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
            return

        # Excel shortcuts that the context menus advertise (Ctrl+D, Ctrl+9, Shift+F2, ...)
        command = self.excel_shortcut_command(event)
        if command is not None:
            command()
            event.accept()
            return

        # Excel navigation keys: Ctrl+Arrow, Home, PageDown, Shift+Space, F5, ... (#597)
        if self.editor_controller is None or not self.editor_controller.is_active:
            nav = self.navigation_key_command(event)
            if nav is not None:
                nav()
                event.accept()
                return

        # Shift+F10 to trigger shortcut context menu
        if key == Qt.Key.Key_F10 and bool(modifiers & Qt.KeyboardModifier.ShiftModifier):
            self.open_context_menu(reason=QContextMenuEvent.Reason.Keyboard)
            return

        # Ctrl+1 / Cmd+1 to open Format Cells dialog
        if (
            modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        ) and key == Qt.Key.Key_1:
            self.open_format_cells_dialog()
            return

        # Ctrl+Alt+V / Cmd+Alt+V to open Paste Special dialog
        if (
            (modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
            and bool(modifiers & Qt.KeyboardModifier.AltModifier)
            and key == Qt.Key.Key_V
        ):
            self.paste_special()
            return

        # F2 to start editing
        if key == Qt.Key.Key_F2:
            if self.editor_controller is not None and not self.editor_controller.is_active:
                self.editor_controller.begin_edit(r, c)
                return

        # Alt+Down to open List Validation dropdown
        if key == Qt.Key.Key_Down and (modifiers & Qt.KeyboardModifier.AltModifier):
            if self._dv_dropdown_rect is not None:
                self._open_dv_dropdown()
                return

        # Delete / Backspace to clear selection (undoable, protected, sparse-safe) or start edit
        if key == Qt.Key.Key_Delete:
            if self.editor_controller is not None and not self.editor_controller.is_active:
                self.clear_contents()
                self.viewport().update()
                return

        if key == Qt.Key.Key_Backspace:
            if self.editor_controller is not None and not self.editor_controller.is_active:
                if self.refuse_typing():
                    return
                from atboffice.modules.spreadsheet.views.editor_controller import EditorMode

                self.editor_controller.begin_edit(r, c, mode=EditorMode.ENTER, initial_text="")
                return

        # Printable character starts typing in-cell
        text = event.text()
        if (
            text
            and text.isprintable()
            and not (
                modifiers
                & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier
                )
            )
        ):
            if self.editor_controller is not None and not self.editor_controller.is_active:
                if self.refuse_typing():
                    return
                from atboffice.modules.spreadsheet.views.editor_controller import EditorMode

                self.editor_controller.begin_edit(r, c, mode=EditorMode.ENTER, initial_text=text)
                return

        # Ctrl+A / Cmd+A Select All
        if key == Qt.Key.Key_A and (
            modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        ):
            self.selection.select_all()
            self.viewport().update()
            return

        # Arrow navigation; Enter/Tab cycle inside a selection (Shift reverses)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.advance_entry(-1 if shift else 1, 0)
            return
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.advance_entry(0, -1 if shift or key == Qt.Key.Key_Backtab else 1)
            return
        dr, dc = 0, 0
        extend_sel = shift
        if key == Qt.Key.Key_Up:
            dr = -1
        elif key == Qt.Key.Key_Down:
            dr = 1
        elif key == Qt.Key.Key_Left:
            dc = -1
        elif key == Qt.Key.Key_Right:
            dc = 1

        if dr != 0 or dc != 0:
            # Step off the far edge of a merged range, not into its hidden cells.
            m = self.merge_rect(r, c)
            if m is not None:
                r = m[2] if dr > 0 else m[0] if dr < 0 else r
                c = m[3] if dc > 0 else m[1] if dc < 0 else c
            target_r = max(0, min(self.geometry_mapper.max_rows - 1, r + dr))
            target_c = max(0, min(self.geometry_mapper.max_cols - 1, c + dc))

            if extend_sel:
                self.extend_selection_to(target_r, target_c)
            else:
                self.select_at(target_r, target_c)
                target_r, target_c = self.selection.active_cell

            self.reveal(target_r, target_c)
            self.cell_selected.emit(target_r, target_c)
            self.viewport().update()
            return

        super().keyPressEvent(event)

    # -- merged ranges: selection snaps to whole merges ------------------------

    def merge_rect(self, r: int, c: int) -> tuple[int, int, int, int] | None:
        """The merged range holding (r, c), if any."""
        get = getattr(self.model, "get_merge_range", None)
        return get(r, c) if get is not None else None

    def _protection_attrs(self) -> dict[str, Any] | None:
        """The sheetProtection attributes when the sheet is protected, else None."""
        prot = getattr(self.model, "protection", None)
        if not prot or not prot.get("enabled", False):
            return None
        return prot.get("attrs", {}) or {}

    def cell_locked(self, r: int, c: int) -> bool:
        """True when the sheet is protected and (r, c) is a locked cell."""
        if self.model.is_chartsheet:
            return True
        if self._protection_attrs() is None:
            return False
        cell = self.model.get_cell(r, c)
        if cell is None:  # an empty cell has the format of its row or column
            style = getattr(self.model, "style_template", None)
            cell = style(r, c) if style is not None else None
        return cell is None or bool(getattr(cell, "locked", True))

    def formula_hidden(self, r: int, c: int) -> bool:
        """Format Cells > Protection > Hidden on a protected sheet hides the formula."""
        if self._protection_attrs() is None:
            return False
        cell = self.model.get_cell(r, c)
        return cell is not None and bool(getattr(cell, "hidden", False))

    def can_select(self, r: int, c: int) -> bool:
        """selectLockedCells / selectUnlockedCells of a protected sheet."""
        attrs = self._protection_attrs()
        if attrs is None:
            return True
        if attrs.get("selectUnlockedCells") in ("1", "true"):
            return False
        return not (attrs.get("selectLockedCells") in ("1", "true") and self.cell_locked(r, c))

    def guard_cell(self, r: int, c: int) -> bool:
        """Warn and return True when (r, c) may not be edited."""
        if self._read_only:
            return True  # refused without a warning
        if not self.cell_locked(r, c):
            return self.guard_pivot_table([(r, c, r, c)])
        return self.guard_protect(cell_edit=self.model.is_chartsheet)

    def select_at(self, r: int, c: int) -> None:
        """Select (r, c); inside a merge, select the whole merge with its top-left active."""
        if not self.can_select(r, c):
            return
        m = self.merge_rect(r, c)
        if m is None:
            self.selection.select_cell(r, c)
        else:
            self.selection.select_block(*m)

    def extend_selection_to(self, r: int, c: int) -> None:
        """Shift-extend to (r, c), widening the range until no merge is cut in half."""
        self.selection.extend_to(r, c)
        rg = self.selection.primary_range
        r1, c1, r2, c2 = rg.min_r, rg.min_c, rg.max_r, rg.max_c
        merges = getattr(self.model, "merges", [])
        changed = True
        while changed:
            changed = False
            for m in merges:
                if m[2] < r1 or m[0] > r2 or m[3] < c1 or m[1] > c2:
                    continue
                n = (min(r1, m[0]), min(c1, m[1]), max(r2, m[2]), max(c2, m[3]))
                if n != (r1, c1, r2, c2):
                    r1, c1, r2, c2 = n
                    changed = True
        if (r1, c1, r2, c2) != (rg.min_r, rg.min_c, rg.max_r, rg.max_c):
            self.selection.grow_last_range(SelectionRange(r1, c1, r2, c2))

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Handle viewport focus loss by cancelling any in-progress drag."""
        if self._drag_mode != HitZone.NONE:
            self.cancel_drag(why="blur")
        super().focusOutEvent(event)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Filter events on child viewport to capture focus loss during drags."""
        if watched == self.viewport() and event.type() == QEvent.Type.FocusOut:
            if self._drag_mode != HitZone.NONE:
                self.cancel_drag(why="blur")
        return super().eventFilter(watched, event)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Clean up drag resources, auto-scroll timers, and active state on widget close."""
        self.cancel_drag(why="close")
        super().closeEvent(event)

    # -------------------------------------------------------------------------
    # Context Menu Actions & Guard Protection
    # -------------------------------------------------------------------------
    def set_read_only(self, enabled: bool) -> None:
        """Let people select and copy cells, and follow links, but change nothing (#1348)."""
        self.cancel_drag(why="api")
        self._read_only = bool(enabled)
        self.viewport().unsetCursor()
        self.viewport().update()

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self._read_only

    def guard_protect(self, allow_key: str | None = None, cell_edit: bool = False) -> bool:
        """Check worksheet protection and alert if mutation is restricted.

        The rules are :func:`commands.protection.protection_error`'s, so an edit
        made here and the same edit sent as a command are refused alike.
        """
        if self._read_only:
            return True  # refused without a warning
        from atboffice.modules.spreadsheet.commands.protection import (
            PROTECTED_TITLE,
            protection_error,
            refusal_text,
        )

        rects = None
        if cell_edit:
            rects = [(rg.min_r, rg.min_c, rg.max_r, rg.max_c) for rg in self.selection.ranges]
        error = protection_error(self.model, allow_key, rects)
        while error is not None and rects and self._open_edit_range(rects):
            error = protection_error(self.model, allow_key, rects)
        if error is None:
            return False
        if error.detail.get("reason") == "chartsheet":
            QMessageBox.information(self, safe_tr("Ledger"), error.message)
        elif error.detail.get("reason") == "sheet":
            QMessageBox.information(self, safe_tr(PROTECTED_TITLE), error.message)
        else:
            in_ribbon = getattr(editor_window(self), "is_ribbon_mode", None)
            text = refusal_text(error, ribbon=bool(in_ribbon is not None and in_ribbon()))
            QMessageBox.warning(self, safe_tr(PROTECTED_TITLE), text)
        return True

    def guard_pivot_table(self, rects: list[tuple[int, int, int, int]] | None = None) -> bool:
        """Warn and return True when changing what ``rects`` hold would change a PivotTable.

        ``rects`` are the selected ranges when None. Asked apart from :meth:`guard_protect`,
        which also guards comments and objects: those may be edited over a PivotTable.
        """
        if self._read_only:
            return True  # refused without a warning
        from atboffice.modules.spreadsheet.commands.protection import pivot_table_error

        if rects is None:
            rects = [(rg.min_r, rg.min_c, rg.max_r, rg.max_c) for rg in self.selection.ranges]
        error = pivot_table_error(self.model, rects)
        if error is None:
            return False
        QMessageBox.warning(self, safe_tr("Ledger"), error.message)
        return True

    def guard_pivot_fill(self, src: SelectionRange, dest: SelectionRange) -> bool:
        """:meth:`guard_pivot_table` for a fill from ``src`` over ``dest``.

        A fill writes what it adds to ``src``, and clears what it takes away; a table that
        is only read may be the source.
        """
        rects = _outside(dest, src) + _outside(src, dest)
        return bool(rects) and self.guard_pivot_table(rects)

    def refuse_typing(self, rects: list[tuple[int, int, int, int]] | None = None) -> bool:
        """:meth:`guard_protect` for one keystroke: a word typed gets one warning, not many.

        Keystrokes that follow a refused one in the same cell without a pause are
        refused silently. ``rects`` are the cells typed into (the selection when None).
        """
        if self._read_only:
            return True  # refused without a warning
        from atboffice.modules.spreadsheet.commands.protection import (
            pivot_table_error,
            protection_error,
        )

        typed = rects
        if rects is None:
            rects = [(rg.min_r, rg.min_c, rg.max_r, rg.max_c) for rg in self.selection.ranges]
        if typed is None:
            # Protection asks about all of the selection, a PivotTable about the cell typed
            # into: the selection may well run across the table.
            typed = [self.selection.active_cell * 2]
        if protection_error(self.model, None, rects) is None and not pivot_table_error(
            self.model, typed
        ):
            self._refused_typing = None
            return False
        where = (id(self.model), self.selection.active_cell)
        last = self._refused_typing
        if last is None or last[0] != where or time.monotonic() - last[1] > TYPING_PAUSE_S:
            if not self.guard_protect(cell_edit=True) and not self.guard_pivot_table(typed):
                return False  # the password of an edit range was given
        # Counted from here, so the time the warning stayed open is not a pause.
        self._refused_typing = (where, time.monotonic())
        return True

    def _open_edit_range(self, rects: list[tuple[int, int, int, int]]) -> bool:
        """Ask for the password of the edit range the cells are in; whether it was right."""
        from atboffice.modules.spreadsheet.models.edit_ranges import OPENED, closed_at
        from atboffice.modules.spreadsheet.protection_hash import verify_password

        if getattr(self.model, "protected", False):
            return False
        er = next((er for rect in rects if (er := closed_at(self.model, *rect[:2]))), None)
        if er is None:
            return False
        text, ok = QInputDialog.getText(
            self,
            safe_tr("取消锁定区域"),
            safe_tr("要更改的单元格有密码保护。请输入密码:"),
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            return False
        if not verify_password(er.attrs, text):
            QMessageBox.warning(self, safe_tr("取消锁定区域"), safe_tr("密码不正确。"))
            return False
        self.model.extra.setdefault(OPENED, set()).add(er.key)
        return True

    # -------------------------------------------------------------------------
    # Undo / redo
    # -------------------------------------------------------------------------

    def selection_scope(self, margin: int = 1) -> list[SelectionRange]:
        """The selected ranges grown by ``margin`` cells (borders reach neighbours)."""
        return [
            SelectionRange(
                max(0, rg.min_r - margin),
                max(0, rg.min_c - margin),
                rg.max_r + margin,
                rg.max_c + margin,
            )
            for rg in self.selection.ranges
        ]

    @contextmanager
    def undoable_edit(
        self,
        action: str = "edit",
        *,
        scope: str | list[SelectionRange] = "sheet",
        label: str | None = None,
    ) -> Iterator[None]:
        """Record every change made inside the block as one undo step.

        ``scope`` is ``"sheet"`` (any cell may change), ``"selection"`` (only the
        selected cells and their neighbours) or explicit ranges. Edits nest: an
        inner edit is part of the outer step.
        """
        if self._edit_depth or not self.history.is_recording:
            self._edit_depth += 1
            try:
                yield
            finally:
                self._edit_depth -= 1
            return
        if scope == "selection":
            ranges: list[SelectionRange] | None = self.selection_scope()
        elif scope == "sheet":
            ranges = None
        else:
            ranges = list(scope)
        before = self._snapshot_state(ranges)
        self._edit_depth += 1
        try:
            with self.history.paused():
                yield
        finally:
            self._edit_depth -= 1
        self._commit_undo(before, action, label)

    def _snapshot_state(
        self, scope: list[SelectionRange] | SelectionRange | None = None
    ) -> dict[str, Any]:
        """Capture the state an edit may change, for :meth:`_commit_undo`.

        ``scope`` limits the cells copied to the ranges the edit touches; with
        None every cell of the sheet is copied. Merges, comments and links are
        small and always copied. The work is the shared
        :class:`SpreadsheetDiffRecorder`'s, so a grid edit and a Ledger command
        record identical steps.
        """
        return _RECORDER.snapshot(self.model, scope, self.selection.snapshot())

    def _commit_undo(
        self, before_state: dict[str, Any], action: str = "edit", label: str | None = None
    ) -> bool:
        """Record the change since ``before_state`` as one undo step (changed cells only).

        Returns False, and records nothing, when nothing changed.
        """
        before_state.setdefault("sheet", self.model)
        entry = _RECORDER.diff(before_state, action, label, self.selection.snapshot())
        if entry is None:
            return False
        self._record_entry(entry)
        self.mark_dirty()
        self.viewport().update()
        return True

    def _record_entry(self, entry: dict[str, Any]) -> None:
        """Push an already-applied change described by ``entry`` onto the history.

        Entries holding whole-sheet ``before_cells`` / ``after_cells`` copies are
        reduced to the cells that changed before they are stored.
        """
        from atboffice.ui.components.undo_history import entry_label

        entry.setdefault("sheet", self.model)
        _RECORDER.compact(entry)
        wb = self._resolve_workbook()
        # Saved even when a cell or a column width was changed in place (see mark_dirty).
        entry["sheet"].dirty = True
        if wb is not None and hasattr(wb, "dirty"):
            wb.dirty = True
        if wb is not None and hasattr(wb, "note_changes"):
            wb.note_changes(getattr(entry["sheet"], "name", ""), _RECORDER.changed_cells(entry))
        self.history.record(
            entry_label(entry),
            lambda: self._apply_entry(entry, undo=True),
            lambda: self._apply_entry(entry, undo=False),
            data=entry,
        )

    def mark_dirty(self) -> None:
        """Mark workbook as modified.

        The ``.xlsx`` writer copies the sheets of an unchanged workbook from the file it was
        opened from, so the model has to know too, not only the window.
        """
        if getattr(self, "workbook", None):
            self.workbook.dirty = True
        win = editor_window(self)
        if hasattr(win, "set_modified"):
            win.set_modified(True)

    # -------------------------------------------------------------------------
    # PivotTable Integration (Detection, Rendering, Refresh & Filter Dropdowns)
    # -------------------------------------------------------------------------

    def move_to_edge(self, dr: int, dc: int) -> None:
        """Jump selection to data region boundary in direction (dr, dc).

        Matches Excel/VibeOffice double-click parity.
        """
        r, c = self.selection.active_cell
        max_r = self.geometry_mapper.max_rows - 1
        max_c = self.geometry_mapper.max_cols - 1

        curr_cell = self.model.get_cell(r, c)
        curr_has_data = curr_cell is not None and (
            curr_cell.value is not None or curr_cell.formula is not None
        )

        nr, nc = r, c
        while 0 <= nr + dr <= max_r and 0 <= nc + dc <= max_c:
            nxt = self.model.get_cell(nr + dr, nc + dc)
            nxt_has_data = nxt is not None and (nxt.value is not None or nxt.formula is not None)
            if curr_has_data and not nxt_has_data:
                break
            if not curr_has_data and nxt_has_data:
                nr += dr
                nc += dc
                break
            nr += dr
            nc += dc

        self.selection.select_cell(nr, nc)
        self.reveal(nr, nc)
        self.cell_selected.emit(nr, nc)
        self.viewport().update()

    @edits(False)
    def undo(self) -> bool:
        """Undo the last spreadsheet edit operation."""
        return self.history.undo()

    @edits(False)
    def redo(self) -> bool:
        """Redo the last undone spreadsheet edit operation."""
        return self.history.redo()

    def _activate_sheet(self, sheet: Any) -> None:
        """Show ``sheet`` before one of its edits is undone or redone."""
        if sheet is None or sheet is self.model:
            return
        wb = self._resolve_workbook()
        if wb is None or not hasattr(wb, "sheet_index"):
            return
        idx = wb.sheet_index(sheet)
        if idx >= 0:
            wb.set_active_sheet_index(idx)

    def _recalculate(self) -> None:
        if hasattr(self.model, "recalculate"):
            self.model.recalculate()
        elif getattr(self, "workbook", None) is not None and hasattr(self.workbook, "recalculate"):
            self.workbook.recalculate()

    def _recalculate_after(self, cells: Iterable[tuple[int, int]]) -> None:
        """Bring formulas up to date after ``cells`` of the shown sheet changed."""
        wb = self._resolve_workbook()
        if (
            wb is not None
            and hasattr(wb, "recalculate_cells")
            and any(sh is self.model for sh in getattr(wb, "sheets", None) or ())
        ):
            wb.recalculate_cells(self.model.name, list(cells))
        else:
            self._recalculate()

    def _apply_entry(self, cmd: dict[str, Any], *, undo: bool) -> None:
        """Move the model to the ``before`` (undo) or ``after`` (redo) side of ``cmd``."""
        side = "before" if undo else "after"
        self._activate_sheet(cmd.get("sheet"))
        action = cmd.get("action")
        if action == "filter":
            from atboffice.modules.spreadsheet.models.filter_model import (
                ColumnFilter,
                apply_auto_filter,
            )

            af = cmd["af"]
            af.cols = {
                c: ColumnFilter(**(vars(cf) if hasattr(cf, "__dict__") else cf))
                if isinstance(cf, ColumnFilter)
                else cf
                for c, cf in cmd[f"{side}_cols"].items()
            }
            apply_auto_filter(self.model, af)
            self._update_filter_status(af)
            self._update_scrollbars()
            self.viewport().update()
            return
        if action in ("col_resize", "row_resize"):
            setter = (
                self.geometry_mapper.set_col_width
                if action == "col_resize"
                else self.geometry_mapper.set_row_height
            )
            for idx, size in cmd[f"{side}_sizes"].items():
                setter(idx, size)
            self._update_scrollbars()
            self.viewport().update()
            return

        cells = cmd.get(f"{side}_delta_cells")
        restored = _RECORDER.apply(self.model, cmd, undo=undo)
        if restored & {"geometry", "row_heights"}:
            self._update_scrollbars()
        if action == "total_row":
            win = editor_window(self)
            if hasattr(win, "_total_row_active"):
                active = cmd.get("active", True)
                win._total_row_active = (not active) if undo else active
                if hasattr(win, "action_registry"):
                    win.action_registry.set_checked("totalRow", win._total_row_active)
        if cmd.get(f"{side}_sel"):
            self.selection.restore_snapshot(cmd[f"{side}_sel"])
        if cells:
            self._recalculate_after(_RECORDER.changed_cells(cmd))
        self.mark_dirty()
        self.viewport().update()
