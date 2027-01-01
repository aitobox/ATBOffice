# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""High-performance interactive SlideCanvasView and SlideScene for Lectern."""

from __future__ import annotations

import copy
import math
import uuid
from typing import Any

import shiboken6
from PySide6.QtCore import (
    QBuffer,
    QIODevice,
    QPointF,
    QRect,
    QRectF,
    QSignalBlocker,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QInputMethodEvent,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QShowEvent,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsSceneMouseEvent,
    QGraphicsView,
    QMenu,
    QWidget,
)

from atboffice.core.editor_window import editor_window
from atboffice.core.fault_guard import guard_qt_event, is_alive, safe_single_shot
from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable, package_available
from atboffice.core.read_only import edits
from atboffice.drawing.shape_gallery import new_shape_name
from atboffice.modules.presentation.models.comment import Comment
from atboffice.modules.presentation.models.placeholder_resolver import (
    apply_cascading_placeholder_styles,
    resolve_unoverridden_placeholders,
)
from atboffice.modules.presentation.models.shape import (
    Fill,
    Line,
    Shape,
    ensure_unique_shape_ids,
    iter_shapes,
)
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.tools import arrange
from atboffice.modules.presentation.tools.pictures import picture_shape_from_bytes
from atboffice.modules.presentation.views.background_renderer import paint_fill_rect
from atboffice.modules.presentation.views.comment_overlay import (
    CommentCardWidget,
    CommentMarkerItem,
)
from atboffice.modules.presentation.views.geometry_helper import (
    calculate_connector_route,
    connector_local_endpoints,
    create_shape_path,
)
from atboffice.modules.presentation.views.shape_clipboard import (
    SHAPES_MIME,
    paste_offset,
    shapes_from_mime,
    shapes_to_mime,
)
from atboffice.modules.presentation.views.shape_item import (
    ShapeGraphicsItem,
    is_text_editable_shape,
)
from atboffice.modules.presentation.views.smart_guides import SmartGuideController
from atboffice.modules.presentation.views.text_editor import (
    calculate_shape_autofit_size,
    measure_text_body_height,
    pt_to_scene_pt,
)


class SlideScene(QGraphicsScene):
    """QGraphicsScene representing a single Slide canvas with Smart Guides & layout tools."""

    selectionChangedCustom = Signal()
    commentClicked = Signal(object)
    shapeCreated = Signal(object)
    toolChanged = Signal(object)
    #: Other cells of the selected table were picked.
    cellSelectionChanged = Signal()
    #: The slide's shapes were edited on the canvas (moved, resized, deleted...).
    contentEdited = Signal()
    #: Selected shapes were moved with the arrow keys (consecutive nudges are one undo step).
    nudged = Signal()

    def __init__(
        self,
        slide: Slide | None = None,
        slide_width: float | Any = 960.0,
        slide_height: float = 540.0,
        presentation: Any | None = None,
        parent: QWidget | None = None,
        *,
        show_placeholder_prompts: bool = True,
        export_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        if presentation is None and hasattr(slide_width, "w") and hasattr(slide_width, "h"):
            presentation = slide_width
            slide_width = presentation.w
            slide_height = presentation.h
        self.slide_width = float(slide_width)
        self.slide_height = float(slide_height)
        self.presentation = presentation
        self.slide: Slide = slide or Slide(id=f"sl_{uuid.uuid4().hex[:8]}")

        self.current_tool: dict[str, Any] | None = None
        self._is_drawing_shape: bool = False
        self._draw_start_pos: QPointF | None = None
        self._draw_preview_item: QGraphicsPathItem | None = None

        self.guide_controller = SmartGuideController(snap_threshold=6.0)
        self._items_by_id: dict[str, ShapeGraphicsItem] = {}
        self._comment_items: list[CommentMarkerItem] = []
        self._is_dragging_item = False
        self._dragged_item: ShapeGraphicsItem | None = None
        self._drag_start_pos: QPointF | None = None
        self._active_connector_updates: set[str] = set()
        self._is_loading_slide: bool = False
        # Empty placeholders show prompt text and a dashed outline: an editing aid
        # only. Scenes rendered for print or export turn this off.
        self.show_placeholder_prompts: bool = show_placeholder_prompts
        self._read_only: bool = False
        self.export_mode: bool = export_mode
        self.show_grid: bool = False
        self.show_guides: bool = False
        self.show_table_gridlines: bool = False
        self.show_markup: bool = True  # comment markers
        self.grid_spacing: float = 36.0  # points
        self.snap_to_grid: bool = False
        self.snap_to_objects: bool = True
        # Model state of the slide's shapes when last loaded or reported as edited, so a
        # geometryChanged that really changed the model is reported exactly once.
        self._press_fingerprint: dict[str, tuple[Any, ...]] | None = None
        self._model_fingerprint: dict[str, tuple[Any, ...]] = {}
        self._model_check_pending = False
        self.contentEdited.connect(self.remember_model_state)

        self._update_scene_rect()
        self.load_slide(self.slide)
        self.selectionChanged.connect(self._on_qt_selection_changed)

    def set_read_only(self, enabled: bool) -> None:
        """Let people select and copy shapes and their text, but change nothing (#1348)."""
        enabled = bool(enabled)
        if enabled == self._read_only:
            return
        self.finish_active_text_editing(commit=True)
        if self.current_tool is not None:
            self.set_drawing_tool(None)
        self._read_only = enabled
        self.load_slide(self.slide)  # every item gets the flags of the mode

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self._read_only

    def _on_qt_selection_changed(self) -> None:
        if is_alive(self):
            self.selectionChangedCustom.emit()

    def _update_scene_rect(self) -> None:
        """Keep a fixed pasteboard margin around the slide, whatever its size."""
        self.setSceneRect(
            -150.0,
            -100.0,
            self.slide_width + 300.0,
            self.slide_height + 200.0,
        )

    def set_slide_size(self, width: float, height: float) -> None:
        """Resize the slide and its pasteboard.

        Non-default slide sizes (B4, A4, letter, custom) arrive after the scene was
        built at 960x540; without resizing the scene rect the slide sits off-centre
        and its lower edge is clipped by the view.
        """
        try:
            w = float(width)
            h = float(height)
        except (TypeError, ValueError):
            return
        if w <= 0.0 or h <= 0.0:
            return
        self.slide_width = w
        self.slide_height = h
        self._update_scene_rect()

    def finish_active_text_editing(self, commit: bool = True) -> None:
        """Safely finish or cancel any in-place text editor currently active on the scene."""
        for item in list(self._items_by_id.values()):
            if not shiboken6.isValid(item):
                continue
            if getattr(item, "is_editing_text", False):
                ed = getattr(item, "_text_editor", None)
                if ed is not None and shiboken6.isValid(ed):
                    if commit:
                        ed.commit_and_finish()
                    else:
                        ed.cancel_editing()
                if shiboken6.isValid(item) and getattr(item, "is_editing_text", False):
                    item.finish_text_editing()
        self.clearFocus()

    def has_active_text_editing(self) -> bool:
        """Return True while any shape on this slide is being edited in place."""
        return any(
            shiboken6.isValid(item) and getattr(item, "is_editing_text", False)
            for item in self._items_by_id.values()
        )

    def sync_active_text_editing(self) -> None:
        """Write in-progress editor text back to its shape model without ending the edit."""
        for item in list(self._items_by_id.values()):
            if not shiboken6.isValid(item) or not getattr(item, "is_editing_text", False):
                continue
            ed = getattr(item, "_text_editor", None)
            if ed is not None and shiboken6.isValid(ed):
                if hasattr(ed, "sync_to_model"):
                    ed.sync_to_model()
                elif hasattr(ed, "to_text_body"):
                    ed.model.text = ed.to_text_body()

    def load_slide(self, slide: Slide) -> None:
        """Load a slide model and populate graphics items safely."""
        # Typed text belongs to the slide being left: commit it before rebuilding.
        if (
            not getattr(self, "_is_loading_slide", False)
            and not getattr(self, "_committing_before_load", False)
            and self.has_active_text_editing()
        ):
            self._committing_before_load = True
            try:
                self.finish_active_text_editing(commit=True)
            finally:
                self._committing_before_load = False
        self.slide = slide
        self._is_loading_slide = True
        try:
            self.finish_active_text_editing(commit=False)

            with QSignalBlocker(self):
                self.clearSelection()
                self._items_by_id.clear()
                self._comment_items.clear()
                self._is_dragging_item = False
                self._dragged_item = None
                self._is_drawing_shape = False
                self._draw_start_pos = None
                self._draw_preview_item = None
                self.guide_controller.clear_guides(self)
                self.clear()

            design = self.presentation.get_design_for_slide(slide) if self.presentation else None

            # Add master decorations behind slide shapes if not hide_master
            if self.presentation and not getattr(slide, "hide_master", False) and design:
                is_title = getattr(slide, "layout", "text") == "title"
                if getattr(slide, "layout_hides_master", False):
                    decos = []
                elif is_title and getattr(design, "title_decorations", None):
                    decos = list(design.title_decorations)
                else:
                    decos = list(getattr(design, "decorations", None) or [])
                decos += list(getattr(slide, "layout_decos", None) or [])
                for d_idx, d_sh in enumerate(decos):
                    d_item = ShapeGraphicsItem(d_sh)
                    d_item.setZValue(-100.0 + d_idx)
                    d_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
                    d_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
                    self.addItem(d_item)

            # Slide shapes keep their own ids (made unique in the model, #708);
            # only the inherited placeholder copies drawn here are renamed.
            ensure_unique_shape_ids(slide.shapes)
            seen_ids: set[str] = {sh.id for sh in iter_shapes(slide.shapes)}

            # 1. Unoverridden layout and master placeholders
            if self.presentation and design:
                unoverridden = resolve_unoverridden_placeholders(slide, self.presentation)
                for u_idx, u_sh in enumerate(unoverridden):
                    if not u_sh.id or u_sh.id in seen_ids:
                        u_sh.id = f"{u_sh.id or 'ph'}_{u_idx}_{uuid.uuid4().hex[:6]}"
                    seen_ids.add(u_sh.id)
                    u_item = ShapeGraphicsItem(u_sh)
                    setattr(u_item, "_is_inherited_placeholder", True)
                    u_item.setZValue(-10.0 + u_idx)
                    u_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
                    self.addItem(u_item)
                    self._items_by_id[u_sh.id] = u_item

            # 2. Slide shapes
            for idx, sh in enumerate(slide.shapes):
                if sh.placeholder and design:
                    apply_cascading_placeholder_styles(sh, design)

                if sh.is_chart:
                    from atboffice.modules.presentation.views.chart_item import ChartGraphicsItem

                    item = ChartGraphicsItem(sh)
                else:
                    item = ShapeGraphicsItem(sh)
                item.setZValue(float(idx))
                item.setVisible(not sh.hidden)
                self.addItem(item)
                self._items_by_id[sh.id] = item

            for cm in slide.comments:
                marker = CommentMarkerItem(
                    cm,
                    self.presentation,
                    on_click=self._on_comment_marker_clicked,
                )
                marker.setVisible(self.show_markup)
                self.addItem(marker)
                self._comment_items.append(marker)
        finally:
            self._is_loading_slide = False
        # A press whose release never reached the scene must not silence later edits.
        self._press_fingerprint = None
        self.remember_model_state()
        self.selectionChanged.emit()

    def addItem(self, item: Any) -> None:  # noqa: N802 - Qt override
        if self._read_only and isinstance(item, ShapeGraphicsItem):
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        super().addItem(item)
        if isinstance(item, ShapeGraphicsItem):
            item.geometryChanged.connect(self._on_item_geometry_changed)

    def remember_model_state(self) -> None:
        """Take the current shapes as the unedited state (after a load or a reported edit)."""
        self._model_fingerprint = self.geometry_fingerprint()

    def _on_item_geometry_changed(self) -> None:
        # Mouse drags are reported once on release; loads change nothing the person did.
        if self._is_loading_slide or self._press_fingerprint is not None:
            return
        if not self._model_check_pending:
            self._model_check_pending = True
            safe_single_shot(0, self, self._report_model_change)

    def _report_model_change(self) -> None:
        self._model_check_pending = False
        if self._is_loading_slide or self._press_fingerprint is not None:
            return
        if not self._read_only and self.geometry_fingerprint() != self._model_fingerprint:
            self.contentEdited.emit()

    def cycle_selection(self, step: int) -> bool:
        """Select the next (step > 0) or previous selectable shape, wrapping around."""
        items = [
            it
            for sh in self.slide.shapes
            if (it := self._items_by_id.get(sh.id)) is not None
            and bool(it.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        ]
        if not items:
            return False
        selected = [it for it in items if it.isSelected()]
        if selected:
            pos = items.index(selected[-1 if step > 0 else 0]) + (1 if step > 0 else -1)
        else:
            pos = 0 if step > 0 else len(items) - 1
        target = items[pos % len(items)]
        self.clearSelection()
        target.setSelected(True)
        return True

    def _on_comment_marker_clicked(self, marker: CommentMarkerItem) -> None:
        self.commentClicked.emit(marker.comment)
        for v in self.views():
            if hasattr(v, "show_comment_card"):
                v.show_comment_card(marker.comment)

    @edits()
    def add_comment_at(self, x: float, y: float, text: str = "") -> Comment:
        """Create and add a new Comment at (x, y) coordinates."""
        pres = self.presentation
        author_id = "0"
        if pres:
            author = pres.get_or_create_author(safe_tr("审阅人"))
            author_id = author.id

        idx = 1
        for cm in self.slide.comments:
            if cm.author_id == author_id:
                idx = max(idx, cm.idx + 1)

        new_cm = Comment(
            id=f"cm_{uuid.uuid4().hex[:8]}",
            author_id=author_id,
            text=text,
            x=round(x, 2),
            y=round(y, 2),
            idx=idx,
        )
        self.slide.comments.append(new_cm)
        marker = CommentMarkerItem(
            new_cm,
            self.presentation,
            on_click=self._on_comment_marker_clicked,
        )
        self.addItem(marker)
        self._comment_items.append(marker)
        self.commentClicked.emit(new_cm)
        self.contentEdited.emit()
        self.update()
        return new_cm

    @edits()
    def remove_comment(self, comment: Comment) -> None:
        """Remove a comment and its marker item from the scene."""
        removed = False
        if comment in self.slide.comments:
            self.slide.comments.remove(comment)
            removed = True
        to_remove = [m for m in self._comment_items if m.comment == comment]
        for m in to_remove:
            self.removeItem(m)
            self._comment_items.remove(m)
            removed = True
        if removed:
            self.contentEdited.emit()
        self.update()

    def get_comment_markers(self) -> list[CommentMarkerItem]:
        return list(self._comment_items)

    def set_markup_visible(self, visible: bool) -> None:
        """Review > Show Markup: show or hide the comment markers."""
        self.show_markup = bool(visible)
        for marker in self._comment_items:
            marker.setVisible(self.show_markup)

    def get_shape_item(self, shape_id: str) -> ShapeGraphicsItem | None:
        return self._items_by_id.get(shape_id)

    def selected_shape_items(self) -> list[ShapeGraphicsItem]:
        return [item for item in self.selectedItems() if isinstance(item, ShapeGraphicsItem)]

    def update_connected_connectors(
        self,
        shape_id: str,
        _visited: set[str] | None = None,
    ) -> None:
        """Automatically recalculate connector endpoints and routes connected to shape_id."""
        visited = _visited if _visited is not None else self._active_connector_updates
        if shape_id in visited:
            return
        visited.add(shape_id)
        try:
            for item in list(self._items_by_id.values()):
                if not getattr(item.model, "is_connector", False):
                    continue
                if item.model.id in visited:
                    continue

                cxn_start = item.model.cxn_start
                cxn_end = item.model.cxn_end
                if not cxn_start and not cxn_end:
                    continue

                needs_update = False
                adj = item.model.adj or {}
                # Unrouted connectors: derive the free ends from the box and its flips.
                (ls_x, ls_y), (le_x, le_y) = connector_local_endpoints(
                    item.model.w, item.model.h, item.model.flip_h, item.model.flip_v
                )

                def _safe_site_idx(raw: Any) -> int:
                    try:
                        return int(raw) if raw is not None else 0
                    except (TypeError, ValueError):
                        return 0

                # Start point
                s_pt = None
                s_idx = None
                if cxn_start:
                    s_shape_id = cxn_start.get("id")
                    s_idx = _safe_site_idx(cxn_start.get("idx", 0))
                    target = self.get_shape_item(s_shape_id)
                    if target:
                        sites = target.get_connection_sites_scene()
                        if 0 <= s_idx < len(sites):
                            s_pt = sites[s_idx]
                            if s_shape_id == shape_id:
                                needs_update = True
                if s_pt is None:
                    p1 = adj.get("p1")
                    s_pt = (
                        (float(p1[0]), float(p1[1]))
                        if p1
                        else (item.model.x + ls_x, item.model.y + ls_y)
                    )

                # End point
                e_pt = None
                e_idx = None
                if cxn_end:
                    e_shape_id = cxn_end.get("id")
                    e_idx = _safe_site_idx(cxn_end.get("idx", 0))
                    target = self.get_shape_item(e_shape_id)
                    if target:
                        sites = target.get_connection_sites_scene()
                        if 0 <= e_idx < len(sites):
                            e_pt = sites[e_idx]
                            if e_shape_id == shape_id:
                                needs_update = True
                if e_pt is None:
                    p2 = adj.get("p2")
                    e_pt = (
                        (float(p2[0]), float(p2[1]))
                        if p2
                        else (item.model.x + le_x, item.model.y + le_y)
                    )

                if needs_update:
                    item.update_connector_endpoints(
                        s_pt,
                        e_pt,
                        site1_idx=s_idx,
                        site2_idx=e_idx,
                    )
        finally:
            visited.discard(shape_id)

    # ------------------------------------------------------------------
    # Background rendering (Slide paper & shadow)
    # ------------------------------------------------------------------
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        slide_rect = QRectF(0.0, 0.0, self.slide_width, self.slide_height)

        design = None
        if self.presentation and hasattr(self.presentation, "get_design_for_slide"):
            design = self.presentation.get_design_for_slide(self.slide)

        fill_to_paint = self.slide.bg
        if fill_to_paint is None and design and hasattr(design, "bg"):
            fill_to_paint = design.bg

        see_through = fill_to_paint is not None and fill_to_paint.alpha < 1.0
        if self.export_mode:
            if see_through:
                painter.fillRect(slide_rect, QColor("#FFFFFF"))
            paint_fill_rect(
                painter, slide_rect, fill_to_paint, design, getattr(self.slide, "clr_map_ovr", None)
            )
            return

        # Fill whole canvas workspace with workspace color (matching .vibeoffice --work: #B7C6E2)
        painter.fillRect(rect, QColor("#B7C6E2"))

        # Hard 3px drop shadow (lectern/index.html `box-shadow: 3px 3px 0 var(--page-shadow)`)
        shadow_rect = slide_rect.translated(3.0, 3.0)
        painter.fillRect(shadow_rect, QColor("#59657C"))
        if see_through:
            painter.fillRect(slide_rect, QColor("#FFFFFF"))  # the paper shows through

        paint_fill_rect(
            painter, slide_rect, fill_to_paint, design, getattr(self.slide, "clr_map_ovr", None)
        )

        # Thin border around slide
        border_pen = QPen(QColor(180, 180, 180), 1.0)
        painter.setPen(border_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(slide_rect)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        if self.show_guides:
            self._draw_guides(painter)
        if not self.show_grid:
            return
        slide_rect = QRectF(0.0, 0.0, self.slide_width, self.slide_height).intersected(rect)
        if slide_rect.isEmpty():
            return
        step = max(1.0, self.grid_spacing)
        while step * painter.worldTransform().m11() < 4.0:  # too dense to see: skip lines
            step *= 2.0
        painter.save()
        grid_pen = QPen(QColor(160, 160, 160, 110), 0.75, Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        x = step
        while x < self.slide_width:
            if slide_rect.left() - 1.0 <= x <= slide_rect.right() + 1.0:
                painter.drawLine(QPointF(x, 0.0), QPointF(x, self.slide_height))
            x += step
        y = step
        while y < self.slide_height:
            if slide_rect.top() - 1.0 <= y <= slide_rect.bottom() + 1.0:
                painter.drawLine(QPointF(0.0, y), QPointF(self.slide_width, y))
            y += step
        painter.restore()

    def _draw_guides(self, painter: QPainter) -> None:
        """The two drawing guides, through the middle of the slide."""
        painter.save()
        pen = QPen(QColor(110, 110, 110, 190), 0.0, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        cx, cy = self.slide_width / 2.0, self.slide_height / 2.0
        painter.drawLine(QPointF(cx, 0.0), QPointF(cx, self.slide_height))
        painter.drawLine(QPointF(0.0, cy), QPointF(self.slide_width, cy))
        painter.restore()

    @edits()
    def set_slide_background(self, fill: Fill | None, hide_master: bool = False) -> None:
        """Update the current slide's background and trigger a canvas repaint."""
        import copy

        self.slide.bg = copy.deepcopy(fill) if fill else None
        self.slide.hide_master = hide_master
        self.update()
        for v in self.views():
            v.viewport().update()

    # ------------------------------------------------------------------
    # Drawing Tool & Shape Creation
    # ------------------------------------------------------------------
    def set_drawing_tool(self, tool: dict[str, Any] | None) -> None:
        """Activate or cancel drawing tool mode."""
        if self._read_only:
            return
        self.current_tool = tool
        self._is_drawing_shape = False
        self._draw_start_pos = None
        self._clear_draw_preview()
        for v in self.views():
            if hasattr(v, "update_tool_cursor"):
                v.update_tool_cursor()
        self.toolChanged.emit(tool)

    def _create_shape_from_tool(self, tool: dict[str, Any], p0: QPointF, p1: QPointF) -> Shape:
        x0, y0 = p0.x(), p0.y()
        x1, y1 = p1.x(), p1.y()
        x = min(x0, x1)
        y = min(y0, y1)
        w = abs(x1 - x0)
        h = abs(y1 - y0)
        kind = tool.get("kind", "shape")
        geom = tool.get("geom", "rect")

        shape_id = f"sh_{uuid.uuid4().hex[:8]}"

        if kind == "text":
            w = max(w, 100.0)
            h = max(h, 28.8)
            new_sh = Shape(
                id=shape_id,
                type="text",
                geom="rect",
                x=round(x, 2),
                y=round(y, 2),
                w=round(w, 2),
                h=round(h, 2),
                fill=Fill.none(),
                line=Line.none(),
                text=TextBody.from_text(safe_tr("单击此处添加文本")),
            )
        elif kind == "line":
            if geom == "bentConnector":
                geom = "bentConnector2"
            is_conn = geom in (
                "straightConnector1",
                "bentConnector2",
                "bentConnector3",
                "bentConnector4",
                "bentConnector5",
                "curvedConnector2",
                "curvedConnector3",
                "curvedConnector4",
                "curvedConnector5",
            )
            cxn_start = None
            cxn_end = None
            snap_thresh = 15.0
            for item in self._items_by_id.values():
                if not getattr(item.model, "is_connector", False):
                    sites = item.get_connection_sites_scene()
                    for idx, (sx, sy) in enumerate(sites):
                        if math.hypot(x0 - sx, y0 - sy) <= snap_thresh and not cxn_start:
                            cxn_start = {"id": item.model.id, "idx": idx}
                            x0, y0 = sx, sy
                        if math.hypot(x1 - sx, y1 - sy) <= snap_thresh and not cxn_end:
                            cxn_end = {"id": item.model.id, "idx": idx}
                            x1, y1 = sx, sy

            x = min(x0, x1)
            y = min(y0, y1)
            w = max(1.0, abs(x1 - x0))
            h = max(1.0, abs(y1 - y0))

            if geom == "rightArrow" or tool.get("arrows") == "end":
                w = max(w, 60.0)
                h = max(h, 24.0)
                new_sh = Shape(
                    id=shape_id,
                    type="shape",
                    geom="rightArrow",
                    x=round(x, 2),
                    y=round(y, 2),
                    w=round(w, 2),
                    h=round(h, 2),
                    fill=Fill.solid("#4B9CD3"),
                    line=Line(color="#2E6B9E", width=1.0),
                )
            else:
                sh_geom = geom if is_conn else "line"
                adj_dict: dict[str, Any] = {
                    "p1": [round(x0, 2), round(y0, 2)],
                    "p2": [round(x1, 2), round(y1, 2)],
                }
                flip_h = x1 < x0
                flip_v = y1 < y0
                if is_conn:
                    s1 = cxn_start["idx"] if cxn_start else None
                    s2 = cxn_end["idx"] if cxn_end else None
                    route = calculate_connector_route(
                        (x0 - x, y0 - y),
                        (x1 - x, y1 - y),
                        geom=sh_geom,
                        site1_idx=s1,
                        site2_idx=s2,
                    )
                    adj_dict["route"] = [[round(rx, 2), round(ry, 2)] for rx, ry in route]
                    if s1 is not None:
                        adj_dict["site1"] = s1
                    if s2 is not None:
                        adj_dict["site2"] = s2
                    flip_h = False
                    flip_v = False
                line_obj = Line(color="#000000", width=1.5)
                if tool.get("head"):
                    line_obj.head = dict(tool["head"])
                if tool.get("tail"):
                    line_obj.tail = dict(tool["tail"])
                new_sh = Shape(
                    id=shape_id,
                    type="line",
                    geom=sh_geom,
                    x=round(x, 2),
                    y=round(y, 2),
                    w=round(w, 2),
                    h=round(h, 2),
                    flip_h=flip_h,
                    flip_v=flip_v,
                    fill=Fill.none(),
                    line=line_obj,
                    cxn_start=cxn_start,
                    cxn_end=cxn_end,
                    adj=adj_dict,
                )
        elif geom in ("ellipse", "oval"):
            w = max(w, 60.0)
            h = max(h, 60.0)
            new_sh = Shape(
                id=shape_id,
                type="shape",
                geom="ellipse",
                x=round(x, 2),
                y=round(y, 2),
                w=round(w, 2),
                h=round(h, 2),
                fill=Fill.solid("#5B9BD5"),
                line=Line(color="#41719C", width=1.0),
            )
        else:
            w = max(w, 60.0)
            h = max(h, 60.0)
            new_sh = Shape(
                id=shape_id,
                type="shape",
                geom=geom,
                x=round(x, 2),
                y=round(y, 2),
                w=round(w, 2),
                h=round(h, 2),
                fill=Fill.solid("#5B9BD5"),
                line=Line(color="#41719C", width=1.0),
            )

        named = "textbox" if kind == "text" else new_sh.geom
        new_sh.name = new_shape_name(named, (s.name for s in self.slide.shapes))
        self.slide.shapes.append(new_sh)
        item = ShapeGraphicsItem(new_sh)
        item.setZValue(float(len(self.slide.shapes) - 1))
        self.addItem(item)
        self._items_by_id[new_sh.id] = item
        item.setSelected(True)
        self.shapeCreated.emit(new_sh)
        self.update()
        return new_sh

    # ------------------------------------------------------------------
    # Mouse events & Smart Guide magnetic snapping
    # ------------------------------------------------------------------
    def geometry_fingerprint(self) -> dict[str, tuple[Any, ...]]:
        """The full model state (geometry, crop, flips, text, chart data...) of every shape."""
        return {sid: (repr(item.model),) for sid, item in self._items_by_id.items()}

    @guard_qt_event("lectern_scene", "mouse_press")
    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        self._press_fingerprint = self.geometry_fingerprint()
        if self.current_tool and event.button() == Qt.MouseButton.LeftButton:
            self.clearSelection()
            self._is_drawing_shape = True
            self._draw_start_pos = event.scenePos()
            self._start_draw_preview(self._draw_start_pos)
            event.accept()
            return

        view_tx = self.views()[0].transform() if self.views() else QTransform()
        item = self.itemAt(event.scenePos(), view_tx)
        # Commit any active text editor if clicked outside
        for it in list(self._items_by_id.values()):
            if it.is_editing_text and it != item and getattr(it, "_text_editor", None) != item:
                ed = getattr(it, "_text_editor", None)
                if ed is not None and shiboken6.isValid(ed):
                    # Commit typed text; finishing alone would silently discard it.
                    ed.commit_and_finish()
                if shiboken6.isValid(it) and it.is_editing_text:
                    it.finish_text_editing()

        if isinstance(item, ShapeGraphicsItem) and not self._read_only:
            self._dragged_item = item
            self._drag_start_pos = item.pos()
            self._is_dragging_item = True
        super().mousePressEvent(event)

    def _update_empty_placeholders(self) -> None:
        """Repaint prompts: they show or hide as objects move off and onto them."""
        for item in self._items_by_id.values():
            if is_alive(item) and item._is_empty_placeholder():
                item.update()

    def _start_draw_preview(self, pos: QPointF) -> None:
        self._clear_draw_preview()
        preview = QGraphicsPathItem()
        pen = QPen(QColor(0, 120, 215, 220), 1.5, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        preview.setPen(pen)
        preview.setZValue(9999.0)
        self.addItem(preview)
        self._draw_preview_item = preview
        self._update_draw_preview(pos)

    def _update_draw_preview(self, pos: QPointF) -> None:
        if self._draw_preview_item is None or not shiboken6.isValid(self._draw_preview_item):
            return
        if self._draw_start_pos is None:
            return
        tool = self.current_tool or {}
        kind = tool.get("kind", "shape")
        geom = str(tool.get("geom", "rect"))
        if geom == "bentConnector":
            geom = "bentConnector2"
        p0 = self._draw_start_pos
        path = QPainterPath()
        if kind == "line" and geom != "rightArrow":
            path.moveTo(p0)
            path.lineTo(pos)
        else:
            x = min(p0.x(), pos.x())
            y = min(p0.y(), pos.y())
            w = max(2.0, abs(pos.x() - p0.x()))
            h = max(2.0, abs(pos.y() - p0.y()))
            path = create_shape_path(geom, w, h)
            path.translate(x, y)
        self._draw_preview_item.setPath(path)

    def _clear_draw_preview(self) -> None:
        if self._draw_preview_item is not None and shiboken6.isValid(self._draw_preview_item):
            if self._draw_preview_item.scene() is self:
                self.removeItem(self._draw_preview_item)
        self._draw_preview_item = None

    @guard_qt_event("lectern_scene", "mouse_move")
    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._is_drawing_shape:
            self._update_draw_preview(event.scenePos())
            event.accept()
            return

        super().mouseMoveEvent(event)

        is_dragging = (
            self._is_dragging_item
            and self._dragged_item is not None
            and bool(event.buttons() & Qt.MouseButton.LeftButton)
        )
        if is_dragging and not is_alive(self._dragged_item):
            self._is_dragging_item = False
            self._dragged_item = None
            return
        if is_dragging and is_alive(self._dragged_item):
            moving_rect = QRectF(
                self._dragged_item.pos().x(),
                self._dragged_item.pos().y(),
                self._dragged_item.model.w,
                self._dragged_item.model.h,
            )

            # Alt moves freely: nothing snaps, to objects or to the grid.
            free = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            # Target rects from other shapes
            target_rects: list[QRectF] = []
            for other in self._items_by_id.values():
                if other is not self._dragged_item and is_alive(other):
                    target_rects.append(
                        QRectF(
                            other.pos().x(),
                            other.pos().y(),
                            other.model.w,
                            other.model.h,
                        )
                    )

            dx = dy = 0.0
            if self.snap_to_objects and not free:
                dx, dy, _guides = self.guide_controller.calculate_snap(
                    moving_rect,
                    target_rects,
                    self.slide_width,
                    self.slide_height,
                    start=self._drag_start_pos,
                )
            else:
                self.guide_controller.clear_guides(self)
            if self.snap_to_grid and not free:
                # An edge that already met another object stays there.
                step = max(1.0, self.grid_spacing)
                if abs(dx) <= 0.001:
                    dx = round(moving_rect.x() / step) * step - moving_rect.x()
                if abs(dy) <= 0.001:
                    dy = round(moving_rect.y() / step) * step - moving_rect.y()

            if abs(dx) > 0.001 or abs(dy) > 0.001:
                new_pos = self._dragged_item.pos() + QPointF(dx, dy)
                self._dragged_item.setPos(new_pos)

            self.guide_controller.render_guides(self)
            self._update_empty_placeholders()

    @guard_qt_event("lectern_scene", "mouse_release")
    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if (
            self._is_drawing_shape
            and self._draw_start_pos
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._is_drawing_shape = False
            self._clear_draw_preview()
            p0 = self._draw_start_pos
            p1 = event.scenePos()
            self._draw_start_pos = None

            tool = self.current_tool or {}
            self._create_shape_from_tool(tool, p0, p1)
            self.set_drawing_tool(None)
            event.accept()
            return

        super().mouseReleaseEvent(event)
        self._is_dragging_item = False
        self._dragged_item = None
        self.guide_controller.clear_guides(self)
        before = getattr(self, "_press_fingerprint", None)
        self._press_fingerprint = None
        if self._read_only:
            return
        if before is not None and before != self.geometry_fingerprint():
            self._update_empty_placeholders()
            self.contentEdited.emit()

    # ------------------------------------------------------------------
    # Z-Order Operations
    # ------------------------------------------------------------------
    def bring_to_front(self) -> None:
        self._reorder_selected("front")

    def send_to_back(self) -> None:
        self._reorder_selected("back")

    def bring_forward(self) -> None:
        self._reorder_selected("forward")

    def send_backward(self) -> None:
        self._reorder_selected("backward")

    @edits()
    def _reorder_selected(self, where: str) -> None:
        selected = self.selected_shape_items()
        if not selected:
            return
        arrange.reorder(self.slide, [item.model for item in selected], where)
        self._sync_z_values()

    def _sync_z_values(self) -> None:
        for idx, sh in enumerate(self.slide.shapes):
            item = self._items_by_id.get(sh.id)
            if item:
                item.setZValue(float(idx))
        self.update()

    # ------------------------------------------------------------------
    # Alignment and Distribution
    # ------------------------------------------------------------------
    @staticmethod
    def _visual_rect(item: ShapeGraphicsItem) -> QRectF:
        """Outline of a shape as drawn: its box turned by its rotation about the centre."""
        m = item.model
        rect = QRectF(item.pos().x(), item.pos().y(), m.w, m.h)
        rot = float(getattr(m, "rot", 0.0) or 0.0) % 360.0
        if abs(rot) < 1e-9:
            return rect
        c = rect.center()
        t = QTransform().translate(c.x(), c.y()).rotate(rot).translate(-c.x(), -c.y())
        return t.mapRect(rect)

    @staticmethod
    def _move_item_by(item: ShapeGraphicsItem, dx: float, dy: float) -> None:
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            return
        item.setPos(item.pos().x() + dx, item.pos().y() + dy)
        item.model.x = round(item.pos().x(), 2)
        item.model.y = round(item.pos().y(), 2)

    @edits()
    def align_shapes(self, mode: str, align_to_slide: bool = False) -> None:
        """Align selected shapes ('L', 'C', 'R', 'T', 'M', 'B') by their drawn outlines."""
        selected = self.selected_shape_items()
        if not selected:
            return

        to_slide = align_to_slide or len(selected) == 1
        if to_slide:
            ref = QRectF(0.0, 0.0, self.slide_width, self.slide_height)
        else:
            ref = self._visual_rect(selected[0])
            for it in selected[1:]:
                ref = ref.united(self._visual_rect(it))

        for it in selected:
            rect = self._visual_rect(it)
            dx = 0.0
            dy = 0.0
            if mode == "L":
                dx = ref.left() - rect.left()
            elif mode == "C":
                dx = ref.center().x() - rect.center().x()
            elif mode == "R":
                dx = ref.right() - rect.right()
            elif mode == "T":
                dy = ref.top() - rect.top()
            elif mode == "M":
                dy = ref.center().y() - rect.center().y()
            elif mode == "B":
                dy = ref.bottom() - rect.bottom()
            self._move_item_by(it, dx, dy)
        self.update()

    @edits()
    def distribute_shapes(self, axis: str = "h") -> None:
        """Space three or more selected shapes evenly between the outer two ('h' or 'v')."""
        selected = self.selected_shape_items()
        if len(selected) < 3:
            return

        horizontal = axis == "h"
        rects = {id(it): self._visual_rect(it) for it in selected}

        def lead(it: ShapeGraphicsItem) -> float:
            r = rects[id(it)]
            return r.left() if horizontal else r.top()

        def size(it: ShapeGraphicsItem) -> float:
            r = rects[id(it)]
            return r.width() if horizontal else r.height()

        ordered = sorted(selected, key=lead)
        first, last = ordered[0], ordered[-1]
        span = lead(last) + size(last) - lead(first)
        gap = (span - sum(size(it) for it in ordered)) / (len(ordered) - 1)
        cursor = lead(first)
        for it in ordered:
            delta = cursor - lead(it)
            self._move_item_by(it, delta if horizontal else 0.0, 0.0 if horizontal else delta)
            cursor += size(it) + gap
        self.update()

    # ------------------------------------------------------------------
    # Group / Ungroup
    # ------------------------------------------------------------------
    @edits()
    def group_selected(self) -> ShapeGraphicsItem | None:
        """Group the selected top-level shapes in place (placeholders cannot be grouped).

        The group takes the stacking position of its topmost member, its members keep
        their order, and its box is the union of the members' unrotated boxes.
        """
        group_shape = arrange.group_shapes(
            self.slide,
            [it.model for it in self.selected_shape_items()],
            f"grp_{uuid.uuid4().hex[:8]}",
        )
        if group_shape is None:
            return None

        self.load_slide(self.slide)
        new_item = self.get_shape_item(group_shape.id)
        if new_item:
            new_item.setSelected(True)
        return new_item

    def select_all_shapes(self) -> None:
        """Select every top-level shape of the slide (not group members or decorations)."""
        on_slide = {sh.id for sh in self.slide.shapes}
        for item in self.items():
            if not hasattr(item, "setSelected"):
                continue
            model = getattr(item, "model", None)
            item.setSelected(
                isinstance(item, ShapeGraphicsItem)
                and item.parentItem() is None
                and model is not None
                and model.id in on_slide
            )

    @edits(())
    def ungroup_selected(self) -> list[ShapeGraphicsItem]:
        """Ungroup any selected group shapes, baking parent transforms into kids."""
        selected = self.selected_shape_items()
        unpacked_items: list[ShapeGraphicsItem] = []
        kids_ids: list[str] = []

        for it in selected:
            if it.model.type == "group" and it.model.kids:
                kids_ids.extend(kid.id for kid in arrange.ungroup_shape(self.slide, it.model))

        self.load_slide(self.slide)
        for kid_id in kids_ids:
            item = self.get_shape_item(kid_id)
            if item:
                unpacked_items.append(item)
                item.setSelected(True)
        return unpacked_items

    @edits()
    def delete_selected(self) -> None:
        """Delete selected shapes from the slide."""
        selected = self.selected_shape_items()
        for it in selected:
            self.slide.remove_shape(it.model.id)
        self.load_slide(self.slide)


class SlideCanvasView(QGraphicsView):
    """QGraphicsView displaying the SlideScene with zoom, context menu, and keyboard controls."""

    zoom_changed = Signal(float)
    auto_fit_changed = Signal(bool)

    def __init__(
        self,
        scene: SlideScene | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        # The scene takes no drops; file drags go to the window, which opens documents
        # and inserts pictures (QGraphicsScene would otherwise accept and drop them).
        self.setAcceptDrops(False)
        self._scene = scene or SlideScene()
        self.setScene(self._scene)

        self._active_card: CommentCardWidget | None = None
        self.zoom: float = 1.0
        self._auto_fit: bool = True
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.show_rulers: bool = False
        self.view_color_mode: str = "color"
        self.retranslate_ui()

    def set_read_only(self, enabled: bool) -> None:
        """Show the slides without letting anything change them (#1348).

        Zooming, scrolling, and selecting and copying shapes or their text go on working.
        The keys that move between slides are left to the widget around the view.
        """
        if self._active_card is not None:
            self._active_card.close()
            self._active_card = None
        self._scene.set_read_only(enabled)
        self.update_tool_cursor()

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self._scene is not None and self._scene.is_read_only()

    def _sync_ime_attribute(self, *_args: Any) -> None:
        """Keep IME enabled on the view even when QGraphicsView clears it on focusItem=None."""
        if not shiboken6.isValid(self):
            return
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        vp = self.viewport()
        if vp is not None:
            vp.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)

    RULER_SIZE = 18

    def set_rulers_visible(self, visible: bool) -> None:
        """View > Ruler: horizontal and vertical inch rulers centred on the slide."""
        self.show_rulers = bool(visible)
        self.viewport().update()

    def set_color_mode(self, mode: str) -> None:
        """Switch viewport color filter ('color', 'grayscale', 'bw')."""
        self.view_color_mode = mode if mode in ("color", "grayscale", "bw") else "color"
        self.viewport().update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if (
            not shiboken6.isValid(self)
            or self.scene() is None
            or not shiboken6.isValid(self.scene())
        ):
            return
        if self.view_color_mode == "color":
            super().paintEvent(event)
            return
        vp = self.viewport()
        if vp is None or vp.width() <= 0 or vp.height() <= 0:
            super().paintEvent(event)
            return
        dpr = max(1.0, float(vp.devicePixelRatioF() or 1.0))
        img = QImage(
            max(1, int(round(vp.width() * dpr))),
            max(1, int(round(vp.height() * dpr))),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        img.setDevicePixelRatio(dpr)
        img.fill(QColor("#B7C6E2"))
        p = QPainter(img)
        self.render(p)
        p.end()
        if self.view_color_mode == "grayscale":
            img = img.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(
                QImage.Format.Format_ARGB32_Premultiplied
            )
        elif self.view_color_mode == "bw":
            img = img.convertToFormat(QImage.Format.Format_Mono).convertToFormat(
                QImage.Format.Format_ARGB32_Premultiplied
            )
        img.setDevicePixelRatio(dpr)
        out = QPainter(vp)
        out.drawImage(0, 0, img)
        out.end()

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        if self.show_rulers:
            self._paint_rulers(painter)

    def _paint_rulers(self, painter: QPainter) -> None:
        scene = self.scene()
        pres = getattr(scene, "presentation", None) if scene is not None else None
        slide_w = float(getattr(pres, "w", 960.0) or 960.0)
        slide_h = float(getattr(pres, "h", 540.0) or 540.0)
        vp = self.viewport().rect()
        size = self.RULER_SIZE
        origin = self.mapFromScene(QPointF(slide_w / 2.0, slide_h / 2.0))
        inch = self.mapFromScene(QPointF(72.0, 0.0)).x() - self.mapFromScene(QPointF(0, 0)).x()
        if inch <= 4:
            return
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        band = QColor(236, 233, 216)
        painter.fillRect(QRectF(0, 0, vp.width(), size), band)
        painter.fillRect(QRectF(0, 0, size, vp.height()), band)
        painter.setPen(QPen(QColor(128, 128, 128), 1))
        painter.drawLine(0, size, vp.width(), size)
        painter.drawLine(size, 0, size, vp.height())
        font = painter.font()
        font.setPointSizeF(7.0)
        painter.setFont(font)
        step = inch / 8.0
        for axis in ("h", "v"):
            o = origin.x() if axis == "h" else origin.y()
            length = vp.width() if axis == "h" else vp.height()
            k0 = int((size - o) // step) - 1
            k1 = int((length - o) // step) + 1
            for k in range(k0, k1 + 1):
                pos = o + k * step
                if pos < size or pos > length:
                    continue
                tick = 8 if k % 8 == 0 else (5 if k % 4 == 0 else 3)
                if axis == "h":
                    painter.drawLine(int(pos), size - tick, int(pos), size)
                    if k % 8 == 0:
                        painter.drawText(int(pos) + 2, 9, str(abs(k // 8)))
                else:
                    painter.drawLine(size - tick, int(pos), size, int(pos))
                    if k % 8 == 0:
                        painter.drawText(2, int(pos) - 2, str(abs(k // 8)))
        painter.restore()

    @property
    def is_auto_fit(self) -> bool:
        """Whether canvas is currently in auto-fit (fit to window) mode."""
        return self._auto_fit

    def update_tool_cursor(self) -> None:
        """Update viewport cursor according to active scene drawing tool."""
        if self._scene and getattr(self._scene, "current_tool", None):
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def set_drawing_tool(self, tool: dict[str, Any] | None) -> None:
        """Forward drawing tool selection to scene and update viewport cursor."""
        if self._scene:
            self._scene.set_drawing_tool(tool)
        self.update_tool_cursor()

    def _sync_scrollbar_policy(self) -> None:
        policy = (
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if self._auto_fit
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        if self.horizontalScrollBarPolicy() != policy:
            self.setHorizontalScrollBarPolicy(policy)
        if self.verticalScrollBarPolicy() != policy:
            self.setVerticalScrollBarPolicy(policy)

    def set_zoom(self, zoom: float, auto_fit: bool = False) -> None:
        """Set zoom scale (clamped between 0.1 and 4.0)."""
        if not auto_fit and self._auto_fit:
            self._auto_fit = False
            self.auto_fit_changed.emit(False)

        self._sync_scrollbar_policy()
        clamped = max(0.1, min(zoom, 4.0))
        changed = abs(self.zoom - clamped) > 1e-4
        self.zoom = clamped
        self.resetTransform()
        self.scale(self.zoom, self.zoom)
        if changed:
            self.zoom_changed.emit(self.zoom)

    def zoom_in(self) -> None:
        self.set_zoom(self.zoom * 1.25, auto_fit=False)

    def zoom_out(self) -> None:
        self.set_zoom(self.zoom * 0.8, auto_fit=False)

    def zoom_fit(self) -> None:
        """Fit slide canvas into current viewport."""
        if not self._auto_fit:
            self._auto_fit = True
            self.auto_fit_changed.emit(True)
        self._sync_scrollbar_policy()

        vw = float(self.viewport().width())
        vh = float(self.viewport().height())
        margin = max(16.0, min(40.0, vw * 0.04))
        sw = float(getattr(self._scene, "slide_width", 960.0) or 960.0)
        sh = float(getattr(self._scene, "slide_height", 540.0) or 540.0)
        if vw > margin * 2.0 and vh > margin * 2.0 and sw > 0.0 and sh > 0.0:
            scale_x = (vw - margin * 2.0) / sw
            scale_y = (vh - margin * 2.0) / sh
            self.set_zoom(min(scale_x, scale_y), auto_fit=True)
            self.centerOn(sw / 2.0, sh / 2.0)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._auto_fit:
            self.zoom_fit()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._auto_fit:
            self.zoom_fit()
        self._sync_ime_attribute()

    def retranslate_ui(self) -> None:
        """Update internationalized tooltip and accessible descriptions."""
        self.setToolTip(safe_tr("幻灯片画布"))
        self.viewport().setAccessibleDescription(
            safe_tr("幻灯片自由交互编辑画布 (PowerPoint 2003 视图)")
        )

    @edits()
    def insert_comment_at(self, x: float, y: float, text: str = "") -> Comment:
        """Insert a comment at given canvas coordinates and present card."""
        cm = self._scene.add_comment_at(x, y, text=text)
        self._scene.contentEdited.emit()
        self.show_comment_card(cm)
        return cm

    def show_comment_card(self, comment: Comment) -> None:
        """Display interactive comment card overlay next to comment position."""
        if self._active_card:
            self._active_card.close()
            self._active_card = None

        pres = getattr(self._scene, "presentation", None)
        if not pres:
            from atboffice.modules.presentation.models.presentation import Presentation

            pres = Presentation()
            self._scene.presentation = pres

        card = CommentCardWidget(comment, pres, parent=self)
        self._active_card = card

        view_pos = self.mapFromScene(QPointF(comment.x, comment.y))
        card.move(int(view_pos.x() + 35), int(view_pos.y()))
        card.commentUpdated.connect(self._on_comment_updated)
        card.commentDeleted.connect(lambda c: self._scene.remove_comment(c))
        if self.is_read_only():
            card.set_read_only()
        card.show()
        card.raise_()
        card.text_edit.setFocus()

    def _on_comment_updated(self, comment: Comment) -> None:
        if self._scene is None:
            return
        for marker in self._scene.get_comment_markers():
            if marker.comment == comment and hasattr(marker, "update_tooltip"):
                marker.update_tooltip()
                marker.update()
        self._scene.contentEdited.emit()

    def _active_text_editor(self) -> Any | None:
        """Return the active ShapeTextEditorItem if a shape or table cell is editing."""
        if self._scene is None:
            return None
        for item in self._scene._items_by_id.values():
            if shiboken6.isValid(item) and getattr(item, "is_editing_text", False):
                ed = getattr(item, "_text_editor", None)
                if ed is not None and shiboken6.isValid(ed):
                    return ed
        return None

    def _can_start_direct_text_edit(self, item: Any) -> bool:
        """Return True when a selected shape can enter inline text editing on typing."""
        if self.is_read_only():
            return False
        model = getattr(item, "model", None)
        return is_text_editable_shape(model) and hasattr(item, "start_text_editing")

    @edits()
    def cut(self) -> None:
        """Cut active text selection or selected shapes to clipboard."""
        ed = self._active_text_editor()
        if ed is not None:
            ed.cut()
            return
        selected = self._scene.selected_shape_items() if self._scene is not None else []
        if not selected:
            return
        self._copy_shapes(selected, cut=True)
        self._scene.delete_selected()
        self._scene.contentEdited.emit()

    def copy(self) -> None:
        """Copy active text selection or selected shapes to clipboard."""
        ed = self._active_text_editor()
        if ed is not None:
            ed.copy()
            return
        selected = self._scene.selected_shape_items() if self._scene is not None else []
        if self.is_read_only() and len(selected) == 1 and selected[0].table_sel is not None:
            QGuiApplication.clipboard().setText(selected[0].selected_cells_text())
        elif selected:
            self._copy_shapes(selected, cut=False)

    def _copy_shapes(self, selected: list[Any], *, cut: bool) -> None:
        """Put the selected shapes on the system clipboard (any Lectern window can paste)."""
        cb = QGuiApplication.clipboard()
        if cb is None or self._scene is None:
            return
        shapes = [it.model for it in selected]
        texts = [sh.text.to_plain_text() for sh in shapes if getattr(sh, "text", None) is not None]
        mime = shapes_to_mime(
            shapes,
            self._scene.presentation,
            self._scene.slide,
            cut=cut,
            text="\n".join(t for t in texts if t),
        )
        cb.setMimeData(mime)

    @staticmethod
    def _clone_shape_tree(src: Shape, dx: float = 12.0, dy: float = 12.0) -> Shape:
        """Clone a shape or group tree with fresh IDs and translated coordinates."""
        cloned = copy.deepcopy(src)
        id_map: dict[str, str] = {}

        def _assign_ids(sh: Shape) -> None:
            old_id = sh.id
            new_id = f"sh_{uuid.uuid4().hex[:8]}"
            if old_id:
                id_map[old_id] = new_id
            sh.id = new_id
            for kid in sh.kids or []:
                _assign_ids(kid)

        def _remap_connectors(sh: Shape) -> None:
            if sh.cxn_start and sh.cxn_start.get("id") in id_map:
                sh.cxn_start["id"] = id_map[sh.cxn_start["id"]]
            if sh.cxn_end and sh.cxn_end.get("id") in id_map:
                sh.cxn_end["id"] = id_map[sh.cxn_end["id"]]
            for kid in sh.kids or []:
                _remap_connectors(kid)

        _assign_ids(cloned)
        _remap_connectors(cloned)
        cloned.translate(dx, dy)
        return cloned

    @edits()
    def paste(self) -> None:
        """Paste text into the active editor, or shapes, a picture or text onto the slide."""
        ed = self._active_text_editor()
        if ed is not None:
            ed.paste()
            return
        cb = QGuiApplication.clipboard()
        if self._scene is None or self._scene.slide is None or cb is None:
            return
        mime = cb.mimeData()
        clip = shapes_from_mime(mime, self._scene.presentation)
        if clip is not None and clip.shapes:
            offset = paste_offset(clip, self._scene.slide)
            self._add_pasted([self._clone_shape_tree(s, offset, offset) for s in clip.shapes])
            return
        text = cb.text()
        if mime is not None and mime.hasImage() and not text.strip():
            self._paste_image(cb.image())
            return
        if text:
            self._add_pasted([self._text_box_for(text)])

    @edits(())
    def paste_formats(self) -> list[str]:
        """How the clipboard can be pasted here (``paste_special_dialog.FORMATS``), best first."""
        try:
            from atboffice.modules.writer.dialogs.paste_special_dialog import available_formats
        except ImportError as exc:
            log_unavailable(exc)
            return []

        cb = QGuiApplication.clipboard()
        mime = cb.mimeData() if cb is not None else None
        if self._scene is None or self._scene.slide is None:
            return []
        own = mime is not None and mime.hasFormat(SHAPES_MIME)
        formats = available_formats(mime, own, "lectern")
        if self._active_text_editor() is None and "html" in formats:
            formats.remove("html")  # formatted text needs a text to go into
        return formats

    @edits(False)
    def paste_as(self, fmt: str) -> bool:
        """Paste the clipboard as ``fmt``, one of :meth:`paste_formats`."""
        cb = QGuiApplication.clipboard()
        if cb is None or fmt not in self.paste_formats():
            return False
        ed = self._active_text_editor()
        if fmt == "html":
            ed.paste()
        elif fmt == "text" and ed is not None:
            cursor = ed.textCursor()
            cursor.insertText(cb.text().replace("\r\n", "\n"))
            ed.setTextCursor(cursor)
            ed.formatChanged.emit()
        elif fmt == "text":
            self._add_pasted([self._text_box_for(cb.text())])
        else:
            if ed is not None:
                ed.commit_and_finish()
            if fmt == "picture":
                self._paste_image(cb.image())
            else:
                self.paste()
        return True

    @edits()
    def _add_pasted(self, shapes: list[Shape]) -> None:
        """Add pasted shapes to the slide, select them and record one edit."""
        scene = self._scene
        if scene is None or not shapes:
            return
        for sh in shapes:
            scene.slide.add_shape(sh)
        scene.load_slide(scene.slide)
        scene.clearSelection()
        for sh in shapes:
            item = scene.get_shape_item(sh.id)
            if item is not None:
                item.setSelected(True)
        scene.contentEdited.emit()

    def _slide_size(self) -> tuple[float, float]:
        pres = self._scene.presentation if self._scene is not None else None
        return (
            float(getattr(pres, "w", 960.0) or 960.0),
            float(getattr(pres, "h", 540.0) or 540.0),
        )

    def _paste_image(self, image: QImage) -> None:
        """Paste an image from another application as a picture at its natural size."""
        if self._scene is None or image.isNull() or self._scene.presentation is None:
            return
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")
        data = bytes(buf.data().data())
        try:
            shape = picture_shape_from_bytes(
                self._scene.presentation, self._scene.slide, data, ext="png"
            )
        except ValueError:
            return
        self._add_pasted([shape])

    def _text_box_for(self, text: str) -> Shape:
        """A text box that fits ``text``: its longest line wide (up to 80 % of the slide)."""
        slide_w, slide_h = self._slide_size()
        body = TextBody.from_text(text)
        body.autofit = "shape"
        left, top, right, bottom = body.insets
        font = QFont()
        font.setPointSizeF(pt_to_scene_pt(18.0))
        metrics = QFontMetricsF(font)
        longest = max((metrics.horizontalAdvance(line) for line in text.split("\n")), default=0.0)
        max_w = slide_w * 0.8
        content_w = min(longest + 2.0, max_w - left - right)
        content_h = measure_text_body_height(body, content_w)
        w, h = calculate_shape_autofit_size(content_w, content_h, body.insets)
        w = min(w, max_w)
        h = min(h, slide_h * 0.9)
        return Shape(
            id=f"sh_{uuid.uuid4().hex[:8]}",
            type="text",
            geom="rect",
            name="TextBox",
            x=round((slide_w - w) / 2.0, 2),
            y=round((slide_h - h) / 2.0, 2),
            w=w,
            h=h,
            fill=Fill.none(),
            line=Line.none(),
            text=body,
        )

    # ------------------------------------------------------------------
    # Context Menu
    # ------------------------------------------------------------------
    def contextMenuEvent(self, event: Any) -> None:
        if self._scene is not None and self._scene.has_active_text_editing():
            super().contextMenuEvent(event)
            return
        menu = self.build_context_menu(self.mapToScene(event.pos()))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def _top_level_shape_at(self, scene_pos: QPointF) -> ShapeGraphicsItem | None:
        """Topmost slide shape under ``scene_pos`` (a group, never one of its members)."""
        if self._scene is None:
            return None
        on_slide = {sh.id for sh in self._scene.slide.shapes}
        for item in self._scene.items(scene_pos):
            top = item
            while top.parentItem() is not None:
                top = top.parentItem()
            if isinstance(top, ShapeGraphicsItem) and top.model.id in on_slide:
                return top
        return None

    def _run_command(self, action_id: str) -> None:
        registry = getattr(editor_window(self), "action_registry", None)
        if registry is not None:
            registry.trigger_action(action_id)

    def build_context_menu(self, scene_pos: QPointF) -> QMenu:
        """Right-click menu for the target under ``scene_pos``.

        Right-clicking a shape that is not selected selects it first (as PowerPoint
        does), so every command acts on what was clicked; right-clicking empty slide
        clears the selection and offers the slide commands.
        """
        menu = QMenu(self)
        scene = self._scene
        target = self._top_level_shape_at(scene_pos)
        if self.is_read_only():
            if target is not None and not target.isSelected():
                scene.clearSelection()
                target.setSelected(True)
            act_copy = menu.addAction(safe_tr("复制"))
            act_copy.setEnabled(target is not None)
            act_copy.triggered.connect(self.copy)
            return menu
        if scene is not None:
            if target is None:
                scene.clearSelection()
            elif not target.isSelected():
                scene.clearSelection()
                target.setSelected(True)
        has_registry = getattr(editor_window(self), "action_registry", None) is not None

        def _emit_edit(fn: Any, *args: Any) -> None:
            fn(*args)
            if self._scene is not None:
                self._scene.contentEdited.emit()

        def _command(label: str, action_id: str, enabled: bool = True) -> Any:
            act = menu.addAction(label)
            act.setEnabled(enabled and has_registry)
            act.triggered.connect(lambda _=False, aid=action_id: self._run_command(aid))
            return act

        if target is None or scene is None:
            _command(safe_tr("粘贴"), "paste")
            menu.addSeparator()
            _command(safe_tr("新建幻灯片"), "newSlide")
            _command(safe_tr("复制幻灯片"), "duplicateSlide")
            menu.addSeparator()
            _command(safe_tr("幻灯片版式(&L)..."), "slideLayout")
            _command(safe_tr("重置幻灯片"), "resetSlide")
            _command(safe_tr("幻灯片设计(&D)..."), "slideDesign")
            act_bg = menu.addAction(safe_tr("背景(&K)..."))
            act_bg.triggered.connect(self._open_background_dialog)
            act_bg.setEnabled(package_available("atboffice.modules.presentation.dialogs"))
            menu.addSeparator()
            act_comment = menu.addAction(safe_tr("插入批注"))
            act_comment.triggered.connect(
                lambda: self.insert_comment_at(scene_pos.x(), scene_pos.y())
            )
            return menu

        selected = scene.selected_shape_items()
        groupable = [it for it in selected if it.model.placeholder is None]
        has_group = any(it.model.type == "group" and it.model.kids for it in selected)

        _command(safe_tr("剪切"), "cut")
        _command(safe_tr("复制"), "copy")
        _command(safe_tr("粘贴"), "paste")
        menu.addSeparator()

        act_edit = menu.addAction(safe_tr("编辑文本(&X)"))
        act_edit.setEnabled(len(selected) == 1 and self._can_start_direct_text_edit(target))
        act_edit.triggered.connect(lambda: self._edit_text_of(target))

        group_menu = menu.addMenu(safe_tr("组合(&G)"))
        act_grp = group_menu.addAction(safe_tr("组合"))
        act_grp.setEnabled(len(groupable) >= 2)
        act_grp.triggered.connect(lambda: _emit_edit(scene.group_selected))
        act_ungrp = group_menu.addAction(safe_tr("取消组合"))
        act_ungrp.setEnabled(has_group)
        act_ungrp.triggered.connect(lambda: _emit_edit(scene.ungroup_selected))

        order_menu = menu.addMenu(safe_tr("叠放次序"))
        for label, fn in (
            (safe_tr("置于顶层"), scene.bring_to_front),
            (safe_tr("置于底层"), scene.send_to_back),
            (safe_tr("上移一层"), scene.bring_forward),
            (safe_tr("下移一层"), scene.send_backward),
        ):
            order_menu.addAction(label).triggered.connect(lambda _=False, f=fn: _emit_edit(f))

        align_menu = menu.addMenu(safe_tr("对齐方式"))
        for label, mode in (
            (safe_tr("左对齐"), "L"),
            (safe_tr("水平居中"), "C"),
            (safe_tr("右对齐"), "R"),
            (None, ""),
            (safe_tr("顶端对齐"), "T"),
            (safe_tr("垂直居中"), "M"),
            (safe_tr("底端对齐"), "B"),
        ):
            if label is None:
                align_menu.addSeparator()
                continue
            align_menu.addAction(label).triggered.connect(
                lambda _=False, m=mode: _emit_edit(scene.align_shapes, m)
            )
        align_menu.addSeparator()
        for label, axis in ((safe_tr("横向分布"), "h"), (safe_tr("纵向分布"), "v")):
            act = align_menu.addAction(label)
            act.setEnabled(len(selected) >= 3)
            act.triggered.connect(lambda _=False, a=axis: _emit_edit(scene.distribute_shapes, a))

        menu.addSeparator()
        _command(safe_tr("设置自选图形格式(&O)…"), "formatObject")
        _command(safe_tr("超链接(&H)..."), "hyperlink")
        menu.addSeparator()
        act_del = menu.addAction(safe_tr("删除"))
        act_del.triggered.connect(lambda: _emit_edit(scene.delete_selected))
        act_comment = menu.addAction(safe_tr("插入批注"))
        act_comment.triggered.connect(lambda: self.insert_comment_at(scene_pos.x(), scene_pos.y()))
        return menu

    def _edit_text_of(self, item: ShapeGraphicsItem) -> None:
        editor = item.start_text_editing()
        if editor is not None:
            self.setFocus()
            editor.setFocus()

    @edits()
    def _open_background_dialog(self) -> None:
        try:
            from atboffice.modules.presentation.dialogs.background_dlg import BackgroundDialog
        except ImportError as exc:
            log_unavailable(exc)
            return

        pres = getattr(self._scene, "presentation", None)
        if pres and self._scene.slide:
            dlg = BackgroundDialog(self._scene.slide, pres, self)
            dlg.backgroundApplied.connect(self._on_background_applied)
            dlg.exec()

    def _on_background_applied(self, fill: Any, apply_to_all: bool) -> None:
        self._scene.update()
        self._scene.contentEdited.emit()
        for v in self._scene.views():
            v.viewport().update()

    # ------------------------------------------------------------------
    # Keyboard, IME & Wheel events
    # ------------------------------------------------------------------
    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self._sync_ime_attribute()

    def inputMethodQuery(self, query: Qt.InputMethodQuery) -> Any:
        if self._scene is not None and not self._scene.has_active_text_editing():
            if query == Qt.InputMethodQuery.ImEnabled:
                return not self.is_read_only()
            if query == Qt.InputMethodQuery.ImCursorRectangle:
                selected = self._scene.selected_shape_items()
                if len(selected) == 1 and self._can_start_direct_text_edit(selected[0]):
                    pt = self.mapFromScene(selected[0].sceneBoundingRect().topLeft())
                    return QRect(pt.x() + 6, pt.y() + 6, 2, 20).translated(self.viewport().pos())
        return super().inputMethodQuery(query)

    @guard_qt_event("lectern_canvas_view", "input_method")
    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        if (
            self._scene is not None
            and not self._scene.has_active_text_editing()
            and (event.preeditString() or event.commitString())
        ):
            selected = self._scene.selected_shape_items()
            if len(selected) == 1 and self._can_start_direct_text_edit(selected[0]):
                editor = selected[0].start_text_editing()
                if editor is not None:
                    self.setFocus()
                    editor.setFocus()
                    cursor = editor.textCursor()
                    cursor.movePosition(cursor.MoveOperation.End)
                    editor.setTextCursor(cursor)
                    super().inputMethodEvent(event)
                    return
        super().inputMethodEvent(event)

    @guard_qt_event("lectern_canvas_view", "key_press")
    def keyPressEvent(self, event: QKeyEvent) -> None:
        # While a shape's text is edited in place, every key belongs to the editor:
        # Delete/Backspace/arrows must edit text, not delete or nudge the shape (and
        # must never rebuild the scene under the focused editor item).
        if self._scene is not None and self._scene.has_active_text_editing():
            super().keyPressEvent(event)
            return
        if event.key() == Qt.Key.Key_Escape:
            if self._scene and getattr(self._scene, "current_tool", None):
                self._scene.set_drawing_tool(None)
                event.accept()
                return
            if self._scene is not None and self._scene.selectedItems():
                self._scene.clearSelection()
                event.accept()
                return
        if self.is_read_only():
            if event.matches(QKeySequence.StandardKey.Copy):
                self.copy()
                event.accept()
            elif event.matches(QKeySequence.StandardKey.SelectAll):
                self._scene.select_all_shapes()
                event.accept()
            else:
                event.ignore()  # slide navigation and shortcuts of the window around the view
            return
        ctrl_held = bool(
            event.modifiers()
            & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        )
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._scene.selected_shape_items():
                self._scene.delete_selected()
                self._scene.contentEdited.emit()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_G and ctrl_held:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self._scene.ungroup_selected()
            else:
                self._scene.group_selected()
            self._scene.contentEdited.emit()
            event.accept()
            return
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 8.0 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1.0
            dx, dy = 0.0, 0.0
            if event.key() == Qt.Key.Key_Left:
                dx = -step
            elif event.key() == Qt.Key.Key_Right:
                dx = step
            elif event.key() == Qt.Key.Key_Up:
                dy = -step
            elif event.key() == Qt.Key.Key_Down:
                dy = step

            selected = self._scene.selected_shape_items()
            for it in selected:
                it.setPos(it.pos().x() + dx, it.pos().y() + dy)
                it.model.x = round(it.pos().x(), 2)
                it.model.y = round(it.pos().y(), 2)
            self._scene.update()
            if selected:
                self._scene.remember_model_state()
                self._scene.nudged.emit()
            event.accept()
            return

        # Typing a printable character on a single selected shape enters inline editing
        text = event.text()
        if (
            text
            and text.isprintable()
            and not (
                event.modifiers()
                & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier
                )
            )
            and self._scene is not None
        ):
            selected = self._scene.selected_shape_items()
            if len(selected) == 1 and self._can_start_direct_text_edit(selected[0]):
                editor = selected[0].start_text_editing()
                if editor is not None:
                    self.setFocus()
                    editor.setFocus()
                    cursor = editor.textCursor()
                    cursor.movePosition(cursor.MoveOperation.End)
                    editor.setTextCursor(cursor)
                    super().keyPressEvent(event)
                    return

        super().keyPressEvent(event)

    def focusNextPrevChild(self, next: bool) -> bool:  # noqa: A002, N802 - Qt override
        """Tab / Shift+Tab cycle through the shapes on the slide instead of leaving it."""
        scene = self._scene
        if (
            scene is not None
            and not scene.has_active_text_editing()
            and scene.cycle_selection(1 if next else -1)
        ):
            return True
        return super().focusNextPrevChild(next)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_in()
            else:
                self.zoom_out()
            event.accept()
        else:
            super().wheelEvent(event)


# Alias for backward compatibility
SlideCanvas = SlideScene
