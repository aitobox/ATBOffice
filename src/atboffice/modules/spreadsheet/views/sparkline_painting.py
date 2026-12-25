# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drawing sparklines behind the text of their cells (#970)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from atboffice.modules.spreadsheet.models.sparklines import Sparkline, SparklineGroup
from atboffice.modules.spreadsheet.tools.chart_builder import resolve_range

#: Cells of one sparkline that are read; a longer range has more points than pixels.
MAX_POINTS = 10_000
_PAD = 2.0
_PX_PER_PT = 96.0 / 72.0


def values_of(
    group: SparklineGroup, item: Sparkline, workbook: Any, sheet: Any
) -> list[float | None]:
    """The numbers ``item`` shows; None is a gap."""
    found = resolve_range(item.source, workbook, sheet) if item.source else None
    if found is None:
        return []
    source, (r1, c1, r2, c2) = found
    if (r2 - r1 + 1) * (c2 - c1 + 1) > MAX_POINTS:
        return []
    geo = source.geometry
    out: list[float | None] = []
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            if not group.flag("displayHidden") and (r in geo.hidden_rows or c in geo.hidden_cols):
                continue
            value = source.get_cell_value(r, c)
            if isinstance(value, int | float) and not isinstance(value, bool):
                out.append(float(value))
            elif value in (None, "") and group.attrs.get("displayEmptyCellsAs", "zero") != "zero":
                out.append(None)
            else:
                out.append(0.0)  # text counts as zero, and so does an empty cell if asked for
    return out


def _limits(
    group: SparklineGroup, values: list[float], shared: tuple[float, float] | None
) -> tuple[float, float]:
    lo, hi = min(values), max(values)
    for name, manual in (("minAxisType", "manualMin"), ("maxAxisType", "manualMax")):
        how = group.attrs.get(name, "individual")
        low = name == "minAxisType"
        if how == "group" and shared is not None:
            lo, hi = (shared[0], hi) if low else (lo, shared[1])
        elif how == "custom":
            own = group.number(manual, lo if low else hi)
            lo, hi = (own, hi) if low else (lo, own)
    return lo, max(lo, hi)


def _shared_limits(group: SparklineGroup, workbook: Any, sheet: Any) -> tuple[float, float] | None:
    if "group" not in (group.attrs.get("minAxisType"), group.attrs.get("maxAxisType")):
        return None
    numbers = [
        v for item in group.items for v in values_of(group, item, workbook, sheet) if v is not None
    ]
    return (min(numbers), max(numbers)) if numbers else None


def _color(group: SparklineGroup, tag: str, default: str) -> QColor:
    return QColor(group.shown.get(tag) or default)


def _point_color(
    group: SparklineGroup, i: int, values: list[float | None], base: QColor | None
) -> QColor | None:
    """The colour of point ``i``: that of what it is marked as, else ``base``."""
    numbers = [v for v in values if v is not None]
    known = [k for k, v in enumerate(values) if v is not None]
    v = values[i]
    for flag, tag, applies in (
        ("high", "colorHigh", v == max(numbers)),
        ("low", "colorLow", v == min(numbers)),
        ("first", "colorFirst", i == known[0]),
        ("last", "colorLast", i == known[-1]),
        ("negative", "colorNegative", v is not None and v < 0),
    ):
        if applies and group.flag(flag):
            return _color(group, tag, "#D00000")
    return base


def paint_sparkline(
    painter: QPainter,
    group: SparklineGroup,
    values: list[float | None],
    rect: QRectF,
    shared: tuple[float, float] | None = None,
) -> None:
    """Draw ``values`` as the kind of ``group`` in ``rect``."""
    numbers = [v for v in values if v is not None]
    box = rect.adjusted(_PAD, _PAD, -_PAD, -_PAD)
    if not numbers or box.width() < 2 or box.height() < 2:
        return
    if group.flag("rightToLeft"):
        values = values[::-1]
    series = _color(group, "colorSeries", "#376092")
    painter.save()
    painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
    if group.kind == "line":
        _paint_line(painter, group, values, box, _limits(group, numbers, shared), series)
    else:
        _paint_bars(painter, group, values, box, _limits(group, numbers, shared), series)
    painter.restore()


def _paint_bars(
    painter: QPainter,
    group: SparklineGroup,
    values: list[float | None],
    box: QRectF,
    limits: tuple[float, float],
    series: QColor,
) -> None:
    slot = box.width() / len(values)
    gap = min(slot * 0.2, 2.0)
    if group.kind == "win_loss":
        base = box.center().y()
        heights = [0.0 if not v else box.height() / 2.0 * (1 if v > 0 else -1) for v in values]
    else:
        lo, hi = limits
        # All on one side of zero: bars start at the lowest value, which keeps a sliver.
        floor, top = min(lo, 0.0) if hi <= 0 or lo < 0 else lo, max(hi, 0.0) if lo < 0 else hi
        span = (top - floor) or 1.0
        zero = max(floor, min(0.0, top)) if lo < 0 else floor
        base = box.bottom() - (zero - floor) / span * box.height()
        heights = []
        for v in values:
            tall = 0.0 if v is None else (min(max(v, floor), top) - zero) / span * box.height()
            if v is not None and v != 0 and abs(tall) < 1.0:
                tall = -1.0 if v < 0 else 1.0
            heights.append(tall)
    for i, tall in enumerate(heights):
        if tall:
            bar = QRectF(box.left() + i * slot + gap / 2.0, base, slot - gap, -tall).normalized()
            painter.fillRect(bar, _point_color(group, i, values, series) or series)
    if group.flag("displayXAxis") and min(v for v in values if v is not None) < 0:
        painter.setPen(QPen(_color(group, "colorAxis", "#000000"), 1))
        painter.drawLine(QPointF(box.left(), base), QPointF(box.right(), base))


def _paint_line(
    painter: QPainter,
    group: SparklineGroup,
    values: list[float | None],
    box: QRectF,
    limits: tuple[float, float],
    series: QColor,
) -> None:
    lo, hi = limits
    span = hi - lo

    def at(i: int, v: float) -> QPointF:
        share = i / (len(values) - 1) if len(values) > 1 else 0.5
        x = box.left() + box.width() * share
        level = (min(max(v, lo), hi) - lo) / span if span else 0.5
        return QPointF(x, box.bottom() - level * box.height())

    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if group.flag("displayXAxis") and lo < 0 < hi:
        painter.setPen(QPen(_color(group, "colorAxis", "#000000"), 1))
        painter.drawLine(at(0, 0.0), at(len(values) - 1, 0.0))
    path = QPainterPath()
    pen_down = False
    joined = group.attrs.get("displayEmptyCellsAs") == "span"
    for i, v in enumerate(values):
        if v is None:
            pen_down = pen_down and joined
            continue
        if pen_down:
            path.lineTo(at(i, v))
        else:
            path.moveTo(at(i, v))
        pen_down = True
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(series, max(1.0, group.number("lineWeight", 0.75) * _PX_PER_PT)))
    painter.drawPath(path)
    painter.setPen(Qt.PenStyle.NoPen)
    plain = _color(group, "colorMarkers", "#D00000") if group.flag("markers") else None
    if len(values) == 1:
        plain = plain or series  # one point has no line to show it
    for i, v in enumerate(values):
        color = _point_color(group, i, values, plain) if v is not None else None
        if color is not None and v is not None:
            painter.setBrush(color)
            painter.drawEllipse(at(i, v), 2.0, 2.0)


def paint_sheet_sparklines(
    painter: QPainter, sheet: Any, workbook: Any, cell_box: Any, cells: tuple[int, int, int, int]
) -> None:
    """Draw the sparklines of ``sheet`` in the shown ``cells`` (r1, r2, c1, c2).

    ``cell_box(r1, c1, r2, c2)`` gives the rectangle of a cell or merge.
    """
    r1, r2, c1, c2 = cells
    for group in sheet.sparklines:
        shared: tuple[float, float] | None = None
        looked = False
        for item in group.items:
            at = item.at
            if at is None:
                continue
            area = (sheet.get_merge_range(*at) if sheet.merges else None) or (*at, *at)
            if area[2] < r1 or area[0] > r2 or area[3] < c1 or area[1] > c2:
                continue
            if not looked:
                shared, looked = _shared_limits(group, workbook, sheet), True
            box: QRect = cell_box(*area)
            values = values_of(group, item, workbook, sheet)
            paint_sparkline(painter, group, values, QRectF(box), shared)
