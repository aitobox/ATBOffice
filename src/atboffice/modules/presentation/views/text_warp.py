"""Text bodies with an ``a:prstTxWarp`` preset (WordArt "Transform" effects).

The "Follow Path" presets put the text along a curve at the run's size, from the angle in
the warp's guides. The others stretch it over the whole shape, whatever its size, between
the edges of the preset (:mod:`atboffice.modules.common.wordart_textpath`). Presets there is
no geometry for draw as plain text.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QBrush, QColor, QPainter

from atboffice.modules.common.wordart_arcs import DEFAULT_ARC_ADJ
from atboffice.modules.common.wordart_gallery import (
    WordArtStyle,
    create_wordart_composite_path,
)
from atboffice.modules.common.wordart_textpath import BOX_PRESETS, fitted_text_path, textpath_font
from atboffice.modules.presentation.views.text_picture_brush import text_picture_brush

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
        style = WordArtStyle(
            id=0,
            name="",
            fill_colors=[color.name()],
            warp=str(text_body.warp),
            bold=bool(run.bold),
            italic=bool(run.italic),
            font_family=run.font or "Arial",
        )
        scale = (text_body.font_scale or 1.0) if text_body.autofit == "norm" else 1.0
        path = create_wordart_composite_path(
            text,
            style,
            rect,
            align=align,
            guides=text_body.warp_adj,
            font_size=(run.size or DEFAULT_SIZE) * scale,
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
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    picture = text_picture_brush(run.grad, media or {}, box)
    if picture is not None:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.fillPath(path, picture or QBrush(color))
    painter.restore()
    return True


__all__ = ["WARPED_PRESETS", "has_drawable_warp", "paint_warped_text"]
