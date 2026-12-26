# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Modular ECMA-376 preset geometry builders shared by Quire, Ledger, and Lectern."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainterPath

from atboffice.drawing.preset_geometries.arrows import build_arrow_path
from atboffice.drawing.preset_geometries.banners import build_banner_path
from atboffice.drawing.preset_geometries.basic import BASIC_OPEN_GEOMETRIES, build_basic_path
from atboffice.drawing.preset_geometries.brackets import (
    BRACKET_OPEN_GEOMETRIES,
    build_bracket_path,
)
from atboffice.drawing.preset_geometries.callouts import (
    CALLOUT_OPEN_GEOMETRIES,
    build_callout_path,
)
from atboffice.drawing.preset_geometries.corners import build_corner_path
from atboffice.drawing.preset_geometries.flowcharts import build_flowchart_path

OPEN_GEOMETRIES: frozenset[str] = frozenset(
    {
        "line",
        "straightConnector1",
        "bentConnector2",
        "bentConnector3",
        "bentConnector4",
        "bentConnector5",
        "curvedConnector2",
        "curvedConnector3",
        "curvedConnector4",
        "curvedConnector5",
        *BASIC_OPEN_GEOMETRIES,
        *BRACKET_OPEN_GEOMETRIES,
        *CALLOUT_OPEN_GEOMETRIES,
    }
)


def _connector_adj(adj: dict[str, Any], key: str) -> float:
    """An ECMA-376 connector guide as a fraction; values outside 0..1 are kept on purpose."""
    try:
        return float(adj.get(key, 50000.0)) / 100000.0
    except (TypeError, ValueError):
        return 0.5


def _build_connector_path(
    geom: str, w: float, h: float, adj: dict[str, Any]
) -> QPainterPath | None:
    """Connector presets per ECMA-376 presetShapeDefinitions.xml.

    The elbow and curve positions come from ``adj1..adj3``. PowerPoint stores
    values below 0 or above 100000 when a route leaves the connector's box to go
    around the shapes it joins, so they are not clamped.
    """
    path = QPainterPath()
    if geom in ("line", "straightConnector1"):
        path.moveTo(0.0, 0.0)
        path.lineTo(w, h)
        return path
    if geom == "bentConnector2":
        pts = [(0.0, 0.0), (w, 0.0), (w, h)]
    elif geom == "bentConnector3":
        x1 = w * _connector_adj(adj, "adj1")
        pts = [(0.0, 0.0), (x1, 0.0), (x1, h), (w, h)]
    elif geom == "bentConnector4":
        x1 = w * _connector_adj(adj, "adj1")
        y2 = h * _connector_adj(adj, "adj2")
        pts = [(0.0, 0.0), (x1, 0.0), (x1, y2), (w, y2), (w, h)]
    elif geom == "bentConnector5":
        x1 = w * _connector_adj(adj, "adj1")
        y2 = h * _connector_adj(adj, "adj2")
        x3 = w * _connector_adj(adj, "adj3")
        pts = [(0.0, 0.0), (x1, 0.0), (x1, y2), (x3, y2), (x3, h), (w, h)]
    elif geom == "curvedConnector2":
        path.moveTo(0.0, 0.0)
        path.cubicTo(w / 2.0, 0.0, w, h / 2.0, w, h)
        return path
    elif geom == "curvedConnector3":
        x2 = w * _connector_adj(adj, "adj1")
        x1 = x2 / 2.0
        x3 = (w + x2) / 2.0
        path.moveTo(0.0, 0.0)
        path.cubicTo(x1, 0.0, x2, h / 4.0, x2, h / 2.0)
        path.cubicTo(x2, h * 3.0 / 4.0, x3, h, w, h)
        return path
    elif geom == "curvedConnector4":
        x2 = w * _connector_adj(adj, "adj1")
        y4 = h * _connector_adj(adj, "adj2")
        x3 = (w + x2) / 2.0
        y1 = y4 / 2.0
        path.moveTo(0.0, 0.0)
        path.cubicTo(x2 / 2.0, 0.0, x2, y1 / 2.0, x2, y1)
        path.cubicTo(x2, (y1 + y4) / 2.0, (x2 + x3) / 2.0, y4, x3, y4)
        path.cubicTo((x3 + w) / 2.0, y4, w, (h + y4) / 2.0, w, h)
        return path
    elif geom == "curvedConnector5":
        x3 = w * _connector_adj(adj, "adj1")
        y4 = h * _connector_adj(adj, "adj2")
        x6 = w * _connector_adj(adj, "adj3")
        x1 = (x3 + x6) / 2.0
        y1 = y4 / 2.0
        y5 = (h + y4) / 2.0
        path.moveTo(0.0, 0.0)
        path.cubicTo(x3 / 2.0, 0.0, x3, y1 / 2.0, x3, y1)
        path.cubicTo(x3, (y1 + y4) / 2.0, (x3 + x1) / 2.0, y4, x1, y4)
        path.cubicTo((x6 + x1) / 2.0, y4, x6, (y5 + y4) / 2.0, x6, y5)
        path.cubicTo(x6, (y5 + h) / 2.0, (x6 + w) / 2.0, h, w, h)
        return path
    else:
        return None
    path.moveTo(*pts[0])
    for x, y in pts[1:]:
        path.lineTo(x, y)
    return path


#: Presets with parts laid over one another; only the outline round them all is drawn.
_MERGED_GEOMETRIES = frozenset(
    {
        "cloud",
        "cloudCallout",
        "leftRightArrowCallout",
        "quadArrowCallout",
        "upDownArrowCallout",
    }
)
#: Overlapping presets that show their inner edges but have no opening.
_SOLID_GEOMETRIES = frozenset({"bevel", "flowChartMultidocument", "sun"})


def _without_holes(geom: str, path: QPainterPath) -> QPainterPath:
    """``path`` filled solid where parts of ``geom`` overlap (#1030).

    Real openings (``donut``, ``frame``, ``noSmoking``, gears) are not touched.
    """
    if geom not in _MERGED_GEOMETRIES and geom not in _SOLID_GEOMETRIES:
        return path
    path.setFillRule(Qt.FillRule.WindingFill)
    if geom in _MERGED_GEOMETRIES:
        path = path.simplified()
        path.setFillRule(Qt.FillRule.WindingFill)
    return path


def create_preset_path(
    geom: str,
    w: float,
    h: float,
    adj: dict[str, Any] | None = None,
) -> QPainterPath:
    """Build a vector ``QPainterPath`` for any supported ECMA-376 ``prstGeom``."""
    w = max(1.0, float(w))
    h = max(1.0, float(h))
    adj_d = adj or {}

    res = _build_connector_path(geom, w, h, adj_d)
    if res is not None:
        return res

    for builder_with_adj in (
        build_basic_path,
        build_corner_path,
        build_arrow_path,
        build_flowchart_path,
        build_callout_path,
        build_banner_path,
        build_bracket_path,
    ):
        res = builder_with_adj(geom, w, h, adj_d)
        if res is not None:
            return _without_holes(geom, res)

    fallback = QPainterPath()
    fallback.addRect(0.0, 0.0, w, h)
    return fallback


__all__ = ["OPEN_GEOMETRIES", "create_preset_path"]
