# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 basic, polygon, math, star, and symbol preset geometries."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtGui import QPainterPath

from atboffice.drawing.preset_geometries.clouds import build_cloud_path

BASIC_OPEN_GEOMETRIES = frozenset({"arc"})

_STAR_PRESETS: dict[str, tuple[int, float, float, float]] = {
    "star4": (4, 12500, 100000, 100000),
    "star5": (5, 19098, 105146, 110557),
    "star6": (6, 28868, 115470, 100000),
    "star7": (7, 34601, 102572, 105210),
    "star8": (8, 37500, 100000, 100000),
    "star10": (10, 42533, 105146, 100000),
    "star12": (12, 37500, 100000, 100000),
    "star16": (16, 37500, 100000, 100000),
    "star24": (24, 37500, 100000, 100000),
    "star32": (32, 37500, 100000, 100000),
}

_NGON_COUNTS: dict[str, int] = {
    "pentagon": 5,
    "heptagon": 7,
    "decagon": 10,
    "dodecagon": 12,
}


def _adj(adj: dict[str, Any], key: str, default: float) -> float:
    try:
        return float(adj.get(key, default))
    except (TypeError, ValueError):
        return default


def _pinned(adj: dict[str, Any], key: str, default: float, low: float, high: float) -> float:
    value = _adj(adj, key, default)
    return max(low, min(high, value)) if math.isfinite(value) else default


def _funnel(w: float, h: float) -> QPainterPath:
    """``funnel`` of ECMA-376: a cup tapering down from a rim one sees into (#1216).

    The outline leaves the rim 8 degrees below its widest place, and meets the round bottom,
    a quarter as large, at the same angle. The opening is a hole.
    """
    lean = 8.0
    rx, ry = w / 2.0, h / 4.0
    foot_rx, foot_ry = rx / 4.0, ry / 4.0
    rim = min(w, h) / 20.0
    path = QPainterPath()
    path.arcMoveTo(0.0, 0.0, w, 2.0 * ry, 180.0 + lean)
    path.arcTo(0.0, 0.0, w, 2.0 * ry, 180.0 + lean, -(180.0 + 2.0 * lean))
    path.arcTo(
        rx - foot_rx, h - 2.0 * foot_ry, 2.0 * foot_rx, 2.0 * foot_ry, -lean, -(180.0 - 2.0 * lean)
    )
    path.closeSubpath()
    path.addEllipse(rim, rim, w - 2.0 * rim, 2.0 * (ry - rim))
    return path


def _equal_sign(w: float, h: float, adj: dict[str, Any], crossed: bool) -> QPainterPath:
    """``mathEqual`` and ``mathNotEqual`` with the guides of ECMA-376 (#1145).

    ``adj1`` is how thick the bars are and the last guide the gap between them;
    ``mathNotEqual`` has the angle of its stroke in between.
    """
    thick = _pinned(adj, "adj1", 23520.0, 0.0, 50000.0 if crossed else 36745.0)
    gap = _pinned(adj, "adj3" if crossed else "adj2", 11760.0, 0.0, 100000.0 - 2.0 * thick)
    bar = h * thick / 100000.0
    cx, cy = w / 2.0, h / 2.0
    left, right = cx - w * 0.36745, cx + w * 0.36745
    y2, y3 = cy - h * gap / 200000.0, cy + h * gap / 200000.0
    y1, y4 = y2 - bar, y3 + bar
    path = QPainterPath()
    if not crossed:
        path.addRect(left, y1, right - left, bar)
        path.addRect(left, y3, right - left, bar)
        return path

    # The stroke is as thick as the bars; its ends are square and touch the top and bottom.
    angle = _pinned(adj, "adj2", 6600000.0, 4200000.0, 6600000.0) / 60000.0 - 90.0
    lean = cy * math.tan(math.radians(angle))
    length = math.hypot(lean, cy)
    if length <= 0.0:
        return path
    across = length * bar / cy
    top = cx + lean - across / 2.0  # the left side of the stroke at the top

    def side(y: float) -> float:
        return top - lean * y / cy

    run, drop = bar * cy / length, bar * abs(lean) / length
    if angle > 0.0:
        head = [(top, 0.0), (top + run, drop)]
    else:
        head = [(top + across - run, drop), (top + across, 0.0)]
    foot = [(w - x, h - y) for x, y in head]
    return _poly(
        path,
        [
            *[(left, y1), (side(y1), y1), *head, (side(y1) + across, y1), (right, y1)],
            *[(right, y2), (side(y2) + across, y2), (side(y3) + across, y3), (right, y3)],
            *[(right, y4), (side(y4) + across, y4), *foot, (side(y4), y4), (left, y4)],
            *[(left, y3), (side(y3), y3), (side(y2), y2), (left, y2)],
        ],
    )


def _poly(path: QPainterPath, pts: list[tuple[float, float]]) -> QPainterPath:
    path.moveTo(pts[0][0], pts[0][1])
    for x, y in pts[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def _add_star(path: QPainterPath, geom: str, w: float, h: float, adj: dict[str, Any]) -> None:
    n, default_adj, hf, vf = _STAR_PRESETS[geom]
    a = max(0.0, min(50000.0, _adj(adj, "adj", default_adj)))
    rx, ry = w / 2.0 * hf / 100000.0, h / 2.0 * vf / 100000.0
    cx, cy = w / 2.0, h / 2.0 * vf / 100000.0
    inner = a / 50000.0
    for i in range(2 * n):
        ang = -math.pi / 2.0 + i * math.pi / n
        f = 1.0 if i % 2 == 0 else inner
        x, y = cx + rx * f * math.cos(ang), cy + ry * f * math.sin(ang)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()


def _add_ngon(path: QPainterPath, n: int, w: float, h: float) -> None:
    cx, cy = w / 2.0, h / 2.0
    rx, ry = w / 2.0, h / 2.0
    for i in range(n):
        ang = -math.pi / 2.0 + i * (2.0 * math.pi / n)
        x, y = cx + rx * math.cos(ang), cy + ry * math.sin(ang)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()


def build_basic_path(geom: str, w: float, h: float, adj: dict[str, Any]) -> QPainterPath | None:
    """Return a QPainterPath for basic, polygon, math, star, and symbol presets."""
    ss = min(w, h)
    path = QPainterPath()

    if geom == "roundRect":
        r = ss * _adj(adj, "adj", 16667.0) / 100000.0
        path.addRoundedRect(0.0, 0.0, w, h, r, r)
        return path
    if geom in ("ellipse", "oval"):
        path.addEllipse(0.0, 0.0, w, h)
        return path
    if geom == "triangle":
        ax = w * _adj(adj, "adj", 50000.0) / 100000.0
        return _poly(path, [(ax, 0.0), (w, h), (0.0, h)])
    if geom == "rtTriangle":
        return _poly(path, [(0.0, 0.0), (w, h), (0.0, h)])
    if geom == "diamond":
        return _poly(path, [(w / 2.0, 0.0), (w, h / 2.0), (w / 2.0, h), (0.0, h / 2.0)])
    if geom == "parallelogram":
        x = ss * _adj(adj, "adj", 25000.0) / 100000.0
        return _poly(path, [(x, 0.0), (w, 0.0), (w - x, h), (0.0, h)])
    if geom == "trapezoid":
        x = ss * _adj(adj, "adj", 25000.0) / 100000.0
        return _poly(path, [(x, 0.0), (w - x, 0.0), (w, h), (0.0, h)])
    if geom == "hexagon":
        x = ss * _adj(adj, "adj", 25000.0) / 100000.0
        return _poly(
            path, [(x, 0.0), (w - x, 0.0), (w, h / 2.0), (w - x, h), (x, h), (0.0, h / 2.0)]
        )
    if geom == "octagon":
        x = ss * _adj(adj, "adj", 29289.0) / 100000.0
        return _poly(
            path,
            [
                (x, 0.0),
                (w - x, 0.0),
                (w, x),
                (w, h - x),
                (w - x, h),
                (x, h),
                (0.0, h - x),
                (0.0, x),
            ],
        )
    if geom in _NGON_COUNTS:
        _add_ngon(path, _NGON_COUNTS[geom], w, h)
        return path
    if geom in _STAR_PRESETS:
        _add_star(path, geom, w, h, adj)
        return path

    if geom == "plus":
        d = ss * max(0.0, min(50000.0, _adj(adj, "adj", 25000.0))) / 100000.0
        return _poly(
            path,
            [
                (d, 0.0),
                (w - d, 0.0),
                (w - d, d),
                (w, d),
                (w, h - d),
                (w - d, h - d),
                (w - d, h),
                (d, h),
                (d, h - d),
                (0.0, h - d),
                (0.0, d),
                (d, d),
            ],
        )

    if geom == "plaque":
        r = ss * max(0.0, min(50000.0, _adj(adj, "adj", 16667.0))) / 100000.0
        path.moveTo(r, 0.0)
        path.lineTo(w - r, 0.0)
        path.arcTo(w - r, -r, 2 * r, 2 * r, 180.0, 90.0)
        path.lineTo(w, h - r)
        path.arcTo(w - r, h - r, 2 * r, 2 * r, 90.0, 90.0)
        path.lineTo(r, h)
        path.arcTo(-r, h - r, 2 * r, 2 * r, 0.0, 90.0)
        path.lineTo(0.0, r)
        path.arcTo(-r, -r, 2 * r, 2 * r, 270.0, 90.0)
        path.closeSubpath()
        return path

    if geom == "bevel":
        t = ss * max(0.0, min(50000.0, _adj(adj, "adj", 12500.0))) / 100000.0
        path.addRect(0.0, 0.0, w, h)
        path.addRect(t, t, max(0.0, w - 2 * t), max(0.0, h - 2 * t))
        path.moveTo(0.0, 0.0)
        path.lineTo(t, t)
        path.moveTo(w, 0.0)
        path.lineTo(w - t, t)
        path.moveTo(w, h)
        path.lineTo(w - t, h - t)
        path.moveTo(0.0, h)
        path.lineTo(t, h - t)
        return path

    if geom == "frame":
        t = ss * max(0.0, min(50000.0, _adj(adj, "adj1", 12500.0))) / 100000.0
        path.addRect(0.0, 0.0, w, h)
        inner = QPainterPath()
        inner.addRect(t, t, max(0.0, w - 2 * t), max(0.0, h - 2 * t))
        return path.subtracted(inner)

    if geom == "halfFrame":
        hf = w * max(0.0, min(100000.0, _adj(adj, "adj1", 33333.0))) / 100000.0
        vf = h * max(0.0, min(100000.0, _adj(adj, "adj2", 33333.0))) / 100000.0
        return _poly(
            path,
            [(0.0, 0.0), (w, 0.0), (w - hf * 0.4, vf), (hf, vf), (hf, h - vf * 0.4), (0.0, h)],
        )

    if geom == "corner":
        vf = h * max(0.0, min(100000.0, _adj(adj, "adj1", 50000.0))) / 100000.0
        hf = w * max(0.0, min(100000.0, _adj(adj, "adj2", 50000.0))) / 100000.0
        return _poly(path, [(0.0, 0.0), (hf, 0.0), (hf, h - vf), (w, h - vf), (w, h), (0.0, h)])

    if geom == "diagStripe":
        dx = w * max(0.0, min(100000.0, _adj(adj, "adj", 50000.0))) / 100000.0
        dy = h * max(0.0, min(100000.0, _adj(adj, "adj", 50000.0))) / 100000.0
        return _poly(path, [(0.0, dy), (dx, 0.0), (w, 0.0), (0.0, h)])

    if geom in ("arc", "chord", "pie", "pieWedge", "blockArc"):
        st = _adj(adj, "adj1", 0.0 if geom != "arc" else 16200000.0) / 60000.0
        en_default = 0.0 if geom == "arc" else (16200000.0 if geom == "pie" else 5400000.0)
        en = _adj(adj, "adj2", en_default) / 60000.0
        sw = (en - st) % 360.0
        if sw == 0.0 and abs(en - st) > 1e-6:
            sw = 360.0
        if geom == "pieWedge":
            path.moveTo(0.0, h)
            path.lineTo(0.0, 0.0)
            path.arcTo(-w, 0.0, 2 * w, 2 * h, 90.0, -90.0)
            path.closeSubpath()
            return path
        if geom == "arc":
            path.arcMoveTo(0.0, 0.0, w, h, -st)
            path.arcTo(0.0, 0.0, w, h, -st, -sw)
            return path
        if geom == "chord":
            path.arcMoveTo(0.0, 0.0, w, h, -st)
            path.arcTo(0.0, 0.0, w, h, -st, -sw)
            path.closeSubpath()
            return path
        if geom == "pie":
            path.moveTo(w / 2.0, h / 2.0)
            path.arcTo(0.0, 0.0, w, h, -st, -sw)
            path.closeSubpath()
            return path
        # blockArc
        thick = ss * max(2000.0, min(48000.0, _adj(adj, "adj3", 25000.0))) / 100000.0
        irx, iry = max(1.0, w / 2.0 - thick), max(1.0, h / 2.0 - thick)
        st_rad = math.radians(st)
        end_rad = math.radians(st + sw)
        path.moveTo(w / 2.0 + (w / 2.0) * math.cos(st_rad), h / 2.0 + (h / 2.0) * math.sin(st_rad))
        path.arcTo(0.0, 0.0, w, h, -st, -sw)
        path.lineTo(w / 2.0 + irx * math.cos(end_rad), h / 2.0 + iry * math.sin(end_rad))
        path.arcTo(w / 2.0 - irx, h / 2.0 - iry, 2 * irx, 2 * iry, -(st + sw), sw)
        path.closeSubpath()
        return path

    if geom == "donut":
        t = ss * max(1000.0, min(49000.0, _adj(adj, "adj", 25000.0))) / 100000.0
        outer = QPainterPath()
        outer.addEllipse(0.0, 0.0, w, h)
        inner = QPainterPath()
        inner.addEllipse(t, t, max(1.0, w - 2 * t), max(1.0, h - 2 * t))
        return outer.subtracted(inner)

    if geom == "noSmoking":
        t = ss * max(2000.0, min(45000.0, _adj(adj, "adj", 18750.0))) / 100000.0
        outer = QPainterPath()
        outer.addEllipse(0.0, 0.0, w, h)
        inner = QPainterPath()
        inner.addEllipse(t, t, max(1.0, w - 2 * t), max(1.0, h - 2 * t))
        ring = outer.subtracted(inner)
        cx, cy = w / 2.0, h / 2.0
        d = t * 0.5
        bar = QPainterPath()
        rx, ry = w / 2.0 - t * 0.5, h / 2.0 - t * 0.5
        ang = math.pi / 4.0
        px, py = rx * math.cos(ang), ry * math.sin(ang)
        nx, ny = -math.sin(ang) * d, math.cos(ang) * d
        _poly(
            bar,
            [
                (cx - px - nx, cy - py - ny),
                (cx - px + nx, cy - py + ny),
                (cx + px + nx, cy + py + ny),
                (cx + px - nx, cy + py - ny),
            ],
        )
        return ring.united(bar)

    if geom == "can":
        ry = h * max(2000.0, min(45000.0, _adj(adj, "adj", 25000.0))) / 100000.0 * 0.5
        path.moveTo(0.0, ry)
        path.arcTo(0.0, 0.0, w, 2 * ry, 180.0, -180.0)
        path.lineTo(w, h - ry)
        path.arcTo(0.0, h - 2 * ry, w, 2 * ry, 0.0, -180.0)
        path.closeSubpath()
        path.moveTo(0.0, ry)
        path.arcTo(0.0, 0.0, w, 2 * ry, 180.0, 180.0)
        return path

    if geom == "cube":
        d = ss * max(2000.0, min(48000.0, _adj(adj, "adj", 25000.0))) / 100000.0
        _poly(path, [(0.0, d), (d, 0.0), (w, 0.0), (w, h - d), (w - d, h), (0.0, h)])
        path.moveTo(0.0, d)
        path.lineTo(w - d, d)
        path.lineTo(w, 0.0)
        path.moveTo(w - d, d)
        path.lineTo(w - d, h)
        return path

    if geom == "foldedCorner":
        d = ss * max(2000.0, min(48000.0, _adj(adj, "adj", 16667.0))) / 100000.0
        _poly(path, [(0.0, 0.0), (w, 0.0), (w, h - d), (w - d, h), (0.0, h)])
        path.moveTo(w, h - d)
        path.lineTo(w - d, h - d + d * 0.2)
        path.lineTo(w - d, h)
        return path

    if geom == "smileyFace":
        path.addEllipse(0.0, 0.0, w, h)
        er = ss * 0.055
        path.addEllipse(w * 0.32 - er, h * 0.36 - er, 2 * er, 2 * er)
        path.addEllipse(w * 0.68 - er, h * 0.36 - er, 2 * er, 2 * er)
        smile_y = h * (0.68 if _adj(adj, "adj", 4653.0) >= 0 else 0.78)
        path.moveTo(w * 0.28, h * 0.65)
        path.quadTo(w * 0.5, smile_y + h * 0.14, w * 0.72, h * 0.65)
        return path

    if geom == "heart":
        path.moveTo(w * 0.5, h * 0.28)
        path.cubicTo(w * 0.5, h * 0.05, w * 0.02, h * 0.02, 0.0, h * 0.35)
        path.cubicTo(0.0, h * 0.62, w * 0.32, h * 0.80, w * 0.5, h)
        path.cubicTo(w * 0.68, h * 0.80, w, h * 0.62, w, h * 0.35)
        path.cubicTo(w * 0.98, h * 0.02, w * 0.5, h * 0.05, w * 0.5, h * 0.28)
        path.closeSubpath()
        return path

    if geom == "lightningBolt":
        return _poly(
            path,
            [
                (w * 0.39, 0.0),
                (0.0, h * 0.18),
                (w * 0.35, h * 0.39),
                (w * 0.23, h * 0.45),
                (w * 0.55, h * 0.65),
                (w * 0.43, h * 0.70),
                (w, h),
                (w * 0.66, h * 0.59),
                (w * 0.77, h * 0.53),
                (w * 0.52, h * 0.30),
                (w * 0.64, h * 0.25),
            ],
        )

    if geom == "sun":
        _add_star(path, "star8", w, h, {"adj": 32000})
        r_in = ss * 0.24
        path.addEllipse(w / 2.0 - r_in, h / 2.0 - r_in, 2 * r_in, 2 * r_in)
        return path

    if geom == "moon":
        f = max(0.1, min(0.88, _adj(adj, "adj", 50000.0) / 100000.0))
        path.moveTo(w, 0.0)
        path.cubicTo(w * 0.22, 0.0, w * 0.22, h, w, h)
        path.cubicTo(-w * (1.0 - f) * 0.35, h * 0.88, -w * (1.0 - f) * 0.35, h * 0.12, w, 0.0)
        path.closeSubpath()
        return path

    if geom == "cloud":
        return build_cloud_path(w, h)

    if geom == "teardrop":
        path.moveTo(w, 0.0)
        path.lineTo(w, h * 0.5)
        path.arcTo(0.0, 0.0, w, h, 0.0, -270.0)
        path.closeSubpath()
        return path

    if geom == "funnel":
        return _funnel(w, h)

    if geom in ("gear6", "gear9"):
        teeth = 6 if geom == "gear6" else 9
        cx, cy = w / 2.0, h / 2.0
        r_out = ss * 0.48
        r_in = ss * 0.35
        for i in range(teeth):
            a0 = i * (2 * math.pi / teeth)
            da = math.pi / (teeth * 2.0)
            pts = [
                (cx + r_in * math.cos(a0 - da), cy + r_in * math.sin(a0 - da)),
                (cx + r_out * math.cos(a0 - da * 0.6), cy + r_out * math.sin(a0 - da * 0.6)),
                (cx + r_out * math.cos(a0 + da * 0.6), cy + r_out * math.sin(a0 + da * 0.6)),
                (cx + r_in * math.cos(a0 + da), cy + r_in * math.sin(a0 + da)),
            ]
            for j, (px, py) in enumerate(pts):
                if i == 0 and j == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
        path.closeSubpath()
        r_hole = ss * 0.14
        path.addEllipse(cx - r_hole, cy - r_hole, 2 * r_hole, 2 * r_hole)
        return path

    if geom in ("irregularSeal1", "irregularSeal2"):
        n = 12 if geom == "irregularSeal1" else 16
        cx, cy = w / 2.0, h / 2.0
        for i in range(2 * n):
            ang = i * math.pi / n
            if i % 2 == 0:
                f = 0.92 + 0.08 * math.sin(i * 1.7)
            else:
                f = 0.58 + 0.10 * math.cos(i * 1.3)
            px, py = cx + (w / 2.0) * f * math.cos(ang), cy + (h / 2.0) * f * math.sin(ang)
            if i == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        path.closeSubpath()
        return path

    if geom == "mathPlus":
        t = ss * 0.22
        m = ss * 0.12
        cx, cy = w / 2.0, h / 2.0
        return _poly(
            path,
            [
                (cx - t / 2, m),
                (cx + t / 2, m),
                (cx + t / 2, cy - t / 2),
                (w - m, cy - t / 2),
                (w - m, cy + t / 2),
                (cx + t / 2, cy + t / 2),
                (cx + t / 2, h - m),
                (cx - t / 2, h - m),
                (cx - t / 2, cy + t / 2),
                (m, cy + t / 2),
                (m, cy - t / 2),
                (cx - t / 2, cy - t / 2),
            ],
        )

    if geom == "mathMinus":
        t = h * 0.22
        m = w * 0.12
        path.addRect(m, (h - t) / 2.0, w - 2 * m, t)
        return path

    if geom == "mathMultiply":
        t = ss * 0.18
        m = ss * 0.18
        p1 = QPainterPath()
        _poly(p1, [(m, m + t), (m + t, m), (w - m, h - m - t), (w - m - t, h - m)])
        p2 = QPainterPath()
        _poly(p2, [(w - m - t, m), (w - m, m + t), (m + t, h - m), (m, h - m - t)])
        return p1.united(p2)

    if geom == "mathDivide":
        t = h * 0.18
        m = w * 0.12
        path.addRect(m, (h - t) / 2.0, w - 2 * m, t)
        r = ss * 0.11
        path.addEllipse(w / 2.0 - r, h * 0.22 - r, 2 * r, 2 * r)
        path.addEllipse(w / 2.0 - r, h * 0.78 - r, 2 * r, 2 * r)
        return path

    if geom in ("mathEqual", "mathNotEqual"):
        return _equal_sign(w, h, adj, crossed=geom == "mathNotEqual")

    return None
