"""Text bodies with an ``a:prstTxWarp`` preset (WordArt "Transform" effects).

The "Follow Path" presets put the text along a curve at the run's size, from the angle in
the warp's guides; ``fromWordArt`` text without a size is as large as the curve allows. The
others stretch it over the whole shape, whatever its size, between the edges of the preset
(:mod:`atboffice.modules.common.wordart_textpath`). Presets there is no geometry for draw as
plain text.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QTransform

from atboffice.drawing.scene3d import paint_extruded_text, turned_plane_transform
from atboffice.drawing.scene3d_bevel import paint_bevel
from atboffice.drawing.text_painter import paint_outer_effects
from atboffice.modules.common.wordart_arcs import DEFAULT_ARC_ADJ, follow_path_lines
from atboffice.modules.common.wordart_textpath import (
    WARPED_PRESETS,
    box_adjustment,
    fitted_text_path,
    textpath_font,
)
from atboffice.modules.presentation.models.text import drawn_outline
from atboffice.modules.presentation.views.text_picture_brush import (
    run_color,
    text_gradient_brush,
    text_outline_pen,
    text_picture_brush,
)
from atboffice.utils.font_registry import slide_font_families

# A run with no size of its own, in a text box that inherits none.
DEFAULT_SIZE = 18.0

# Presets whose lines PowerPoint 2010 is known to fit together, with the space between them
# ("Deflate" #1367, "Square" #1395).
_BLOCK_PRESETS = frozenset({"textDeflate", "textPlain"})


def has_drawable_warp(text_body: Any) -> bool:
    """True when the body's warp preset has a geometry to draw."""
    return getattr(text_body, "warp", None) in WARPED_PRESETS


def warp_overhang(text_body: Any) -> float:
    """How far lines round a circle (#1252) or a shadow may reach out of the shape, in points."""
    if text_body is None or not has_drawable_warp(text_body):
        return 0.0
    shadows = [r.shadow_fx for p in text_body.paragraphs for r in p.runs if r.shadow]
    reach = max((fx.dist + fx.blur for fx in shadows if fx is not None), default=0.0)
    return reach + _circle_overhang(text_body)


def _circle_overhang(text_body: Any) -> float:
    if text_body.warp != "textCircle":
        return 0.0
    lines = sum(1 for p in text_body.paragraphs if p.plain_text.strip())
    if lines < 2:
        return 0.0
    return lines * 1.5 * max(r.size or DEFAULT_SIZE for p in text_body.paragraphs for r in p.runs)


def _shadow_look(fx: Any, color_resolver: Callable[[str | None], QColor]) -> dict[str, Any]:
    """The ``a:outerShdw`` of a run as the shared text painter takes it (#1366)."""
    color = QColor(color_resolver(fx.color or "#000000"))
    look = {"angle": fx.angle, "dist": fx.dist, "blur": fx.blur, "algn": fx.algn}
    look |= {"color": color.name(), "alpha": color.alphaF() * float(fx.alpha)}
    kx, ky = fx.skew
    if (fx.sx, fx.sy, kx, ky) != (1.0, 1.0, 0.0, 0.0):
        look |= {"sx": fx.sx, "sy": fx.sy, "kx": kx, "ky": ky}
    return look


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
    # PowerPoint gives the spaces after a line their part of the shape (#1332).
    whole = paragraphs[0].plain_text if len(paragraphs) == 1 else ""
    spaces = len(whole) - len(whole.rstrip(" "))
    run = next(r for p in paragraphs for r in p.runs if r.text.strip())
    color = run_color(run, color_resolver) if run.color else QColor("#000000")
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
            adj=box_adjustment(str(text_body.warp), text_body.warp_adj),
            trim=True,
            align=align if align in ("ctr", "r") else "l",
            spaces=spaces if "\n" not in text else 0,
            # All lines are one block that keeps its leading; measured for these only.
            block=text_body.warp in _BLOCK_PRESETS and "\n" in text,
        )
        paths = [path]
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scene3d = text_body.scene3d
    if run.shadow and run.shadow_fx is not None and not scene3d:
        shadow = SimpleNamespace(shadow=_shadow_look(run.shadow_fx, color_resolver))
        for path in paths:
            paint_outer_effects(painter, shadow, path)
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
    plain = None if picture or run.grad or run.alpha < 1.0 else color
    outline = drawn_outline(run)
    for path in paths:  # a gradient runs over each line on its own, as in PowerPoint
        if picture is None and run.grad and run.grad.get("path"):
            brush = text_gradient_brush(run.grad, color_resolver, path.boundingRect())
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillPath(path, brush)
        if scene3d:
            paint_bevel(painter, path, scene3d, plain)
        if outline:
            pen = text_outline_pen(outline, color_resolver, float(outline.get("w", 0.75)))
            painter.strokePath(path, pen)
    painter.restore()
    return True


__all__ = ["WARPED_PRESETS", "has_drawable_warp", "paint_warped_text", "warp_overhang"]
