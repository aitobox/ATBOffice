# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The SmartArt layout ``hProcess11``: a timeline on a broad arrow (#1381)."""

from __future__ import annotations

from typing import Any

import pytest

from atboffice.drawing.diagram_data import DiagramBox, layout_data_model
from atboffice.drawing.diagram_layouts import common_font_size, timeline_parts
from atboffice.modules.spreadsheet.io.xlsx_diagrams import _laid_out_shapes
from atboffice.modules.writer.io.docx_graphics import DiagramLook, smartart_from_data
from atboffice.modules.writer.layout.shape_text import layout_shape_text
from atboffice.modules.writer.models.document import Document, TextItem
from atboffice.vfs import etree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
LAYOUT = "urn:microsoft.com/office/officeart/2005/8/layout/hProcess11"
THEME = {"accent1": "#4F81BD", "accent2": "#C0504D", "accent3": "#9BBB59"}
THEME |= {"lt1": "#FFFFFF", "dk1": "#000000", "tx1": "#000000"}
COLORS = ET.fromstring(
    f'<dgm:colorsDef xmlns:dgm="{DGM}" xmlns:a="{A}">'
    '<dgm:styleLbl name="node1"><dgm:fillClrLst><a:schemeClr val="accent2"/>'
    '<a:schemeClr val="accent3"/></dgm:fillClrLst></dgm:styleLbl>'
    '<dgm:styleLbl name="bgShp"><dgm:fillClrLst meth="repeat"><a:srgbClr val="E8D0D0"/>'
    "</dgm:fillClrLst></dgm:styleLbl>"
    '<dgm:styleLbl name="revTx"><dgm:txFillClrLst meth="repeat"><a:schemeClr val="tx1"/>'
    "</dgm:txFillClrLst></dgm:styleLbl></dgm:colorsDef>"
)
WIDTH, HEIGHT = 468.0, 242.8
#: The labels of ``fdo79822.docx``, and how many times as wide as at first they are.
STEPS = [
    ("Getting Organized", 2.00218),
    ("Raising Community Awareness", 2.68571),
    ("Assessing non-climate threats", 1.72122),
    ("Developing a local climate story", 2.1198),
    ("Assessing vulnerability of target resources", 2.2688),
    ("Identifying early actions to address vulnerability", 2.41642),
    ("Finalizing your LEAP", 2.31627),
]


def _data(
    steps: list[tuple[str, float]] = STEPS,
    *,
    run: str = 'sz="900" b="1"',
    custom: str = 'custT="1"',
    dot: str = "",
    top: str = "",
) -> ET.Element:
    points = [f'<dgm:pt modelId="doc" type="doc"/><dgm:pt modelId="top" type="pres">{top}</dgm:pt>']
    links = []
    for i, (text, share) in enumerate(steps):
        side = "B" if i % 2 else "A"
        points.append(
            f'<dgm:pt modelId="{i}"><dgm:prSet {custom}/><dgm:t><a:p><a:r><a:rPr {run}/>'
            f"<a:t>{text}</a:t></a:r></a:p></dgm:t></dgm:pt>"
            f'<dgm:pt modelId="t{i}" type="pres"><dgm:prSet presAssocID="{i}" '
            f'presName="text{side}" custScaleX="{round(share * 100000)}"/></dgm:pt>'
            f'<dgm:pt modelId="c{i}" type="pres"><dgm:prSet presAssocID="{i}" '
            f'presName="circle{side}"/><dgm:spPr>{dot if i == 0 else ""}</dgm:spPr></dgm:pt>'
        )
        links.append(f'<dgm:cxn modelId="l{i}" srcId="doc" destId="{i}" srcOrd="{i}"/>')
    return ET.fromstring(
        f'<dgm:dataModel xmlns:dgm="{DGM}" xmlns:a="{A}"><dgm:ptLst>{"".join(points)}</dgm:ptLst>'
        f"<dgm:cxnLst>{''.join(links)}</dgm:cxnLst></dgm:dataModel>"
    )


def _boxes(data: ET.Element) -> tuple[DiagramBox, list[DiagramBox], list[DiagramBox]]:
    boxes = layout_data_model(data, LAYOUT, WIDTH, HEIGHT)
    return boxes[0], boxes[1::2], boxes[2::2]


def test_dots_lie_on_the_arrow_between_the_labels() -> None:
    arrow, labels, dots = _boxes(_data())
    assert (arrow.geometry, arrow.style, arrow.w) == ("notchedRightArrow", "bgShp", WIDTH)
    assert arrow.h == pytest.approx(0.4 * HEIGHT)
    assert arrow.y + arrow.h / 2 == pytest.approx(HEIGHT / 2)
    assert [b.lines for b in labels] == [[text] for text, _ in STEPS]
    for i, (label, dot) in enumerate(zip(labels, dots, strict=True)):
        assert (dot.geometry, dot.style, dot.index, dot.count) == ("ellipse", "node1", i, 7)
        assert dot.w == dot.h == pytest.approx(0.1 * HEIGHT)
        assert dot.y + dot.h / 2 == pytest.approx(HEIGHT / 2)
        assert dot.x + dot.w / 2 == pytest.approx(label.x + label.w / 2)
        if i % 2:
            assert (label.y, label.anchor) == (pytest.approx(0.6 * HEIGHT), "t")
        else:
            assert (label.y + label.h, label.anchor) == (pytest.approx(0.4 * HEIGHT), "b")


def test_the_dots_are_as_far_apart_as_in_word() -> None:
    _, _, dots = _boxes(_data())
    # Pixels in the picture of Word, where the page of 612 points is 466 wide.
    found = [453, 502, 547, 587, 632, 681, 730]
    middles = [d.x + d.w / 2 for d in dots]
    for pixel, middle in zip(found, middles, strict=True):
        assert (pixel - found[0]) * 612 / 466 == pytest.approx(middle - middles[0], abs=2.0)
    last = dots[-1]
    assert last.x + last.w < 0.9 * WIDTH


def test_a_diagram_from_right_to_left_is_mirrored() -> None:
    parts = timeline_parts([1.0, 2.0], 200.0, 100.0)
    mirrored = timeline_parts([1.0, 2.0], 200.0, 100.0, reverse=True)
    assert (parts[0].rotation, mirrored[0].rotation) == (0.0, 180.0)
    for one, other in zip(parts[1:], mirrored[1:], strict=True):
        assert other.x == pytest.approx(200.0 - one.x - one.w)
    rev = '<dgm:prSet presName="Name0"><dgm:presLayoutVars><dgm:dir val="rev"/>'
    arrow, labels, _ = _boxes(_data(top=f"{rev}</dgm:presLayoutVars></dgm:prSet>"))
    assert arrow.rotation == 180.0 and labels[0].x > labels[1].x


def test_dots_never_get_wider_than_their_label() -> None:
    parts = timeline_parts([1.0] * 30, 200.0, 400.0)
    assert all(p.w == pytest.approx(parts[1].w) for p in parts[2::2])
    assert timeline_parts([], 200.0, 400.0) == []


@pytest.mark.parametrize("scale", ["0", "-5", "nan", "x"])
def test_a_senseless_width_counts_as_none(scale: str) -> None:
    data = _data([("a", 1.0), ("b", 1.0)])
    for el in data.iter():
        if el.get("custScaleX"):
            el.set("custScaleX", scale)
    _, labels, _ = _boxes(data)
    assert labels[0].w == pytest.approx(0.9 * WIDTH / 2.05)


def test_the_size_of_the_text() -> None:
    _, chosen, _ = _boxes(_data())
    assert {(b.font_size, b.bold) for b in chosen} == {(9.0, True)}
    _, fitted, _ = _boxes(_data(run="", custom=""))
    (size,) = {b.font_size for b in fitted}
    assert not any(b.bold for b in fitted)
    texts = [(b.lines, b.w, b.h) for b in fitted]
    assert size == common_font_size(texts, 0.56) < common_font_size(texts)


def _lines(shape: Any) -> list[str]:
    found = [b for b in layout_shape_text(shape, Document()) if b.kind == "line"]
    return ["".join(p.text for p in b.layout.portions).strip() for b in found]


def test_quire_shows_labels_and_dots_as_word_does(qapp: Any) -> None:
    own = (
        '<a:solidFill><a:srgbClr val="C00000"/></a:solidFill>'
        '<a:ln><a:solidFill><a:srgbClr val="00FF00"/></a:solidFill></a:ln>'
    )
    group = smartart_from_data(
        _data(dot=own), LAYOUT, WIDTH, HEIGHT, THEME, None, DiagramLook(COLORS)
    )
    assert group is not None
    items = [c.item for c in group.children]
    arrow, labels, dots = items[0], items[1::2], items[2::2]
    assert (arrow.geometry, arrow.fill.color) == ("notchedRightArrow", "#E8D0D0")
    # The first has colours of its own, and the others those of the diagram.
    assert (dots[0].fill.color, dots[0].line.color) == ("#C00000", "#00FF00")
    assert dots[-1].fill.color == THEME["accent3"]
    assert {(s.fill.kind, s.line.visible, s.text_color) for s in labels} == {
        ("none", False, "#000000")
    }
    runs = [r for s in labels for r in s.story.blocks[0].runs if isinstance(r, TextItem)]
    assert all(r.r_pr.b and r.r_pr.sz == 9.0 for r in runs)
    assert _lines(labels[0]) == ["Getting", "Organized"]
    assert _lines(labels[6]) == ["Finalizing", "your LEAP"]


def test_labels_can_be_read_without_the_parts_for_colours(qapp: Any) -> None:
    group = smartart_from_data(_data(), LAYOUT, WIDTH, HEIGHT, THEME)
    assert group is not None
    assert {c.item.text_color for c in group.children[1::2]} == {THEME["dk1"]}


def test_ledger_shows_it_too() -> None:
    own = '<a:solidFill><a:srgbClr val="C00000"/></a:solidFill>'
    shapes = _laid_out_shapes(_data(dot=own), LAYOUT, THEME, 600.0, 320.0, COLORS)
    arrow, labels, dots = shapes[0], shapes[1::2], shapes[2::2]
    assert (arrow.geometry, arrow.fill_color) == ("notchedRightArrow", "#E8D0D0")
    assert [d.fill_color for d in (dots[0], dots[-1])] == ["#C00000", THEME["accent3"]]
    assert {(s.kind, s.fill_alpha, s.text_color, s.text_bold) for s in labels} == {
        ("text", 0.0, "#000000", True)
    }
    assert [s.text_valign for s in labels[:2]] == ["bottom", "top"]


def test_sub_items_follow_as_bullets() -> None:
    data = _data([("one", 1.0), ("two", 1.0)])
    points, links = data[0], data[1]
    points.append(
        ET.fromstring(
            f'<dgm:pt xmlns:dgm="{DGM}" xmlns:a="{A}" modelId="k"><dgm:t><a:p><a:r>'
            "<a:t>below</a:t></a:r></a:p></dgm:t></dgm:pt>"
        )
    )
    links.append(
        ET.fromstring(f'<dgm:cxn xmlns:dgm="{DGM}" modelId="lk" srcId="0" destId="k" srcOrd="0"/>')
    )
    _, labels, _ = _boxes(data)
    assert (labels[0].lines, labels[0].bullets, labels[0].first_bullet) == (
        ["one", "below"],
        True,
        1,
    )
    assert not labels[1].bullets
