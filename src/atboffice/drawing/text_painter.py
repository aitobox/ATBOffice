# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shadow, glow, outline and reflection of letters and shapes, for Quire and Ledger."""

from __future__ import annotations

import math
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform

from atboffice.drawing.dml_painter import (
    build_dml_pen,
    build_gradient_brush,
    dml_color,
    paint_blurred_path_effect,
    paint_dml_fill,
    stroke_dml_path,
)
from atboffice.drawing.effect_painter import Reflection, paint_glow, paint_reflection


def paint_outer_effects(
    painter: QPainter,
    obj: Any,
    path: QPainterPath,
    *,
    is_open: bool = False,
    pen_width: float = 1.0,
    box: QRectF | None = None,
) -> None:
    """The object's outer shadow and glow round ``path``, painted under the object.

    A shadow in perspective (``sx``, ``sy``, ``kx``, ``ky``) is anchored to ``box``, the
    bounds of ``path`` when left out.
    """
    shadow = getattr(obj, "shadow", None)
    if isinstance(shadow, dict):
        ang = math.radians(float(shadow.get("angle", 45.0)))
        dist = float(shadow.get("dist", 0.0))
        blur = float(shadow.get("blur", 0.0))
        scol = dml_color(str(shadow.get("color", "#000000")), float(shadow.get("alpha", 0.35)))
        paint_blurred_path_effect(
            painter,
            _shadow_transform(shadow, box or path.boundingRect()).map(path),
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


def _shadow_transform(shadow: Mapping[str, Any], box: QRectF) -> QTransform:
    """The stretch and slant of a shadow about the point of ``box`` that ``algn`` names."""
    if not any(name in shadow for name in ("sx", "sy", "kx", "ky")):
        return QTransform()
    algn = str(shadow.get("algn", "b"))
    x, y = box.center().x(), box.center().y()
    if algn != "ctr":
        x = box.left() if algn.endswith("l") else box.right() if algn.endswith("r") else x
        y = box.top() if algn.startswith("t") else box.bottom() if algn.startswith("b") else y
    slant_x, slant_y = (math.tan(math.radians(float(shadow.get(k, 0.0)))) for k in ("kx", "ky"))
    sx, sy = float(shadow.get("sx", 1.0)), float(shadow.get("sy", 1.0))
    about = QTransform(sx, slant_y, slant_x, sy, 0.0, 0.0)
    return QTransform.fromTranslate(-x, -y) * about * QTransform.fromTranslate(x, y)


def paint_text_path(
    painter: QPainter,
    path: QPainterPath,
    eff: Mapping[str, Any],
    color: str,
    baseline: float | None = None,
    box: QRectF | None = None,
) -> None:
    """The letters ``path`` with the WordArt styling ``eff``, else filled with ``color``.

    A reflection needs the ``baseline`` it hangs from. ``box`` is the room of the letters in
    their line, which slanted shadows and reflections are measured by; the bounds of ``path``
    when left out. An outline with ``under`` is painted behind letters one cannot see through.
    """
    if path.isEmpty():
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    shadow, glow = eff.get("shadow"), eff.get("glow")
    if shadow:
        paint_outer_effects(painter, SimpleNamespace(shadow=shadow), path, box=box)
    if isinstance(glow, Mapping):
        tint = dml_color(str(glow.get("color", "#FFC000")), float(glow.get("alpha", 0.6)))
        paint_glow(painter, path, tint, float(glow.get("rad", 4.0)))
    reflection = eff.get("reflection")
    if reflection and baseline is not None:
        _paint_reflection(painter, path, reflection, eff, color, baseline, box)
    _paint_letters(painter, path, eff, color)
    painter.restore()


def _paint_letters(
    painter: QPainter, path: QPainterPath, eff: Mapping[str, Any], color: str
) -> None:
    """The fill and the outline of ``path``."""
    fill, line = eff.get("fill"), eff.get("line")
    under = bool(line and line.get("under")) and _is_opaque(fill)
    if under:
        _stroke_outline(painter, path, line)
    if fill is not None:
        paint_dml_fill(painter, path, path.boundingRect(), fill)
    else:
        painter.fillPath(path, QColor(color))
    if line and not under:
        _stroke_outline(painter, path, line)


def _is_opaque(fill: Any) -> bool:
    if fill is None:
        return True
    if fill.kind == "gradient":
        return all(alpha >= 1.0 for _pos, _color, alpha in fill.stops)
    return bool(fill.kind == "solid" and fill.alpha >= 1.0)


def _stroke_outline(painter: QPainter, path: QPainterPath, line: Mapping[str, Any]) -> None:
    tint = dml_color(str(line.get("color", "#000000")), float(line.get("alpha", 1.0)))
    width = float(line.get("width", 0.0) or 0.0)
    if not any(name in line for name in ("under", "cap", "cmpd", "dash", "join", "fill")):
        pen = QPen(tint)
        pen.setWidthF(max(1.0, width))
        pen.setCosmetic(width <= 0.0)
        painter.strokePath(path, pen)
        return
    # Only the outer half of a line behind the letters shows, so that is at least a pixel.
    width = max(2.0 if line.get("under") else 1.0, width)
    pen = build_dml_pen(
        tint,
        width,
        dash=str(line.get("dash", "solid")),
        cap=str(line.get("cap", "flat")),
        join=str(line.get("join", "round")),
    )
    fill = line.get("fill")
    if fill is not None and fill.stops:
        half = width / 2.0
        bounds = path.boundingRect().adjusted(-half, -half, half, half)
        pen.setBrush(
            build_gradient_brush(
                fill.stops, bounds, fill.angle, fill.grad_type or "lin", fill.fill_to_rect
            )
        )
    stroke_dml_path(painter, path, pen, str(line.get("cmpd", "sng")), dashed=True)


def _paint_reflection(
    painter: QPainter,
    path: QPainterPath,
    spec: Mapping[str, float],
    eff: Mapping[str, Any],
    color: str,
    baseline: float,
    box: QRectF | None,
) -> None:
    """The letters upside down below ``baseline``, fading out."""
    bounds = path.boundingRect()
    if line := eff.get("line"):
        half = float(line.get("width", 0.0) or 0.0) / 2.0 + 1.0
        bounds.adjust(-half, -half, half, half)
    if box is not None:  # the fade runs over the height of the line
        bounds.setTop(min(bounds.top(), baseline - box.height()))
    found = Reflection(
        start=float(spec.get("start", 0.5)),
        end=float(spec.get("end", 0.0)),
        begin_at=float(spec.get("begin", 0.0)),
        end_at=float(spec.get("size", 1.0)),
        dist=float(spec.get("dist", 0.0)),
        blur=float(spec.get("blur", 0.0)),
        height=float(spec.get("scale", 1.0)),
        turns_with_shape=False,
    )
    if 0.0 < found.height <= 4.0 and found.end_at > found.begin_at:
        paint_reflection(
            painter, bounds, found, lambda p: _paint_letters(p, path, eff, color), baseline
        )


__all__ = ["paint_outer_effects", "paint_text_path"]
