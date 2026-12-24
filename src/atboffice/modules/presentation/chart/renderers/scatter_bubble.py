# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Renderer for XY (Scatter) and Bubble charts."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.renderers.common import (
    AUTO_MARKER_PX,
    draw_marker,
    get_series_color,
    smooth_path,
)
from atboffice.modules.presentation.chart.scale import scale

# Office's automatic marker symbols, in series order.
AUTO_MARKERS: tuple[str, ...] = ("diamond", "square", "triangle", "x", "star", "circle", "plus")


def scatter_marker(s: Any, index: int) -> str:
    """The marker symbol a scatter series draws: its own, else Office's automatic one."""
    sym = s.marker.get("sym") if getattr(s, "marker", None) else None
    return str(sym or AUTO_MARKERS[index % len(AUTO_MARKERS)])


def series_xs(s: Any) -> list[float]:
    """X values of a series; points without X values are plotted at 1, 2, 3, ..."""
    return list(s.xs) or [float(i + 1) for i in range(len(s.vals))]


def xy_scales(chart: ChartData, plot_rect: QRectF) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Office automatic X and Y value-axis scales of a scatter or bubble chart."""
    all_xs = [x for s in chart.series or [] for x in series_xs(s)]
    all_ys = [y for s in chart.series or [] for y in s.vals]
    if not all_xs or not all_ys:
        return None
    sc_x = scale(
        min(all_xs),
        max(all_xs),
        chart.ax.get("c"),
        length=plot_rect.width(),
        label_sz=chart.fsz,
        opts={"horizontal": True},
    )
    sc_y = scale(
        min(all_ys),
        max(all_ys),
        chart.ax.get("v"),
        length=plot_rect.height(),
        label_sz=chart.fsz,
    )
    return sc_x, sc_y


def draw_scatter_bubble(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
) -> None:
    """Render Scatter and Bubble charts."""
    series = chart.series or []
    if not series:
        return

    is_bubble = chart.kind == "bubble"
    scales = xy_scales(chart, plot_rect)
    if scales is None:
        return
    sc_x, sc_y = scales
    all_sizes = [z for s in series for z in (s.sizes or [])] if is_bubble else []

    min_x, max_x = sc_x["min"], sc_x["max"]
    min_y, max_y = sc_y["min"], sc_y["max"]
    span_x = max_x - min_x if max_x != min_x else 1.0
    span_y = max_y - min_y if max_y != min_y else 1.0

    max_size = max(all_sizes) if all_sizes else 1.0
    if max_size <= 0:
        max_size = 1.0

    def pt_to_canvas(x: float, y: float) -> QPointF:
        cx = plot_rect.left() + ((x - min_x) / span_x) * plot_rect.width()
        cy = plot_rect.bottom() - ((y - min_y) / span_y) * plot_rect.height()
        return QPointF(cx, cy)

    for si, s in enumerate(series):
        col = get_series_color(s, si)
        xs = series_xs(s)

        pts = [pt_to_canvas(x, y) for x, y in zip(xs, s.vals, strict=False)]

        if is_bubble:
            bubble_col = QColor(col)
            bubble_col.setAlphaF(0.6)
            painter.setPen(QPen(col, 1.0))
            painter.setBrush(QBrush(bubble_col))

            for pi, pt in enumerate(pts):
                raw_sz = s.sizes[pi] if s.sizes and pi < len(s.sizes) else 1.0
                r = max(3.0, (raw_sz / max_size) * 24.0)
                painter.drawEllipse(pt, r, r)
        else:
            # Connect line if configured
            if s.line and s.line.get("type") != "none":
                painter.setPen(QPen(col, 1.5))
                if s.smooth:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(smooth_path(pts))
                else:
                    for pi in range(len(pts) - 1):
                        painter.drawLine(pts[pi], pts[pi + 1])

            sym = scatter_marker(s, si)
            for pt in pts:
                draw_marker(
                    painter, sym, pt.x(), pt.y(), AUTO_MARKER_PX, col, stroke_col=QColor("#FFFFFF")
                )
