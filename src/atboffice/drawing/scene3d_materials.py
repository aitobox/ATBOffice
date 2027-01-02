# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""How the materials of ``a:sp3d prstMaterial`` shine under a ``twoPt`` light rig (#1364).

Measured on PowerPoint 2010's picture of six extruded rings, whose rig is turned a quarter
(``rev`` 90 degrees) and whose camera shows them from behind. For how far a side wall looks
down (-1 up, 1 down) a table gives the share of its colour that the light leaves, and the white
highlight on top. No picture shows these materials under a rig that is turned otherwise.
"""

from __future__ import annotations

import math
from typing import Any, NamedTuple

_Row = tuple[float, float, float]  # how far down, share of the colour, highlight


class Material(NamedTuple):
    walls: tuple[_Row, ...]
    back: float  # the share of its colour the back face keeps

    def wall(self, down: float) -> tuple[float, float]:
        """The share and the highlight of a wall that looks ``down`` that far."""
        down = max(-1.0, min(1.0, down))
        for (x0, share0, add0), (x1, share1, add1) in zip(self.walls, self.walls[1:]):
            if down <= x1:
                t = (down - x0) / (x1 - x0)
                return share0 + (share1 - share0) * t, add0 + (add1 - add0) * t
        return self.walls[-1][1:]


def _shiny(highlights: dict[float, float]) -> tuple[_Row, ...]:
    """A matte surface with ``highlights``."""
    return tuple((down, share, highlights.get(down, 0.0)) for down, share, _add in _MATTE)


_MATTE: tuple[_Row, ...] = (
    (-1.0, 0.69, 0.0),
    (-0.88, 0.76, 0.0),
    (-0.7, 0.80, 0.0),
    (-0.6, 0.80, 0.0),
    (-0.52, 0.80, 0.0),
    (-0.45, 0.79, 0.0),
    (-0.36, 0.78, 0.0),
    (-0.26, 0.76, 0.0),
    (-0.18, 0.74, 0.0),
    (-0.09, 0.72, 0.0),
    (0.0, 0.69, 0.0),
    (0.1, 0.65, 0.0),
    (0.25, 0.59, 0.0),
    (0.45, 0.49, 0.0),
    (0.65, 0.36, 0.0),
    (0.8, 0.25, 0.0),
    (1.0, 0.255, 0.0),
)
_WARM_MATTE = _shiny(
    {-0.7: 13, -0.6: 31, -0.52: 44, -0.45: 53, -0.36: 61, -0.26: 57, -0.18: 53, -0.09: 40}
    | {0.0: 27, 0.1: 14, 0.25: 4, 1.0: 9}
)
_PLASTIC = _shiny(
    {-0.7: 7, -0.6: 42, -0.52: 97, -0.45: 150, -0.36: 155, -0.26: 155, -0.18: 154, -0.09: 87}
    | {0.0: 40, 0.1: 11}
)
_METAL: tuple[_Row, ...] = (
    (-1.0, 0.83, 0.0),
    (-0.88, 0.80, 0.0),
    (-0.8, 0.83, 0.0),
    (-0.7, 0.85, 12.0),
    (-0.6, 0.96, 35.0),
    (-0.52, 1.07, 59.0),
    (-0.45, 0.79, 129.0),
    (-0.36, 0.78, 153.0),
    (-0.26, 0.76, 149.0),
    (-0.18, 0.74, 123.0),
    (-0.09, 0.93, 52.0),
    (0.0, 0.80, 31.0),
    (0.1, 0.70, 12.0),
    (0.25, 0.61, 0.0),
    (0.45, 0.50, 0.0),
    (0.65, 0.39, 0.0),
    (0.8, 0.33, 2.0),
    (0.9, 0.43, 3.0),
    (0.96, 0.63, 10.0),
    (1.0, 0.70, 11.0),
)
_DARK_EDGE: tuple[_Row, ...] = (
    (-1.0, 0.23, 0.0),
    (-0.94, 0.32, 0.0),
    (-0.88, 0.43, 0.0),
    (-0.8, 0.53, 0.0),
    (-0.7, 0.61, 0.0),
    (-0.6, 0.65, 11.0),
    (-0.52, 0.67, 48.0),
    (-0.45, 0.67, 115.0),
    (-0.36, 0.78, 153.0),
    (-0.26, 0.76, 155.0),
    (-0.18, 0.67, 95.0),
    (-0.09, 0.65, 31.0),
    (0.0, 0.63, 4.0),
    (0.1, 0.59, 1.0),
    (0.25, 0.53, 0.0),
    (0.45, 0.42, 0.0),
    (0.65, 0.28, 0.0),
    (0.8, 0.165, 0.0),
    (0.9, 0.125, 0.0),
    (1.0, 0.08, 0.0),
)
_LEGACY_METAL: tuple[_Row, ...] = (
    (-1.0, 0.46, 0.0),
    (-0.8, 0.52, 0.0),
    (-0.7, 0.54, 5.0),
    (-0.6, 0.61, 22.0),
    (-0.52, 0.72, 48.0),
    (-0.45, 0.83, 75.0),
    (-0.36, 0.65, 138.0),
    (-0.26, 0.65, 130.0),
    (-0.18, 0.80, 75.0),
    (-0.09, 0.65, 43.0),
    (0.0, 0.52, 22.0),
    (0.1, 0.46, 4.0),
    (0.25, 0.39, 0.0),
    (0.45, 0.33, 0.0),
    (0.65, 0.24, 0.0),
    (0.8, 0.165, 0.0),
    (1.0, 0.17, 0.0),
)

_DEFAULT = Material(_WARM_MATTE, 0.25)
_MATERIALS = {
    "matte": Material(_MATTE, 0.25),
    "legacyMatte": Material(_MATTE, 0.25),
    "legacyPlastic": Material(_PLASTIC, 0.25),
    "metal": Material(_METAL, 0.25),
    "dkEdge": Material(_DARK_EDGE, 0.226),
    "legacyMetal": Material(_LEGACY_METAL, 0.164),
}


def lit_material(scene3d: dict[str, Any] | None) -> Material | None:
    """What an extruded shape is made of, where its light was measured; else None."""
    if not scene3d or float(scene3d.get("extrusion_h", 0.0) or 0.0) <= 0.1:
        return None
    turn = scene3d.get("light_rot") or ()
    if (
        scene3d.get("rig") != "twoPt"
        or scene3d.get("light_dir") != "t"
        or not str(scene3d.get("camera", "") or "").startswith("orthographic")
        or len(turn) != 3
        or any(abs(float(a) - b) >= 1.0 for a, b in zip(turn, (0.0, 0.0, 90.0), strict=True))
    ):
        return None
    return _MATERIALS.get(str(scene3d.get("material") or ""), _DEFAULT)


def shows_its_back(scene3d: dict[str, Any] | None) -> bool:
    """True where the camera stands behind a solid of a :func:`lit_material`."""
    if scene3d is None or lit_material(scene3d) is None:
        return False
    lat, lon = (math.radians(float(scene3d.get(k, 0.0) or 0.0)) for k in ("lat", "lon"))
    return math.cos(lat) * math.cos(lon) < -1e-6


__all__ = ["Material", "lit_material", "shows_its_back"]
