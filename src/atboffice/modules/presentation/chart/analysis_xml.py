# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Trendlines, error bars and 3-D walls of a chart in DrawingML (#881).

``SeriesData.trend`` and ``SeriesData.err`` hold them; ``analysis`` draws them.
"""

from __future__ import annotations

import html
import logging
from typing import Any

from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

TREND_TYPES = ("linear", "exp", "log", "poly", "power", "movingAvg")
ERROR_TYPES = ("stdErr", "percentage", "stdDev", "fixedVal")

#: Flat, unstacked kinds whose series can carry trendlines and error bars, as in Excel.
ANALYSIS_KINDS = frozenset({"col", "bar", "line", "lineMarkers", "area", "scatter", "bubble"})


def can_analyse(chart: Any) -> bool:
    """Whether Excel offers trendlines and error bars for this chart type."""
    return chart.kind in ANALYSIS_KINDS and chart.view3d is None and chart.bar_shape == "box"


def analysis_xml(chart: Any, series: Any) -> str:
    """``c:trendline`` and ``c:errBars`` of a series, in schema order."""
    if not can_analyse(chart):
        return ""
    out = ""
    if series.trend in TREND_TYPES:
        extra = {"poly": '<c:order val="2"/>', "movingAvg": '<c:period val="2"/>'}
        out += (
            f'<c:trendline><c:trendlineType val="{series.trend}"/>{extra.get(series.trend, "")}'
            '<c:dispRSqr val="0"/><c:dispEq val="0"/></c:trendline>'
        )
    kind = (series.err or {}).get("type")
    if kind in ERROR_TYPES:
        # Only a scatter or bubble chart has two directions to choose from.
        direction = '<c:errDir val="y"/>' if chart.kind in ("scatter", "bubble") else ""
        value = "" if kind == "stdErr" else f'<c:val val="{float(series.err.get("val", 1)):g}"/>'
        out += (
            f'<c:errBars>{direction}<c:errBarType val="both"/><c:errValType val="{kind}"/>'
            f'<c:noEndCap val="0"/>{value}</c:errBars>'
        )
    return out


def parse_trend(ser: ET.Element, ns: dict[str, str]) -> str:
    """The type of a series' first trendline, or ""."""
    el = ser.find("c:trendline/c:trendlineType", ns)
    kind = str(el.get("val", "linear")) if el is not None else ""
    return kind if kind in TREND_TYPES else ""


def parse_error_bars(ser: ET.Element, ns: dict[str, str]) -> dict[str, Any] | None:
    """The vertical error bars of a series; custom ones (cell ranges) are not modelled."""
    for bars in ser.findall("c:errBars", ns):
        direction = bars.find("c:errDir", ns)
        if direction is not None and direction.get("val") == "x":
            continue
        kind_el = bars.find("c:errValType", ns)
        kind = str(kind_el.get("val", "fixedVal")) if kind_el is not None else "fixedVal"
        if kind not in ERROR_TYPES:
            return None
        value = bars.find("c:val", ns)
        try:
            amount = float(value.get("val", "1")) if value is not None else 1.0
        except ValueError:
            logger.debug("Ignoring malformed error bar amount", exc_info=True)
            amount = 1.0
        return {"type": kind, "val": amount}
    return None


def walls_xml(chart: Any) -> str:
    """``c:floor``, ``c:sideWall`` and ``c:backWall`` of a 3-D chart with fills of its own."""
    if chart.view3d is None:
        return ""

    def part(tag: str, spec: dict[str, Any] | None) -> str:
        if not spec:
            return ""
        color = html.escape(str(spec.get("c") or "#FFFFFF").lstrip("#")[:6].upper())
        fill = (
            "<a:noFill/>"
            if spec.get("t") == "none"
            else f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
        )
        return f'<c:{tag}><c:thickness val="0"/><c:spPr>{fill}</c:spPr></c:{tag}>'

    return part("floor", chart.floor) + part("sideWall", chart.wall) + part("backWall", chart.wall)
