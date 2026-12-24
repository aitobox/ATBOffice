# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.object.align`` and ``quire.object.distribute``: Arrange > Align (#894).

Objects are named by number, as in :mod:`atboffice.modules.writer.commands.objects`. The
functions on boxes are what the canvas uses for the objects selected on it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import fresh, quire
from atboffice.modules.writer.commands.objects import _boxes, _invalid, _pick
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.groups import move_object

Alignment = Literal["left", "center", "right", "top", "middle", "bottom"]
Axis = Literal["horizontal", "vertical"]

#: Fewest objects that can be spaced evenly: the outer two stay where they are.
MIN_DISTRIBUTE = 3


def align_boxes(boxes: list[Any], alignment: str) -> bool:
    """Align one object on the page margin, or several to the edges of their bounds."""
    if not boxes:
        return False
    if len(boxes) == 1:
        return _align_to_margin(boxes[0].item, alignment)
    left, top = min(b.x for b in boxes), min(b.y for b in boxes)
    right, bottom = max(b.x + b.w for b in boxes), max(b.y + b.h for b in boxes)
    target = {
        "left": lambda b: (left, b.y),
        "center": lambda b: ((left + right - b.w) / 2, b.y),
        "right": lambda b: (right - b.w, b.y),
        "top": lambda b: (b.x, top),
        "middle": lambda b: (b.x, (top + bottom - b.h) / 2),
        "bottom": lambda b: (b.x, bottom - b.h),
    }.get(alignment)
    if target is None:
        return False
    moved = False
    for box in boxes:
        x, y = target(box)
        moved |= _move_to(box, x, y)
    return moved


def _align_to_margin(item: Any, alignment: str) -> bool:
    fp = item.float_pr
    if alignment in ("left", "center", "right"):
        axis, align = fp.pos_h, alignment
    elif alignment in ("top", "middle", "bottom"):
        axis, align = fp.pos_v, "center" if alignment == "middle" else alignment
    else:
        return False
    fp.use_simple_pos = False
    axis.rel, axis.align, axis.percent = "margin", align, None
    return True


def _move_to(box: Any, x: float, y: float) -> bool:
    dx, dy = x - box.x, y - box.y
    if abs(dx) < 0.01 and abs(dy) < 0.01:
        return False  # an object already in place keeps its anchor as it is
    move_object(box.item, box.x, box.y, dx, dy)
    return True


def distribute_boxes(boxes: list[Any], axis: str) -> bool:
    """Space three or more objects evenly between the outer two."""
    if len(boxes) < MIN_DISTRIBUTE:
        return False
    across = axis == "horizontal"
    ordered = sorted(boxes, key=lambda b: b.x if across else b.y)
    sizes = [b.w if across else b.h for b in ordered]
    start = ordered[0].x if across else ordered[0].y
    end = (ordered[-1].x if across else ordered[-1].y) + sizes[-1]
    gap = (end - start - sum(sizes)) / (len(ordered) - 1)
    at, moved = start, False
    for box, size in zip(ordered, sizes, strict=True):
        moved |= _move_to(box, at, box.y) if across else _move_to(box, box.x, at)
        at += size + gap
    return moved


def _floating(q: QuireSession, indexes: list[int]) -> list[Any]:
    """The boxes of the floating objects among ``indexes``; they must share a page."""
    picked = [item for _p, item in _pick(fresh(q.document), indexes)]
    placed = _boxes(q)
    found = [
        placed[id(i)] for i in picked if i.float_pr is not None and not i.hidden and id(i) in placed
    ]
    if not found:
        raise _invalid("none of the objects floats; one in line with text cannot be aligned")
    if len({page for page, _box in found}) > 1:
        raise _invalid("the objects are on different pages")
    return [box for _page, box in found]


@dataclass
class AlignObjectsParams:
    """Align floating objects of one page.

    Several objects line up with the outermost of them; a single object goes to that
    side (or the middle) of the area inside the page margins.
    """

    objects: list[int]
    alignment: Alignment


def align_objects(session: DocumentSession, params: AlignObjectsParams) -> dict[str, Any]:
    q = quire(session)
    boxes = _floating(q, params.objects)
    q.edit(lambda: align_boxes(boxes, params.alignment), "对齐对象")
    return {"aligned": len(boxes), "alignment": params.alignment}


@dataclass
class DistributeObjectsParams:
    """Make the gaps between three or more floating objects of one page equal."""

    objects: list[int]
    axis: Axis


def distribute_objects(session: DocumentSession, params: DistributeObjectsParams) -> dict[str, Any]:
    q = quire(session)
    boxes = _floating(q, params.objects)
    if len(boxes) < MIN_DISTRIBUTE:
        raise _invalid(f"distributing needs {MIN_DISTRIBUTE} or more floating objects")
    q.edit(lambda: distribute_boxes(boxes, params.axis), "分布对象")
    return {"distributed": len(boxes), "axis": params.axis}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="quire.object.align",
            label="对齐对象",
            run=align_objects,
            params_model=AlignObjectsParams,
            kind=WRITER,
            summary="Align floating objects with each other, or one with the page margins.",
            scope="blocks",
        ),
        CommandSpec(
            name="quire.object.distribute",
            label="分布对象",
            run=distribute_objects,
            params_model=DistributeObjectsParams,
            kind=WRITER,
            summary="Space three or more floating objects evenly.",
            scope="blocks",
        ),
    ]
