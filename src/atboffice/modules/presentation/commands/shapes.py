# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.shape.*``: insert, place, stack, group and style shapes on a slide (#709)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_FAILED, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import (
    container_of,
    invalid,
    lectern,
    make_fill,
    make_line,
    new_shape_id,
    shape_of,
    shape_summary,
    slide_of,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_SHAPES
from atboffice.modules.presentation.models.shape import Shape, iter_shapes
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.tools import arrange

#: Shape types ``lectern.shape.insert`` makes.
INSERTABLE = ("shape", "text", "line")


@dataclass
class InsertShapeParams:
    """A new shape on slide ``slide``.

    ``type`` is ``shape`` (an AutoShape drawn with preset ``geom``, such as
    ``rect``, ``ellipse`` or ``roundRect``), ``text`` (a text box) or ``line``.
    Position and size are in points from the slide's top-left corner.
    """

    slide: int
    type: str = "shape"
    geom: str = "rect"
    x: float = 100.0
    y: float = 100.0
    w: float = 200.0
    h: float = 100.0
    text: str = ""
    name: str = ""
    fill: dict[str, Any] | None = None
    line: dict[str, Any] | None = None


def insert_shape(session: DocumentSession, params: InsertShapeParams) -> dict[str, Any]:
    s = lectern(session)
    if params.type not in INSERTABLE:
        raise invalid(f"cannot insert a {params.type!r}", type=params.type, types=list(INSERTABLE))
    if params.w < 0 or params.h < 0:
        raise invalid("width and height cannot be negative", w=params.w, h=params.h)
    slide = slide_of(s.presentation, params.slide)
    fill, line = make_fill(params.fill), make_line(params.line)
    prefix = {"text": "tb", "line": "ln"}.get(params.type, "sh")
    with s.edit(kind="canvas"):
        shape = Shape(
            id=new_shape_id(slide, prefix),
            type=params.type,
            geom="line" if params.type == "line" else params.geom,
            x=params.x,
            y=params.y,
            w=params.w,
            h=params.h,
        )
        shape.name = params.name or f"{params.type.title()} {len(slide.shapes) + 1}"
        if params.type == "text":
            shape.fill = make_fill({"type": "none"}) or shape.fill
            shape.line = make_line({"type": "none"}) or shape.line
        if fill is not None:
            shape.fill = fill
        if line is not None:
            shape.line = line
        if params.type != "line" and (params.text or params.type == "text"):
            shape.text = TextBody.from_plain_text(params.text)
        slide.shapes.append(shape)
    s.selection.slide_index = params.slide
    s.selection.shape_ids = [shape.id]
    return shape_summary(shape)


@dataclass
class ShapeRef:
    """Shape ``shape_id`` on slide ``slide``."""

    slide: int
    shape_id: str


@dataclass
class MoveShapeParams:
    """Move a shape to (``x``, ``y``), or by (``dx``, ``dy``) when those are given."""

    slide: int
    shape_id: str
    x: float | None = None
    y: float | None = None
    dx: float = 0.0
    dy: float = 0.0


def move_shape(session: DocumentSession, params: MoveShapeParams) -> dict[str, Any]:
    s = lectern(session)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    dx = params.dx + (0.0 if params.x is None else params.x - shape.x)
    dy = params.dy + (0.0 if params.y is None else params.y - shape.y)
    with s.edit(kind="nudge" if params.x is None and params.y is None else "canvas"):
        shape.translate(dx, dy)
    return shape_summary(shape)


@dataclass
class ResizeShapeParams:
    """Give a shape width ``w`` and height ``h`` (either may be left as is)."""

    slide: int
    shape_id: str
    w: float | None = None
    h: float | None = None


def resize_shape(session: DocumentSession, params: ResizeShapeParams) -> dict[str, Any]:
    s = lectern(session)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    w = shape.w if params.w is None else params.w
    h = shape.h if params.h is None else params.h
    if w < 0 or h < 0:
        raise invalid("width and height cannot be negative", w=w, h=h)
    with s.edit(kind="canvas"):
        if shape.kids and shape.w and shape.h:
            # A group scales its members with it, as a drag of its handle does.
            sx, sy = w / shape.w, h / shape.h
            x0, y0 = shape.x, shape.y
            for kid in shape.kids:
                kid.x = x0 + (kid.x - x0) * sx
                kid.y = y0 + (kid.y - y0) * sy
                kid.w *= sx
                kid.h *= sy
        shape.w, shape.h = w, h
    return shape_summary(shape)


@dataclass
class RotateShapeParams:
    """Rotate a shape to ``angle`` degrees clockwise (``by`` adds to its angle instead)."""

    slide: int
    shape_id: str
    angle: float | None = None
    by: float = 0.0


def rotate_shape(session: DocumentSession, params: RotateShapeParams) -> dict[str, Any]:
    s = lectern(session)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    base = shape.rot if params.angle is None else params.angle
    with s.edit(kind="canvas"):
        shape.rot = (base + params.by) % 360.0
    return {"shape_id": shape.id, "rot": shape.rot}


@dataclass
class ShapesParams:
    """Shapes ``shape_ids`` on slide ``slide``."""

    slide: int
    shape_ids: list[str] = field(default_factory=list)


@dataclass
class TurnShapesParams:
    """Turn shapes ``by`` degrees clockwise, or ``flip`` them as in a mirror."""

    slide: int
    shape_ids: list[str] = field(default_factory=list)
    by: float = 0.0
    flip: Literal["horizontal", "vertical"] | None = None


def turn_shapes(session: DocumentSession, params: TurnShapesParams) -> dict[str, Any]:
    s = lectern(session)
    _slide, shapes = _shapes(s, ShapesParams(params.slide, params.shape_ids))
    if not params.by % 360.0 and params.flip is None:
        raise invalid("say how far to turn the shapes, or which way to flip them")
    if any(sh.type in ("table", "chart") for sh in shapes):
        raise invalid("a table or a chart cannot be turned")
    with s.edit(kind="canvas"):
        for shape in shapes:
            if params.flip == "horizontal":
                shape.flip_h = not shape.flip_h
            elif params.flip == "vertical":
                shape.flip_v = not shape.flip_v
            if params.flip is not None:
                shape.rot = -shape.rot % 360.0  # a mirror turns the other way
            shape.rot = (shape.rot + params.by) % 360.0
    return {"rot": [sh.rot for sh in shapes]}


def _shapes(s: Any, params: ShapesParams) -> tuple[Any, list[Shape]]:
    slide = slide_of(s.presentation, params.slide)
    if not params.shape_ids:
        raise invalid("name at least one shape")
    return slide, [shape_of(slide, sid) for sid in dict.fromkeys(params.shape_ids)]


def delete_shapes(session: DocumentSession, params: ShapesParams) -> dict[str, Any]:
    s = lectern(session)
    slide, shapes = _shapes(s, params)
    gone = {sh.id for sh in iter_shapes(shapes)}  # group members go too
    with s.edit(kind="canvas"):
        for sh in shapes:
            holder = container_of(slide, sh)
            holder[:] = [x for x in holder if x is not sh]
        # Animations of a deleted shape (or of a deleted group's members) go with it.
        slide.animations = [a for a in slide.animations if a.sid not in gone]
    s.selection.shape_ids = [i for i in s.selection.shape_ids if i not in gone]
    return {"deleted": sorted(sh.id for sh in shapes)}


@dataclass
class ZOrderParams:
    """Move shapes to the ``front``/``back``, or one step ``forward``/``backward``."""

    slide: int
    shape_ids: list[str]
    where: str = "front"


def set_z_order(session: DocumentSession, params: ZOrderParams) -> dict[str, Any]:
    s = lectern(session)
    if params.where not in arrange.Z_ORDERS:
        raise invalid(f"unknown order {params.where!r}", where=params.where)
    slide, shapes = _shapes(s, ShapesParams(params.slide, params.shape_ids))
    with s.edit(kind="canvas"):
        arrange.reorder(slide, shapes, params.where)
    return {"order": [sh.id for sh in slide.shapes]}


def group_shapes(session: DocumentSession, params: ShapesParams) -> dict[str, Any]:
    s = lectern(session)
    slide, shapes = _shapes(s, params)
    if len(arrange.groupable(slide, shapes)) < 2:
        raise invalid("group at least two top-level shapes that are not placeholders")
    with s.edit(kind="canvas"):
        group = arrange.group_shapes(slide, shapes, arrange.next_group_id(slide))
    if group is None:  # groupable() said yes, so this does not happen
        raise CommandError(ERROR_FAILED, "the shapes could not be grouped")
    s.selection.shape_ids = [group.id]
    return {**shape_summary(group), "kids": [k.id for k in group.kids]}


def ungroup_shapes(session: DocumentSession, params: ShapesParams) -> dict[str, Any]:
    s = lectern(session)
    slide, shapes = _shapes(s, params)
    groups = [sh for sh in shapes if sh.type == "group" and sh.kids]
    if not groups:
        raise invalid("none of the shapes is a group")
    kids: list[str] = []
    with s.edit(kind="canvas"):
        for group in groups:
            kids.extend(k.id for k in arrange.ungroup_shape(slide, group))
    s.selection.shape_ids = kids
    return {"shapes": kids}


@dataclass
class SetFillParams:
    """Fill shapes with ``fill`` (:class:`Fill` fields, e.g. ``{"color": "#FF0000"}``).

    ``{"type": "none"}`` removes the fill.
    """

    slide: int
    shape_ids: list[str]
    fill: dict[str, Any]


def set_fill(session: DocumentSession, params: SetFillParams) -> dict[str, Any]:
    s = lectern(session)
    _slide, shapes = _shapes(s, ShapesParams(params.slide, params.shape_ids))
    make_fill(params.fill)
    with s.edit(kind="canvas"):
        for sh in shapes:
            sh.fill = make_fill(params.fill)  # type: ignore[assignment]
    return {"shapes": [sh.id for sh in shapes]}


@dataclass
class SetLineParams:
    """Outline shapes with ``line`` (:class:`Line` fields, e.g. ``{"width": 2}``)."""

    slide: int
    shape_ids: list[str]
    line: dict[str, Any]


def set_line(session: DocumentSession, params: SetLineParams) -> dict[str, Any]:
    s = lectern(session)
    _slide, shapes = _shapes(s, ShapesParams(params.slide, params.shape_ids))
    make_line(params.line)
    with s.edit(kind="canvas"):
        for sh in shapes:
            sh.line = make_line(params.line)  # type: ignore[assignment]
    return {"shapes": [sh.id for sh in shapes]}


@dataclass
class SetGeometryParams:
    """Draw a shape with preset geometry ``geom`` (and adjust values ``adj``)."""

    slide: int
    shape_id: str
    geom: str
    adj: dict[str, Any] | None = None


def set_geometry(session: DocumentSession, params: SetGeometryParams) -> dict[str, Any]:
    s = lectern(session)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    if not params.geom or shape.type in ("table", "chart", "group", "image"):
        raise invalid(f"shape {shape.id!r} ({shape.type}) has no preset geometry to change")
    with s.edit(kind="canvas"):
        shape.geom = params.geom
        shape.custom_path = None
        shape.adj = dict(params.adj) if params.adj else None
    return {"shape_id": shape.id, "geom": shape.geom}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SHAPES)
    return [
        spec(
            "lectern.shape.insert",
            "插入形状",
            insert_shape,
            InsertShapeParams,
            "Insert an AutoShape, text box or line on a slide.",
        ),
        spec("lectern.shape.move", "移动对象", move_shape, MoveShapeParams, "Move a shape."),
        spec(
            "lectern.shape.resize", "调整大小", resize_shape, ResizeShapeParams, "Resize a shape."
        ),
        spec("lectern.shape.rotate", "旋转", rotate_shape, RotateShapeParams, "Rotate a shape."),
        spec(
            "lectern.shape.turn",
            "旋转",
            turn_shapes,
            TurnShapesParams,
            "Turn shapes by an angle, or flip them.",
        ),
        spec("lectern.shape.delete", "删除", delete_shapes, ShapesParams, "Delete shapes."),
        spec(
            "lectern.shape.set_z_order",
            "叠放次序",
            set_z_order,
            ZOrderParams,
            "Bring shapes to the front or back, or one step forward or backward.",
        ),
        spec("lectern.shape.group", "组合", group_shapes, ShapesParams, "Group shapes."),
        spec("lectern.shape.ungroup", "取消组合", ungroup_shapes, ShapesParams, "Ungroup groups."),
        spec("lectern.shape.set_fill", "填充", set_fill, SetFillParams, "Set shapes' fill."),
        spec("lectern.shape.set_line", "线条", set_line, SetLineParams, "Set shapes' outline."),
        spec(
            "lectern.shape.set_geometry",
            "更改形状",
            set_geometry,
            SetGeometryParams,
            "Change a shape's preset geometry.",
        ),
    ]
