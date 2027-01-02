# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Common rendering helpers, markers, legends, and color resolution for DrawingML charts."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontInfo,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
)

from atboffice.drawing.dml_painter import build_dml_pen
from atboffice.modules.presentation.chart.label_box import paint_label_box
from atboffice.modules.presentation.chart.model import CH_PALETTE, SeriesData
from atboffice.modules.presentation.chart.value_format import value_text
from atboffice.utils.font_registry import with_glyph_fallbacks

# Charts are laid out in pixels, and sizes in points become pixels at this rate (96 dpi).
PX_PER_PT = 96.0 / 72.0
# Office's automatic marker is 7 points wide.
AUTO_MARKER_PX = 7.0 * PX_PER_PT


def chart_font() -> QFont:
    """The chart text face: Calibri, Office's body font (Carlito where it is missing), with
    per-script fallbacks for CJK and other titles."""
    font = QFont("Calibri")
    font.setStyleHint(QFont.StyleHint.SansSerif)
    return with_glyph_fallbacks(font)


THEME_COLOR_MAP = {
    "accent1": "#4F81BD",
    "accent2": "#C0504D",
    "accent3": "#9BBB59",
    "accent4": "#8064A2",
    "accent5": "#4BACC6",
    "accent6": "#F79646",
    "dk1": "#000000",
    "lt1": "#FFFFFF",
    "dk2": "#1F497D",
    "lt2": "#EEECE1",
    "hlink": "#0000FF",
    "folhlink": "#800080",
    "tx1": "#000000",
    "tx2": "#595959",
    "bg1": "#FFFFFF",
    "bg2": "#F2F2F2",
    "white": "#FFFFFF",
    "black": "#000000",
}


def resolve_color(color_spec: Any, default: str = "#4472C4") -> QColor:
    """Resolve a theme color name, dict, or hex string into a QColor."""
    if not color_spec:
        return QColor(default)
    if isinstance(color_spec, dict):
        c = color_spec.get("c") or default
        try:
            alpha = float(color_spec.get("a", 1.0))
        except (ValueError, TypeError):
            alpha = 1.0
        col = resolve_color(c, default)
        if col.isValid():
            col.setAlphaF(max(0.0, min(1.0, alpha if alpha == alpha else 1.0)))
            return col
        return QColor(default)

    s = str(color_spec).strip()
    if s.lower() in THEME_COLOR_MAP:
        return QColor(THEME_COLOR_MAP[s.lower()])
    if s.startswith("#") or s.startswith("rgb"):
        col = QColor(s)
        if col.isValid():
            return col
    return QColor(default)


def get_series_color(series: SeriesData, index: int) -> QColor:
    """Get color for series, falling back to CH_PALETTE."""
    if series.color:
        return resolve_color(series.color)
    if series.fill and series.fill.get("c"):
        return resolve_color(series.fill["c"])
    return QColor(CH_PALETTE[index % len(CH_PALETTE)])


def border_pen(border: dict[str, Any], *, join: str = "round") -> QPen:
    """Pen for the outline a series gives its bars, see ``SeriesData.border``."""
    if border.get("t") == "none":
        return QPen(Qt.PenStyle.NoPen)
    return build_dml_pen(
        resolve_color(border),
        float(border.get("w") or 0.75) * PX_PER_PT,
        dash=str(border.get("dash") or "solid"),
        join=join,
    )


def has_no_bar(series: SeriesData, ci: int) -> bool:
    """Nothing stands at ``ci``: the point is blank, or the date axis has no date there.

    A box of no height would still show its top in a 3-D chart.
    """
    return ci in series.gaps or ci in series.bridged


def point_color(series: SeriesData, si: int, ci: int) -> QColor:
    """Colour of one bar or column: the point's own fill, else the series colour."""
    own = series.point_colors.get(ci)
    return resolve_color(own) if own else get_series_color(series, si)


def slice_color(chart: Any, ci: int, series: SeriesData | None = None) -> QColor:
    """Colour of pie slice ``ci``, shared by the slice and its legend key (#868).

    ``series`` is the ring of a doughnut chart the slice is in, by default the first.
    """
    if ci < len(chart.pie_colors or []):
        return resolve_color(chart.pie_colors[ci])
    if series is None and chart.series:
        series = chart.series[0]
    own = series.point_colors.get(ci) if series is not None else None
    if not own:
        return QColor(CH_PALETTE[ci % len(CH_PALETTE)])
    color = resolve_color(own)
    color.setAlpha(255)  # slices are painted solid
    return color


def label_font(painter: QPainter, fmt: dict[str, Any]) -> QFont:
    """The font a data label asks for, else the painter's."""
    if not (fmt.get("face") or fmt.get("sz") or "b" in fmt):
        return painter.font()
    font = with_glyph_fallbacks(QFont(str(fmt["face"]))) if fmt.get("face") else chart_font()
    font.setPointSizeF(max(1.0, float(fmt.get("sz") or painter.font().pointSizeF())))
    font.setBold(bool(fmt.get("b", False)))
    return font


def label_size(font: QFont, lines: list[str]) -> tuple[float, float]:
    """Width and height of a data label."""
    fm = QFontMetricsF(font)
    width = max((fm.horizontalAdvance(line) for line in lines), default=0.0) + 2.0
    return width, fm.height() + fm.lineSpacing() * max(0, len(lines) - 1)


#: Pixels a moved label that would leave the chart keeps from its frame, as in Excel (#1292).
_LABEL_EDGE = 8.0


def is_moved(fmt: dict[str, Any]) -> bool:
    """True for a label a person moved (``c:manualLayout``)."""
    return bool(fmt.get("dx") or fmt.get("dy") or fmt.get("edge"))


def _inside(at: float, size: float, low: float, high: float) -> float:
    """The middle ``at`` of a label ``size`` long, moved to keep off the frame it would pass."""
    edge = max(0.0, min(_LABEL_EDGE, (high - low - size) / 2.0))
    return max(low + edge + size / 2.0, min(at, high - edge - size / 2.0))


def moved_center(
    fmt: dict[str, Any], start: QPointF, size: tuple[float, float], bounds: QRectF
) -> QPointF:
    """The middle of a label ``size`` large that a person moved from around ``start``.

    ``dx`` and ``dy`` are shares of the chart, ``bounds``; on an ``edge`` they count from its
    corner. Office does not let a moved label leave the chart.
    """
    w, h = size
    move = QPointF(
        float(fmt.get("dx") or 0.0) * bounds.width(), float(fmt.get("dy") or 0.0) * bounds.height()
    )
    if fmt.get("edge"):
        return bounds.topLeft() + move + QPointF(w / 2.0, h / 2.0)
    center = start + move
    return QPointF(
        _inside(center.x(), w, bounds.left(), bounds.right()),
        _inside(center.y(), h, bounds.top(), bounds.bottom()),
    )


def draw_label(
    painter: QPainter,
    fmt: dict[str, Any],
    center: QPointF,
    text: str,
    default_color: str = "#333333",
) -> None:
    """Draw a data label around ``center`` in the font and colour its format asks for."""
    painter.save()
    painter.setFont(label_font(painter, fmt))
    w, h = label_size(painter.font(), text.split("\n"))
    painter.setPen(QPen(resolve_color(fmt.get("color"), default_color)))
    rect = QRectF(center.x() - w / 2.0, center.y() - h / 2.0, w, h)
    if fmt.get("box"):
        paint_label_box(painter, fmt["box"], rect, PX_PER_PT)
    flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextDontClip
    painter.drawText(rect, int(flags), text)
    painter.restore()


def draw_marker(
    painter: QPainter,
    sym: str,
    x: float,
    y: float,
    size: float,
    fill_col: QColor,
    stroke_col: QColor | None = None,
) -> None:
    """Render DrawingML series marker symbol."""
    if sym == "none" or size <= 0:
        return
    r = size / 2.0
    pen = QPen(stroke_col or fill_col.darker(120), 1.0)
    brush = QBrush(fill_col)
    painter.setPen(pen)
    painter.setBrush(brush)

    if sym == "circle":
        painter.drawEllipse(QPointF(x, y), r, r)
    elif sym == "diamond":
        path = QPainterPath()
        path.moveTo(x, y - r)
        path.lineTo(x + r, y)
        path.lineTo(x, y + r)
        path.lineTo(x - r, y)
        path.closeSubpath()
        painter.drawPath(path)
    elif sym == "triangle":
        path = QPainterPath()
        path.moveTo(x, y - r)
        path.lineTo(x + r, y + r)
        path.lineTo(x - r, y + r)
        path.closeSubpath()
        painter.drawPath(path)
    elif sym == "x":
        painter.drawLine(QPointF(x - r, y - r), QPointF(x + r, y + r))
        painter.drawLine(QPointF(x + r, y - r), QPointF(x - r, y + r))
    elif sym == "plus":
        painter.drawLine(QPointF(x - r, y), QPointF(x + r, y))
        painter.drawLine(QPointF(x, y - r), QPointF(x, y + r))
    elif sym == "star":
        painter.drawLine(QPointF(x - r, y - r), QPointF(x + r, y + r))
        painter.drawLine(QPointF(x + r, y - r), QPointF(x - r, y + r))
        painter.drawLine(QPointF(x - r, y), QPointF(x + r, y))
        painter.drawLine(QPointF(x, y - r), QPointF(x, y + r))
    else:  # "square" default
        painter.drawRect(QRectF(x - r, y - r, size, size))


#: Prefix of a legend item's symbol for a line series: a piece of line under its marker.
LINE_KEY = "line:"
_LINE_KEY_WIDTH = 26.0
#: Name and colour of a legend entry, then its symbol and the outline of its square.
LegendItem = (
    tuple[str, QColor] | tuple[str, QColor, str] | tuple[str, QColor, str, dict[str, Any] | None]
)


def _swatch_width(items: Sequence[LegendItem]) -> float:
    """Width of the legend's key column: wider when a key shows a piece of line."""
    lines = any(len(item) > 2 and str(item[2]).startswith(LINE_KEY) for item in items)
    return _LINE_KEY_WIDTH if lines else 10.0


def _draw_swatch(painter: QPainter, rect: QRectF, col: QColor, sym: list[Any]) -> None:
    """A legend key: a piece of the series' line, its marker symbol, else a filled square."""
    if sym and sym[0].startswith(LINE_KEY):
        y = rect.center().y()
        painter.setPen(QPen(col, 2.5))
        painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        marker = sym[0].removeprefix(LINE_KEY)
        draw_marker(painter, marker, rect.center().x(), y, AUTO_MARKER_PX, col, stroke_col=None)
        return
    side = rect.height()
    rect = QRectF(rect.center().x() - side / 2.0, rect.top(), side, side)
    if sym and sym[0] not in ("", "none"):
        c = rect.center()
        draw_marker(
            painter, sym[0], c.x(), c.y(), AUTO_MARKER_PX, col, stroke_col=QColor("#FFFFFF")
        )
        return
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(col))
    painter.drawRect(rect)
    if len(sym) > 1 and sym[1]:
        # A wide outline is cut off a little outside the key, short of the text.
        painter.save()
        painter.setClipRect(rect.adjusted(-3, -3, 3, 3), Qt.ClipOperation.IntersectClip)
        painter.setPen(border_pen(sym[1]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        painter.restore()


def wrap_text(text: str, font: QFont, max_width: float) -> list[str]:
    """Wrap multiline string to fit within max_width."""
    if not text:
        return []
    try:
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is None:
            char_w = (font.pointSizeF() * 0.6) if font else 7.0
            max_chars = max(1, int(max_width / char_w))
            fallback_lines: list[str] = []
            for p in text.split("\n"):
                while len(p) > max_chars:
                    fallback_lines.append(p[:max_chars])
                    p = p[max_chars:]
                fallback_lines.append(p)
            return fallback_lines

        fm = QFontMetricsF(font)
        lines: list[str] = []
        for paragraph in text.split("\n"):
            words = paragraph.split(" ")
            cur_line = ""
            for word in words:
                candidate = f"{cur_line} {word}".strip() if cur_line else word
                if fm.horizontalAdvance(candidate) <= max_width or not cur_line:
                    cur_line = candidate
                else:
                    lines.append(cur_line)
                    cur_line = word
            if cur_line:
                lines.append(cur_line)
        return lines
    except Exception:
        return text.split("\n")


def draw_legend(
    painter: QPainter,
    items: Sequence[LegendItem],
    legend_pos: str,
    chart_rect: QRectF,
    font_size: float = 9.0,
    text_color: QColor | None = None,
    paint_box: Callable[[QRectF], None] | None = None,
    place: Callable[[QRectF], QRectF] | None = None,
    on_plot: list[Callable[[], None]] | None = None,
) -> QRectF:
    """Draw chart legend and return the remaining area for the plot.

    legend_pos: 'r' (Right), 'b' (Bottom), 't' (Top), 'l' (Left), 'none'.
    An item may name a marker symbol third; it is drawn in place of the square swatch, which
    may have an outline, named fourth.
    ``paint_box`` paints the box of a legend that has one into the rectangle around its items.
    ``place`` turns that rectangle into the one the file gives the legend by hand; the area
    for the plot ends at it where that is larger than the legend's own strip. Such a legend
    may lie on the plot, so what paints it is added to ``on_plot`` when that is given, to be
    called after the plot is painted.
    """
    top_aligned = legend_pos == "tr"  # Excel's "corner": right side, at the top
    if top_aligned:
        legend_pos = "r"
    if legend_pos == "none" or not items:
        return chart_rect

    font = chart_font()
    font.setPointSizeF(font_size)
    painter.setFont(font)
    fm = QFontMetricsF(font)

    pad = 8.0
    text_h = max(14.0, fm.height())
    sw_size = max(10.0, font_size * 0.75)  # the key grows with larger text
    sw_w = max(sw_size, _swatch_width(items))
    gap = 4.0
    item_spacing = 12.0

    rem_rect = QRectF(chart_rect)

    def paint_placed(box: QRectF, *, across: bool) -> None:
        def paint() -> None:
            if paint_box is not None:
                paint_box(box)
            painter.setFont(font)
            _draw_placed_items(
                painter, items, box, text_color, sw_w, sw_size, text_h, across=across
            )

        if on_plot is None:
            paint()
        else:
            on_plot.append(paint)

    if legend_pos in ("r", "l"):
        max_item_w = 0.0
        for name, *_ in items:
            max_item_w = max(max_item_w, sw_w + gap + fm.horizontalAdvance(name))
        leg_w = min(max_item_w + pad * 2, chart_rect.width() * 0.35)

        if legend_pos == "r":
            leg_rect = QRectF(
                chart_rect.right() - leg_w,
                chart_rect.top(),
                leg_w,
                chart_rect.height(),
            )
            rem_rect.setRight(chart_rect.right() - leg_w - pad)
        else:
            leg_rect = QRectF(
                chart_rect.left(),
                chart_rect.top(),
                leg_w,
                chart_rect.height(),
            )
            rem_rect.setLeft(chart_rect.left() + leg_w + pad)

        # Draw vertical items centered vertically
        row_h = max(sw_size + gap * 2, fm.height() + 3.0)
        total_h = len(items) * row_h - gap
        cur_y = (
            leg_rect.top() + pad
            if top_aligned
            else max(leg_rect.top() + pad, leg_rect.center().y() - total_h / 2.0)
        )
        x0 = leg_rect.left() + pad
        edge = gap + max(0.0, text_h - sw_size) / 2.0
        box = QRectF(leg_rect.left(), cur_y - edge, leg_w, total_h - gap + 2.0 * edge)
        if place is not None:
            box = place(box)
            paint_placed(box, across=False)
            return _beside(rem_rect, box, legend_pos, pad)
        if paint_box is not None:
            paint_box(box.intersected(leg_rect))

        # Entries that do not fit are left out, as in Office: a chart can have hundreds.
        painter.save()
        painter.setClipRect(leg_rect, Qt.ClipOperation.IntersectClip)
        for i, (name, col, *sym) in enumerate(items):
            if i and cur_y + (sw_size + text_h) / 2.0 > leg_rect.bottom():
                break
            _draw_swatch(painter, QRectF(x0, cur_y, sw_w, sw_size), col, sym)

            painter.setPen(QPen(text_color or QColor("#333333")))
            text_rect = QRectF(
                x0 + sw_w + gap,
                cur_y + (sw_size - text_h) / 2.0,
                leg_rect.width() - pad * 2 - sw_w - gap,
                text_h,
            )
            align = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            painter.drawText(text_rect, align, name)
            cur_y += row_h
        painter.restore()

    elif legend_pos in ("b", "t"):
        line_h = sw_size + gap
        leg_h = line_h + pad * 2

        if legend_pos == "b":
            leg_rect = QRectF(
                chart_rect.left(),
                chart_rect.bottom() - leg_h,
                chart_rect.width(),
                leg_h,
            )
            rem_rect.setBottom(chart_rect.bottom() - leg_h - pad)
        else:
            leg_rect = QRectF(chart_rect.left(), chart_rect.top(), chart_rect.width(), leg_h)
            rem_rect.setTop(chart_rect.top() + leg_h + pad)

        # Measure horizontal layout
        item_widths = [sw_w + gap + fm.horizontalAdvance(name) for name, *_ in items]
        total_w = sum(item_widths) + max(0, len(items) - 1) * item_spacing
        cur_x = max(leg_rect.left() + pad, leg_rect.center().x() - total_w / 2.0)
        cur_y = leg_rect.center().y() - sw_size / 2.0
        box_h = max(sw_size, text_h) + gap * 2.0
        top = leg_rect.center().y() - box_h / 2.0
        box = QRectF(cur_x - pad, top, total_w + pad * 2.0, box_h)
        if place is not None:
            box = place(box)
            paint_placed(box, across=True)
            return _beside(rem_rect, box, legend_pos, pad)
        if paint_box is not None:
            paint_box(box.intersected(chart_rect))

        for (name, col, *sym), iw in zip(items, item_widths, strict=False):
            _draw_swatch(painter, QRectF(cur_x, cur_y, sw_w, sw_size), col, sym)

            painter.setPen(QPen(text_color or QColor("#333333")))
            text_rect = QRectF(
                cur_x + sw_w + gap,
                cur_y + (sw_size - text_h) / 2.0,
                iw - sw_w - gap,
                text_h,
            )
            align = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            painter.drawText(text_rect, align, name)
            cur_x += iw + item_spacing

    return rem_rect


def _beside(area: QRectF, box: QRectF, side: str, pad: float) -> QRectF:
    """``area`` without what a legend ``box`` placed by hand takes of it at its ``side``.

    A box far from its side, which would take more than half, takes nothing.
    """
    left, top, right, bottom = area.left(), area.top(), area.right(), area.bottom()
    if side == "r":
        right = min(right, box.left() - pad)
    elif side == "l":
        left = max(left, box.right() + pad)
    elif side == "b":
        bottom = min(bottom, box.top() - pad)
    else:
        top = max(top, box.bottom() + pad)
    rest = QRectF(left, top, right - left, bottom - top)
    if rest.width() < area.width() / 2.0 or rest.height() < area.height() / 2.0:
        return area
    return rest


#: Least height of a line in a legend given a box by hand, in sizes of its font.
_TIGHTEST_LINE = 1.05


def _draw_placed_items(
    painter: QPainter,
    items: Sequence[LegendItem],
    box: QRectF,
    text_color: QColor | None,
    key_w: float,
    key_h: float,
    text_h: float,
    *,
    across: bool = False,
) -> None:
    """Fill the ``box`` a legend is given by hand with its items, spread over its height.

    They stand below each other, in more columns only when there is no height for that. Those
    of a legend that runs ``across`` stand side by side as far as there is width.
    """
    gap = 4.0
    fm = QFontMetricsF(painter.font())
    item_w = key_w + gap + max(fm.horizontalAdvance(name) for name, *_ in items)
    fitting = max(1, int((box.width() + gap) / (item_w + 2.0 * gap)))
    if across:
        n_cols = min(len(items), fitting)
    else:
        n_lines = max(1, int(box.height() / text_h))
        n_cols = min(fitting, math.ceil(len(items) / n_lines))
    n_rows = math.ceil(len(items) / n_cols)
    row_h = max(text_h, box.height() / n_rows)
    if not across and n_rows * text_h > box.height():
        # Office sets the lines closer before it leaves entries out (#1338), here down to
        # little more than the size of the font.
        if box.height() / n_rows >= QFontInfo(painter.font()).pixelSize() * _TIGHTEST_LINE:
            row_h = box.height() / n_rows
    col_w = box.width() / n_cols
    # The keys keep some space at the left, where the names leave it.
    pad = max(2.0, min(8.0, (col_w - item_w) / 2.0))
    if across:
        pad = max(2.0, (col_w - item_w) / 2.0)
    align = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    painter.save()
    painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
    for i, (name, col, *sym) in enumerate(items):
        row, column = divmod(i, n_cols)
        middle = box.top() + (row + 0.5) * row_h
        if row and middle + min(text_h, row_h) / 2.0 > box.bottom() + 0.5:
            break  # what does not fit is left out, as in a legend of its own place
        x = box.left() + column * col_w + pad
        _draw_swatch(painter, QRectF(x, middle - key_h / 2.0, key_w, key_h), col, sym)
        painter.setPen(QPen(text_color or QColor("#333333")))
        left = x + key_w + gap
        room = box.left() + (column + 1) * col_w - left
        painter.drawText(QRectF(left, middle - text_h / 2.0, room, text_h), align, name)
    painter.restore()


def states_percent(series: Any, ci: int) -> bool:
    """Whether the label of point ``ci`` has a number format of its own for percents."""
    look = _label_look(series, ci)
    return bool(look.get("fmtOwn")) and "%" in str(look.get("fmt") or "")


def _label_look(series: Any, ci: int) -> dict[str, Any]:
    """The number format of the label of point ``ci``: its own, else that of its series."""
    whole = series.lbl or {}
    point = (whole.get("pts") or {}).get(str(ci)) or {}
    return point if point.get("fmt") else whole


def label_text(
    chart: Any,
    series: Any,
    ci: int,
    value: float,
    pct: float | None = None,
    kind: str | None = None,
) -> str:
    """Data label for point ``ci`` as Chart Options > Data Labels asks for.

    ``kind`` overrides the chart's label content; parts joined by "+" are listed with the
    separator of the label, else of its series, else a comma, as Office does.
    """
    whole = series.lbl or {}
    point = (whole.get("pts") or {}).get(str(ci)) or {}
    if own := point.get("text"):
        return str(own)  # typed in by a person in place of the values
    look = _label_look(series, ci)
    kind = kind or getattr(chart, "lbl_kind", "") or "value"
    if "+" in kind:
        parts = [label_text(chart, series, ci, value, pct, k) for k in kind.split("+")]
        sep = point.get("sep", whole.get("sep"))
        sep = ", " if sep is None else str(sep).replace("\r\n", "\n").replace("\r", "\n")
        return sep.join(p for p in parts if p)
    if kind == "series":
        return str(series.name or "")
    if kind == "category":
        cats = chart.cats or []
        return str(cats[ci]) if ci < len(cats) else ""
    if kind == "percent" and pct is not None:
        return value_text(pct, look if look.get("fmtOwn") else None, percent=True)
    return value_text(value, look)


def smooth_path(pts: list[QPointF]) -> QPainterPath:
    """Catmull-Rom curve through ``pts`` (the "smoothed line" option)."""
    path = QPainterPath()
    if not pts:
        return path
    path.moveTo(pts[0])
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else p2
        c1 = QPointF(p1.x() + (p2.x() - p0.x()) / 6.0, p1.y() + (p2.y() - p0.y()) / 6.0)
        c2 = QPointF(p2.x() - (p3.x() - p1.x()) / 6.0, p2.y() - (p3.y() - p1.y()) / 6.0)
        path.cubicTo(c1, c2, p2)
    return path
