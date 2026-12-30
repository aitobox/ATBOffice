# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Renderer for Line and Area charts (Standard, Markers, Stacked, 100% Stacked)."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.point_format import label_for
from atboffice.modules.presentation.chart.renderers.common import (
    PX_PER_PT,
    draw_label,
    draw_marker,
    get_series_color,
    label_font,
    label_size,
    label_text,
    smooth_path,
    wrap_text,
)
from atboffice.modules.presentation.chart.renderers.three_d import value_scale_opts
from atboffice.modules.presentation.chart.scale import scale
from atboffice.modules.presentation.chart.series_lines import draw_series_lines


def line_on_edges(chart: ChartData) -> bool:
    """Whether a line chart starts and ends on the plot's edges (``crossBetween="midCat"``).

    Otherwise each point sits in the middle of its category, over its label.
    """
    return chart.kind.startswith("line") and bool((chart.ax.get("v") or {}).get("midCat"))


def line_marker(chart: ChartData, s: SeriesData) -> str:
    """The marker symbol of a line series; "none" without one."""
    own = s.marker.get("sym") if s.marker else None
    return str(own or ("circle" if chart.kind == "lineMarkers" else "none"))


#: Pixels from a point to the side of a label left or right of it, as in Excel.
_LABEL_REACH = 9.0

#: Pixels a moved label that would leave the chart keeps from its frame, as in Excel (#1292).
_LABEL_EDGE = 8.0

#: Share of the chart's width a moved label may have before Office breaks its text, and the
#: margins left and right of the text in it (3 pt each).
_LABEL_SHARE = 0.2
_LABEL_MARGINS = 6.0 * PX_PER_PT


def _is_moved(fmt: dict[str, Any]) -> bool:
    return bool(fmt.get("dx") or fmt.get("dy") or fmt.get("edge"))


def _label_lines(fmt: dict[str, Any], text: str, font: QFont, bounds: QRectF) -> list[str]:
    """The lines of a label: one that a person moved is broken where it gets too wide (#1292)."""
    if not _is_moved(fmt) or fmt.get("nowrap"):
        return text.split("\n")
    width = _LABEL_SHARE * bounds.width() - _LABEL_MARGINS
    metrics = QFontMetricsF(font)
    lines: list[str] = []
    for paragraph in text.split("\n"):
        fits = metrics.horizontalAdvance(paragraph) <= width
        lines += [paragraph] if fits else wrap_text(paragraph, font, width)
    return lines


def _inside(at: float, size: float, low: float, high: float) -> float:
    """The middle ``at`` of a label ``size`` long, moved to keep off the frame it would pass."""
    edge = max(0.0, min(_LABEL_EDGE, (high - low - size) / 2.0))
    return max(low + edge + size / 2.0, min(at, high - edge - size / 2.0))


def _label_center(
    fmt: dict[str, Any], pt: QPointF, size: tuple[float, float], bounds: QRectF
) -> QPointF:
    """Where the label of the point at ``pt`` goes: beside it, or where a person moved it.

    ``dx`` and ``dy`` are shares of the chart, ``bounds``. They count from the place the
    label would have, which Office takes to be right of the point unless the file says
    otherwise (#1194).
    """
    w, h = size
    move = QPointF(
        float(fmt.get("dx") or 0.0) * bounds.width(), float(fmt.get("dy") or 0.0) * bounds.height()
    )
    if fmt.get("edge"):
        return bounds.topLeft() + move + QPointF(w / 2.0, h / 2.0)
    side, above = w / 2.0 + _LABEL_REACH, max(9.0, h / 2.0 + 1.0)
    places = {
        "l": QPointF(-side, 0.0),
        "r": QPointF(side, 0.0),
        "t": QPointF(0.0, -above),
        "b": QPointF(0.0, above),
        "ctr": QPointF(0.0, 0.0),
    }
    pos = str(fmt.get("pos") or "")
    if move.isNull():
        return pt + places.get(pos, QPointF(0.0, -9.0))
    center = pt + places.get(pos, places["r"]) + move
    # Office does not let a moved label leave the chart.
    return QPointF(
        _inside(center.x(), w, bounds.left(), bounds.right()),
        _inside(center.y(), h, bounds.top(), bounds.bottom()),
    )


def draw_lines(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    bounds: QRectF | None = None,
) -> None:
    """Render Line and Line with Markers charts; ``bounds`` is the whole chart's frame."""
    cats = chart.cats or [""]
    series = chart.series or []
    n_cats = len(cats)
    if n_cats == 0 or not series:
        return

    if chart.kind == "lineStacked":
        # Each line sits on the running total of the series before it.
        acc = [0.0] * n_cats
        stacked = []
        for s in series:
            vals = [acc[ci] + (s.vals[ci] if ci < len(s.vals) else 0.0) for ci in range(n_cats)]
            acc = vals
            stacked.append(vals)
    else:
        stacked = [list(s.vals) for s in series]
    all_vals = [
        v
        for s, vals in zip(series, stacked, strict=True)
        for i, v in enumerate(vals)
        if i not in s.gaps
    ]
    lo = min(all_vals) if all_vals else 0.0
    hi = max(all_vals) if all_vals else 1.0
    if chart.kind == "lineStacked":
        lo = min(0.0, lo)

    sc = scale(lo, hi, chart.ax.get("v"), length=plot_rect.height(), label_sz=chart.fsz)
    min_v, max_v = sc["min"], sc["max"]
    val_range = max_v - min_v if max_v != min_v else 1.0

    on_edges = line_on_edges(chart) and n_cats > 1

    def cat_x(ci: int) -> float:
        if on_edges:
            return plot_rect.left() + ci * plot_rect.width() / (n_cats - 1)
        return plot_rect.left() + (ci + 0.5) * plot_rect.width() / n_cats

    def val_y(v: float) -> float:
        ratio = (v - min_v) / val_range
        return plot_rect.bottom() - ratio * plot_rect.height()

    joined = [
        [math.nan if i in s.gaps else v for i, v in enumerate(vals[:n_cats])]
        for s, vals in zip(series, stacked, strict=True)
    ]
    draw_series_lines(painter, chart, plot_rect, joined, cat_x, val_y)
    for si, s in enumerate(series):
        col = get_series_color(s, si)
        spec = s.line or {}
        width = float(spec.get("w") or 2.0)
        round_ends = (Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        pen = QPen(QBrush(col), max(0.75, width), *round_ends)
        painter.setPen(Qt.PenStyle.NoPen if spec.get("type") == "none" else pen)

        pts: dict[int, QPointF] = {}
        runs: list[list[QPointF]] = [[]]
        for ci in range(min(n_cats, len(stacked[si]))):
            if ci not in s.gaps:
                pts[ci] = QPointF(cat_x(ci), val_y(stacked[si][ci]))
                runs[-1].append(pts[ci])
            elif ci not in s.bridged:
                runs.append([])  # the line ends before a blank and starts anew after it

        if not pts:
            continue

        path = QPainterPath()
        for run in filter(None, runs):
            if s.smooth:
                path.addPath(smooth_path(run))
                continue
            path.moveTo(run[0])
            for p in run[1:]:
                path.lineTo(p)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        # Draw markers if lineMarkers or custom marker
        sym = line_marker(chart, s)
        show_marker = sym != "none"
        m_size = PX_PER_PT * (
            max(3.0, min(10.0, float(s.marker.get("size", 6.0) or 6.0)))
            if isinstance(s.marker, dict)
            else 6.0
        )

        if show_marker:
            stroke = None if isinstance(s.marker, dict) else QColor("#FFFFFF")
            for pt in pts.values():
                draw_marker(painter, sym, pt.x(), pt.y(), m_size, col, stroke_col=stroke)

        for ci, pt in pts.items():
            fmt = label_for(chart, s, ci)
            if fmt is not None:
                value = s.vals[ci] if ci < len(s.vals) else 0.0
                text = label_text(chart, s, ci, value, kind=fmt.get("kind"))
                frame = bounds or plot_rect
                font = label_font(painter, fmt)
                lines = _label_lines(fmt, text, font, frame)
                size = label_size(font, lines)
                at = _label_center(fmt, pt, size, frame)
                draw_label(painter, fmt, at, "\n".join(lines))


def _set_area_fill(painter: QPainter, s: SeriesData, col: QColor, outline: float) -> None:
    """Brush and pen of an area; a see-through one has no outline, which would show."""
    fill = QColor(col)
    fill.setAlphaF(s.fill_alpha())
    painter.setPen(QPen(col, outline) if fill.alphaF() >= 1.0 else QPen(Qt.PenStyle.NoPen))
    painter.setBrush(QBrush(fill))


def _draw_area_labels(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    places: list[list[QPointF]],
) -> None:
    """The data labels of areas (#1296): ``places`` has their middles, by series and category.

    A label at an end of the plot stays centred on its point, as in Office, so half of it
    is outside.
    """
    for s, middles in zip(chart.series, places, strict=True):
        for ci, middle in enumerate(middles[: len(s.vals)]):
            fmt = label_for(chart, s, ci)
            if fmt is None:
                continue
            at = QPointF(
                min(max(middle.x(), plot_rect.left()), plot_rect.right()),
                min(max(middle.y(), plot_rect.top()), plot_rect.bottom()),
            )
            draw_label(painter, fmt, at, label_text(chart, s, ci, s.vals[ci], kind=fmt.get("kind")))


def draw_areas(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    *,
    inset: bool = False,
    later: list[Callable[[], None]] | None = None,
) -> None:
    """Render Standard, Stacked, and 100% Stacked Area charts.

    Areas are solid unless the file gives their fill an alpha. In a combo chart they are
    ``inset`` where columns or lines have their points: in the middle of each category
    instead of from edge to edge of the plot. What draws the labels goes to ``later``, if
    given: the columns and lines of a combo chart are painted over the areas.
    """
    cats = chart.cats or [""]
    series = chart.series or []
    n_cats = len(cats)
    if n_cats == 0 or not series:
        return

    is_pct = chart.kind == "areaPct"
    is_stacked = chart.kind in ("areaStacked", "areaPct")

    if is_pct:
        lo, hi = 0.0, 100.0
    elif is_stacked:
        pos_sums = [0.0] * n_cats
        for s in series:
            for ci in range(n_cats):
                v = s.vals[ci] if ci < len(s.vals) else 0.0
                if v > 0:
                    pos_sums[ci] += v
        lo, hi = 0.0, max(pos_sums) if pos_sums else 1.0
    else:
        all_vals = [v for s in series for v in s.vals]
        lo = min(0.0, min(all_vals) if all_vals else 0.0)
        hi = max(all_vals) if all_vals else 1.0

    sc = scale(
        lo,
        hi,
        chart.ax.get("v"),
        length=plot_rect.height(),
        label_sz=chart.fsz,
        opts=value_scale_opts(chart),
    )
    min_v, max_v = sc["min"], sc["max"]
    val_range = max_v - min_v if max_v != min_v else 1.0

    slot_w = plot_rect.width() / max(1, n_cats - 1 if n_cats > 1 else 1)

    def cat_x(ci: int) -> float:
        if inset:
            return plot_rect.left() + (ci + 0.5) * plot_rect.width() / n_cats
        if n_cats <= 1:
            return plot_rect.center().x()
        return plot_rect.left() + ci * slot_w

    def val_y(v: float) -> float:
        ratio = (v - min_v) / val_range
        return plot_rect.bottom() - ratio * plot_rect.height()

    baseline_y = val_y(0.0)
    label_places: list[list[QPointF]] = []

    if is_stacked:
        totals = [0.0] * n_cats
        if is_pct:
            for s in series:
                for ci in range(n_cats):
                    totals[ci] += abs(s.vals[ci] if ci < len(s.vals) else 0.0)
            totals = [t if t > 0 else 1.0 for t in totals]

        accum_y = [baseline_y] * n_cats
        for si, s in enumerate(series):
            col = get_series_color(s, si)
            new_y: list[float] = []
            for ci in range(n_cats):
                v = s.vals[ci] if ci < len(s.vals) else 0.0
                val_norm = (v / totals[ci]) * 100.0 if is_pct else v
                h_px = (val_norm / val_range) * plot_rect.height()
                new_y.append(accum_y[ci] - h_px)

            # Build polygon between accum_y and new_y
            path = QPainterPath()
            path.moveTo(cat_x(0), accum_y[0])
            for ci in range(n_cats):
                path.lineTo(cat_x(ci), new_y[ci])
            for ci in reversed(range(n_cats)):
                path.lineTo(cat_x(ci), accum_y[ci])
            path.closeSubpath()

            _set_area_fill(painter, s, col, 1.0)
            painter.drawPath(path)

            label_places.append(
                [QPointF(cat_x(ci), (accum_y[ci] + new_y[ci]) / 2.0) for ci in range(n_cats)]
            )
            accum_y = new_y
    else:
        for si, s in enumerate(series):
            col = get_series_color(s, si)
            pts: list[QPointF] = []
            for ci in range(n_cats):
                v = s.vals[ci] if ci < len(s.vals) else 0.0
                pts.append(QPointF(cat_x(ci), val_y(v)))

            path = QPainterPath()
            path.moveTo(cat_x(0), baseline_y)
            for pt in pts:
                path.lineTo(pt)
            path.lineTo(cat_x(n_cats - 1), baseline_y)
            path.closeSubpath()

            _set_area_fill(painter, s, col, 1.5)
            painter.drawPath(path)
            label_places.append(pts)

    # Last, so that no area covers the labels of the one before it.
    if later is None:
        _draw_area_labels(painter, chart, plot_rect, label_places)
    else:
        later.append(lambda: _draw_area_labels(painter, chart, plot_rect, label_places))
