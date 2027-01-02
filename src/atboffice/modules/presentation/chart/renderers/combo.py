# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Charts that mix columns, areas and lines, on one or two value axes (#1082, #1083)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPen

from atboffice.modules.presentation.chart.analysis import draw_analysis
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.renderers.bar_column import draw_columns
from atboffice.modules.presentation.chart.renderers.common import (
    chart_font,
    get_series_color,
    resolve_color,
)
from atboffice.modules.presentation.chart.renderers.line_area import draw_areas, draw_lines
from atboffice.modules.presentation.chart.renderers.three_d import value_scale_opts
from atboffice.modules.presentation.chart.scale import scale
from atboffice.modules.presentation.chart.value_format import value_text

#: Room for the labels of the secondary value axis, right of the plot.
SECONDARY_AXIS_WIDTH = 40.0


def _stack_sums(series: Sequence[SeriesData], n_cats: int) -> list[float]:
    """The highest and lowest ends of the stacks of ``series`` in every category."""
    out = []
    for ci in range(n_cats):
        vals = [s.vals[ci] for s in series if ci < len(s.vals)]
        out += [sum(v for v in vals if v > 0), sum(v for v in vals if v < 0)]
    return out


def _by_kind(series: Sequence[SeriesData]) -> dict[str, list[SeriesData]]:
    groups: dict[str, list[SeriesData]] = {}
    for s in series:
        groups.setdefault(s.plot_kind(), []).append(s)
    return groups


def _value_axis(chart: ChartData, series: Sequence[SeriesData], length: float) -> dict[str, Any]:
    """The common scale of all ``series`` on one value axis."""
    groups = _by_kind(series)
    vals: list[float] = []
    for kind, members in groups.items():
        if kind.endswith("Pct"):
            vals += [0.0, 100.0]
        elif kind.endswith("Stacked"):
            vals += _stack_sums(members, len(chart.cats or [""]))
        else:
            vals += [v for s in members for v in s.shown_vals()]
    lo, hi = (min(vals), max(vals)) if vals else (0.0, 1.0)
    if set(groups) != {"line"}:
        lo = min(0.0, lo)
    if groups and all(kind.endswith("Pct") for kind in groups):
        return scale(0.0, 100.0, {"min": 0.0, "max": 100.0}, length=length, label_sz=chart.fsz)
    opts = value_scale_opts(chart)
    return scale(lo, hi, chart.ax.get("v"), length=length, label_sz=chart.fsz, opts=opts)


def _on_axis(chart: ChartData, series: list[SeriesData], length: float) -> ChartData:
    """``chart`` with only ``series``, its value axis fixed to their common scale."""
    kinds = _by_kind(series)
    kind = "colPct" if kinds and all(k.endswith("Pct") for k in kinds) else "col"
    # Points on the edges of the plot (``crossBetween="midCat"``), unless columns need the
    # room: the category labels then go where a line chart has them.
    on_edges = bool((chart.ax.get("v") or {}).get("midCat")) and not any(
        s.plot_kind().startswith("col") for s in chart.series
    )
    if on_edges and kind == "col":
        kind = "line"
    # The 3-D look of columns decides about the headroom of the scale.
    sub = dataclasses.replace(chart, kind=kind, series=series)
    sc = _value_axis(sub, series, length)
    fixed = {**(chart.ax.get("v") or {}), "min": sc["min"], "max": sc["max"], "midCat": on_edges}
    if sc["step"]:
        fixed["major"] = sc["step"]
    sub.ax = {**chart.ax, "v": fixed}
    return sub


def combo_axes(chart: ChartData, length: float) -> tuple[ChartData, ChartData | None]:
    """The series on the primary and on the secondary value axis, as a chart each.

    The value axis of both has fixed bounds, so every renderer draws to the same scale.
    ``length`` is the height the scale is chosen for.
    """
    own = [
        s
        if s.color or (s.fill or {}).get("c")
        else dataclasses.replace(s, color=get_series_color(s, si).name())
        for si, s in enumerate(chart.series)
    ]
    second = [s for s in own if s.secondary]
    primary = _on_axis(chart, [s for s in own if not s.secondary], length)
    return primary, _on_axis(chart, second, length) if second else None


def secondary_axis_width(chart: ChartData) -> float:
    """Width the labels of the secondary value axis take from the plot."""
    shown = any(s.secondary for s in chart.series) and not (chart.ax.get("v2") or {}).get("delete")
    if not shown:
        return 0.0
    look = chart.ax.get("v2") or {}
    if not look.get("fmt"):
        return SECONDARY_AXIS_WIDTH
    # A long number format needs more: as much as the ends of the axis take.
    font = QFont(chart_font())
    font.setPointSizeF(_secondary_size(chart))
    axis = _on_axis(chart, [s for s in chart.series if s.secondary], 200.0)
    percent = axis.kind == "colPct"
    texts = [value_text(axis.ax["v"][end], look, percent=percent) for end in ("min", "max")]
    widest = max(QFontMetricsF(font).horizontalAdvance(text) for text in texts)
    return max(SECONDARY_AXIS_WIDTH, widest + 6.0)


def _secondary_size(chart: ChartData) -> float:
    """Text size of the secondary value axis in points."""
    look, axis = chart.ax.get("v2") or {}, chart.ax.get("v") or {}
    return float(look.get("sz") or axis.get("sz") or chart.fsz)


def draw_combo(
    painter: QPainter,
    primary: ChartData,
    secondary: ChartData | None,
    plot_rect: QRectF,
    dep: tuple[float, float] = (0.0, 0.0),
    bounds: QRectF | None = None,
) -> None:
    """Draw both axis groups as Excel stacks them: areas, then columns, then lines."""
    parts = [part for part in (primary, secondary) if part is not None]
    joined = dataclasses.replace(
        primary, series=[s for part in parts for s in part.series]
    ).joined_plot()
    labels: list[Callable[[], None]] = []
    for part in parts:
        groups = _by_kind(part.series)
        for family in ("area", "col", "line"):
            for kind, series in groups.items():
                if not kind.startswith(family):
                    continue
                sub = dataclasses.replace(part, kind=kind, series=series)
                if joined != (part is secondary, kind):
                    sub.drop_lines = sub.high_low_lines = sub.up_down_bars = False
                if family == "area":
                    inset = not part.ax["v"]["midCat"]
                    draw_areas(painter, sub, plot_rect, inset=inset, later=labels)
                elif family == "col":
                    draw_columns(painter, sub, plot_rect, dep, bounds)
                else:
                    draw_combo_lines(painter, sub, plot_rect, bounds)
    for draw in labels:
        draw()
    for part in parts:
        for kind, series in _by_kind(part.series).items():
            # Areas have their points where lines have them.
            as_kind = "line" if kind == "area" else kind
            draw_analysis(
                painter, dataclasses.replace(part, kind=as_kind, series=series), plot_rect
            )
    if secondary is not None:
        _draw_secondary_labels(painter, secondary, plot_rect)


def draw_combo_lines(
    painter: QPainter, chart: ChartData, plot_rect: QRectF, bounds: QRectF | None = None
) -> None:
    """The line series of a mixed chart, with the marker, width and labels each one has.

    A series that names no marker gets a dot; ``"none"`` draws the line alone.
    """
    painter.save()
    draw_lines(painter, dataclasses.replace(chart, kind="lineMarkers"), plot_rect, bounds)
    painter.restore()


def _draw_secondary_labels(painter: QPainter, chart: ChartData, plot_rect: QRectF) -> None:
    """Label every major unit of the secondary value axis, right of the plot."""
    look = chart.ax.get("v2") or {}
    if look.get("delete"):
        return
    axis = chart.ax["v"]
    sc = scale(axis["min"], axis["max"], axis, length=plot_rect.height(), label_sz=chart.fsz)
    span = (sc["max"] - sc["min"]) or 1.0
    font = painter.font()
    font.setPointSizeF(_secondary_size(chart))
    painter.setFont(font)
    painter.setPen(QPen(resolve_color(look.get("color") or axis.get("color"), "#595959")))
    percent = chart.kind == "colPct"
    for tick in sc["ticks"]:
        y = plot_rect.bottom() - (tick - sc["min"]) / span * plot_rect.height()
        painter.drawText(
            QRectF(QPointF(plot_rect.right() + 3, y - 8), QPointF(plot_rect.right() + 63, y + 8)),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            | int(Qt.TextFlag.TextDontClip),
            value_text(tick, look, percent=percent),
        )
