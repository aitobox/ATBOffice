# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Arrange: align, distribute, turn, flip and reorder drawing objects (#894).

Objects are named by number, as in :mod:`atboffice.modules.writer.commands.objects`. The
functions on boxes are what the canvas uses for the objects selected on it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.drawing.stacking import restack
from atboffice.modules.writer.commands._common import fresh, quire
from atboffice.modules.writer.commands.objects import (
    _boxes,
    _invalid,
    _pick,
    anchored_objects,
    object_kind,
)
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
    """The boxes of the floating objects among ``indexes``."""
    picked = [item for _p, item in _pick(fresh(q.document), indexes)]
    placed = _boxes(q)
    found = [
        placed[id(i)][1]
        for i in picked
        if i.float_pr is not None and not i.hidden and id(i) in placed
    ]
    if not found:
        raise _invalid(safe_tr("嵌入型对象无法对齐，请先更改文字环绕方式"))
    return found


@dataclass
class AlignObjectsParams:
    """Align floating objects.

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
    """Make the gaps between three or more floating objects equal."""

    objects: list[int]
    axis: Axis


def distribute_objects(session: DocumentSession, params: DistributeObjectsParams) -> dict[str, Any]:
    q = quire(session)
    boxes = _floating(q, params.objects)
    if len(boxes) < MIN_DISTRIBUTE:
        raise _invalid(safe_tr("请选择至少三个浮动对象"))
    q.edit(lambda: distribute_boxes(boxes, params.axis), "分布对象")
    return {"distributed": len(boxes), "axis": params.axis}


@dataclass
class SetWrapPointsParams:
    """Set the outline text wraps around, as Edit Wrap Points does.

    ``points`` are [x, y] pairs from [0, 0], the object's top left corner, to [1, 1], its
    bottom right one, in order around it. They may lie outside. An object text does not
    wrap closely around gets tight wrapping.
    """

    object: int
    points: list[list[float]]


def set_object_wrap_points(session: DocumentSession, params: SetWrapPointsParams) -> dict[str, Any]:
    from atboffice.modules.writer.models.wrap_points import MIN_POINTS, open_points, set_wrap_points

    q = quire(session)
    _para, item = _pick(fresh(q.document), [params.object])[0]
    if item.float_pr is None:
        raise _invalid(safe_tr("嵌入型对象没有环绕顶点，请先更改文字环绕方式"))
    if any(len(p) != 2 or not all(math.isfinite(v) for v in p) for p in params.points):
        raise _invalid("each point is a pair [x, y] of numbers")
    points = open_points([(p[0], p[1]) for p in params.points])
    if len(points) < MIN_POINTS:
        raise _invalid(f"an outline has at least {MIN_POINTS} points")
    q.edit(lambda: set_wrap_points(item, points), "编辑环绕顶点")
    return {"points": len(points), "wrap": str(item.float_pr.wrap.value)}


@dataclass
class TurnObjectsParams:
    """Turn objects ``by`` degrees clockwise, or ``flip`` them as in a mirror."""

    objects: list[int]
    by: float = 0.0
    flip: Axis | None = None


def turn_objects(session: DocumentSession, params: TurnObjectsParams) -> dict[str, Any]:
    from atboffice.modules.writer.io.drawing_patch import FLIP, mark_raw_edit
    from atboffice.modules.writer.models.drawing import PictureItem, WrapDist

    q = quire(session)
    items = [item for _p, item in _pick(fresh(q.document), params.objects)]
    if not params.by % 360.0 and params.flip is None:
        raise _invalid("say how far to turn the objects, or which way to flip them")
    if any(object_kind(i) in ("chart", "embedded") for i in items):
        raise _invalid("a chart or an embedded object cannot be turned")
    if params.flip is not None and not all(isinstance(i, PictureItem) for i in items):
        raise _invalid("a text box cannot be flipped")

    def mutate() -> None:
        for item in items:
            if params.flip is not None:
                name = "flip_h" if params.flip == "horizontal" else "flip_v"
                setattr(item, name, not getattr(item, name))
                item.rotation = -item.rotation % 360.0  # a mirror turns the other way
                mark_raw_edit(item, FLIP)
                if item.raw_xml and "xfrm" not in item.raw_xml:
                    item.raw_xml = None  # VML has no place for the flip
            item.rotation = round((item.rotation + params.by) % 360.0, 1)
            if item.float_pr is not None:  # the stored extent was for the old angle
                item.float_pr.effect_extent = WrapDist(0.0, 0.0, 0.0, 0.0)

    q.edit(mutate, "旋转对象" if params.flip is None else "翻转")
    return {"rotation": [i.rotation for i in items]}


@dataclass
class ReorderObjectsParams:
    """Stack floating objects in front of or behind others.

    ``front`` and ``back`` pass every other object, ``forward`` and ``backward`` only
    the next one on the same page.
    """

    objects: list[int]
    where: Literal["front", "back", "forward", "backward"]


def reorder_objects(session: DocumentSession, params: ReorderObjectsParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    chosen = [i for _p, i in _pick(doc, params.objects) if i.float_pr is not None]
    if not chosen:
        raise _invalid(safe_tr("嵌入型对象无法更改叠放次序，请先更改文字环绕方式"))
    ids = {id(i) for i in chosen}
    pages = {key: page for key, (page, _box) in _boxes(q).items()}
    order = [i for _p, i in anchored_objects(doc) if i.float_pr is not None]
    order.sort(key=lambda i: (not i.float_pr.behind, i.float_pr.z_index))

    def together(item: Any, other: Any) -> bool:
        same_page = pages.get(id(other)) == pages.get(id(item))
        return same_page and other.float_pr.behind == item.float_pr.behind

    def mutate() -> bool:
        new = restack(order, ids, params.where, together)
        in_front = [i for i in chosen if i.float_pr.behind] if params.where == "front" else []
        for item in in_front:
            item.float_pr.behind = False
        if not in_front and all(a is b for a, b in zip(order, new, strict=True)):
            return False
        last = -1
        for item, z in zip(new, sorted(i.float_pr.z_index for i in order), strict=True):
            last = max(last + 1, z)
            item.float_pr.z_index = last
        return True

    changed = q.edit(mutate, "叠放次序")
    return {"changed": bool(changed)}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="quire.object.turn",
            label="旋转对象",
            run=turn_objects,
            params_model=TurnObjectsParams,
            kind=WRITER,
            summary="Turn objects by an angle, or flip them.",
            scope="blocks",
        ),
        CommandSpec(
            name="quire.object.reorder",
            label="叠放次序",
            run=reorder_objects,
            params_model=ReorderObjectsParams,
            kind=WRITER,
            summary="Bring floating objects forward or send them back.",
            scope="blocks",
        ),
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
            name="quire.object.set_wrap_points",
            label="编辑环绕顶点",
            run=set_object_wrap_points,
            params_model=SetWrapPointsParams,
            kind=WRITER,
            summary="Set the outline that text wraps around an object.",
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
