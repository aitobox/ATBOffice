# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Turning floating objects into a group and back (#871)."""

from __future__ import annotations

import copy
import math
from typing import Any

from atboffice.drawing.dml import DmlFill
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.models.drawing import (
    ChartItem,
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    ShapeChild,
    ShapeItem,
    WrapDist,
)

_PICTURE_FIELDS = (
    "id",
    "name",
    "width",
    "height",
    "rotation",
    "float_pr",
    "r_pr",
    "raw_data",
    "raw_xml",
    "image_part",
    "alt_text",
    "crop",
    "natural_width",
    "natural_height",
    "brightness",
    "contrast",
    "grayscale",
    "washout",
    "flip_h",
    "flip_v",
)


def _fields(item: PictureItem) -> dict[str, Any]:
    return {name: getattr(item, name) for name in _PICTURE_FIELDS}


def as_member(item: Any) -> ShapeItem:
    """``item`` as a group holds it: a picture becomes a shape that shows the picture."""
    if isinstance(item, ShapeItem):
        return item
    shape = ShapeItem(**_fields(item), fill=DmlFill(kind="none"))
    shape.line = getattr(item, "line", None) or DmlLine()
    shape.hidden = item.hidden
    return shape


def as_object(member: ShapeItem | ChartItem) -> PictureItem:
    """The reverse of :func:`as_member`, for a member that leaves its group."""
    if isinstance(member, ChartItem) or not member.image_part or member.children:
        return member
    picture = PictureItem(**_fields(member))
    if member.line is not None and member.line.visible:
        picture.line = member.line  # type: ignore[attr-defined]
    picture.hidden = member.hidden
    return picture


def shifted(fp: FloatProperties, x: float, y: float, dx: float, dy: float) -> FloatProperties:
    """A copy of ``fp`` moved by ``dx``, ``dy`` points from ``x``, ``y`` on the page.

    A position that is an alignment or a share of the page becomes an offset from the
    page's corner, as when an aligned object is dragged.
    """
    out = copy.deepcopy(fp)
    out.use_simple_pos = False
    for axis, at, delta, fixed in (
        (out.pos_h, x, dx, "character"),
        (out.pos_v, y, dy, "line"),
    ):
        if fp.use_simple_pos or axis.align or axis.percent is not None or axis.rel == fixed:
            axis.rel, axis.align, axis.percent = "page", None, None
            axis.offset = round(at + delta, 2)
        else:
            axis.offset = round(axis.offset + delta, 2)
    out.size_rel_h = out.size_rel_v = None
    out.wrap_polygon = None
    out.wrap_polygon_edited = False
    out.effect_extent = WrapDist(0.0, 0.0, 0.0, 0.0)
    return out


def leave_simple_pos(fp: Any) -> None:
    """Give an object placed by wp:simplePos the same place as offsets that can be changed."""
    if fp.use_simple_pos:
        fp.use_simple_pos = False
        fp.pos_h = PositionH(rel="page", offset=round(fp.simple_pos[0], 2))
        fp.pos_v = PositionV(rel="page", offset=round(fp.simple_pos[1], 2))


def move_object(item: Any, x: float, y: float, dx: float, dy: float) -> None:
    """Move a floating object by ``dx``, ``dy`` points, keeping its anchor relation.

    ``x``, ``y`` is where it is on the page now. Aligned (left/center/…), percentage and
    character-relative positions become offsets from the page's corner, as Word does
    once an aligned picture is dragged.
    """
    fp = item.float_pr
    if fp is None:
        return
    leave_simple_pos(fp)
    for axis, at, delta, fixed in ((fp.pos_h, x, dx, "character"), (fp.pos_v, y, dy, "line")):
        if axis.align or axis.percent is not None or axis.rel == fixed:
            axis.rel, axis.align, axis.percent = "page", None, None
            axis.offset = round(at + delta, 2)
        else:
            axis.offset = round(axis.offset + delta, 2)


def member_place(group: ShapeItem, child: ShapeChild) -> tuple[float, float]:
    """Top left corner of ``child`` in the group's box, once flipped and turned with it."""
    x, y = child.x, child.y
    w, h = child.item.width, child.item.height
    if group.flip_h:
        x = group.width - x - w
    if group.flip_v:
        y = group.height - y - h
    if group.rotation:
        angle = math.radians(group.rotation)
        cx, cy = x + w / 2 - group.width / 2, y + h / 2 - group.height / 2
        x = group.width / 2 + cx * math.cos(angle) - cy * math.sin(angle) - w / 2
        y = group.height / 2 + cx * math.sin(angle) + cy * math.cos(angle) - h / 2
    return x, y
