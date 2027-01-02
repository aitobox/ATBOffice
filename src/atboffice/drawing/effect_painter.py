# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paints the glow, reflection and soft edges that :mod:`effect_list` keeps as markup (#1034)."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
)

from atboffice.drawing.dml import first_color
from atboffice.drawing.dml_painter import (
    blur_qimage,
    build_gradient_brush,
    dml_line_outline,
    paint_blurred_path_effect,
)
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_EMU_PER_PT = 12700.0
_THEME_NAMES = ("tx1", "tx2", "bg1", "bg2", "dk1", "dk2", "lt1", "lt2", "hlink", "folHlink")
_THEME_NAMES += tuple(f"accent{i}" for i in range(1, 7))
#: The most pixels a side of a reflection is drawn with.
_MAX_SIDE = 1600.0

#: Turns a theme colour's name into the colour the document gives it.
ColorOf = Callable[[str], QColor]


@dataclass(frozen=True)
class Reflection:
    """An ``a:reflection`` straight below its object; lengths in points, shares from 0 to 1."""

    start: float  # opacity where the reflection begins
    end: float  # opacity where it ends
    begin_at: float  # the shares of the object's height between which it fades
    end_at: float
    dist: float
    blur: float
    height: float  # of the mirrored object, as a share of its own
    turns_with_shape: bool


def _element(effects: Mapping[str, str] | None, name: str) -> Any | None:
    xml = (effects or {}).get(name)
    if not xml:
        return None
    try:
        return ET.fromstring(xml)
    except (ET.ParseError, TypeError, ValueError):
        logger.warning("Unreadable effect %r is not painted", name)
        return None


def reflection_of(effects: Mapping[str, str] | None) -> Reflection | None:
    """The reflection in ``effects``, or None without a visible one.

    Only a mirror image below the object is painted, which is all the Office dialogs make.
    """
    el = _element(effects, "reflection")
    if el is None:
        return None

    def share(name: str, default: float) -> float:
        value = float(el.get(name, default * 100000.0)) / 100000.0
        return max(0.0, min(1.0, value))

    try:
        height = -float(el.get("sy", "100000")) / 100000.0
        angle = float(el.get("dir", "0")) / 60000.0
        found = Reflection(
            start=share("stA", 1.0),
            end=share("endA", 0.0),
            begin_at=share("stPos", 0.0),
            end_at=share("endPos", 1.0),
            dist=float(el.get("dist", "0")) / _EMU_PER_PT,
            blur=float(el.get("blurRad", "0")) / _EMU_PER_PT,
            height=height,
            turns_with_shape=el.get("rotWithShape", "1") not in ("0", "false"),
        )
    except ValueError:
        logger.warning("A reflection with unreadable values is not painted")
        return None
    below = abs(angle - 90.0) < 1.0 or found.dist == 0.0
    visible = found.start > 0.0 and found.end_at > found.begin_at and 0.0 < height <= 4.0
    return found if below and visible else None


def glow_of(effects: Mapping[str, str] | None, color_of: ColorOf) -> tuple[QColor, float] | None:
    """The colour and radius (points) of the glow in ``effects``."""
    el = _element(effects, "glow")
    if el is None:
        return None
    try:
        radius = float(el.get("rad", "0")) / _EMU_PER_PT
    except ValueError:
        return None
    theme = {name: color_of(name).name().upper() for name in _THEME_NAMES}
    found = first_color(el, theme)
    if radius <= 0.0 or found is None:
        return None
    color = QColor(found[0])
    color.setAlphaF(max(0.0, min(1.0, float(found[1]))))
    return color, radius


def _blur_radius(sigma: float) -> float:
    """The radius that makes :func:`blur_qimage` blur with a standard deviation of ``sigma``."""
    return sigma / 0.9


def paint_glow(
    painter: QPainter,
    path: QPainterPath,
    color: QColor,
    radius: float,
    *,
    is_open: bool = False,
    line_width: float = 0.0,
) -> None:
    """A soft halo of ``radius`` round ``path``.

    Measured in PowerPoint (#1123): full next to the shape, half as strong at half the radius
    and gone at the radius. ``line_width`` is that of an open path, which has no inside.
    """
    reach = max(0.5, radius * 0.5) + (line_width / 2.0 if is_open else 0.0)
    paint_blurred_path_effect(
        painter,
        path,
        color,
        max(1.0, _blur_radius(radius / 6.0)),
        is_open=is_open,
        pen_width_px=0.0,
        expand_px=reach,
    )


def shadow_brush(fill: Any, color: QColor, rect: QRectF) -> QBrush | None:
    """What the shadow of a see-through ``fill`` in ``rect`` is painted with (#1242).

    As in Word, a fill casts as much shadow at each spot as it is opaque there. None for any
    other fill, whose shadow has one ``color`` all over.
    """
    kind = getattr(fill, "kind", "none")
    if kind == "solid" and fill.alpha < 1.0:
        shade = QColor(color)
        shade.setAlphaF(color.alphaF() * max(0.0, fill.alpha))
        return QBrush(shade)
    if kind == "gradient" and any(alpha < 1.0 for _pos, _color, alpha in fill.stops):
        name, opacity = color.name(), color.alphaF()
        return build_gradient_brush(
            [(pos, name, alpha * opacity) for pos, _color, alpha in fill.stops],
            rect,
            angle=fill.angle,
            grad_type=fill.grad_type or "lin",
            fill_to_rect=fill.fill_to_rect,
        )
    if kind == "blip":
        return _picture_shadow_brush(fill, color, rect)
    return None


def _picture_shadow_brush(fill: Any, color: QColor, rect: QRectF) -> QBrush | None:
    """``color`` where the picture over ``rect`` is opaque, None if it is all over (#1385)."""
    if fill.blip_tile or fill.blip_mask or fill.src_rect or fill.fill_rect or rect.isEmpty():
        return None
    picture = QImage.fromData(fill.image_bytes or b"")
    if picture.isNull() or not picture.hasAlphaChannel():
        return None
    shade = picture.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(shade)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(shade.rect(), color)
    painter.end()
    brush = QBrush(shade)
    brush.setTransform(
        QTransform.fromScale(rect.width() / shade.width(), rect.height() / shade.height())
        * QTransform.fromTranslate(rect.left(), rect.top())
    )
    return brush


def soft_edge_of(effects: Mapping[str, str] | None) -> float | None:
    """The radius (points) of the soft edge in ``effects``, or None without one."""
    el = _element(effects, "softEdge")
    if el is None:
        return None
    try:
        radius = float(el.get("rad", "0")) / _EMU_PER_PT
    except ValueError:
        return None
    return radius if 0.0 < radius < math.inf else None


def paint_soft_edge_shape(
    painter: QPainter,
    path: QPainterPath,
    radius: float,
    draw: Callable[[QPainter], None],
    line_width: float = 0.0,
) -> None:
    """What ``draw`` paints for the outline ``path``, fading out towards its edges.

    As in PowerPoint half of it is left ``radius`` inside the edge and next to nothing at the
    edge itself, which lies ``line_width / 2`` outside ``path``.
    """
    half = max(0.0, line_width / 2.0)
    bounds = path.boundingRect().adjusted(-half - 1, -half - 1, half + 1, half + 1)
    scale = min(
        max(1.0, min(4.0, _device_scale(painter))),
        _MAX_SIDE / max(bounds.width(), bounds.height()),
    )
    shape = QImage(
        max(1, math.ceil(bounds.width() * scale)),
        max(1, math.ceil(bounds.height() * scale)),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    if shape.isNull():
        return
    shape.fill(Qt.GlobalColor.transparent)
    mask = shape.copy()

    canvas = QPainter(mask)
    canvas.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    canvas.scale(scale, scale)
    canvas.translate(-bounds.topLeft())
    canvas.fillPath(path, QColor("black"))
    # Take ``radius`` off all round, then blur what is left.
    rim = QPen(QBrush(QColor("black")), 2.0 * max(0.0, radius - half))
    rim.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if rim.widthF() > 0.0:
        canvas.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        canvas.strokePath(path, rim)
    canvas.end()
    mask = blur_qimage(mask, max(1.0, _blur_radius(radius / 3.0) * scale))

    canvas = QPainter(shape)
    canvas.setRenderHints(painter.renderHints())
    canvas.scale(scale, scale)
    canvas.translate(-bounds.topLeft())
    canvas.save()
    draw(canvas)
    canvas.restore()
    canvas.resetTransform()
    canvas.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    canvas.drawImage(0, 0, mask)
    canvas.end()

    target = QRectF(bounds.topLeft(), QSizeF(shape.width() / scale, shape.height() / scale))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(target, shape)
    painter.restore()


def paint_soft_edge_line(
    painter: QPainter,
    path: QPainterPath,
    radius: float,
    pen: QPen,
    draw: Callable[[QPainter], None],
    head: dict[str, Any] | None = None,
    tail: dict[str, Any] | None = None,
) -> None:
    """What ``draw`` paints for the open line ``path``, fading out towards the line's edges.

    PowerPoint shows nothing of a line, nor of its arrowheads, when its soft edge reaches
    the middle of the line (#1254).
    """
    if pen.style() == Qt.PenStyle.NoPen or pen.widthF() / 2.0 <= radius:
        return
    paint_soft_edge_shape(painter, dml_line_outline(path, pen, head, tail), radius, draw)


def _device_scale(painter: QPainter) -> float:
    matrix = painter.deviceTransform()
    return math.sqrt(abs(matrix.determinant())) or 1.0


def paint_reflection(
    painter: QPainter,
    bounds: QRectF,
    spec: Reflection,
    draw: Callable[[QPainter], None],
    base: float | None = None,
) -> None:
    """The mirror image of what ``draw`` paints inside ``bounds``, fading out below it.

    ``base`` is the line it is mirrored on, the bottom of ``bounds`` when left out: the
    baseline of a line of text.
    """
    base = bounds.bottom() if base is None else base
    height = base - bounds.top()  # the fade runs over what stands above the base line
    if bounds.width() <= 0.0 or height <= 0.0:
        return
    shown = min(bounds.height(), height * spec.end_at)
    # Room for the blur, which would be cut off at the edge of the picture.
    pad = math.ceil(spec.blur * 2.0) + 1.0
    size = QSizeF(bounds.width() + 2 * pad, shown * spec.height + 2 * pad)
    scale = min(
        max(1.0, min(4.0, _device_scale(painter))),
        _MAX_SIDE / max(size.width(), size.height()),
    )
    image = QImage(
        max(1, math.ceil(size.width() * scale)),
        max(1, math.ceil(size.height() * scale)),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    if image.isNull():
        return
    image.fill(Qt.GlobalColor.transparent)
    canvas = QPainter(image)
    canvas.setRenderHints(painter.renderHints())
    canvas.scale(scale, scale)
    canvas.save()
    # The base line lands ``pad`` below the top of the picture, the object upside down under it.
    canvas.translate(pad - bounds.left(), pad)
    canvas.scale(1.0, -spec.height)
    canvas.translate(0.0, -base)
    draw(canvas)
    canvas.restore()
    span = height * spec.height
    fade = QLinearGradient(QPointF(0.0, pad), QPointF(0.0, pad + span))
    fade.setColorAt(0.0, QColor.fromRgbF(0.0, 0.0, 0.0, spec.start))
    fade.setColorAt(spec.begin_at, QColor.fromRgbF(0.0, 0.0, 0.0, spec.start))
    fade.setColorAt(spec.end_at, QColor.fromRgbF(0.0, 0.0, 0.0, spec.end))
    if spec.end_at < 1.0:
        fade.setColorAt(min(1.0, spec.end_at + 1e-4), QColor(0, 0, 0, 0))
    canvas.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    # Past the edges, or the last row of pixels would be faded only in part.
    canvas.fillRect(QRectF(-1.0, -1.0, size.width() + 4.0, size.height() + 4.0), fade)
    canvas.end()
    if spec.blur > 0.0:
        image = blur_qimage(image, spec.blur * scale * 0.5)
    corner = QPointF(bounds.left() - pad, base + spec.dist - pad)
    target = QRectF(corner, QSizeF(image.width() / scale, image.height() / scale))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(target, image)
    painter.restore()


__all__ = [
    "Reflection",
    "glow_of",
    "paint_glow",
    "paint_reflection",
    "paint_soft_edge_line",
    "paint_soft_edge_shape",
    "reflection_of",
    "shadow_brush",
    "soft_edge_of",
]
