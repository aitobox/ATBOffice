# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Modular ECMA-376 preset geometry builders shared by Quire, Ledger, and Lectern."""

from __future__ import annotations

from typing import Any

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
        *BASIC_OPEN_GEOMETRIES,
        *BRACKET_OPEN_GEOMETRIES,
        *CALLOUT_OPEN_GEOMETRIES,
    }
)


def _build_connector_path(geom: str, w: float, h: float) -> QPainterPath | None:
    path = QPainterPath()
    if geom in ("line", "straightConnector1"):
        path.moveTo(0.0, 0.0)
        path.lineTo(w, h)
        return path
    if geom == "bentConnector2":
        path.moveTo(0.0, 0.0)
        path.lineTo(w, 0.0)
        path.lineTo(w, h)
        return path
    if geom in ("bentConnector3", "bentConnector4", "bentConnector5"):
        mid_x = w / 2.0
        path.moveTo(0.0, 0.0)
        path.lineTo(mid_x, 0.0)
        path.lineTo(mid_x, h)
        path.lineTo(w, h)
        return path
    if geom in ("curvedConnector2", "curvedConnector3"):
        path.moveTo(0.0, 0.0)
        path.cubicTo(w / 2.0, 0.0, w / 2.0, h, w, h)
        return path
    return None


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

    for builder in (_build_connector_path,):
        res = builder(geom, w, h)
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
            return res

    fallback = QPainterPath()
    fallback.addRect(0.0, 0.0, w, h)
    return fallback


__all__ = ["OPEN_GEOMETRIES", "create_preset_path"]
