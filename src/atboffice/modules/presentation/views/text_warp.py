"""Text bodies with an ``a:prstTxWarp`` preset (WordArt "Transform" effects).

The "Follow Path" presets put the text along a curve at the run's size, from the angle in
the warp's guides; ``fromWordArt`` text without a size is as large as the curve allows. The
others stretch it over the whole shape, whatever its size, between the edges of the preset
(:mod:`atboffice.modules.common.wordart_textpath`). Presets there is no geometry for draw as
plain text.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QTransform

from atboffice.drawing.scene3d import paint_extruded_text, turned_plane_transform
from atboffice.drawing.scene3d_bevel import paint_bevel
from atboffice.modules.common.wordart_arcs import DEFAULT_ARC_ADJ, follow_path_lines
from atboffice.modules.common.wordart_textpath import BOX_PRESETS, fitted_text_path, textpath_font
from atboffice.modules.presentation.models.text import drawn_outline
from atboffice.modules.presentation.views.text_picture_brush import (
    text_gradient_brush,
    text_outline_pen,
    text_picture_brush,
)
from atboffice.utils.font_registry import slide_font_families

WARPED_PRESETS: frozenset[str] = BOX_PRESETS | frozenset(DEFAULT_ARC_ADJ)
# Their guide does not measure what the shared engine's adjustment does.
_OWN_GUIDES = frozenset(
    {"textSlantDown", "textCurveUp", "textCurveDown", "textCascadeUp", "textCascadeDown"}
)

# A run with no size of its own, in a text box that inherits none.
DEFAULT_SIZE = 18.0


def has_drawable_warp(text_body: Any) -> bool:
    """True when the body's warp preset has a geometry to draw."""
    return getattr(text_body, "warp", None) in WARPED_PRESETS


def _box_adjustment(text_body: Any) -> float | None:
    """The first guide of a box preset as a part of the box; None for its default."""
    guides = text_body.warp_adj or {}
    value = guides.get("adj", guides.get("adj1"))
    if value is None or text_body.warp in _OWN_GUIDES:
        return None
    return float(value) / 100000.0


def paint_warped_text(
    painter: QPainter,
    text_body: Any,
    rect: QRectF,
    color_resolver: Callable[[str | None], QColor],
    media: Mapping[str, bytes] | None = None,
) -> bool:
    """Draw ``text_body`` bent along its warp preset; False when it has none to draw.

    ``rect`` is the shape without the insets of the text; ``media`` holds the pictures of
    picture-filled text.
    """
    if not has_drawable_warp(text_body):
        return False
    paragraphs = [p for p in text_body.paragraphs if p.plain_text.strip()]
    if not paragraphs:
        return True
    left, top, right, bottom = text_body.insets
    box = rect.adjusted(-left, -top, right, bottom)
    text = "\n".join(p.plain_text.strip() for p in paragraphs)
    run = next(r for p in paragraphs for r in p.runs if r.text.strip())
    color = color_resolver(run.color) if run.color else QColor("#000000")
    align = paragraphs[0].props.get("algn") or "l"
    if text_body.warp in DEFAULT_ARC_ADJ:
        font = QFont()
        font.setFamilies(slide_font_families(run.font or "Arial"))
        font.setBold(bool(run.bold))
        font.setItalic(bool(run.italic))
        fills = bool(text_body.from_wordart) and run.fills_warp
        scale = (text_body.font_scale or 1.0) if text_body.autofit == "norm" else 1.0
        paths = follow_path_lines(
            text.split("\n"),
            font,
            None if fills else (run.size or DEFAULT_SIZE) * scale,
            str(text_body.warp),
            box if fills else rect,
            text_body.warp_adj,
            align,
        )
    else:
        path = fitted_text_path(
            text,
            textpath_font(run.font or "Arial", bold=bool(run.bold), italic=bool(run.italic)),
            box,
            str(text_body.warp),
            adj=_box_adjustment(text_body),
            trim=True,
            align=align if align in ("ctr", "r") else "l",
        )
        paths = [path]
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scene3d = text_body.scene3d
    if scene3d:
        turn = turned_plane_transform(box.width(), box.height(), scene3d)
        turn = QTransform.fromTranslate(-box.left(), -box.top()) * turn
        turn *= QTransform.fromTranslate(box.left(), box.top())
        contour = scene3d.get("contour_color")
        side = scene3d.get("extrusion_color")
        letters = QPainterPath()
        for path in paths:
            letters.addPath(path)
        paint_extruded_text(
            painter,
            turn.map(letters),
            scene3d,
            color_resolver(str(side)) if side else color.darker(130),
            color_resolver(str(contour)) if contour else None,
        )
        painter.setTransform(turn, True)
    picture = text_picture_brush(run.grad, media or {}, box)
    if picture is not None:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    brush = picture or QBrush(color)
    if picture is None and run.grad:
        brush = text_gradient_brush(run.grad, color_resolver)
    outline = drawn_outline(run)
    for path in paths:  # a gradient runs over each line on its own, as in PowerPoint
        if picture is None and run.grad and run.grad.get("path"):
            brush = text_gradient_brush(run.grad, color_resolver, path.boundingRect())
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillPath(path, brush)
        if scene3d:
            paint_bevel(painter, path, scene3d, None if picture or run.grad else color)
        if outline:
            pen = text_outline_pen(outline, color_resolver, float(outline.get("w", 0.75)))
            painter.strokePath(path, pen)
    painter.restore()
    return True


__all__ = ["WARPED_PRESETS", "has_drawable_warp", "paint_warped_text"]
