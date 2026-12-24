# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""One polygon around the opaque cells of a grid, with its bays and holes (#937)."""

from __future__ import annotations

import math

Cell = tuple[int, int]

_MIN_AREA = 4.0  # cells; smaller parts and holes are not worth points
_SLACK = 1.0  # cells the simplified outline may stray from the traced one


def _loops(cells: set[Cell]) -> list[list[Cell]]:
    """Closed boundaries of ``cells``: clockwise around parts, the other way around holes."""
    ends: dict[Cell, list[Cell]] = {}
    for x, y in cells:
        if (x, y - 1) not in cells:
            ends.setdefault((x, y), []).append((x + 1, y))
        if (x + 1, y) not in cells:
            ends.setdefault((x + 1, y), []).append((x + 1, y + 1))
        if (x, y + 1) not in cells:
            ends.setdefault((x + 1, y + 1), []).append((x, y + 1))
        if (x - 1, y) not in cells:
            ends.setdefault((x, y + 1), []).append((x, y))
    loops = []
    for start in sorted(ends):
        while ends[start]:
            loop, at = [start], ends[start].pop()
            while at != start:
                loop.append(at)
                at = ends[at].pop()
            loops.append(loop)
    return loops


def _area(loop: list[Cell]) -> float:
    pairs = zip(loop, [*loop[1:], loop[0]], strict=True)
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in pairs) / 2.0


def _straighten(path: list[Cell]) -> list[Cell]:
    """Leave out the points of ``path`` closer than ``_SLACK`` to the line without them."""
    keep = {0, len(path) - 1}
    todo = [(0, len(path) - 1)]
    while todo:
        a, b = todo.pop()
        (x1, y1), (x2, y2) = path[a], path[b]
        length = math.hypot(x2 - x1, y2 - y1)
        far, far_at = 0.0, None
        for i in range(a + 1, b):
            x, y = path[i]
            if length:
                d = abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / length
            else:
                d = math.hypot(x - x1, y - y1)
            if d > far:
                far, far_at = d, i
        if far_at is not None and far > _SLACK:
            keep.add(far_at)
            todo += [(a, far_at), (far_at, b)]
    return [path[i] for i in sorted(keep)]


def _simplify(loop: list[Cell]) -> list[Cell]:
    far = max(range(len(loop)), key=lambda i: math.dist(loop[0], loop[i]))
    return _straighten(loop[: far + 1])[:-1] + _straighten([*loop[far:], loop[0]])[:-1]


def trace(cells: set[Cell]) -> list[Cell]:
    """The outline of ``cells`` as grid corners, without repeating the first one.

    Holes and separate parts hang on the outline by a line drawn there and back, which
    encloses nothing.
    """
    loops = [loop for loop in _loops(cells) if abs(_area(loop)) >= _MIN_AREA]
    if not loops:
        loops = sorted(_loops(cells), key=lambda loop: -abs(_area(loop)))[:1]
    loops.sort(key=lambda loop: -_area(loop))
    outline: list[Cell] = []
    for loop in loops:
        points = _simplify(loop)
        if len(points) < 3:
            continue
        if not outline:
            outline = points
            continue
        i, j = min(
            ((i, j) for i in range(len(outline)) for j in range(len(points))),
            key=lambda ij: math.dist(outline[ij[0]], points[ij[1]]),
        )
        around = points[j:] + points[: j + 1]
        outline = [*outline[: i + 1], *around, *outline[i:]]
    return outline
