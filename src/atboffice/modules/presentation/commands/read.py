# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Read-only ``lectern.read.*`` commands (#710, Epic #705 P5).

They never record undo or bump the revision, so a script or an agent can look
at a deck as often as it likes. Shape ids in what they return are the ids the
editing commands take.

``lectern.read.render_slide_png`` draws through the editor's own renderer,
which lives in the view layer. The controller does not import it: the
renderer is looked up by its dotted path (as :data:`SLIDE_RENDERER`), the way
session classes and command providers are, and it needs a running
``QApplication``. Without one the command fails with a clear error and the
other reads keep working.
"""

from __future__ import annotations

import base64
import importlib
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_FAILED, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.commands._common import lectern, slide_of
from atboffice.modules.presentation.commands.session import PRESENTATION
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.tools import table_ops

#: Draws one slide: ``fn(presentation, index, width) -> (png_bytes, width, height)``.
SLIDE_RENDERER = "atboffice.modules.presentation.views.slide_renderer:slide_png"

#: Title placeholder types, in the order a slide's title is looked for.
TITLE_TYPES = ("title", "ctrTitle")


def _title_of(slide: Slide) -> str:
    for shape in slide.shapes:
        ph = shape.placeholder
        if ph is not None and ph.type in TITLE_TYPES and shape.text is not None:
            return shape.text.plain_text
    return ""


def _text_of(shape: Shape) -> list[dict[str, Any]] | None:
    if shape.text is None:
        return None
    return [
        {"level": p.level, "text": "".join(r.text for r in p.runs)} for p in shape.text.paragraphs
    ]


def _table_of(shape: Shape) -> list[list[str]] | None:
    if not shape.tbl:
        return None
    rows, cols = table_ops.dims(shape.tbl)
    return [[table_ops.cell_plain_text(shape.tbl, r, c) for c in range(cols)] for r in range(rows)]


def _chart_of(shape: Shape) -> dict[str, Any] | None:
    if not shape.chart:
        return None
    chart = ChartData.from_dict(shape.chart)
    return {
        "kind": chart.kind,
        "title": chart.title,
        "categories": list(chart.cats),
        "series": [{"name": s["name"], "values": s["vals"]} for s in chart.to_dict()["series"]],
    }


def _nodes(items: list[Any]) -> list[dict[str, Any]]:
    out = []
    for item in items:
        node: dict[str, Any] = {"text": str(item.get("text", ""))}
        kids = item.get("kids") or []
        if kids:
            node["kids"] = _nodes(kids)
        if item.get("asst"):
            node["asst"] = True
        out.append(node)
    return out


def describe_shape(shape: Shape) -> dict[str, Any]:
    """A shape as a read returns it: id, kind, box, and its content."""
    info: dict[str, Any] = {
        "id": shape.id,
        "type": shape.type,
        "name": shape.name,
        "geom": shape.geom,
        "x": shape.x,
        "y": shape.y,
        "w": shape.w,
        "h": shape.h,
        "rot": shape.rot,
    }
    if shape.placeholder is not None:
        info["placeholder"] = shape.placeholder.type
    text = _text_of(shape)
    if text is not None:
        info["text"] = "\n".join(p["text"] for p in text)
        info["paragraphs"] = text
    table = _table_of(shape)
    if table is not None:
        info["table"] = table
    chart = _chart_of(shape)
    if chart is not None:
        info["chart"] = chart
    if shape.sa:
        info["smartart"] = {
            "layout": shape.sa.get("layout"),
            "nodes": _nodes(shape.sa.get("items") or []),
        }
    elif shape.kids:
        info["kids"] = [describe_shape(kid) for kid in shape.kids]
    return info


def _author(pres: Presentation, author_id: str) -> str:
    author = pres.find_author(author_id)
    return author.name if author is not None else ""


def _comments(pres: Presentation, slide: Slide) -> list[dict[str, Any]]:
    return [
        {
            "id": c.id,
            "author": _author(pres, c.author_id),
            "text": c.text,
            "shape_id": c.shape_id,
            "replies": [{"author": _author(pres, r.author_id), "text": r.text} for r in c.replies],
        }
        for c in slide.comments
    ]


# -- lectern.read.list_slides ------------------------------------------------------


def list_slides(session: DocumentSession, _params: Any) -> dict[str, Any]:
    """Every slide, in order, with its title and what it holds."""
    pres = lectern(session).presentation
    return {
        "width": pres.w,
        "height": pres.h,
        "count": len(pres.slides),
        "slides": [
            {
                "index": i,
                "id": slide.id,
                "layout": slide.layout,
                "title": _title_of(slide),
                "hidden": bool(slide.hidden),
                "shapes": len(slide.shapes),
                "has_notes": bool(slide.notes.strip()),
                "comments": len(slide.comments),
                "transition": slide.transition.type,
            }
            for i, slide in enumerate(pres.slides)
        ],
    }


# -- lectern.read.get_slide --------------------------------------------------------


@dataclass
class GetSlideParams:
    """Which slide to read (0-based)."""

    slide: int = 0


def get_slide(session: DocumentSession, params: GetSlideParams) -> dict[str, Any]:
    """One slide in full: shapes with ids, boxes and content, notes, comments and effects."""
    pres = lectern(session).presentation
    slide = slide_of(pres, params.slide)
    return {
        "index": params.slide,
        "id": slide.id,
        "layout": slide.layout,
        "title": _title_of(slide),
        "hidden": bool(slide.hidden),
        "shapes": [describe_shape(shape) for shape in slide.shapes],
        "notes": slide.notes,
        "comments": _comments(pres, slide),
        "transition": slide.transition.to_dict(),
        "animations": [anim.to_dict() for anim in slide.animations],
    }


# -- lectern.read.render_slide_png -------------------------------------------------


@dataclass
class RenderSlideParams:
    """Which slide to draw and how wide the picture is, in pixels."""

    slide: int = 0
    width: int = 960


def _renderer() -> Any:
    module_name, _, attr = SLIDE_RENDERER.partition(":")
    return getattr(importlib.import_module(module_name), attr)


def render_slide_png(session: DocumentSession, params: RenderSlideParams) -> dict[str, Any]:
    """The slide as a PNG picture, base64-encoded."""
    pres = lectern(session).presentation
    slide_of(pres, params.slide)
    try:
        png, width, height = _renderer()(pres, params.slide, params.width)
    except RuntimeError as exc:
        raise CommandError(ERROR_FAILED, f"could not draw slide {params.slide}: {exc}") from exc
    return {
        "slide": params.slide,
        "width": width,
        "height": height,
        "mime": "image/png",
        "png_base64": base64.b64encode(png).decode("ascii"),
    }


def commands() -> list[CommandSpec]:
    """The read commands."""
    return [
        CommandSpec(
            name="lectern.read.list_slides",
            label="读取幻灯片列表",
            run=list_slides,
            kind=PRESENTATION,
            summary="List every slide with its title, layout and what it holds.",
            read_only=True,
        ),
        CommandSpec(
            name="lectern.read.get_slide",
            label="读取幻灯片",
            run=get_slide,
            params_model=GetSlideParams,
            kind=PRESENTATION,
            summary="Read one slide: shapes with ids, boxes, text and tables, notes and comments.",
            read_only=True,
        ),
        CommandSpec(
            name="lectern.read.render_slide_png",
            label="绘制幻灯片图片",
            run=render_slide_png,
            params_model=RenderSlideParams,
            kind=PRESENTATION,
            summary="Draw one slide as a PNG picture (base64).",
            read_only=True,
        ),
    ]
