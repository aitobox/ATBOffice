# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1121: an organization chart keeps its levels, its assistants and its lines."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.data_model import outline_tree
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.io import data_xml
from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.text_pane import SmartArtRowEdit
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import edited, fixture, load, names, save

DECK = "smartart-org-chart"
NS = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
BOX = {"x": 0.0, "y": 0.0, "w": 400.0, "h": 300.0}
MANAGER = "Manager\nSecond para"


def _diagram(pres) -> Shape:
    return next(s for s in pres.slides[0].shapes if s.is_diagram)


def _outline(items) -> list:
    return [(i["text"], bool(i.get("asst")), _outline(i.get("kids") or [])) for i in items]


FULL = [
    (MANAGER, False, [("Employee", False, []), ("Employee2", False, []), ("Assistant", True, [])]),
    ("Manager2", False, []),
]


def _item(text: str, *kids: SmartArtItem, asst: bool = False) -> SmartArtItem:
    return SmartArtItem(id=text, text=text, kids=list(kids), asst=asst)


def _boxes(items: list[SmartArtItem]) -> dict[str, dict]:
    shapes = SmartArtEngine().layout("orgChart", items, BOX)["shapes"]
    return {s["itemId"]: s for s in shapes if s["role"] == "node"}


def _model(points: str, links: str) -> ET.Element:
    return ET.fromstring(
        f'<dgm:dataModel xmlns:dgm="{NS}"><dgm:ptLst><dgm:pt modelId="d" type="doc"/>{points}'
        f"</dgm:ptLst><dgm:cxnLst>{links}</dgm:cxnLst></dgm:dataModel>"
    )


def _link(source: str, target: str, order: int = 0) -> str:
    ends = f'srcId="{source}" destId="{target}"'
    return f'<dgm:cxn modelId="{source}{target}" {ends} srcOrd="{order}"/>'


def test_the_deck_gives_its_levels_and_its_assistant() -> None:
    assert _outline(_diagram(load(DECK)).sa["items"]) == FULL


def test_the_boxes_stand_where_powerpoint_puts_them(qapp) -> None:
    diagram = _diagram(load(DECK))
    boxes = {k.text.plain_text: k for k in diagram.kids if k.sa["role"] == "node"}
    assert set(boxes) == {MANAGER, "Manager2", "Assistant", "Employee", "Employee2"}
    # Read off its window in #1121, where the 720 pt slide is 443 pixels wide.
    scale, x0, y0 = 720 / 443, 1051, 95
    for text, left, top in (
        (MANAGER, 1192, 164),
        ("Manager2", 1316, 164),
        ("Assistant", 1130, 236),
        ("Employee", 1130, 309),
        ("Employee2", 1254, 309),
    ):
        box = boxes[text]
        assert (box.x, box.y) == pytest.approx(((left - x0) * scale, (top - y0) * scale), abs=3)
        assert (box.w, box.h) == pytest.approx((101 * scale, 50 * scale), abs=3)


def test_lines_are_painted_between_the_boxes(qapp) -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    assert len([k for k in diagram.kids if k.sa["role"] == "conn"]) == 3
    image = render_slide_high_fidelity(pres.slides[0], pres, 1440, round(1440 * pres.h / pres.w))
    boxes = {k.text.plain_text: k for k in diagram.kids if k.sa["role"] == "node"}
    manager, helper = boxes[MANAGER], boxes["Assistant"]
    k = 1440 / pres.w

    def inked(x: float, y: float) -> bool:
        spots = (image.pixelColor(int(x * k) + d, int(y * k) + d) for d in range(-2, 3))
        return any(c.lightness() < 200 for c in spots)

    stem = manager.x + manager.w / 2
    assert inked(stem, manager.y + manager.h + 8)
    assert inked((helper.x + helper.w + stem) / 2, helper.y + helper.h / 2)
    assert not inked(stem + 20, helper.y + helper.h / 2)


def test_an_untouched_diagram_is_saved_with_its_own_parts() -> None:
    before, after, data = edited(DECK)
    assert names(fixture(DECK)) <= names(data)
    assert _outline(_diagram(read_pptx(io.BytesIO(data))).sa["items"]) == FULL


def test_an_edited_diagram_is_saved_with_its_levels(qapp) -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    diagram.sa["items"][1]["text"] = "Boss & Co"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert _outline(again.sa["items"]) == [FULL[0], ("Boss & Co", False, [])]


def test_making_a_box_an_assistant_is_a_change() -> None:
    from atboffice.modules.presentation.io.source_frames import content_key

    diagram = _diagram(load(DECK))
    was = content_key(diagram)
    diagram.sa["items"][0]["kids"][0]["asst"] = True
    assert content_key(diagram) != was


def test_items_keep_the_assistant_mark() -> None:
    item = _item("a", asst=True)
    assert SmartArtItem.from_dict(item.to_dict()).asst
    assert "asst" not in _item("b").to_dict()
    assert 'type="asst"' in data_xml({"layout": "orgChart", "items": [item.to_dict()]})


def test_the_text_pane_keeps_both_lines_of_a_box(qapp) -> None:
    field = SmartArtRowEdit("i", 0, None)
    field.setText(MANAGER)
    assert field.text() == MANAGER


def test_nodes_without_or_with_circular_connections_are_kept_once() -> None:
    points = "".join(f'<dgm:pt modelId="{k}"/>' for k in "abc")
    items = outline_tree(_model(points, _link("a", "b") + _link("b", "a") + _link("x", "c")))
    assert [(i["id"], [k["id"] for k in i["kids"]]) for i in items] == [("c", []), ("a", ["b"])]
    odd = _model(points, _link("d", "b", 1) + _link("d", "a", 0) + '<dgm:cxn srcOrd="?"/>')
    assert [i["id"] for i in outline_tree(odd)] == ["a", "b", "c"]


def test_a_very_deep_diagram_is_read_and_laid_out(qapp) -> None:
    points = "".join(f'<dgm:pt modelId="n{k}"/>' for k in range(3000))
    links = _link("d", "n0") + "".join(_link(f"n{k}", f"n{k + 1}") for k in range(2999))
    items = outline_tree(_model(points, links))
    nodes = [SmartArtItem.from_dict(item) for item in items]
    assert len(_boxes(nodes)) == 3000


def test_assistants_take_turns_beside_the_line(qapp) -> None:
    helpers = [_item(f"h{n}", asst=True) for n in range(3)]
    boxes = _boxes([_item("top", *helpers, _item("x"), _item("y"))])
    middle = boxes["top"]["x"] + boxes["top"]["w"] / 2
    assert boxes["h0"]["x"] + boxes["h0"]["w"] < middle < boxes["h1"]["x"]
    assert boxes["h0"]["y"] == boxes["h1"]["y"] < boxes["h2"]["y"] < boxes["x"]["y"]


def test_no_two_boxes_touch_and_all_are_inside(qapp) -> None:
    deep = _item("a", _item("a1", _item("p", asst=True), _item("a2"), _item("a3")), _item("b"))
    wide = _item("c", _item("c0", _item("q"), asst=True), *[_item(f"c{n}") for n in range(1, 5)])
    boxes = list(_boxes([deep, wide, _item("lone")]).values())
    assert len(boxes) == 14
    for box in boxes:
        assert box["x"] >= -0.01 and box["x"] + box["w"] <= BOX["w"] + 0.01
        assert box["y"] >= -0.01 and box["y"] + box["h"] <= BOX["h"] + 0.01
    for index, one in enumerate(boxes):
        for other in boxes[index + 1 :]:
            if abs(one["y"] - other["y"]) < 1:
                assert abs(one["x"] - other["x"]) >= one["w"] * 1.2


@pytest.mark.parametrize("rtl", [False, True])
def test_lines_end_at_their_boxes_in_both_directions(qapp, rtl) -> None:
    top = _item("top", _item("h", asst=True), _item("x"), _item("y"), _item("z"))
    sa = {"layout": "orgChart", "items": [top.to_dict()], "rtl": rtl}
    diagram = Shape(id="d", type="group", x=50, y=20, w=400, h=300, sa=sa)
    relayout(diagram)
    boxes = {k.sa["item"]: k for k in diagram.kids if k.sa["role"] == "node"}
    stem = boxes["top"].x + boxes["top"].w / 2
    assert (boxes["h"].x > stem) is rtl
    for line in (k for k in diagram.kids if k.sa["role"] == "conn"):
        (_m, x0, y0), *_rest, (_l, x1, y1) = line.custom_path["paths"][0]["cmds"]
        child = boxes[line.sa["item"]]
        assert (line.x + x0, line.y + y0) == pytest.approx((stem, boxes["top"].y + boxes["top"].h))
        if line.sa["item"] == "h":
            edge = child.x if rtl else child.x + child.w
            assert (line.x + x1, line.y + y1) == pytest.approx((edge, child.y + child.h / 2))
            assert line.cxn_end["idx"] == (1 if rtl else 3)
        else:
            assert (line.x + x1, line.y + y1) == pytest.approx((child.x + child.w / 2, child.y))
