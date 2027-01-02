# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``gear6`` and ``gear9`` by the guides of ECMA-376: solid, with one tooth on top (#1361)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath

from atboffice.drawing.preset_geometries.angles import ellipse_parameter, ellipse_point, guide

#: Teeth, the defaults of ``adj1`` and ``adj2``, and the greatest ``adj2``.
_GEARS = {"gear6": (6, 15000.0, 3526.0, 5358.0), "gear9": (9, 10000.0, 1763.0, 2679.0)}
GEAR_GEOMETRIES = frozenset(_GEARS)


def build_gear(geom: str, w: float, h: float, adj: Mapping[str, Any]) -> QPainterPath:
    """``adj1`` is the height of a tooth and ``adj2`` how far each of its sides slopes."""
    teeth, height, slope, steepest = _GEARS[geom]
    short = min(w, h)
    tall = short * guide(adj, "adj1", height, 0.0, 20000.0) / 100000.0
    slant = short * guide(adj, "adj2", slope, 0.0, steepest) / 100000.0
    cx, cy, rx, ry = w / 2.0, h / 2.0, w / 2.0 - tall, h / 2.0 - tall
    half = math.atan2((tall + slant) / 2.0, min(rx, ry))
    wheel = QRectF(cx - rx, cy - ry, 2.0 * rx, 2.0 * ry)

    path = QPainterPath()
    step = 2.0 * math.pi / teeth
    for tooth in range(teeth):
        # Qt's arc starts where it says it does: a point of our own there would be a hair
        # off and leave a spur on the outline.
        middle = -math.pi / 2.0 + tooth * step
        first = ellipse_parameter(rx, ry, middle + half)
        last = ellipse_parameter(rx, ry, middle + step - half)
        if tooth == 0:
            path.arcMoveTo(wheel, -math.degrees(first))
        path.arcTo(wheel, -math.degrees(first), -math.degrees((last - first) % (2.0 * math.pi)))
        ax, ay = ellipse_point(cx, cy, rx, ry, middle + step - half)
        dx, dy = ellipse_point(cx, cy, rx, ry, middle + step + half)
        root = math.hypot(dx - ax, dy - ay)
        if root > 0.0:
            ux, uy = (dx - ax) / root, (dy - ay) / root
            out_x, out_y = uy * tall, -ux * tall
            path.lineTo(ax + ux * slant + out_x, ay + uy * slant + out_y)
            path.lineTo(dx - ux * slant + out_x, dy - uy * slant + out_y)
    path.closeSubpath()
    return path


__all__ = ["GEAR_GEOMETRIES", "build_gear"]
