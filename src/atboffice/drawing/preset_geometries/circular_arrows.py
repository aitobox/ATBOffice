# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``circularArrow`` and ``leftCircularArrow`` by the guides of ECMA-376 (#1361)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath

from atboffice.drawing.preset_geometries.angles import (
    ANGLE_UNITS,
    ellipse_parameter,
    ellipse_point,
    guide,
)

CIRCULAR_ARROW_GEOMETRIES = frozenset({"circularArrow", "leftCircularArrow"})

_LAST_ANGLE = 21599999.0
#: ``adj3``, where the head begins; the other defaults are the same for both arrows.
_DEFAULT_END = {"circularArrow": 20457681.0, "leftCircularArrow": 1142319.0}


def _crossing(
    start: tuple[float, float], direction: tuple[float, float], rx: float, ry: float, sign: int
) -> float | None:
    """How far from ``start`` its line along ``direction`` first meets an ellipse at (0, 0).

    Only the side of ``sign`` counts; None where the line passes the ellipse by.
    """
    (px, py), (dx, dy) = start, direction
    a = (dx / rx) ** 2 + (dy / ry) ** 2
    b = 2.0 * (px * dx / rx**2 + py * dy / ry**2)
    c = (px / rx) ** 2 + (py / ry) ** 2 - 1.0
    root = b * b - 4.0 * a * c
    if a <= 0.0 or root < 0.0:
        return None
    found = [(-b + s * math.sqrt(root)) / (2.0 * a) for s in (-1.0, 1.0)]
    return min((t for t in found if t * sign >= 0.0), key=abs, default=None)


def build_circular_arrow(geom: str, w: float, h: float, adj: Mapping[str, Any]) -> QPainterPath:
    """A ring from ``adj4`` to ``adj3`` with a head that reaches ``adj2`` further.

    ``adj1`` is the thickness of the ring and ``adj5`` half the width of the head. The ring of
    ``leftCircularArrow`` runs anticlockwise.
    """
    turn = -1.0 if geom == "leftCircularArrow" else 1.0
    short = min(w, h)
    half_head = short * guide(adj, "adj5", 12500.0, 0.0, 25000.0) / 100000.0
    thick = min(2.0 * half_head, short * guide(adj, "adj1", 12500.0, 0.0, 50000.0) / 100000.0)
    end = math.radians(guide(adj, "adj3", _DEFAULT_END[geom], 1.0, _LAST_ANGLE) / ANGLE_UNITS)
    start = math.radians(guide(adj, "adj4", 10800000.0, 0.0, _LAST_ANGLE) / ANGLE_UNITS)

    least = 1e-3  # a ring as thick as its box has no opening
    outer = (w / 2.0 + thick / 2.0 - half_head, h / 2.0 + thick / 2.0 - half_head)
    inner = (max(least, outer[0] - thick), max(least, outer[1] - thick))
    middle = (inner[0] + thick / 2.0, inner[1] + thick / 2.0)

    neck = ellipse_point(0.0, 0.0, *middle, end)
    # The head leans at most until its base touches the opening of the ring.
    reach = math.hypot(*neck)
    steepest = math.acos(min(1.0, min(inner) / reach)) if reach > 0.0 else 0.0
    # Files give the angle of the left arrow with either sign.
    wanted = guide(adj, "adj2", 1142319.0, -_LAST_ANGLE, _LAST_ANGLE)
    wanted = abs(wanted) if turn < 0.0 else max(0.0, wanted)
    lean = min(steepest, math.radians(wanted / ANGLE_UNITS))
    tip_angle = end + turn * lean
    along = (math.cos(tip_angle), math.sin(tip_angle))

    def on_base(distance: float) -> tuple[float, float]:
        return neck[0] + distance * along[0], neck[1] + distance * along[1]

    beyond = _crossing(neck, along, *outer, 1)
    within = _crossing(neck, along, *inner, -1)
    outer_end = on_base(thick / 2.0 if beyond is None else beyond)
    inner_end = on_base(-thick / 2.0 if within is None else within)

    cx, cy = w / 2.0, h / 2.0
    full = 2.0 * math.pi

    def sweep(radii: tuple[float, float], point: tuple[float, float]) -> tuple[float, float]:
        """Where the arc of ``radii`` begins and how far it runs to ``point``, clockwise."""
        first = ellipse_parameter(*radii, start)
        last = math.atan2(point[1] / radii[1], point[0] / radii[0])
        return first, turn * ((turn * (last - first)) % full)

    def arc(radii: tuple[float, float], first: float, length: float) -> None:
        rect = QRectF(cx - radii[0], cy - radii[1], 2.0 * radii[0], 2.0 * radii[1])
        path.arcTo(rect, -math.degrees(first), -math.degrees(length))  # Qt's are anticlockwise

    path = QPainterPath()
    first, length = sweep(outer, outer_end)
    rect = QRectF(cx - outer[0], cy - outer[1], 2.0 * outer[0], 2.0 * outer[1])
    path.arcMoveTo(rect, -math.degrees(first))
    arc(outer, first, length)
    tip = ellipse_point(0.0, 0.0, *middle, tip_angle)
    for x, y in (on_base(half_head), tip, on_base(-half_head), inner_end):
        path.lineTo(cx + x, cy + y)
    first, length = sweep(inner, inner_end)
    arc(inner, first + length, -length)
    path.closeSubpath()
    return path


__all__ = ["CIRCULAR_ARROW_GEOMETRIES", "build_circular_arrow"]
