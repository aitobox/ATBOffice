# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Brushes for gradient-filled and picture-filled text, both kept in ``TextRun.grad``."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGradient, QLinearGradient, QPainter, QPixmap, QTransform

from atboffice.drawing.picture_tile_painter import tile_brush
from atboffice.modules.presentation.io.text_picture_fill import picture_layout
from atboffice.modules.presentation.views.background_renderer import decoded_picture

logger = logging.getLogger(__name__)


def media_of(presentation: Any) -> Mapping[str, bytes]:
    """The pictures of ``presentation`` by the names its shapes and runs use."""
    props = getattr(presentation, "props", None)
    media = props.get("_media_map") if isinstance(props, dict) else None
    return media or {}


def _faded(pix: QPixmap, alpha: float) -> QPixmap:
    out = QPixmap(pix.size())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setOpacity(alpha)
    painter.drawPixmap(0, 0, pix)
    painter.end()
    return out


def text_gradient_brush(
    grad: dict[str, Any], color_resolver: Callable[[str], QColor]
) -> QLinearGradient:
    """Build a brush for a run gradient fill, spread over the box of what it fills."""
    ang = math.radians(float(grad.get("ang", 0.0) or 0.0))
    dx, dy = math.cos(ang) * 0.5, math.sin(ang) * 0.5
    brush = QLinearGradient(0.5 - dx, 0.5 - dy, 0.5 + dx, 0.5 + dy)
    brush.setCoordinateMode(QGradient.CoordinateMode.ObjectBoundingMode)
    for pos, clr in grad.get("stops", []):
        brush.setColorAt(max(0.0, min(1.0, float(pos))), color_resolver(str(clr)))
    return brush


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
        pix = _faded(pix, layout.alpha)
    if layout.tile is not None:
        return tile_brush(pix, (width, height), rect, layout.tile)
    brush = QBrush(pix)
    brush.setTransform(
        QTransform(
            rect.width() / pix.width(), 0, 0, rect.height() / pix.height(), rect.left(), rect.top()
        )
    )
    return brush


__all__ = ["media_of", "text_picture_brush"]
