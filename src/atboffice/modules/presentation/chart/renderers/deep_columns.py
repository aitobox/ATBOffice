# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""3-D column charts with a depth axis, seen in perspective (#1044).

``c:bar3DChart`` with ``grouping="standard"`` puts each series in a depth row of its own.
Without right-angle axes Office turns the plot box by ``c:view3D`` and shows it in
perspective, as :class:`Projection` does for horizontal bars. The categories run along the
front of the floor, the values up the side wall, and the depth axis (``c:serAx``) names the
series along the other side of the floor.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.point_format import label_for
from atboffice.modules.presentation.chart.renderers.common import (
    draw_label,
    has_no_bar,
    label_text,
    point_color,
)
from atboffice.modules.presentation.chart.renderers.three_d import (
    Point3,
    Projection,
    draw_box_3d,
    is_3d_bar,
    is_deep,
    uses_perspective,
)
from atboffice.modules.presentation.chart.scale import scale
from atboffice.modules.presentation.chart.value_format import value_text

#: Office's ``c:gapWidth`` and ``c:gapDepth`` where a 3-D chart states none, in percent.
_DEFAULT_GAP = 150.0
#: How much darker PowerPoint 2010 paints the top and the sides of a column than its front.
_TONES = (-0.25, -0.38)
_TICK = 5.0


def _turn(view3d: dict[str, Any]) -> float:
    """``rotY`` between -180 and 180 degrees."""
    return (float(view3d.get("rotY", 20) or 0) + 180.0) % 360.0 - 180.0


def draws_deep_columns(chart: ChartData) -> bool:
    """True for the charts drawn here; the others keep the oblique view of ``draw_columns``."""
    view3d = chart.view3d or {}
    return (
        chart.kind == "col"
        and bool(chart.series)
        and is_deep(chart)
        and is_3d_bar(chart)
        and uses_perspective(view3d)
        and abs(_turn(view3d)) < 90.0
        and 0.0 <= float(view3d.get("rotX", 15) or 0) <= 90.0
        and chart.bar_shape == "box"
        and not (chart.cat_groups or chart.data_table)
    )


def _gap_share(view3d: dict[str, Any], key: str) -> float:
    """Share of its band a column fills, from the gap beside it in percent of the column."""
    gap = view3d.get(key)
    return 1.0 / (1.0 + float(_DEFAULT_GAP if gap is None else gap) / 100.0)


def _project(inner: QRectF, n_cats: int, n_rows: int, view3d: dict[str, Any]) -> Projection:
    """The plot box as high as makes it fill ``inner``.

    A depth row is as deep as a category is wide, before ``c:depthPercent``.
    """
    depth = max(0.2, min(20.0, float(view3d.get("depth", 100) or 100) / 100.0))
    width = 100.0
    deep = width / n_cats * n_rows * depth
    view = {**view3d, "rotY": _turn(view3d)}
    want = inner.height() / inner.width()
    height = width * want
    proj = Projection((width, height, deep), view)
    for _ in range(12):
        box = _bounds(proj)
        have = box.height() / max(box.width(), 1e-6)
        height = max(width * 0.05, min(width * 5.0, height * want / max(have, 1e-6)))
        proj = Projection((width, height, deep), view)
    proj.fit(inner)
    return proj


def _bounds(proj: Projection) -> QRectF:
    corners = proj.box_corners((0.0, 0.0, 0.0), (proj.w, proj.h, proj.d))
    return QPolygonF([proj.at(p) for p in corners]).boundingRect()


def _font(base: QFont, size: Any, fallback: float) -> QFont:
    font = QFont(base)
    font.setPointSizeF(max(1.0, float(size or fallback)))
    return font


class _Side:
    """Which way ``out`` of the plot a label goes from its axis: left (-1) or right (1)."""

    def __init__(self, right: bool) -> None:
        self.out = 1.0 if right else -1.0

    def draw(self, painter: QPainter, p: QPointF, dy: float, text: str) -> None:
        fm = QFontMetricsF(painter.font())
        w = fm.horizontalAdvance(text) + 2.0
        x = p.x() + self.out * (_TICK + 3.0) - (w if self.out < 0 else 0.0)
        align = Qt.AlignmentFlag.AlignLeft if self.out > 0 else Qt.AlignmentFlag.AlignRight
        painter.drawText(
            QRectF(x, p.y() + dy - fm.height() / 2.0, w, fm.height()),
            int(align | Qt.AlignmentFlag.AlignVCenter),
            text,
        )


def draw_plot_box(
    painter: QPainter,
    proj: Projection,
    wall_x: float,
    grid_ys: list[float],
    *,
    walls: tuple[QColor | None, QColor | None],
    grid: QColor,
) -> None:
    """The walls and the floor behind the plot, and gridlines at the heights ``grid_ys``.

    ``wall_x`` is where the side wall stands, and ``walls`` has the fills of the walls and
    the floor.
    """
    w, h, d = proj.w, proj.h, proj.d
    wall, floor = walls
    faces: tuple[tuple[QColor | None, tuple[Point3, ...]], ...] = (
        (wall, ((0.0, 0.0, d), (w, 0.0, d), (w, h, d), (0.0, h, d))),
        (wall, ((wall_x, 0.0, 0.0), (wall_x, 0.0, d), (wall_x, h, d), (wall_x, h, 0.0))),
        (floor, ((0.0, h, 0.0), (0.0, h, d), (w, h, d), (w, h, 0.0))),
    )
    painter.setPen(Qt.PenStyle.NoPen)
    for color, corners in faces:
        if color is not None:
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([proj.at(p) for p in corners]))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(grid, 0.75))
    for y in grid_ys:
        corner = proj.at((wall_x, y, d))
        painter.drawLine(proj.at((wall_x, y, 0.0)), corner)
        painter.drawLine(corner, proj.at((w - wall_x, y, d)))


def draw_deep_columns(
    painter: QPainter,
    chart: ChartData,
    area: QRectF,
    *,
    base_font: QFont,
    text: tuple[QColor, QColor, QColor],
    line: QColor,
    grid: QColor,
    walls: tuple[QColor | None, QColor | None],
) -> QRectF:
    """Draw axes, walls and columns; returns the box around the plot.

    ``text`` holds the label colours of the value, category and depth axis, ``walls`` the
    fills of the walls and the floor.
    """
    view3d = chart.view3d or {}
    axes = [chart.ax.get(key) or {} for key in ("v", "c", "s")]
    value_ax, cat_ax, _depth_ax = axes
    fonts = [_font(base_font, ax.get("sz"), chart.fsz) for ax in axes]
    metrics = [QFontMetricsF(f) for f in fonts]
    cats = [str(c) if c is not None else "" for c in (chart.cats or [""])]
    names = [str(s.name or f"Series {i + 1}") for i, s in enumerate(chart.series)]
    show_values, show_cats = not value_ax.get("delete"), not cat_ax.get("delete")
    show_names = "s" in chart.ax and not axes[2].get("delete")

    vals = [v for s in chart.series for v in s.vals]
    lo, hi = min([0.0, *vals]), max([0.0, *vals]) if vals else 1.0

    def value_scale(length: float) -> dict[str, Any]:
        opts = {"noHead": True}
        return scale(lo, hi, value_ax, length=length, label_sz=fonts[0].pointSizeF(), opts=opts)

    # The labels stand outside the box. Turned one way or the other, the side wall with the
    # values is on the left or on the right, and the depth axis opposite to it.
    turned_left = _turn(view3d) < 0.0
    value_w = max(
        metrics[0].horizontalAdvance(value_text(t, value_ax)) for t in value_scale(100.0)["ticks"]
    )
    value_w = value_w + _TICK + 6.0 if show_values else _TICK
    name_w = max(metrics[2].horizontalAdvance(n) for n in names)
    name_w = min(name_w + _TICK + 6.0, area.width() * 0.3) if show_names else _TICK
    left, right = (name_w, value_w) if turned_left else (value_w, name_w)
    top = metrics[0].height() / 2.0
    bottom = metrics[1].height() + _TICK + 4.0 if show_cats else _TICK
    inner = area.adjusted(left, top, -right, -bottom)
    inner.setWidth(max(8.0, inner.width()))
    inner.setHeight(max(8.0, inner.height()))

    n_cats, n_rows = len(cats), len(chart.series)
    proj = _project(inner, n_cats, n_rows, view3d)
    w, h, d = proj.w, proj.h, proj.d
    wall_x, open_x = (w, 0.0) if turned_left else (0.0, w)
    foot, head = proj.at((wall_x, h, 0.0)), proj.at((wall_x, 0.0, 0.0))
    # The axis is as long as it is seen, so a far one has fewer labels.
    sc = value_scale(abs(foot.y() - head.y()))
    min_v, max_v = sc["min"], sc["max"]
    span = max_v - min_v if max_v != min_v else 1.0

    def y_of(v: float) -> float:
        return h - (v - min_v) / span * h

    draw_plot_box(
        painter,
        proj,
        wall_x,
        [y_of(t) for t in sc["ticks"]] if chart.grid_y else [],
        walls=walls,
        grid=grid,
    )

    values, series_side = _Side(turned_left), _Side(not turned_left)
    painter.setPen(QPen(line, 1.0))
    if show_values:
        painter.drawLine(foot, head)
        for t in sc["ticks"]:
            p = proj.at((wall_x, y_of(t), 0.0))
            painter.drawLine(p, QPointF(p.x() + values.out * _TICK, p.y()))
    if show_cats:
        painter.drawLine(proj.at((0.0, h, 0.0)), proj.at((w, h, 0.0)))
        for i in range(n_cats + 1):
            p = proj.at((w * i / n_cats, h, 0.0))
            painter.drawLine(p, QPointF(p.x(), p.y() + _TICK))
    if show_names:
        painter.drawLine(proj.at((open_x, h, 0.0)), proj.at((open_x, h, d)))
        for i in range(n_rows + 1):
            p = proj.at((open_x, h, d * i / n_rows))
            painter.drawLine(p, QPointF(p.x() + series_side.out * _TICK, p.y()))

    _draw_boxes(painter, chart, proj, y_of, n_cats)

    if show_values:
        painter.setFont(fonts[0])
        painter.setPen(QPen(text[0]))
        for t in sc["ticks"]:
            values.draw(painter, proj.at((wall_x, y_of(t), 0.0)), 0.0, value_text(t, value_ax))
    if show_cats:
        _draw_categories(painter, proj, cats, fonts[1], text[1])
    if show_names:
        painter.setFont(fonts[2])
        painter.setPen(QPen(text[2]))
        rows = [proj.at((open_x, h, d * (i + 0.5) / n_rows)) for i in range(n_rows)]
        pitch = min((abs(a.y() - b.y()) for a, b in zip(rows, rows[1:])), default=1e9)
        step = 1
        while pitch * step < metrics[2].height() * 0.8 and step < n_rows:
            step += 1
        for i in range(0, n_rows, step):
            series_side.draw(painter, rows[i], 0.0, names[i])
    return _bounds(proj)


def _draw_categories(
    painter: QPainter, proj: Projection, cats: list[str], font: QFont, color: QColor
) -> None:
    """Names under the front edge of the floor, every ``k``-th one when they would overlap."""
    painter.setFont(font)
    painter.setPen(QPen(color))
    fm = QFontMetricsF(font)
    n = len(cats)
    slot = proj.w / n
    pitch = min(
        proj.at(((i + 1) * slot, proj.h, 0.0)).x() - proj.at((i * slot, proj.h, 0.0)).x()
        for i in range(n)
    )
    widest = max(fm.horizontalAdvance(c) for c in cats) + 2.0
    # Neighbours stand on a slope, so names a little wider than their place still clear.
    step = max(1, -int(-widest * 0.9 // max(pitch, 1e-6)))
    for i in range(0, n, step):
        p = proj.at(((i + 0.5) * slot, proj.h, 0.0))
        painter.drawText(
            QRectF(p.x() - widest / 2.0, p.y() + _TICK + 2.0, widest, fm.height()),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
            cats[i],
        )


def _draw_boxes(
    painter: QPainter, chart: ChartData, proj: Projection, y_of: Any, n_cats: int
) -> None:
    """The columns, those that stand farthest from the eye first."""
    view3d = chart.view3d or {}
    slot, row = proj.w / n_cats, proj.d / len(chart.series)
    wide, deep = slot * _gap_share(view3d, "gap"), row * _gap_share(view3d, "gapDepth")
    boxes: list[tuple[float, int, int]] = []
    for si, s in enumerate(chart.series):
        for ci in range(min(n_cats, len(s.vals))):
            if has_no_bar(s, ci):
                continue
            spot = ((ci + 0.5) * slot, proj.h, (si + 0.5) * row)
            boxes.append((proj.depth_of(spot), si, ci))
    for _far, si, ci in sorted(boxes, reverse=True):
        s = chart.series[si]
        v = s.vals[ci]
        x0, z0 = ci * slot + (slot - wide) / 2.0, si * row + (row - deep) / 2.0
        y0, y1 = sorted((y_of(v), y_of(0.0)))
        lo, hi = (x0, y0, z0), (x0 + wide, y1, z0 + deep)
        draw_box_3d(painter, proj, lo, hi, point_color(s, si, ci), tones=_TONES)
    for si, s in enumerate(chart.series):
        for ci in range(min(n_cats, len(s.vals))):
            fmt = label_for(chart, s, ci)
            if fmt is None or has_no_bar(s, ci):
                continue
            v = s.vals[ci]
            p = proj.at(((ci + 0.5) * slot, y_of(v), (si + 0.5) * row))
            p.setY(p.y() + (-6.0 if v >= 0 else 8.0))
            draw_label(painter, fmt, p, label_text(chart, s, ci, v, kind=fmt.get("kind")))
