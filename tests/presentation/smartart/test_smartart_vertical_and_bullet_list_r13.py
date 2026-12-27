# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1143: the Vertical Box List and the bullets of the Basic Block List."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.data_model import linear_direction
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts import LAYOUTS
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import edited, load, save

BARS = "smartart-linear-rule-vert"
BULLETS = "smartart-bullet-list"
BOX = {"x": 10.0, "y": 20.0, "w": 600.0, "h": 400.0}


def _diagram(pres) -> Shape:
    return next(s for s in pres.slides[0].shapes if s.is_diagram)


def _outline(items) -> list:
    return [(i["text"], _outline(i.get("kids") or [])) for i in items]


def _item(text: str, *kids: SmartArtItem) -> SmartArtItem:
    return SmartArtItem(id=text, text=text, kids=list(kids))


def test_the_bars_stand_where_powerpoint_puts_them(qapp) -> None:
    diagram = _diagram(load(BARS))
    assert diagram.sa["layout"] == "ruleList"
    bars = [k for k in diagram.kids if k.sa["role"] == "node"]
    frames = [k for k in diagram.kids if k.sa["role"] == "child"]
    assert [b.text.plain_text for b in bars] == ["P1", "P2", "P3"]
    # Read off the picture in #1143, where the 720 pt slide is 1291 pixels wide.
    scale = 720 / 1291
    for bar, top in zip(bars, (538, 748, 956)):
        assert bar.y == pytest.approx((top - 306) * scale, abs=5)
        assert (bar.x, bar.w) == pytest.approx((887 * scale - 427, 806 * scale), abs=5)
        assert bar.h == pytest.approx(151 * scale, abs=3)
    for bar, frame in zip(bars, frames):
        assert frame.y == pytest.approx(bar.y + bar.h / 2)
        assert (frame.x, frame.w) == pytest.approx((diagram.x, diagram.w))
        assert frame.line.color.upper() == bar.fill.color.upper()


def test_the_text_keeps_its_own_size_and_style(qapp) -> None:
    diagram = _diagram(load(BARS))
    runs = [r for k in diagram.kids if k.text for p in k.text.paragraphs for r in p.runs]
    assert [(r.size, r.italic) for r in runs] == [(18.0, True), (16.0, True), (18.0, True)]
    diagram.sa["items"][0]["text"] = "Changed"
    pres = load(BARS)
    pres.slides[0].shapes[pres.slides[0].shapes.index(_diagram(pres))] = diagram
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "ruleList"
    assert [(i["text"], i["fmt"]) for i in again.sa["items"]][0] == (
        "Changed",
        {"sz": 18.0, "i": True},
    )


def test_one_block_holds_the_item_and_its_bullets(qapp) -> None:
    diagram = _diagram(load(BULLETS))
    assert _outline(diagram.sa["items"]) == [("A", [("B", [("C", [])])])]
    (block,) = diagram.kids
    assert (block.w, block.h) == pytest.approx((480, 288), abs=0.5)
    paras = block.text.paragraphs
    assert [(p.plain_text, p.level, p.props["bu"]["t"]) for p in paras] == [
        ("A", 0, "none"),
        ("B", 1, "char"),
        ("C", 2, "char"),
    ]
    assert block.text.anchor == "t" and {p.props["algn"] for p in paras} == {"l"}
    assert paras[0].runs[0].size == 65 and paras[1].runs[0].size == pytest.approx(50.7)
    assert 0 < paras[1].props["marL"] < paras[2].props["marL"]


@pytest.mark.parametrize("deck", [BARS, BULLETS])
def test_an_untouched_diagram_keeps_its_parts(deck) -> None:
    _before, _after, data = edited(deck)
    was, now = _diagram(load(deck)), _diagram(read_pptx(io.BytesIO(data)))
    assert (now.sa["layout"], _outline(now.sa["items"])) == (
        was.sa["layout"],
        _outline(was.sa["items"]),
    )


def test_an_edited_bullet_list_is_saved_with_its_levels(qapp) -> None:
    pres = load(BULLETS)
    diagram = _diagram(pres)
    diagram.sa["items"][0]["kids"][0]["text"] = "New"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "bulletList"
    assert _outline(again.sa["items"]) == [("A", [("New", [("C", [])])])]


def test_frames_grow_with_their_sub_items_and_stay_inside(qapp) -> None:
    items = [_item("a", _item("a1", _item("a2")), _item("a3")), _item("b"), _item("c")]
    shapes = SmartArtEngine().layout("ruleList", items, BOX)["shapes"]
    frames = [s for s in shapes if s["role"] == "child"]
    assert [ln["t"] for ln in frames[0]["text"]["lines"]] == ["a1", "a2", "a3"]
    assert frames[0]["h"] > 2 * frames[1]["h"] and "text" not in frames[1]
    for shape in shapes:
        assert shape["y"] >= BOX["y"] - 0.01
        assert shape["y"] + shape["h"] <= BOX["y"] + BOX["h"] + 0.01


def test_no_items_draw_nothing_and_the_gallery_is_as_before(qapp) -> None:
    for layout in ("ruleList", "bulletList"):
        assert SmartArtEngine().layout(layout, [], BOX)["shapes"] == []
        assert layout not in {entry["id"] for entry in LAYOUTS}


def test_only_the_outermost_direction_counts() -> None:
    ns = 'xmlns:d="http://schemas.openxmlformats.org/drawingml/2006/diagram"'
    param = '<d:alg type="lin"><d:param type="linDir" val="{}"/></d:alg>'
    inner = f"<d:layoutNode>{param.format('fromT')}</d:layoutNode>"
    for outer, expected in ((param.format("fromL"), "fromL"), ("", "")):
        xml = f"<d:layoutDef {ns}><d:layoutNode>{outer}{inner}</d:layoutNode></d:layoutDef>"
        assert linear_direction(ET.fromstring(xml)) == expected
    assert linear_direction(ET.fromstring(f"<d:layoutDef {ns}/>")) == ""
