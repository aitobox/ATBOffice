# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Renderer for Column and Bar charts (Clustered, Stacked, 100% Stacked)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.point_format import label_for
from atboffice.modules.presentation.chart.renderers.common import (
    border_pen,
    draw_label,
    has_no_bar,
    is_moved,
    label_font,
    label_size,
    label_text,
    moved_center,
    point_color,
)
from atboffice.modules.presentation.chart.renderers.extra_kinds import shape_path
from atboffice.modules.presentation.chart.renderers.three_d import (
    Depth,
    Projection,
    bar_share,
    draw_box,
    draw_box_3d,
    is_deep,
    value_scale_opts,
)
from atboffice.modules.presentation.chart.scale import scale

# Label positions (c:dLblPos) on the bar itself rather than past its end.
_INSIDE = ("ctr", "inEnd", "inBase")
#: Pixels between the end of a column and its label, measured in PowerPoint 2010 (#1368).
_LABEL_GAP = 5.0


def _draw_bar_label(
    painter: QPainter,
    fmt: dict[str, Any],
    center: QPointF,
    text: str,
    bounds: QRectF | None,
    default_color: str = "#333333",
) -> None:
    """A label around ``center``, or where a person moved it to from there (#1368)."""
    if bounds is not None and is_moved(fmt):
        size = label_size(label_font(painter, fmt), text.split("\n"))
        center = moved_center(fmt, center, size, bounds)
    draw_label(painter, fmt, center, text, default_color)


def _paint_bar(
    painter: QPainter,
    rect: QRectF,
    col: QColor,
    dep: tuple[float, float],
    shape: str = "box",
    w0: float = 0.0,
    w1: float = 1.0,
    border: dict[str, Any] | None = None,
    plot: QRectF | None = None,
) -> None:
    """A flat bar, a box when the chart is seen in 3-D, or a cone/cylinder/pyramid.

    In perspective the box spans depths ``w0`` to ``w1`` of the plot. ``border`` is the
    outline the file gives a flat bar, which Office cuts off at the edge of ``plot``.
    """
    if border and shape == "box" and dep == (0.0, 0.0):
        painter.save()
        if plot is not None:
            painter.setClipRect(plot, Qt.ClipOperation.IntersectClip)
        painter.fillRect(rect, col)
        painter.setPen(border_pen(border))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        painter.restore()
        return
    if shape != "box":
        painter.setPen(QPen(col.darker(110), 0.5))
        painter.setBrush(QBrush(col))
        painter.drawPath(shape_path(rect, shape))
        return
    if dep == (0.0, 0.0):
        painter.setPen(QPen(col.darker(110), 0.5))
        painter.setBrush(QBrush(col))
        painter.drawRect(rect)
    elif isinstance(dep, Depth) and dep.perspective:
        draw_box(painter, rect, col, dep[0], dep[1], depth=dep, w0=w0, w1=w1)
    else:
        draw_box(painter, rect, col, dep[0], dep[1])


def flat_bar_layout(chart: ChartData, n_bars: int) -> tuple[float, float, float]:
    """How the ``n_bars`` side by side of a category fill its band.

    Returns the share of the band the group takes, then a bar's width and the distance
    from one bar to the next as shares of the group. The bars keep 60% of the band when
    the chart states no ``gap_width``.
    """
    overlap = 0.0 if chart.overlap is None or n_bars < 2 else chart.overlap / 100.0
    group = n_bars - (n_bars - 1) * overlap  # in bar widths
    share = 0.6 if chart.gap_width is None else group / (group + chart.gap_width / 100.0)
    return share, 1.0 / group, (1.0 - overlap) / group


def bar_slot(chart: ChartData, ci: int, n_cats: int) -> int:
    """Slot (0 = top) of category ``ci`` in a bar chart: Office puts the first category
    at the bottom unless the category axis runs maxMin."""
    rev = bool((chart.ax.get("c") or {}).get("rev"))
    return ci if rev else n_cats - 1 - ci


def series_from_bottom(chart: ChartData) -> bool:
    """Whether a clustered bar chart has its first series at the bottom of each category, as
    Office puts it unless the category axis runs maxMin (#1336). Depth rows have no such order."""
    rev = bool(((chart.ax or {}).get("c") or {}).get("rev"))
    return chart.kind == "bar" and not rev and not is_deep(chart)


def series_place(chart: ChartData, si: int, n_series: int) -> int:
    """Place (0 = top or left) of series ``si`` among the bars side by side of a category."""
    return n_series - 1 - si if series_from_bottom(chart) else si


def _draw_order(n_cats: int, n_series: int, deep: bool) -> list[tuple[int, int]]:
    """(category, series) pairs in paint order; depth rows are painted from the back."""
    if deep:
        return [(ci, si) for si in reversed(range(n_series)) for ci in range(n_cats)]
    return [(ci, si) for ci in range(n_cats) for si in range(n_series)]


def _stacked_label(
    painter: QPainter,
    chart: ChartData,
    s: SeriesData,
    ci: int,
    v: float,
    is_pct: bool,
    bar_rect: QRectF,
    bounds: QRectF | None = None,
) -> None:
    """The label in the middle of one stacked segment."""
    fmt = label_for(chart, s, ci) if ci < len(s.vals) else None
    if fmt is None:
        return
    kind = fmt.get("kind") or "value"
    text = f"{v:.1f}%" if is_pct and kind == "value" else label_text(chart, s, ci, v, kind=kind)
    _draw_bar_label(painter, fmt, bar_rect.center(), text, bounds, "#FFFFFF")


def draw_columns(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    dep: tuple[float, float] = (0.0, 0.0),
    bounds: QRectF | None = None,
) -> None:
    """Render Clustered, Stacked, and 100% Stacked Column charts.

    ``dep`` is the 3-D depth offset; ``(0, 0)`` draws flat columns. ``bounds`` is the whole
    chart, which the places of moved labels are measured in.
    """
    cats = chart.cats or [""]
    series = chart.series or []
    n_cats = len(cats)
    n_series = len(series)
    if n_cats == 0 or n_series == 0:
        return

    solid = dep != (0.0, 0.0)
    kind = chart.kind
    is_pct = kind == "colPct"
    is_stacked = kind in ("colStacked", "colPct")

    # Determine value bounds
    if is_pct:
        lo, hi = 0.0, 100.0
    elif is_stacked:
        pos_sums = [0.0] * n_cats
        neg_sums = [0.0] * n_cats
        for s in series:
            for ci in range(n_cats):
                v = s.vals[ci] if ci < len(s.vals) else 0.0
                if v >= 0:
                    pos_sums[ci] += v
                else:
                    neg_sums[ci] += v
        lo = min(0.0, min(neg_sums) if neg_sums else 0.0)
        hi = max(0.0, max(pos_sums) if pos_sums else 1.0)
    else:
        all_vals = [v for s in series for v in s.vals]
        lo = min(0.0, min(all_vals) if all_vals else 0.0)
        hi = max(0.0, max(all_vals) if all_vals else 1.0)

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

    def val_to_y(v: float) -> float:
        ratio = (v - min_v) / val_range
        return plot_rect.bottom() - ratio * plot_rect.height()

    y_zero = val_to_y(0.0)
    slot_w = plot_rect.width() / n_cats
    share, bar_part, step_part = flat_bar_layout(chart, 1 if is_stacked else n_series)
    avail_w = slot_w * share
    cat_pad = (slot_w - avail_w) / 2.0

    if is_stacked:
        for ci in range(n_cats):
            cat_left = plot_rect.left() + ci * slot_w + cat_pad

            total = 0.0
            if is_pct:
                for s in series:
                    v = s.vals[ci] if ci < len(s.vals) else 0.0
                    total += abs(v)
                if total == 0.0:
                    total = 1.0

            cur_pos_y = y_zero
            cur_neg_y = y_zero

            for si, s in enumerate(series):
                if solid and has_no_bar(s, ci):
                    continue
                v = s.vals[ci] if ci < len(s.vals) else 0.0
                col = point_color(s, si, ci)

                if is_pct:
                    pct = (v / total) * 100.0 if total > 0 else 0.0
                    h_px = (abs(pct) / val_range) * plot_rect.height()
                    if v >= 0:
                        bar_rect = QRectF(cat_left, cur_pos_y - h_px, avail_w, h_px)
                        cur_pos_y -= h_px
                    else:
                        bar_rect = QRectF(cat_left, cur_neg_y, avail_w, h_px)
                        cur_neg_y += h_px
                else:
                    h_px = (abs(v) / val_range) * plot_rect.height()
                    if v >= 0:
                        bar_rect = QRectF(cat_left, cur_pos_y - h_px, avail_w, h_px)
                        cur_pos_y -= h_px
                    else:
                        bar_rect = QRectF(cat_left, cur_neg_y, avail_w, h_px)
                        cur_neg_y += h_px

                look = {"border": s.border, "plot": plot_rect}
                _paint_bar(painter, bar_rect, col, dep, chart.bar_shape, **look)
                if bar_rect.height() > 12:
                    _stacked_label(painter, chart, s, ci, v, is_pct, bar_rect, bounds)
        return

    # Clustered: side by side, or one depth row per series for standard 3-D
    deep = solid and is_deep(chart)
    bar_w = avail_w if deep else avail_w * bar_part
    for ci, si in _draw_order(n_cats, n_series, deep):
        s = series[si]
        if solid and has_no_bar(s, ci):
            continue
        cat_left = plot_rect.left() + ci * slot_w + cat_pad
        v = s.vals[ci] if ci < len(s.vals) else 0.0
        col = point_color(s, si, ci)

        bx = cat_left + (0.0 if deep else si * avail_w * step_part)
        y_val = val_to_y(v)
        by = min(y_val, y_zero)
        bh = abs(y_val - y_zero)
        bar_rect = QRectF(bx, by, bar_w, bh)
        if deep and isinstance(dep, Depth) and dep.perspective:
            row = si / n_series
            _paint_bar(painter, bar_rect, col, dep, w0=row, w1=row + 0.75 / n_series)
            front = dep.at(bar_rect.left(), bar_rect.top(), row)
            far = dep.at(bar_rect.right(), bar_rect.bottom(), row)
            bar_rect = QRectF(front, far)
        elif deep:
            row = si / n_series
            bar_rect.translate(dep[0] * row, dep[1] * row)
            depth = 0.75 / n_series
            _paint_bar(painter, bar_rect, col, (dep[0] * depth, dep[1] * depth))
        else:
            look = {"border": s.border, "plot": plot_rect}
            _paint_bar(painter, bar_rect, col, dep, chart.bar_shape, **look)

        fmt = label_for(chart, s, ci) if ci < len(s.vals) else None
        if fmt is not None:
            text = label_text(chart, s, ci, v, kind=fmt.get("kind"))
            center = bar_rect.center()
            if fmt.get("pos") not in _INSIDE:
                half = label_size(label_font(painter, fmt), text.split("\n"))[1] / 2.0
                away = half + _LABEL_GAP
                center.setY(bar_rect.top() - away if v >= 0 else bar_rect.bottom() + away)
            _draw_bar_label(painter, fmt, center, text, bounds)


def draw_bars(
    painter: QPainter,
    chart: ChartData,
    plot_rect: QRectF,
    dep: tuple[float, float] = (0.0, 0.0),
    bounds: QRectF | None = None,
) -> None:
    """Render Clustered, Stacked, and 100% Stacked Bar (Horizontal) charts.

    ``dep`` is the 3-D depth offset; ``(0, 0)`` draws flat bars. ``bounds`` is the whole
    chart, which the places of moved labels are measured in.
    """
    cats = chart.cats or [""]
    series = chart.series or []
    n_cats = len(cats)
    n_series = len(series)
    if n_cats == 0 or n_series == 0:
        return

    solid = dep != (0.0, 0.0)
    kind = chart.kind
    is_pct = kind == "barPct"
    is_stacked = kind in ("barStacked", "barPct")

    if is_pct:
        lo, hi = 0.0, 100.0
    elif is_stacked:
        pos_sums = [0.0] * n_cats
        neg_sums = [0.0] * n_cats
        for s in series:
            for ci in range(n_cats):
                v = s.vals[ci] if ci < len(s.vals) else 0.0
                if v >= 0:
                    pos_sums[ci] += v
                else:
                    neg_sums[ci] += v
        lo = min(0.0, min(neg_sums) if neg_sums else 0.0)
        hi = max(0.0, max(pos_sums) if pos_sums else 1.0)
    else:
        all_vals = [v for s in series for v in s.vals]
        lo = min(0.0, min(all_vals) if all_vals else 0.0)
        hi = max(0.0, max(all_vals) if all_vals else 1.0)

    sc = scale(
        lo,
        hi,
        chart.ax.get("v"),
        length=plot_rect.width(),
        label_sz=chart.fsz,
        opts=value_scale_opts(chart),
    )
    min_v, max_v = sc["min"], sc["max"]
    val_range = max_v - min_v if max_v != min_v else 1.0

    def val_to_x(v: float) -> float:
        ratio = (v - min_v) / val_range
        return plot_rect.left() + ratio * plot_rect.width()

    x_zero = val_to_x(0.0)
    slot_h = plot_rect.height() / n_cats
    share, bar_part, step_part = flat_bar_layout(chart, 1 if is_stacked else n_series)
    avail_h = slot_h * share
    cat_pad = (slot_h - avail_h) / 2.0

    def slot_top(ci: int) -> float:
        return plot_rect.top() + bar_slot(chart, ci, n_cats) * slot_h

    # Bottom categories first: in 3-D a lower bar's top face sits behind the bar above it
    if is_stacked:
        for ci in sorted(range(n_cats), key=lambda i: -bar_slot(chart, i, n_cats)):
            cat_top = slot_top(ci) + cat_pad

            total = 0.0
            if is_pct:
                for s in series:
                    v = s.vals[ci] if ci < len(s.vals) else 0.0
                    total += abs(v)
                if total == 0.0:
                    total = 1.0

            cur_pos_x = x_zero
            cur_neg_x = x_zero

            for si, s in enumerate(series):
                if solid and has_no_bar(s, ci):
                    continue
                v = s.vals[ci] if ci < len(s.vals) else 0.0
                col = point_color(s, si, ci)

                if is_pct:
                    pct = (v / total) * 100.0 if total > 0 else 0.0
                    w_px = (abs(pct) / val_range) * plot_rect.width()
                    if v >= 0:
                        bar_rect = QRectF(cur_pos_x, cat_top, w_px, avail_h)
                        cur_pos_x += w_px
                    else:
                        bar_rect = QRectF(cur_neg_x - w_px, cat_top, w_px, avail_h)
                        cur_neg_x -= w_px
                else:
                    w_px = (abs(v) / val_range) * plot_rect.width()
                    if v >= 0:
                        bar_rect = QRectF(cur_pos_x, cat_top, w_px, avail_h)
                        cur_pos_x += w_px
                    else:
                        bar_rect = QRectF(cur_neg_x - w_px, cat_top, w_px, avail_h)
                        cur_neg_x -= w_px

                _paint_bar(painter, bar_rect, col, dep, border=s.border, plot=plot_rect)
                if bar_rect.width() > 16:
                    _stacked_label(painter, chart, s, ci, v, is_pct, bar_rect, bounds)
        return

    deep = solid and is_deep(chart)
    bar_h = avail_h if deep else avail_h * bar_part
    rev = bool((chart.ax.get("c") or {}).get("rev"))
    for pos, si in _draw_order(n_cats, n_series, deep):
        # Bottom slots first (see above): slot n_cats - 1 - pos holds category pos (or,
        # on a maxMin axis, category n_cats - 1 - pos).
        ci = n_cats - 1 - pos if rev else pos
        s = series[si]
        if solid and has_no_bar(s, ci):
            continue
        cat_top = slot_top(ci) + cat_pad
        v = s.vals[ci] if ci < len(s.vals) else 0.0
        col = point_color(s, si, ci)

        by = cat_top + (0.0 if deep else series_place(chart, si, n_series) * avail_h * step_part)
        x_val = val_to_x(v)
        bx = min(x_val, x_zero)
        bw = abs(x_val - x_zero)
        bar_rect = QRectF(bx, by, bw, bar_h)
        if deep:
            row = si / n_series
            bar_rect.translate(dep[0] * row, dep[1] * row)
            depth = 0.75 / n_series
            _paint_bar(painter, bar_rect, col, (dep[0] * depth, dep[1] * depth))
        else:
            _paint_bar(painter, bar_rect, col, dep, border=s.border, plot=plot_rect)
        fmt = label_for(chart, s, ci) if ci < len(s.vals) else None
        if fmt is not None:
            text = label_text(chart, s, ci, v, kind=fmt.get("kind"))
            center = bar_rect.center()
            if fmt.get("pos") not in _INSIDE:
                # Half the label as it is drawn, in its own font (#1337), and 4 px of space.
                half = label_size(label_font(painter, fmt), text.split("\n"))[0] / 2.0 + 3.0
                center.setX(bar_rect.right() + half if v >= 0 else bar_rect.left() - half)
            _draw_bar_label(painter, fmt, center, text, bounds)


def draw_bars_perspective(
    painter: QPainter,
    chart: ChartData,
    proj: Projection,
    min_v: float,
    max_v: float,
) -> None:
    """Bars of a horizontal 3-D bar chart turned in perspective (#783).

    ``proj`` maps the plot box: ``x`` from ``min_v`` to ``max_v`` across its width,
    one category band per slot down its height and the depth rows along ``z``. The
    boxes are painted farthest first.
    """
    cats = chart.cats or [""]
    series = chart.series or []
    n_cats, n_series = len(cats), len(series)
    if n_cats == 0 or n_series == 0:
        return
    val_range = max_v - min_v if max_v != min_v else 1.0

    def val_x(v: float) -> float:
        return (v - min_v) / val_range * proj.w

    slot_h = proj.h / n_cats
    deep = is_deep(chart)
    stacked = chart.kind in ("barStacked", "barPct")
    avail_h = slot_h * bar_share(chart.view3d, 1 if (deep or stacked) else n_series)
    cat_pad = (slot_h - avail_h) / 2.0
    bar_h = avail_h if (deep or stacked) else avail_h / n_series
    rows = n_series if deep else 1
    row_d = proj.d / rows
    boxes: list[tuple[float, tuple[float, float, float], tuple[float, float, float], QColor]] = []
    for ci in range(n_cats):
        top = bar_slot(chart, ci, n_cats) * slot_h + cat_pad
        total = sum(abs(s.vals[ci]) for s in series if ci < len(s.vals)) or 1.0
        pos = neg = 0.0
        for si, s in enumerate(series):
            if has_no_bar(s, ci):
                continue
            v = s.vals[ci] if ci < len(s.vals) else 0.0
            if chart.kind == "barPct":
                v = v / total * 100.0
            if stacked:
                start = pos if v >= 0 else neg
                end = start + v
                if v >= 0:
                    pos = end
                else:
                    neg = end
            else:
                start, end = 0.0, v
            y0 = top + (0.0 if (deep or stacked) else series_place(chart, si, n_series) * bar_h)
            row = si if deep else 0
            # Office makes the bar as deep as it is thick, centred in its depth row.
            thick = min(bar_h, row_d)
            z0 = row * row_d + (row_d - thick) / 2.0
            x0, x1 = sorted((val_x(start), val_x(end)))
            lo = (x0, y0, z0)
            hi = (x1, y0 + bar_h, z0 + thick)
            centre = ((x0 + x1) / 2.0, y0 + bar_h / 2.0, z0 + thick / 2.0)
            boxes.append((proj.depth_of(centre), lo, hi, point_color(s, si, ci)))
    for _dist, lo, hi, col in sorted(boxes, key=lambda b: -b[0]):
        draw_box_3d(painter, proj, lo, hi, col)
