# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The charts embedded in ``.xls`` sheets as Ledger chart data (#1003).

A chart keeps its type, its series with their ranges and colours, its titles and its legend,
which is what the Chart Wizard sets. The painter supplies the rest.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.spreadsheet.io.xls_formulas import FormulaTokenError, decode_formula
from atboffice.modules.spreadsheet.io.xls_records import Record, XlsRecords
from atboffice.modules.spreadsheet.tools.chart_builder import (
    CH_PALETTE,
    _label,
    build_chart_data,
    resolve_range,
)

_BEGIN, _END = 0x1033, 0x1034
_SERIES, _SERIESTEXT, _BRAI, _SERTOCRT, _SERPARENT = 0x1003, 0x100D, 0x1051, 0x1045, 0x104A
_DATAFORMAT, _AREAFORMAT, _LINEFORMAT = 0x1006, 0x100A, 0x1007
_CHARTFORMAT, _TEXT, _OBJECTLINK, _LEGEND, _CHART3D = 0x1014, 0x1025, 0x1027, 0x1015, 0x103A
_BAR, _LINE, _PIE, _AREA, _SCATTER = 0x1017, 0x1018, 0x1019, 0x101A, 0x101B
_RADAR, _SURFACE, _RADARAREA = 0x103E, 0x103F, 0x1040
_SIINDEX, _NUMBER, _LABEL = 0x1065, 0x0203, 0x0204

_LEGEND_PLACES = {0: "bottom", 1: "corner", 2: "top", 3: "right", 4: "left"}
_TITLE_OF = {1: "title", 2: "y_axis_title", 3: "x_axis_title"}


@dataclass
class _Series:
    name: str = ""
    values: str = ""
    categories: str = ""
    group: int = 0
    trend: bool = False
    area_colour: str | None = None
    line_colour: str | None = None


@dataclass
class _Text:
    text: str = ""
    role: str = ""


@dataclass
class _Chart:
    series: list[_Series] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)
    texts: list[_Text] = field(default_factory=list)
    legend: str | None = None
    view_3d: tuple[int, int] | None = None


def _stacked(kind: str, flags: int, stacked: int, percent: int) -> str:
    if flags & percent:
        return kind + "Pct"
    return kind + "Stacked" if flags & stacked else kind


def _group_kind(rec: Record) -> str | None:
    """The chart kind of the record that states a group's type."""
    data = rec.data
    if rec.type == _BAR:
        (flags,) = struct.unpack_from("<H", data, 4)
        return _stacked("bar" if flags & 1 else "col", flags, 2, 4)
    if rec.type == _LINE:
        return "lineStacked" if struct.unpack_from("<H", data)[0] & 1 else "line"
    if rec.type == _PIE:
        return "doughnut" if struct.unpack_from("<H", data, 2)[0] else "pie"
    if rec.type == _AREA:
        return "areaStacked" if struct.unpack_from("<H", data)[0] & 1 else "area"
    if rec.type == _SCATTER:
        bubble = len(data) >= 6 and struct.unpack_from("<H", data, 4)[0] & 1
        return "bubble" if bubble else "scatter"
    return {_RADAR: "radar", _RADARAREA: "radarFilled", _SURFACE: "surface"}.get(rec.type)


def _rgb(data: bytes, automatic: bool) -> str | None:
    return None if automatic else "#{:02X}{:02X}{:02X}".format(*data[:3])


def _source(book: XlsRecords, data: bytes) -> tuple[int, str]:
    """What a BRAI record links and the range it links it to."""
    what, how = data[0], data[1]
    (size,) = struct.unpack_from("<H", data, 6)
    if how != 2 or not size:
        return what, ""
    try:
        return what, decode_formula(book, data[8 : 8 + size])
    except FormulaTokenError:
        return what, ""


def _read(book: XlsRecords, records: Iterable[Record]) -> _Chart:
    chart = _Chart()
    # The record whose BEGIN .. END block the current one is in
    blocks: list[int] = []
    previous = 0
    last_link = -1
    for rec in records:
        data = rec.data
        kind = _group_kind(rec)
        if rec.type == _BEGIN:
            blocks.append(previous)
        elif rec.type == _END:
            if blocks:
                blocks.pop()
        elif rec.type == _SERIES:
            chart.series.append(_Series())
        elif rec.type == _TEXT:
            chart.texts.append(_Text())
        elif rec.type == _CHARTFORMAT:
            chart.kinds.append("")
        elif kind is not None and chart.kinds:
            chart.kinds[-1] = kind
        elif rec.type == _LEGEND:
            chart.legend = _LEGEND_PLACES.get(data[16], "right")
        elif rec.type == _CHART3D:
            chart.view_3d = struct.unpack_from("<hh", data)
        elif rec.type == _OBJECTLINK and chart.texts:
            chart.texts[-1].role = _TITLE_OF.get(struct.unpack_from("<H", data)[0], "")
        elif _SERIES in blocks:
            series = chart.series[-1]
            if rec.type == _BRAI:
                last_link, ref = _source(book, data)
                if last_link == 0 and ref:
                    series.name = "=" + ref
                elif last_link == 1:
                    series.values = ref
                elif last_link == 2:
                    series.categories = ref
            elif rec.type == _SERIESTEXT and last_link == 0 and not series.name:
                series.name = book.string(data, 3, data[2])[0]
            elif rec.type == _SERTOCRT:
                (series.group,) = struct.unpack_from("<H", data)
            elif rec.type == _SERPARENT:
                series.trend = True
        elif rec.type == _SERIESTEXT and blocks and blocks[-1] == _TEXT:
            chart.texts[-1].text = book.string(data, 3, data[2])[0]
        previous = rec.type
    return chart


def _colours(records: Iterable[Record], chart: _Chart) -> None:
    """The fill and line colour of whole series, where they were chosen by hand."""
    series: _Series | None = None
    for rec in records:
        if rec.type == _DATAFORMAT:
            point, index = struct.unpack_from("<HH", rec.data)
            known = point == 0xFFFF and index < len(chart.series)
            series = chart.series[index] if known else None
        elif series is not None and rec.type == _AREAFORMAT:
            (flags,) = struct.unpack_from("<H", rec.data, 10)
            series.area_colour = _rgb(rec.data, bool(flags & 1))
        elif series is not None and rec.type == _LINEFORMAT:
            (flags,) = struct.unpack_from("<H", rec.data, 8)
            series.line_colour = _rgb(rec.data, bool(flags & 1))


def _cached(book: XlsRecords, records: Iterable[Record]) -> dict[int, dict[int, list[Any]]]:
    """The last values Excel drew, kept in the chart: 1 values, 2 categories; by series."""
    found: dict[int, dict[int, list[Any]]] = {}
    what = 0
    for rec in records:
        if rec.type == _SIINDEX:
            (what,) = struct.unpack_from("<H", rec.data)
        elif rec.type in (_NUMBER, _LABEL) and what:
            row, column = struct.unpack_from("<HH", rec.data)
            if rec.type == _NUMBER:
                (value,) = struct.unpack_from("<d", rec.data, 6)
            else:
                (count,) = struct.unpack_from("<H", rec.data, 6)
                value = book.string(rec.data, 8, count)[0]
            values = found.setdefault(what, {}).setdefault(column, [])
            values += [None] * (row + 1 - len(values))
            values[row] = value
    return found


def _use_cache(
    book: XlsRecords, records: list[Record], chart: _Chart, data: dict[str, Any]
) -> list[_Series]:
    """Fill ``data`` with the kept values: the cells are gone or in another workbook."""
    cache = _cached(book, records)
    shown = []
    for index, series in enumerate(chart.series):
        values = cache.get(1, {}).get(index)
        if series.trend or not values:
            continue
        shown.append(series)
        name = "" if series.name.startswith("=") else series.name
        data["series"].append(
            {
                "name": name or f"系列{len(shown)}",
                "vals": [v if isinstance(v, float) else 0.0 for v in values],
                "color": CH_PALETTE[(len(shown) - 1) % len(CH_PALETTE)],
            }
        )
    if shown:
        labels = next(iter(cache.get(2, {}).values()), [])
        count = max(len(s["vals"]) for s in data["series"])
        data["cats"] = [
            str(i + 1) if i >= len(labels) or labels[i] is None else _label(labels[i])
            for i in range(count)
        ]
        del data["source"]
    return shown


def _is_line(chart: _Chart, series: _Series) -> bool:
    group = chart.kinds[series.group] if series.group < len(chart.kinds) else ""
    return group.startswith("line")


def _set_x_values(data: dict[str, Any], shown: list[_Series], workbook: Any) -> None:
    """The numbers along the X axis of a scatter chart; without any, points are counted."""
    for target, series in zip(data["series"], shown):
        found = resolve_range(series.categories, workbook)
        if found is None:
            continue
        cells, (r1, c1, r2, c2) = found
        values = [cells.get_cell_value(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
        if values and all(isinstance(v, (int, float)) for v in values):
            target["xs"] = [float(v) for v in values]


def read_chart(
    book: XlsRecords, records: list[Record], workbook: Any, sheet: Any
) -> dict[str, Any] | None:
    """Ledger chart data for the chart substream ``records``; None when it has no series.

    The cells must be in ``workbook`` already: the data holds the numbers of the ranges.
    """
    chart = _read(book, records)
    _colours(records, chart)
    drawn = [s for s in chart.series if not s.trend]
    shown = [s for s in drawn if resolve_range(s.values, workbook) is not None]
    kinds = [k for k in chart.kinds if k]
    kind = kinds[0] if kinds else "col"
    if kind == "col" and {_is_line(chart, s) for s in shown} == {False, True}:
        kind = "combo"
    spec: dict[str, Any] = {
        "type": kind,
        "custom_series": [
            {"name": s.name, "values": s.values, "x_values": s.categories} for s in shown
        ],
        "show_legend": chart.legend is not None,
        "legend_placement": chart.legend or "right",
    }
    for text in chart.texts:
        if text.role and text.text:
            spec[text.role] = text.text
    data = build_chart_data(spec, workbook, sheet)
    if not data["series"]:
        shown = _use_cache(book, records, chart, data)
    if not data["series"]:
        return None
    if kind == "combo":  # Ledger draws the lines of a combination on an axis of their own
        for target, series in zip(data["series"], shown):
            target["secondary"] = _is_line(chart, series)
    data["bg"] = {"c": "#FFFFFF"}
    if kind in ("scatter", "bubble"):
        _set_x_values(data, shown, workbook)
    if chart.view_3d is not None:
        turn, tilt = chart.view_3d
        data["view3D"] = {"rotX": tilt, "rotY": 0 if kind == "pie" else turn, "depth": 100}
    if len(data["series"]) == len(shown):
        by_line = kind.startswith(("line", "scatter", "radar"))
        for target, series in zip(data["series"], shown):
            line = kind == "combo" and _is_line(chart, series)
            colour = series.line_colour if by_line or line else series.area_colour
            if colour:
                target["color"] = colour
    return data
