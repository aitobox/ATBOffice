# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Stacked 3-D area charts seen in perspective (#1323).

``c:area3DChart`` with a stacked grouping is one slab that stands in the middle of the plot
box. The box is turned and shown as that of the 3-D columns with a depth axis is.
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.renderers.common import get_series_color
from atboffice.modules.presentation.chart.renderers.deep_columns import (
    _TICK,
    _TONES,
    _bounds,
    _font,
    _gap_share,
    _project,
    _Side,
    _turn,
    draw_plot_box,
)
from atboffice.modules.presentation.chart.renderers.line_area import _draw_area_labels
from atboffice.modules.presentation.chart.renderers.three_d import (
    Point3,
    Projection,
    shade,
    uses_perspective,
)
from atboffice.modules.presentation.chart.scale import scale
from atboffice.modules.presentation.chart.value_format import value_text

STACKED_AREAS = ("areaStacked", "areaPct")
_SLOPE = math.radians(45.0)


def draws_deep_areas(chart: ChartData) -> bool:
    """True for the charts drawn here; all other area charts are drawn flat."""
    view3d = chart.view3d or {}
    return (
        chart.kind in STACKED_AREAS
        and bool(chart.series)
        and len(chart.cats) > 1
        and uses_perspective(view3d)
        and abs(_turn(view3d)) < 90.0
        and 0.0 <= float(view3d.get("rotX", 15) or 0) <= 90.0
        and not (chart.cat_groups or chart.data_table)
    )


def _stack(chart: ChartData) -> list[list[float]]:
    """The values between the series: the base line, then the top of each series."""
    n = len(chart.cats)

    def value(s: SeriesData, ci: int) -> float:
        v = s.vals[ci] if ci < len(s.vals) else 0.0
        return 0.0 if math.isnan(v) else v

    totals = [1.0] * n
    if chart.kind == "areaPct":
        sums = [sum(abs(value(s, ci)) for s in chart.series) for ci in range(n)]
        totals = [t / 100.0 if t > 0 else 1.0 for t in sums]
    levels = [[0.0] * n]
    for s in chart.series:
        levels.append([levels[-1][ci] + value(s, ci) / totals[ci] for ci in range(n)])
    return levels


def draw_deep_areas(
    painter: QPainter,
    chart: ChartData,
    area: QRectF,
    *,
    base_font: QFont,
    text: tuple[QColor, QColor],
    line: QColor,
    grid: QColor,
    walls: tuple[QColor | None, QColor | None],
) -> QRectF:
    """Draw axes, walls and areas; returns the box around the plot.

    ``text`` holds the label colours of the value and category axis, ``walls`` the fills of
    the walls and the floor.
    """
    view3d = chart.view3d or {}
    value_ax, cat_ax = chart.ax.get("v") or {}, chart.ax.get("c") or {}
    fonts = [_font(base_font, ax.get("sz"), chart.fsz) for ax in (value_ax, cat_ax)]
    metrics = [QFontMetricsF(f) for f in fonts]
    cats = [str(c) if c is not None else "" for c in chart.cats]
    show_values, show_cats = not value_ax.get("delete"), not cat_ax.get("delete")
    levels = _stack(chart)
    if chart.kind == "areaPct":
        lo, hi = 0.0, 100.0
    else:
        lo, hi = min(map(min, levels)), max(map(max, levels))

    def value_scale(length: float) -> dict[str, Any]:
        opts = {"noHead": True}
        return scale(lo, hi, value_ax, length=length, label_sz=fonts[0].pointSizeF(), opts=opts)

    # Turned one way or the other, the side wall with the values is on the left or the right.
    turned_left = _turn(view3d) < 0.0
    ticks = value_scale(area.height())["ticks"]
    value_w = max(metrics[0].horizontalAdvance(value_text(t, value_ax)) for t in ticks)
    value_w = value_w + _TICK + 6.0 if show_values else _TICK
    widest = max(metrics[1].horizontalAdvance(c) for c in cats) + 2.0
    line_h = metrics[1].height()
    # Names wider than their place are written upwards along a slope, as on a flat chart.
    sloped = show_cats and widest > (area.width() - value_w) / len(cats)
    name_h = min(widest * math.sin(_SLOPE) + line_h, area.height() * 0.4) if sloped else line_h
    outer = 0.0 if sloped else widest / 2.0
    left, right = (outer, value_w) if turned_left else (value_w, outer)
    top = metrics[0].height() / 2.0
    inner = area.adjusted(left, top, -right, -(name_h + _TICK + 4.0 if show_cats else _TICK))
    inner.setWidth(max(8.0, inner.width()))
    inner.setHeight(max(8.0, inner.height()))

    slots = len(cats) - 1
    proj = _project(inner, slots, 1, view3d)
    w, h = proj.w, proj.h
    wall_x = w if turned_left else 0.0
    foot, head = proj.at((wall_x, h, 0.0)), proj.at((wall_x, 0.0, 0.0))
    # The axis is as long as it is seen, so a far one has fewer labels.
    sc = value_scale(abs(foot.y() - head.y()))
    min_v, max_v = sc["min"], sc["max"]
    span = max_v - min_v if max_v != min_v else 1.0

    def y_of(v: float) -> float:
        return h - (min(max(v, min_v), max_v) - min_v) / span * h

    marks = [y_of(t) for t in sc["ticks"]]
    draw_plot_box(painter, proj, wall_x, marks if chart.grid_y else [], walls=walls, grid=grid)

    values = _Side(turned_left)
    places = [proj.at((w * i / slots, h, 0.0)) for i in range(slots + 1)]
    painter.setPen(QPen(line, 1.0))
    if show_values:
        painter.drawLine(foot, head)
        for y in marks:
            p = proj.at((wall_x, y, 0.0))
            painter.drawLine(p, QPointF(p.x() + values.out * _TICK, p.y()))
    if show_cats:
        painter.drawLine(places[0], places[-1])
        for p in places:
            painter.drawLine(p, QPointF(p.x(), p.y() + _TICK))

    middles = _draw_slab(painter, chart, proj, [[y_of(v) for v in row] for row in levels])

    if show_values:
        painter.setFont(fonts[0])
        painter.setPen(QPen(text[0]))
        for t, y in zip(sc["ticks"], marks, strict=True):
            values.draw(painter, proj.at((wall_x, y, 0.0)), 0.0, value_text(t, value_ax))
    if show_cats:
        painter.setFont(fonts[1])
        painter.setPen(QPen(text[1]))
        _draw_names(painter, cats, places, widest, line_h, sloped=sloped)
    box = _bounds(proj)
    _draw_area_labels(painter, chart, box, middles)
    return box


def _draw_names(
    painter: QPainter,
    cats: list[str],
    places: list[QPointF],
    widest: float,
    line_h: float,
    *,
    sloped: bool,
) -> None:
    """The categories under their ``places``, every ``k``-th one when they would overlap."""
    pitch = min(b.x() - a.x() for a, b in zip(places, places[1:], strict=False))
    room = line_h / math.sin(_SLOPE) if sloped else widest
    step = max(1, math.ceil(room * 0.9 / max(pitch, 1e-6)))
    for name, p in list(zip(cats, places, strict=True))[::step]:
        painter.save()
        painter.translate(p.x(), p.y() + _TICK + 2.0)
        if sloped:
            painter.rotate(-math.degrees(_SLOPE))
            box = QRectF(-widest, -line_h / 4.0, widest, line_h)
            align = Qt.AlignmentFlag.AlignRight
        else:
            box = QRectF(-widest / 2.0, 0.0, widest, line_h)
            align = Qt.AlignmentFlag.AlignHCenter
        painter.drawText(box, int(align | Qt.AlignmentFlag.AlignTop), name)
        painter.restore()


def _draw_slab(
    painter: QPainter, chart: ChartData, proj: Projection, ys: list[list[float]]
) -> list[list[QPointF]]:
    """Paint the series between the heights ``ys``; returns the middles of their fronts."""
    last = len(chart.cats) - 1
    xs = [proj.w * i / last for i in range(last + 1)]
    deep = proj.d * _gap_share(chart.view3d or {}, "gapDepth")
    z0, z1 = (proj.d - deep) / 2.0, (proj.d + deep) / 2.0
    fronts: list[tuple[QColor, list[Point3]]] = []
    middles: list[list[QPointF]] = []
    # The tops first and the fronts last: a front hides what of the tops lies behind it.
    faces: list[tuple[float, float, QColor, list[Point3]]] = []

    def add(rank: float, normal: Point3, tone: float, color: QColor, pts: list[Point3]) -> None:
        centre = (
            sum(p[0] for p in pts) / 4.0,
            sum(p[1] for p in pts) / 4.0,
            sum(p[2] for p in pts) / 4.0,
        )
        if proj.faces_toward_eye(normal, centre):
            faces.append((rank, -proj.depth_of(centre), shade(color, tone), pts))

    for si, (s, low, high) in enumerate(zip(chart.series, ys[:-1], ys[1:], strict=True)):
        color = QColor(get_series_color(s, si))
        color.setAlphaF(s.fill_alpha())
        for i in range(last):
            (xa, xb), (ya, yb) = xs[i : i + 2], high[i : i + 2]
            top: list[Point3] = [(xa, ya, z0), (xb, yb, z0), (xb, yb, z1), (xa, ya, z1)]
            add(si, (yb - ya, xa - xb, 0.0), _TONES[0], color, top)
        for i, out in ((0, -1.0), (last, 1.0)):
            x, y0, y1 = xs[i], high[i], low[i]
            side: list[Point3] = [(x, y0, z0), (x, y0, z1), (x, y1, z1), (x, y1, z0)]
            add(len(chart.series), (out, 0.0, 0.0), _TONES[1], color, side)
        edge: list[Point3] = [(x, y, z0) for x, y in zip(xs, high, strict=True)]
        edge += [(x, y, z0) for x, y in zip(xs[::-1], low[::-1], strict=True)]
        fronts.append((color, edge))
        middles.append(
            [proj.at((x, (a + b) / 2.0, z0)) for x, a, b in zip(xs, low, high, strict=True)]
        )

    for _rank, _near, color, pts in sorted(faces, key=lambda face: face[:2]):
        _paint_face(painter, proj, color, pts)
    for color, pts in fronts:
        _paint_face(painter, proj, color, pts)
    return middles


def _paint_face(painter: QPainter, proj: Projection, color: QColor, pts: list[Point3]) -> None:
    """One face with a pale edge, which a see-through one would show through and lacks."""
    pen = QPen(shade(color, 0.6), 0.75)
    painter.setPen(pen if color.alphaF() >= 1.0 else QPen(Qt.PenStyle.NoPen))
    painter.setBrush(QBrush(color))
    painter.drawPolygon(QPolygonF([proj.at(p) for p in pts]))
