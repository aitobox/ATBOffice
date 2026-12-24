"""Text bodies with an ``a:prstTxWarp`` preset (WordArt "Transform" effects).

The shared WordArt engine already bends a line of glyphs along the classic
presets; their names are the DrawingML ``prst`` values, so a text body's warp
is drawn with it, at the run's size and from the angle in the warp's guides. Presets
the engine has no curve for draw as plain text.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QBrush, QColor, QPainter

from atboffice.modules.common.wordart_arcs import DEFAULT_ARC_ADJ
from atboffice.modules.common.wordart_gallery import (
    WarpMode,
    WordArtStyle,
    create_wordart_composite_path,
)

WARPED_PRESETS: frozenset[str] = frozenset(m.value for m in WarpMode if m is not WarpMode.PLAIN)

# A run with no size of its own, in a text box that inherits none.
DEFAULT_SIZE = 18.0


def has_drawable_warp(text_body: Any) -> bool:
    """True when the body's warp preset has a curve to draw along."""
    return getattr(text_body, "warp", None) in WARPED_PRESETS


def paint_warped_text(
    painter: QPainter,
    text_body: Any,
    rect: QRectF,
    color_resolver: Callable[[str | None], QColor],
) -> bool:
    """Draw ``text_body`` bent along its warp preset; False when it has none to draw."""
    if not has_drawable_warp(text_body):
        return False
    paragraphs = [p for p in text_body.paragraphs if p.plain_text.strip()]
    if not paragraphs:
        return True
    follows_path = text_body.warp in DEFAULT_ARC_ADJ
    text = ("\n" if follows_path else " ").join(p.plain_text.strip() for p in paragraphs)
    run = next(r for p in paragraphs for r in p.runs if r.text.strip())
    color = color_resolver(run.color) if run.color else QColor("#000000")
    style = WordArtStyle(
        id=0,
        name="",
        fill_colors=[color.name()],
        warp=str(text_body.warp),
        bold=bool(run.bold),
        italic=bool(run.italic),
        font_family=run.font or "Arial",
    )
    if follows_path:
        scale = (text_body.font_scale or 1.0) if text_body.autofit == "norm" else 1.0
        path = create_wordart_composite_path(
            text,
            style,
            rect,
            align=paragraphs[0].props.get("algn") or "l",
            guides=text_body.warp_adj,
            font_size=(run.size or DEFAULT_SIZE) * scale,
        )
    else:
        # The curve already spans the box; the text sits centred along it.
        path = create_wordart_composite_path(text, style, rect, align="ctr")
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.fillPath(path, QBrush(color))
    painter.restore()
    return True


__all__ = ["WARPED_PRESETS", "has_drawable_warp", "paint_warped_text"]
