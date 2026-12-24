# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shadow, glow, outline and reflection of letters and shapes, for Quire and Ledger."""

from __future__ import annotations

import math
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from PySide6.QtCore import QPointF
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QTransform

from atboffice.drawing.dml_painter import dml_color, paint_blurred_path_effect, paint_dml_fill


def paint_outer_effects(
    painter: QPainter,
    obj: Any,
    path: QPainterPath,
    *,
    is_open: bool = False,
    pen_width: float = 1.0,
) -> None:
    """The object's outer shadow and glow round ``path``, painted under the object."""
    shadow = getattr(obj, "shadow", None)
    if isinstance(shadow, dict):
        ang = math.radians(float(shadow.get("angle", 45.0)))
        dist = float(shadow.get("dist", 0.0))
        blur = float(shadow.get("blur", 0.0))
        scol = dml_color(str(shadow.get("color", "#000000")), float(shadow.get("alpha", 0.35)))
        paint_blurred_path_effect(
            painter,
            path,
            scol,
            blur,
            offset_x=dist * math.cos(ang),
            offset_y=dist * math.sin(ang),
            is_open=is_open,
            pen_width_px=pen_width,
        )

    glow = getattr(obj, "glow", None)
    if isinstance(glow, dict):
        grad = float(glow.get("rad", 4.0))
        gcol = dml_color(str(glow.get("color", "#FFC000")), float(glow.get("alpha", 0.6)))
        paint_blurred_path_effect(
            painter,
            path,
            gcol,
            grad,
            is_open=is_open,
            pen_width_px=pen_width,
            expand_px=max(1.0, grad * 0.5),
        )


def paint_text_path(
    painter: QPainter,
    path: QPainterPath,
    eff: Mapping[str, Any],
    color: str,
    baseline: float | None = None,
) -> None:
    """The letters ``path`` with the WordArt styling ``eff``, else filled with ``color``.

    A reflection needs the ``baseline`` it hangs from.
    """
    if path.isEmpty():
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    shadow, glow = eff.get("shadow"), eff.get("glow")
    if shadow or glow:
        paint_outer_effects(painter, SimpleNamespace(shadow=shadow, glow=glow), path)
    fill = eff.get("fill")
    reflection = eff.get("reflection")
    if reflection and baseline is not None:
        base = fill.color if fill is not None and fill.kind == "solid" else color
        _paint_reflection(painter, path, reflection, base, baseline)
    if fill is not None:
        paint_dml_fill(painter, path, path.boundingRect(), fill)
    else:
        painter.fillPath(path, QColor(color))
    line = eff.get("line")
    if line:
        pen = QPen(dml_color(str(line.get("color", "#000000")), float(line.get("alpha", 1.0))))
        width = float(line.get("width", 0.0) or 0.0)
        pen.setWidthF(max(1.0, width))
        pen.setCosmetic(width <= 0.0)
        painter.strokePath(path, pen)
    painter.restore()


def _paint_reflection(
    painter: QPainter, path: QPainterPath, spec: Mapping[str, float], color: str, baseline: float
) -> None:
    """The letters upside down below ``baseline``, fading out."""
    top = baseline + float(spec.get("dist", 0.0))
    height = (baseline - path.boundingRect().top()) * float(spec.get("size", 1.0))
    if height <= 0:
        return
    fade = QLinearGradient(QPointF(0.0, top), QPointF(0.0, top + height))
    fade.setColorAt(0.0, dml_color(color, float(spec.get("start", 0.5))))
    fade.setColorAt(1.0, dml_color(color, 0.0))
    mirror = QTransform.fromTranslate(0.0, baseline + top).scale(1.0, -1.0)
    painter.fillPath(mirror.map(path), QBrush(fade))


__all__ = ["paint_outer_effects", "paint_text_path"]
