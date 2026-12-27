# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.chart.*`` and ``lectern.smartart.*``: charts and diagrams and their data (#709)."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.chart.model import (
    CH_KINDS,
    CH_PALETTE,
    ChartData,
    SeriesData,
    view3d_after,
)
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

CHART_KINDS = tuple(k for k, _label in CH_KINDS)


def _series(categories: list[str], series: list[dict[str, Any]]) -> list[SeriesData]:
    made: list[SeriesData] = []
    for k, item in enumerate(series):
        if not isinstance(item, dict) or "values" not in item:
            raise invalid(f"series {k} needs a name and a list of values", series=k)
        try:
            values = [float(v) for v in item["values"]]
        except (TypeError, ValueError):
            raise invalid(f"series {k} has a value that is not a number", series=k) from None
        if categories and len(values) != len(categories):
            raise invalid(
                f"series {k} has {len(values)} value(s) for {len(categories)} categories",
                series=k,
            )
        made.append(SeriesData(name=str(item.get("name", f"Series {k + 1}")), vals=values))
    return made


def _apply_data(
    chart: ChartData,
    categories: list[str] | None,
    series: list[dict[str, Any]] | None,
    title: str | None,
) -> None:
    cats = [str(c) for c in categories] if categories is not None else list(chart.cats)
    if series is not None:
        new = _series(cats, series)
        for k, s in enumerate(new):
            old = chart.series[k] if k < len(chart.series) else None
            s.color = old.color if old is not None else CH_PALETTE[k % len(CH_PALETTE)]
            if old is not None:  # a combo's areas and lines stay what they are
                s.plot, s.secondary = old.plot, old.secondary
        chart.series = new
    elif categories is not None and any(len(s.vals) != len(cats) for s in chart.series):
        raise invalid("give the series too when the number of categories changes")
    chart.cats = cats
    if title is not None:
        chart.title = title


@dataclass
class InsertChartParams:
    """A chart of ``kind`` (col, bar, line, pie, ...) on slide ``slide``.

    ``series`` is a list of ``{"name": ..., "values": [...]}``, one value per
    category; a sample chart is made when both lists are omitted.
    """

    slide: int
    kind: str = "col"
    title: str = ""
    categories: list[str] | None = None
    series: list[dict[str, Any]] | None = None
    x: float | None = None
    y: float | None = None
    w: float | None = None
    h: float | None = None


def insert_chart(session: DocumentSession, params: InsertChartParams) -> dict[str, Any]:
    s = lectern(session)
    if params.kind not in CHART_KINDS:
        raise invalid(f"unknown chart kind {params.kind!r}", kinds=list(CHART_KINDS))
    pres = s.presentation
    slide = slide_of(pres, params.slide)
    chart = ChartData.create_sample(params.kind)
    _apply_data(chart, params.categories, params.series, params.title)
    w = params.w if params.w is not None else pres.w * 0.6
    h = params.h if params.h is not None else pres.h * 0.6
    with s.edit(kind="canvas"):
        cid = new_shape_id(slide, "chart")
        shape = Shape(
            id=cid,
            type="chart",
            name=f"Chart {cid.split('_')[-1]}",
            x=params.x if params.x is not None else (pres.w - w) / 2.0,
            y=params.y if params.y is not None else (pres.h - h) / 2.0,
            w=w,
            h=h,
            chart=chart.to_dict(),
        )
        slide.shapes.append(shape)
    s.selection.shape_ids = [shape.id]
    return {**shape_summary(shape), "kind": chart.kind, "series": len(chart.series)}


@dataclass
class UpdateChartParams:
    """Replace a chart's ``categories`` and/or ``series``, ``title`` or ``kind``.

    ``chart`` replaces the whole chart with a saved chart dictionary (what the
    Datasheet returns, colours and options included) before the other fields
    are applied.
    """

    slide: int
    shape_id: str
    chart: dict[str, Any] | None = None
    categories: list[str] | None = None
    series: list[dict[str, Any]] | None = None
    title: str | None = None
    kind: str | None = None


def update_chart(session: DocumentSession, params: UpdateChartParams) -> dict[str, Any]:
    s = lectern(session)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    if shape.type != "chart":
        raise invalid(f"shape {shape.id!r} is not a chart", type=shape.type)
    if shape.chart is None and params.chart is None:
        raise invalid(f"the data of chart {shape.id!r} could not be read; give a whole chart")
    if params.kind is not None and params.kind not in CHART_KINDS:
        raise invalid(f"unknown chart kind {params.kind!r}", kinds=list(CHART_KINDS))
    source = params.chart if params.chart is not None else shape.chart
    if isinstance(source, ChartData):
        source = source.to_dict()
    if not isinstance(source, dict):
        raise invalid("chart must be a chart dictionary")
    try:
        chart = ChartData.from_dict(copy.deepcopy(source))
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise invalid(f"chart could not be read: {exc}") from exc
    _apply_data(chart, params.categories, params.series, params.title)
    if params.kind is not None:
        chart.view3d = view3d_after(chart.view3d, chart.kind, params.kind)
        chart.kind = params.kind
    with s.edit(kind="canvas"):
        shape.chart = chart.to_dict()
    return {"shape_id": shape.id, "categories": len(chart.cats), "series": len(chart.series)}


def _items(nodes: list[Any], depth: int = 0) -> list[Any]:
    from atboffice.modules.presentation.smartart.item import SmartArtItem, new_id

    if depth > 8:
        raise invalid("a diagram is at most 9 levels deep")
    items = []
    for node in nodes:
        if isinstance(node, str):
            node = {"text": node}
        if not isinstance(node, dict):
            raise invalid("each node is text or {'text': ..., 'kids': [...]}")
        items.append(
            SmartArtItem(
                id=new_id(),
                text=str(node.get("text", "")),
                kids=_items(list(node.get("kids") or []), depth + 1),
                asst=bool(node.get("asst", False)),
            )
        )
    return items


def _relayout(shape: Shape, design: Any) -> None:
    from atboffice.modules.presentation.smartart.engine import relayout

    relayout(shape, design)


@dataclass
class InsertSmartArtParams:
    """An IntelliArt diagram of ``layout`` (e.g. blockList, process, cycle, orgChart).

    ``nodes`` is a list of text or ``{"text": ..., "kids": [...]}``; blank
    nodes for the layout are made when it is empty. ``"asst": true`` makes a
    node of an orgChart an assistant.
    """

    slide: int
    layout: str = "blockList"
    nodes: list[Any] = field(default_factory=list)
    colors: str = "ocean"
    style: str = "moderate"
    x: float = 80.0
    y: float = 80.0
    w: float = 520.0
    h: float = 340.0


def insert_smartart(session: DocumentSession, params: InsertSmartArtParams) -> dict[str, Any]:
    from atboffice.modules.presentation.smartart.item import blank
    from atboffice.modules.presentation.smartart.layouts import LAYOUTS, get_layout

    s = lectern(session)
    if get_layout(params.layout) is None:
        raise invalid(
            f"unknown diagram layout {params.layout!r}",
            layouts=[str(item.get("id")) for item in LAYOUTS],
        )
    slide = slide_of(s.presentation, params.slide)
    items = _items(params.nodes) if params.nodes else blank(params.layout)
    with s.edit(kind="canvas") as pres:
        shape = Shape(
            id=new_shape_id(slide, "diagram"),
            type="group",
            name=f"IntelliArt ({params.layout})",
            x=params.x,
            y=params.y,
            w=params.w,
            h=params.h,
            sa={
                "layout": params.layout,
                "colors": params.colors,
                "style": params.style,
                "items": [it.to_dict() for it in items],
            },
        )
        _relayout(shape, pres.get_design_for_slide(slide))
        slide.shapes.append(shape)
    s.selection.shape_ids = [shape.id]
    return {**shape_summary(shape), "layout": params.layout, "nodes": len(items)}


@dataclass
class ConvertToSmartArtParams:
    """Home > Paragraph > Convert to SmartArt: a text box's paragraphs become nodes.

    Each paragraph is a node; a deeper outline level nests under the paragraph
    above it. The text box is replaced by the diagram at the same place.
    """

    slide: int
    shape_id: str
    layout: str = "blockList"
    colors: str = "ocean"
    style: str = "moderate"


def _nodes_from_paragraphs(paragraphs: list[Any]) -> list[dict[str, Any]]:
    roots: list[dict[str, Any]] = []
    stack: list[tuple[int, dict[str, Any]]] = []
    for para in paragraphs:
        text = "".join(run.text for run in para.runs).strip()
        if not text:
            continue
        node: dict[str, Any] = {"text": text, "kids": []}
        level = max(0, min(8, int(getattr(para, "level", 0) or 0)))
        while stack and stack[-1][0] >= level:
            stack.pop()
        (stack[-1][1]["kids"] if stack else roots).append(node)
        stack.append((level, node))
    return roots


def convert_to_smartart(
    session: DocumentSession, params: ConvertToSmartArtParams
) -> dict[str, Any]:
    from atboffice.modules.presentation.smartart.layouts import get_layout

    s = lectern(session)
    if get_layout(params.layout) is None:
        raise invalid(f"unknown diagram layout {params.layout!r}")
    slide = slide_of(s.presentation, params.slide)
    source = shape_of(slide, params.shape_id)
    if source.text is None or not source.text.plain_text.strip():
        raise invalid(f"shape {source.id!r} has no text to convert")
    items = _items(_nodes_from_paragraphs(list(source.text.paragraphs)))
    with s.edit(kind="canvas") as pres:
        shape = Shape(
            id=new_shape_id(slide, "diagram"),
            type="group",
            name=f"IntelliArt ({params.layout})",
            x=source.x,
            y=source.y,
            w=max(source.w, 120.0),
            h=max(source.h, 80.0),
            sa={
                "layout": params.layout,
                "colors": params.colors,
                "style": params.style,
                "items": [it.to_dict() for it in items],
            },
        )
        _relayout(shape, pres.get_design_for_slide(slide))
        index = slide.shapes.index(source)
        slide.shapes[index] = shape
    s.selection.shape_ids = [shape.id]
    return {**shape_summary(shape), "layout": params.layout, "nodes": len(items)}


@dataclass
class UpdateSmartArtParams:
    """Replace the nodes of a diagram (and optionally its ``layout``)."""

    slide: int
    shape_id: str
    nodes: list[Any]
    layout: str | None = None


def update_smartart(session: DocumentSession, params: UpdateSmartArtParams) -> dict[str, Any]:
    from atboffice.modules.presentation.smartart.layouts import get_layout

    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    shape = shape_of(slide, params.shape_id)
    if not isinstance(shape.sa, dict):
        raise invalid(f"shape {shape.id!r} is not an IntelliArt diagram")
    if params.layout is not None and get_layout(params.layout) is None:
        raise invalid(f"unknown diagram layout {params.layout!r}")
    items = _items(params.nodes)
    if not items:
        raise invalid("a diagram has at least one node")
    with s.edit(kind="canvas") as pres:
        sa = dict(shape.sa)
        sa["items"] = [it.to_dict() for it in items]
        if params.layout is not None:
            sa["layout"] = params.layout
        shape.sa = sa
        _relayout(shape, pres.get_design_for_slide(slide))
    return {"shape_id": shape.id, "nodes": len(items), "layout": shape.sa["layout"]}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SHAPES)
    return [
        spec(
            "lectern.chart.insert",
            "插入图表",
            insert_chart,
            InsertChartParams,
            "Insert a chart with categories and series of values.",
        ),
        spec(
            "lectern.chart.update_data",
            "编辑数据",
            update_chart,
            UpdateChartParams,
            "Replace a chart's categories, series, title or kind.",
        ),
        spec(
            "lectern.smartart.insert",
            "插入 IntelliArt",
            insert_smartart,
            InsertSmartArtParams,
            "Insert an IntelliArt (SmartArt) diagram from a list of nodes.",
        ),
        spec(
            "lectern.smartart.update_nodes",
            "编辑 IntelliArt",
            update_smartart,
            UpdateSmartArtParams,
            "Replace the nodes of an IntelliArt diagram.",
        ),
        spec(
            "lectern.smartart.convert_text",
            "转换为 SmartArt",
            convert_to_smartart,
            ConvertToSmartArtParams,
            "Replace a text box with an IntelliArt diagram of its paragraphs.",
        ),
    ]
