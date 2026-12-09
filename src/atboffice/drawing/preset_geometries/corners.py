# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 corner-variant rectangle preset geometries."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QPainterPath


def _adj(adj: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(adj.get(key, default))
    except (TypeError, ValueError):
        return default


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _corner_rect(
    path: QPainterPath,
    w: float,
    h: float,
    tl: tuple[str, float],
    tr: tuple[str, float],
    br: tuple[str, float],
    bl: tuple[str, float],
) -> None:
    """Build a rectangle with per-corner ``('round'|'snip'|'sq', radius)`` specs."""

    def start_pt(corner: tuple[str, float], edge: str) -> tuple[float, float]:
        kind, r = corner
        r = max(0.0, r)
        if edge == "top_l":
            return (r, 0.0) if kind != "sq" else (0.0, 0.0)
        if edge == "top_r":
            return (w - r, 0.0) if kind != "sq" else (w, 0.0)
        if edge == "right_t":
            return (w, r) if kind != "sq" else (w, 0.0)
        if edge == "right_b":
            return (w, h - r) if kind != "sq" else (w, h)
        if edge == "bot_r":
            return (w - r, h) if kind != "sq" else (w, h)
        if edge == "bot_l":
            return (r, h) if kind != "sq" else (0.0, h)
        if edge == "left_b":
            return (0.0, h - r) if kind != "sq" else (0.0, h)
        return (0.0, r) if kind != "sq" else (0.0, 0.0)

    def add_corner(
        kind: str,
        r: float,
        x_end: float,
        y_end: float,
        arc_box: tuple[float, float, float, float],
        start_deg: float,
    ) -> None:
        if r <= 0.0 or kind == "sq":
            path.lineTo(x_end, y_end)
        elif kind == "snip":
            path.lineTo(x_end, y_end)
        else:  # "round"
            ax, ay, aw, ah = arc_box
            path.arcTo(ax, ay, aw, ah, start_deg, -90.0)

    p0 = start_pt(tl, "top_l")
    path.moveTo(*p0)

    # Top edge -> TR corner
    path.lineTo(*start_pt(tr, "top_r"))
    if tr[1] > 0.0 and tr[0] != "sq":
        r = tr[1]
        add_corner(tr[0], r, w, r, (w - 2 * r, 0.0, 2 * r, 2 * r), 90.0)

    # Right edge -> BR corner
    path.lineTo(*start_pt(br, "right_b"))
    if br[1] > 0.0 and br[0] != "sq":
        r = br[1]
        add_corner(br[0], r, w - r, h, (w - 2 * r, h - 2 * r, 2 * r, 2 * r), 0.0)

    # Bottom edge -> BL corner
    path.lineTo(*start_pt(bl, "bot_l"))
    if bl[1] > 0.0 and bl[0] != "sq":
        r = bl[1]
        add_corner(bl[0], r, 0.0, h - r, (0.0, h - 2 * r, 2 * r, 2 * r), 270.0)

    # Left edge -> TL corner
    path.lineTo(*start_pt(tl, "left_t"))
    if tl[1] > 0.0 and tl[0] != "sq":
        r = tl[1]
        add_corner(tl[0], r, r, 0.0, (0.0, 0.0, 2 * r, 2 * r), 180.0)

    path.closeSubpath()


def build_corner_path(geom: str, w: float, h: float, adj: dict[str, Any]) -> QPainterPath | None:
    """Return a QPainterPath for corner-variant rectangle presets, or ``None``."""
    ss = min(w, h)
    path = QPainterPath()

    if geom == "round1Rect":
        r = ss * _clamp(_adj(adj, "adj", 16667.0), 0.0, 50000.0) / 100000.0
        _corner_rect(path, w, h, ("sq", 0.0), ("round", r), ("sq", 0.0), ("sq", 0.0))
        return path

    if geom == "round2SameRect":
        r1 = ss * _clamp(_adj(adj, "adj1", 16667.0), 0.0, 50000.0) / 100000.0
        r2 = ss * _clamp(_adj(adj, "adj2", 0.0), 0.0, 50000.0) / 100000.0
        _corner_rect(path, w, h, ("round", r1), ("round", r1), ("round", r2), ("round", r2))
        return path

    if geom == "round2DiagRect":
        r1 = ss * _clamp(_adj(adj, "adj1", 16667.0), 0.0, 50000.0) / 100000.0
        r2 = ss * _clamp(_adj(adj, "adj2", 0.0), 0.0, 50000.0) / 100000.0
        _corner_rect(path, w, h, ("round", r1), ("round", r2), ("round", r1), ("round", r2))
        return path

    if geom == "snip1Rect":
        r = ss * _clamp(_adj(adj, "adj", 16667.0), 0.0, 50000.0) / 100000.0
        _corner_rect(path, w, h, ("sq", 0.0), ("snip", r), ("sq", 0.0), ("sq", 0.0))
        return path

    if geom == "snip2SameRect":
        r1 = ss * _clamp(_adj(adj, "adj1", 16667.0), 0.0, 50000.0) / 100000.0
        r2 = ss * _clamp(_adj(adj, "adj2", 0.0), 0.0, 50000.0) / 100000.0
        _corner_rect(path, w, h, ("snip", r1), ("snip", r1), ("snip", r2), ("snip", r2))
        return path

    if geom == "snip2DiagRect":
        r1 = ss * _clamp(_adj(adj, "adj1", 16667.0), 0.0, 50000.0) / 100000.0
        r2 = ss * _clamp(_adj(adj, "adj2", 0.0), 0.0, 50000.0) / 100000.0
        _corner_rect(path, w, h, ("snip", r1), ("snip", r2), ("snip", r1), ("snip", r2))
        return path

    if geom == "snipRoundRect":
        r1 = ss * _clamp(_adj(adj, "adj1", 16667.0), 0.0, 50000.0) / 100000.0
        r2 = ss * _clamp(_adj(adj, "adj2", 16667.0), 0.0, 50000.0) / 100000.0
        _corner_rect(path, w, h, ("round", r1), ("snip", r2), ("sq", 0.0), ("sq", 0.0))
        return path

    return None
