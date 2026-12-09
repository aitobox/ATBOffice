# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 bracket and brace preset geometries."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QPainterPath

BRACKET_OPEN_GEOMETRIES = frozenset(
    {
        "leftBracket",
        "rightBracket",
        "bracketPair",
        "leftBrace",
        "rightBrace",
        "bracePair",
    }
)


def _adj(adj: dict[str, Any], key: str, default: float) -> float:
    try:
        return max(0.0, min(50000.0, float(adj.get(key, default))))
    except (TypeError, ValueError):
        return default


def _add_left_bracket(path: QPainterPath, x0: float, x1: float, h: float, r: float) -> None:
    path.moveTo(x1, 0.0)
    if r > 0.0:
        path.arcTo(x0, 0.0, (x1 - x0) * 2.0, r * 2.0, 90.0, 90.0)
        path.lineTo(x0, h - r)
        path.arcTo(x0, h - r * 2.0, (x1 - x0) * 2.0, r * 2.0, 180.0, 90.0)
    else:
        path.lineTo(x0, 0.0)
        path.lineTo(x0, h)
        path.lineTo(x1, h)


def _add_right_bracket(path: QPainterPath, x0: float, x1: float, h: float, r: float) -> None:
    path.moveTo(x0, 0.0)
    if r > 0.0:
        path.arcTo(x1 - (x1 - x0) * 2.0, 0.0, (x1 - x0) * 2.0, r * 2.0, 90.0, -90.0)
        path.lineTo(x1, h - r)
        path.arcTo(x1 - (x1 - x0) * 2.0, h - r * 2.0, (x1 - x0) * 2.0, r * 2.0, 0.0, -90.0)
    else:
        path.lineTo(x1, 0.0)
        path.lineTo(x1, h)
        path.lineTo(x0, h)


def _add_left_brace(
    path: QPainterPath, x_tip: float, x_mid: float, x_end: float, h: float, r: float, cy: float
) -> None:
    r = max(1.0, min(r, h * 0.24))
    path.moveTo(x_end, 0.0)
    path.quadTo(x_mid, 0.0, x_mid, r)
    path.lineTo(x_mid, max(r, cy - r))
    path.quadTo(x_mid, cy, x_tip, cy)
    path.quadTo(x_mid, cy, x_mid, min(h - r, cy + r))
    path.lineTo(x_mid, h - r)
    path.quadTo(x_mid, h, x_end, h)


def _add_right_brace(
    path: QPainterPath, x_start: float, x_mid: float, x_tip: float, h: float, r: float, cy: float
) -> None:
    r = max(1.0, min(r, h * 0.24))
    path.moveTo(x_start, 0.0)
    path.quadTo(x_mid, 0.0, x_mid, r)
    path.lineTo(x_mid, max(r, cy - r))
    path.quadTo(x_mid, cy, x_tip, cy)
    path.quadTo(x_mid, cy, x_mid, min(h - r, cy + r))
    path.lineTo(x_mid, h - r)
    path.quadTo(x_mid, h, x_start, h)


def build_bracket_path(geom: str, w: float, h: float, adj: dict[str, Any]) -> QPainterPath | None:
    """Return a QPainterPath for bracket/brace presets, or ``None``."""
    if geom not in BRACKET_OPEN_GEOMETRIES:
        return None
    ss = min(w, h)
    path = QPainterPath()

    if geom == "leftBracket":
        r = ss * _adj(adj, "adj", 8333.0) / 100000.0
        _add_left_bracket(path, 0.0, w, h, r)
        return path
    if geom == "rightBracket":
        r = ss * _adj(adj, "adj", 8333.0) / 100000.0
        _add_right_bracket(path, 0.0, w, h, r)
        return path
    if geom == "bracketPair":
        r = ss * _adj(adj, "adj", 16667.0) / 100000.0
        arm = min(w * 0.25, max(4.0, r))
        _add_left_bracket(path, 0.0, arm, h, r)
        _add_right_bracket(path, w - arm, w, h, r)
        return path
    if geom == "leftBrace":
        r = ss * _adj(adj, "adj1", 8333.0) / 100000.0
        cy = h * float(adj.get("adj2", 50000.0)) / 100000.0
        _add_left_brace(path, 0.0, w * 0.5, w, h, r, max(r, min(h - r, cy)))
        return path
    if geom == "rightBrace":
        r = ss * _adj(adj, "adj1", 8333.0) / 100000.0
        cy = h * float(adj.get("adj2", 50000.0)) / 100000.0
        _add_right_brace(path, 0.0, w * 0.5, w, h, r, max(r, min(h - r, cy)))
        return path
    if geom == "bracePair":
        r = ss * _adj(adj, "adj", 8333.0) / 100000.0
        arm = min(w * 0.22, max(6.0, r * 1.5))
        _add_left_brace(path, 0.0, arm * 0.5, arm, h, r, h / 2.0)
        _add_right_brace(path, w - arm, w - arm * 0.5, w, h, r, h / 2.0)
        return path
    return None
