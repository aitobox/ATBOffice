# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.object.insert`` and ``lectern.equation.insert`` (#862)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    new_shape_id,
    shape_of,
    shape_summary,
    slide_of,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_SHAPES
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.tools import embedded_objects
from atboffice.modules.writer.models.math_linear import linear_to_nodes, nodes_to_linear
from atboffice.modules.writer.models.omml import OfficeMathItem


@dataclass
class InsertObjectParams:
    """Insert the Office document ``path`` (docx, xlsx, pptx, doc, xls, ppt...) as an object.

    It is embedded in the deck, or stays in its file when ``link`` is set. An icon with
    the file's name stands for it on slide ``slide``.
    """

    slide: int
    path: str
    link: bool = False


def insert_object(session: DocumentSession, params: InsertObjectParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    path = Path(params.path).expanduser()
    if embedded_objects.object_type(path.name) is None:
        raise invalid(
            f"{path.name} cannot be inserted as an object",
            path=str(path),
            types=list(embedded_objects.OBJECT_TYPES),
        )
    if not path.is_file():
        raise invalid(f"{path.name} does not exist", path=str(path))
    with s.edit(kind="canvas"):
        try:
            shape = embedded_objects.object_shape(s.presentation, slide, path, params.link)
        except OSError as exc:
            reason = exc.strerror or str(exc)
            raise invalid(f"cannot read {path.name}: {reason}", path=str(path)) from exc
        slide.shapes.append(shape)
    s.selection.slide_index = params.slide
    s.selection.shape_ids = [shape.id]
    return shape_summary(shape)


@dataclass
class InsertEquationParams:
    """An equation box on slide ``slide``, from ``text`` in linear format: ``x=(-b±√(b^2-4ac))/2a``.

    Position and size are in points; without a position it goes to the middle of the slide.
    """

    slide: int
    text: str
    x: float | None = None
    y: float | None = None
    size: float = 24.0


def insert_equation(session: DocumentSession, params: InsertEquationParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    if params.size <= 0:
        raise invalid("size must be positive", size=params.size)
    nodes = linear_to_nodes(params.text)
    linear = nodes_to_linear(nodes)
    if not linear.strip():
        raise invalid("the equation is empty")
    item = OfficeMathItem(nodes=nodes, display=True, jc="centerGroup", font_size=params.size)
    run = TextRun(text=linear, font="Cambria Math", size=params.size, math=item)
    # Room for a fraction, which is taller than a line of text.
    w = min(max(120.0, 0.7 * params.size * len(linear)), float(s.presentation.w) * 0.8)
    h = params.size * 3.0
    x = (float(s.presentation.w) - w) / 2.0 if params.x is None else params.x
    y = (float(s.presentation.h) - h) / 2.0 if params.y is None else params.y
    with s.edit(kind="canvas"):
        shape = Shape(id=new_shape_id(slide, "eq"), type="text", x=x, y=y, w=w, h=h)
        shape.name = f"Equation {len(slide.shapes) + 1}"
        shape.text = TextBody(
            anchor="ctr", paragraphs=[Paragraph(props={"algn": "ctr"}, runs=[run])]
        )
        slide.shapes.append(shape)
    s.selection.slide_index = params.slide
    s.selection.shape_ids = [shape.id]
    return shape_summary(shape)


@dataclass
class SetLinkParams:
    """Make a click on shapes open ``url`` or go to slide ``slide_id``; neither: no link.

    What the shapes do when the pointer is over them stays.
    """

    slide: int
    shape_ids: list[str]
    url: str = ""
    slide_id: str = ""
    tooltip: str = ""


def set_link(session: DocumentSession, params: SetLinkParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    shapes = [shape_of(slide, sid) for sid in params.shape_ids]
    ids = [str(sl.id) for sl in s.presentation.slides]
    if params.slide_id and params.slide_id not in ids:
        raise invalid(f"no slide {params.slide_id!r}", slide_id=params.slide_id, slides=ids)
    if params.slide_id and params.url:
        raise invalid("a link goes to a url or to a slide, not to both")
    with s.edit(kind="canvas"):
        for shape in shapes:
            link = {
                k: v
                for k, v in (shape.link or {}).items()
                if k not in ("url", "kind", "tooltip", "actions")
            }
            actions = {k: v for k, v in _actions(shape).items() if k != "click"}
            if params.slide_id:
                jump = {"none": False, "action": "slide", "slide": params.slide_id}
                actions["click"] = {**jump, "tooltip": params.tooltip}
            elif params.url:
                kind = "email" if params.url.lower().startswith("mailto:") else "external"
                link |= {"url": params.url, "kind": kind, "tooltip": params.tooltip}
            if actions:
                link["actions"] = actions
            shape.link = link or None
    return {"shapes": [shape.id for shape in shapes]}


def _actions(shape: Shape) -> dict[str, Any]:
    return dict((shape.link or {}).get("actions") or {})


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SHAPES)
    return [
        spec(
            "lectern.shape.set_link",
            "超链接",
            set_link,
            SetLinkParams,
            "Link shapes to a URL or a slide, or remove their link.",
        ),
        spec(
            "lectern.object.insert",
            "插入对象",
            insert_object,
            InsertObjectParams,
            "Embed an Office document in a slide, or link to it.",
        ),
        spec(
            "lectern.equation.insert",
            "插入公式",
            insert_equation,
            InsertEquationParams,
            "Insert an equation written in linear format.",
        ),
    ]
