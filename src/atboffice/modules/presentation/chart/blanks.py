# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Blank points of a chart: read by their index, and drawn as the chart asks for (#1218).

A blank value is ``nan`` in ``SeriesData.vals`` and ``None`` in the dictionary of a chart.
The renderers get neither: :func:`with_gaps` gives them 0 there and names the points that
are not drawn in ``SeriesData.gaps``.
"""

from __future__ import annotations

import dataclasses
import logging
import math
from typing import Any

from atboffice.modules.presentation.chart.model import ChartData, SeriesData

logger = logging.getLogger(__name__)

#: ``c:dispBlanksAs``: leave a gap, join the points around it, or draw it as zero.
MODES = ("gap", "span", "zero")
#: Rows of a worksheet: no cache has a point past it, whatever a damaged file says.
_MOST_POINTS = 1_048_576


def points_by_index(source: Any, ns: dict[str, str]) -> list[Any]:
    """The ``c:pt`` elements in ``source``, each at its ``idx``; None where there is none.

    The blanks after the last point are left out.
    """
    if source is None:
        return []
    found: dict[int, Any] = {}
    for pt in source.findall(".//c:pt", ns):
        try:
            idx = int(pt.get("idx", len(found)))
        except ValueError:
            logger.debug("Ignoring a chart point with a malformed index", exc_info=True)
            continue
        if 0 <= idx < _MOST_POINTS:
            found[idx] = pt
    return [found.get(i) for i in range(max(found, default=-1) + 1)]


def read_values(source: Any, ns: dict[str, str]) -> list[float]:
    """The numbers of a ``c:val``; ``nan`` where the file has no point."""
    values = []
    for pt in points_by_index(source, ns):
        node = pt.find("c:v", ns) if pt is not None else None
        if node is None:
            values.append(math.nan)
            continue
        try:
            values.append(float(node.text or "0"))
        except ValueError:
            values.append(0.0)
    return values


def read_mode(chart_elem: Any, ns: dict[str, str]) -> str:
    """How the chart draws blanks; a gap, as in a new chart, unless the file says so."""
    el = chart_elem.find("c:dispBlanksAs", ns)
    mode = el.get("val", "zero") if el is not None else "gap"
    return mode if mode in MODES else "gap"


def with_gaps(chart: ChartData) -> ChartData:
    """``chart`` with a number for every point; the chart itself when it has no blanks."""
    if not any(math.isnan(v) for s in chart.series for v in s.vals):
        return chart
    return dataclasses.replace(chart, series=[_with_gaps(s, chart.blanks) for s in chart.series])


def _with_gaps(series: SeriesData, mode: str) -> SeriesData:
    blank = frozenset(i for i, v in enumerate(series.vals) if math.isnan(v))
    if not blank:
        return series
    return dataclasses.replace(
        series,
        vals=[0.0 if i in blank else v for i, v in enumerate(series.vals)],
        gaps=frozenset() if mode == "zero" else blank,
        bridged=blank if mode == "span" else series.bridged,
    )
