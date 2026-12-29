# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1273: Equation, Diverging Radial and Vertical Block List without a stored drawing."""

from __future__ import annotations

import math
from typing import Any

import pytest

from atboffice.drawing.diagram_data import diagram_color, layout_data_model
from atboffice.drawing.diagram_layouts import (
    common_font_size,
    equation_parts,
    radial_parts,
)
from atboffice.drawing.dml import theme_map
from atboffice.modules.presentation.io.pptx_shape_parser import _normalize_smartart_layout
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import relayout
from atboffice.modules.presentation.smartart.layouts import get_layout
from atboffice.modules.spreadsheet.io.xlsx_diagrams import _laid_out_shapes
from atboffice.modules.writer.io.docx_graphics import DiagramLook, smartart_from_data
from atboffice.modules.writer.io.docx_shapes import load_theme_fmt
from atboffice.modules.writer.models.document import plain_text
from atboffice.vfs import etree as ET

URN = "urn:microsoft.com/office/officeart/2005/8/layout/"
NS = (
    'xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)
COLORS = ET.fromstring(
    f'<dgm:colorsDef {NS}><dgm:styleLbl name="node1"><dgm:fillClrLst>'
    '<a:schemeClr val="accent2"/><a:schemeClr val="accent3"/></dgm:fillClrLst>'
    '<dgm:linClrLst meth="repeat"><a:schemeClr val="lt1"/></dgm:linClrLst></dgm:styleLbl>'
    '<dgm:styleLbl name="node0"><dgm:fillClrLst meth="repeat"><a:schemeClr val="accent1"/>'
    "</dgm:fillClrLst></dgm:styleLbl></dgm:colorsDef>"
)
STYLES = ET.fromstring(
    f'<dgm:styleDef {NS}><dgm:styleLbl name="node1"><dgm:style><a:lnRef idx="0"/>'
    '<a:fillRef idx="1"/><a:effectRef idx="0"/><a:fontRef idx="minor"><a:schemeClr val="dk1"/>'
    "</a:fontRef></dgm:style></dgm:styleLbl></dgm:styleDef>"
)
THEME = theme_map(None)


def _data(tree: list[Any]) -> ET.Element:
    """A data model for ``tree``: texts, or tuples of a text and the tree below it."""
    points, links = ['<dgm:pt modelId="doc" type="doc"/>'], []

    def add(nodes: list[Any], parent: str) -> None:
        for order, node in enumerate(nodes):
            text, kids = node if isinstance(node, tuple) else (node, [])
            ident = f"p{len(points)}"
            points.append(
                f'<dgm:pt modelId="{ident}"><dgm:t><a:p><a:r><a:t>{text}</a:t></a:r></a:p>'
                "</dgm:t></dgm:pt>"
            )
            links.append(
                f'<dgm:cxn modelId="c{ident}" srcId="{parent}" destId="{ident}" srcOrd="{order}"/>'
            )
            add(kids, ident)

    add(tree, "doc")
    return ET.fromstring(
        f"<dgm:dataModel {NS}><dgm:ptLst>{''.join(points)}</dgm:ptLst>"
        f"<dgm:cxnLst>{''.join(links)}</dgm:cxnLst></dgm:dataModel>"
    )


def test_an_equation_is_a_row_of_circles_and_signs() -> None:
    parts = equation_parts(4, 400.0, 100.0)
    kinds = [p.geometry for p in parts]
    assert kinds == [
        "ellipse",
        "mathPlus",
        "ellipse",
        "mathPlus",
        "ellipse",
        "mathEqual",
        "ellipse",
    ]
    assert parts[0].x == pytest.approx(0.0) and parts[-1].x + parts[-1].w == pytest.approx(400.0)
    for a, b in zip(parts, parts[1:], strict=False):
        assert a.x + a.w < b.x
    assert {round(p.y + p.h / 2.0, 6) for p in parts} == {50.0}
    # The signs have 0.58 of the circles' width; Word's circles are 61pt wide in this frame.
    assert parts[1].w / parts[0].w == pytest.approx(0.58)
    assert equation_parts(3, 275.1, 157.2)[0].w == pytest.approx(61.3, abs=0.2)
    assert [p.geometry for p in equation_parts(1, 100.0, 80.0)] == ["ellipse"]


@pytest.mark.parametrize("around", [0, 1, 2, 3, 5, 8, 14, 30])
def test_a_radial_fills_its_frame_and_nothing_overlaps(around: int) -> None:
    parts = radial_parts(around, 300.0, 200.0)
    nodes = [p for p in parts if p.kind == "node"]
    assert len(nodes) == around + 1 and len(parts) == 2 * around + 1
    for p in nodes:
        assert p.x >= -0.01 and p.x + p.w <= 300.01
        assert p.y >= -0.01 and p.y + p.h <= 200.01
    for i, a in enumerate(nodes):
        for b in nodes[i + 1 :]:
            apart = math.dist((a.x + a.w / 2, a.y + a.h / 2), (b.x + b.w / 2, b.y + b.h / 2))
            assert apart > (a.w + b.w) / 2
    for arrow, node in zip(parts[1::2], parts[2::2], strict=True):
        way = math.atan2(
            node.y + node.h / 2 - nodes[0].y - nodes[0].h / 2,
            node.x + node.w / 2 - nodes[0].x - nodes[0].w / 2,
        )
        assert (arrow.rotation - math.degrees(way)) % 360.0 == pytest.approx(0.0, abs=1e-6) or (
            arrow.rotation - math.degrees(way)
        ) % 360.0 == pytest.approx(360.0, abs=1e-6)


def test_the_data_model_goes_to_its_layout() -> None:
    boxes = layout_data_model(_data(["1", "2", "3"]), URN + "equation1", 275.0, 157.0)
    assert [b.lines for b in boxes if b.style == "node1"] == [["1"], ["2"], ["3"]]
    assert len({b.font_size for b in boxes if b.lines}) == 1

    tree = [("centre", ["life", ("work", ["office"]), "study"]), "not shown"]
    boxes = layout_data_model(_data(tree), URN + "radial5", 140.0, 150.0)
    assert [b.lines for b in boxes if b.lines] == [
        ["centre"],
        ["life"],
        ["work", "office"],
        ["study"],
    ]
    assert [b.style for b in boxes if b.lines] == ["node0"] + ["node1"] * 3

    boxes = layout_data_model(_data([("word", ["docx"]), "plain"]), URN + "vList5", 300.0, 150.0)
    assert [(b.geometry, b.lines) for b in boxes] == [
        ("round2SameRect", []),
        ("rect", ["docx"]),
        ("roundRect", ["word"]),
        ("roundRect", ["plain"]),
    ]


def test_other_layouts_stay_as_they_were() -> None:
    for name in ("process1", "cycle2", "hierarchy1", "vList2", ""):
        for box in layout_data_model(_data(["A", "B", "C"]), URN + name, 300.0, 120.0):
            assert (box.style, box.rotation, box.first_bullet) == ("", 0.0, 1)


def test_colours_spread_over_the_shapes_blend_by_hue() -> None:
    found = [diagram_color(COLORS, "node1", "fill", i, 3, THEME) for i in range(3)]
    assert found[0] == (THEME["accent2"], 1.0) and found[2] == (THEME["accent3"], 1.0)
    assert found[1] is not None
    red, green, blue = (int(found[1][0][i : i + 2], 16) for i in (1, 3, 5))
    assert red > green > blue  # orange lies between red and green
    assert diagram_color(COLORS, "node1", "lin", 2, 3, THEME) == ("#FFFFFF", 1.0)
    assert diagram_color(COLORS, "node1", "txFill", 0, 3, THEME) is None
    assert diagram_color(None, "node1", "fill", 0, 3, THEME) is None


def test_quire_gives_the_shapes_the_look_of_the_diagram(qapp) -> None:
    look = DiagramLook(COLORS, STYLES, load_theme_fmt(None))
    group = smartart_from_data(
        _data(["1", "2", "3"]), URN + "equation1", 275.0, 157.0, THEME, None, look
    )
    assert group is not None
    items = [c.item for c in group.children]
    assert [i.geometry for i in items] == ["ellipse", "mathPlus", "ellipse", "mathEqual", "ellipse"]
    first = items[0]
    assert first.fill.color == THEME["accent2"] and not first.line.visible
    assert first.text_color == THEME["dk1"]
    assert [plain_text(i.story.blocks[0]) for i in items if i.story] == ["1", "2", "3"]
    # Without the two parts it is as plain as the other layouts.
    plain = smartart_from_data(_data(["1", "2"]), URN + "equation1", 275.0, 157.0, THEME)
    assert plain is not None and plain.children[0].item.fill.color == THEME["accent1"]
    assert plain.children[0].item.text_color == THEME["lt1"]


def test_ledger_shows_the_same_shapes(qapp) -> None:
    shapes = _laid_out_shapes(
        _data([("c", ["a", "b"])]), URN + "radial5", THEME, 400.0, 300.0, COLORS
    )
    assert [s.geometry for s in shapes] == [
        "ellipse",
        "rightArrow",
        "ellipse",
        "rightArrow",
        "ellipse",
    ]
    assert [s.rotation for s in shapes[1::2]] == [-90.0, 90.0]
    assert [s.fill_color for s in shapes[2::2]] == [THEME["accent2"], THEME["accent3"]]


@pytest.mark.parametrize(
    ("layout", "geometries"),
    [
        ("equation1", ["ellipse", "mathPlus", "ellipse", "mathEqual", "ellipse"]),
        ("radial5", ["ellipse", "rightArrow", "ellipse", "rightArrow", "ellipse"]),
    ],
)
def test_lectern_lays_them_out(qapp, layout: str, geometries: list[str]) -> None:
    assert _normalize_smartart_layout(layout, get_layout) == layout
    items = [{"id": f"n{i}", "text": f"N{i}"} for i in range(3)]
    shape = Shape(id="d", type="group", x=50.0, y=40.0, w=400.0, h=300.0)
    shape.sa = {"layout": layout, "items": items}
    relayout(shape)
    assert [kid.geom for kid in shape.kids] == geometries
    texts = [kid.text.plain_text for kid in shape.kids if kid.text and kid.text.plain_text]
    assert texts == ["N0", "N1", "N2"]
    for kid in shape.kids:
        assert kid.x >= 49.9 and kid.x + kid.w <= 450.1
        assert kid.y >= 39.9 and kid.y + kid.h <= 340.1


def test_text_is_as_large_as_it_fits() -> None:
    # Word sets the digits of the equation in about 34 points.
    assert common_font_size([(["1"], 43.3, 43.3)]) == pytest.approx(34.0, abs=1.0)
    assert common_font_size([(["a very long text"], 43.3, 43.3)]) < 13.0
    assert common_font_size([]) == 65.0


def test_a_malformed_colour_is_left_out() -> None:
    colors = ET.fromstring(
        f'<dgm:colorsDef {NS}><dgm:styleLbl name="node1"><dgm:fillClrLst>'
        '<a:srgbClr val="ZZZZZZ"/><a:srgbClr val="112233"/></dgm:fillClrLst></dgm:styleLbl>'
        "</dgm:colorsDef>"
    )
    assert diagram_color(colors, "node1", "fill", 1, 3, THEME) == ("#112233", 1.0)
