# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 banner, ribbon, scroll and wave preset geometries."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QPainterPath


def _adj(
    adj: dict[str, Any], key: str, default: float, lo: float = 0.0, hi: float = 50000.0
) -> float:
    try:
        v = float(adj.get(key, default))
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v))


def _build_ribbon(w: float, h: float, adj: dict[str, Any], up: bool) -> QPainterPath:
    """ribbon (up=False: center banner lower) / ribbon2 (up=True: center banner upper)."""
    wing = w * _adj(adj, "adj1", 16667.0, 0.0, 45000.0) / 100000.0
    bh = h * _adj(adj, "adj2", 50000.0, 15000.0, 85000.0) / 100000.0
    drop = h - bh
    fold = min(wing * 0.35, w * 0.08)
    path = QPainterPath()
    if not up:
        # Banner body in top [0..bh], tails drop down to h
        path.moveTo(0.0, drop)
        path.lineTo(wing, drop)
        path.lineTo(wing * 0.5, (drop + h) / 2.0)
        path.lineTo(0.0, h)
        path.lineTo(wing * 0.35, (drop + h) / 2.0)
        path.closeSubpath()
        # Simplified cohesive banner + wings
        p2 = QPainterPath()
        p2.moveTo(0.0, drop)
        p2.lineTo(wing + fold, drop)
        p2.lineTo(wing, 0.0)
        p2.lineTo(w - wing, 0.0)
        p2.lineTo(w - wing - fold, drop)
        p2.lineTo(w, drop)
        p2.lineTo(w - wing * 0.45, (drop + h) / 2.0)
        p2.lineTo(w, h)
        p2.lineTo(w - wing, h)
        p2.lineTo(w - wing, bh)
        p2.lineTo(wing, bh)
        p2.lineTo(wing, h)
        p2.lineTo(0.0, h)
        p2.lineTo(wing * 0.45, (drop + h) / 2.0)
        p2.closeSubpath()
        return p2

    # ribbon2: banner body at bottom, tails rise at top
    path.moveTo(0.0, 0.0)
    path.lineTo(wing, 0.0)
    path.lineTo(wing, drop)
    path.lineTo(w - wing, drop)
    path.lineTo(w - wing, 0.0)
    path.lineTo(w, 0.0)
    path.lineTo(w - wing * 0.45, bh / 2.0)
    path.lineTo(w, bh)
    path.lineTo(w - wing - fold, bh)
    path.lineTo(w - wing, h)
    path.lineTo(wing, h)
    path.lineTo(wing + fold, bh)
    path.lineTo(0.0, bh)
    path.lineTo(wing * 0.45, bh / 2.0)
    path.closeSubpath()
    return path


def _build_scroll(w: float, h: float, adj: dict[str, Any], horizontal: bool) -> QPainterPath:
    curl = min(w, h) * _adj(adj, "adj", 12500.0, 2000.0, 25000.0) / 100000.0
    path = QPainterPath()
    if horizontal:
        path.moveTo(curl, 0.0)
        path.lineTo(w - curl, 0.0)
        path.arcTo(w - 2 * curl, 0.0, 2 * curl, 2 * curl, 90.0, -180.0)
        path.lineTo(w - curl, h - 2 * curl)
        path.lineTo(w - curl, h)
        path.lineTo(curl, h)
        path.arcTo(0.0, h - 2 * curl, 2 * curl, 2 * curl, 270.0, -180.0)
        path.lineTo(curl, 2 * curl)
        path.lineTo(0.0, 2 * curl)
        path.arcTo(0.0, 0.0, 2 * curl, 2 * curl, 180.0, -90.0)
        path.closeSubpath()
    else:
        path.moveTo(2 * curl, 0.0)
        path.lineTo(w, 0.0)
        path.arcTo(w - 2 * curl, 0.0, 2 * curl, 2 * curl, 90.0, -90.0)
        path.lineTo(w, h - curl)
        path.lineTo(w - 2 * curl, h - curl)
        path.arcTo(w - 2 * curl, h - 2 * curl, 2 * curl, 2 * curl, 0.0, -180.0)
        path.lineTo(curl, h)
        path.arcTo(0.0, h - 2 * curl, 2 * curl, 2 * curl, 270.0, -90.0)
        path.lineTo(0.0, curl)
        path.arcTo(0.0, 0.0, 2 * curl, 2 * curl, 180.0, -180.0)
        path.closeSubpath()
    return path


def build_banner_path(geom: str, w: float, h: float, adj: dict[str, Any]) -> QPainterPath | None:
    """Return a QPainterPath for banner/ribbon/scroll/wave presets, or ``None``."""
    path = QPainterPath()

    if geom in ("ribbon", "ellipseRibbon"):
        return _build_ribbon(w, h, adj, up=False)
    if geom in ("ribbon2", "ellipseRibbon2"):
        return _build_ribbon(w, h, adj, up=True)
    if geom == "leftRightRibbon":
        return _build_ribbon(w, h, adj, up=False)
    if geom == "horizontalScroll":
        return _build_scroll(w, h, adj, horizontal=True)
    if geom == "verticalScroll":
        return _build_scroll(w, h, adj, horizontal=False)

    if geom == "wave":
        amp = h * _adj(adj, "adj1", 12500.0, 0.0, 20000.0) / 100000.0
        off = w * (float(adj.get("adj2", 0.0)) / 100000.0) * 0.25
        y_top = amp
        y_bot = h - amp
        path.moveTo(max(0.0, off), y_top)
        path.cubicTo(w * 0.33, y_top - 2 * amp, w * 0.67, y_top + 2 * amp, w, y_top)
        path.lineTo(max(0.0, w - off), y_bot)
        path.cubicTo(w * 0.67, y_bot + 2 * amp, w * 0.33, y_bot - 2 * amp, 0.0, y_bot)
        path.closeSubpath()
        return path

    if geom == "doubleWave":
        amp = h * _adj(adj, "adj1", 6250.0, 0.0, 12500.0) / 100000.0
        y_top = amp
        y_bot = h - amp
        path.moveTo(0.0, y_top)
        path.cubicTo(w * 0.16, y_top - 2 * amp, w * 0.34, y_top + 2 * amp, w * 0.5, y_top)
        path.cubicTo(w * 0.66, y_top - 2 * amp, w * 0.84, y_top + 2 * amp, w, y_top)
        path.lineTo(w, y_bot)
        path.cubicTo(w * 0.84, y_bot + 2 * amp, w * 0.66, y_bot - 2 * amp, w * 0.5, y_bot)
        path.cubicTo(w * 0.34, y_bot + 2 * amp, w * 0.16, y_bot - 2 * amp, 0.0, y_bot)
        path.closeSubpath()
        return path

    return None
