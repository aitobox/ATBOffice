# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drawing trendlines and error bars over a chart's plot (#881)."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen

from atboffice.modules.presentation.chart.analysis_xml import can_analyse
from atboffice.modules.presentation.chart.renderers.bar_column import (
    bar_slot,
    flat_bar_layout,
    series_place,
)
from atboffice.modules.presentation.chart.renderers.common import get_series_color
from atboffice.modules.presentation.chart.renderers.line_area import line_on_edges
from atboffice.modules.presentation.chart.renderers.scatter_bubble import series_xs, xy_scales
from atboffice.modules.presentation.chart.renderers.three_d import value_scale_opts
from atboffice.modules.presentation.chart.scale import scale

_CAP = 3.0
_STEPS = 48


def _solve(rows: list[list[float]]) -> list[float] | None:
    """Gaussian elimination of an augmented matrix; None when it is singular."""
    n = len(rows)
    m = [list(row) for row in rows]
    for i in range(n):
        pivot = max(range(i, n), key=lambda r: abs(m[r][i]))
        if abs(m[pivot][i]) < 1e-12:
            return None
        m[i], m[pivot] = m[pivot], m[i]
        for r in range(n):
            if r != i:
                k = m[r][i] / m[i][i]
                m[r] = [a - k * b for a, b in zip(m[r], m[i], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def _fit(xs: Sequence[float], ys: Sequence[float], degree: int) -> list[float] | None:
    """Least-squares polynomial coefficients, lowest power first."""
    n = degree + 1
    if len(set(xs)) < n:
        return None
    rows = [
        [sum(x ** (i + j) for x in xs) for j in range(n)]
        + [sum(y * x**i for x, y in zip(xs, ys, strict=True))]
        for i in range(n)
    ]
    return _solve(rows)


def trend_function(
    kind: str, xs: Sequence[float], ys: Sequence[float]
) -> Callable[[float], float] | None:
    """The fitted curve, or None when the data has none (a log of zero, too few points)."""
    log_x, log_y = kind in ("log", "power"), kind in ("exp", "power")
    if (log_x and min(xs, default=0) <= 0) or (log_y and min(ys, default=0) <= 0):
        return None
    coeffs = _fit(
        [math.log(x) for x in xs] if log_x else xs,
        [math.log(y) for y in ys] if log_y else ys,
        2 if kind == "poly" else 1,
    )
    if coeffs is None:
        return None

    def curve(x: float) -> float:
        t = math.log(x) if log_x else x
        y = sum(c * t**i for i, c in enumerate(coeffs))
        return math.exp(min(700.0, y)) if log_y else y

    return curve


def error_amounts(err: dict[str, Any], ys: Sequence[float]) -> list[tuple[float, float]]:
    """(low, high) of each point's error bar. Standard deviation bars share the mean."""
    kind, amount = err.get("type"), float(err.get("val", 1) or 0)
    n = len(ys)
    if kind == "percentage":
        return [(y - abs(y) * amount / 100, y + abs(y) * amount / 100) for y in ys]
    if kind == "fixedVal":
        return [(y - amount, y + amount) for y in ys]
    if n < 2:
        return []
    mean = sum(ys) / n
    deviation = math.sqrt(sum((y - mean) ** 2 for y in ys) / (n - 1))
    if kind == "stdDev":
        return [(mean - deviation * amount, mean + deviation * amount)] * n
    half = deviation / math.sqrt(n)
    return [(y - half, y + half) for y in ys]


def _moving_average(ys: Sequence[float]) -> list[tuple[int, float]]:
    return [(i, (ys[i - 1] + ys[i]) / 2.0) for i in range(1, len(ys))]


def draw_analysis(painter: QPainter, chart: Any, plot: QRectF) -> None:
    """Trendlines and error bars of every series that has them."""
    if not can_analyse(chart) or not any(s.trend or s.err for s in chart.series):
        return
    if chart.kind in ("scatter", "bubble"):
        scales = xy_scales(chart, plot)
        if scales is None:
            return
        sx, sy = scales
    else:
        values = [v for s in chart.series for v in s.shown_vals()]
        if not values:
            return
        lo, hi = min(values), max(values)
        line = chart.kind.startswith("line")
        horizontal = chart.kind == "bar"
        sy = scale(
            lo if line else min(0.0, lo),
            hi if line else max(0.0, hi),
            chart.ax.get("v"),
            length=plot.width() if horizontal else plot.height(),
            label_sz=chart.fsz,
            **({} if line else {"opts": value_scale_opts(chart)}),
        )
        sx = None
    n_cats = max(1, len(chart.cats or [""]))
    n_series = max(1, len(chart.series))
    painter.save()
    painter.setClipRect(plot.adjusted(-1, -1, 1, 1), Qt.ClipOperation.IntersectClip)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def along(value: float, sc: dict[str, Any]) -> float:
        span = sc["max"] - sc["min"]
        return (value - sc["min"]) / (span if span else 1.0)

    def point(x: float, y: float, shift: float = 0.0) -> QPointF:
        """Canvas point: ``x`` is a category number from 1, or an X value."""
        up = along(y, sy)
        if sx is not None:
            return QPointF(
                plot.left() + along(x, sx) * plot.width(), plot.bottom() - up * plot.height()
            )
        if chart.kind == "bar":
            slot = plot.height() / n_cats
            reverse = bar_slot(chart, 0, n_cats) != 0
            place = (n_cats - x + 0.5 if reverse else x - 0.5) + shift
            return QPointF(plot.left() + up * plot.width(), plot.top() + place * slot)
        if (line_on_edges(chart) or chart.kind == "area") and n_cats > 1:
            across = (x - 1) / (n_cats - 1)
        else:
            across = (x - 0.5 + shift) / n_cats
        return QPointF(plot.left() + across * plot.width(), plot.bottom() - up * plot.height())

    share, bar_part, step_part = flat_bar_layout(chart, n_series)
    for si, series in enumerate(chart.series):
        ys = list(series.vals)
        if sx is not None:
            xs = series_xs(series)[: len(ys)]
        else:
            shown = [i for i in range(min(n_cats, len(ys))) if i not in series.gaps]
            ys, xs = [ys[i] for i in shown], [i + 1.0 for i in shown]
        color = get_series_color(series, si).darker(130)
        # The middle of this series' bar within its category.
        shift = 0.0
        if chart.kind in ("col", "bar"):
            place = series_place(chart, si, n_series)
            shift = ((place * step_part + bar_part / 2.0) - 0.5) * share
        if series.err:
            painter.setPen(QPen(color, 1.0))
            bars = error_amounts(series.err, ys)
            for x, (low, high) in zip(xs, bars, strict=False):
                a, b = point(x, low, shift), point(x, high, shift)
                painter.drawLine(a, b)
                cap = QPointF(0.0, _CAP) if chart.kind == "bar" else QPointF(_CAP, 0.0)
                for end in (a, b):
                    painter.drawLine(end - cap, end + cap)
        if not series.trend or len(ys) < 2:
            continue
        if series.trend == "movingAvg":
            spots = [point(xs[i], y) for i, y in _moving_average(ys)]
        else:
            curve = trend_function(series.trend, xs, ys)
            if curve is None:
                continue
            first, last = min(xs), max(xs)
            steps = 1 if series.trend == "linear" else _STEPS
            stops = [first + (last - first) * k / steps for k in range(steps + 1)]
            spots = [point(x, curve(x)) for x in stops]
        if len(spots) < 2:
            continue
        path = QPainterPath(spots[0])
        for spot in spots[1:]:
            path.lineTo(spot)
        painter.setPen(QPen(color, 1.5, Qt.PenStyle.DashLine))
        painter.drawPath(path)
    painter.restore()
