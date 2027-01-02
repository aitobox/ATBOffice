# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Angles and guides of ECMA-376 presets that are built from parts of an ellipse."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

#: Units of an ``ST_Angle`` in one degree.
ANGLE_UNITS = 60000.0


def guide(adj: Mapping[str, Any], name: str, default: float, low: float, high: float) -> float:
    """The adjust value ``name`` within ``low`` and ``high``."""
    try:
        value = float(adj.get(name, default))
    except (TypeError, ValueError):
        value = default
    if not math.isfinite(value):
        value = default
    return max(low, min(high, value))


def ellipse_parameter(rx: float, ry: float, angle: float) -> float:
    """The parameter of the point of an ellipse that is seen at ``angle`` from its centre.

    Both are in radians and clockwise. They differ unless the ellipse is a circle.
    """
    return math.atan2(rx * math.sin(angle), ry * math.cos(angle))


def ellipse_point(cx: float, cy: float, rx: float, ry: float, angle: float) -> tuple[float, float]:
    """The point of an ellipse that is seen at ``angle`` from its centre."""
    t = ellipse_parameter(rx, ry, angle)
    return cx + rx * math.cos(t), cy + ry * math.sin(t)


__all__ = ["ANGLE_UNITS", "ellipse_parameter", "ellipse_point", "guide"]
