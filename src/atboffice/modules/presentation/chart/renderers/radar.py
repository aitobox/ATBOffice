# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Renderer for Radar (Spider / Web) and Filled Radar charts."""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.renderers.common import (
    chart_font,
    draw_marker,
    get_series_color,
    resolve_color,
)
from atboffice.modules.presentation.chart.scale import scale
from atboffice.modules.presentation.chart.value_format import value_text

#: Pixels between the end of a spoke and a label beside it.
_SIDE_GAP = 5.0
_START = -math.pi / 2.0  # 12 o'clock


def radar_marker(chart: ChartData, s: SeriesData) -> str:
    """The marker of a radar series, on the web and in the legend; "none" without one."""
    own = s.marker is not None and s.marker.get("sym") != "none"
    return "circle" if chart.kind == "radarMarkers" or own else "none"


def _axis_font(chart: ChartData, key: str) -> QFont:
    font = chart_font()
    font.setPointSizeF(max(1.0, float((chart.ax.get(key) or {}).get("sz") or chart.fsz)))
    return font


def _directions(n_cats: int) -> list[tuple[float, float]]:
    """Unit vectors of the spokes, clockwise from 12 o'clock."""
    angles = [_START + ci * 2.0 * math.pi / n_cats for ci in range(n_cats)]
    # Rounding makes the spokes that point straight up, down or sideways exactly that.
    return [(round(math.cos(a), 9), round(math.sin(a), 9)) for a in angles]


def _label_gap_y(fm: QFontMetricsF) -> float:
    return fm.height() * 0.25


def _web_radius(
    plot_rect: QRectF, labels: Sequence[str], spokes: list[tuple[float, float]], fm: QFontMetricsF
) -> float:
    """The largest radius that leaves room for the labels around the web."""
    half_w, half_h = plot_rect.width() / 2.0, plot_rect.height() / 2.0
    radius = min(half_w, half_h)
    smallest = radius * 0.4  # long labels are shortened rather than the web made tiny
    for label, (dx, dy) in zip(labels, spokes, strict=True):
        if dx:
            room = half_w - _SIDE_GAP - fm.horizontalAdvance(label)
            radius = min(radius, room / abs(dx))
        if dy:
            room = half_h - _label_gap_y(fm) - fm.height()
            radius = min(radius, room / abs(dy))
    return max(radius, smallest)


def label_rect(
    center: QPointF, radius: float, spoke: tuple[float, float], width: float, fm: QFontMetricsF
) -> QRectF:
    """Where the label of a spoke goes: past its end, on the side it points to."""
    dx, dy = spoke
    x = center.x() + dx * radius
    y = center.y() + dy * (radius + _label_gap_y(fm) + fm.height() / 2.0)
    if dx > 0:
        left = x + _SIDE_GAP
    elif dx < 0:
        left = x - _SIDE_GAP - width
    else:
        left = x - width / 2.0
    return QRectF(left, y - fm.height() / 2.0, width, fm.height())


def _draw_category_labels(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    labels: Sequence[str],
    spokes: list[tuple[float, float]],
    radius: float,
    ink: str,
) -> None:
    font = _axis_font(chart, "c")
    fm = QFontMetricsF(font)
    painter.setFont(font)
    painter.setPen(QPen(resolve_color((chart.ax.get("c") or {}).get("color"), ink)))
    for label, spoke in zip(labels, spokes, strict=True):
        room = plot_rect.width()
        if spoke[0]:
            room = plot_rect.width() / 2.0 - abs(spoke[0]) * radius - _SIDE_GAP
        # A pixel to spare, so that a label that just fits is not shortened
        text = fm.elidedText(label, Qt.TextElideMode.ElideRight, room + 1.0)
        side = (
            Qt.AlignmentFlag.AlignLeft
            if spoke[0] > 0
            else Qt.AlignmentFlag.AlignRight
            if spoke[0] < 0
            else Qt.AlignmentFlag.AlignHCenter
        )
        rect = label_rect(plot_rect.center(), radius, spoke, fm.horizontalAdvance(text), fm)
        flags = side | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(rect, int(flags) | int(Qt.TextFlag.TextDontClip), text)


def _draw_value_labels(
    painter: QPainter,
    chart: ChartData,
    center: QPointF,
    heights: list[tuple[float, float]],
    ink: str,
) -> None:
    """The value axis: ``(value, distance from the centre)`` left of the 12 o'clock spoke."""
    font = _axis_font(chart, "v")
    fm = QFontMetricsF(font)
    painter.setFont(font)
    painter.setPen(QPen(resolve_color((chart.ax.get("v") or {}).get("color"), ink)))
    right = center.x() - fm.height() * 0.6
    flags = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    for value, height in heights:
        text = value_text(value, chart.ax.get("v"))
        width = fm.horizontalAdvance(text)
        rect = QRectF(right - width, center.y() - height - fm.height() / 2.0, width, fm.height())
        painter.drawText(rect, int(flags) | int(Qt.TextFlag.TextDontClip), text)


def _polygon(points: list[QPointF]) -> QPainterPath:
    path = QPainterPath()
    if points:
        path.moveTo(points[0])
        for pt in points[1:]:
            path.lineTo(pt)
        path.closeSubpath()
    return path


def draw_radar(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    *,
    dark: bool = False,
) -> None:
    """Render Radar and Filled Radar charts; ``dark`` is for a dark background."""
    cats = chart.cats or ["Cat 1", "Cat 2", "Cat 3"]
    series = chart.series or []
    n_cats = len(cats)
    if n_cats < 3 or not series:
        return

    is_filled = chart.kind == "radarFilled"
    center = plot_rect.center()
    c_ax, v_ax = chart.ax.get("c") or {}, chart.ax.get("v") or {}
    labels = ["" if c is None or c_ax.get("delete") else str(c) for c in cats]
    spokes = _directions(n_cats)
    max_radius = _web_radius(plot_rect, labels, spokes, QFontMetricsF(_axis_font(chart, "c")))

    all_vals = [v for s in series for v in s.shown_vals()]
    lo = min(0.0, min(all_vals) if all_vals else 0.0)
    hi = max(all_vals) if all_vals else 1.0

    # Labels along the spoke may sit closer than on an upright axis: PowerPoint has room for
    # five steps of 18 pt labels where the usual distance leaves four.
    label_sz = float(v_ax.get("sz") or chart.fsz) * 0.9
    sc = scale(lo, hi, v_ax, length=max_radius, label_sz=label_sz)
    min_v, max_v = sc["min"], sc["max"]
    val_range = max_v - min_v if max_v != min_v else 1.0

    def distance(value: float) -> float:
        return max(0.0, (value - min_v) / val_range * max_radius)

    def on_spoke(ci: int, r: float) -> QPointF:
        return QPointF(center.x() + r * spokes[ci][0], center.y() + r * spokes[ci][1])

    # Rings of the web and its spokes
    ticks = sc.get("ticks", [0.0, max_v])
    web_pen = QPen(resolve_color(v_ax.get("grid"), "#868686"), 0.75, Qt.PenStyle.SolidLine)
    painter.setPen(web_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for tick in ticks:
        r = distance(tick)
        if r > 0:
            painter.drawPath(_polygon([on_spoke(ci, r) for ci in range(n_cats)]))
    for ci in range(n_cats):
        painter.drawLine(center, on_spoke(ci, max_radius))

    _draw_category_labels(
        painter, chart, plot_rect, labels, spokes, max_radius, "#D9D9D9" if dark else "#333333"
    )
    if not v_ax.get("delete"):
        _draw_value_labels(
            painter,
            chart,
            center,
            [(t, distance(t)) for t in ticks],
            "#D9D9D9" if dark else "#555555",
        )

    # Series polygons
    for si, s in enumerate(series):
        col = get_series_color(s, si)
        pts = [
            on_spoke(ci, distance(s.vals[ci] if ci < len(s.vals) else 0.0)) for ci in range(n_cats)
        ]
        path = _polygon(pts)

        if is_filled:
            fill_col = QColor(col)
            fill_col.setAlphaF(0.4)
            painter.setPen(QPen(col, 1.5))
            painter.setBrush(QBrush(fill_col))
            painter.drawPath(path)
        else:
            painter.setPen(QPen(col, 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            marker = radar_marker(chart, s)
            for pt in pts if marker != "none" else []:
                draw_marker(painter, marker, pt.x(), pt.y(), 5.0, col, stroke_col=QColor("#FFFFFF"))
