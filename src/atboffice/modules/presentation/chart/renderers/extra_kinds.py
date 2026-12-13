# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Stock, surface (contour), column-line combo and cone/cylinder/pyramid columns.

Chart Wizard types Excel 2003 offers beyond the basic ones (issue 607, L37).
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.renderers.common import draw_marker, get_series_color
from atboffice.modules.presentation.chart.scale import scale

# Column shapes of the 3-D column subtypes.
BAR_SHAPES = ("box", "cylinder", "cone", "pyramid")


def shape_path(rect: QRectF, shape: str) -> QPainterPath:
    """Outline of one column drawn as a box, cylinder, cone or pyramid."""
    path = QPainterPath()
    if shape in ("cone", "pyramid"):
        apex = QPointF(rect.center().x(), rect.top())
        path.addPolygon(QPolygonF([rect.bottomLeft(), apex, rect.bottomRight()]))
        path.closeSubpath()
    elif shape == "cylinder":
        cap = min(rect.width() * 0.3, rect.height() / 2)
        path.addRoundedRect(rect, rect.width() / 2, cap / 2)
    else:
        path.addRect(rect)
    return path


def _value_scale(chart: ChartData, vals: list[float], height: float) -> tuple[float, float]:
    lo = min(vals) if vals else 0.0
    hi = max(vals) if vals else 1.0
    sc = scale(lo, hi, chart.ax.get("v"), length=height, label_sz=chart.fsz)
    return float(sc["min"]), float(sc["max"])


def _cat_x(plot_rect: QRectF, n_cats: int, ci: int) -> float:
    slot = plot_rect.width() / max(1, n_cats)
    return plot_rect.left() + slot * (ci + 0.5)


def draw_stock(painter: QPainter, chart: ChartData, plot_rect: QRectF) -> None:
    """High-Low-Close: a line from the low to the high value, a tick at the close.

    Series order is Excel's: high, low, close (extra series are ignored).
    """
    series = chart.series[:3]
    n_cats = len(chart.cats or [])
    if len(series) < 2 or n_cats == 0:
        return
    vals = [v for s in series for v in s.vals]
    lo, hi = _value_scale(chart, vals, plot_rect.height())
    span = (hi - lo) or 1.0

    def y(v: float) -> float:
        return plot_rect.bottom() - (v - lo) / span * plot_rect.height()

    tick = max(3.0, plot_rect.width() / max(1, n_cats) * 0.15)
    painter.setPen(QPen(get_series_color(series[0], 0), 1.5))
    for ci in range(n_cats):
        points = [s.vals[ci] for s in series[:2] if ci < len(s.vals)]
        if len(points) < 2:
            continue
        x = _cat_x(plot_rect, n_cats, ci)
        painter.drawLine(QPointF(x, y(max(points))), QPointF(x, y(min(points))))
        if len(series) > 2 and ci < len(series[2].vals):
            close = y(series[2].vals[ci])
            painter.drawLine(QPointF(x, close), QPointF(x + tick, close))


def draw_surface(painter: QPainter, chart: ChartData, plot_rect: QRectF) -> None:
    """2-D surface (contour) view: each category x series cell shaded by its value band."""
    series = chart.series
    n_cats = len(chart.cats or [])
    if not series or n_cats == 0:
        return
    vals = [v for s in series for v in s.vals]
    lo, hi = _value_scale(chart, vals, plot_rect.height())
    span = (hi - lo) or 1.0
    bands = 5
    cell_w = plot_rect.width() / n_cats
    cell_h = plot_rect.height() / len(series)
    base = QColor(chart.series[0].color or "#4472C4")
    painter.setPen(Qt.PenStyle.NoPen)
    for si, s in enumerate(series):
        for ci in range(n_cats):
            v = s.vals[ci] if ci < len(s.vals) else lo
            band = min(bands - 1, int((v - lo) / span * bands))
            col = QColor(base).lighter(100 + (bands - 1 - band) * 25)
            painter.setBrush(QBrush(col))
            painter.drawRect(
                QRectF(
                    plot_rect.left() + ci * cell_w,
                    plot_rect.bottom() - (si + 1) * cell_h,
                    cell_w,
                    cell_h,
                )
            )


def draw_combo_lines(painter: QPainter, chart: ChartData, plot_rect: QRectF) -> None:
    """Series marked ``secondary`` drawn as lines over the columns, on their own scale.

    The secondary value axis is labelled on the right edge of the plot area.
    """
    lines = [(si, s) for si, s in enumerate(chart.series) if s.secondary]
    n_cats = len(chart.cats or [])
    if not lines or n_cats == 0:
        return
    vals = [v for _si, s in lines for v in s.vals]
    lo, hi = _value_scale(chart, vals, plot_rect.height())
    span = (hi - lo) or 1.0
    for si, s in lines:
        col = get_series_color(s, si)
        painter.setPen(QPen(col, 2.0))
        pts = [
            QPointF(
                _cat_x(plot_rect, n_cats, ci),
                plot_rect.bottom() - (v - lo) / span * plot_rect.height(),
            )
            for ci, v in enumerate(s.vals[:n_cats])
        ]
        for a, b in zip(pts, pts[1:], strict=False):
            painter.drawLine(a, b)
        for p in pts:
            draw_marker(painter, "circle", p.x(), p.y(), 5.0, col)
    painter.setPen(QPen(QColor("#595959")))
    for frac in (0.0, 0.5, 1.0):
        v = lo + span * frac
        y = plot_rect.bottom() - frac * plot_rect.height()
        painter.drawText(
            QRectF(plot_rect.right() + 3, y - 8, 60, 16),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            f"{v:g}",
        )
