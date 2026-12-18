# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Stacking order, grouping and ungrouping of a slide's shapes, on the model alone (#709).

The slide canvas and the ``lectern.shape.*`` commands both use these, so a
person's Arrange > Group and an agent's ``lectern.shape.group`` give the same
slide. Nothing here imports Qt.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from atboffice.modules.presentation.models.shape import Shape, iter_shapes
from atboffice.modules.presentation.models.slide import Slide

Z_ORDERS = ("front", "back", "forward", "backward")


def _index(shapes: list[Shape], shape: Shape) -> int:
    return next((i for i, s in enumerate(shapes) if s is shape), -1)


def reorder(slide: Slide, shapes: Sequence[Shape], where: str) -> bool:
    """Move top-level ``shapes`` to the ``front`` or ``back``, or one step ``forward``/``backward``.

    Returns whether the order changed.
    """
    order = slide.shapes
    before = [id(s) for s in order]
    members = [s for s in shapes if _index(order, s) >= 0]
    if where == "front":
        for sh in members:
            order.pop(_index(order, sh))
            order.append(sh)
    elif where == "back":
        for sh in reversed(members):
            order.pop(_index(order, sh))
            order.insert(0, sh)
    elif where == "forward":
        for sh in reversed(members):
            idx = _index(order, sh)
            if idx < len(order) - 1:
                order[idx], order[idx + 1] = order[idx + 1], order[idx]
    elif where == "backward":
        for sh in members:
            idx = _index(order, sh)
            if idx > 0:
                order[idx], order[idx - 1] = order[idx - 1], order[idx]
    else:
        raise ValueError(f"unknown stacking order {where!r}")
    return before != [id(s) for s in order]


def groupable(slide: Slide, shapes: Sequence[Shape]) -> list[Shape]:
    """The top-level, non-placeholder members of ``shapes``, in stacking order."""
    on_slide = {id(sh): i for i, sh in enumerate(slide.shapes)}
    return sorted(
        (sh for sh in shapes if id(sh) in on_slide and sh.placeholder is None),
        key=lambda sh: on_slide[id(sh)],
    )


def group_shapes(slide: Slide, shapes: Sequence[Shape], group_id: str) -> Shape | None:
    """Group ``shapes`` in place; None when fewer than two can be grouped.

    The group takes the stacking position of its topmost member, its members
    keep their order, and its box is the union of the members' unrotated boxes.
    """
    members = groupable(slide, shapes)
    if len(members) < 2:
        return None
    left = min(sh.x for sh in members)
    top = min(sh.y for sh in members)
    right = max(sh.x + sh.w for sh in members)
    bottom = max(sh.y + sh.h for sh in members)
    on_slide = {id(sh): i for i, sh in enumerate(slide.shapes)}
    group = Shape(
        id=group_id,
        type="group",
        name=f"Group {len(slide.shapes) + 1}",
        x=round(left, 2),
        y=round(top, 2),
        w=round(right - left, 2),
        h=round(bottom - top, 2),
        kids=list(members),
    )
    top_index = on_slide[id(members[-1])]
    member_ids = {id(sh) for sh in members}
    insert_at = top_index - (len(members) - 1)
    slide.shapes[:] = [sh for sh in slide.shapes if id(sh) not in member_ids]
    slide.shapes.insert(insert_at, group)
    return group


def ungroup_shape(slide: Slide, group: Shape) -> list[Shape]:
    """Take ``group`` apart, baking its rotation and flips into its members.

    The members go on top of the slide's stacking order. Returns them, or an
    empty list when ``group`` is not a group with members.
    """
    if group.type != "group" or not group.kids:
        return []
    gx = group.x + group.w / 2.0
    gy = group.y + group.h / 2.0
    rad = math.radians(group.rot)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    slide.remove_shape(group.id)
    kids = list(group.kids)
    for kid in kids:
        kid.sa = None
        kx = kid.x + kid.w / 2.0 - gx
        ky = kid.y + kid.h / 2.0 - gy
        if group.flip_h:
            kx = -kx
            kid.flip_h = not kid.flip_h
        if group.flip_v:
            ky = -ky
            kid.flip_v = not kid.flip_v
        rx = kx * cos_a - ky * sin_a
        ry = kx * sin_a + ky * cos_a
        dx = gx + rx - kid.w / 2.0 - kid.x
        dy = gy + ry - kid.h / 2.0 - kid.y
        kid.translate(dx, dy)
        kid.rot = (kid.rot + group.rot) % 360.0
        slide.add_shape(kid)
    return kids


def next_group_id(slide: Slide) -> str:
    """``grp_<n>`` with the smallest ``n`` no shape on ``slide`` uses."""
    used = {s.id for s in iter_shapes(slide.shapes)}
    n = 1
    while f"grp_{n}" in used:
        n += 1
    return f"grp_{n}"
