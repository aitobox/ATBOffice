# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The order drawing objects lie on top of each other, for all three editors.

Each editor keeps the order in its own way; they all ask :func:`restack` for the new one,
so Bring Forward and the Selection pane move the same objects the same way everywhere.
"""

from __future__ import annotations

from collections.abc import Callable, Container, Sequence

#: To the top, to the bottom, or past the next object up or down.
STACK_MOVES = ("front", "back", "forward", "backward")


def restack[T](
    order: Sequence[T],
    chosen: Container[int],
    where: str,
    together: Callable[[T, T], bool] = lambda _a, _b: True,
) -> list[T]:
    """``order`` (bottom first) after its ``chosen`` objects moved ``where``.

    ``chosen`` holds ``id()``s. Chosen objects keep their order among themselves and never
    pass each other. A step passes the next object that is ``together`` with the moving
    one, such as on the same page.
    """
    if where not in STACK_MOVES:
        raise ValueError(f"unknown stacking order {where!r}")
    moved = [o for o in order if id(o) in chosen]
    rest = [o for o in order if id(o) not in chosen]
    if where == "front":
        return rest + moved
    if where == "back":
        return moved + rest
    out = list(order) if where == "forward" else list(order)[::-1]
    for obj in moved[::-1] if where == "forward" else moved:
        at = next(n for n, other in enumerate(out) if other is obj)
        passed = next((n for n in range(at + 1, len(out)) if together(obj, out[n])), None)
        if passed is not None and id(out[passed]) not in chosen:
            out.insert(passed, out.pop(at))
    return out if where == "forward" else out[::-1]


__all__ = ["STACK_MOVES", "restack"]
