# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paint Quire DrawingML / VML shapes: geometry, fill, outline and text box content.

Canvas-agnostic: the caller passes the destination rectangle (device units), the
device units per point, and callbacks that paint one laid-out text line or table
at a point offset from a device-space origin. Shapes with no fill, no outline and
no text paint nothing.
"""

from __future__ import annotations

import copy
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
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
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.modules.presentation.views.geometry_helper import (
    create_shape_path,
    flip_transform,
)
from atboffice.modules.writer.models.document import Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.properties import DocGridProperties, SectionProperties

logger = logging.getLogger(__name__)
# Shape text boxes never snap to the page's East Asian docGrid line pitch.
_TEXTBOX_SECTION = SectionProperties(doc_grid=DocGridProperties(type="default", line_pitch=0.0))

# (painter, origin in device units, line or table layout, x_pt, y_pt) -> None
LinePainter = Callable[[QPainter, QPointF, Any, float, float], None]
# (painter, shape, device rect) -> None, for picture members of groups
ImagePainter = Callable[[QPainter, ShapeItem, QRectF], None]


@dataclass
class TextBlock:
    """One laid-out text box block positioned in the shape's text area (points)."""

    kind: str  # "line" or "table"
    layout: Any
    x: float
    y: float
    para: Any = None  # the story paragraph a "line" block belongs to


_V_ANCHORS = {"top": "t", "center": "ctr", "middle": "ctr", "bottom": "b"}


def shape_view(item: Any) -> ShapeItem:
    """``item`` as a ``ShapeItem``: a ``TextBoxItem`` gets a rectangle sharing its story.

    The view is cached on the text box and rebuilt when its size, margins or story change,
    so text layout caching, painting, caret mapping and DOCX export share one shape model.
    """
    if isinstance(item, ShapeItem):
        return item
    from atboffice.drawing.dml import DmlFill
    from atboffice.drawing.shape_style import DmlLine

    key = (
        item.width,
        item.height,
        tuple(item.internal_margins),
        item.vertical_align,
        id(item.story),
        id(item.float_pr),
    )
    cached = getattr(item, "_shape_view", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    view = ShapeItem(
        id=item.id,
        name=item.name or f"TextBox {item.id}",
        width=item.width,
        height=item.height,
        rotation=item.rotation,
        float_pr=item.float_pr,
        geometry="rect",
        fill=DmlFill(kind="solid", color="#FFFFFF"),
        line=DmlLine(visible=True, color="#000000", width=0.75),
        story=item.story,
        insets=tuple(item.internal_margins),
        v_anchor=_V_ANCHORS.get(item.vertical_align, "t"),
    )
    item._shape_view = (key, view)
    return view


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
    )


# Container width used to measure text that must not wrap (bodyPr wrap="none").
_NO_WRAP_WIDTH = 100000.0


def _left_aligned(p: Paragraph) -> Paragraph:
    """Copy of ``p`` forced left-aligned, so a justified line is measured unstretched."""
    p_pr = copy.copy(p.p_pr)
    p_pr.jc = "left"
    p_pr.jc_explicit = True
    probe = copy.copy(p)
    probe.p_pr = p_pr
    return probe


def invalidate_shape_text(item: Any) -> None:
    """Drop the cached text layout of a shape or text box after its story changed."""
    for obj in (item, (getattr(item, "_shape_view", None) or (None, None))[1]):
        if obj is not None and hasattr(obj, "_text_layout_cache"):
            delattr(obj, "_text_layout_cache")


def layout_shape_text(shape: ShapeItem, doc: Any = None) -> list[TextBlock]:
    """Lay out the text box story inside the shape insets, honoring the vertical anchor
    and vertical text direction (``vert`` / ``eaVert`` / ``vert270``).

    The result is cached on the shape and recomputed when its size changes.
    """
    active_story = getattr(shape, "_linked_flow_story", None) or shape.story
    if active_story is None or not active_story.blocks:
        return []
    text_dir = getattr(shape, "text_dir", "horz") or "horz"
    is_vert = text_dir in ("vert", "eaVert", "vert270")
    key = (
        round(shape.width, 2),
        round(shape.height, 2),
        tuple(shape.insets),
        shape.v_anchor,
        shape.text_wrap,
        text_dir,
        id(active_story),
    )
    cached = getattr(shape, "_text_layout_cache", None)
    if cached is not None and cached[0] == key:
        return cached[1]

    from atboffice.modules.writer.layout.portions import layout_paragraph
    from atboffice.modules.writer.layout.table_layout import layout_table

    left, top, right, bottom = shape.insets
    box_w = shape.height if is_vert else shape.width
    box_h = shape.width if is_vert else shape.height
    avail_w = max(1.0, box_w - left - right)
    blocks: list[TextBlock] = []
    y = 0.0
    pending_after = 0.0
    prev: Paragraph | None = None
    for i, block in enumerate(active_story.blocks):
        try:
            if isinstance(block, Paragraph):
                para_w = avail_w
                if shape.text_wrap == "none":
                    # bodyPr wrap="none": lines never break; measure their natural width first.
                    probe = layout_paragraph(
                        p=_left_aligned(block),
                        container_width=_NO_WRAP_WIDTH,
                        section_props=_TEXTBOX_SECTION,
                        doc=doc,
                    )
                    natural = max((ln.width for ln in probe.lines), default=0.0)
                    para_w = max(avail_w, natural + 0.01)
                pl = layout_paragraph(
                    p=block,
                    container_width=para_w,
                    section_props=_TEXTBOX_SECTION,
                    doc=doc,
                    prev_paragraph=prev,
                    is_page_top=i == 0,
                )
                if prev is not None:
                    # effective_space_before already collapses max(prev.space_after, space_before)
                    y += pl.effective_space_before
                elif i > 0:
                    y += pending_after + pl.space_before
                overflow = para_w - avail_w
                for line in pl.lines:
                    # Overflowing unwrapped text grows from the alignment point, as in Word.
                    shift = {"center": overflow / 2.0, "right": overflow}.get(line.jc, 0.0)
                    x = left + line.indent_left - shift
                    blocks.append(TextBlock("line", line, x, y + line.top, block))
                y += pl.height
                pending_after = pl.space_after
                prev = block
            elif getattr(block, "rows", None) is not None:
                y += pending_after
                pending_after = 0.0
                tl = layout_table(block, container_width=avail_w, doc=doc)
                blocks.append(TextBlock("table", tl, left + getattr(tl, "x", 0.0), y))
                y += getattr(tl, "height", 0.0)
                prev = None
        except Exception:
            logger.debug("Skipping unlayoutable block inside shape %s", shape.name, exc_info=True)
            continue

    avail_h = box_h - top - bottom
    if shape.v_anchor == "ctr":
        dy = top + max(0.0, (avail_h - y) / 2.0)
    elif shape.v_anchor == "b":
        dy = top + max(0.0, avail_h - y)
    else:
        dy = top
    for tb in blocks:
        tb.y += dy
        if tb.kind == "line" and shape.text_color:
            # automatic text color follows the shape style's fontRef (e.g. lt1 on accent fills)
            for po in tb.layout.portions:
                if getattr(po, "color", None) in (None, "", "auto"):
                    po.color = shape.text_color
    shape._text_content_height = y  # type: ignore[attr-defined]
    shape._text_layout_cache = (key, blocks)  # type: ignore[attr-defined]
    return blocks


def fits_text(shape: ShapeItem) -> bool:
    """True when the shape is resized to fit its text (``a:spAutoFit`` /
    ``mso-fit-shape-to-text``) and has horizontal text to measure."""
    return (
        getattr(shape, "autofit", "none") == "shape"
        and not shape.children
        and (getattr(shape, "text_dir", "horz") or "horz") not in ("vert", "eaVert", "vert270")
        and shape.story is not None
        and bool(shape.story.blocks)
    )


def fitted_height(shape: ShapeItem, doc: Any = None) -> float:
    """Height in points of a shape that fits its text: the text plus the top and
    bottom insets. Shapes that do not fit their text keep their own height."""
    if not fits_text(shape):
        return shape.height
    blocks = layout_shape_text(shape, doc)
    if not blocks:
        return shape.height
    _left, top, _right, bottom = shape.insets
    return max(1.0, float(getattr(shape, "_text_content_height", 0.0)) + top + bottom)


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
            for ch in shape.children:
                child_rect = QRectF(
                    rect.left() + ch.x * sx,
                    rect.top() + ch.y * sy,
                    ch.item.width * sx,
                    ch.item.height * sy,
                )
                if shape.flip_h:
                    child_rect.moveLeft(2 * rect.left() + rect.width() - child_rect.right())
                if shape.flip_v:
                    child_rect.moveTop(2 * rect.top() + rect.height() - child_rect.bottom())
                if ch.item.image_part and not ch.item.children:
                    if paint_image is not None:
                        paint_image(painter, ch.item, child_rect)
                    continue
                paint_shape(
                    painter, ch.item, child_rect, scale, paint_line, paint_table, paint_image, doc
                )
            return

        _paint_geometry(painter, shape, rect, scale)
        if paint_line is None:
            return
        text_dir = getattr(shape, "text_dir", "horz") or "horz"
        text_blocks = layout_shape_text(shape, doc)
        if not text_blocks:
            return
        if text_dir in ("vert", "eaVert", "vert270"):
            painter.save()
            try:
                if text_dir == "vert270":
                    painter.translate(rect.left(), rect.bottom())
                    painter.rotate(-90.0)
                else:
                    painter.translate(rect.right(), rect.top())
                    painter.rotate(90.0)
                origin = QPointF(0.0, 0.0)
                for tb in text_blocks:
                    if tb.kind == "line":
                        paint_line(painter, origin, tb.layout, tb.x, tb.y)
                    elif paint_table is not None:
                        paint_table(painter, origin, tb.layout, tb.x, tb.y)
            finally:
                painter.restore()
            return
        origin = rect.topLeft()
        for tb in text_blocks:
            if tb.kind == "line":
                paint_line(painter, origin, tb.layout, tb.x, tb.y)
            elif paint_table is not None:
                paint_table(painter, origin, tb.layout, tb.x, tb.y)
    finally:
        painter.restore()


def _paint_geometry(painter: QPainter, shape: ShapeItem, rect: QRectF, scale: float) -> None:
    w, h = max(1.0, rect.width()), max(1.0, rect.height())
    adj = shape.adjustments or None
    path = create_shape_path(shape.geometry, w, h, adj, shape.custom_path)
    if shape.flip_h or shape.flip_v:
        path = flip_transform(w, h, shape.flip_h, shape.flip_v).map(path)
    path.translate(rect.left(), rect.top())
    is_open = shape.geometry in OPEN_GEOMETRIES
    pen = outline_pen(shape.line, scale)
    _paint_shadow(painter, shape, path, scale, is_open=is_open, pen=pen)
    if not is_open:
        paint_dml_fill(painter, path, rect, shape.fill)
    if pen.style() != Qt.PenStyle.NoPen:
        stroke_dml_path(painter, path, pen, cmpd=getattr(shape.line, "cmpd", "sng") or "sng")
        _paint_arrow_heads(painter, shape, path, pen)


def _paint_shadow(
    painter: QPainter,
    shape: ShapeItem,
    path: QPainterPath,
    scale: float,
    *,
    is_open: bool = False,
    pen: QPen | None = None,
) -> None:
    """Drop shadow (``a:outerShdw``) and glow (``a:glow``) under the shape outline."""
    from atboffice.modules.writer.views.picture_effects import shadow_spec

    pen_w = pen.widthF() if (pen is not None and pen.style() != Qt.PenStyle.NoPen) else 1.0
    spec = shadow_spec(shape)
    if spec is not None:
        rad = math.radians(float(spec["angle"]))
        dist = float(spec["dist"]) * scale
        blur = float(spec.get("blur", 0.0)) * scale
        color = _color(str(spec["color"]), float(spec["alpha"]))
        paint_blurred_path_effect(
            painter,
            path,
            color,
            blur,
            offset_x=dist * math.cos(rad),
            offset_y=dist * math.sin(rad),
            is_open=is_open,
            pen_width_px=pen_w,
        )

    raw = getattr(shape, "raw_data", None)
    glow = raw.get("glow") if isinstance(raw, dict) else None
    if isinstance(glow, dict):
        g_rad = float(glow.get("rad", 4.0)) * scale
        g_col = _color(str(glow.get("color", "#FFC000")), float(glow.get("alpha", 0.6)))
        paint_blurred_path_effect(
            painter,
            path,
            g_col,
            g_rad,
            is_open=is_open,
            pen_width_px=pen_w,
            expand_px=max(1.0, g_rad * 0.5),
        )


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
