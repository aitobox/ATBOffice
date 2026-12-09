# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 callout preset geometries (wedge, cloud, border, accent)."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtGui import QPainterPath

CALLOUT_OPEN_GEOMETRIES = frozenset(
    {
        "callout1",
        "callout2",
        "callout3",
        "accentCallout1",
        "accentCallout2",
        "accentCallout3",
    }
)


def _adj(adj: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(adj.get(key, default))
    except (TypeError, ValueError):
        return default


def _callout_tip(w: float, h: float, adj: dict[str, Any]) -> tuple[float, float]:
    # ECMA-376 callouts express adj1 (x offset from center) and adj2 (y offset from center)
    # in 1/100000 of width/height. Default points below-left of center.
    dx = _adj(adj, "adj1", -20833.0) / 100000.0
    dy = _adj(adj, "adj2", 62500.0) / 100000.0
    tx = w * (0.5 + dx)
    ty = h * (0.5 + dy)
    return tx, ty


def build_callout_path(geom: str, w: float, h: float, adj: dict[str, Any]) -> QPainterPath | None:
    """Return a QPainterPath for ECMA-376 callout presets, or ``None``."""
    path = QPainterPath()

    if geom in ("wedgeRectCallout", "wedgeRoundRectCallout", "wedgeEllipseCallout"):
        tx, ty = _callout_tip(w, h, adj)
        # Keep the box within [0..w, 0..h] when tip extends outside or near bottom
        cx, cy = w / 2.0, h / 2.0
        tail_w = w * 0.16
        if geom == "wedgeEllipseCallout":
            path.addEllipse(0.0, 0.0, w, h)
            ang = math.atan2(ty - cy, tx - cx)
            da = 0.22
            p1x = cx + (w / 2.0) * math.cos(ang - da)
            p1y = cy + (h / 2.0) * math.sin(ang - da)
            p2x = cx + (w / 2.0) * math.cos(ang + da)
            p2y = cy + (h / 2.0) * math.sin(ang + da)
            wedge = QPainterPath()
            wedge.moveTo(p1x, p1y)
            wedge.lineTo(tx, ty)
            wedge.lineTo(p2x, p2y)
            wedge.closeSubpath()
            return path.united(wedge)

        if geom == "wedgeRoundRectCallout":
            r = min(w, h) * max(0.0, min(0.5, _adj(adj, "adj3", 16667.0) / 100000.0))
            path.addRoundedRect(0.0, 0.0, w, h, r, r)
        else:
            path.addRect(0.0, 0.0, w, h)

        # Attach wedge to nearest edge toward (tx, ty)
        base_x = max(tail_w, min(w - tail_w, cx + (tx - cx) * 0.4))
        base_y = max(h * 0.2, min(h * 0.8, cy + (ty - cy) * 0.4))
        wedge = QPainterPath()
        if abs(ty - cy) / max(1.0, h) >= abs(tx - cx) / max(1.0, w):
            y_edge = h if ty >= cy else 0.0
            wedge.moveTo(base_x - tail_w * 0.5, y_edge)
            wedge.lineTo(tx, ty)
            wedge.lineTo(base_x + tail_w * 0.5, y_edge)
        else:
            x_edge = w if tx >= cx else 0.0
            th = h * 0.16
            wedge.moveTo(x_edge, base_y - th * 0.5)
            wedge.lineTo(tx, ty)
            wedge.lineTo(x_edge, base_y + th * 0.5)
        wedge.closeSubpath()
        return path.united(wedge)

    if geom == "cloudCallout":
        tx, ty = _callout_tip(w, h, adj)
        box_h = h * 0.80
        path.addEllipse(w * 0.05, box_h * 0.25, w * 0.35, box_h * 0.55)
        path.addEllipse(w * 0.22, box_h * 0.05, w * 0.45, box_h * 0.65)
        path.addEllipse(w * 0.55, box_h * 0.15, w * 0.40, box_h * 0.60)
        path.addEllipse(w * 0.25, box_h * 0.35, w * 0.50, box_h * 0.60)
        cx, cy = w * 0.45, box_h * 0.5
        b1x, b1y = cx + (tx - cx) * 0.62, cy + (ty - cy) * 0.62
        b2x, b2y = cx + (tx - cx) * 0.85, cy + (ty - cy) * 0.85
        r1 = min(w, h) * 0.045
        r2 = min(w, h) * 0.03
        path.addEllipse(b1x - r1, b1y - r1, r1 * 2, r1 * 2)
        path.addEllipse(b2x - r2, b2y - r2, r2 * 2, r2 * 2)
        return path

    # Line / border / accent callouts: callout1..3, borderCallout1..3,
    # accentCallout1..3, accentBorderCallout1..3
    if geom.endswith(("Callout1", "Callout2", "Callout3")) or geom in (
        "callout1",
        "callout2",
        "callout3",
    ):
        has_border = "border" in geom.lower()
        has_accent = "accent" in geom.lower()
        segs = 1 if geom.endswith("1") else (2 if geom.endswith("2") else 3)

        if has_border:
            path.addRect(0.0, 0.0, w, h)

        # Anchor point along box left/right side
        anchor_y = h * max(0.0, min(1.0, 0.5 + _adj(adj, "adj1", -12500.0) / 100000.0))
        anchor_x = w * max(0.0, min(1.0, 0.5 + _adj(adj, "adj2", -62500.0) / 100000.0))
        if has_accent:
            bar_x = 0.0 if anchor_x <= w * 0.5 else w
            path.moveTo(bar_x, 0.0)
            path.lineTo(bar_x, h)

        tip_x = w * (0.5 + _adj(adj, "adj4" if segs > 1 else "adj2", -80000.0) / 100000.0)
        tip_y = h * (0.5 + _adj(adj, "adj3" if segs > 1 else "adj1", 110000.0) / 100000.0)
        if not adj:
            tip_x, tip_y = -w * 0.25, h * 1.15
            anchor_x, anchor_y = 0.0, h * 0.35

        start_x = 0.0 if tip_x < w * 0.5 else w
        path.moveTo(start_x, anchor_y)
        if segs == 1:
            path.lineTo(tip_x, tip_y)
        elif segs == 2:
            elbow_x = (start_x + tip_x) * 0.5
            path.lineTo(elbow_x, anchor_y)
            path.lineTo(tip_x, tip_y)
        else:
            elbow_x = start_x + (tip_x - start_x) * 0.35
            path.lineTo(elbow_x, anchor_y)
            path.lineTo(elbow_x, tip_y)
            path.lineTo(tip_x, tip_y)
        return path

    return None
