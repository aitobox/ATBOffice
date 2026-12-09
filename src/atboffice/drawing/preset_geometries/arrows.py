# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 block arrow preset geometries."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QPainterPath


def _adj(
    adj: dict[str, Any], key: str, default: float, lo: float = 0.0, hi: float = 100000.0
) -> float:
    try:
        v = float(adj.get(key, default))
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v))


def _poly(path: QPainterPath, pts: list[tuple[float, float]]) -> QPainterPath:
    path.moveTo(pts[0][0], pts[0][1])
    for x, y in pts[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def build_arrow_path(geom: str, w: float, h: float, adj: dict[str, Any]) -> QPainterPath | None:
    """Return a QPainterPath for ECMA-376 arrow presets, or ``None``."""
    ss = min(w, h)
    path = QPainterPath()

    if geom == "rightArrow":
        shaft_h = h * _adj(adj, "adj1", 50000.0) / 100000.0
        head_w = min(w, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        st = (h - shaft_h) / 2.0
        sb = st + shaft_h
        sw = max(0.0, w - head_w)
        return _poly(
            path, [(0.0, st), (sw, st), (sw, 0.0), (w, h / 2.0), (sw, h), (sw, sb), (0.0, sb)]
        )

    if geom == "leftArrow":
        shaft_h = h * _adj(adj, "adj1", 50000.0) / 100000.0
        head_w = min(w, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        st = (h - shaft_h) / 2.0
        sb = st + shaft_h
        return _poly(
            path,
            [
                (w, st),
                (head_w, st),
                (head_w, 0.0),
                (0.0, h / 2.0),
                (head_w, h),
                (head_w, sb),
                (w, sb),
            ],
        )

    if geom == "upArrow":
        shaft_w = w * _adj(adj, "adj1", 50000.0) / 100000.0
        head_h = min(h, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        sl = (w - shaft_w) / 2.0
        sr = sl + shaft_w
        return _poly(
            path,
            [
                (sl, h),
                (sl, head_h),
                (0.0, head_h),
                (w / 2.0, 0.0),
                (w, head_h),
                (sr, head_h),
                (sr, h),
            ],
        )

    if geom == "downArrow":
        shaft_w = w * _adj(adj, "adj1", 50000.0) / 100000.0
        head_h = min(h, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        sl = (w - shaft_w) / 2.0
        sr = sl + shaft_w
        sb = max(0.0, h - head_h)
        return _poly(
            path, [(sl, 0.0), (sr, 0.0), (sr, sb), (w, sb), (w / 2.0, h), (0.0, sb), (sl, sb)]
        )

    if geom == "leftRightArrow":
        shaft_h = h * _adj(adj, "adj1", 50000.0) / 100000.0
        head_w = min(w * 0.4, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        st = (h - shaft_h) / 2.0
        sb = st + shaft_h
        return _poly(
            path,
            [
                (0.0, h / 2.0),
                (head_w, 0.0),
                (head_w, st),
                (w - head_w, st),
                (w - head_w, 0.0),
                (w, h / 2.0),
                (w - head_w, h),
                (w - head_w, sb),
                (head_w, sb),
                (head_w, h),
            ],
        )

    if geom == "upDownArrow":
        shaft_w = w * _adj(adj, "adj1", 50000.0) / 100000.0
        head_h = min(h * 0.4, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        sl = (w - shaft_w) / 2.0
        sr = sl + shaft_w
        return _poly(
            path,
            [
                (w / 2.0, 0.0),
                (w, head_h),
                (sr, head_h),
                (sr, h - head_h),
                (w, h - head_h),
                (w / 2.0, h),
                (0.0, h - head_h),
                (sl, h - head_h),
                (sl, head_h),
                (0.0, head_h),
            ],
        )

    if geom == "quadArrow":
        sw = ss * _adj(adj, "adj1", 22500.0, 5000.0, 45000.0) / 100000.0
        hw = ss * _adj(adj, "adj2", 22500.0, 5000.0, 45000.0) / 100000.0
        hl = ss * _adj(adj, "adj3", 22500.0, 5000.0, 45000.0) / 100000.0
        cx, cy = w / 2.0, h / 2.0
        return _poly(
            path,
            [
                (cx, 0.0),
                (cx + hw, hl),
                (cx + sw / 2.0, hl),
                (cx + sw / 2.0, cy - sw / 2.0),
                (w - hl, cy - sw / 2.0),
                (w - hl, cy - hw),
                (w, cy),
                (w - hl, cy + hw),
                (w - hl, cy + sw / 2.0),
                (cx + sw / 2.0, cy + sw / 2.0),
                (cx + sw / 2.0, h - hl),
                (cx + hw, h - hl),
                (cx, h),
                (cx - hw, h - hl),
                (cx - sw / 2.0, h - hl),
                (cx - sw / 2.0, cy + sw / 2.0),
                (hl, cy + sw / 2.0),
                (hl, cy + hw),
                (0.0, cy),
                (hl, cy - hw),
                (hl, cy - sw / 2.0),
                (cx - sw / 2.0, cy - sw / 2.0),
                (cx - sw / 2.0, hl),
                (cx - hw, hl),
            ],
        )

    if geom == "leftRightUpArrow":
        sw = ss * _adj(adj, "adj1", 25000.0, 5000.0, 45000.0) / 100000.0
        hw = ss * _adj(adj, "adj2", 25000.0, 5000.0, 45000.0) / 100000.0
        hl = ss * _adj(adj, "adj3", 25000.0, 5000.0, 45000.0) / 100000.0
        cx = w / 2.0
        cy = h - hw
        return _poly(
            path,
            [
                (cx, 0.0),
                (cx + hw, hl),
                (cx + sw / 2.0, hl),
                (cx + sw / 2.0, cy - sw / 2.0),
                (w - hl, cy - sw / 2.0),
                (w - hl, cy - hw),
                (w, cy),
                (w - hl, cy + hw),
                (w - hl, cy + sw / 2.0),
                (hl, cy + sw / 2.0),
                (hl, cy + hw),
                (0.0, cy),
                (hl, cy - hw),
                (hl, cy - sw / 2.0),
                (cx - sw / 2.0, cy - sw / 2.0),
                (cx - sw / 2.0, hl),
                (cx - hw, hl),
            ],
        )

    if geom == "bentArrow":
        sw = ss * _adj(adj, "adj1", 25000.0, 5000.0, 45000.0) / 100000.0
        hw = ss * _adj(adj, "adj2", 25000.0, 5000.0, 45000.0) / 100000.0
        hl = ss * _adj(adj, "adj3", 25000.0, 5000.0, 45000.0) / 100000.0
        r = min(w * 0.45, h * 0.45, sw + hw)
        yc = hw
        return _poly(
            path,
            [
                (0.0, h),
                (0.0, yc - sw / 2.0 + r * 0.4),
                (r * 0.4, yc - sw / 2.0),
                (w - hl, yc - sw / 2.0),
                (w - hl, 0.0),
                (w, yc),
                (w - hl, yc * 2.0),
                (w - hl, yc + sw / 2.0),
                (sw, yc + sw / 2.0),
                (sw, h),
            ],
        )

    if geom == "bentUpArrow":
        sw = ss * _adj(adj, "adj1", 25000.0, 5000.0, 45000.0) / 100000.0
        hw = ss * _adj(adj, "adj2", 25000.0, 5000.0, 45000.0) / 100000.0
        hl = ss * _adj(adj, "adj3", 25000.0, 5000.0, 45000.0) / 100000.0
        xc = w - hw
        return _poly(
            path,
            [
                (0.0, h),
                (0.0, h - sw),
                (xc - sw / 2.0, h - sw),
                (xc - sw / 2.0, hl),
                (xc - hw, hl),
                (xc, 0.0),
                (w, hl),
                (xc + sw / 2.0, hl),
                (xc + sw / 2.0, h),
            ],
        )

    if geom == "leftUpArrow":
        sw = ss * _adj(adj, "adj1", 25000.0, 5000.0, 45000.0) / 100000.0
        hw = ss * _adj(adj, "adj2", 25000.0, 5000.0, 45000.0) / 100000.0
        hl = ss * _adj(adj, "adj3", 25000.0, 5000.0, 45000.0) / 100000.0
        xc = w - hw
        yc = h - hw
        return _poly(
            path,
            [
                (xc, 0.0),
                (w, hl),
                (xc + sw / 2.0, hl),
                (xc + sw / 2.0, yc + sw / 2.0),
                (hl, yc + sw / 2.0),
                (hl, h),
                (0.0, yc),
                (hl, yc - hw),
                (hl, yc - sw / 2.0),
                (xc - sw / 2.0, yc - sw / 2.0),
                (xc - sw / 2.0, hl),
                (xc - hw, hl),
            ],
        )

    if geom == "uturnArrow":
        sw = ss * 0.22
        hw = ss * 0.20
        hl = ss * 0.24
        arc_r = (w - hw) / 2.0
        inner_r = max(2.0, arc_r - sw)
        yc_top = arc_r
        path.moveTo(0.0, h)
        path.lineTo(0.0, yc_top)
        path.arcTo(0.0, 0.0, 2 * arc_r, 2 * arc_r, 180.0, -180.0)
        path.lineTo(2 * arc_r, h - hl)
        path.lineTo(w, h - hl)
        path.lineTo(2 * arc_r - sw / 2.0, h)
        path.lineTo(2 * arc_r - sw - hw * 0.6, h - hl)
        path.lineTo(2 * arc_r - sw, h - hl)
        path.lineTo(2 * arc_r - sw, yc_top)
        path.arcTo(sw, yc_top - inner_r, 2 * inner_r, 2 * inner_r, 0.0, 180.0)
        path.lineTo(sw, h)
        path.closeSubpath()
        return path

    if geom == "stripedRightArrow":
        shaft_h = h * _adj(adj, "adj1", 50000.0) / 100000.0
        head_w = min(w * 0.6, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        st = (h - shaft_h) / 2.0
        sb = st + shaft_h
        s1 = w * 0.06
        s2 = w * 0.14
        s3 = w * 0.20
        s4 = w * 0.30
        sw = max(s4 + 2.0, w - head_w)
        path.addRect(0.0, st, s1, shaft_h)
        path.addRect(s2, st, s3 - s2, shaft_h)
        _poly(path, [(s4, st), (sw, st), (sw, 0.0), (w, h / 2.0), (sw, h), (sw, sb), (s4, sb)])
        return path

    if geom == "notchedRightArrow":
        shaft_h = h * _adj(adj, "adj1", 50000.0) / 100000.0
        head_w = min(w, ss * _adj(adj, "adj2", 50000.0) / 100000.0)
        st = (h - shaft_h) / 2.0
        sb = st + shaft_h
        sw = max(0.0, w - head_w)
        notch = min(sw * 0.4, shaft_h * 0.5)
        return _poly(
            path,
            [
                (0.0, st),
                (sw, st),
                (sw, 0.0),
                (w, h / 2.0),
                (sw, h),
                (sw, sb),
                (0.0, sb),
                (notch, h / 2.0),
            ],
        )

    if geom == "homePlate":
        dx = min(w, ss * _adj(adj, "adj", 50000.0) / 100000.0)
        return _poly(path, [(0.0, 0.0), (w - dx, 0.0), (w, h / 2.0), (w - dx, h), (0.0, h)])

    if geom == "chevron":
        dx = min(w * 0.8, ss * _adj(adj, "adj", 50000.0) / 100000.0)
        return _poly(
            path, [(0.0, 0.0), (w - dx, 0.0), (w, h / 2.0), (w - dx, h), (0.0, h), (dx, h / 2.0)]
        )

    if geom in ("curvedRightArrow", "curvedLeftArrow", "curvedUpArrow", "curvedDownArrow"):
        # Curved ribbon/hook arrow approximation using clean Bezier sweep + arrowhead
        hw = ss * 0.24
        hl = ss * 0.26
        if geom == "curvedRightArrow":
            path.moveTo(0.0, 0.0)
            path.cubicTo(0.0, h * 0.55, w * 0.45, h * 0.72, w - hl, h * 0.72)
            path.lineTo(w - hl, h * 0.52)
            path.lineTo(w, h * 0.78)
            path.lineTo(w - hl, h)
            path.lineTo(w - hl, h * 0.88)
            path.cubicTo(w * 0.35, h * 0.88, 0.0, h * 0.65, 0.0, h * 0.22)
            path.closeSubpath()
            return path
        if geom == "curvedLeftArrow":
            path.moveTo(w, 0.0)
            path.cubicTo(w, h * 0.55, w * 0.55, h * 0.72, hl, h * 0.72)
            path.lineTo(hl, h * 0.52)
            path.lineTo(0.0, h * 0.78)
            path.lineTo(hl, h)
            path.lineTo(hl, h * 0.88)
            path.cubicTo(w * 0.65, h * 0.88, w, h * 0.65, w, h * 0.22)
            path.closeSubpath()
            return path
        if geom == "curvedDownArrow":
            path.moveTo(0.0, 0.0)
            path.cubicTo(w * 0.55, 0.0, w * 0.72, h * 0.45, w * 0.72, h - hl)
            path.lineTo(w * 0.52, h - hl)
            path.lineTo(w * 0.78, h)
            path.lineTo(w, h - hl)
            path.lineTo(w * 0.88, h - hl)
            path.cubicTo(w * 0.88, h * 0.35, w * 0.65, 0.0, w * 0.22, 0.0)
            path.closeSubpath()
            return path
        # curvedUpArrow
        path.moveTo(0.0, h)
        path.cubicTo(w * 0.55, h, w * 0.72, h * 0.55, w * 0.72, hl)
        path.lineTo(w * 0.52, hl)
        path.lineTo(w * 0.78, 0.0)
        path.lineTo(w, hl)
        path.lineTo(w * 0.88, hl)
        path.cubicTo(w * 0.88, h * 0.65, w * 0.65, h, w * 0.22, h)
        path.closeSubpath()
        return path

    if geom == "circularArrow":
        thick = ss * _adj(adj, "adj1", 12500.0, 4000.0, 35000.0) / 100000.0
        cx, cy = w / 2.0, h / 2.0
        rx, ry = w / 2.0 - thick * 0.4, h / 2.0 - thick * 0.4
        irx, iry = max(2.0, rx - thick), max(2.0, ry - thick)
        path.moveTo(cx + rx, cy)
        path.arcTo(cx - rx, cy - ry, 2 * rx, 2 * ry, 0.0, 270.0)
        # Arrowhead at bottom (270 deg)
        path.lineTo(cx, cy + ry + thick * 0.6)
        path.lineTo(cx + thick * 1.1, cy + (ry + iry) / 2.0)
        path.lineTo(cx, cy + iry - thick * 0.6)
        path.lineTo(cx, cy + iry)
        path.arcTo(cx - irx, cy - iry, 2 * irx, 2 * iry, 270.0, -270.0)
        path.closeSubpath()
        return path

    if geom == "swooshArrow":
        path.moveTo(0.0, h)
        path.quadTo(w * 0.25, h * 0.25, w * 0.76, h * 0.22)
        path.lineTo(w * 0.72, 0.0)
        path.lineTo(w, h * 0.28)
        path.lineTo(w * 0.76, h * 0.56)
        path.lineTo(w * 0.76, h * 0.36)
        path.quadTo(w * 0.35, h * 0.42, w * 0.14, h)
        path.closeSubpath()
        return path

    if geom in (
        "rightArrowCallout",
        "leftArrowCallout",
        "upArrowCallout",
        "downArrowCallout",
        "leftRightArrowCallout",
        "upDownArrowCallout",
        "quadArrowCallout",
    ):
        sw = ss * _adj(adj, "adj1", 25000.0, 5000.0, 45000.0) / 100000.0
        hw = ss * _adj(adj, "adj2", 25000.0, 5000.0, 45000.0) / 100000.0
        hl = ss * _adj(adj, "adj3", 25000.0, 5000.0, 45000.0) / 100000.0
        box_frac = _adj(adj, "adj4", 65000.0, 30000.0, 85000.0) / 100000.0
        cy, cx = h / 2.0, w / 2.0
        if geom == "rightArrowCallout":
            bx = w * box_frac
            return _poly(
                path,
                [
                    (0.0, 0.0),
                    (bx, 0.0),
                    (bx, cy - sw / 2.0),
                    (w - hl, cy - sw / 2.0),
                    (w - hl, cy - hw),
                    (w, cy),
                    (w - hl, cy + hw),
                    (w - hl, cy + sw / 2.0),
                    (bx, cy + sw / 2.0),
                    (bx, h),
                    (0.0, h),
                ],
            )
        if geom == "leftArrowCallout":
            bx = w * (1.0 - box_frac)
            return _poly(
                path,
                [
                    (bx, 0.0),
                    (w, 0.0),
                    (w, h),
                    (bx, h),
                    (bx, cy + sw / 2.0),
                    (hl, cy + sw / 2.0),
                    (hl, cy + hw),
                    (0.0, cy),
                    (hl, cy - hw),
                    (hl, cy - sw / 2.0),
                    (bx, cy - sw / 2.0),
                ],
            )
        if geom == "upArrowCallout":
            by = h * (1.0 - box_frac)
            return _poly(
                path,
                [
                    (cx, 0.0),
                    (cx + hw, hl),
                    (cx + sw / 2.0, hl),
                    (cx + sw / 2.0, by),
                    (w, by),
                    (w, h),
                    (0.0, h),
                    (0.0, by),
                    (cx - sw / 2.0, by),
                    (cx - sw / 2.0, hl),
                    (cx - hw, hl),
                ],
            )
        if geom == "downArrowCallout":
            by = h * box_frac
            return _poly(
                path,
                [
                    (0.0, 0.0),
                    (w, 0.0),
                    (w, by),
                    (cx + sw / 2.0, by),
                    (cx + sw / 2.0, h - hl),
                    (cx + hw, h - hl),
                    (cx, h),
                    (cx - hw, h - hl),
                    (cx - sw / 2.0, h - hl),
                    (cx - sw / 2.0, by),
                    (0.0, by),
                ],
            )
        if geom == "leftRightArrowCallout":
            bx1 = w * (1.0 - box_frac) * 0.5
            bx2 = w - bx1
            return _poly(
                path,
                [
                    (bx1, 0.0),
                    (bx2, 0.0),
                    (bx2, cy - sw / 2.0),
                    (w - hl, cy - sw / 2.0),
                    (w - hl, cy - hw),
                    (w, cy),
                    (w - hl, cy + hw),
                    (w - hl, cy + sw / 2.0),
                    (bx2, cy + sw / 2.0),
                    (bx2, h),
                    (bx1, h),
                    (bx1, cy + sw / 2.0),
                    (hl, cy + sw / 2.0),
                    (hl, cy + hw),
                    (0.0, cy),
                    (hl, cy - hw),
                    (hl, cy - sw / 2.0),
                    (bx1, cy - sw / 2.0),
                ],
            )
        if geom == "upDownArrowCallout":
            by1 = h * (1.0 - box_frac) * 0.5
            by2 = h - by1
            return _poly(
                path,
                [
                    (cx, 0.0),
                    (cx + hw, hl),
                    (cx + sw / 2.0, hl),
                    (cx + sw / 2.0, by1),
                    (w, by1),
                    (w, by2),
                    (cx + sw / 2.0, by2),
                    (cx + sw / 2.0, h - hl),
                    (cx + hw, h - hl),
                    (cx, h),
                    (cx - hw, h - hl),
                    (cx - sw / 2.0, h - hl),
                    (cx - sw / 2.0, by2),
                    (0.0, by2),
                    (0.0, by1),
                    (cx - sw / 2.0, by1),
                    (cx - sw / 2.0, hl),
                    (cx - hw, hl),
                ],
            )
        # quadArrowCallout
        bx1 = w * (1.0 - box_frac) * 0.5
        bx2 = w - bx1
        by1 = h * (1.0 - box_frac) * 0.5
        by2 = h - by1
        return _poly(
            path,
            [
                (cx, 0.0),
                (cx + hw, hl),
                (cx + sw / 2.0, hl),
                (cx + sw / 2.0, by1),
                (bx2, by1),
                (bx2, cy - sw / 2.0),
                (w - hl, cy - sw / 2.0),
                (w - hl, cy - hw),
                (w, cy),
                (w - hl, cy + hw),
                (w - hl, cy + sw / 2.0),
                (bx2, cy + sw / 2.0),
                (bx2, by2),
                (cx + sw / 2.0, by2),
                (cx + sw / 2.0, h - hl),
                (cx + hw, h - hl),
                (cx, h),
                (cx - hw, h - hl),
                (cx - sw / 2.0, h - hl),
                (cx - sw / 2.0, by2),
                (bx1, by2),
                (bx1, cy + sw / 2.0),
                (hl, cy + sw / 2.0),
                (hl, cy + hw),
                (0.0, cy),
                (hl, cy - hw),
                (hl, cy - sw / 2.0),
                (bx1, cy - sw / 2.0),
                (bx1, by1),
                (cx - sw / 2.0, by1),
                (cx - sw / 2.0, hl),
                (cx - hw, hl),
            ],
        )

    return None
