# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The lit rim of a shape with a top bevel (``a:sp3d/a:bevelT``) (#1147).

A bevel is painted as strips along the outline, from the inside out, so that where strips
of two sides meet the nearer side wins. Each strip has the brightness PowerPoint 2010 gives
a "circle" bevel at that distance from the edge, for the way the side faces.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform

# Brightness from the edge (first) to where the bevel ends, in equal steps, measured on
# PowerPoint 2010's picture of "circle" bevels under a "threePt" rig from the top (#1147).
# 1 is the colour of the shape; below 1 it is multiplied, above 1 white light is added.
_TOP = (0.97, 1.00, 1.06, 1.14, 1.22, 1.38, 1.51, 1.50, 1.35, 1.23, 1.078)
_LEFT = (0.65, 0.70, 0.80, 0.87, 0.95, 1.00, 1.05, 1.06, 1.07, 1.078, 1.078)
_RIGHT = (0.20, 0.32, 0.46, 0.60, 0.70, 0.78, 0.86, 0.91, 0.95, 1.00, 1.078)
_BOTTOM = (1.00, 0.76, 0.67, 0.66, 0.76, 0.87, 0.98, 1.01, 1.03, 1.06, 1.078)
#: How bright the flat front face is.
_FLAT = 1.078
#: Grey level that a brightness of 2 adds to a colour.
_LIGHT = 129.0

#: Where the light of a rig comes from, in degrees clockwise from the top.
_LIGHT_TURNS = {"t": 0, "tr": 45, "r": 90, "br": 135, "b": 180, "bl": 225, "l": 270, "tl": 315}
#: Bevels that are straight slopes: as bright all over as the circle is halfway.
_STRAIGHT = frozenset({"angle", "coolSlant", "hardEdge", "slope"})
#: Bevels gentler than the circle, by how much of its contrast they have.
_GENTLE = {"relaxedInset": 0.6, "softRound": 0.8, "divot": 0.8}

#: A corner is not followed further inwards than this, in distances from the edge.
_LONGEST_CORNER = 12.0
#: The most pixels a side of the bevel is drawn with.
_MAX_SIDE = 1600.0


def _brightness(at: float, nx: float, ny: float) -> float:
    """The brightness at ``at`` (0 edge, 1 flat) of a side facing (``nx``, ``ny``)."""
    place = max(0.0, min(1.0, at)) * (len(_TOP) - 1)
    index = min(int(place), len(_TOP) - 2)
    part = place - index

    def value(table: tuple[float, ...]) -> float:
        return table[index] + (table[index + 1] - table[index]) * part

    across = value(_LEFT if nx < 0.0 else _RIGHT)
    down = value(_TOP if ny < 0.0 else _BOTTOM)
    return across * nx * nx + down * ny * ny


def _lit(color: QColor | None, brightness: float) -> QColor:
    """``color`` in that light; without one, a veil to lay over whatever is there."""
    if color is None:
        if brightness < 1.0:
            return QColor(0, 0, 0, round(255 * (1.0 - brightness)))
        return QColor(255, 255, 255, round(255 * min(1.0, brightness - 1.0)))
    share, more = min(1.0, brightness), max(0.0, brightness - 1.0) * _LIGHT
    red, green, blue = (
        min(255, round(c * share + more)) for c in (color.red(), color.green(), color.blue())
    )
    return QColor(red, green, blue)


def _outlines(path: QPainterPath) -> list[list[QPointF]]:
    """The closed outlines of ``path``, with the inside on the same side of each."""
    zoom = 4.0
    polygons: list[QPolygonF] = []
    for scaled in path.toSubpathPolygons(QTransform.fromScale(zoom, zoom)):
        points = [QPointF(p.x() / zoom, p.y() / zoom) for p in scaled]
        if len(points) < 4 or (points[0] - points[-1]).manhattanLength() > 0.01:
            continue  # a line inside the shape
        kept = [points[0]]
        for point in points[1:-1]:
            if (point - kept[-1]).manhattanLength() > 0.05:
                kept.append(point)
        if len(kept) >= 3:
            polygons.append(QPolygonF(kept))

    areas = [
        sum(a.x() * b.y() - b.x() * a.y() for a, b in zip(poly, [*list(poly)[1:], poly[0]]))
        for poly in polygons
    ]
    alternate = path.fillRule() == Qt.FillRule.OddEvenFill
    out: list[list[QPointF]] = []
    for index, poly in enumerate(polygons):
        around = [
            other
            for other in range(len(polygons))
            if other != index
            and (alternate or areas[other] * areas[index] < 0.0)
            and polygons[other].boundingRect().contains(poly.boundingRect())
            and polygons[other].containsPoint(poly[0], Qt.FillRule.OddEvenFill)
        ]
        is_hole = len(around) % 2 == 1
        points = list(poly)
        out.append(points[::-1] if (areas[index] < 0.0) != is_hole else points)
    return out


def _corners(points: list[QPointF]) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """The outward normal of each side, and how each corner moves per step inwards."""
    normals: list[tuple[float, float]] = []
    for a, b in zip(points, [*points[1:], points[0]]):
        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = math.hypot(dx, dy) or 1.0
        normals.append((dy / length, -dx / length))
    moves: list[tuple[float, float]] = []
    for (px, py), (nx, ny) in zip([normals[-1], *normals[:-1]], normals):
        lean = max(2.0 / _LONGEST_CORNER**2, 1.0 + px * nx + py * ny)
        moves.append((-(px + nx) / lean, -(py + ny) / lean))
    return normals, moves


#: Finished bevels, the last used at the end: a page is painted again at every blink of the
#: caret, and drawing the strips of a line of text takes a hundred times as long as its letters.
_layers: OrderedDict[tuple[Any, ...], QImage] = OrderedDict()
_MAX_LAYER_BYTES = 64 * 1024 * 1024


def _keep_layer(key: tuple[Any, ...], layer: QImage) -> None:
    _layers[key] = layer
    while len(_layers) > 1 and sum(i.sizeInBytes() for i in _layers.values()) > _MAX_LAYER_BYTES:
        _layers.popitem(last=False)


def _shape_key(path: QPainterPath, origin: QPointF) -> tuple[Any, ...]:
    """``path`` relative to ``origin``, to a hundredth, so that it can be anywhere on screen."""
    x, y = origin.x(), origin.y()
    elements = (path.elementAt(i) for i in range(path.elementCount()))
    return (
        path.fillRule(),
        *((e.type, round(e.x - x, 2), round(e.y - y, 2)) for e in elements),
    )


def _draw_layer(painter: QPainter, layer: QImage, origin: QPointF, scale: float) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    size = QSizeF(layer.width() / scale, layer.height() / scale)
    painter.drawImage(QRectF(origin, size), layer)
    painter.restore()


def paint_bevel(
    painter: QPainter,
    path: QPainterPath,
    scene3d: dict[str, Any] | None,
    fill: QColor | None,
    line: QColor | None = None,
    line_width: float = 0.0,
) -> bool:
    """Light the front of ``path``, already filled and stroked, as its top bevel does.

    ``fill`` and ``line`` are its colours; None (a gradient, a picture, dashes) lets what is
    painted show through instead. The bevel starts at the outer edge of the line, which is
    ``line_width`` wide. Returns False when there is no bevel to paint.
    """
    bevel = (scene3d or {}).get("bevel_t")
    if not scene3d or not isinstance(bevel, dict) or path.isEmpty():
        return False
    width, height = float(bevel.get("w", 6.0) or 0.0), float(bevel.get("h", 6.0) or 0.0)
    if width <= 0.0 or height <= 0.0:
        return False
    kind = str(bevel.get("prst", "circle"))
    contrast = min(1.2, math.sqrt(height / width)) * _GENTLE.get(kind, 1.0)
    turn = math.radians(-_LIGHT_TURNS.get(str(scene3d.get("light_dir", "t")), 0))
    cos, sin = math.cos(turn), math.sin(turn)

    # The strips go on a picture of their own, which gets the smooth edge of the shape last
    # and is twice as large, to be smooth itself.
    bounds = path.boundingRect().adjusted(*(side * (line_width + 1.0) for side in (-1, -1, 1, 1)))
    scale = math.sqrt(abs(painter.deviceTransform().determinant())) or 1.0
    steps = max(6, min(24, math.ceil(width * scale)))
    scale = min(2.0 * scale, _MAX_SIDE / max(bounds.width(), bounds.height()))
    key = (
        *(kind, width, height, str(scene3d.get("light_dir", "t")), round(scale, 4), steps),
        *(fill.rgba() if fill is not None else None, line.rgba() if line is not None else None),
        line_width,
        _shape_key(path, bounds.topLeft()),
    )
    known = _layers.get(key)
    if known is not None:
        _layers.move_to_end(key)
        _draw_layer(painter, known, bounds.topLeft(), scale)
        return True
    outlines = _outlines(path)
    if not outlines:
        return False
    layer = QImage(
        max(1, math.ceil(bounds.width() * scale)),
        max(1, math.ceil(bounds.height() * scale)),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    if layer.isNull():
        return False
    layer.fill(Qt.GlobalColor.transparent)
    canvas = QPainter(layer)
    canvas.scale(scale, scale)
    canvas.translate(-bounds.topLeft())
    canvas.setPen(Qt.PenStyle.NoPen)
    # Each strip replaces what is there: a veil must not lie on another one.
    canvas.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    canvas.fillRect(bounds, _lit(fill, _FLAT))

    sides = [(points, *_corners(points)) for points in outlines]
    for step in range(steps - 1, -1, -1):
        near = width * step / steps - line_width / 2.0
        far = near + width / steps
        middle = 0.5 if kind in _STRAIGHT else (step + 0.5) / steps
        base = line if near + line_width / 2.0 < line_width - 0.01 else fill
        far += 0.5 / scale  # no gaps between strips
        for points, normals, moves in sides:
            count = len(points)
            for index, (nx, ny) in enumerate(normals):
                after = (index + 1) % count
                a, b = points[index], points[after]
                (ax, ay), (bx, by) = moves[index], moves[after]
                # The side gets shorter inwards and ends where its neighbours meet.
                along = (b.x() - a.x()) * -ny + (b.y() - a.y()) * nx
                if along + ((bx - ax) * -ny + (by - ay) * nx) * near <= 0.0:
                    continue
                light = _brightness(middle, nx * cos - ny * sin, nx * sin + ny * cos)
                canvas.setBrush(_lit(base, _FLAT + (light - _FLAT) * contrast))
                canvas.drawConvexPolygon(
                    QPolygonF(
                        [
                            QPointF(a.x() + ax * near, a.y() + ay * near),
                            QPointF(b.x() + bx * near, b.y() + by * near),
                            QPointF(b.x() + bx * far, b.y() + by * far),
                            QPointF(a.x() + ax * far, a.y() + ay * far),
                        ]
                    )
                )
    canvas.end()

    mask = QImage(layer.size(), QImage.Format.Format_ARGB32_Premultiplied)
    mask.fill(Qt.GlobalColor.transparent)
    body = QPainter(mask)
    body.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    body.scale(scale, scale)
    body.translate(-bounds.topLeft())
    body.fillPath(path, QColor(0, 0, 0))
    if line_width > 0.0:
        body.strokePath(path, QPen(QColor(0, 0, 0), line_width, j=Qt.PenJoinStyle.MiterJoin))
    body.end()
    canvas = QPainter(layer)
    canvas.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    canvas.drawImage(0, 0, mask)
    canvas.end()

    _keep_layer(key, layer)
    _draw_layer(painter, layer, bounds.topLeft(), scale)
    return True


__all__ = ["paint_bevel"]
