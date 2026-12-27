# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The ``cloud`` and ``cloudCallout`` presets with the guides of ECMA-376 (#1147)."""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath

_UNITS = 43200.0
_START = (3900.0, 14370.0)
#: The lobes, clockwise from the left: radii, first angle and sweep (60000ths of a degree).
_LOBES: tuple[tuple[int, int, int, int], ...] = (
    (6753, 9190, -11429249, 7426832),
    (5333, 7267, -8646143, 5396714),
    (4365, 5945, -8748475, 5983381),
    (4857, 6595, -7859164, 7034504),
    (5333, 7273, -4722533, 6541615),
    (6775, 9220, -2776035, 7816140),
    (5785, 7867, 37501, 6842000),
    (6752, 9215, 1347096, 6910353),
    (7720, 10543, 3974558, 4542661),
    (4360, 5918, -16496525, 8804134),
    (4345, 5945, -14809710, 9151131),
)
# Of the shorter side: the radii of the bubbles from the tip to the cloud, and how far
# their places keep from the cloud.
_BUBBLES = (600 / 21600, 1200 / 21600, 1800 / 21600)
_NEAR_CLOUD = 6600 / 21600
_LAST_BUBBLE = 4800 / 21600


def _on_ellipse(angle: float, rx: float, ry: float) -> float:
    """The ellipse parameter of the point seen at ``angle`` from the centre, in radians."""
    turn = math.atan2(rx * math.sin(angle), ry * math.cos(angle))
    return turn + 2.0 * math.pi * round((angle - turn) / (2.0 * math.pi))


def build_cloud_path(w: float, h: float) -> QPainterPath:
    """The outline of a cloud filling ``w`` x ``h``."""
    path = QPainterPath()
    kx, ky = w / _UNITS, h / _UNITS
    x, y = _START
    path.moveTo(x * kx, y * ky)
    for rx, ry, first, sweep in _LOBES:
        start = _on_ellipse(math.radians(first / 60000.0), rx, ry)
        end = _on_ellipse(math.radians((first + sweep) / 60000.0), rx, ry)
        left, top = x - rx * math.cos(start) - rx, y - ry * math.sin(start) - ry
        path.arcTo(
            QRectF(left * kx, top * ky, 2.0 * rx * kx, 2.0 * ry * ky),
            -math.degrees(start),
            -math.degrees(end - start),
        )
        x = left + rx + rx * math.cos(end)
        y = top + ry + ry * math.sin(end)
    path.closeSubpath()
    return path


def build_cloud_callout_path(w: float, h: float, tip_x: float, tip_y: float) -> QPainterPath:
    """A cloud with three bubbles on the way to the tip."""
    path = build_cloud_path(w, h)
    short = min(w, h)
    dx, dy = w / 2.0 - tip_x, h / 2.0 - tip_y
    away = math.hypot(dx / w, dy / h) * 2.0  # 1 on the ellipse that fills the box
    # From the tip to that ellipse, along the line to the middle of the cloud.
    share = 1.0 - 1.0 / away if away > 0.0 else 0.0
    gx, gy = dx * share, dy * share
    reach = math.hypot(gx, gy)
    third = (reach - short * _NEAR_CLOUD) / 3.0
    first, second, last = (short * radius for radius in _BUBBLES)
    for radius, along in (
        (first, 0.0),
        (second, third + last),
        (last, 2.0 * third + short * _LAST_BUBBLE),
    ):
        part = along / reach if reach > 0.0 else 0.0
        cx, cy = tip_x + gx * part, tip_y + gy * part
        path.addEllipse(cx - radius, cy - radius, 2.0 * radius, 2.0 * radius)
    return path


__all__ = ["build_cloud_callout_path", "build_cloud_path"]
