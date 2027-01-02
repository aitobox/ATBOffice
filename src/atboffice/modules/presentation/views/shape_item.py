# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ShapeGraphicsItem and TransformHandleItem for interactive Lectern slide editing."""

from __future__ import annotations

import copy
import dataclasses
import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsSceneMouseEvent,
    QStyleOptionGraphicsItem,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable
from atboffice.core.read_only import edits
from atboffice.drawing.dml_painter import (
    DASH_PATTERNS,
    build_dml_pen,
    paint_blurred_path_effect,
    paint_dml_arrow_heads,
    stroke_dml_path,
)
from atboffice.drawing.effect_painter import (
    Reflection,
    paint_glow,
    paint_reflection,
    paint_soft_edge_line,
    paint_soft_edge_shape,
    reflection_of,
    soft_edge_of,
)
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.drawing.preset_geometries.action_buttons import (
    ACTION_BUTTON_GEOMETRIES,
    action_button_icon,
    shade_color,
)
from atboffice.drawing.preset_geometries.text_rect import (
    lies_across,
    preset_text_rect,
    text_area,
    upright_text_rect,
)
from atboffice.drawing.scene3d import (
    extruded_plane_bounds,
    extrusion_vector,
    is_lit_as_measured,
    is_wireframe,
    lit_front_color,
    lit_outline_color,
    paint_extrusion_walls,
    paint_wireframe,
    scene3d_transform,
)
from atboffice.drawing.scene3d_bevel import paint_bevel
from atboffice.drawing.scene3d_materials import shows_its_back
from atboffice.modules.presentation.models.designs import (
    apply_color_mods,
    contrast_ratio,
    split_color_token,
)
from atboffice.modules.presentation.models.layouts import PROMPTS
from atboffice.modules.presentation.models.shape import Shadow, Shape, glow_radius
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.models.theme_effects import theme_shadow
from atboffice.modules.presentation.views.geometry_helper import (
    calculate_connector_route,
    connector_local_endpoints,
    create_shape_path,
    flip_transform,
    get_adjustment_handles,
    get_shape_connection_sites,
)
from atboffice.modules.presentation.views.picture_painter import (
    decode_picture_bytes,
    paint_missing_picture,
    paint_picture,
    picture_bytes,
)
from atboffice.modules.presentation.views.table_shadow import table_silhouette
from atboffice.modules.presentation.views.text_warp import has_drawable_warp, warp_overhang


def is_text_editable_shape(model: Any) -> bool:
    """Return True if a shape can host an inline text editor."""
    if model is None:
        return False
    stype = str(getattr(model, "type", "") or "").lower()
    if stype in (
        "image",
        "picture",
        "pic",
        "media",
        "line",
        "group",
        "diagram",
        "smartart",
        "chart",
        "table",
        "wordart",
    ):
        return False
    if getattr(model, "media_item", None) is not None:
        return False
    if getattr(model, "tbl", None) is not None:
        return False
    if getattr(model, "is_chart", False) or getattr(model, "chart", None):
        return False
    if getattr(model, "is_diagram", False) or getattr(model, "sa", None):
        return False
    if getattr(model, "is_connector", False):
        return False
    if getattr(model, "wordart", None):
        return False
    return True


if TYPE_CHECKING:
    pass


HANDLE_SIZE = 8.0
ROT_HANDLE_OFFSET = 24.0
#: Below this contrast with the background, a plain table's grid takes another colour.
MIN_GRID_CONTRAST = 2.0
#: Handles of selected shapes: above shapes and comment markers, below guide lines.
HANDLE_LAYER_Z = 9000.0
#: Width of the ring that drags a table, inside and outside its border.
TABLE_FRAME_IN = 4.0
TABLE_FRAME_OUT = 2.0
TABLE_GRIDLINE_COLOR = QColor(128, 128, 128)


# Edit-view outline of an empty placeholder (original: 1px dashed rgba(90,90,90,.75)).
PLACEHOLDER_OUTLINE_COLOR = QColor(90, 90, 90, 191)

# The side of the icon in an empty place for a picture of a diagram, in pixels at any zoom.
_SLOT_ICON = 20

# The share of an empty placeholder's prompt an object has to cover to hide it.
_HIDING_SHARE = 0.25

# Placeholder types PROMPTS does not list fall back to the body prompt.
_DEFAULT_PROMPT = "Click to add text"


def build_prompt_body(text_body: TextBody | None, ph_type: str | None) -> TextBody | None:
    """Return the prompt to draw inside an empty placeholder, or None.

    Text: the layout's custom prompt (``hasCustomPrompt``) when the reader found one,
    otherwise the translated default for the placeholder type. Style: the first run
    of the first paragraph if any (typed-then-deleted text keeps its formatting), else
    the style the reader cascaded from layout/master into ``prompt_run``.
    """
    if text_body is None or not text_body.is_empty():
        return None

    prompt_run = text_body.prompt_run
    text = prompt_run.text if prompt_run is not None and prompt_run.text else ""
    if not text:
        key = PROMPTS.get(ph_type or "", _DEFAULT_PROMPT)
        if not key:
            return None  # dt / ftr / sldNum have no prompt
        text = safe_tr(key)

    first = text_body.paragraphs[0] if text_body.paragraphs else None
    style = first.runs[0] if first is not None and first.runs else prompt_run
    level = first.level if first is not None else 0
    props = first.props if first is not None else {}

    paragraphs: list[Paragraph] = []
    for line in text.split("\n"):
        if style is not None:
            run = dataclasses.replace(style, text=line, field=None, link=None, math=None)
        else:
            run = TextRun(text=line)
        paragraphs.append(Paragraph(level=level, props=copy.deepcopy(props), runs=[run]))
    return dataclasses.replace(text_body, paragraphs=paragraphs, prompt_run=None)


class HandleType:
    NW = "nw"
    N = "n"
    NE = "ne"
    E = "e"
    SE = "se"
    S = "s"
    SW = "sw"
    W = "w"
    ROTATE = "rot"
    ADJUST = "adj"
    START = "start"
    END = "end"


class TransformHandleItem(QGraphicsItem):
    """Interactive sizing, rotation, or adjustment handle attached to a ShapeGraphicsItem."""

    def __init__(
        self,
        handle_type: str,
        parent: ShapeGraphicsItem,
        adjust_index: int = 0,
    ) -> None:
        super().__init__(parent)
        self.handle_type = handle_type
        self.adjust_index = adjust_index
        self._parent_shape = parent
        self.setAcceptHoverEvents(True)
        self.setZValue(100.0)

        # Cursors
        self._update_cursor()

    def _update_cursor(self) -> None:
        ht = self.handle_type
        if ht == HandleType.ROTATE:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif ht in (HandleType.ADJUST, HandleType.START, HandleType.END):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif ht in (HandleType.NW, HandleType.SE):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif ht in (HandleType.NE, HandleType.SW):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif ht in (HandleType.N, HandleType.S):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif ht in (HandleType.E, HandleType.W):
            self.setCursor(Qt.CursorShape.SizeHorCursor)

    def boundingRect(self) -> QRectF:
        s = HANDLE_SIZE
        if self.handle_type == HandleType.ROTATE:
            # Include connecting line to top of shape
            return QRectF(-s / 2.0, -s / 2.0, s, s + ROT_HANDLE_OFFSET)
        return QRectF(-s / 2.0, -s / 2.0, s, s)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        s = HANDLE_SIZE
        r = QRectF(-s / 2.0, -s / 2.0, s, s)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self.handle_type == HandleType.ROTATE:
            # Draw connecting stem line down to top-center
            stem_pen = QPen(QColor(80, 80, 80), 1.0, Qt.PenStyle.SolidLine)
            painter.setPen(stem_pen)
            painter.drawLine(QPointF(0.0, s / 2.0), QPointF(0.0, ROT_HANDLE_OFFSET))

            # Draw green rotation circle
            painter.setPen(QPen(QColor(0, 100, 0), 1.0))
            painter.setBrush(QBrush(QColor(50, 205, 50)))
            painter.drawEllipse(r)

        elif self.handle_type == HandleType.ADJUST:
            # Draw yellow diamond adjustment handle
            painter.setPen(QPen(QColor(120, 100, 0), 1.0))
            painter.setBrush(QBrush(QColor(255, 215, 0)))
            path = QPainterPath()
            path.moveTo(0.0, -s / 2.0)
            path.lineTo(s / 2.0, 0.0)
            path.lineTo(0.0, s / 2.0)
            path.lineTo(-s / 2.0, 0.0)
            path.closeSubpath()
            painter.drawPath(path)

        elif self.handle_type in (HandleType.START, HandleType.END):
            # Draw circular connector endpoint handle
            painter.setPen(QPen(QColor(0, 102, 204), 1.5))
            painter.setBrush(QBrush(QColor(51, 153, 255)))
            painter.drawEllipse(r)

        else:
            if getattr(self._parent_shape, "crop_mode", False) and self.handle_type in (
                HandleType.NW,
                HandleType.N,
                HandleType.NE,
                HandleType.E,
                HandleType.SE,
                HandleType.S,
                HandleType.SW,
                HandleType.W,
            ):
                painter.setPen(QPen(QColor(20, 20, 20), 2.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                ht = self.handle_type
                arm = s * 0.85
                if ht == HandleType.NW:
                    painter.drawLine(QPointF(0.0, arm), QPointF(0.0, 0.0))
                    painter.drawLine(QPointF(0.0, 0.0), QPointF(arm, 0.0))
                elif ht == HandleType.NE:
                    painter.drawLine(QPointF(-arm, 0.0), QPointF(0.0, 0.0))
                    painter.drawLine(QPointF(0.0, 0.0), QPointF(0.0, arm))
                elif ht == HandleType.SE:
                    painter.drawLine(QPointF(-arm, 0.0), QPointF(0.0, 0.0))
                    painter.drawLine(QPointF(0.0, 0.0), QPointF(0.0, -arm))
                elif ht == HandleType.SW:
                    painter.drawLine(QPointF(0.0, -arm), QPointF(0.0, 0.0))
                    painter.drawLine(QPointF(0.0, 0.0), QPointF(arm, 0.0))
                elif ht in (HandleType.N, HandleType.S):
                    painter.drawLine(QPointF(-arm * 0.7, 0.0), QPointF(arm * 0.7, 0.0))
                else:
                    painter.drawLine(QPointF(0.0, -arm * 0.7), QPointF(0.0, arm * 0.7))
            else:
                # Standard sizing square handle
                painter.setPen(QPen(QColor(40, 40, 40), 1.0))
                painter.setBrush(QBrush(QColor(255, 255, 255)))
                painter.drawRect(r)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self._parent_shape.begin_handle_drag(self, event.scenePos())
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            event.accept()
            self._parent_shape.update_handle_drag(self, event.scenePos(), event.modifiers())
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self._parent_shape.end_handle_drag(self)
        else:
            super().mouseReleaseEvent(event)


class HandleLayer(QGraphicsItem):
    """Holds a selected shape's handles above every other shape of the slide.

    A child item is drawn and hit with its parent, so handles left on a shape that sits
    behind another would be out of reach. The layer copies the shape's place and turn,
    which keeps handle positions in the shape's own coordinates.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemHasNoContents, True)
        self.setZValue(HANDLE_LAYER_Z)

    def boundingRect(self) -> QRectF:
        return QRectF()

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """Nothing of its own to draw."""

    def follow(self, item: QGraphicsItem) -> None:
        self.setPos(item.pos())
        self.setTransformOriginPoint(item.transformOriginPoint())
        self.setRotation(item.rotation())


class ShapeGraphicsItem(QGraphicsObject):
    """Interactive canvas item representing a presentation Shape."""

    geometryChanged = Signal()

    def __init__(self, shape: Shape, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.model = shape

        # Initial positioning from model
        self.setPos(shape.x, shape.y)
        self.setRotation(shape.rot)
        self.setTransformOriginPoint(shape.w / 2.0, shape.h / 2.0)

        # Graphics item flags
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)

        # In-place text editor & render cache state
        self.is_editing_text: bool = False
        self._text_editor: Any = None
        self._cached_pixmap: QPixmap | None = None
        self._cached_media_key: tuple[str, int, int] | None = None
        self._media_decode_failed: bool = False
        self._cached_autofit: tuple[Any, float, float] | None = None

        # Multimedia preview state
        self._is_preview_playing: bool = False
        self._media_playback: Any = None
        # Table cell selection (r1, c1, r2, c2) and the cell being edited in place
        self.table_sel: tuple[int, int, int, int] | None = None
        self._editing_cell: dict[str, Any] | None = None
        self._table_divider_drag: tuple[str, int, QPointF, list[float], list[float]] | None = None
        self._drag_initial_tbl_cols: list[float] = []
        self._drag_initial_tbl_rows: list[float] = []
        self._press_pos = QPointF(self.pos())
        self.retranslate_ui()

        # Handles
        self._handles: list[TransformHandleItem] = []
        self._handle_layer: HandleLayer | None = None
        self._syncing_geometry: bool = False
        self.crop_mode: bool = False
        self._drag_start_scene_pos = QPointF()
        self._drag_initial_rect = QRectF(shape.x, shape.y, shape.w, shape.h)
        self._drag_initial_rot = shape.rot
        self._drag_initial_adj = dict(shape.adj or {})
        self._drag_initial_kids: list[Shape] = []
        self._drag_initial_crop: dict[str, float] = {}
        self._create_handles()
        self._update_handles_visibility()

    def is_read_only(self) -> bool:
        """Whether the slide is only shown: see ``SlideScene.set_read_only``."""
        reads = getattr(self.scene(), "is_read_only", None)
        return reads is not None and bool(reads())

    @edits()
    def set_crop_mode(self, active: bool) -> None:
        """Toggle interactive picture crop handles."""
        self.crop_mode = bool(active)
        for hd in self._handles:
            hd.update()
        self.update()

    @property
    def shape_data(self) -> Shape:
        """Convenience alias for the underlying Shape data model."""
        return self.model

    def _create_handles(self) -> None:
        for h in self._handles:
            h.setParentItem(None)
        self._handles.clear()

        # Connector endpoints
        if self.model.is_connector:
            self._handles.append(TransformHandleItem(HandleType.START, self))
            self._handles.append(TransformHandleItem(HandleType.END, self))
            self._position_handles()
            return

        # 8 sizing handles
        for ht in [
            HandleType.NW,
            HandleType.N,
            HandleType.NE,
            HandleType.E,
            HandleType.SE,
            HandleType.S,
            HandleType.SW,
            HandleType.W,
        ]:
            self._handles.append(TransformHandleItem(ht, self))

        # 1 rotation handle
        self._handles.append(TransformHandleItem(HandleType.ROTATE, self))

        # Adjustment handles if available for geometry
        adj_defs = get_adjustment_handles(self.model.geom)
        for i in range(len(adj_defs)):
            self._handles.append(TransformHandleItem(HandleType.ADJUST, self, adjust_index=i))

        self._position_handles()

    def _position_handles(self) -> None:
        w = max(1.0, self.model.w)
        h = max(1.0, self.model.h)
        adj = self.model.adj or {}

        if self.model.is_connector:
            p1 = adj.get("p1")
            p2 = adj.get("p2")
            if p1 and p2:
                sx = float(p1[0]) - self.model.x
                sy = float(p1[1]) - self.model.y
                ex = float(p2[0]) - self.model.x
                ey = float(p2[1]) - self.model.y
            else:
                (sx, sy), (ex, ey) = connector_local_endpoints(
                    w, h, self.model.flip_h, self.model.flip_v
                )

            for hd in self._handles:
                if hd.handle_type == HandleType.START:
                    hd.setPos(sx, sy)
                elif hd.handle_type == HandleType.END:
                    hd.setPos(ex, ey)
            return

        for hd in self._handles:
            ht = hd.handle_type
            if ht == HandleType.NW:
                hd.setPos(0.0, 0.0)
            elif ht == HandleType.N:
                hd.setPos(w / 2.0, 0.0)
            elif ht == HandleType.NE:
                hd.setPos(w, 0.0)
            elif ht == HandleType.E:
                hd.setPos(w, h / 2.0)
            elif ht == HandleType.SE:
                hd.setPos(w, h)
            elif ht == HandleType.S:
                hd.setPos(w / 2.0, h)
            elif ht == HandleType.SW:
                hd.setPos(0.0, h)
            elif ht == HandleType.W:
                hd.setPos(0.0, h / 2.0)
            elif ht == HandleType.ROTATE:
                hd.setPos(w / 2.0, -ROT_HANDLE_OFFSET)
            elif ht == HandleType.ADJUST:
                defs = get_adjustment_handles(self.model.geom)
                if hd.adjust_index < len(defs):
                    ax, ay = defs[hd.adjust_index].get_pos(w, h, adj)
                    hd.setPos(ax, ay)

    def _update_handles_visibility(self, selected: bool | None = None) -> None:
        visible = self.isSelected() if selected is None else bool(selected)
        visible = visible and not self.is_read_only()
        self._lift_handles(visible)
        for hd in self._handles:
            hd.setVisible(visible)

    def _lift_handles(self, lift: bool) -> None:
        """Move the handles to a layer above all shapes, or back onto this one."""
        scene = self.scene()
        layer = self._handle_layer
        if lift and scene is not None and self.parentItem() is None:
            if layer is None:
                layer = self._handle_layer = HandleLayer()
                scene.addItem(layer)
            layer.follow(self)
            for hd in self._handles:
                hd.setParentItem(layer)
        elif layer is not None:
            self._handle_layer = None
            if not shiboken6.isValid(layer):  # the scene was cleared
                return
            for hd in self._handles:
                hd.setParentItem(self)
            if layer.scene() is not None:
                layer.scene().removeItem(layer)

    def _sync_handle_layer(self) -> None:
        layer = getattr(self, "_handle_layer", None)
        if layer is not None and shiboken6.isValid(layer):
            layer.follow(self)

    def boundingRect(self) -> QRectF:
        pad = HANDLE_SIZE + 2.0
        extra_top = ROT_HANDLE_OFFSET + pad if self.isSelected() else pad
        s3d = getattr(self.model, "scene3d", None)
        ex, ey = extrusion_vector(s3d)
        left = min(0.0, ex) - pad
        top = min(0.0, ey) - extra_top
        right = max(self.model.w, self.model.w + ex) + pad
        bottom = max(self.model.h, self.model.h + ey) + pad
        rect = QRectF(left, top, right - left, bottom - top)
        shadow = Shadow.from_dict((self.model.tbl or {}).get("shadow"))
        if shadow is not None:
            reach = shadow.dist + 2.0 * shadow.blur
            rect.adjust(-reach, -reach, reach, reach)
        if shows_its_back(s3d):
            solid = scene3d_transform(self.model.w, self.model.h, s3d).mapRect(
                QRectF(0.0, 0.0, self.model.w, self.model.h)
            )
            rect = rect.united(solid.adjusted(-pad, -pad, pad, pad))
        if s3d and str(s3d.get("camera", "") or "").startswith("isometric"):
            solid = extruded_plane_bounds(self.model.w, self.model.h, s3d)
            rect = rect.united(solid.adjusted(-pad, -pad, pad, pad))
        text = self.model.text
        overhang = warp_overhang(text)
        rect.adjust(-overhang, -overhang, overhang, overhang)
        if text is not None and text.scene3d and has_drawable_warp(text):
            solid = extruded_plane_bounds(self.model.w, self.model.h, text.scene3d)
            rect = rect.united(solid.adjusted(-pad, -pad, pad, pad))
        if text is not None and text.upright and self.model.rot:
            # Turned back, the text can reach past every side of its box.
            reach = math.hypot(self.model.w, self.model.h) / 2.0
            rect.adjust(-reach, -reach, reach, reach)
        route = self._route_outside_box()
        return rect if route is None else rect.united(route.adjusted(-pad, -pad, pad, pad))

    def _route_outside_box(self) -> QRectF | None:
        """Where a connector goes whose guides lead it out of its box; None for others (#1079)."""
        guides = self.model.adj
        if not guides or not self.model.is_connector:
            return None
        values = [v for k, v in guides.items() if k in ("adj1", "adj2", "adj3")]
        if not any(isinstance(v, (int, float)) and not 0 <= v <= 100000 for v in values):
            return None
        w, h = max(1.0, self.model.w), max(1.0, self.model.h)
        path = create_shape_path(self.model.geom, w, h, guides)
        return flip_transform(w, h, self.model.flip_h, self.model.flip_v).mapRect(
            path.boundingRect()
        )

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        rect = QRectF(0.0, 0.0, max(1.0, self.model.w), max(1.0, self.model.h))
        if self.model.tbl:  # the frame a table is dragged by reaches a little outside it
            rect.adjust(-TABLE_FRAME_OUT, -TABLE_FRAME_OUT, TABLE_FRAME_OUT, TABLE_FRAME_OUT)
        path.addRect(rect)
        return path

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = max(1.0, self.model.w)
        h = max(1.0, self.model.h)

        # 0. Chart rendering if shape is a chart
        if self.model.is_chart:
            from atboffice.modules.presentation.chart.model import ChartData
            from atboffice.modules.presentation.chart.painter import ChartPainter

            c_data = (
                self.model.chart
                if isinstance(self.model.chart, ChartData)
                else ChartData.from_dict(self.model.chart)
            )
            ChartPainter.paint_chart_in_points(painter, c_data, QRectF(0.0, 0.0, w, h))
            return

        # 0.1 Multimedia / Picture rendering
        if self.model.media_item or self.model.type == "image":
            geom_name = getattr(self.model, "geom", "rect") or "rect"
            clip_path = None
            if geom_name != "rect":
                pic_flip = flip_transform(w, h, self.model.flip_h, self.model.flip_v)
                clip_path = pic_flip.map(
                    create_shape_path(geom_name, w, h, self.model.adj, self.model.custom_path)
                )
            painter.save()
            pic_s3d = getattr(self.model, "scene3d", None)
            if pic_s3d:
                # A picture can sit on a 3D shape too: extrude its outline, then
                # draw it through the camera's projection.
                s3_xf = scene3d_transform(w, h, pic_s3d)
                outline = create_shape_path(geom_name, w, h, self.model.adj, self.model.custom_path)
                if pic_s3d.get("extrusion_h"):
                    self._paint_3d_extrusion(
                        painter, s3_xf.map(outline), pic_s3d, None, self.model.line
                    )
                painter.setTransform(s3_xf, True)
            if clip_path is not None and not clip_path.isEmpty():
                painter.setClipPath(clip_path, Qt.ClipOperation.IntersectClip)
            self._paint_media_or_image(painter, w, h)
            painter.restore()
            pic_line = self.model.line
            if pic_line is not None and pic_line.type != "none" and pic_line.width > 0:
                painter.save()
                if pic_s3d:  # the border turns with the picture (#1365)
                    painter.setTransform(s3_xf, True)
                painter.setPen(QPen(self._build_line_pen(pic_line, (w, h)).brush(), pic_line.width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                if clip_path is not None and not clip_path.isEmpty():
                    painter.drawPath(clip_path)
                else:
                    inset = pic_line.width / 2.0
                    painter.drawRect(QRectF(inset, inset, w - 2 * inset, h - 2 * inset))
                painter.restore()
            reflection = reflection_of(self.model.effects)
            if reflection is not None:
                frame = QPainterPath()
                frame.addRect(QRectF(0.0, 0.0, w, h))
                outline = clip_path if clip_path is not None and not clip_path.isEmpty() else frame

                def mirrored_picture(canvas: QPainter) -> None:
                    canvas.setClipPath(outline)
                    self._paint_media_or_image(canvas, w, h)

                self._paint_reflection(
                    painter,
                    outline,
                    QPen(Qt.PenStyle.NoPen),
                    reflection,
                    mirrored_picture,
                    QPointF(w / 2.0, h / 2.0),
                    self.model,
                )
            if self.isSelected():
                sel_pen = QPen(QColor(0, 120, 215, 180), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(sel_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(0.0, 0.0, w, h))
            return

        # 0.2 Table rendering if shape is a table
        if self.model.type == "table" or bool(self.model.tbl):
            self._paint_table(painter, w, h)
            if self.isSelected() and self.table_sel is not None:
                self._paint_table_selection(painter, w)
            if self.isSelected():
                sel_pen = QPen(QColor(0, 120, 215, 180), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(sel_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(0.0, 0.0, w, h))
            return

        # 0.3 SmartArt Diagram rendering (placeholder until the engine has laid out its shapes;
        # a laid-out diagram is drawn as the group below)
        if (self.model.is_diagram or bool(self.model.sa)) and not self.model.kids:
            self._paint_diagram(painter, w, h)
            if self.isSelected():
                sel_pen = QPen(QColor(0, 120, 215, 180), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(sel_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(0.0, 0.0, w, h))
            return

        # 0.4 Group rendering
        if self.model.type == "group" and self.model.kids:
            self._paint_group(painter, w, h)
            if self.isSelected():
                sel_pen = QPen(QColor(0, 120, 215, 180), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(sel_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(0.0, 0.0, w, h))
            return

        # Flips mirror the geometry (and its shadow) inside the box; text stays upright.
        # A shape whose text is being edited lies flat below it, as in PowerPoint (#1371).
        s3d = getattr(self.model, "scene3d", None) if not self.is_editing_text else None
        flip_xf = flip_transform(w, h, self.model.flip_h, self.model.flip_v)
        geom_xf = flip_xf * scene3d_transform(w, h, s3d) if s3d else flip_xf

        # 1. Shadow & glow effects (skip for invisible/unfilled shapes such as text-only boxes)
        local_poly = self._local_poly(self.model)
        is_open = self.model.is_connector or self.model.geom in OPEN_GEOMETRIES
        has_visible_body = (
            getattr(getattr(self.model, "fill", None), "type", "none") != "none"
            or getattr(getattr(self.model, "line", None), "type", "none") != "none"
        )
        shadow = theme_shadow(self._design(), self.model)
        if has_visible_body and (shadow or getattr(self.model, "glow", None)):
            sh_path = geom_xf.map(
                create_shape_path(
                    self.model.geom,
                    w,
                    h,
                    self.model.adj,
                    self.model.custom_path,
                    poly=local_poly,
                )
            )
            eff_lw = max(1.0, float(getattr(self.model.line, "width", 1.0) or 1.0))
            if shadow:
                sh_dist = shadow.dist
                sh_ang = math.radians(shadow.angle)
                sh_col = self._effect_color(shadow.color)
                sh_col.setAlphaF(max(0.0, min(1.0, float(shadow.alpha))))
                paint_blurred_path_effect(
                    painter,
                    sh_path,
                    sh_col,
                    float(getattr(shadow, "blur", 0.0) or 0.0),
                    offset_x=math.cos(sh_ang) * sh_dist,
                    offset_y=math.sin(sh_ang) * sh_dist,
                    is_open=is_open,
                    pen_width_px=eff_lw,
                )
            glow = getattr(self.model, "glow", None)
            g_rad = glow_radius(glow) if isinstance(glow, dict) else 0.0
            if g_rad > 0.0:
                g_col = self._effect_color(str(glow.get("color", "#FFC000")))
                g_col.setAlphaF(max(0.0, min(1.0, float(glow.get("alpha", 0.6)))))
                paint_glow(painter, sh_path, g_col, g_rad, is_open=is_open, line_width=eff_lw)

        # 2. Main shape path
        path = geom_xf.map(
            create_shape_path(
                self.model.geom,
                w,
                h,
                self.model.adj,
                self.model.custom_path,
                poly=local_poly,
            )
        )

        # An empty placeholder is only an editing aid: print and export leave it out.
        empty_ph = self._is_empty_placeholder()
        show_prompts = self._shows_placeholder_prompts()

        if not empty_ph or show_prompts:
            fill_obj = getattr(self.model, "fill", None)
            if s3d and not is_open:
                self._paint_3d_extrusion(painter, path, s3d, fill_obj, self.model.line)
                fill_obj = self._lit(fill_obj, lit_front_color, s3d)
            line_obj = getattr(self.model, "line", None)
            if s3d and not is_open:
                line_obj = self._lit(line_obj, lit_outline_color, s3d)
            line_pen = self._build_line_pen(line_obj, (w, h))
            self._paint_soft_body(painter, path, w, h, fill_obj, line_pen, self.model)
            if self.model.geom in ACTION_BUTTON_GEOMETRIES:
                self._paint_action_button_icon(painter, w, h, geom_xf, fill_obj, line_pen)
            if (
                line_obj is not None
                and line_obj.type != "none"
                and (line_obj.head or line_obj.tail)
            ):
                self._paint_line_ends(painter, path, line_obj, line_pen, self.model)

        # 3. Draw inner text if present and not currently being edited
        if not self.is_editing_text and self.model.text and self.model.text.plain_text.strip():
            self._paint_text(painter, w, h)

        reflection = reflection_of(self.model.effects)
        if reflection is not None and has_visible_body and not empty_ph:

            def mirrored(canvas: QPainter) -> None:
                self._paint_soft_body(canvas, path, w, h, fill_obj, line_pen, self.model)
                if line_obj is not None and (line_obj.head or line_obj.tail):
                    self._paint_line_ends(canvas, path, line_obj, line_pen, self.model)
                text = self.model.text
                if text and text.plain_text.strip() and not self.is_editing_text:
                    self._paint_text(canvas, w, h)

            self._paint_reflection(
                painter, path, line_pen, reflection, mirrored, QPointF(w / 2.0, h / 2.0), self.model
            )

        # 3b. Edit view: prompt text and dashed outline for an empty placeholder
        if empty_ph and show_prompts:
            if not self.is_editing_text:
                self._paint_placeholder_prompt(painter, w, h)
            # The layout's own prompt text gets a solid frame at the very edge, as in
            # PowerPoint; these boxes often fit their one line exactly (#915).
            own_prompt = self._has_layout_prompt()
            style = Qt.PenStyle.SolidLine if own_prompt else Qt.PenStyle.DashLine
            outline_pen = QPen(PLACEHOLDER_OUTLINE_COLOR, 1.0, style)
            outline_pen.setCosmetic(True)
            painter.setPen(outline_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = 0.0 if own_prompt else 0.5
            painter.drawRect(QRectF(inset, inset, max(0.0, w - 2 * inset), max(0.0, h - 2 * inset)))

        # 4. Selection bounding ring
        if self.isSelected() and not self.model.is_connector:
            sel_pen = QPen(QColor(0, 120, 215, 180), 1.0, Qt.PenStyle.DashLine)
            painter.setPen(sel_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(0.0, 0.0, w, h))

        # 5. Connection sites indicator during drag/hover
        if getattr(self, "_show_connection_sites", False) and not self.model.is_connector:
            highlight_idx = getattr(self, "_highlight_site_idx", None)
            sites = get_shape_connection_sites(self.model.geom, w, h, self.model.adj)
            painter.save()
            for idx, (lx, ly) in enumerate(sites):
                is_hl = idx == highlight_idx
                r = 4.5 if is_hl else 3.0
                dot_rect = QRectF(lx - r, ly - r, r * 2.0, r * 2.0)
                if is_hl:
                    painter.setPen(QPen(QColor(0, 150, 0), 1.5))
                    painter.setBrush(QBrush(QColor(0, 230, 0)))
                else:
                    painter.setPen(QPen(QColor(0, 100, 200), 1.0))
                    painter.setBrush(QBrush(QColor(255, 255, 255)))
                painter.drawEllipse(dot_rect)
            painter.restore()

    @staticmethod
    def _paint_reflection(
        painter: QPainter,
        path: QPainterPath,
        pen: QPen,
        spec: Reflection,
        draw: Callable[[QPainter], None],
        center: QPointF,
        shape: Shape,
    ) -> None:
        """The ``a:reflection`` of a shape whose outline is ``path`` (#1034)."""
        half = pen.widthF() / 2.0 if pen.style() != Qt.PenStyle.NoPen else 0.0
        bounds = path.boundingRect().adjusted(-half, -half, half, half)
        turn = float(shape.rot or 0.0)
        painter.save()
        if turn and not spec.turns_with_shape:
            # The reflection stays below a turned shape: mirror the turned picture.
            turned = QTransform().translate(center.x(), center.y()).rotate(turn)
            turned.translate(-center.x(), -center.y())
            upright = draw

            def draw_turned(canvas: QPainter) -> None:
                canvas.setTransform(turned, True)
                upright(canvas)

            painter.setTransform(turned.inverted()[0], True)
            bounds = turned.mapRect(bounds)
            draw = draw_turned
        paint_reflection(painter, bounds, spec, draw)
        painter.restore()

    def _current_design(self) -> Any:
        """Return the active DesignTemplate for this item's slide, if any."""
        scene = self.scene()
        if not scene:
            return None
        pres = getattr(scene, "presentation", None)
        slide = getattr(scene, "slide", None)
        if pres and hasattr(pres, "designs") and pres.designs:
            if slide and getattr(slide, "design_id", "") in pres.designs:
                return pres.designs[slide.design_id]
            return next(iter(pres.designs.values()), None)
        return None

    def _build_line_pen(self, line_obj: Any, size: tuple[float, float] | None = None) -> QPen:
        """Build a QPen for a shape's Line style.

        ``size`` is that of the shape, which a gradient line is spread over.
        """
        if line_obj is None or line_obj.type == "none":
            return QPen(Qt.PenStyle.NoPen)
        lc = self._resolve_color(line_obj.color)
        raw_alpha = getattr(line_obj, "alpha", 1.0)
        if isinstance(raw_alpha, (int, float)) and math.isfinite(raw_alpha):
            lc.setAlphaF(max(0.0, min(1.0, float(raw_alpha))))
        raw_lw = getattr(line_obj, "width", 1.0)
        line_w = (
            max(1.0, float(raw_lw))
            if isinstance(raw_lw, (int, float)) and math.isfinite(raw_lw)
            else 1.0
        )
        pen = build_dml_pen(
            lc,
            line_w,
            dash=getattr(line_obj, "dash", "solid") or "solid",
            custom_dash=getattr(line_obj, "custom_dash", None),
            cap=getattr(line_obj, "cap", "flat") or "flat",
            join=getattr(line_obj, "join", "miter") or "miter",
        )
        grad = getattr(line_obj, "grad", None)
        if grad is not None:
            from atboffice.modules.presentation.views.background_renderer import fill_gradient

            scene_slide = getattr(self.scene(), "slide", None)
            box = QRectF(0.0, 0.0, *(size or (self.model.w, self.model.h)))
            gradient = fill_gradient(
                box, grad, self._current_design(), getattr(scene_slide, "clr_map_ovr", None)
            )
            brush = QBrush(gradient)
            # Arrowheads and others that take one colour of the pen get that of a middle stop.
            stops = gradient.stops()
            brush.setColor(stops[len(stops) // 2][1])
            pen.setBrush(brush)
        return pen

    def _lit(
        self,
        look: Any,
        light: Callable[[QColor, dict[str, Any] | None], QColor],
        scene3d: dict[str, Any],
    ) -> Any:
        """A solid fill or line of the front of a solid, in its colour under the light."""
        if look is None or look.type != "solid" or getattr(look, "grad", None) is not None:
            return look
        color = self._resolve_color(look.color)
        lit = light(color, scene3d)
        return look if lit == color else dataclasses.replace(look, color=lit.name())

    def _paint_3d_extrusion(
        self,
        painter: QPainter,
        path: QPainterPath,
        scene3d: dict[str, Any],
        fill_obj: Any,
        line_obj: Any = None,
        turned: float = 0.0,
    ) -> None:
        """Render shaded 3D extruded side walls behind ``path``.

        ``turned`` is the rotation of a member of this group.
        Without a colour of their own they have that of the outline, else of the fill (#1306).
        """
        if is_wireframe(scene3d):
            return  # only edges, which ``_paint_soft_body`` draws
        lit_as_measured = is_lit_as_measured(scene3d)
        ext_clr = scene3d.get("extrusion_color")
        if ext_clr:
            base_col = self._resolve_color(str(ext_clr))
        elif line_obj is not None and line_obj.is_visible:
            base_col = self._resolve_color(line_obj.color)
        elif fill_obj is not None and getattr(fill_obj, "type", "none") == "solid":
            base_col = self._resolve_color(fill_obj.color)
            if not lit_as_measured:
                base_col = base_col.darker(130)
        elif fill_obj is not None and getattr(fill_obj, "stops", None):
            base_col = self._resolve_color(str(fill_obj.stops[0].get("c", "#808080")))
            if not lit_as_measured:
                base_col = base_col.darker(130)
        else:
            base_col = QColor("#808080")
        paint_extrusion_walls(painter, path, scene3d, base_col, rotation=self.model.rot + turned)

    def _paint_action_button_icon(
        self,
        painter: QPainter,
        w: float,
        h: float,
        geom_xf: QTransform,
        fill_obj: Any,
        line_pen: QPen,
    ) -> None:
        """Draw an action button's icon in shades of its fill, outlined with its line."""
        parts = action_button_icon(self.model.geom, w, h)
        if not parts:
            return
        fill_type = getattr(fill_obj, "type", "none") if fill_obj is not None else "none"
        color = getattr(fill_obj, "color", None)
        base = self._resolve_color(color) if fill_type != "none" and color else QColor("#C0C0C0")
        painter.save()
        for part, mode in parts:
            mapped = geom_xf.map(part)
            painter.fillPath(mapped, QBrush(shade_color(base, mode)))
            if line_pen.style() != Qt.PenStyle.NoPen:
                painter.strokePath(mapped, line_pen)
        painter.restore()

    def _paint_soft_body(
        self,
        painter: QPainter,
        path: QPainterPath,
        w: float,
        h: float,
        fill_obj: Any,
        line_pen: QPen,
        shape: Shape,
    ) -> None:
        """Fill and stroke ``path``, faded towards its edges when ``shape`` has a soft edge."""
        radius = soft_edge_of(shape.effects)
        is_open = shape.is_connector or shape.geom in OPEN_GEOMETRIES
        scene3d = getattr(shape, "scene3d", None)
        if scene3d and is_wireframe(scene3d) and not is_open:
            pen = self._wireframe_pen(scene3d, fill_obj, line_pen)
            if pen is not None:
                paint_wireframe(painter, path, scene3d, pen)
            return
        if radius is not None and is_open:
            head, tail = (getattr(shape.line, end, None) for end in ("head", "tail"))

            def draw_line(canvas: QPainter) -> None:
                self._paint_fill_and_line(canvas, path, w, h, fill_obj, line_pen, shape)
                paint_dml_arrow_heads(canvas, path, line_pen, head, tail)

            paint_soft_edge_line(painter, path, radius, line_pen, draw_line, head, tail)
            return
        # A solid's sides lie outside its outline.
        if radius is None or getattr(shape, "scene3d", None):
            self._paint_fill_and_line(painter, path, w, h, fill_obj, line_pen, shape)
            if not is_open:
                self._paint_bevel(painter, path, fill_obj, line_pen, shape)
            return
        width = line_pen.widthF() if line_pen.style() != Qt.PenStyle.NoPen else 0.0
        paint_soft_edge_shape(
            painter,
            path,
            radius,
            lambda canvas: self._paint_fill_and_line(canvas, path, w, h, fill_obj, line_pen, shape),
            width,
        )

    def _wireframe_pen(self, scene3d: dict[str, Any], fill_obj: Any, line_pen: QPen) -> QPen | None:
        """The line of a wireframe's edges; without one, a thin line in the solid's colour."""
        if line_pen.style() != Qt.PenStyle.NoPen:
            return line_pen
        color = scene3d.get("extrusion_color")
        if not color and getattr(fill_obj, "type", "none") == "solid":
            color = fill_obj.color
        return QPen(self._resolve_color(str(color)), 1.0) if color else None

    def _paint_bevel(
        self, painter: QPainter, path: QPainterPath, fill_obj: Any, line_pen: QPen, shape: Shape
    ) -> None:
        """Light the rim of a shape with an ``a:bevelT`` (#1147)."""
        fill_type = getattr(fill_obj, "type", "none") if fill_obj is not None else "none"
        if fill_type == "none":
            return
        fill = self._resolve_color(fill_obj.color) if fill_type == "solid" else None
        if fill is not None and (fill.alpha() < 255 or getattr(fill_obj, "alpha", 1.0) < 1.0):
            fill = None
        stroked = line_pen.style() != Qt.PenStyle.NoPen
        plain = line_pen.style() == Qt.PenStyle.SolidLine and line_pen.color().alpha() == 255
        paint_bevel(
            painter,
            path,
            getattr(shape, "scene3d", None),
            fill,
            line_pen.color() if stroked and plain else None,
            line_pen.widthF() if stroked else 0.0,
        )

    def _paint_fill_and_line(
        self,
        painter: QPainter,
        path: QPainterPath,
        w: float,
        h: float,
        fill_obj: Any,
        line_pen: QPen,
        shape_model: Shape | None = None,
    ) -> None:
        """Fill and stroke ``path`` uniformly across solid, gradient, pattern, and image fills."""
        mdl = shape_model or self.model
        fill_type = getattr(fill_obj, "type", "none") if fill_obj is not None else "none"
        cmpd = getattr(getattr(mdl, "line", None), "cmpd", "sng") or "sng"
        is_open = mdl.is_connector or mdl.geom in OPEN_GEOMETRIES
        if fill_type in ("grad", "patt", "img", "bg") and not is_open:
            from atboffice.modules.presentation.views.background_renderer import paint_fill_rect

            painter.save()
            painter.setClipPath(path)
            if fill_type == "grad" and getattr(fill_obj, "rot_with_shape", True):
                # The gradient is mirrored with the shape; ``path`` is flipped already (#953).
                painter.setTransform(flip_transform(w, h, mdl.flip_h, mdl.flip_v), True)
            paint_fill_rect(
                painter,
                QRectF(0.0, 0.0, w, h),
                fill_obj,
                design=self._current_design(),
            )
            painter.restore()
            if line_pen.style() != Qt.PenStyle.NoPen:
                stroke_dml_path(painter, path, line_pen, cmpd=cmpd)
            return

        fill_brush = QBrush(Qt.BrushStyle.NoBrush)
        if not is_open and fill_obj is not None and fill_type == "solid":
            c = self._resolve_color(fill_obj.color)
            raw_alpha = getattr(fill_obj, "alpha", 1.0)
            alpha = (
                max(0.0, min(1.0, float(raw_alpha)))
                if isinstance(raw_alpha, (int, float)) and math.isfinite(raw_alpha)
                else 1.0
            )
            c.setAlphaF(alpha)
            fill_brush = QBrush(c)

        if fill_brush.style() != Qt.BrushStyle.NoBrush:
            painter.fillPath(path, fill_brush)
        if line_pen.style() != Qt.PenStyle.NoPen:
            stroke_dml_path(painter, path, line_pen, cmpd=cmpd)

    def _design(self) -> Any | None:
        """The design of the slide this shape is drawn on."""
        scene = self.scene()
        pres = getattr(scene, "presentation", None) if scene else None
        designs = getattr(pres, "designs", None)
        if not designs:
            return None
        key = getattr(getattr(scene, "slide", None), "design_id", "")
        return designs.get(key) or next(iter(designs.values()))

    def _effect_color(self, color: str) -> QColor:
        """Colour of a shadow or glow, its transforms applied as PowerPoint does."""
        slot, mods = split_color_token(color)
        if not mods:
            return self._resolve_color(color)
        base = self._resolve_color(slot).name()
        return QColor(apply_color_mods(base, mods, clamp_saturation=False))

    def _resolve_color(self, color_name: str | None) -> QColor:
        """Resolve color names or hex strings to QColor."""
        if not color_name:
            return QColor("#000000")
        if color_name.startswith("#") or color_name.startswith("rgb"):
            return QColor(color_name)

        design = None
        clr_map_ovr = None
        scene = self.scene()
        if scene:
            pres = getattr(scene, "presentation", None)
            slide = getattr(scene, "slide", None)
            if slide:
                clr_map_ovr = getattr(slide, "clr_map_ovr", None)
            if pres and hasattr(pres, "designs") and pres.designs:
                if slide and getattr(slide, "design_id", "") in pres.designs:
                    design = pres.designs[slide.design_id]
                else:
                    design = next(iter(pres.designs.values()), None)

        from atboffice.modules.presentation.models.designs import resolve_color

        hex_val = resolve_color(color_name, design=design, fallback="", clr_map_ovr=clr_map_ovr)
        if hex_val:
            return QColor(hex_val)

        # Standard palette mappings
        preset_map = {
            "accent1": "#2B579A",
            "accent2": "#D24726",
            "accent3": "#008A00",
            "accent4": "#825A2C",
            "accent5": "#002050",
            "accent6": "#E2B200",
            "hlink": "#0000FF",
            "folhlink": "#800080",
            "tx1": "#000000",
            "tx2": "#595959",
            "bg1": "#FFFFFF",
            "bg2": "#EBEBEB",
            "white": "#FFFFFF",
            "black": "#000000",
        }
        hex_val = preset_map.get(color_name.lower(), "#2B579A")
        return QColor(hex_val)

    def _is_empty_placeholder(self) -> bool:
        """True for a placeholder whose text body exists but holds no text."""
        text_body = self.model.text
        return self.model.placeholder is not None and text_body is not None and text_body.is_empty()

    def _has_layout_prompt(self) -> bool:
        """True when the layout gives this empty placeholder a prompt of its own."""
        prompt = self.model.text.prompt_run if self.model.text else None
        return prompt is not None and bool(prompt.text)

    def _shows_placeholder_prompts(self) -> bool:
        """Prompts belong to the edit canvas only; scenes opt in explicitly."""
        scene = self.scene()
        if not (scene is not None and getattr(scene, "show_placeholder_prompts", False)):
            return False
        return not self._is_covered_by_content()

    def _is_covered_by_content(self) -> bool:
        """True when an object stacked above (a chart, picture, table, ...) hides this one.

        It counts once the object covers most of the placeholder or a good part of its prompt:
        the prompt and dashed frame would only show around it, or through it, as clutter.
        PowerPoint keeps a prompt that an object only touches (#1033).
        """
        scene = self.scene()
        if scene is None:
            return False
        mine = self.sceneBoundingRect()
        if mine.isEmpty():
            return False
        area = mine.width() * mine.height()
        prompt = self._prompt_rect()
        for item in scene.items(mine, Qt.ItemSelectionMode.IntersectsItemBoundingRect):
            if item is self:
                return False
            if not item.isVisible() or getattr(item, "model", None) is None:
                continue
            if self.isAncestorOf(item) or item.isAncestorOf(self):
                continue
            is_empty = getattr(item, "_is_empty_placeholder", None)
            if callable(is_empty) and is_empty():
                continue
            over = item.sceneBoundingRect().intersected(mine)
            if over.width() * over.height() >= 0.5 * area:
                return True
            body = item.mapRectToScene(QRectF(0.0, 0.0, item.model.w, item.model.h))
            if prompt is None or item.model.is_connector:
                continue
            hit = body.intersected(prompt)
            if hit.width() * hit.height() >= _HIDING_SHARE * prompt.width() * prompt.height():
                return True
        return False

    def _prompt_rect(self) -> QRectF | None:
        """Scene rectangle the prompt's text takes up, by estimate."""
        from atboffice.modules.presentation.tools.placement import text_box

        ph = self.model.placeholder
        prompt = build_prompt_body(self.model.text, ph.type if ph else None)
        box = text_box(self.model, prompt) if prompt is not None else None
        return QRectF(*box) if box is not None else None

    def _paint_picture_slot(self, painter: QPainter, w: float, h: float) -> None:
        """Mark an empty place for a picture in the middle, as PowerPoint does while editing."""
        from atboffice.ui.icons import get_office_pixmap

        matrix = painter.worldTransform()
        zoom = math.sqrt(abs(matrix.determinant())) or 1.0
        side = min(_SLOT_ICON / zoom, w * 0.6, h * 0.6)
        device = painter.device()
        dpr = device.devicePixelRatioF() if device is not None else 1.0
        icon = get_office_pixmap("picture", _SLOT_ICON, dpr=dpr)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        place = QRectF((w - side) / 2.0, (h - side) / 2.0, side, side)
        painter.drawPixmap(place, icon, QRectF(icon.rect()))
        painter.restore()

    def _paint_placeholder_prompt(self, painter: QPainter, w: float, h: float) -> None:
        """Draw the empty placeholder's prompt in its inherited text style."""
        ph = self.model.placeholder
        prompt = build_prompt_body(self.model.text, ph.type if ph else None)
        if prompt is not None:
            for run in (r for p in prompt.paragraphs for r in p.runs):
                if run.color is None and run.grad is None:
                    run.color = self._placeholder_text_color()
            self._paint_text(painter, w, h, text_body=prompt, use_autofit_cache=False)

    def _placeholder_text_color(self) -> str:
        """The colour the master gives text in a placeholder of this kind (#1033)."""
        kind = self.model.placeholder.type if self.model.placeholder else ""
        bucket = "title" if kind in ("title", "ctrTitle") else "body"
        styles = getattr(self._design(), "text_styles", None) or {}
        levels = styles.get(kind) or styles.get(bucket)
        first: Any = None
        if isinstance(levels, dict):
            first = levels.get(0) or levels.get("0")
        elif isinstance(levels, list) and levels:
            first = levels[0]
        if not isinstance(first, dict):
            first = {"rPr": getattr(first, "r_pr", None)}
        color = first.get("color") or (first.get("rPr") or {}).get("color")
        return color if isinstance(color, str) and color else "tx1"

    def light_placeholder_color(self) -> str | None:
        """:meth:`_placeholder_text_color` where it is light, for a dark slide; else None."""
        if self.model.placeholder is None:
            return None
        color = self._placeholder_text_color()
        return color if self._resolve_color(color).lightness() > 128 else None

    def _paint_text(
        self,
        painter: QPainter,
        w: float,
        h: float,
        text_body: TextBody | None = None,
        use_autofit_cache: bool = True,
    ) -> None:
        """Draw multiline text within shape boundaries."""
        if text_body is None:
            text_body = self.model.text
        if not text_body or text_body.is_empty():
            return

        scene = self.scene()
        slide_idx = 0
        pres = None
        if scene:
            pres = getattr(scene, "presentation", None)
            slide = getattr(scene, "slide", None)
            if pres and slide and hasattr(pres, "slides") and slide in pres.slides:
                try:
                    slide_idx = pres.slides.index(slide)
                except ValueError:
                    slide_idx = 0

        from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

        painter.save()
        ShapeTextEditorItem.render_static_text(
            painter,
            text_body,
            self._place_text(painter, self.model, text_body, w, h),
            self._resolve_color,
            slide_index=slide_idx,
            presentation=pres,
            autofit_cache_host=self if use_autofit_cache else None,
            turn=text_body.turn_in_shape(self.model.flip_v),
        )
        painter.restore()

    @staticmethod
    def _place_text(
        painter: QPainter, shape: Shape, text_body: TextBody, w: float, h: float
    ) -> QRectF:
        """Where the text of ``shape`` goes; ``painter`` is turned back for upright text.

        On a shape turned in space the text lies on its front (#1371), unless it has a place
        in space of its own or stays flat (``a:flatTx``).
        """
        scene3d = getattr(shape, "scene3d", None)
        if scene3d and not text_body.scene3d:
            painter.setTransform(scene3d_transform(w, h, scene3d), True)
        frame = preset_text_rect(shape.geom, w, h, shape.flip_h, shape.flip_v, shape.adj)
        if not text_body.upright:
            return text_area(frame, text_body.insets, w, h)
        center = frame.center()
        painter.translate(center)
        painter.rotate(-shape.rot)
        painter.translate(-center)
        whole = (h, w) if lies_across(shape.rot) else (w, h)
        return text_area(upright_text_rect(frame, shape.rot), text_body.insets, *whole)

    def retranslate_ui(self) -> None:
        """Update tooltips and labels on locale switch."""
        if self.model.media_item:
            is_vid = (
                getattr(self.model.media_item, "is_video", False)
                if not isinstance(self.model.media_item, dict)
                else self.model.media_item.get("is_video", False)
            )
            media_lbl = safe_tr("视频") if is_vid else safe_tr("音频")
            preview_hint = safe_tr("单击中央徽标预览播放")
            tip = f"{media_lbl}{safe_tr('多媒体')}: {self.model.name} ({preview_hint})"
            self.setToolTip(tip)

    def _hit_table_divider(self, pos: QPointF) -> tuple[str, int] | None:
        """Return ('col', idx) or ('row', idx) if pos is near an interior table divider."""
        if (
            self.model.type != "table"
            or not self.model.tbl
            or self.is_editing_text
            or self.is_read_only()
            or pos.x() < 0
            or pos.y() < 0
            or pos.x() > max(1.0, self.model.w)
            or pos.y() > max(1.0, self.model.h)
        ):
            return None
        from atboffice.modules.presentation.tools import table_ops

        tbl = self.model.tbl
        cols = table_ops.scaled_cols(tbl, max(1.0, self.model.w))
        acc_x = 0.0
        for idx in range(len(cols) - 1):
            acc_x += cols[idx]
            if abs(pos.x() - acc_x) <= 4.5:
                return ("col", idx)
        rows = tbl.get("rows") or []
        acc_y = 0.0
        for idx in range(len(rows) - 1):
            acc_y += float(rows[idx].get("h", 30.0))
            if abs(pos.y() - acc_y) <= 4.5:
                return ("row", idx)
        return None

    def _on_table_frame(self, pos: QPointF) -> bool:
        """True on the ring along a table's outer border, which drags the whole table."""
        if not self.model.tbl or self.is_editing_text:
            return False
        w, h = max(1.0, self.model.w), max(1.0, self.model.h)
        inner = QRectF(0.0, 0.0, w, h)
        dx, dy = min(TABLE_FRAME_IN, w / 6.0), min(TABLE_FRAME_IN, h / 6.0)
        return self.shape().contains(pos) and not inner.adjusted(dx, dy, -dx, -dy).contains(pos)

    def hoverMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        div = self._hit_table_divider(event.pos())
        if div is not None:
            self.setCursor(
                Qt.CursorShape.SplitHCursor if div[0] == "col" else Qt.CursorShape.SplitVCursor
            )
        elif self._on_table_frame(event.pos()) and not self.is_read_only():
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.unsetCursor()
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        """Handle media preview, table divider drag, table selection, or standard move."""
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.model.media_item
            and not self.is_editing_text
        ):
            pos = event.pos()
            w = max(1.0, self.model.w)
            h = max(1.0, self.model.h)
            badge_d = min(50.0, min(w, h) * 0.38)
            cx = w / 2.0
            cy = h / 2.0 - (8.0 if h >= 70.0 else 0.0)
            badge_r = QRectF(cx - badge_d / 2.0, cy - badge_d / 2.0, badge_d, badge_d)
            bar_h = 24.0
            bar_r = QRectF(0.0, h - bar_h, w, bar_h) if h >= 60.0 else QRectF()
            if badge_r.contains(pos) or (bar_r.isValid() and bar_r.contains(pos)):
                self.toggle_media_preview()
                event.accept()
                return
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.model.tbl
            and not self.is_editing_text
        ):
            div = self._hit_table_divider(event.pos())
            if div is not None:
                from atboffice.modules.presentation.tools import table_ops

                tbl = self.model.tbl
                table_ops.normalize(tbl)
                orig_cols = table_ops.scaled_cols(tbl, max(1.0, self.model.w))
                orig_rows = [float(r.get("h", 30.0)) for r in tbl.get("rows") or []]
                self._table_divider_drag = (div[0], div[1], event.pos(), orig_cols, orig_rows)
                event.accept()
                return
            if self._on_table_frame(event.pos()):
                self.table_sel = None  # the frame picks the whole table
                self.update()
            else:
                self._select_table_cell_at(
                    event.pos(), extend=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                )
        self._press_pos = self.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        drag = getattr(self, "_table_divider_drag", None)
        if drag is not None and self.model.tbl:
            from atboffice.modules.presentation.tools import table_ops

            kind, idx, start_pos, orig_cols, orig_rows = drag
            tbl = self.model.tbl
            if kind == "col" and idx + 1 < len(orig_cols):
                dx = event.pos().x() - start_pos.x()
                pair_sum = orig_cols[idx] + orig_cols[idx + 1]
                new_left = max(
                    table_ops.MIN_COL_W, min(pair_sum - table_ops.MIN_COL_W, orig_cols[idx] + dx)
                )
                new_right = max(table_ops.MIN_COL_W, pair_sum - new_left)
                new_cols = list(orig_cols)
                new_cols[idx] = round(new_left, 2)
                new_cols[idx + 1] = round(new_right, 2)
                tbl["cols"] = new_cols
                tbl.pop("fit", None)  # widths set by hand no longer follow the text
                self.update()
            elif kind == "row" and idx < len(orig_rows):
                dy = event.pos().y() - start_pos.y()
                new_rh = max(table_ops.MIN_ROW_H, round(orig_rows[idx] + dy, 2))
                tbl["rows"][idx]["h"] = new_rh
                self.prepareGeometryChange()
                self.model.h = round(table_ops.table_height(tbl), 2)
                self._position_handles()
                self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)
        if self.table_sel is not None and self.pos() != self._press_pos:
            self.table_sel = None  # the press moved the table; it did not pick a cell
            self.update()

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if getattr(self, "_table_divider_drag", None) is not None:
            self._table_divider_drag = None
            sc = self.scene()
            if sc and hasattr(sc, "contentEdited"):
                sc.contentEdited.emit()
            self.geometryChanged.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _select_table_cell_at(self, pos: QPointF, extend: bool = False) -> tuple[int, int] | None:
        """Make the cell under ``pos`` the active cell (Shift extends the range)."""
        from atboffice.modules.presentation.tools import table_ops

        tbl = self.model.tbl or {}
        hit = table_ops.hit_test(tbl, max(1.0, self.model.w), pos.x(), pos.y())
        if hit is None:
            return None
        r, c = hit
        if extend and self.table_sel is not None:
            r1, c1, _r2, _c2 = self.table_sel
            rect = (min(r1, r), min(c1, c), max(r1, r), max(c1, c))
            self.table_sel = table_ops.expand_to_merges(tbl, rect)
        else:
            self.table_sel = table_ops.span_of(tbl, r, c)
        self.update()
        cells_picked = getattr(self.scene(), "cellSelectionChanged", None)
        if cells_picked is not None:
            cells_picked.emit()
        return hit

    def selected_cells_text(self) -> str:
        """Text of the picked table cells, tabs between columns and lines between rows."""
        from atboffice.modules.presentation.tools import table_ops

        if self.table_sel is None or not self.model.tbl:
            return ""
        r1, c1, r2, c2 = self.table_sel
        tbl = copy.deepcopy(self.model.tbl)  # reading a cell may convert it
        return "\n".join(
            "\t".join(table_ops.cell_plain_text(tbl, r, c) for c in range(c1, c2 + 1))
            for r in range(r1, r2 + 1)
        )

    def _paint_table_selection(self, painter: QPainter, w: float) -> None:
        from atboffice.modules.presentation.tools import table_ops

        tbl = self.model.tbl or {}
        n_rows, n_cols = table_ops.dims(tbl)
        if not n_rows or not n_cols or self.table_sel is None:
            return
        r1, c1, r2, c2 = self.table_sel
        r2, c2 = min(r2, n_rows - 1), min(c2, n_cols - 1)
        if r1 > r2 or c1 > c2:
            self.table_sel = None
            return
        x1, y1, _, _ = table_ops.cell_rect(tbl, w, r1, c1)
        x2, y2, w2, h2 = table_ops.cell_rect(tbl, w, r2, c2)
        painter.save()
        painter.setPen(QPen(QColor(0, 120, 215), 1.5))
        painter.setBrush(QBrush(QColor(0, 120, 215, 40)))
        painter.drawRect(QRectF(x1, y1, (x2 + w2) - x1, (y2 + h2) - y1))
        painter.restore()

    def _paint_line_ends(
        self, painter: QPainter, path: QPainterPath, line_obj: Any, pen: QPen, shape: Shape
    ) -> None:
        """Draw DrawingML head/tail arrowheads at the ends of an open path."""
        if soft_edge_of(shape.effects) is not None and (
            shape.is_connector or shape.geom in OPEN_GEOMETRIES
        ):
            return  # ``_paint_soft_body`` fades them together with the line
        paint_dml_arrow_heads(
            painter,
            path,
            pen,
            getattr(line_obj, "head", None),
            getattr(line_obj, "tail", None),
        )

    @staticmethod
    def _local_poly(sh: Shape) -> list[list[float]] | None:
        if not getattr(sh, "poly", None):
            return None
        return [[float(pt[0]) - sh.x, float(pt[1]) - sh.y] for pt in sh.poly]

    def toggle_media_preview(self) -> bool:
        """Play / pause the embedded audio or video (real playback when available)."""
        from atboffice.modules.presentation.views.media_playback import MediaPlayback

        self._is_preview_playing = not self._is_preview_playing
        if self._media_playback is None and self.model.media_item is not None:
            pres = getattr(self.scene(), "presentation", None) if self.scene() else None
            # Parented to the item: the player (and its callbacks) die with it
            self._media_playback = MediaPlayback(
                self.model.media_item, self.update, self, presentation=pres
            )
        playback = self._media_playback
        if playback is not None:
            if self._is_preview_playing:
                playback.play()
            else:
                playback.pause()
        self.update()
        return self._is_preview_playing

    def _shows_media_bar(self) -> bool:
        """The play bar, unless Slide Show > Show Media Controls is off and this is a show."""
        scene = self.scene()
        show = getattr(getattr(scene, "presentation", None), "show", None)
        return not getattr(scene, "export_mode", False) or bool(
            getattr(show, "show_media_controls", True)
        )

    def _paint_media_or_image(self, painter: QPainter, w: float, h: float) -> None:
        """Paint image poster frame or multimedia playback preview overlay."""
        m_item = self.model.media_item

        # 1. Background / Live video frame / Poster frame
        drawn_image = False
        live_frame = (
            getattr(self._media_playback, "current_frame", None)
            if self._is_preview_playing and self._media_playback is not None
            else None
        )
        if live_frame is not None and not live_frame.isNull():
            painter.drawImage(QRectF(0.0, 0.0, w, h), live_frame)
            drawn_image = True

        poster_bytes = (
            None
            if drawn_image
            else picture_bytes(self.model, getattr(self.scene(), "presentation", None))
        )

        if poster_bytes:
            m_id = str(getattr(m_item, "id", "") or self.model.media or self.model.id)
            media_key = (m_id, len(poster_bytes), hash(poster_bytes))
            if self._cached_media_key != media_key:
                self._cached_pixmap = None
                self._media_decode_failed = False
                qimg = decode_picture_bytes(poster_bytes)
                if qimg is not None:
                    self._cached_pixmap = QPixmap.fromImage(qimg)
                else:
                    self._media_decode_failed = True
                self._cached_media_key = media_key

            if self._cached_pixmap is not None and not self._cached_pixmap.isNull():
                paint_picture(painter, self._cached_pixmap, self.model, w, h)
                drawn_image = True

        if not drawn_image:
            # Fallback procedural background
            if m_item and m_item.is_audio:
                bg_rect = QRectF(0.0, 0.0, w, h)
                painter.setPen(QPen(QColor(180, 195, 210), 1.0))
                painter.setBrush(QBrush(QColor(240, 244, 248)))
                painter.drawRoundedRect(bg_rect, 4.0, 4.0)
                self._draw_speaker_icon(painter, w, h)
            elif m_item and m_item.is_video:
                bg_rect = QRectF(0.0, 0.0, w, h)
                painter.setPen(QPen(QColor(50, 50, 55), 1.0))
                painter.setBrush(QBrush(QColor(25, 27, 32)))
                painter.drawRoundedRect(bg_rect, 4.0, 4.0)
            else:
                paint_missing_picture(painter, w, h)

        # 2. Multimedia Playback Controls Overlay
        if m_item and (getattr(m_item, "is_video", False) or getattr(m_item, "is_audio", False)):
            self._paint_playback_controls(painter, w, h)

    def _draw_speaker_icon(self, painter: QPainter, w: float, h: float) -> None:
        """Draw classic audio speaker symbol with sound waves."""
        cx = w / 2.0
        cy = h / 2.0 - (10.0 if h >= 60.0 else 0.0)
        s = min(28.0, min(w, h) * 0.35)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(70, 90, 120), 1.5))
        painter.setBrush(QBrush(QColor(100, 130, 170)))

        # Speaker body: rectangle + flared polygon
        path = QPainterPath()
        path.moveTo(cx - s * 0.5, cy - s * 0.3)
        path.lineTo(cx - s * 0.2, cy - s * 0.3)
        path.lineTo(cx + s * 0.2, cy - s * 0.7)
        path.lineTo(cx + s * 0.2, cy + s * 0.7)
        path.lineTo(cx - s * 0.2, cy + s * 0.3)
        path.lineTo(cx - s * 0.5, cy + s * 0.3)
        path.closeSubpath()
        painter.drawPath(path)

        # Sound arcs
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(cx + s * 0.1, cy - s * 0.4, s * 0.5, s * 0.8), -60 * 16, 120 * 16)
        painter.drawArc(QRectF(cx + s * 0.25, cy - s * 0.65, s * 0.7, s * 1.3), -60 * 16, 120 * 16)

        # Filename label
        if h >= 80.0 and self.model.name:
            font = QFont("Helvetica", 8)
            painter.setFont(font)
            painter.setPen(QPen(QColor(60, 75, 95)))
            lbl_rect = QRectF(4.0, cy + s * 0.8, w - 8.0, 18.0)
            painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, self.model.name)

        painter.restore()

    def _paint_playback_controls(self, painter: QPainter, w: float, h: float) -> None:
        """Draw interactive center play badge and bottom playback control bar."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Central Play Badge
        badge_d = min(50.0, min(w, h) * 0.38)
        if badge_d >= 16.0:
            cx = w / 2.0
            cy = h / 2.0 - (8.0 if h >= 70.0 else 0.0)
            badge_r = QRectF(cx - badge_d / 2.0, cy - badge_d / 2.0, badge_d, badge_d)

            # Circular semi-transparent background
            painter.setPen(QPen(QColor(255, 255, 255, 180), 1.5))
            badge_bg = QColor(20, 24, 30, 200 if not self._is_preview_playing else 230)
            painter.setBrush(QBrush(badge_bg))
            painter.drawEllipse(badge_r)

            # Draw Play triangle or Pause bars
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(255, 255, 255, 230)))
            if not self._is_preview_playing:
                tri_path = QPainterPath()
                tw = badge_d * 0.35
                th = badge_d * 0.4
                tri_path.moveTo(cx - tw * 0.4, cy - th * 0.5)
                tri_path.lineTo(cx + tw * 0.6, cy)
                tri_path.lineTo(cx - tw * 0.4, cy + th * 0.5)
                tri_path.closeSubpath()
                painter.drawPath(tri_path)
            else:
                pw = badge_d * 0.12
                ph = badge_d * 0.36
                painter.drawRect(QRectF(cx - pw * 1.5, cy - ph / 2.0, pw, ph))
                painter.drawRect(QRectF(cx + pw * 0.5, cy - ph / 2.0, pw, ph))

        # 2. Bottom Playback Control Bar (only when height allows)
        bar_h = 24.0
        if h >= 60.0 and w >= 100.0 and self._shows_media_bar():
            bar_rect = QRectF(0.0, h - bar_h, w, bar_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(15, 18, 22, 215)))
            painter.drawRect(bar_rect)

            # Play/Pause micro glyph on left
            painter.setBrush(QBrush(QColor(220, 225, 230)))
            btn_x = 10.0
            btn_y = h - bar_h / 2.0
            if not self._is_preview_playing:
                p_tri = QPainterPath()
                p_tri.moveTo(btn_x, btn_y - 4.5)
                p_tri.lineTo(btn_x + 7.0, btn_y)
                p_tri.lineTo(btn_x, btn_y + 4.5)
                p_tri.closeSubpath()
                painter.drawPath(p_tri)
            else:
                painter.drawRect(QRectF(btn_x, btn_y - 4.0, 2.5, 8.0))
                painter.drawRect(QRectF(btn_x + 4.0, btn_y - 4.0, 2.5, 8.0))

            # Timeline track
            track_left = btn_x + 16.0
            track_right = w - 60.0
            track_y = btn_y
            if track_right > track_left:
                painter.setPen(
                    QPen(
                        QColor(80, 85, 95),
                        2.5,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                    )
                )
                painter.drawLine(QPointF(track_left, track_y), QPointF(track_right, track_y))
                # Active progress: the real playback position (nothing when unknown)
                playback = getattr(self, "_media_playback", None)
                frac = playback.fraction() if playback is not None else 0.0
                prog_w = (track_right - track_left) * frac
                if prog_w > 0:
                    painter.setPen(
                        QPen(
                            QColor(0, 120, 215),
                            2.5,
                            Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap,
                        )
                    )
                    painter.drawLine(
                        QPointF(track_left, track_y),
                        QPointF(track_left + prog_w, track_y),
                    )
                    painter.setBrush(QBrush(QColor(255, 255, 255)))
                    painter.setPen(QPen(QColor(0, 120, 215), 1.0))
                    painter.drawEllipse(QPointF(track_left + prog_w, track_y), 3.5, 3.5)

            # Time code label
            painter.setFont(QFont("Monospace", 7))
            painter.setPen(QPen(QColor(180, 185, 195)))
            from atboffice.modules.presentation.views.media_playback import fmt_ms

            playback = getattr(self, "_media_playback", None)
            time_text = fmt_ms(playback.position()) if playback is not None else "00:00"
            painter.drawText(
                QRectF(w - 55.0, h - bar_h, 50.0, bar_h),
                Qt.AlignmentFlag.AlignCenter,
                time_text,
            )

        painter.restore()

    def _grid_color(self) -> QColor:
        """The text colour, or white or black where the slide's background hides it."""
        grid = self._resolve_color("tx1")
        slide = getattr(self.scene(), "slide", None)
        bg = getattr(slide, "bg", None) or getattr(self._design(), "bg", None)
        if bg is None:
            return grid
        if bg.type == "solid":
            token = bg.color
        elif bg.type == "grad" and bg.stops:
            token = bg.stops[len(bg.stops) // 2].get("c")
        else:
            return grid
        back = self._resolve_color(token)
        if contrast_ratio(grid.name(), back.name()) >= MIN_GRID_CONTRAST:
            return grid
        best = max(("#FFFFFF", "#000000"), key=lambda c: contrast_ratio(c, back.name()))
        return QColor(best)

    def _paint_table(
        self,
        painter: QPainter,
        w: float,
        h: float,
        tbl_data: dict[str, Any] | None = None,
    ) -> None:
        """Render table grid cells, borders, fills, and multiline text runs with font colors."""
        if tbl_data is None:
            tbl_data = self.model.tbl or {}
        cols = tbl_data.get("cols", [])
        rows = tbl_data.get("rows", [])
        if not rows:
            return

        if not cols:
            num_c = max(len(r.get("cells", [])) for r in rows) if rows else 1
            cols = [w / max(1, num_c)] * max(1, num_c)

        tot_cols_w = sum(cols)
        sx = (w / tot_cols_w) if tot_cols_w > 0.001 else 1.0

        from atboffice.modules.presentation.tools import table_ops
        from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

        col_ws = [
            (cols[c] if c < len(cols) else (w / max(1, len(cols)))) * sx
            for c in range(max(len(cols), max(len(r.get("cells", [])) for r in rows)))
        ]
        col_x = [0.0]
        for cw in col_ws:
            col_x.append(col_x[-1] + cw)
        row_hs = [float(r.get("h", 30.0)) for r in rows]
        row_y = [0.0]
        for rh in row_hs:
            row_y.append(row_y[-1] + rh)
        styled = bool(tbl_data.get("style_id"))

        # Continuation cells of a merge are covered by their origin cell
        placed: list[tuple[dict[str, Any], QRectF]] = []
        for r_idx, row in enumerate(rows):
            for c_idx, cell in enumerate(row.get("cells", [])):
                if cell.get("hm") or cell.get("vm") or c_idx >= len(col_ws):
                    continue
                c_end = min(len(col_ws), c_idx + max(1, int(cell.get("gs") or 1)))
                r_end = min(len(rows), r_idx + max(1, int(cell.get("rs") or 1)))
                rect = QRectF(
                    col_x[c_idx],
                    row_y[r_idx],
                    col_x[c_end] - col_x[c_idx],
                    row_y[r_end] - row_y[r_idx],
                )
                placed.append((cell, rect))

        shadow = Shadow.from_dict(tbl_data.get("shadow"))
        if shadow is not None:
            silhouette = table_silhouette(placed, styled)
            color = self._effect_color(shadow.color)
            color.setAlphaF(max(0.0, min(1.0, float(shadow.alpha))))
            turn = math.radians(shadow.angle)
            paint_blurred_path_effect(
                painter,
                silhouette,
                color,
                shadow.blur,
                offset_x=math.cos(turn) * shadow.dist,
                offset_y=math.sin(turn) * shadow.dist,
            )

        # Pass 1: fills, so that no fill covers a neighbour's border
        for cell, cell_rect in placed:
            c_fill = cell.get("fill")
            if c_fill and isinstance(c_fill, dict) and c_fill.get("t") == "solid":
                fill_c = self._resolve_color(c_fill.get("c"))
                alpha = c_fill.get("a", 1.0)
                if isinstance(alpha, (int, float)) and 0.0 <= alpha < 1.0:
                    fill_c.setAlphaF(float(alpha))
                painter.fillRect(cell_rect, fill_c)
            elif c_fill and hasattr(c_fill, "color") and c_fill.color:
                painter.fillRect(cell_rect, self._resolve_color(c_fill.color))

        # View Gridlines: where a cell has no border, in the edit view only
        if getattr(self.scene(), "show_table_gridlines", False):
            pen = QPen(TABLE_GRIDLINE_COLOR, 1.0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for _cell, cell_rect in placed:
                painter.drawRect(cell_rect)

        # Pass 2: borders and text
        for cell, cell_rect in placed:
            # Borders: per side from tcPr / table style; legacy grid for plain tables
            bd = cell.get("bd") or {}
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if bd:
                for side, p1, p2 in (
                    ("l", cell_rect.topLeft(), cell_rect.bottomLeft()),
                    ("r", cell_rect.topRight(), cell_rect.bottomRight()),
                    ("t", cell_rect.topLeft(), cell_rect.topRight()),
                    ("b", cell_rect.bottomLeft(), cell_rect.bottomRight()),
                ):
                    line = bd.get(side)
                    if not isinstance(line, dict):
                        continue
                    lw = float(line.get("w") or 0.0)
                    if lw <= 0 or not line.get("c"):
                        continue
                    color = self._resolve_color(line.get("c"))
                    dash = str(line.get("dash") or "solid")
                    cmpd = str(line.get("cmpd") or ("dbl" if dash == "double" else "sng"))
                    if cmpd == "dbl":
                        sub_w = max(0.5, lw * 0.38)
                        off = max(1.0, lw * 0.45)
                        dx = p2.x() - p1.x()
                        dy = p2.y() - p1.y()
                        length = max(1e-6, math.hypot(dx, dy))
                        nx, ny = -dy / length * off, dx / length * off
                        painter.setPen(QPen(color, sub_w))
                        painter.drawLine(
                            QPointF(p1.x() + nx, p1.y() + ny), QPointF(p2.x() + nx, p2.y() + ny)
                        )
                        painter.drawLine(
                            QPointF(p1.x() - nx, p1.y() - ny), QPointF(p2.x() - nx, p2.y() - ny)
                        )
                    else:
                        pen = QPen(color, lw)
                        pat = DASH_PATTERNS.get(dash)
                        if pat is None and _draw_crisp_rule(painter, color, lw, p1, p2):
                            continue
                        if pat is not None:
                            pen.setDashPattern(pat)
                        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                        painter.setPen(pen)
                        painter.drawLine(p1, p2)
            elif not styled:
                # A table with no style and no borders shows a thin grid in the text
                # colour (black on the default theme), or one the background shows.
                grid = self._grid_color()
                for p1, p2 in (
                    (cell_rect.topLeft(), cell_rect.bottomLeft()),
                    (cell_rect.topRight(), cell_rect.bottomRight()),
                    (cell_rect.topLeft(), cell_rect.topRight()),
                    (cell_rect.bottomLeft(), cell_rect.bottomRight()),
                ):
                    if not _draw_crisp_rule(painter, grid, 1.0, p1, p2):
                        painter.setPen(QPen(grid, 1.0))
                        painter.drawLine(p1, p2)

            # Text (the in-place cell editor draws the cell being edited)
            if cell is self._editing_cell:
                continue
            left, top, right, bottom = table_ops.cell_insets(cell)
            pad_rect = cell_rect.adjusted(left, top, -right, -bottom)
            cell_tx = cell.get("tx")
            if isinstance(cell_tx, dict):
                try:
                    cell_tx = TextBody.from_dict(cell_tx)
                except Exception:
                    cell_tx = None
            if cell_tx and hasattr(cell_tx, "is_empty") and not cell_tx.is_empty():
                ShapeTextEditorItem.render_static_text(
                    painter, cell_tx, pad_rect, self._resolve_color
                )
            elif cell.get("text"):
                painter.setPen(QColor("#000000"))
                font = QFont("Arial", 11)
                painter.setFont(font)
                painter.drawText(
                    pad_rect,
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    str(cell["text"]),
                )

    def _paint_diagram(self, painter: QPainter, w: float, h: float) -> None:
        """Render SmartArt diagram layout and text."""
        rect = QRectF(0.0, 0.0, w, h)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Background container
        fill_col = self._resolve_color(
            self.model.fill.color
            if self.model.fill and self.model.fill.type != "none"
            else "accent1"
        )
        fill_col.setAlphaF(0.15)
        painter.setBrush(QBrush(fill_col))
        painter.setPen(QPen(self._resolve_color("accent1"), 1.5))
        painter.drawRoundedRect(rect, 8.0, 8.0)

        items = []
        if self.model.sa and isinstance(self.model.sa, dict):
            items = self.model.sa.get("items", [])

        if items:
            n = len(items)
            gap = min(16.0, w / (n * 8))
            bw = (w - 20.0 - gap * (n - 1)) / max(1, n)
            bh = min(h * 0.7, bw * 0.6)
            by = (h - bh) / 2.0
            for i, it in enumerate(items):
                bx = 10.0 + i * (bw + gap)
                box_rect = QRectF(bx, by, bw, bh)
                box_c = self._resolve_color("accent1")
                painter.setBrush(QBrush(box_c))
                painter.setPen(QPen(self._resolve_color("dk1"), 1.0))
                painter.drawRoundedRect(box_rect, 4.0, 4.0)

                it_txt = str(it.get("text", ""))
                if it_txt:
                    painter.setPen(QColor("#FFFFFF"))
                    font = QFont("Arial", max(9, int(bh * 0.22)))
                    font.setBold(True)
                    painter.setFont(font)
                    painter.drawText(
                        box_rect.adjusted(4.0, 4.0, -4.0, -4.0),
                        Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                        it_txt,
                    )
        elif self.model.text and not self.model.text.is_empty():
            self._paint_text(painter, w, h)

        painter.restore()

    def _paint_group(
        self, painter: QPainter, w: float, h: float, depth: int = 0, max_depth: int = 16
    ) -> None:
        """Recursively render child shapes, images, and nested groups inside a group shape."""
        self._paint_group_kids(
            painter, self.model.kids, self.model.x, self.model.y, depth=depth, max_depth=max_depth
        )

    def _paint_group_kids(
        self,
        painter: QPainter,
        kids: list[Shape],
        origin_x: float,
        origin_y: float,
        depth: int = 0,
        max_depth: int = 16,
    ) -> None:
        """Paint group child shapes relative to ``(origin_x, origin_y)``."""
        if depth >= max_depth:
            return
        scene = self.scene()
        pres = getattr(scene, "presentation", None) if scene else None
        slide = getattr(scene, "slide", None) if scene else None
        slide_idx = 0
        if pres and slide and hasattr(pres, "slides") and slide in pres.slides:
            try:
                slide_idx = pres.slides.index(slide)
            except ValueError:
                slide_idx = 0

        pix_cache = getattr(self, "_group_pix_cache", None)
        if pix_cache is None:
            pix_cache = {}
            self._group_pix_cache = pix_cache
        # Like prompts, the icons are for the edit canvas only, and plain shapes have none.
        marks_slots = bool(self.model.sa) and getattr(scene, "show_placeholder_prompts", False)

        painter.save()
        for kid in kids:
            if kid.hidden:
                continue
            local_x = kid.x - origin_x
            local_y = kid.y - origin_y
            kw = max(1.0, kid.w)
            kh = max(1.0, kid.h)
            painter.save()
            painter.translate(local_x, local_y)
            rot = float(getattr(kid, "rot", 0.0) or 0.0)
            if abs(rot) > 1e-4:
                painter.translate(kw / 2.0, kh / 2.0)
                painter.rotate(rot)
                painter.translate(-kw / 2.0, -kh / 2.0)

            if kid.type == "group" and kid.kids:
                self._paint_group_kids(
                    painter, kid.kids, kid.x, kid.y, depth=depth + 1, max_depth=max_depth
                )
            elif kid.is_chart:
                from atboffice.modules.presentation.chart.model import ChartData
                from atboffice.modules.presentation.chart.painter import ChartPainter

                c_data = (
                    kid.chart
                    if isinstance(kid.chart, ChartData)
                    else ChartData.from_dict(kid.chart)
                )
                ChartPainter.paint_chart_in_points(painter, c_data, QRectF(0.0, 0.0, kw, kh))
            elif kid.type == "table" or bool(kid.tbl):
                self._paint_table(painter, kw, kh, tbl_data=kid.tbl)
            elif kid.type == "image" or kid.media_item:
                raw = picture_bytes(kid, pres)
                if raw:
                    ckey = (kid.id, len(raw), hash(raw))
                    pix = pix_cache.get(ckey)
                    if pix is None:
                        qimg = decode_picture_bytes(raw)
                        if qimg is not None:
                            pix = QPixmap.fromImage(qimg)
                            pix_cache[ckey] = pix
                    if pix is not None and not pix.isNull():
                        paint_picture(painter, pix, kid, kw, kh)
                pic_line = getattr(kid, "line", None)
                if pic_line is not None and pic_line.type != "none" and pic_line.width > 0:
                    pic_pen = self._build_line_pen(pic_line, (kw, kh))
                    painter.setPen(QPen(pic_pen.brush(), pic_line.width))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    inset = pic_line.width / 2.0
                    painter.drawRect(QRectF(inset, inset, kw - 2 * inset, kh - 2 * inset))
            else:
                kid_s3d = getattr(kid, "scene3d", None)
                flip_xf = flip_transform(kw, kh, kid.flip_h, kid.flip_v)
                kid_xf = flip_xf * scene3d_transform(kw, kh, kid_s3d) if kid_s3d else flip_xf
                kid_poly = self._local_poly(kid)
                kid_open = kid.is_connector or kid.geom in OPEN_GEOMETRIES
                kid_has_body = (
                    getattr(getattr(kid, "fill", None), "type", "none") != "none"
                    or getattr(getattr(kid, "line", None), "type", "none") != "none"
                )
                kid_shadow = theme_shadow(self._design(), kid)
                if kid_has_body and kid_shadow:
                    sh_path = kid_xf.map(
                        create_shape_path(kid.geom, kw, kh, kid.adj, kid.custom_path, poly=kid_poly)
                    )
                    sh_dist = kid_shadow.dist
                    sh_ang = math.radians(kid_shadow.angle)
                    sh_col = self._effect_color(kid_shadow.color)
                    sh_col.setAlphaF(max(0.0, min(1.0, float(kid_shadow.alpha))))
                    eff_lw = max(
                        1.0, float(getattr(getattr(kid, "line", None), "width", 1.0) or 1.0)
                    )
                    paint_blurred_path_effect(
                        painter,
                        sh_path,
                        sh_col,
                        float(getattr(kid_shadow, "blur", 0.0) or 0.0),
                        offset_x=math.cos(sh_ang) * sh_dist,
                        offset_y=math.sin(sh_ang) * sh_dist,
                        is_open=kid_open,
                        pen_width_px=eff_lw,
                    )

                path = kid_xf.map(
                    create_shape_path(kid.geom, kw, kh, kid.adj, kid.custom_path, poly=kid_poly)
                )
                kid_fill = getattr(kid, "fill", None)
                if kid_s3d and not kid_open:
                    self._paint_3d_extrusion(
                        painter, path, kid_s3d, kid_fill, kid.line, turned=kid.rot
                    )
                line_obj = getattr(kid, "line", None)
                if kid_s3d and not kid_open:
                    kid_fill = self._lit(kid_fill, lit_front_color, kid_s3d)
                    line_obj = self._lit(line_obj, lit_outline_color, kid_s3d)
                line_pen = self._build_line_pen(line_obj, (kw, kh))
                self._paint_soft_body(painter, path, kw, kh, kid_fill, line_pen, kid)
                if (
                    line_obj is not None
                    and line_obj.type != "none"
                    and (line_obj.head or line_obj.tail)
                ):
                    self._paint_line_ends(painter, path, line_obj, line_pen, kid)

                kid_reflection = reflection_of(kid.effects) if kid_has_body else None
                if kid_reflection is not None:

                    def mirrored_kid(
                        canvas: QPainter,
                        kid: Shape = kid,
                        path: QPainterPath = path,
                        kid_fill: Any = kid_fill,
                        line_pen: QPen = line_pen,
                        size: tuple[float, float] = (kw, kh),
                    ) -> None:
                        self._paint_soft_body(canvas, path, *size, kid_fill, line_pen, kid)

                    center = QPointF(kw / 2.0, kh / 2.0)
                    self._paint_reflection(
                        painter, path, line_pen, kid_reflection, mirrored_kid, center, kid
                    )

                if kid.text and not kid.text.is_empty():
                    from atboffice.modules.presentation.views.text_editor import (
                        ShapeTextEditorItem,
                    )

                    text_rect = self._place_text(painter, kid, kid.text, kw, kh)
                    ShapeTextEditorItem.render_static_text(
                        painter,
                        kid.text,
                        text_rect,
                        self._resolve_color,
                        slide_index=slide_idx,
                        presentation=pres,
                        autofit_cache_host=kid,
                        turn=kid.text.turn_in_shape(kid.flip_v),
                    )
                elif kid.picture_slot and marks_slots:
                    self._paint_picture_slot(painter, kw, kh)

            painter.restore()
        painter.restore()

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        """Activate in-place rich text editing or datasheet dialog on left double-click."""
        # What opens now gets the mouse. The release of the button may go there as well, and
        # this shape would then keep the clicks meant for others (#1371).
        scene = self.scene()
        if scene is not None and scene.mouseGrabberItem() is self:
            self.ungrabMouse()
        if self.is_read_only() and (self.model.is_chart or self.model.tbl):
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if self.model.is_chart:
                event.accept()
                from PySide6.QtWidgets import QDialog

                from atboffice.modules.presentation.chart.model import ChartData

                try:
                    from atboffice.modules.presentation.dialogs.datasheet_dialog import (
                        DatasheetDialog,
                    )
                except ImportError as exc:
                    log_unavailable(exc)
                    return

                c_data = (
                    self.model.chart
                    if isinstance(self.model.chart, ChartData)
                    else ChartData.from_dict(self.model.chart)
                )
                parent_view = (
                    self.scene().views()[0] if self.scene() and self.scene().views() else None
                )
                dlg = DatasheetDialog(chart=c_data, parent=parent_view)
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    self.model.chart = dlg.get_chart_data().to_dict()
                    self.update()
                    self.geometryChanged.emit()
                return

            event.accept()
            if self.model.tbl:
                hit = self._select_table_cell_at(event.pos())
                if hit is not None:
                    self.start_cell_editing(*hit)
                return
            if not is_text_editable_shape(self.model):
                return
            self.start_text_editing()
        else:
            super().mouseDoubleClickEvent(event)

    @edits()
    def start_cell_editing(self, row: int, col: int) -> Any:
        """Edit the text of one table cell in place."""
        from atboffice.modules.presentation.tools import table_ops
        from atboffice.modules.presentation.views.table_cell_editor import TableCellEditorItem

        if self.is_editing_text and self._text_editor is not None:
            self._text_editor.commit_and_finish()
        tbl = self.model.tbl or {}
        n_rows, n_cols = table_ops.dims(tbl)
        if not (0 <= row < n_rows and 0 <= col < n_cols):
            return None
        self.is_editing_text = True
        self._update_handles_visibility(False)
        editor = TableCellEditorItem(self, row, col)
        self._editing_cell = editor.cell
        self._text_editor = editor
        self.table_sel = table_ops.span_of(tbl, editor.row, editor.col)
        sc = self.scene()
        if sc is not None and sc.views():
            sc.views()[0].setFocus()
        editor.setFocus()
        self.update()
        return editor

    @edits(False)
    def promote_if_inherited(self) -> bool:
        """Promote an unoverridden layout/master placeholder into slide.shapes."""
        if not getattr(self, "_is_inherited_placeholder", False):
            return False
        sc = self.scene()
        slide = getattr(sc, "slide", None) if sc is not None else None
        if sc is None or slide is None:
            return False
        if self.model not in slide.shapes:
            if not self.model.id:
                import uuid

                self.model.id = f"sh_{uuid.uuid4().hex[:8]}"
            slide.shapes.append(self.model)
        if hasattr(sc, "_items_by_id"):
            sc._items_by_id[self.model.id] = self
        setattr(self, "_is_inherited_placeholder", False)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setZValue(float(max(0, len(slide.shapes) - 1)))
        return True

    def start_text_editing(self) -> Any:
        """Activate in-place rich text editor."""
        from atboffice.modules.presentation.models.text import TextBody
        from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

        if not is_text_editable_shape(self.model):
            return None
        if self.is_read_only() and (self.model.text is None or self.model.text.is_empty()):
            return None  # nothing to select

        if self.is_editing_text and self._text_editor:
            return self._text_editor

        if not self.model.text:
            self.model.text = TextBody.create_empty()

        self.is_editing_text = True
        self._update_handles_visibility(False)

        self._text_editor = ShapeTextEditorItem(self)
        sc = self.scene()
        if sc is not None and sc.views():
            sc.views()[0].setFocus()
        self._text_editor.setFocus()
        self.update()
        return self._text_editor

    def finish_text_editing(self) -> None:
        """Finish in-place rich text editing and cleanup editor item."""
        if not self.is_editing_text:
            return

        import shiboken6

        self.is_editing_text = False
        self._cached_autofit = None
        self._editing_cell = None
        ed = self._text_editor
        self._text_editor = None
        if ed is not None and shiboken6.isValid(ed):
            sc = ed.scene()
            if sc and not getattr(sc, "_is_loading_slide", False):
                sc.removeItem(ed)
            ed.setParentItem(None)

        if not shiboken6.isValid(self):
            return
        sc_self = self.scene()
        if sc_self and getattr(sc_self, "_is_loading_slide", False):
            return
        self._update_handles_visibility(self.isSelected())
        self.update()
        self.geometryChanged.emit()

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedChange:
            self.prepareGeometryChange()
            self._update_handles_visibility(bool(value))
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            if not self.isSelected() and getattr(self, "crop_mode", False):
                self.set_crop_mode(False)
            self._update_handles_visibility(self.isSelected())
        elif change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            new_pos: QPointF = value
            if not getattr(self, "_syncing_geometry", False):
                dx = new_pos.x() - self.model.x
                dy = new_pos.y() - self.model.y
                self.model.x = round(new_pos.x(), 2)
                self.model.y = round(new_pos.y(), 2)
                if (abs(dx) > 1e-6 or abs(dy) > 1e-6) and self.model.kids:
                    for kid in self.model.kids:
                        kid.translate(dx, dy)
        elif change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self._sync_handle_layer()
            # Connection sites are mapped through the item's position, so attached
            # connectors are rerouted once the item has actually moved.
            sc = self.scene()
            if sc and hasattr(sc, "update_connected_connectors"):
                sc.update_connected_connectors(self.model.id)
            self.geometryChanged.emit()
        elif change in (
            QGraphicsItem.GraphicsItemChange.ItemRotationHasChanged,
            QGraphicsItem.GraphicsItemChange.ItemTransformOriginPointHasChanged,
        ):
            self._sync_handle_layer()
        elif change in (
            QGraphicsItem.GraphicsItemChange.ItemSceneHasChanged,
            QGraphicsItem.GraphicsItemChange.ItemVisibleHasChanged,
        ):
            self._update_handles_visibility(self.isSelected() and self.isVisible())
        return super().itemChange(change, value)

    def get_connection_sites_scene(self) -> list[tuple[float, float]]:
        """Return scene coordinates of standard connection sites for this shape."""
        local_sites = get_shape_connection_sites(
            self.model.geom, self.model.w, self.model.h, self.model.adj
        )
        scene_sites = []
        for lx, ly in local_sites:
            sp = self.mapToScene(QPointF(lx, ly))
            scene_sites.append((sp.x(), sp.y()))
        return scene_sites

    def update_connector_endpoints(
        self,
        start_pt: tuple[float, float] | QPointF,
        end_pt: tuple[float, float] | QPointF,
        site1_idx: int | None = None,
        site2_idx: int | None = None,
    ) -> None:
        """Update connector position, bounds, and route from scene endpoints."""
        sx = start_pt.x() if isinstance(start_pt, QPointF) else start_pt[0]
        sy = start_pt.y() if isinstance(start_pt, QPointF) else start_pt[1]
        ex = end_pt.x() if isinstance(end_pt, QPointF) else end_pt[0]
        ey = end_pt.y() if isinstance(end_pt, QPointF) else end_pt[1]

        min_x = min(sx, ex)
        min_y = min(sy, ey)
        w = max(1.0, abs(ex - sx))
        h = max(1.0, abs(ey - sy))

        p1_local = (sx - min_x, sy - min_y)
        p2_local = (ex - min_x, ey - min_y)

        route = calculate_connector_route(
            p1_local,
            p2_local,
            geom=self.model.geom,
            site1_idx=site1_idx,
            site2_idx=site2_idx,
        )

        self.prepareGeometryChange()
        self.model.x = round(min_x, 2)
        self.model.y = round(min_y, 2)
        self.model.w = round(w, 2)
        self.model.h = round(h, 2)
        self.model.rot = 0.0
        # The route already runs from start to end, so a parsed flip would mirror it twice.
        self.model.flip_h = False
        self.model.flip_v = False
        self.setPos(min_x, min_y)
        self.setRotation(0.0)

        adj = dict(self.model.adj or {})
        adj["p1"] = [round(sx, 2), round(sy, 2)]
        adj["p2"] = [round(ex, 2), round(ey, 2)]
        adj["route"] = [[round(rx, 2), round(ry, 2)] for rx, ry in route]
        if site1_idx is not None:
            adj["site1"] = site1_idx
        if site2_idx is not None:
            adj["site2"] = site2_idx
        self.model.adj = adj

        self._position_handles()
        self.update()
        sc = self.scene()
        if sc and hasattr(sc, "update_connected_connectors"):
            sc.update_connected_connectors(self.model.id)
        self.geometryChanged.emit()

    def _do_drag_connector_endpoint(
        self,
        handle_type: str,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifiers,
    ) -> None:
        """Handle interactive dragging of connector endpoints with magnetic snapping."""
        is_start = handle_type == HandleType.START
        adj = self.model.adj or {}

        # 1. Determine anchor (other endpoint in scene coords)
        p1 = adj.get("p1")
        p2 = adj.get("p2")
        if is_start:
            if p2:
                anchor_pt = QPointF(float(p2[0]), float(p2[1]))
            else:
                anchor_pt = QPointF(self.model.x + self.model.w, self.model.y + self.model.h)
        else:
            if p1:
                anchor_pt = QPointF(float(p1[0]), float(p1[1]))
            else:
                anchor_pt = QPointF(self.model.x, self.model.y)

        # 2. Magnetic snap detection against other shapes in scene
        snap_threshold = 15.0
        best_dist = snap_threshold
        snapped_pos = scene_pos
        snap_target: dict[str, Any] | None = None
        target_item: ShapeGraphicsItem | None = None

        sc = self.scene()
        if sc:
            for item in sc.items():
                if (
                    isinstance(item, ShapeGraphicsItem)
                    and item is not self
                    and not item.model.is_connector
                ):
                    sites = item.get_connection_sites_scene()
                    for idx, (sx, sy) in enumerate(sites):
                        dist = math.hypot(scene_pos.x() - sx, scene_pos.y() - sy)
                        if dist < best_dist:
                            best_dist = dist
                            snapped_pos = QPointF(sx, sy)
                            snap_target = {"id": item.model.id, "idx": idx}
                            target_item = item

        # Clear previous hover highlights on all shapes and mark current target if any
        if sc:
            for item in sc.items():
                if isinstance(item, ShapeGraphicsItem):
                    setattr(item, "_highlight_site_idx", None)
                    setattr(item, "_show_connection_sites", False)

        if target_item and snap_target:
            setattr(target_item, "_highlight_site_idx", snap_target["idx"])
            setattr(target_item, "_show_connection_sites", True)
            target_item.update()

        # Save pending connection to commit on release
        if is_start:
            self._pending_cxn_start = snap_target
            start_scene = snapped_pos
            end_scene = anchor_pt
            s_idx = snap_target["idx"] if snap_target else adj.get("site1")
            e_idx = self.model.cxn_end.get("idx") if self.model.cxn_end else adj.get("site2")
        else:
            self._pending_cxn_end = snap_target
            start_scene = anchor_pt
            end_scene = snapped_pos
            s_idx = self.model.cxn_start.get("idx") if self.model.cxn_start else adj.get("site1")
            e_idx = snap_target["idx"] if snap_target else adj.get("site2")

        self.update_connector_endpoints(
            start_scene,
            end_scene,
            site1_idx=s_idx,
            site2_idx=e_idx,
        )

    # ------------------------------------------------------------------
    # Handle Drag Operations
    # ------------------------------------------------------------------
    @edits()
    def begin_handle_drag(self, handle: TransformHandleItem, scene_pos: QPointF) -> None:
        self._drag_start_scene_pos = QPointF(scene_pos)
        self._drag_initial_rect = QRectF(self.model.x, self.model.y, self.model.w, self.model.h)
        self._drag_initial_pos = QPointF(self.pos())
        self._drag_initial_rot = self.model.rot
        self._drag_initial_adj = dict(self.model.adj or {})
        self._drag_initial_kids = copy.deepcopy(self.model.kids) if self.model.kids else []
        self._drag_initial_crop = dict(self.model.crop or {})
        if self.model.type == "table" and self.model.tbl:
            self._drag_initial_tbl_cols = list(self.model.tbl.get("cols") or [])
            self._drag_initial_tbl_rows = [
                float(r.get("h", 30.0)) for r in self.model.tbl.get("rows") or []
            ]
        else:
            self._drag_initial_tbl_cols = []
            self._drag_initial_tbl_rows = []

    def update_handle_drag(
        self,
        handle: TransformHandleItem,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifiers,
    ) -> None:
        ht = handle.handle_type
        if ht in (HandleType.START, HandleType.END):
            self._do_drag_connector_endpoint(ht, scene_pos, modifiers)
        elif ht == HandleType.ROTATE:
            self._do_rotate(scene_pos, modifiers)
        elif ht == HandleType.ADJUST:
            self._do_adjust(handle.adjust_index, scene_pos)
        else:
            self._do_resize(ht, scene_pos, modifiers)

    def end_handle_drag(self, handle: TransformHandleItem) -> None:
        ht = handle.handle_type
        if ht == HandleType.START:
            self.model.cxn_start = getattr(self, "_pending_cxn_start", None)
        elif ht == HandleType.END:
            self.model.cxn_end = getattr(self, "_pending_cxn_end", None)

        sc = self.scene()
        if sc:
            for item in sc.items():
                if isinstance(item, ShapeGraphicsItem):
                    setattr(item, "_highlight_site_idx", None)
                    setattr(item, "_show_connection_sites", False)
                    item.update()

        self._position_handles()
        self.update()
        sc = self.scene()
        if sc and hasattr(sc, "update_connected_connectors"):
            sc.update_connected_connectors(self.model.id)
        self.geometryChanged.emit()

    def _do_rotate(self, scene_pos: QPointF, modifiers: Qt.KeyboardModifiers) -> None:
        # Calculate center point in scene coords
        center_local = QPointF(self.model.w / 2.0, self.model.h / 2.0)
        center_scene = self.mapToScene(center_local)

        dx = scene_pos.x() - center_scene.x()
        dy = scene_pos.y() - center_scene.y()
        # Angle in degrees relative to vertical (up = 0)
        angle = math.degrees(math.atan2(dy, dx)) + 90.0
        angle = (angle % 360.0 + 360.0) % 360.0

        # Shift snap to 15 degrees
        if bool(modifiers & Qt.KeyboardModifier.ShiftModifier):
            angle = round(angle / 15.0) * 15.0
            angle = (angle % 360.0 + 360.0) % 360.0

        self.model.rot = round(angle, 1)
        self.setRotation(self.model.rot)
        self.geometryChanged.emit()

    def _do_adjust(self, adjust_index: int, scene_pos: QPointF) -> None:
        local_pos = self.mapFromItem(self, self.mapFromScene(scene_pos))
        defs = get_adjustment_handles(self.model.geom)
        if adjust_index < len(defs):
            new_adj = defs[adjust_index].calculate_adj(
                local_pos.x(),
                local_pos.y(),
                self.model.w,
                self.model.h,
                self._drag_initial_adj,
            )
            self.model.adj = new_adj
            self._position_handles()
            self.prepareGeometryChange()
            self.update()
            self.geometryChanged.emit()

    def _do_resize(
        self,
        handle_type: str,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifiers,
    ) -> None:
        # Compute delta in the shape's initial (un-moved) local coordinate frame
        # so multi-step drags never compound self.pos() changes.
        sdx = scene_pos.x() - self._drag_start_scene_pos.x()
        sdy = scene_pos.y() - self._drag_start_scene_pos.y()
        rot_deg = getattr(self, "_drag_initial_rot", self.rotation())
        rad = math.radians(rot_deg)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        dx = sdx * cos_a + sdy * sin_a
        dy = -sdx * sin_a + sdy * cos_a

        init_r = self._drag_initial_rect
        init_w = init_r.width()
        init_h = init_r.height()
        left, top, right, bottom = 0.0, 0.0, init_w, init_h

        if "w" in handle_type:
            left += dx
        if "e" in handle_type:
            right += dx
        if "n" in handle_type:
            top += dy
        if "s" in handle_type:
            bottom += dy

        # Alt modifier: center resize
        is_center = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        if is_center:
            if "w" in handle_type:
                right -= dx
            elif "e" in handle_type:
                left -= dx
            if "n" in handle_type:
                bottom -= dy
            elif "s" in handle_type:
                top -= dy

        new_w = right - left
        new_h = bottom - top

        # Shift keeps the aspect ratio; pictures (and shapes with "Lock aspect ratio")
        # keep it on corner handles without Shift, as in PowerPoint.
        is_shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        is_corner = handle_type in (HandleType.NW, HandleType.NE, HandleType.SE, HandleType.SW)
        locked = (
            is_corner
            and bool(getattr(self.model, "keeps_aspect", False))
            and not getattr(self, "crop_mode", False)
        )
        if (is_shift or locked) and init_w > 0 and init_h > 0:
            scale_w = abs(new_w) / init_w
            scale_h = abs(new_h) / init_h
            scale = max(scale_w, scale_h)
            nw = init_w * scale
            nh = init_h * scale

            if is_center:
                cx, cy = init_w / 2.0, init_h / 2.0
                left = cx - nw / 2.0
                right = cx + nw / 2.0
                top = cy - nh / 2.0
                bottom = cy + nh / 2.0
            else:
                if "w" in handle_type:
                    left = right - nw
                else:
                    right = left + nw
                if "n" in handle_type:
                    top = bottom - nh
                else:
                    bottom = top + nh

            new_w = right - left
            new_h = bottom - top

        # Prevent inversion below min size while keeping the opposite edge pinned
        if new_w < 10.0:
            if "w" in handle_type and "e" not in handle_type and not is_center:
                left = right - 10.0
            elif is_center:
                cx = (left + right) / 2.0
                left = cx - 5.0
                right = cx + 5.0
            new_w = 10.0
        if new_h < 10.0:
            if "n" in handle_type and "s" not in handle_type and not is_center:
                top = bottom - 10.0
            elif is_center:
                cy = (top + bottom) / 2.0
                top = cy - 5.0
                bottom = cy + 5.0
            new_h = 10.0

        if getattr(self, "crop_mode", False) and (
            self.model.type == "image" or self.model.media_item
        ):
            c0 = getattr(self, "_drag_initial_crop", {}) or {}
            cl = float(c0.get("l", 0.0) or 0.0)
            ct = float(c0.get("t", 0.0) or 0.0)
            cr = float(c0.get("r", 0.0) or 0.0)
            cb = float(c0.get("b", 0.0) or 0.0)
            vis_w0 = max(0.05, 1.0 - cl - cr)
            vis_h0 = max(0.05, 1.0 - ct - cb)
            full_w = init_w / vis_w0
            full_h = init_h / vis_h0

            if "w" in handle_type:
                cl = max(0.0, min(0.9 - cr, cl + dx / full_w))
                left = (cl - float(c0.get("l", 0.0) or 0.0)) * full_w
            if "e" in handle_type:
                cr = max(0.0, min(0.9 - cl, cr - dx / full_w))
                right = init_w - (cr - float(c0.get("r", 0.0) or 0.0)) * full_w
            if "n" in handle_type:
                ct = max(0.0, min(0.9 - cb, ct + dy / full_h))
                top = (ct - float(c0.get("t", 0.0) or 0.0)) * full_h
            if "s" in handle_type:
                cb = max(0.0, min(0.9 - ct, cb - dy / full_h))
                bottom = init_h - (cb - float(c0.get("b", 0.0) or 0.0)) * full_h
            new_w = max(10.0, right - left)
            new_h = max(10.0, bottom - top)
            crop_vals = {
                "l": round(cl, 4),
                "t": round(ct, 4),
                "r": round(cr, 4),
                "b": round(cb, 4),
            }
            self.model.crop = crop_vals if any(abs(v) > 1e-4 for v in crop_vals.values()) else None
            init_pos = getattr(self, "_drag_initial_pos", QPointF(init_r.x(), init_r.y()))
            dcx = (left + new_w / 2.0) - (init_w / 2.0)
            dcy = (top + new_h / 2.0) - (init_h / 2.0)
            new_cx = init_pos.x() + init_w / 2.0 + (dcx * cos_a - dcy * sin_a)
            new_cy = init_pos.y() + init_h / 2.0 + (dcx * sin_a + dcy * cos_a)
            new_tl = QPointF(new_cx - new_w / 2.0, new_cy - new_h / 2.0)
            self.prepareGeometryChange()
            self.model.w = round(new_w, 2)
            self.model.h = round(new_h, 2)
            self.setTransformOriginPoint(self.model.w / 2.0, self.model.h / 2.0)
            self._syncing_geometry = True
            try:
                self.setPos(new_tl)
            finally:
                self._syncing_geometry = False
            self.model.x = round(new_tl.x(), 2)
            self.model.y = round(new_tl.y(), 2)
            self._position_handles()
            self.update()
            self.geometryChanged.emit()
            return

        init_pos = getattr(self, "_drag_initial_pos", QPointF(init_r.x(), init_r.y()))
        dcx = (left + new_w / 2.0) - (init_w / 2.0)
        dcy = (top + new_h / 2.0) - (init_h / 2.0)
        new_center_x = init_pos.x() + init_w / 2.0 + (dcx * cos_a - dcy * sin_a)
        new_center_y = init_pos.y() + init_h / 2.0 + (dcx * sin_a + dcy * cos_a)
        new_top_left_scene = QPointF(new_center_x - new_w / 2.0, new_center_y - new_h / 2.0)

        self.prepareGeometryChange()
        self.model.w = round(new_w, 2)
        self.model.h = round(new_h, 2)
        self.setTransformOriginPoint(self.model.w / 2.0, self.model.h / 2.0)
        self._syncing_geometry = True
        try:
            self.setPos(new_top_left_scene)
        finally:
            self._syncing_geometry = False
        self.model.x = round(new_top_left_scene.x(), 2)
        self.model.y = round(new_top_left_scene.y(), 2)

        is_from_drawing = isinstance(self.model.sa, dict) and bool(
            self.model.sa.get("from_drawing")
        )
        if (self.model.is_diagram or bool(self.model.sa)) and not is_from_drawing:
            from atboffice.modules.presentation.smartart.engine import relayout

            relayout(self.model, self._current_design())
        elif self.model.kids and getattr(self, "_drag_initial_kids", None):
            sx = self.model.w / max(init_w, 1e-6)
            sy = self.model.h / max(init_h, 1e-6)
            ox0, oy0 = init_r.x(), init_r.y()
            ox1, oy1 = self.model.x, self.model.y

            def _remap(src: Shape, dst: Shape) -> None:
                dst.x = round(ox1 + (src.x - ox0) * sx, 2)
                dst.y = round(oy1 + (src.y - oy0) * sy, 2)
                dst.w = round(max(1.0, src.w * sx), 2)
                dst.h = round(max(1.0, src.h * sy), 2)
                if src.poly:
                    dst.poly = [
                        [ox1 + (pt[0] - ox0) * sx, oy1 + (pt[1] - oy0) * sy] for pt in src.poly
                    ]
                for sk, dk in zip(src.kids, dst.kids):
                    _remap(sk, dk)

            for sk, dk in zip(self._drag_initial_kids, self.model.kids):
                _remap(sk, dk)
        elif self.model.type == "table" and self.model.tbl:
            cols = self._drag_initial_tbl_cols or list(self.model.tbl.get("cols") or [])
            rows = self.model.tbl.get("rows") or []
            row_hs = self._drag_initial_tbl_rows or [float(r.get("h", 30.0)) for r in rows]
            if cols:
                sx_t = new_w / max(init_w, 1e-6)
                self.model.tbl["cols"] = [max(12.0, round(c * sx_t, 2)) for c in cols]
            if rows and row_hs:
                sy_t = new_h / max(init_h, 1e-6)
                for r_obj, rh0 in zip(rows, row_hs):
                    r_obj["h"] = max(12.0, round(rh0 * sy_t, 2))

        self._position_handles()
        self.update()
        sc = self.scene()
        if sc and hasattr(sc, "update_connected_connectors"):
            sc.update_connected_connectors(self.model.id)
        self.geometryChanged.emit()

    def update_from_model(self) -> None:
        """Refresh graphics item state from underlying Shape model."""
        self.prepareGeometryChange()
        self._syncing_geometry = True
        try:
            self.setPos(self.model.x, self.model.y)
        finally:
            self._syncing_geometry = False
        self.setRotation(self.model.rot)
        self.setTransformOriginPoint(self.model.w / 2.0, self.model.h / 2.0)
        self._position_handles()
        self.update()


def _draw_crisp_rule(
    painter: QPainter, color: QColor, width: float, p1: QPointF, p2: QPointF
) -> bool:
    """Draw a solid horizontal or vertical cell border snapped to whole device pixels.

    PowerPoint draws a thin table rule (such as a style's 1 pt white grid) as a sharp
    line; antialiased at a fractional position it smears into two faint pixels. Returns
    False, drawing nothing, when the view is rotated or the line isn't axis-aligned.
    """
    tf = painter.deviceTransform()
    if abs(tf.m12()) > 1e-9 or abs(tf.m21()) > 1e-9:
        return False
    a = tf.map(p1)
    b = tf.map(p2)
    vertical = abs(a.x() - b.x()) < 0.01
    horizontal = abs(a.y() - b.y()) < 0.01
    if not (vertical or horizontal):
        return False
    scale = abs(tf.m11()) if horizontal else abs(tf.m22())
    px = max(1, int(round(width * scale)))
    painter.save()
    # What is left after a reset is the place of the widget in its window and the screen's
    # scale. ``a`` and ``b`` have both already, so take them out as well.
    painter.resetTransform()
    painter.setTransform(painter.deviceTransform().inverted()[0])
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    if horizontal:
        x1, x2 = sorted((a.x(), b.x()))
        top = int(math.floor(a.y() - px / 2.0 + 0.5))
        left = int(round(x1))
        painter.drawRect(QRectF(left, top, max(1, int(round(x2)) - left), px))
    else:
        y1, y2 = sorted((a.y(), b.y()))
        left = int(math.floor(a.x() - px / 2.0 + 0.5))
        top = int(round(y1))
        painter.drawRect(QRectF(left, top, px, max(1, int(round(y2)) - top)))
    painter.restore()
    return True
