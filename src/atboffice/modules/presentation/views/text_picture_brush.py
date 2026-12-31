# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Brushes for gradient-filled and picture-filled text, both kept in ``TextRun.grad``."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from typing import Any

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QGradient,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QTransform,
)

from atboffice.drawing.dml_painter import CAP_STYLES, DASH_PATTERNS, JOIN_STYLES
from atboffice.drawing.picture_tile_painter import tile_brush
from atboffice.modules.presentation.io.text_picture_fill import picture_layout
from atboffice.modules.presentation.views.background_renderer import decoded_picture

logger = logging.getLogger(__name__)

_WEDGE_PIXELS = 256  # the size of the picture of a rectangular gradient


def media_of(presentation: Any) -> Mapping[str, bytes]:
    """The pictures of ``presentation`` by the names its shapes and runs use."""
    props = getattr(presentation, "props", None)
    media = props.get("_media_map") if isinstance(props, dict) else None
    return media or {}


def faded_picture(pix: QPixmap, alpha: float) -> QPixmap:
    out = QPixmap(pix.size())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setOpacity(alpha)
    painter.drawPixmap(0, 0, pix)
    painter.end()
    return out


def _stop_colors(
    grad: dict[str, Any], color_resolver: Callable[[str], QColor]
) -> list[tuple[float, QColor]]:
    stops = grad.get("stops", [])
    alphas = grad.get("alphas") or [1.0] * len(stops)
    colors = []
    for (pos, clr), alpha in zip(stops, alphas, strict=False):
        color = QColor(color_resolver(str(clr)))
        if alpha < 1.0:
            color.setAlphaF(max(0.0, float(alpha)))
        colors.append((max(0.0, min(1.0, float(pos))), color))
    return colors


def _rect_path_brush(
    colors: list[tuple[float, QColor]], box: QRectF, focus: QPointF, tile: QRectF
) -> QBrush:
    """A gradient in rectangles that grow from ``focus`` to the edges of ``tile``.

    Qt has none, so it is painted as four wedges, each a linear gradient, on a picture.
    """
    # The picture repeats, so it has a margin that keeps one edge from showing at the other.
    area = box.adjusted(
        -0.02 * box.width(), -0.02 * box.height(), 0.02 * box.width(), 0.02 * box.height()
    )
    pix = QPixmap(_WEDGE_PIXELS, _WEDGE_PIXELS)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setPen(Qt.PenStyle.NoPen)
    # Every pixel belongs to one wedge, so see-through colours do not add up at the seams.
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    painter.scale(_WEDGE_PIXELS / area.width(), _WEDGE_PIXELS / area.height())
    painter.translate(-area.topLeft())
    corners = [
        focus + (corner - focus) * 1.1
        for corner in (tile.topLeft(), tile.topRight(), tile.bottomRight(), tile.bottomLeft())
    ]
    ends = [
        QPointF(focus.x(), tile.top()),
        QPointF(tile.right(), focus.y()),
        QPointF(focus.x(), tile.bottom()),
        QPointF(tile.left(), focus.y()),
    ]
    for i, end in enumerate(ends):
        if end == focus:
            continue  # the focus is on this edge
        gradient = QLinearGradient(focus, end)
        for pos, color in colors:
            gradient.setColorAt(pos, color)
        painter.setBrush(QBrush(gradient))
        painter.drawPolygon(QPolygonF([focus, corners[i], corners[(i + 1) % 4]]))
    painter.end()
    brush = QBrush(pix)
    scale = QTransform.fromScale(area.width() / _WEDGE_PIXELS, area.height() / _WEDGE_PIXELS)
    brush.setTransform(scale * QTransform.fromTranslate(area.left(), area.top()))
    return brush


def _path_brush(
    grad: dict[str, Any], colors: list[tuple[float, QColor]], rect: QRectF | None
) -> QBrush:
    """A gradient that spreads from its focus (``a:path``) over ``rect``.

    The focus is given in the box and the gradient ends at the edges of its tile, as
    PowerPoint shows it. Without a box it is stretched over that of what it fills.
    """
    box = rect if rect is not None and not rect.isEmpty() else QRectF(0.0, 0.0, 1.0, 1.0)
    left, top, right, bottom = grad.get("focus") or (0.0,) * 4
    focus = QPointF(
        box.left() + box.width() * (left + 1.0 - right) / 2.0,
        box.top() + box.height() * (top + 1.0 - bottom) / 2.0,
    )
    left, top, right, bottom = grad.get("tile") or (0.0,) * 4
    tile = box.adjusted(
        left * box.width(), top * box.height(), -right * box.width(), -bottom * box.height()
    )
    if tile.isEmpty() or not tile.contains(focus):
        tile = box
    if grad["path"] == "rect" and box is rect:
        return _rect_path_brush(colors, box, focus, tile)
    corners = (tile.topLeft(), tile.topRight(), tile.bottomLeft(), tile.bottomRight())
    gradient = QRadialGradient(focus, max(QLineF(focus, corner).length() for corner in corners))
    if box is not rect:
        gradient.setCoordinateMode(QGradient.CoordinateMode.ObjectBoundingMode)
    for pos, color in colors:
        gradient.setColorAt(pos, color)
    return QBrush(gradient)


def run_color(run: Any, color_resolver: Callable[[str | None], QColor]) -> QColor:
    """The plain colour of a run, as see-through as the file says (#1303)."""
    color = QColor(color_resolver(run.color))
    if run.alpha < 1.0:
        color.setAlphaF(color.alphaF() * max(0.0, run.alpha))
    return color


def text_gradient_brush(
    grad: dict[str, Any],
    color_resolver: Callable[[str], QColor],
    rect: QRectF | None = None,
) -> QBrush:
    """Build a brush for a run gradient fill, spread over the box of what it fills.

    ``rect`` is that box where it is known; only gradients along a path need it.
    """
    colors = _stop_colors(grad, color_resolver)
    if grad.get("path"):
        return _path_brush(grad, colors, rect)
    ang = math.radians(float(grad.get("ang", 0.0) or 0.0))
    dx, dy = math.cos(ang) * 0.5, math.sin(ang) * 0.5
    brush = QLinearGradient(0.5 - dx, 0.5 - dy, 0.5 + dx, 0.5 + dy)
    brush.setCoordinateMode(QGradient.CoordinateMode.ObjectBoundingMode)
    for pos, color in colors:
        brush.setColorAt(pos, color)
    return QBrush(brush)


def text_outline_pen(
    outline: dict[str, Any], color_resolver: Callable[[str], QColor], width: float
) -> QPen:
    """The pen for a run outline (``TextRun.outline``) that is ``width`` wide."""
    color = QColor(color_resolver(str(outline.get("color"))))
    alpha = float(outline.get("alpha", 1.0))
    if alpha < 1.0:
        color.setAlphaF(max(0.0, alpha))
    pen = QPen(color, width)
    pen.setJoinStyle(JOIN_STYLES.get(outline.get("join") or "", Qt.PenJoinStyle.RoundJoin))
    dashes = DASH_PATTERNS.get(outline.get("dash") or "solid")
    cap = outline.get("cap")
    if dashes and width > 0.0:
        pen.setCapStyle(CAP_STYLES.get(cap or "flat", Qt.PenCapStyle.FlatCap))
        if cap in ("rnd", "sq"):
            # Qt adds the caps to the dashes; in Office a dash is as long with its caps.
            dashes = [
                max(0.01, part - 1.0) if i % 2 == 0 else part + 1.0 for i, part in enumerate(dashes)
            ]
        pen.setDashPattern(dashes)
    return pen


def text_picture_brush(
    grad: dict[str, Any] | None, media: Mapping[str, bytes], rect: QRectF
) -> QBrush | None:
    """The picture of a run's fill laid over ``rect``; None when it has none to show."""
    pic = (grad or {}).get("pic")
    if not pic or rect.isEmpty():
        return None
    data = media.get(pic["media"])
    decoded = decoded_picture(data) if data else None
    layout = picture_layout(pic["xml"])
    if decoded is None or layout is None:
        logger.debug("The picture of a text fill is missing; its colours stand in for it")
        return None
    pix, (width, height) = decoded
    if layout.crop is not None:
        left, top, right, bottom = layout.crop
        across, down = 1.0 - left - right, 1.0 - top - bottom
        if across > 0.0 and down > 0.0:
            pix = pix.copy(
                round(left * pix.width()),
                round(top * pix.height()),
                max(1, round(across * pix.width())),
                max(1, round(down * pix.height())),
            )
            width, height = width * across, height * down
    if layout.alpha < 1.0:
        pix = faded_picture(pix, layout.alpha)
    if layout.tile is not None:
        return tile_brush(pix, (width, height), rect, layout.tile)
    brush = QBrush(pix)
    brush.setTransform(
        QTransform(
            rect.width() / pix.width(), 0, 0, rect.height() / pix.height(), rect.left(), rect.top()
        )
    )
    return brush


__all__ = [
    "faded_picture",
    "media_of",
    "run_color",
    "text_gradient_brush",
    "text_outline_pen",
    "text_picture_brush",
]
