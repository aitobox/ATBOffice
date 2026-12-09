# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 flowchart preset geometries (all 28 standard shapes)."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtGui import QPainterPath


def _poly(path: QPainterPath, pts: list[tuple[float, float]]) -> QPainterPath:
    path.moveTo(pts[0][0], pts[0][1])
    for x, y in pts[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def build_flowchart_path(geom: str, w: float, h: float, adj: dict[str, Any]) -> QPainterPath | None:
    """Return a QPainterPath for any ECMA-376 ``flowChart*`` preset, or ``None``."""
    if not geom.startswith("flowChart"):
        return None
    path = QPainterPath()

    if geom == "flowChartProcess":
        path.addRect(0.0, 0.0, w, h)
        return path
    if geom == "flowChartAlternateProcess":
        r = min(w, h) * float(adj.get("adj", 16667)) / 100000.0
        path.addRoundedRect(0.0, 0.0, w, h, r, r)
        return path
    if geom == "flowChartDecision":
        return _poly(path, [(w / 2.0, 0.0), (w, h / 2.0), (w / 2.0, h), (0.0, h / 2.0)])
    if geom == "flowChartData":
        dx = w * 0.2
        return _poly(path, [(dx, 0.0), (w, 0.0), (w - dx, h), (0.0, h)])
    if geom == "flowChartPredefinedProcess":
        dx = w * 0.12
        path.addRect(0.0, 0.0, w, h)
        path.moveTo(dx, 0.0)
        path.lineTo(dx, h)
        path.moveTo(w - dx, 0.0)
        path.lineTo(w - dx, h)
        return path
    if geom == "flowChartInternalStorage":
        dx, dy = w * 0.14, h * 0.14
        path.addRect(0.0, 0.0, w, h)
        path.moveTo(dx, 0.0)
        path.lineTo(dx, h)
        path.moveTo(0.0, dy)
        path.lineTo(w, dy)
        return path
    if geom == "flowChartDocument":
        wave_y = h * 0.85
        amp = h * 0.12
        path.moveTo(0.0, 0.0)
        path.lineTo(w, 0.0)
        path.lineTo(w, wave_y)
        path.cubicTo(w * 0.68, wave_y - amp, w * 0.35, h + amp * 0.6, 0.0, wave_y)
        path.closeSubpath()
        return path
    if geom == "flowChartMultidocument":
        dx, dy = w * 0.08, h * 0.08
        bw, bh = w - 2 * dx, h - 2 * dy
        # Back sheets (top-right)
        path.moveTo(dx, dy)
        path.lineTo(dx, 0.0)
        path.lineTo(w, 0.0)
        path.lineTo(w, bh)
        path.lineTo(w - dx, bh)
        # Front wavy document
        wy = 2 * dy + bh * 0.84
        amp = bh * 0.12
        path.moveTo(0.0, 2 * dy)
        path.lineTo(bw, 2 * dy)
        path.lineTo(bw, wy)
        path.cubicTo(bw * 0.68, wy - amp, bw * 0.35, h + amp * 0.5, 0.0, wy)
        path.closeSubpath()
        return path
    if geom == "flowChartTerminator":
        r = min(w, h) / 2.0
        path.addRoundedRect(0.0, 0.0, w, h, r, r)
        return path
    if geom == "flowChartPreparation":
        dx = w * 0.2
        return _poly(
            path, [(dx, 0.0), (w - dx, 0.0), (w, h / 2.0), (w - dx, h), (dx, h), (0.0, h / 2.0)]
        )
    if geom == "flowChartManualInput":
        return _poly(path, [(0.0, h * 0.22), (w, 0.0), (w, h), (0.0, h)])
    if geom == "flowChartManualOperation":
        dx = w * 0.2
        return _poly(path, [(0.0, 0.0), (w, 0.0), (w - dx, h), (dx, h)])
    if geom == "flowChartConnector":
        path.addEllipse(0.0, 0.0, w, h)
        return path
    if geom == "flowChartOffpageConnector":
        return _poly(path, [(0.0, 0.0), (w, 0.0), (w, h * 0.72), (w / 2.0, h), (0.0, h * 0.72)])
    if geom == "flowChartPunchedCard":
        dx, dy = w * 0.2, h * 0.22
        return _poly(path, [(dx, 0.0), (w, 0.0), (w, h), (0.0, h), (0.0, dy)])
    if geom == "flowChartPunchedTape":
        amp = h * 0.08
        path.moveTo(0.0, amp)
        path.cubicTo(w * 0.25, amp * 2.2, w * 0.75, -amp * 0.5, w, amp)
        path.lineTo(w, h - amp)
        path.cubicTo(w * 0.75, h - amp * 2.2, w * 0.25, h + amp * 0.5, 0.0, h - amp)
        path.closeSubpath()
        return path
    if geom == "flowChartSummingJunction":
        path.addEllipse(0.0, 0.0, w, h)
        rx, ry = w / 2.0, h / 2.0
        d = math.cos(math.pi / 4.0)
        path.moveTo(rx - rx * d, ry - ry * d)
        path.lineTo(rx + rx * d, ry + ry * d)
        path.moveTo(rx + rx * d, ry - ry * d)
        path.lineTo(rx - rx * d, ry + ry * d)
        return path
    if geom == "flowChartOr":
        path.addEllipse(0.0, 0.0, w, h)
        path.moveTo(w / 2.0, 0.0)
        path.lineTo(w / 2.0, h)
        path.moveTo(0.0, h / 2.0)
        path.lineTo(w, h / 2.0)
        return path
    if geom == "flowChartCollate":
        return _poly(path, [(0.0, 0.0), (w, 0.0), (0.0, h), (w, h)])
    if geom == "flowChartSort":
        _poly(path, [(w / 2.0, 0.0), (w, h / 2.0), (w / 2.0, h), (0.0, h / 2.0)])
        path.moveTo(0.0, h / 2.0)
        path.lineTo(w, h / 2.0)
        return path
    if geom == "flowChartExtract":
        return _poly(path, [(w / 2.0, 0.0), (w, h), (0.0, h)])
    if geom == "flowChartMerge":
        return _poly(path, [(0.0, 0.0), (w, 0.0), (w / 2.0, h)])
    if geom == "flowChartOnlineStorage":
        rx = w * 0.16
        path.moveTo(rx, 0.0)
        path.lineTo(w, 0.0)
        path.arcTo(w - 2 * rx, 0.0, 2 * rx, h, 90.0, 180.0)
        path.lineTo(rx, h)
        path.arcTo(0.0, 0.0, 2 * rx, h, 270.0, -180.0)
        path.closeSubpath()
        return path
    if geom == "flowChartDelay":
        r = w * 0.5
        path.moveTo(0.0, 0.0)
        path.lineTo(w - r, 0.0)
        path.arcTo(w - 2 * r, 0.0, 2 * r, h, 90.0, -180.0)
        path.lineTo(0.0, h)
        path.closeSubpath()
        return path
    if geom == "flowChartMagneticTape":
        path.addEllipse(0.0, 0.0, w, h)
        path.moveTo(w / 2.0, h)
        path.lineTo(w, h)
        return path
    if geom == "flowChartMagneticDisk":
        ry = h * 0.16
        path.moveTo(0.0, ry)
        path.arcTo(0.0, 0.0, w, 2 * ry, 180.0, -180.0)
        path.lineTo(w, h - ry)
        path.arcTo(0.0, h - 2 * ry, w, 2 * ry, 0.0, -180.0)
        path.closeSubpath()
        # Top cap rim
        path.moveTo(0.0, ry)
        path.arcTo(0.0, 0.0, w, 2 * ry, 180.0, 180.0)
        return path
    if geom == "flowChartMagneticDrum":
        rx = w * 0.16
        path.moveTo(rx, 0.0)
        path.lineTo(w - rx, 0.0)
        path.arcTo(w - 2 * rx, 0.0, 2 * rx, h, 90.0, -180.0)
        path.lineTo(rx, h)
        path.arcTo(0.0, 0.0, 2 * rx, h, 270.0, -180.0)
        path.closeSubpath()
        # Right inner ellipse rim
        path.moveTo(w - rx, 0.0)
        path.arcTo(w - 2 * rx, 0.0, 2 * rx, h, 90.0, 180.0)
        return path
    if geom == "flowChartDisplay":
        dx = w * 0.2
        path.moveTo(dx, 0.0)
        path.lineTo(w - dx, 0.0)
        path.arcTo(w - 2 * dx, 0.0, 2 * dx, h, 90.0, -180.0)
        path.lineTo(dx, h)
        path.lineTo(0.0, h / 2.0)
        path.closeSubpath()
        return path

    return None
