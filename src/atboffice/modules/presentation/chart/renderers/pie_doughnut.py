# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Renderer for Pie and Doughnut charts."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.point_format import label_for
from atboffice.modules.presentation.chart.renderers.common import (
    chart_font,
    draw_label,
    label_font,
    label_size,
    label_text,
    slice_color,
    states_percent,
    wrap_text,
)

# The share of the chart's width a label may take before it wraps, as in Office.
_LABEL_WIDTH = 0.2
# Slices narrower than this many degrees have no room for a label.
_NARROW = 15.0
# Text beside the pie, where the file names no colour; on a slice it is white.
_OUTSIDE_COLOR = "#333333"
#: The share of the plot area a pie takes where it is not laid out by hand.
PIE_SHARE = 0.85


@dataclass
class _Slice:
    """A slice as it is drawn, with angles in degrees counter-clockwise from the right."""

    index: int
    value: float
    start: float
    span: float
    center: QPointF
    path: QPainterPath

    @property
    def middle(self) -> float:
        return math.radians(self.start - self.span / 2.0)


@dataclass
class _Label:
    fmt: dict[str, Any]
    lines: list[str]
    rect: QRectF
    slice: _Slice
    outside: bool
    color: str

    @property
    def placed_by_hand(self) -> bool:
        return _moved(self.fmt)


def _moved(fmt: dict[str, Any]) -> bool:
    return bool(fmt.get("dx") or fmt.get("dy") or fmt.get("edge"))


def whole_percents(vals: list[float]) -> list[int]:
    """The shares of ``vals`` in whole percents that add up to 100, as Excel shows them (#1376).

    Each is rounded down, and the largest remainders get the percents still missing. Of
    equal ones the first comes first.
    """
    parts = [max(0.0, v) for v in vals]
    total = sum(parts)
    if total <= 0 or not math.isfinite(total):
        return [0] * len(parts)
    # Rounded, so that equal shares have equal remainders and 29 is not 28.999999.
    shares = [round(v / total * 100.0, 9) for v in parts]
    percents = [math.floor(share) for share in shares]
    by_remainder = sorted(range(len(parts)), key=lambda i: round(percents[i] - shares[i], 6))
    for i in by_remainder[: 100 - sum(percents)]:
        percents[i] += 1
    return percents


def draw_pie_doughnut(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    bounds: QRectF | None = None,
    free: QRectF | None = None,
) -> None:
    """Render Pie or Doughnut chart; ``bounds`` is the whole chart, where labels may stand.

    ``free`` is the part of it that the title and the legend leave.
    A pie shows its first series, a doughnut one ring for each, the first innermost.
    """
    series = chart.series or []
    if chart.kind != "doughnut":
        series = series[:1]
    rings = [s for s in series if s.vals]
    if not rings:
        return

    radius = min(plot_rect.width(), plot_rect.height()) / 2.0 * PIE_SHARE
    # Only the outermost ring has room to be pulled apart, and Excel leaves the others whole.
    explode = max(0.0, min(400.0, float(rings[-1].expl or 0.0))) / 100.0
    if explode:
        radius /= 1.0 + explode  # leave room for the pulled-out slices
    if chart.kind != "doughnut":
        _draw_ring(painter, chart, rings[0], plot_rect, (0.0, radius), explode, bounds, free)
        return
    hole = radius * chart.hole_size / 100.0
    width = (radius - hole) / len(rings)
    for i, ring in enumerate(rings):
        last = i == len(rings) - 1
        span = (hole + width * i, radius if last else hole + width * (i + 1))
        _draw_ring(painter, chart, ring, plot_rect, span, explode if last else 0.0, bounds)


def _draw_ring(
    painter: QPainter,
    chart: ChartData,
    series: SeriesData,
    plot_rect: QRectF,
    radii: tuple[float, float],
    explode: float,
    bounds: QRectF | None,
    free: QRectF | None = None,
) -> None:
    """Draw the slices and labels of one series between the two ``radii``."""
    inner_radius, radius = radii
    vals = series.vals
    total = sum(max(0.0, v) for v in vals)
    if total <= 0:
        total = 1.0

    is_doughnut = chart.kind == "doughnut"
    center = plot_rect.center()
    # 3-D pie: a disc of some height, seen from ``rotX`` degrees above its edge.
    tilt, rim, turn = 1.0, 0.0, 0.0
    if chart.view3d and not is_doughnut:
        above = math.radians(max(10.0, min(90.0, abs(float(chart.view3d.get("rotX", 30) or 0)))))
        tilt, rim = math.sin(above), radius * 0.22 * math.cos(above)
        turn = float(chart.view3d.get("rotY", 0) or 0)
        center = QPointF(center.x(), center.y() - rim / 2.0)

    start_angle = 90.0 - turn  # 12 o'clock, unless the pie is turned
    slices: list[_Slice] = []
    for i, v in enumerate(vals):
        val = max(0.0, v)
        span_angle = (val / total) * 360.0
        if span_angle <= 0:
            continue
        mid = math.radians(start_angle - span_angle / 2.0)
        off = radius * explode
        cx = center.x() + off * math.cos(mid)
        cy = center.y() - off * math.sin(mid) * tilt
        outer_rect = QRectF(cx - radius, cy - radius * tilt, radius * 2, radius * 2 * tilt)

        path = QPainterPath()
        if is_doughnut and inner_radius > 0:
            inner_rect = QRectF(
                cx - inner_radius, cy - inner_radius, inner_radius * 2, inner_radius * 2
            )
            # Outer arc
            path.arcMoveTo(outer_rect, start_angle)
            path.arcTo(outer_rect, start_angle, -span_angle)
            # Inner arc back
            path.arcTo(inner_rect, start_angle - span_angle, span_angle)
            path.closeSubpath()
        else:
            path.moveTo(QPointF(cx, cy))
            path.arcTo(outer_rect, start_angle, -span_angle)
            path.closeSubpath()
        slices.append(_Slice(i, val, start_angle, span_angle, QPointF(cx, cy), path))
        start_angle -= span_angle

    # The slices at the back of a 3-D pie first: those in front may cover their edges.
    order = sorted(slices, key=lambda s: s.center.y()) if rim and explode else slices
    if rim and not explode:
        for piece in slices:
            _draw_sides(painter, chart, piece, radius, tilt, rim)
    for piece in order:
        if rim and explode:
            _draw_sides(painter, chart, piece, radius, tilt, rim)
        col = slice_color(chart, piece.index, series)
        painter.setPen(QPen(col, 0.5) if rim else QPen(QColor("#FFFFFF"), 1.5))
        painter.setBrush(QBrush(col))
        painter.drawPath(piece.path)

    font = chart_font()
    font.setPointSizeF(max(1.0, float(chart.fsz or 10.0)))
    painter.setFont(font)
    labels = []
    percents = whole_percents(vals)
    for piece in slices:
        label = _label(
            painter, chart, series, piece, radius, inner_radius, tilt, total, percents, bounds
        )
        if label is not None:
            labels.append(label)
    if not is_doughnut:
        _leave_slices(labels, slices, radius, tilt, rim, bounds if free is None else free)
    _draw_labels(painter, labels, radius, tilt, bounds)


def _draw_sides(
    painter: QPainter, chart: ChartData, piece: _Slice, radius: float, tilt: float, rim: float
) -> None:
    """The cut faces and the curved edge of a slice ``rim`` high; its top covers the rest."""
    col = slice_color(chart, piece.index)
    mid = piece.center

    def on_edge(angle: float) -> QPointF:
        a = math.radians(angle)
        return QPointF(mid.x() + radius * math.cos(a), mid.y() - radius * math.sin(a) * tilt)

    down = QPointF(0.0, rim)
    end = piece.start - piece.span
    painter.setPen(QPen(col.darker(150), 0.5))
    painter.setBrush(QBrush(col.darker(150)))
    if piece.span < 359.9:
        for angle in (piece.start, end):
            tip = on_edge(angle)
            painter.drawPolygon(QPolygonF([mid, tip, tip + down, mid + down]))
    steps = max(2, math.ceil(piece.span / 3.0))
    arc = [on_edge(piece.start - piece.span * k / steps) for k in range(steps + 1)]
    painter.setPen(QPen(col.darker(140), 0.5))
    painter.setBrush(QBrush(col.darker(140)))
    side = QPolygonF([*arc, *(p + down for p in reversed(arc))])
    painter.drawPolygon(side, Qt.FillRule.WindingFill)


def _label(
    painter: QPainter,
    chart: ChartData,
    series: SeriesData,
    piece: _Slice,
    radius: float,
    inner_radius: float,
    tilt: float,
    total: float,
    percents: list[int],
    bounds: QRectF | None,
) -> _Label | None:
    """The label of a slice where Office puts it by default, or was told to.

    ``percents`` has the share of every slice in whole percents.
    """
    fmt = label_for(chart, series, piece.index)
    if fmt is None:
        return None
    is_doughnut = chart.kind == "doughnut"
    own = (((series.lbl or {}).get("pts")) or {}).get(str(piece.index))
    narrow = piece.span <= _NARROW
    several = is_doughnut and len(chart.series) > 1
    if is_doughnut and narrow and own is None and not several:
        return None  # the ring has no room, and Office puts no label outside it
    pos = fmt.get("pos")
    moved = bounds is not None and _moved(fmt)
    outside = not is_doughnut and (
        pos == "outEnd" or (pos not in ("ctr", "inEnd") and (narrow or moved))
    )

    pct = (piece.value / total) * 100
    if not states_percent(series, piece.index):
        pct = percents[piece.index]
    text = label_text(chart, series, piece.index, piece.value, pct, fmt.get("kind") or "percent")
    font = label_font(painter, fmt)
    lines = [text]
    if bounds is not None and not is_doughnut:
        lines = wrap_text(text, font, bounds.width() * _LABEL_WIDTH) or lines
    w, h = label_size(font, lines)
    if several and narrow and own is None:
        # Excel labels the narrow slices too; those the text would not fit in stay without.
        if math.radians(piece.span) * (radius + inner_radius) / 2.0 < min(w, h):
            return None

    cos, sin = math.cos(piece.middle), math.sin(piece.middle)
    reach = (radius + inner_radius) / 2.0 if is_doughnut else radius * 0.6
    x = piece.center.x() + reach * cos
    y = piece.center.y() - reach * sin * tilt
    rect = QRectF(x - w / 2.0, y - h / 2.0, w, h)
    if outside:
        rect = _beside_pie(piece, w, h, radius, tilt)
    if moved and bounds is not None:
        if fmt.get("edge"):
            rect.moveTopLeft(bounds.topLeft())
        rect.translate(
            float(fmt.get("dx") or 0.0) * bounds.width(),
            float(fmt.get("dy") or 0.0) * bounds.height(),
        )
    if outside and bounds is not None:
        rect = _kept_inside(rect, bounds)
    return _Label(fmt, lines, rect, piece, outside, _OUTSIDE_COLOR if outside else "#FFFFFF")


def _may_leave(fmt: dict[str, Any]) -> bool:
    """Whether Office picks the place of a pie label itself: "best fit", also the default."""
    return fmt.get("pos") in (None, "", "bestFit") and not _moved(fmt)


def _beside_pie(piece: _Slice, w: float, h: float, radius: float, tilt: float) -> QRectF:
    """The place of a label ``w`` by ``h`` outside the pie, next to the middle of its slice."""
    cos, sin = math.cos(piece.middle), math.sin(piece.middle)
    reach = max(radius * 1.08 + 4.0, radius + (abs(cos) * w + abs(sin) * h) / 2.0 + 3.0)
    x = piece.center.x() + reach * cos
    y = piece.center.y() - reach * sin * tilt
    return QRectF(x - w / 2.0, y - h / 2.0, w, h)


def _leave_slices(
    labels: list[_Label],
    slices: list[_Slice],
    radius: float,
    tilt: float,
    rim: float,
    free: QRectF | None,
) -> None:
    """Move labels of best fit that do not fit in their slices beside the pie (#1374).

    One stays where it is when ``free``, the chart without its title and legend, has no room
    for it there: it would only cover the pie in another place.
    """
    pie = [piece.path for piece in slices]
    if rim:
        pie += [path.translated(0.0, rim) for path in pie]
    for label in labels:
        if label.outside or not _may_leave(label.fmt):
            continue
        # The box has some air around the letters, which may lap over an edge.
        air = label.rect.height() / max(1, len(label.lines)) / 4.0
        fits = label.slice.path.contains(label.rect.adjusted(air, air, -air, -air))
        if fits and not any(
            other is not label and not other.outside and label.rect.intersects(other.rect)
            for other in labels
        ):
            continue
        rect = _beside_pie(label.slice, label.rect.width(), label.rect.height(), radius, tilt)
        if free is not None:
            if rect.width() > free.width() or rect.height() > free.height():
                continue
            rect = _kept_inside(rect, free)
        text = rect.adjusted(air, air, -air, -air)
        if any(path.intersects(text) for path in pie):
            continue
        label.rect, label.outside, label.color = rect, True, _OUTSIDE_COLOR


def _kept_inside(rect: QRectF, bounds: QRectF) -> QRectF:
    x = max(bounds.left(), min(rect.x(), bounds.right() - rect.width()))
    y = max(bounds.top(), min(rect.y(), bounds.bottom() - rect.height()))
    return QRectF(x, y, rect.width(), rect.height())


def _draw_labels(
    painter: QPainter, labels: list[_Label], radius: float, tilt: float, bounds: QRectF | None
) -> None:
    """Draw the labels, those outside clear of each other and joined to their slices."""
    taken = [lb.rect for lb in labels if not lb.outside]
    # Labels a person placed come first: the others make way for them.
    for label in sorted((lb for lb in labels if lb.outside), key=lambda lb: not lb.placed_by_hand):
        label.rect = _free_place(label.rect, taken, bounds)
        taken.append(label.rect)
    for label in labels:
        if label.outside and label.fmt.get("leader", True):
            _draw_leader(painter, label, radius, tilt)
        draw_label(painter, label.fmt, label.rect.center(), "\n".join(label.lines), label.color)


def _free_place(rect: QRectF, taken: list[QRectF], bounds: QRectF | None) -> QRectF:
    """``rect``, or the nearest place around it that covers no other label."""
    if not any(rect.intersects(other) for other in taken):
        return rect
    for step in range(1, 100):
        away = step * 4.0
        for dx, dy in ((0.0, away), (0.0, -away), (away, 0.0), (-away, 0.0)):
            place = rect.translated(dx, dy)
            if bounds is not None and not bounds.contains(place):
                continue
            if not any(place.intersects(other) for other in taken):
                return place
    return rect


def _draw_leader(painter: QPainter, label: _Label, radius: float, tilt: float) -> None:
    """A line from the slice to a label that stands away from it."""
    piece, rect = label.slice, label.rect
    if piece.path.contains(rect.center()):
        return
    a = piece.middle
    start = QPointF(
        piece.center.x() + radius * math.cos(a), piece.center.y() - radius * math.sin(a) * tilt
    )
    end = QPointF(
        max(rect.left(), min(start.x(), rect.right())),
        max(rect.top(), min(start.y(), rect.bottom())),
    )
    line_height = rect.height() / max(1, len(label.lines))
    if math.hypot(end.x() - start.x(), end.y() - start.y()) <= line_height:
        return
    painter.setPen(QPen(QColor(label.fmt.get("color") or label.color), 0.75))
    painter.drawLine(start, end)
