# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unified high-fidelity slide rasterizer & ink shape builder for Lectern.

Renders Slideshow frames and slide thumbnails through the same full
``SlideScene`` graphics pipeline (rich text, numbered lists, shadows,
gradients, connectors, arrowheads, charts, tables, SmartArt, pictures,
and slide header/footer placeholders) with uniform per-shape animation
``FrameState`` transforms.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPathItem

from atboffice.modules.presentation.models.shape import Fill, Line, Shape

if TYPE_CHECKING:
    from atboffice.modules.presentation.models.presentation import Presentation
    from atboffice.modules.presentation.models.slide import Slide


def build_ink_shape(stroke: Any, slide_idx: int, shape_seq: int) -> Shape | None:
    """Convert a slideshow ``InkStroke`` into a ``Shape`` with an exact bounding box."""
    raw_pts = getattr(stroke, "points", None) or []
    if not raw_pts:
        return None

    pts = [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in raw_pts]
    if len(pts) == 1:
        pts.append([round(pts[0][0] + 0.5, 2), round(pts[0][1] + 0.5, 2)])

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x = min(xs)
    min_y = min(ys)
    w = max(4.0, round(max(xs) - min_x, 2))
    h = max(4.0, round(max(ys) - min_y, 2))

    color = str(getattr(stroke, "color", "#FF0000") or "#FF0000")
    width = float(getattr(stroke, "width", 3.0) or 3.0)
    line_style = Line(color=color, width=width)

    return Shape(
        id=f"ink_{slide_idx}_{shape_seq}",
        type="shape",
        name=f"Ink Annotation {shape_seq + 1}",
        geom="freeform",
        x=min_x,
        y=min_y,
        w=w,
        h=h,
        poly=pts,
        line=line_style,
        fill=Fill.none(),
    )


def _apply_frame_state(
    scene: Any,
    item: QGraphicsItem,
    sh: Shape | None,
    state: Any,
    reveal_clip_fn: Any,
) -> None:
    """Apply an animation FrameState uniformly onto any scene graphics item."""
    if not getattr(state, "visible", True) or getattr(state, "opacity", 1.0) <= 0.001:
        item.setVisible(False)
        return

    item.setVisible(True)
    op = float(getattr(state, "opacity", 1.0))
    if op < 1.0:
        item.setOpacity(max(0.0, min(1.0, op)))

    tx = float(getattr(state, "translate_x", 0.0) or 0.0)
    ty = float(getattr(state, "translate_y", 0.0) or 0.0)
    rot = float(getattr(state, "rotation", 0.0) or 0.0)
    sx = float(getattr(state, "scale_x", 1.0) or 1.0)
    sy = float(getattr(state, "scale_y", 1.0) or 1.0)

    if tx or ty:
        item.setPos(item.pos() + QPointF(tx, ty))
    if rot:
        item.setRotation(item.rotation() + rot)
    if abs(sx - 1.0) > 1e-4 or abs(sy - 1.0) > 1e-4:
        w = float(getattr(sh, "w", 0.0) or 0.0) or item.boundingRect().width()
        h = float(getattr(sh, "h", 0.0) or 0.0) or item.boundingRect().height()
        cx, cy = w / 2.0, h / 2.0
        xf = QTransform()
        xf.translate(cx, cy)
        xf.scale(sx, sy)
        xf.translate(-cx, -cy)
        item.setTransform(xf, combine=True)

    rev_type = getattr(state, "reveal_type", None)
    rev_prog = float(getattr(state, "reveal_progress", 1.0) or 1.0)
    if rev_type and rev_prog < 0.999 and reveal_clip_fn is not None:
        w = float(getattr(sh, "w", 0.0) or 0.0) or item.boundingRect().width()
        h = float(getattr(sh, "h", 0.0) or 0.0) or item.boundingRect().height()
        clip = reveal_clip_fn(rev_type, getattr(state, "reveal_dir", None), rev_prog, w, h)
        if clip is not None:
            clipper = QGraphicsPathItem(clip)
            clipper.setPen(QPen(Qt.PenStyle.NoPen))
            clipper.setBrush(Qt.BrushStyle.NoBrush)
            clipper.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape, True)
            clipper.setZValue(item.zValue())
            clipper.setPos(item.pos())
            scene.addItem(clipper)
            item.setParentItem(clipper)
            item.setPos(0.0, 0.0)


def render_slide_high_fidelity(
    slide: Slide,
    presentation: Presentation,
    width: int = 960,
    height: int = 540,
    frame_states: dict[str, Any] | None = None,
) -> QImage:
    """Render a slide via ``SlideScene`` onto a ``QImage`` with full visual fidelity."""
    from atboffice.modules.presentation.slideshow.transitions import reveal_clip
    from atboffice.modules.presentation.views.slide_canvas import SlideScene

    out_w = max(1, int(width or 960))
    out_h = max(1, int(height or 540))
    pres_w = max(100.0, float(getattr(presentation, "w", 960.0) or 960.0))
    pres_h = max(100.0, float(getattr(presentation, "h", 540.0) or 540.0))

    img = QImage(out_w, out_h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#FFFFFF"))

    scene = SlideScene(
        slide=slide,
        slide_width=pres_w,
        slide_height=pres_h,
        presentation=presentation,
        show_placeholder_prompts=False,
        export_mode=True,
    )
    painter = QPainter(img)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if frame_states:
            for sid, item in list(scene._items_by_id.items()):
                state = frame_states.get(sid)
                if state is not None:
                    sh = getattr(item, "model", None)
                    _apply_frame_state(scene, item, sh, state, reveal_clip)

        scene.render(
            painter,
            target=QRectF(0.0, 0.0, float(out_w), float(out_h)),
            source=QRectF(0.0, 0.0, pres_w, pres_h),
        )
    finally:
        painter.end()
        scene.clear()
        scene.deleteLater()

    return img
