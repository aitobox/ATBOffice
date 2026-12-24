# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The points of an object's text wrapping outline, and edits to them (#937).

Points are (x, y) fractions of the object's extent, as in ``wp:wrapPolygon``. They may lie
outside the object. The stored outline is closed: it ends in its first point.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from atboffice.modules.writer.models.drawing import WrapMode

Point = tuple[float, float]
MIN_POINTS = 3


def open_points(outline: Sequence[Point]) -> list[Point]:
    """The points of ``outline`` without the last one repeating the first."""
    points = [(float(x), float(y)) for x, y in outline]
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    return points


def nearest_edge(points: list[Point], at: Point) -> tuple[int, float]:
    """Index of the edge (from that point to the next) closest to ``at``, and how far it is."""
    best = (0, math.inf)
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % len(points)]
        dx, dy = x2 - x1, y2 - y1
        length = dx * dx + dy * dy
        t = 0.0
        if length > 0:
            t = max(0.0, min(1.0, ((at[0] - x1) * dx + (at[1] - y1) * dy) / length))
        distance = math.hypot(at[0] - x1 - t * dx, at[1] - y1 - t * dy)
        if distance < best[1]:
            best = (i, distance)
    return best


def set_wrap_points(item: Any, points: Sequence[Point]) -> bool:
    """Wrap text around ``points``; False if they are too few or change nothing.

    Text follows an outline only in tight and through wrapping, so any other mode becomes
    tight, as in Word.
    """
    fp = item.float_pr
    outline = [(round(x, 5), round(y, 5)) for x, y in open_points(points)]
    if fp is None or len(outline) < MIN_POINTS:
        return False
    outline.append(outline[0])
    follows = fp.wrap in (WrapMode.TIGHT, WrapMode.THROUGH)
    if follows and fp.wrap_polygon == outline:
        return False
    if not follows:
        fp.wrap, fp.behind = WrapMode.TIGHT, False
    fp.wrap_polygon = outline
    fp.wrap_polygon_edited = True
    raw = getattr(item, "raw_xml", None)
    if raw and "wrapPolygon" not in raw and "anchor" not in raw:
        item.raw_xml = None  # VML has no such outline: the object is written anew
    return True
