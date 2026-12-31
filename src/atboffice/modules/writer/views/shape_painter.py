# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paint Quire DrawingML / VML shapes: geometry, fill, outline and text box content.

Canvas-agnostic: the caller passes the destination rectangle (device units), the
device units per point, and callbacks that paint one laid-out text line or table
at a point offset from a device-space origin. Shapes with no fill, no outline and
no text paint nothing.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QTransform,
)

from atboffice.drawing.dml_painter import (
    build_dml_pen,
    build_gradient_brush,
    dml_color,
    paint_blurred_path_effect,
    paint_dml_arrow_heads,
    paint_dml_fill,
    stroke_dml_path,
)
from atboffice.drawing.effect_painter import paint_glow, shadow_brush
from atboffice.drawing.picture_tile_painter import natural_size_pt, tile_brush
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.drawing.shape_style import EMU_PER_PT
from atboffice.modules.common.wordart_textpath import BAND_PRESETS, fitted_text_path, textpath_font
from atboffice.modules.presentation.views.geometry_helper import (
    create_shape_path,
    flip_transform,
)
from atboffice.modules.writer.layout.shape_text import (  # re-exported for the views (#704)
    TextBlock as TextBlock,
)
from atboffice.modules.writer.layout.shape_text import (
    fits_text as fits_text,
)
from atboffice.modules.writer.layout.shape_text import (
    fitted_height as fitted_height,
)
from atboffice.modules.writer.layout.shape_text import (
    invalidate_shape_text as invalidate_shape_text,
)
from atboffice.modules.writer.layout.shape_text import is_collapsed, is_vertical, text_clip
from atboffice.modules.writer.layout.shape_text import (
    layout_shape_text as layout_shape_text,
)
from atboffice.modules.writer.layout.shape_text import (
    shape_view as shape_view,
)
from atboffice.modules.writer.models.document import Paragraph, TextItem, plain_text
from atboffice.modules.writer.models.drawing import ChartItem, ShapeChild, ShapeItem
from atboffice.modules.writer.views.picture_effects import shadow_spec
from atboffice.modules.writer.views.shape_solid import ShapeSolid, shape_solid
from atboffice.modules.writer.views.text_warp import paint_warped_text

# (painter, origin in device units, line or table layout, x_pt, y_pt) -> None
LinePainter = Callable[[QPainter, QPointF, Any, float, float], None]
# (painter, item, device rect) -> None, for picture and chart members of groups
ImagePainter = Callable[[QPainter, ShapeItem | ChartItem, QRectF], None]


def _color(hex_color: str, alpha: float = 1.0) -> QColor:
    return dml_color(hex_color, alpha)


def fill_brush(fill: Any, rect: QRectF) -> QBrush:
    """Brush for a ``DmlFill`` inside ``rect``; ``NoBrush`` for no fill."""
    kind = getattr(fill, "kind", "none") if fill is not None else "none"
    if kind == "none":
        return QBrush(Qt.BrushStyle.NoBrush)
    if kind == "gradient" and getattr(fill, "stops", None):
        return build_gradient_brush(
            fill.stops,
            rect,
            angle=getattr(fill, "angle", 90.0),
            grad_type=getattr(fill, "grad_type", "lin") or "lin",
            fill_to_rect=getattr(fill, "fill_to_rect", None),
        )
    if kind == "pattern":
        from atboffice.modules.spreadsheet.dialogs.pattern_defs import create_pattern_brush

        fg = _color(getattr(fill, "color", "#000000"), getattr(fill, "alpha", 1.0))
        bg = _color(getattr(fill, "bg_color", "#FFFFFF"), getattr(fill, "bg_alpha", 1.0))
        return create_pattern_brush(getattr(fill, "pattern", "pct50") or "pct50", fg, bg)
    return QBrush(_color(getattr(fill, "color", "#000000"), getattr(fill, "alpha", 1.0)))


def outline_pen(line: Any, scale: float) -> QPen:
    """Pen for a ``DmlLine``; ``NoPen`` when the outline is hidden."""
    if line is None or not getattr(line, "visible", False):
        return QPen(Qt.PenStyle.NoPen)
    return build_dml_pen(
        _color(line.color, line.alpha),
        max(0.5, float(line.width)) * scale,
        dash=getattr(line, "dash", "solid"),
        custom_dash=getattr(line, "custom_dash", None),
        cap=getattr(line, "cap", "flat"),
        join=getattr(line, "join", "miter"),
        miter_limit=getattr(line, "miter_limit", None),
    )


def paint_shape(
    painter: QPainter,
    shape: ShapeItem,
    rect: QRectF,
    scale: float,
    paint_line: LinePainter | None = None,
    paint_table: LinePainter | None = None,
    paint_image: ImagePainter | None = None,
    doc: Any = None,
) -> None:
    """Paint ``shape`` into ``rect`` (device units, ``scale`` device units per point)."""
    if rect.width() <= 0 or rect.height() <= 0 or shape.is_invisible:
        return
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rot = float(shape.rotation or 0.0)
        if rot:
            c = rect.center()
            painter.translate(c)
            painter.rotate(rot)
            painter.translate(-c)

        if shape.children:
            sx = rect.width() / shape.width if shape.width > 0 else scale
            sy = rect.height() / shape.height if shape.height > 0 else scale
            if shape.fill is not None and shape.fill.kind != "none":
                painter.fillRect(rect, fill_brush(shape.fill, rect))
            if shape.raw_data and (shape.raw_data.get("glow") or shadow_spec(shape)):
                # Those of the group run round all that is in it (#1298).
                _paint_shadow(painter, shape, _group_outline(shape, rect, scale), scale)
            for ch in shape.children:
                if ch.item.hidden:
                    continue
                child_rect = _child_rect(shape, ch, rect, sx, sy)
                if isinstance(ch.item, ChartItem) or (ch.item.image_part and not ch.item.children):
                    if paint_image is not None:
                        paint_image(painter, ch.item, child_rect)
                    continue
                paint_shape(
                    painter, ch.item, child_rect, scale, paint_line, paint_table, paint_image, doc
                )
            return

        if paint_text_path(painter, shape, rect, scale):
            return
        _paint_geometry(painter, shape, rect, scale)
        if paint_line is None or paint_warped_text(painter, shape, rect, scale, doc):
            return
        text_dir = getattr(shape, "text_dir", "horz") or "horz"
        text_blocks = layout_shape_text(shape, doc)
        if not text_blocks:
            return
        # A text box that does not grow to fit hides the text past its insets (#761, #895).
        clip = (
            None
            if fits_text(shape)
            else QRectF(*(v * scale for v in text_clip(shape, text_blocks)))
        )
        if is_vertical(shape):
            painter.save()
            try:
                if text_dir == "vert270":
                    painter.translate(rect.left(), rect.bottom())
                    painter.rotate(-90.0)
                else:
                    painter.translate(rect.right(), rect.top())
                    painter.rotate(90.0)
                origin = QPointF(0.0, 0.0)
                if clip is not None:
                    painter.setClipRect(clip, Qt.ClipOperation.IntersectClip)
                for tb in text_blocks:
                    if tb.kind == "line":
                        paint_line(painter, origin, tb.layout, tb.x, tb.y)
                    elif paint_table is not None:
                        paint_table(painter, origin, tb.layout, tb.x, tb.y)
            finally:
                painter.restore()
            return
        origin = rect.topLeft()
        if clip is not None:
            painter.setClipRect(clip.translated(origin), Qt.ClipOperation.IntersectClip)
        for tb in text_blocks:
            if tb.kind == "line":
                paint_line(painter, origin, tb.layout, tb.x, tb.y)
            elif paint_table is not None:
                paint_table(painter, origin, tb.layout, tb.x, tb.y)
    finally:
        painter.restore()


def _child_rect(group: ShapeItem, ch: ShapeChild, rect: QRectF, sx: float, sy: float) -> QRectF:
    """Where a member of ``group``, which is painted into ``rect``, goes."""
    place = QRectF(
        rect.left() + ch.x * sx,
        rect.top() + ch.y * sy,
        ch.item.width * sx,
        ch.item.height * sy,
    )
    if group.flip_h:
        place.moveLeft(2 * rect.left() + rect.width() - place.right())
    if group.flip_v:
        place.moveTop(2 * rect.top() + rect.height() - place.bottom())
    return place


def _group_outline(group: ShapeItem, rect: QRectF, scale: float) -> QPainterPath:
    """All that the members of ``group`` cover in ``rect``, before the group is turned."""
    sx = rect.width() / group.width if group.width > 0 else scale
    sy = rect.height() / group.height if group.height > 0 else scale
    out = QPainterPath()
    for ch in group.children:
        item, place = ch.item, _child_rect(group, ch, rect, sx, sy)
        if item.hidden or place.width() <= 0 or place.height() <= 0:
            continue
        if isinstance(item, ShapeItem) and item.children:
            part = _group_outline(item, place, scale)
        elif isinstance(item, ChartItem) or item.image_part:
            part = QPainterPath()
            part.addRect(place)
        else:
            part = _painted_area(item, place, scale)
        if rot := float(item.rotation or 0.0):
            middle = place.center()
            turn = QTransform().translate(middle.x(), middle.y()).rotate(rot)
            part = turn.translate(-middle.x(), -middle.y()).map(part)
        out = out.united(part)
    return out


def _painted_area(shape: ShapeItem, rect: QRectF, scale: float) -> QPainterPath:
    """What the fill and the outline of ``shape`` cover."""
    path = _shape_path(shape, rect)
    area = QPainterPath()
    filled = shape.fill is not None and shape.fill.kind != "none"
    if filled and shape.geometry not in OPEN_GEOMETRIES:
        area = path
    pen = outline_pen(shape.line, scale)
    return area if pen.style() == Qt.PenStyle.NoPen else area.united(_outline_area(path, pen))


def _shape_path(shape: ShapeItem, rect: QRectF) -> QPainterPath:
    w, h = max(1.0, rect.width()), max(1.0, rect.height())
    adj = shape.adjustments or None
    path = create_shape_path(shape.geometry, w, h, adj, shape.custom_path)
    if shape.flip_h or shape.flip_v:
        path = flip_transform(w, h, shape.flip_h, shape.flip_v).map(path)
    path.translate(rect.left(), rect.top())
    return path


def paint_text_path(painter: QPainter, shape: ShapeItem, rect: QRectF, scale: float) -> bool:
    """Paint VML WordArt or a text watermark; False for a shape that is neither (#1050, #1051).

    The text fills the shape whatever its size, so it is drawn as outlines and not as lines
    of text.
    """
    raw = getattr(shape, "raw_data", None)
    spec = raw.get("vml_wordart") if isinstance(raw, dict) else None
    if not isinstance(spec, dict) or shape.story is None:
        return False
    paras = [b for b in shape.story.blocks if isinstance(b, Paragraph)]
    runs = [r for p in paras for r in p.runs if isinstance(r, TextItem) and r.text.strip()]
    if not runs:
        return True
    r_pr = runs[0].r_pr
    text = "\n".join(plain_text(p) for p in paras)
    font = textpath_font(r_pr.font_ea or r_pr.font, bold=bool(r_pr.b), italic=bool(r_pr.i))
    path = fitted_text_path(
        text,
        font,
        rect,
        spec["preset"],
        adj=spec["adj"],
        trim=bool(spec["trim"]),
        # Lines in bands of their own keep their proportions (#1270).
        align="ctr" if spec["preset"] in BAND_PRESETS else None,
    )
    if shape.flip_h or shape.flip_v:
        origin = rect.topLeft()
        path.translate(-origin)
        path = flip_transform(rect.width(), rect.height(), shape.flip_h, shape.flip_v).map(path)
        path.translate(origin)
    _paint_shadow(painter, shape, path, scale, box=rect)
    alpha = float(spec["alpha"])
    if alpha > 0.0:
        brush = _picture_brush(spec.get("picture"), rect, scale)
        if brush is not None:
            painter.save()
            painter.setOpacity(painter.opacity() * alpha)
            painter.fillPath(path, brush)
            painter.restore()
        else:
            color = r_pr.color if r_pr.color not in (None, "", "auto") else "000000"
            painter.fillPath(path, QBrush(_color(f"#{str(color).lstrip('#')}", alpha)))
    if spec["stroke"] is not None:
        color, width = spec["stroke"]
        painter.strokePath(path, QPen(_color(color), max(0.25, float(width)) * scale))
    return True


def _picture_brush(fill: Any, rect: QRectF, scale: float) -> QBrush | None:
    """A brush with the picture of ``fill``, tiled or stretched over ``rect`` (#1270)."""
    image = QImage.fromData(getattr(fill, "image_bytes", None) or b"")
    if image.isNull():
        return None
    width, height = rect.width(), rect.height()
    if fill.blip_tile:
        width, height = (side * scale for side in natural_size_pt(image))
    return tile_brush(QPixmap.fromImage(image), (width, height), rect)


def _paint_geometry(painter: QPainter, shape: ShapeItem, rect: QRectF, scale: float) -> None:
    path = _shape_path(shape, rect)
    is_open = shape.geometry in OPEN_GEOMETRIES
    solid = None if is_open else shape_solid(shape, rect, scale)
    if solid is not None:
        _paint_solid(painter, shape, path, rect, scale, solid)
        return
    pen = outline_pen(shape.line, scale)
    if not is_collapsed(shape):
        _paint_shadow(painter, shape, path, scale, is_open=is_open, pen=pen, rect=rect)
        if not is_open:
            paint_dml_fill(painter, path, rect, shape.fill)
    if pen.style() != Qt.PenStyle.NoPen:
        stroke_dml_path(painter, path, pen, cmpd=getattr(shape.line, "cmpd", "sng") or "sng")
        _paint_arrow_heads(painter, shape, path, pen)


def _paint_solid(
    painter: QPainter,
    shape: ShapeItem,
    path: QPainterPath,
    rect: QRectF,
    scale: float,
    solid: ShapeSolid,
) -> None:
    """Paint a shape with a 3-D look; ``path`` is its flat outline (#1269)."""
    front, ground = solid.front(path), solid.ground(path)
    if solid.is_wireframe:
        _paint_shadow(painter, shape, ground, scale)  # as dark as that of the whole solid
        solid.paint_wires(painter, front)
        return
    pen = outline_pen(shape.line, solid.scale)
    _paint_shadow(painter, shape, ground, scale, pen=pen, rect=ground.boundingRect())
    solid.paint_behind(painter, front, shape.fill, pen)
    paint_dml_fill(painter, front, front.boundingRect(), shape.fill)
    if pen.style() != Qt.PenStyle.NoPen:
        stroke_dml_path(painter, front, pen, cmpd=getattr(shape.line, "cmpd", "sng") or "sng")
    solid.paint_rim(painter, front, shape.fill, pen)


def _outline_area(path: QPainterPath, pen: QPen) -> QPainterPath:
    """What ``pen`` covers along ``path``, without its dashes."""
    stroker = QPainterPathStroker()
    stroker.setWidth(pen.widthF())
    stroker.setJoinStyle(pen.joinStyle())
    stroker.setMiterLimit(pen.miterLimit())
    return stroker.createStroke(path)


def _cast_transform(spec: dict[str, Any], box: QRectF, scale: float) -> QTransform:
    """The ``matrix`` of a VML shadow about its ``origin`` (#1325).

    The origin is counted from the middle of ``box``, in parts of its size. The last two
    numbers of the matrix are the perspective, for each EMU.
    """
    xx, xy, yx, yy, px, py = spec["matrix"]
    ox, oy = spec["origin"]
    x = box.center().x() + ox * box.width()
    y = box.center().y() + oy * box.height()
    emu = EMU_PER_PT / scale
    turn = QTransform(xx, yx, px * emu, xy, yy, py * emu, 0.0, 0.0, 1.0)
    return QTransform.fromTranslate(-x, -y) * turn * QTransform.fromTranslate(x, y)


def _paint_shadow(
    painter: QPainter,
    shape: ShapeItem,
    path: QPainterPath,
    scale: float,
    *,
    is_open: bool = False,
    pen: QPen | None = None,
    rect: QRectF | None = None,
    box: QRectF | None = None,
) -> None:
    """Drop shadow (``a:outerShdw``) and glow (``a:glow``) under the shape outline.

    With ``rect``, that of the shape, its fill weakens the shadow where it is see-through.
    A cast shadow is turned about a point of ``box``, by default what ``path`` covers.
    """
    pen_w = pen.widthF() if (pen is not None and pen.style() != Qt.PenStyle.NoPen) else 1.0
    spec = shadow_spec(shape)
    if spec is not None:
        rad = math.radians(float(spec["angle"]))
        dist = float(spec["dist"]) * scale
        blur = float(spec.get("blur", 0.0)) * scale
        color = _color(str(spec["color"]), float(spec["alpha"]))
        dx, dy = dist * math.cos(rad), dist * math.sin(rad)
        cast = path
        if "matrix" in spec:
            cast = _cast_transform(spec, box or rect or path.boundingRect(), scale).map(path)
        if second := spec.get("second"):
            paint_blurred_path_effect(
                painter,
                path,
                _color(str(second["color"]), float(spec["alpha"])),
                blur,
                offset_x=second["offset"][0] * scale,
                offset_y=second["offset"][1] * scale,
                is_open=is_open,
                pen_width_px=pen_w,
            )
        see_through = None
        if rect is not None and not is_open:
            see_through = shadow_brush(shape.fill, color, rect.translated(dx, dy))
        if see_through is not None and pen is not None and pen.style() != Qt.PenStyle.NoPen:
            # The outline casts the shadow its fill does not.
            shade = QColor(color)
            shade.setAlphaF(color.alphaF() * pen.color().alphaF())
            outline = _outline_area(cast, pen)
            paint_blurred_path_effect(painter, outline, shade, blur, offset_x=dx, offset_y=dy)
        paint_blurred_path_effect(
            painter,
            cast,
            color,
            blur,
            offset_x=dx,
            offset_y=dy,
            is_open=is_open,
            pen_width_px=pen_w,
            brush=see_through,
        )

    raw = getattr(shape, "raw_data", None)
    glow = raw.get("glow") if isinstance(raw, dict) else None
    if isinstance(glow, dict):
        g_rad = float(glow.get("rad", 4.0)) * scale
        g_col = _color(str(glow.get("color", "#FFC000")), float(glow.get("alpha", 0.6)))
        if pen is not None and pen.style() != Qt.PenStyle.NoPen and not is_open:
            # The glow begins where the outline ends.
            path = path.united(_outline_area(path, pen))
        paint_glow(painter, path, g_col, g_rad, is_open=is_open, line_width=pen_w)


def _paint_arrow_heads(painter: QPainter, shape: ShapeItem, path: QPainterPath, pen: QPen) -> None:
    """Filled arrow heads at the ends of an open path (``a:headEnd`` / ``a:tailEnd``)."""
    line = shape.line
    if line is None:
        return
    paint_dml_arrow_heads(
        painter,
        path,
        pen,
        getattr(line, "head", None),
        getattr(line, "tail", None),
    )
