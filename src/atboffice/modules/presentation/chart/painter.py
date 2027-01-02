# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Orchestrating ChartPainter coordinating title, legend, axes, and type renderers."""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import partial
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

from atboffice.drawing.dml_painter import build_gradient_brush
from atboffice.modules.presentation.chart.analysis import draw_analysis
from atboffice.modules.presentation.chart.axis_titles import draw_axis_titles
from atboffice.modules.presentation.chart.blanks import with_gaps
from atboffice.modules.presentation.chart.box_layout import place_box
from atboffice.modules.presentation.chart.box_shadow import paint_shadow
from atboffice.modules.presentation.chart.category_groups import draw_rows, plan_rows
from atboffice.modules.presentation.chart.date_axis import on_date_axis
from atboffice.modules.presentation.chart.date_labels import (
    SIN_45,
    draw_turned_dates,
    turned_height,
    turns_date_labels,
)
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.picture_fill import is_picture, paint_picture_fill
from atboffice.modules.presentation.chart.renderers import (
    draw_areas,
    draw_bars,
    draw_columns,
    draw_legend,
    draw_lines,
    draw_pie_doughnut,
    draw_radar,
    draw_scatter_bubble,
    get_series_color,
    resolve_color,
    slice_color,
    wrap_text,
)
from atboffice.modules.presentation.chart.renderers.bar_column import (
    bar_slot,
    draw_bars_perspective,
    series_from_bottom,
)
from atboffice.modules.presentation.chart.renderers.combo import (
    combo_axes,
    draw_combo,
    secondary_axis_width,
)
from atboffice.modules.presentation.chart.renderers.common import (
    LINE_KEY,
    PX_PER_PT,
    LegendItem,
    border_pen,
    chart_font,
)
from atboffice.modules.presentation.chart.renderers.deep_areas import (
    draw_deep_areas,
    draws_deep_areas,
)
from atboffice.modules.presentation.chart.renderers.deep_columns import (
    draw_deep_columns,
    draws_deep_columns,
)
from atboffice.modules.presentation.chart.renderers.extra_kinds import (
    draw_stock,
    draw_surface,
)
from atboffice.modules.presentation.chart.renderers.line_area import line_marker, line_on_edges
from atboffice.modules.presentation.chart.renderers.pie_doughnut import PIE_SHARE
from atboffice.modules.presentation.chart.renderers.radar import radar_marker
from atboffice.modules.presentation.chart.renderers.scatter_bubble import scatter_marker, xy_scales
from atboffice.modules.presentation.chart.renderers.three_d import (
    Projection,
    as_depth,
    depth_grid_segments,
    depth_offset,
    draw_walls,
    is_3d_bar,
    is_deep,
    shrink_for_depth,
    uses_true_perspective,
    value_scale_opts,
    with_perspective,
)
from atboffice.modules.presentation.chart.scale import scale
from atboffice.modules.presentation.chart.title_effects import paint_title
from atboffice.modules.presentation.chart.upright_labels import (
    GAP,
    draw_upright,
    stands_labels,
    upright_height,
)
from atboffice.modules.presentation.chart.user_shapes import paint_user_shapes, plot_place
from atboffice.modules.presentation.chart.value_format import source_format, value_text
from atboffice.modules.presentation.chart.wrapped_labels import LEVEL, WRAPPED, wrapped_height


def _fill_brush_for_spec(spec: dict[str, Any] | None, rect: QRectF) -> QBrush:
    """Build a QBrush from a solid or gradient chart background spec."""
    if not spec or spec.get("t") == "none" or is_picture(spec):
        return QBrush(Qt.BrushStyle.NoBrush)
    if spec.get("t") == "grad" and spec.get("stops"):
        stops = [
            (float(s[0]), str(s[1]), float(s[2]) if len(s) > 2 else 1.0)
            for s in spec["stops"]
            if isinstance(s, (list, tuple)) and len(s) >= 2
        ]
        ftr = spec.get("fill_to_rect")
        fill_to_rect = (
            (float(ftr[0]), float(ftr[1]), float(ftr[2]), float(ftr[3]))
            if isinstance(ftr, (list, tuple)) and len(ftr) == 4
            else None
        )
        return build_gradient_brush(
            stops,
            rect,
            angle=float(spec.get("ang", 90.0)),
            grad_type=str(spec.get("path", "lin") or "lin"),
            fill_to_rect=fill_to_rect,
        )
    return QBrush(resolve_color(spec, "#FFFFFF"))


def _area_pen(border: dict[str, Any]) -> QPen:
    """Pen for the outline of the chart area or the plot area; a hairline is a pixel wide."""
    width = max(1.0, float(border.get("w") or 0.0) * PX_PER_PT)
    if border.get("dash"):
        return border_pen({**border, "w": width / PX_PER_PT}, join="miter")
    return QPen(resolve_color(border.get("c"), "#D9D9D9"), width)


def _is_dark_bg(spec: dict[str, Any] | None) -> bool:
    """Return True when the chart background fill is dark enough to need light text."""
    if not spec or spec.get("t") == "none" or is_picture(spec):
        return False
    col: QColor | None = None
    if spec.get("t") == "grad" and spec.get("stops"):
        first = spec["stops"][0]
        if isinstance(first, (list, tuple)) and len(first) >= 2:
            col = resolve_color(str(first[1]), "#FFFFFF")
    else:
        col = resolve_color(spec, "#FFFFFF")
    if col is None or not col.isValid() or col.alphaF() < 0.25:
        return False
    lum = (0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()) / 255.0
    return lum < 0.45


def _paint_box(
    painter: QPainter,
    bg: dict[str, Any] | None,
    border: dict[str, Any] | None,
    shadow: dict[str, Any] | None,
    inside: QRectF,
    rect: QRectF,
) -> None:
    """Paint the box a file gives a title or a legend (#1234).

    Its shadow, if it is filled, ends at the edge of the chart ``inside``.
    """
    if shadow and bg and bg.get("t") != "none":
        painter.save()
        painter.setClipRect(inside, Qt.ClipOperation.IntersectClip)
        paint_shadow(painter, shadow, rect, PX_PER_PT)
        painter.restore()
    painter.save()
    painter.setBrush(_fill_brush_for_spec(bg, rect))
    if border and border.get("t") != "none":
        width = float(border.get("w") or 0.75) * PX_PER_PT
        if border.get("dash"):
            painter.setPen(border_pen(border, join="miter"))
        else:
            painter.setPen(QPen(resolve_color(border, "#000000"), width))
    else:
        painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRect(rect)
    painter.restore()


def _paint_title_text(
    painter: QPainter,
    title_tx: dict[str, Any],
    lines: list[str],
    font: QFont,
    rect: QRectF,
    color: QColor,
) -> None:
    """Paint the ``lines`` of a title in the middle of ``rect``, with its effects."""
    painter.setFont(font)
    painter.setPen(QPen(color))
    shadow = title_tx.get("shadow")
    if effects := title_tx.get("effects"):
        paint_title(painter, lines, font, rect, color.name(), effects, PX_PER_PT)
        shadow, lines = None, []
    if isinstance(shadow, dict):
        # The title's drop shadow, offset in points like the text (#772)
        shade = QColor(str(shadow.get("color", "#000000")))
        shade.setAlphaF(max(0.0, min(1.0, float(shadow.get("alpha", 0.4)))))
        painter.setPen(QPen(shade))
        painter.drawText(
            rect.translated(float(shadow.get("dx", 0)), float(shadow.get("dy", 0))),
            int(Qt.AlignmentFlag.AlignCenter),
            "\n".join(lines),
        )
        painter.setPen(QPen(color))
    painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "\n".join(lines))


def _axis_font(chart: ChartData, key: str) -> QFont:
    """Label font of an axis: the size the file gives it, else the chart's."""
    font = chart_font()
    own = (chart.ax.get(key) or {}).get("sz")
    font.setPointSizeF(float(own) if own else chart.fsz)
    return font


def _wall_color(spec: dict[str, Any] | None) -> QColor | None:
    """Fill of a 3-D wall or floor; None draws only its outline."""
    if not spec or spec.get("t") == "none" or not spec.get("c"):
        return None
    return resolve_color(spec["c"], "#FFFFFF")


def _label_step(widths: list[float], slot: float) -> int:
    """Smallest ``k`` for which every ``k``-th label clears the next one drawn."""
    for step in range(1, len(widths)):
        shown = widths[::step]
        if all((a + b) / 2.0 <= slot * step for a, b in zip(shown, shown[1:], strict=False)):
            return step
    return max(1, len(widths))


def _tick_label_step(
    axis: dict[str, Any], texts: list[str], fm: QFontMetricsF, length: float
) -> int:
    """Every how many ticks of a horizontal value axis are labelled.

    The ticks are chosen for plain numbers; those in a longer format may need more room.
    """
    if not axis.get("fmt") or len(texts) < 2:
        return 1
    widths = [fm.horizontalAdvance(text) + 4.0 for text in texts]
    return _label_step(widths, length / (len(texts) - 1))


def _label_gap(room: float, excel: float) -> float:
    """Pixels between an axis and its labels: as wide as ``excel`` where there is ``room``."""
    return max(4.0, min(excel, room))


#: Radius of a chart area's round corners in pixels, whatever its size (Excel 2010, #1262).
_FRAME_RADIUS = 12.0
#: Charts whose plot area is the box between their axes, which its outline goes round.
_FRAMED_KINDS = frozenset(
    {
        *("col", "colStacked", "colPct", "bar", "barStacked", "barPct"),
        *("line", "lineMarkers", "lineStacked", "area", "areaStacked", "areaPct"),
        *("scatter", "bubble", "stock", "combo"),
    }
)
#: Pixels between the text of a title and the edge of its box.
_TITLE_BOX_PAD = 5.0
#: Pixels between the edge of a turned bar chart and its title or legend.
_TURNED_PAD = 6.0
#: The least room, in pixels, between the plot area and the title or the frame of a chart.
_PLOT_GAP = 6.0


def _row_label_step(height: float, spacing: float) -> int:
    """Show every ``k``-th of the labels stacked ``spacing`` apart.

    Excel leaves some room between two labels: 16px high ones every 8px show as
    1, 4, 7... rather than touching at 1, 3, 5... (#969)
    """
    return max(1, math.ceil(height * 1.1 / max(spacing, 1e-6)))


class ChartPainter:
    """Renders 17 DrawingML chart types into any QPainter device."""

    @classmethod
    def paint_chart_in_points(cls, painter: QPainter, chart: ChartData, bounds: QRectF) -> None:
        """Paint a chart where one unit of ``painter`` is a point, as on slides and pages.

        ``paint_chart`` lays out in pixels, 4/3 to the point, so its text would come out a
        third too large there.
        """
        painter.save()
        try:
            painter.translate(bounds.topLeft())
            painter.scale(1.0 / PX_PER_PT, 1.0 / PX_PER_PT)
            size = bounds.size() * PX_PER_PT
            cls.paint_chart(painter, chart, QRectF(0.0, 0.0, size.width(), size.height()))
        finally:
            painter.restore()

    @classmethod
    def paint_chart(
        cls,
        painter: QPainter,
        chart: ChartData,
        bounds: QRectF,
    ) -> None:
        """Main entry point to paint a DrawingML chart inside bounds."""
        if bounds.width() < 20 or bounds.height() < 20:
            return
        chart = with_gaps(on_date_axis(chart))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # 1. Background & Border
        radius = 0.0
        if chart.rounded_corners:
            radius = min(_FRAME_RADIUS, bounds.width() / 4.0, bounds.height() / 4.0)
        if chart.bg and is_picture(chart.bg):
            painter.save()
            if radius:
                frame = QPainterPath()
                frame.addRoundedRect(bounds, radius, radius)
                painter.setClipPath(frame, Qt.ClipOperation.IntersectClip)
            paint_picture_fill(painter, chart.bg, bounds)
            painter.restore()
        painter.setBrush(_fill_brush_for_spec(chart.bg, bounds))

        if chart.border and chart.border.get("t") != "none":
            painter.setPen(_area_pen(chart.border))
        else:
            painter.setPen(Qt.PenStyle.NoPen)

        if radius:
            painter.drawRoundedRect(bounds, radius, radius)
        else:
            painter.drawRect(bounds)

        dark_bg = _is_dark_bg(chart.bg)
        # Text without a colour of its own is the theme's Text 1: black on white (#1027).
        default_text_hex = "#E5E5E5" if dark_bg else "#000000"

        # 2. Inset padding
        pad = max(_PLOT_GAP, min(bounds.width(), bounds.height()) * 0.04)
        perspective_bars = uses_true_perspective(chart)
        # Excel keeps the title and legend of a turned chart close to the chart's edges
        # and gives the room to the plot (#1027).
        pad_y = min(pad, _TURNED_PAD) if perspective_bars else pad
        rem_rect = bounds.adjusted(pad, pad_y, -pad, -pad_y)

        # A title and a legend placed by hand may lie on the plot: they are painted after it.
        on_plot: list[Callable[[], None]] = []

        # 3. Title
        base_fsz = max(1.0, float(chart.fsz) if chart.fsz else 10.0)
        if chart.title:
            title_font = chart_font()
            title_sz = chart.title_size()
            if not chart.fsz_own and "sz" not in chart.title_tx:
                # The default size would take up much of a small chart.
                title_sz = min(title_sz, max(base_fsz, bounds.height() * 0.1))
            title_font.setPointSizeF(title_sz)
            title_font.setBold(bool(chart.title_tx.get("b", True)))
            title_font.setUnderline(bool(chart.title_tx.get("u", False)))
            painter.setFont(title_font)

            fm = QFontMetricsF(title_font)
            lines = wrap_text(str(chart.title), title_font, rem_rect.width() * 0.9)
            th = len(lines) * fm.lineSpacing()

            boxed = bool(chart.title_bg or chart.title_border)
            untitled = QRectF(rem_rect)
            if boxed:
                rem_rect.setTop(rem_rect.top() + _TITLE_BOX_PAD)
            wide = max((fm.horizontalAdvance(line) for line in lines), default=0.0)
            box = QRectF(0.0, 0.0, wide + 2 * _TITLE_BOX_PAD, th + 2 * _TITLE_BOX_PAD)
            box.moveCenter(QPointF(rem_rect.center().x(), rem_rect.top() + th / 2.0))
            if chart.title_layout:
                box = place_box(chart.title_layout, box, bounds, sized=False)

            title_color = resolve_color(chart.title_tx.get("color"), default_text_hex)
            title_rect = QRectF(rem_rect.left(), rem_rect.top(), rem_rect.width(), th)
            if chart.title_layout:
                title_rect.moveCenter(box.center())

            def paint_title_box(box: QRectF = box, title_rect: QRectF = title_rect) -> None:
                if boxed:
                    _paint_box(
                        painter, chart.title_bg, chart.title_border, chart.title_shadow, bounds, box
                    )
                _paint_title_text(
                    painter, chart.title_tx, lines, title_font, title_rect, title_color
                )

            if chart.title_layout:
                on_plot.append(paint_title_box)
            else:
                paint_title_box()

            rem_rect.setTop(rem_rect.top() + th + _PLOT_GAP + (pad - pad_y))
            if boxed:
                rem_rect.setTop(rem_rect.top() + _TITLE_BOX_PAD)
            if chart.title_layout and chart.title_layout.get("overlay"):
                rem_rect = untitled

        # 4. Legend items
        legend_items: list[LegendItem] = []
        cats = [str(c) if c is not None else "" for c in (chart.cats or [])]
        if chart.kind in ("pie", "doughnut"):
            # Slices are the categories
            for ci, cat in enumerate(cats):
                legend_items.append((cat, slice_color(chart, ci)))
        else:
            for si, s in enumerate(chart.series):
                s_name = str(s.name) if s.name is not None else f"Series {si + 1}"
                col = get_series_color(s, si)
                as_kind = s.plot_kind() if chart.kind == "combo" else chart.kind
                if chart.kind.startswith("line") or (
                    chart.kind == "combo" and s.plot_kind() == "line"
                ):
                    legend_items.append((s_name, col, LINE_KEY + line_marker(chart, s)))
                elif chart.kind in ("radar", "radarMarkers"):
                    legend_items.append((s_name, col, LINE_KEY + radar_marker(chart, s)))
                elif chart.kind == "scatter":
                    # A scatter legend shows the series' marker, as PowerPoint does.
                    legend_items.append((s_name, col, scatter_marker(s, si)))
                elif s.border and as_kind.startswith(("col", "bar")):
                    legend_items.append((s_name, col, "", s.border))
                else:
                    legend_items.append((s_name, col))

        stacked = ("colStacked", "colPct", "areaStacked", "areaPct")
        upwards = chart.kind in stacked or series_from_bottom(chart)
        if upwards and chart.legend in ("r", "l", "tr"):
            # Beside the plot the entries stand as the parts of the columns do (#1309), those
            # of the areas (#1323) and the bars of a category (#1336).
            legend_items.reverse()

        leg_text_col = resolve_color((chart.ax or {}).get("legendColor"), default_text_hex)
        legend_place = chart.legend_layout
        beside_legend = draw_legend(
            painter,
            legend_items,
            chart.legend,
            rem_rect,
            font_size=float((chart.ax or {}).get("legendSize") or base_fsz),
            text_color=leg_text_col,
            paint_box=partial(
                _paint_box,
                painter,
                chart.legend_bg,
                chart.legend_border,
                chart.legend_shadow,
                bounds,
            )
            if chart.legend_bg or chart.legend_border
            else None,
            place=(lambda box: place_box(legend_place, box, bounds)) if legend_place else None,
            on_plot=on_plot,
        )
        overlaid = bool(legend_place and legend_place.get("overlay"))
        plot_area = rem_rect if overlaid else beside_legend

        plot_area = draw_axis_titles(painter, chart, plot_area, default_text_hex)

        # 5. Gridlines & Axes for Cartesian types
        kind = chart.kind
        cartesian_col_line = (
            "col",
            "colStacked",
            "colPct",
            "line",
            "lineMarkers",
            "lineStacked",
            "area",
            "areaStacked",
            "areaPct",
        )
        dep = (0.0, 0.0)
        table_area: QRectF | None = None
        if chart.data_table and kind in cartesian_col_line and chart.series:
            # Data table under the plot: one row per series.
            t_font = chart_font()
            t_font.setPointSizeF(max(7.0, chart.fsz * 0.8))
            row_h = QFontMetricsF(t_font).height() + 4.0
            table_h = min(plot_area.height() * 0.45, row_h * len(chart.series))
            table_area = QRectF(
                plot_area.left(), plot_area.bottom() - table_h, plot_area.width(), table_h
            )
            plot_area = QRectF(
                plot_area.left(), plot_area.top(), plot_area.width(), plot_area.height() - table_h
            )
        deep_columns, deep_areas = draws_deep_columns(chart), draws_deep_areas(chart)
        if deep_columns:
            plot_rect = cls._draw_deep_column_chart(painter, chart, plot_area)
        elif deep_areas:
            plot_rect = cls._draw_deep_area_chart(painter, chart, plot_area)
        elif perspective_bars:
            plot_rect = cls._draw_perspective_bar_chart(painter, chart, plot_area)
        elif kind in cartesian_col_line:
            plot_rect, dep = cls._draw_cartesian_axes_and_grid(
                painter, chart, plot_area, is_bar=False
            )
        elif kind in ("bar", "barStacked", "barPct"):
            plot_rect, dep = cls._draw_cartesian_axes_and_grid(
                painter, chart, plot_area, is_bar=True
            )
        elif kind in ("scatter", "bubble"):
            plot_rect = cls._draw_xy_axes_and_grid(painter, chart, plot_area)
        elif kind == "combo":
            # The axes belong to the primary series; secondary ones have their own scale.
            plot_area = plot_area.adjusted(0, 0, -secondary_axis_width(chart), 0)
            primary, secondary = combo_axes(chart, plot_area.height())
            plot_rect, dep = cls._draw_cartesian_axes_and_grid(
                painter, primary, plot_area, is_bar=False
            )
        elif kind == "stock":
            plot_rect, dep = cls._draw_cartesian_axes_and_grid(
                painter, chart, plot_area, is_bar=False
            )
        else:
            plot_rect = plot_area
            own_place = plot_place(chart.user_shapes, bounds)
            if own_place is not None and kind in ("pie", "doughnut"):
                # The shapes drawn on the chart point at a pie of this very size.
                own_size = own_place.size() / PIE_SHARE
                plot_rect = QRectF(own_place.topLeft(), own_size)
                plot_rect.moveCenter(own_place.center())

        flat = dep == (0.0, 0.0) and not deep_columns and not perspective_bars
        if chart.plot_border and flat and kind in _FRAMED_KINDS:
            # Over the gridlines and under the series (#1271).
            painter.setPen(_area_pen(chart.plot_border))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(plot_rect)

        # 6. Dispatch Plot Rendering
        if kind in ("col", "colStacked", "colPct") and not deep_columns:
            draw_columns(painter, chart, plot_rect, dep, bounds)
        elif kind in ("bar", "barStacked", "barPct") and not perspective_bars:
            draw_bars(painter, chart, plot_rect, dep, bounds)
        elif kind in ("line", "lineMarkers", "lineStacked"):
            draw_lines(painter, chart, plot_rect, bounds)
        elif kind in ("area", "areaStacked", "areaPct") and not deep_areas:
            draw_areas(painter, chart, plot_rect)
        elif kind in ("pie", "doughnut"):
            # The title and the legend keep at least this far from the plot area.
            free = plot_area.adjusted(-_PLOT_GAP, -_PLOT_GAP, _PLOT_GAP, _PLOT_GAP)
            draw_pie_doughnut(painter, chart, plot_rect, bounds, free)
        elif kind in ("scatter", "bubble"):
            draw_scatter_bubble(painter, chart, plot_rect)
        elif kind in ("radar", "radarFilled", "radarMarkers"):
            dark = _is_dark_bg(chart.bg) or _is_dark_bg(chart.plot_bg)
            draw_radar(painter, chart, plot_rect, dark=dark)
        elif kind == "stock":
            draw_stock(painter, chart, plot_rect)
        elif kind == "surface":
            draw_surface(painter, chart, plot_rect)
        elif kind == "combo":
            draw_combo(painter, primary, secondary, plot_rect, dep, bounds)
        draw_analysis(painter, chart, plot_rect)
        if table_area is not None:
            cls._draw_data_table(painter, chart, plot_rect, table_area)
        for paint_placed in on_plot:
            paint_placed()
        paint_user_shapes(painter, chart.user_shapes, bounds)

        painter.restore()

    @classmethod
    def _draw_data_table(
        cls, painter: QPainter, chart: ChartData, plot_rect: QRectF, area: QRectF
    ) -> None:
        """Chart Options > Data Table: series values under each category column."""
        font = chart_font()
        font.setPointSizeF(max(7.0, chart.fsz * 0.8))
        painter.setFont(font)
        n_cats = max(1, len(chart.cats or [""]))
        slot_w = plot_rect.width() / n_cats
        row_h = area.height() / max(1, len(chart.series))
        painter.setPen(QPen(QColor("#868686"), 0.75))
        v_ax = chart.ax.get("v") or {}
        look = v_ax if source_format(v_ax) else {}  # the numbers have the format of their cells
        for si, ser in enumerate(chart.series):
            y = area.top() + si * row_h
            painter.drawLine(QPointF(area.left(), y), QPointF(plot_rect.right(), y))
            if chart.data_table_keys:
                key = min(8.0, row_h - 4.0)
                painter.fillRect(
                    QRectF(area.left() + 2, y + (row_h - key) / 2.0, key, key),
                    get_series_color(ser, si),
                )
            painter.drawText(
                QRectF(area.left(), y, plot_rect.left() - area.left() - 4, row_h),
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                ser.name,
            )
            for ci in range(n_cats):
                v = ser.vals[ci] if ci < len(ser.vals) and ci not in ser.gaps else None
                painter.drawText(
                    QRectF(plot_rect.left() + ci * slot_w, y, slot_w, row_h),
                    int(Qt.AlignmentFlag.AlignCenter),
                    "" if v is None else value_text(v, look),
                )
        painter.drawLine(
            QPointF(area.left(), area.bottom()), QPointF(plot_rect.right(), area.bottom())
        )
        for ci in range(n_cats + 1):
            x = plot_rect.left() + ci * slot_w
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))

    @classmethod
    def _draw_cartesian_axes_and_grid(
        cls,
        painter: QPainter,
        chart: ChartData,
        area: QRectF,
        is_bar: bool = False,
    ) -> tuple[QRectF, tuple[float, float]]:
        """Draw axes, tick marks, gridlines, and labels for Column/Line/Area and Bar charts.

        Returns the front plot rectangle and the 3-D depth offset ``(dx, dy)``,
        which is ``(0, 0)`` for flat charts.
        """
        font = _axis_font(chart, "v")
        painter.setFont(font)
        fm = QFontMetricsF(font)
        cat_font = _axis_font(chart, "c")
        cat_fm = QFontMetricsF(cat_font)
        hide_cat = bool((chart.ax.get("c") or {}).get("delete"))
        hide_val = bool((chart.ax.get("v") or {}).get("delete"))
        dark_bg = _is_dark_bg(chart.bg) or _is_dark_bg(chart.plot_bg)
        c_ax = chart.ax.get("c") or {}
        v_ax = chart.ax.get("v") or {}
        cat_lbl_col = resolve_color(c_ax.get("color"), "#D9D9D9" if dark_bg else "#333333")
        val_lbl_col = resolve_color(v_ax.get("color"), "#D9D9D9" if dark_bg else "#555555")
        grid_spec = v_ax.get("grid")
        if grid_spec:
            grid_col = resolve_color(grid_spec, "#E5E5E5")
        elif dark_bg:
            grid_col = QColor(255, 255, 255, 38)
        else:
            grid_col = QColor("#E5E5E5")
        axis_line_col = resolve_color(
            c_ax.get("line") or v_ax.get("line"),
            "#6E6E6E" if dark_bg else "#868686",
        )

        # Determine value range
        series = chart.series or []
        is_pct = chart.kind in ("colPct", "barPct", "areaPct")
        if is_pct:
            lo, hi = 0.0, 100.0
        elif chart.kind in ("colStacked", "barStacked", "areaStacked", "lineStacked"):
            n_cats = len(chart.cats or [""])
            sums = [0.0] * n_cats
            for s in series:
                for ci in range(n_cats):
                    if ci < len(s.vals):
                        sums[ci] += s.vals[ci]
            lo, hi = 0.0, max(sums) if sums else 1.0
        else:
            all_vals = [v for s in series for v in s.shown_vals()]
            lo = min(0.0, min(all_vals) if all_vals else 0.0)
            hi = max(all_vals) if all_vals else 1.0

        if is_bar:
            cats = [str(c) if c is not None else "" for c in (chart.cats or [])]
            sc = scale(
                lo,
                hi,
                chart.ax.get("v"),
                length=area.width(),
                label_sz=chart.fsz,
                opts=value_scale_opts(chart),
            )
            # Left margin for category names
            max_cat_w = max([cat_fm.horizontalAdvance(c) for c in cats] + [20.0])
            left_margin = min(max_cat_w + 8.0, area.width() * 0.35)
            val_margin = fm.height() + 8.0
            on_top = v_ax.get("pos") == "t" and not is_3d_bar(chart)

            plot_rect = QRectF(
                area.left() + left_margin,
                area.top() + (val_margin if on_top else 0.0),
                area.width() - left_margin,
                area.height() - val_margin,
            )
            plot_rect, dep = cls._fit_depth(chart, plot_rect, horizontal=True)
            if chart.plot_bg:
                painter.fillRect(plot_rect, _fill_brush_for_spec(chart.plot_bg, plot_rect))

            # Draw value gridlines, and tick labels below or above the bars
            ticks = sc["ticks"]
            min_v, max_v = sc["min"], sc["max"]
            v_range = max_v - min_v if max_v != min_v else 1.0
            if dep != (0.0, 0.0):
                xs = [plot_rect.left() + (t - min_v) / v_range * plot_rect.width() for t in ticks]
                cls._draw_depth_grid(painter, chart, plot_rect, dep, xs, horizontal=True)

            texts = ["" if hide_val else value_text(t, v_ax, percent=is_pct) for t in ticks]
            lbl_w = max([fm.horizontalAdvance(t) + 4.0 for t in texts] + [40.0])
            lbl_step = _tick_label_step(v_ax, texts, fm, plot_rect.width())
            lbl_y = plot_rect.top() - 2 - val_margin if on_top else plot_rect.bottom() + 2
            lbl_side = Qt.AlignmentFlag.AlignBottom if on_top else Qt.AlignmentFlag.AlignTop
            for i, tick in enumerate(ticks):
                ratio = (tick - min_v) / v_range
                x = plot_rect.left() + ratio * plot_rect.width()
                if chart.grid_y and dep == (0.0, 0.0):
                    painter.setPen(QPen(grid_col, 0.75))
                    painter.drawLine(QPointF(x, plot_rect.top()), QPointF(x, plot_rect.bottom()))

                painter.setPen(QPen(val_lbl_col))
                painter.drawText(
                    QRectF(x - lbl_w / 2.0, lbl_y, lbl_w, val_margin),
                    int(Qt.AlignmentFlag.AlignHCenter | lbl_side),
                    "" if i % lbl_step else texts[i],
                )

            # Draw category labels on left
            painter.setFont(cat_font)
            slot_h = plot_rect.height() / max(1, len(cats))
            cat_step = int(c_ax.get("tick_lbl_skip") or 0)
            if not cat_step:  # all of them while they fit
                cat_h = cat_fm.height()
                cat_step = 1 if slot_h >= cat_h else _row_label_step(cat_h, slot_h)
            for ci in range(0, len(cats), cat_step):
                cat = cats[ci]
                cy = plot_rect.top() + bar_slot(chart, ci, len(cats)) * slot_h
                # A label may be higher than its slot; the ones skipped leave it the room.
                spare = max(0.0, cat_fm.height() - slot_h) / 2.0
                painter.setPen(QPen(cat_lbl_col))
                painter.drawText(
                    QRectF(area.left(), cy - spare, left_margin - 4, slot_h + 2.0 * spare),
                    int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                    "" if hide_cat else cat,
                )

            # Axis lines
            painter.setPen(QPen(axis_line_col, 1.0))
            painter.drawLine(plot_rect.topLeft(), plot_rect.bottomLeft())
            if on_top:
                painter.drawLine(plot_rect.topLeft(), plot_rect.topRight())
            else:
                painter.drawLine(plot_rect.bottomLeft(), plot_rect.bottomRight())
            return plot_rect, dep
        else:
            sc = scale(
                lo,
                hi,
                chart.ax.get("v"),
                length=area.height(),
                label_sz=chart.fsz,
                opts=value_scale_opts(chart),
            )
            ticks = sc["ticks"]
            # Measure left value label width
            lbl_ax = {} if hide_val or (is_pct and "%" not in str(v_ax.get("fmt"))) else v_ax
            lbl_texts = [value_text(t, lbl_ax, percent=is_pct and bool(lbl_ax)) for t in ticks]
            max_lbl_w = max([fm.horizontalAdvance(t) for t in lbl_texts] + [24.0])
            left_margin = max_lbl_w + 6.0
            date_widths = [cat_fm.horizontalAdvance(str(c)) for c in chart.cats or []]
            upright = stands_labels(chart, date_widths, cat_fm, area.width() - left_margin)
            turned = not upright and turns_date_labels(
                chart, date_widths, cat_fm, area.width() - left_margin, area.height()
            )
            if turned:  # the first label reaches out to the left
                left_margin = max(left_margin, max(date_widths) * SIN_45)
            bottom_margin = cat_fm.height() + 8.0
            if turned:
                bottom_margin = turned_height(date_widths, cat_fm)
            elif upright:
                bottom_margin = upright_height(date_widths, area.height())
            leaf_h = bottom_margin - (0.0 if upright else 2.0)
            groups = (
                plan_rows(chart, cat_fm, area.width() - left_margin, area.height(), leaf_h)
                if chart.cat_groups and not hide_cat
                else []
            )
            bottom_margin += sum(row.height for row in groups)
            n_cats = len(chart.cats or [""])
            # A few dates are thinned as well when the file does not let them be turned.
            thinned = n_cats > 16 or (c_ax.get("rot") == 0 and bool(c_ax.get("num")))

            def fit_plot(margin: float) -> tuple[QRectF, tuple[float, float]]:
                box = QRectF(
                    area.left() + left_margin,
                    area.top(),
                    area.width() - left_margin,
                    area.height() - margin,
                )
                return cls._fit_depth(chart, box, horizontal=False)

            plot_rect, dep = fit_plot(bottom_margin)
            wrapped_h = 0.0  # of labels in several lines
            if not (turned or upright or thinned or groups or hide_cat):
                labels = [str(c) for c in chart.cats]
                for _ in range(3):  # the depth of a 3-D plot, and so its slots, follow its height
                    slot_w = max(plot_rect.width() / n_cats, 26.0)
                    needed = wrapped_height(labels, slot_w, cat_fm, area.height())
                    if needed <= wrapped_h:
                        break
                    wrapped_h = needed
                    bottom_margin = wrapped_h + 8.0
                    plot_rect, dep = fit_plot(bottom_margin)
            if chart.plot_bg:
                painter.fillRect(plot_rect, _fill_brush_for_spec(chart.plot_bg, plot_rect))

            # Draw horizontal gridlines & value labels
            min_v, max_v = sc["min"], sc["max"]
            v_range = max_v - min_v if max_v != min_v else 1.0
            if dep != (0.0, 0.0):
                ys = [
                    plot_rect.bottom() - (t - min_v) / v_range * plot_rect.height() for t in ticks
                ]
                cls._draw_depth_grid(painter, chart, plot_rect, dep, ys, horizontal=False)

            for tick in ticks:
                ratio = (tick - min_v) / v_range
                y = plot_rect.bottom() - ratio * plot_rect.height()
                if chart.grid_y and dep == (0.0, 0.0):
                    painter.setPen(QPen(grid_col, 0.75))
                    painter.drawLine(QPointF(plot_rect.left(), y), QPointF(plot_rect.right(), y))

                painter.setPen(QPen(val_lbl_col))
                tick_str = "" if hide_val else value_text(tick, v_ax, percent=is_pct)
                painter.drawText(
                    QRectF(area.left(), y - fm.height() / 2.0, left_margin - 4, fm.height()),
                    int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                    tick_str,
                )

            # Draw category labels along bottom: every one while they fit side by side
            painter.setFont(cat_font)
            slot_w = plot_rect.width() / max(1, n_cats)
            widths = [cat_fm.horizontalAdvance(str(c)) for c in chart.cats]
            step = _label_step(widths, slot_w) if thinned else 1
            lbl_w = max(slot_w * step, max([*widths, 26.0]) if thinned else 26.0)
            on_edges = line_on_edges(chart)
            if turned:
                painter.setPen(QPen(cat_lbl_col))
                draw_turned_dates(painter, chart, plot_rect, cat_fm)
            elif upright:
                painter.setPen(QPen(cat_lbl_col))
                slots = max(1, n_cats - 1) if on_edges else n_cats
                centers = [
                    plot_rect.left() + (ci + (0.0 if on_edges else 0.5)) * plot_rect.width() / slots
                    for ci in range(n_cats)
                ]
                top, room = plot_rect.bottom() + GAP, leaf_h - GAP
                skip = int(c_ax.get("tick_lbl_skip") or 1)
                draw_upright(
                    painter, [str(c) for c in chart.cats], centers, top, room, cat_fm, skip
                )
            for ci, cat in enumerate(chart.cats):
                if turned or upright or ci % step != 0:
                    continue
                cx = plot_rect.left() + ci * slot_w
                if on_edges:
                    cx = plot_rect.left() + ci * plot_rect.width() / max(1, n_cats - 1) - slot_w / 2
                painter.setPen(QPen(cat_lbl_col))
                painter.drawText(
                    QRectF(
                        cx + (slot_w - lbl_w) * 0.5,
                        plot_rect.bottom() + 3,
                        lbl_w,
                        wrapped_h or bottom_margin,
                    ),
                    WRAPPED if wrapped_h else LEVEL,
                    "" if hide_cat else cat,
                )

            if groups:
                draw_rows(painter, groups, plot_rect, slot_w, leaf_h, cat_fm, cat_lbl_col)

            # Axis lines
            painter.setPen(QPen(axis_line_col, 1.0))
            painter.drawLine(plot_rect.bottomLeft(), plot_rect.bottomRight())
            painter.drawLine(plot_rect.topLeft(), plot_rect.bottomLeft())
            return plot_rect, dep

    @classmethod
    def _draw_perspective_bar_chart(
        cls,
        painter: QPainter,
        chart: ChartData,
        area: QRectF,
    ) -> QRectF:
        """A horizontal 3-D bar chart turned in perspective, as Excel draws it (#783).

        The plot box is projected through :class:`Projection`: value gridlines run
        up the back wall and across the floor, value labels follow the front edge of
        the floor and category labels the front edge of the side, every ``k``-th one
        when they would overlap. Returns the rectangle the box was fitted into.
        """
        font = chart_font()
        font.setPointSizeF(max(1.0, chart.fsz))
        painter.setFont(font)
        fm = QFontMetricsF(font)
        c_ax = chart.ax.get("c") or {}
        v_ax = chart.ax.get("v") or {}
        hide_cat = bool(c_ax.get("delete"))
        hide_val = bool(v_ax.get("delete"))
        dark_bg = _is_dark_bg(chart.bg) or _is_dark_bg(chart.plot_bg)
        cat_lbl_col = resolve_color(c_ax.get("color"), "#D9D9D9" if dark_bg else "#000000")
        val_lbl_col = resolve_color(v_ax.get("color"), "#D9D9D9" if dark_bg else "#000000")
        grid_spec = v_ax.get("grid")
        # Excel 2010 draws labels and gridlines without a colour of their own so (#969)
        grid_default = "#D9D9D9" if dark_bg else "#868686"
        grid_col = resolve_color(grid_spec, grid_default)
        axis_line_col = resolve_color(
            c_ax.get("line") or v_ax.get("line"), "#6E6E6E" if dark_bg else "#868686"
        )

        series = chart.series or []
        cats = [str(c) if c is not None else "" for c in (chart.cats or [""])]
        n_cats = max(1, len(cats))
        if chart.kind == "barPct":
            lo, hi = 0.0, 100.0
        elif chart.kind == "barStacked":
            pos = [
                sum(max(0.0, s.vals[ci]) for s in series if ci < len(s.vals))
                for ci in range(n_cats)
            ]
            neg = [
                sum(min(0.0, s.vals[ci]) for s in series if ci < len(s.vals))
                for ci in range(n_cats)
            ]
            lo, hi = min([0.0, *neg]), max([0.0, *pos])
        else:
            vals = [v for s in series for v in s.vals]
            lo, hi = min([0.0, *vals]), max([0.0, *vals]) if vals else 1.0
        sc = scale(
            lo,
            hi,
            chart.ax.get("v"),
            length=area.width(),
            label_sz=chart.fsz,
            opts={"noHead": True},
        )
        ticks = sc["ticks"]
        min_v, max_v = sc["min"], sc["max"]
        v_range = max_v - min_v if max_v != min_v else 1.0

        left = (
            0.0
            if hide_cat
            else min(max(fm.horizontalAdvance(c) for c in cats) + 8.0, area.width() * 0.3)
        )
        bottom = 0.0 if hide_val else fm.height() * 1.6
        inner = QRectF(
            area.left() + left,
            area.top() + fm.height() * 0.5,
            max(8.0, area.width() - left - fm.horizontalAdvance("00")),
            max(8.0, area.height() - bottom - fm.height() * 0.5),
        )
        view3d = chart.view3d or {}
        band = inner.height() / n_cats
        rows = len(series) if is_deep(chart) else 1
        depth = band * rows * max(0.2, min(20.0, float(view3d.get("depth", 100) or 100) / 100.0))
        proj = Projection((inner.width(), inner.height(), depth), view3d)
        proj.fit(inner)
        w, h, d = proj.w, proj.h, proj.d

        def tick_x(t: float) -> float:
            return (t - min_v) / v_range * w

        faces = (
            (_wall_color(chart.wall), ((0.0, 0.0, d), (w, 0.0, d), (w, h, d), (0.0, h, d))),
            (_wall_color(chart.wall), ((0.0, 0.0, 0.0), (0.0, 0.0, d), (0.0, h, d), (0.0, h, 0.0))),
            (_wall_color(chart.floor), ((0.0, h, 0.0), (0.0, h, d), (w, h, d), (w, h, 0.0))),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        for color, corners in faces:
            if color is not None:
                painter.setBrush(color)
                painter.drawPolygon(QPolygonF([proj.at(corner) for corner in corners]))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if chart.grid_y:
            painter.setPen(QPen(grid_col, 0.75))
            for t in ticks:
                x = tick_x(t)
                painter.drawLine(proj.at((x, 0.0, d)), proj.at((x, h, d)))
                painter.drawLine(proj.at((x, h, 0.0)), proj.at((x, h, d)))

        # The category axis, and its lines across the side of the box between categories
        painter.setPen(QPen(axis_line_col.darker(150), 1.0))
        for i in range(n_cats + 1):
            y = h * i / n_cats
            painter.drawLine(proj.at((0.0, y, 0.0)), proj.at((0.0, y, d)))
        painter.setPen(QPen(axis_line_col, 2.0))
        painter.drawLine(proj.at((0.0, 0.0, 0.0)), proj.at((0.0, h, 0.0)))

        if not hide_val:
            painter.setPen(QPen(val_lbl_col))
            is_pct = chart.kind == "barPct"
            lowest = max(proj.at((x, h, 0.0)).y() for x in (0.0, w))
            gap = _label_gap(area.bottom() - lowest - fm.height(), 10.0)
            v_ax = chart.ax.get("v") or {}
            texts = [value_text(t, v_ax, percent=is_pct) for t in ticks]
            lbl_step = _tick_label_step(v_ax, texts, fm, w)
            for t, text in list(zip(ticks, texts, strict=True))[::lbl_step]:
                p = proj.at((tick_x(t), h, 0.0))
                tw = fm.horizontalAdvance(text) + 4.0
                painter.drawText(
                    QRectF(p.x() - tw / 2.0, p.y() + gap, tw, fm.height()),
                    int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                    text,
                )
        if not hide_cat and cats:
            nearest = min(proj.at((0.0, y, 0.0)).x() for y in (0.0, h))
            widest = max(fm.horizontalAdvance(cat) for cat in cats)
            gap = _label_gap(nearest - area.left() - widest, 13.0)
            slot = h / n_cats
            spacing = min(
                abs(proj.at((0.0, (i + 1) * slot, 0.0)).y() - proj.at((0.0, i * slot, 0.0)).y())
                for i in range(n_cats)
            )
            step = _row_label_step(fm.height(), spacing)
            painter.setPen(QPen(cat_lbl_col))
            for ci, cat in enumerate(cats):
                if ci % step:
                    continue
                p = proj.at((0.0, (bar_slot(chart, ci, n_cats) + 0.5) * slot, 0.0))
                painter.drawText(
                    QRectF(
                        area.left(),
                        p.y() - fm.height() / 2.0,
                        p.x() - area.left() - gap,
                        fm.height(),
                    ),
                    int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                    cat,
                )
        draw_bars_perspective(painter, chart, proj, min_v, max_v)
        return inner

    @classmethod
    def _draw_deep_column_chart(cls, painter: QPainter, chart: ChartData, area: QRectF) -> QRectF:
        """A 3-D column chart with a depth axis, in the colours of the chart (#1044)."""
        dark = _is_dark_bg(chart.bg) or _is_dark_bg(chart.plot_bg)
        plain, faint = ("#D9D9D9", "#6E6E6E") if dark else ("#000000", "#868686")
        ax = [chart.ax.get(key) or {} for key in ("v", "c", "s")]
        return draw_deep_columns(
            painter,
            chart,
            area,
            base_font=chart_font(),
            text=tuple(resolve_color(a.get("color"), plain) for a in ax),
            line=resolve_color(ax[1].get("line") or ax[0].get("line"), faint),
            grid=resolve_color(ax[0].get("grid"), faint),
            walls=(_wall_color(chart.wall), _wall_color(chart.floor)),
        )

    @classmethod
    def _draw_deep_area_chart(cls, painter: QPainter, chart: ChartData, area: QRectF) -> QRectF:
        """A stacked 3-D area chart, in the colours of the chart (#1323)."""
        dark = _is_dark_bg(chart.bg) or _is_dark_bg(chart.plot_bg)
        plain, faint = ("#D9D9D9", "#6E6E6E") if dark else ("#000000", "#868686")
        v_ax, c_ax = chart.ax.get("v") or {}, chart.ax.get("c") or {}
        return draw_deep_areas(
            painter,
            chart,
            area,
            base_font=chart_font(),
            text=(resolve_color(v_ax.get("color"), plain), resolve_color(c_ax.get("color"), plain)),
            line=resolve_color(c_ax.get("line") or v_ax.get("line"), faint),
            grid=resolve_color(v_ax.get("grid"), faint),
            walls=(_wall_color(chart.wall), _wall_color(chart.floor)),
        )

    @classmethod
    def _fit_depth(
        cls,
        chart: ChartData,
        plot_rect: QRectF,
        horizontal: bool,
    ) -> tuple[QRectF, tuple[float, float]]:
        """Shrink the plot box to leave room for the depth of a 3-D bar chart."""
        if not is_3d_bar(chart) or chart.view3d is None:
            return plot_rect, (0.0, 0.0)
        dep = depth_offset(
            chart.view3d,
            plot_rect,
            len(chart.cats or [""]),
            len(chart.series or []),
            horizontal,
        )
        front = shrink_for_depth(plot_rect, *dep)
        return front, with_perspective(dep, front, chart.view3d)

    @classmethod
    def _draw_depth_grid(
        cls,
        painter: QPainter,
        chart: ChartData,
        plot_rect: QRectF,
        dep: tuple[float, float],
        positions: list[float],
        horizontal: bool,
    ) -> None:
        """Walls and floor of a 3-D plot with the value gridlines on its walls."""
        depth = as_depth(dep)
        wall, floor = _wall_color(chart.wall), _wall_color(chart.floor)
        draw_walls(
            painter, plot_rect, dep[0], dep[1], horizontal, depth=depth, wall=wall, floor=floor
        )
        if not chart.grid_y:
            return
        painter.setPen(QPen(QColor("#D9D9D9"), 0.75))
        segments = depth_grid_segments(
            plot_rect, dep[0], dep[1], positions, horizontal, depth=depth
        )
        for p1, p2 in segments:
            painter.drawLine(p1, p2)

    @classmethod
    def _draw_xy_axes_and_grid(
        cls,
        painter: QPainter,
        chart: ChartData,
        area: QRectF,
    ) -> QRectF:
        """Draw the gridlines, tick labels and axis lines of a scatter or bubble chart.

        Both axes are value axes: X labels run along the bottom and Y labels down the
        left, with gridlines at the ticks of each axis the chart shows them for.
        """
        font = chart_font()
        font.setPointSizeF(max(1.0, chart.fsz))
        painter.setFont(font)
        fm = QFontMetricsF(font)
        c_ax = chart.ax.get("c") or {}
        v_ax = chart.ax.get("v") or {}
        hide_x = bool(c_ax.get("delete"))
        hide_y = bool(v_ax.get("delete"))
        dark_bg = _is_dark_bg(chart.bg) or _is_dark_bg(chart.plot_bg)
        x_lbl_col = resolve_color(c_ax.get("color"), "#D9D9D9" if dark_bg else "#333333")
        y_lbl_col = resolve_color(v_ax.get("color"), "#D9D9D9" if dark_bg else "#555555")
        auto_grid = QColor(255, 255, 255, 38) if dark_bg else QColor("#E5E5E5")

        def grid_colour(axis: dict[str, Any]) -> QColor:
            return resolve_color(axis["grid"], "#E5E5E5") if axis.get("grid") else auto_grid

        grid_col = grid_colour(v_ax)
        axis_line_col = resolve_color(
            c_ax.get("line") or v_ax.get("line"),
            "#6E6E6E" if dark_bg else "#868686",
        )

        x_tick_out = (_tick_span(str(c_ax.get("tick", "none"))) or (0.0, 0.0))[0]
        y_tick_out = (_tick_span(str(v_ax.get("tick", "none"))) or (0.0, 0.0))[0]
        bottom_margin = 0.0 if hide_x else fm.height() + 8.0 + x_tick_out
        scales = xy_scales(chart, QRectF(area.left(), area.top(), area.width(), area.height()))
        y_labels = (
            [] if scales is None or hide_y else [value_text(t, v_ax) for t in scales[1]["ticks"]]
        )
        left_margin = 8.0 if hide_y else max([fm.horizontalAdvance(t) for t in y_labels] + [24.0])
        left_margin += 0.0 if hide_y else 6.0 + y_tick_out
        plot_rect = QRectF(
            area.left() + left_margin,
            area.top(),
            max(1.0, area.width() - left_margin - fm.horizontalAdvance("0") * 0.5),
            max(1.0, area.height() - bottom_margin),
        )
        if chart.plot_bg:
            painter.fillRect(plot_rect, _fill_brush_for_spec(chart.plot_bg, plot_rect))

        scales = xy_scales(chart, plot_rect)
        if scales is not None:
            sc_x, sc_y = scales
            min_x, max_x = sc_x["min"], sc_x["max"]
            min_y, max_y = sc_y["min"], sc_y["max"]
            span_x = max_x - min_x if max_x != min_x else 1.0
            span_y = max_y - min_y if max_y != min_y else 1.0
            if chart.grid_x:
                painter.setPen(QPen(grid_colour(c_ax), 0.75))
                for tick in sc_x["ticks"]:
                    x = plot_rect.left() + (tick - min_x) / span_x * plot_rect.width()
                    painter.drawLine(QPointF(x, plot_rect.top()), QPointF(x, plot_rect.bottom()))
            for tick in sc_y["ticks"]:
                y = plot_rect.bottom() - (tick - min_y) / span_y * plot_rect.height()
                if chart.grid_y:
                    painter.setPen(QPen(grid_col, 0.75))
                    painter.drawLine(QPointF(plot_rect.left(), y), QPointF(plot_rect.right(), y))
                if not hide_y:
                    painter.setPen(QPen(y_lbl_col))
                    painter.drawText(
                        QRectF(
                            area.left(),
                            y - fm.height() / 2.0,
                            left_margin - 4 - y_tick_out,
                            fm.height(),
                        ),
                        int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                        value_text(tick, v_ax),
                    )
            if not hide_x:
                painter.setPen(QPen(x_lbl_col))
                texts = [value_text(t, c_ax) for t in sc_x["ticks"]]
                lbl_step = _tick_label_step(c_ax, texts, fm, plot_rect.width())
                for tick, text in list(zip(sc_x["ticks"], texts, strict=True))[::lbl_step]:
                    x = plot_rect.left() + (tick - min_x) / span_x * plot_rect.width()
                    w = max(fm.horizontalAdvance(text) + 4.0, 24.0)
                    painter.drawText(
                        QRectF(x - w / 2.0, plot_rect.bottom() + 3 + x_tick_out, w, bottom_margin),
                        int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                        text,
                    )

        painter.setPen(QPen(axis_line_col, 1.0))
        painter.drawLine(plot_rect.topLeft(), plot_rect.bottomLeft())
        painter.drawLine(plot_rect.bottomLeft(), plot_rect.bottomRight())
        if scales is not None:
            _draw_tick_marks(painter, plot_rect, scales, c_ax, v_ax, hide_x, hide_y)
        return plot_rect


TICK_LEN = 4.0  # points; PowerPoint's major tick marks are about this long


def _tick_span(kind: str) -> tuple[float, float] | None:
    """Extent of a tick mark (outside, inside) of the axis line, or None for none."""
    if kind == "out":
        return TICK_LEN, 0.0
    if kind == "in":
        return 0.0, TICK_LEN
    if kind == "cross":
        return TICK_LEN, TICK_LEN
    return None


def _draw_tick_marks(
    painter: QPainter,
    plot_rect: QRectF,
    scales: tuple[dict[str, Any], dict[str, Any]],
    c_ax: dict[str, Any],
    v_ax: dict[str, Any],
    hide_x: bool,
    hide_y: bool,
) -> None:
    """Draw the major tick marks of a scatter or bubble chart's X and Y axes."""
    sc_x, sc_y = scales
    x_span = _tick_span(str(c_ax.get("tick", "none"))) if not hide_x else None
    if x_span is not None:
        out, inside = x_span
        width = (sc_x["max"] - sc_x["min"]) or 1.0
        for tick in sc_x["ticks"]:
            x = plot_rect.left() + (tick - sc_x["min"]) / width * plot_rect.width()
            painter.drawLine(
                QPointF(x, plot_rect.bottom() - inside), QPointF(x, plot_rect.bottom() + out)
            )
    y_span = _tick_span(str(v_ax.get("tick", "none"))) if not hide_y else None
    if y_span is not None:
        out, inside = y_span
        height = (sc_y["max"] - sc_y["min"]) or 1.0
        for tick in sc_y["ticks"]:
            y = plot_rect.bottom() - (tick - sc_y["min"]) / height * plot_rect.height()
            painter.drawLine(
                QPointF(plot_rect.left() - out, y), QPointF(plot_rect.left() + inside, y)
            )
