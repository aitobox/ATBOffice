# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The date axis of a chart (``c:dateAx``): points stand where their dates are (#1218)."""

from __future__ import annotations

import dataclasses
import logging
import math
from typing import Any

from atboffice.drawing.numfmt import _is_date_format, date_to_serial, serial_to_parts
from atboffice.modules.presentation.chart.categories import category_text, number_source
from atboffice.modules.presentation.chart.model import STACKED_AREAS, ChartData, SeriesData

logger = logging.getLogger(__name__)

UNITS = ("days", "months", "years")
_KINDS = ("col", "bar", "line", "area", "combo", "stock")
#: More places than this would only cost time; the dates are then shown one by one.
_MOST_PLACES = 4000


def read_date_axis(axis: Any, source: dict[str, Any], ns: dict[str, str]) -> str:
    """The base unit of a ``c:dateAx``, "auto" without one; "" for any other axis.

    ``source`` is what the labels were made from (see ``read_categories``): as in Office,
    an axis of text or plain numbers is an ordinary one.
    """
    if axis is None or axis.tag.rsplit("}", 1)[-1] != "dateAx":
        return ""
    if not _is_date_format(str(source.get("code") or "")):
        return ""
    unit = axis.find("c:baseTimeUnit", ns)
    value = unit.get("val", "days") if unit is not None else "auto"
    return value if value in UNITS else "auto"


def _auto_unit(days: list[int]) -> str:
    """The unit Office takes: the largest one that keeps the closest two dates apart."""
    ordered = sorted(set(days))
    closest = min((b - a for a, b in zip(ordered, ordered[1:], strict=False)), default=0)
    return "years" if closest >= 365 else "months" if closest >= 28 else "days"


def _place(day: int, unit: str, date1904: bool) -> int:
    """The number of the day, month or year that ``day`` is in."""
    if unit == "days":
        return day
    parts = serial_to_parts(day, date1904)
    return parts.year if unit == "years" else parts.year * 12 + parts.month - 1


def _label(place: int, unit: str, code: str, date1904: bool) -> str:
    """The first day of a place, in the format of the axis."""
    serial = place
    if unit == "months":
        serial = date_to_serial(place // 12, place % 12 + 1, 1, date1904)
    elif unit == "years":
        serial = date_to_serial(place, 1, 1, date1904)
    return category_text(serial, code, date1904)


def _between(values: list[float], bridged: set[int]) -> list[float]:
    """``values`` with the ``bridged`` places on a straight line between their neighbours."""
    out = list(values)
    known = [i for i in range(len(values)) if i not in bridged]
    for a, b in zip(known, known[1:], strict=False):
        first, last = (0.0 if math.isnan(values[k]) else values[k] for k in (a, b))
        for i in range(a + 1, b):
            out[i] = first + (last - first) * (i - a) / (b - a)
    return out


def _moved(series: SeriesData, spots: dict[int, int], count: int, kind: str) -> SeriesData:
    """``series`` with the point ``i`` at ``spots[i]`` of ``count`` places."""
    vals = [math.nan] * count
    for i, spot in spots.items():
        if i < len(series.vals):
            vals[spot] = series.vals[i]
    bridged = set(range(count)) - set(spots.values())
    if (series.plot_kind() if kind == "combo" else kind).startswith("area"):
        vals = _between(vals, bridged)
    # Values without a date have no place, but Office counts them for the value axis.
    vals += [v for i, v in enumerate(series.vals) if i not in spots and not math.isnan(v)]
    lbl = series.lbl
    if lbl and lbl.get("pts"):
        pts = lbl["pts"].items()
        lbl = {**lbl, "pts": {str(spots[int(i)]): p for i, p in pts if int(i) in spots}}
    colors = {spots[i]: c for i, c in series.point_colors.items() if i in spots}
    return dataclasses.replace(
        series, vals=vals, bridged=frozenset(bridged), lbl=lbl, point_colors=colors
    )


def on_date_axis(chart: ChartData) -> ChartData:
    """``chart`` with a category for every day, month or year from its first date to its last.

    It is for painting only. The chart itself is returned when it has no date axis, or one
    that cannot be shown this way: two points in one place, or far too many places.
    """
    unit = str((chart.ax.get("c") or {}).get("date") or "")
    source = number_source(chart.ax, chart.cats) if unit else None
    if source is None or not chart.kind.startswith(_KINDS):
        return chart
    if chart.data_table or chart.cat_groups:
        return chart
    if chart.view3d and not chart.kind.startswith(("col", "bar", *STACKED_AREAS)):
        return chart
    date1904 = bool(source.get("date1904"))
    code = str(source.get("code") or "")
    try:
        days = {i: math.floor(float(v)) for i, v in enumerate(source["vals"]) if v != ""}
        if not days:
            return chart
        if unit not in UNITS:
            unit = _auto_unit(list(days.values()))
        places = {i: _place(day, unit, date1904) for i, day in days.items()}
        first, last = min(places.values()), max(places.values())
        count = last - first + 1
        if count > _MOST_PLACES or len(set(places.values())) < len(places):
            return chart
        cats = [_label(first + k, unit, code, date1904) for k in range(count)]
    except (ValueError, OverflowError):
        logger.debug("The dates of a chart axis cannot be placed", exc_info=True)
        return chart
    spots = {i: place - first for i, place in places.items()}
    series = [_moved(s, spots, count, chart.kind) for s in chart.series]
    return dataclasses.replace(chart, cats=cats, series=series)
