# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1144: boxes of an organization chart that hang in a column below theirs."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.data_model import outline_tree
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import load, save

DECK = "smartart-org-chart2"
NS = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
BOX = {"x": 0.0, "y": 0.0, "w": 500.0, "h": 400.0}


def _diagram(pres) -> Shape:
    return next(s for s in pres.slides[0].shapes if s.is_diagram)


def _item(text: str, *kids: SmartArtItem, branch: str = "", asst: bool = False) -> SmartArtItem:
    return SmartArtItem(id=text, text=text, kids=list(kids), branch=branch, asst=asst)


def _shapes(*items: SmartArtItem) -> tuple[dict[str, dict], dict[str, dict]]:
    shapes = SmartArtEngine().layout("orgChart", list(items), BOX)["shapes"]
    by_role = {
        role: {s["itemId"]: s for s in shapes if s["role"] == role} for role in ("node", "conn")
    }
    return by_role["node"], by_role["conn"]


def test_the_boxes_stand_where_powerpoint_puts_them(qapp) -> None:
    diagram = _diagram(load(DECK))
    boxes = {k.text.plain_text: k for k in diagram.kids if k.sa["role"] == "node"}
    # Read off its window in #1144, halved, where the 720 pt slide is 554 pixels wide.
    scale, x0, y0 = 720 / 554, 1302, 704
    for text, left, top in (
        ("A", 1541, 748),
        ("B1", 1449, 820),
        ("B2", 1633, 820),
        ("C1", 1388, 892),
        ("C2", 1510, 892),
        ("C3", 1658, 892),
        ("C4", 1658, 963),
        ("D1", 1535, 963),
        ("D2", 1535, 1035),
    ):
        box = boxes[text]
        assert (box.x, box.y) == pytest.approx(((left - x0) * scale, (top - y0) * scale), abs=4)


def test_the_line_runs_down_the_side_of_the_box(qapp) -> None:
    boxes, lines = _shapes(_item("a", _item("b", _item("c"), _item("d")), _item("e")))
    above = boxes["b"]
    for name in ("c", "d"):
        (x0, y0), (x1, y1), (x2, y2) = lines[name]["path"]
        assert x0 == x1 == pytest.approx(above["x"] + above["w"] * 0.1)
        assert y0 == pytest.approx(above["y"] + above["h"])
        assert y1 == y2 == pytest.approx(boxes[name]["y"] + boxes[name]["h"] / 2)
        assert x2 == pytest.approx(boxes[name]["x"]) and lines[name]["childSite"] == 1
    assert boxes["c"]["x"] == boxes["d"]["x"] and boxes["d"]["y"] > boxes["c"]["y"]


def test_rows_stay_rows_at_the_top_and_over_deeper_branches(qapp) -> None:
    boxes, _lines = _shapes(_item("a", _item("b"), _item("c")))
    assert boxes["b"]["y"] == boxes["c"]["y"]
    boxes, _lines = _shapes(_item("a", _item("b", _item("c", _item("x")), _item("d"))))
    assert boxes["c"]["y"] == boxes["d"]["y"]
    boxes, _lines = _shapes(_item("a", _item("b", _item("h", asst=True), _item("c"), _item("d"))))
    assert boxes["c"]["y"] == boxes["d"]["y"] > boxes["h"]["y"]


@pytest.mark.parametrize("branch", ["l", "r", "hang", "std"])
def test_a_box_can_ask_for_its_arrangement(qapp, branch) -> None:
    kids = [_item("b", _item("b1", _item("b2"))), _item("c"), _item("d")]
    boxes, lines = _shapes(_item("a", *kids, branch=branch))
    middle = {name: box["x"] + box["w"] / 2 for name, box in boxes.items()}
    rows = [boxes[name]["y"] for name in "bcd"]
    if branch == "std":
        assert len(set(rows)) == 1
    elif branch == "hang":
        assert rows[0] == rows[1] < rows[2] and middle["b"] < middle["a"] < middle["c"]
    else:
        assert rows == sorted(set(rows)) and boxes["b2"]["y"] < boxes["c"]["y"]
        assert (middle["c"] > middle["a"]) is (branch == "r")
        stem = lines["d"]["path"][0][0]
        for name in ("b", "b1", "b2", "c", "d"):
            left = boxes[name]["x"]
            assert left > stem if branch == "r" else left + boxes[name]["w"] < stem
    for one in boxes.values():
        assert -0.01 <= one["x"] and one["x"] + one["w"] <= BOX["w"] + 0.01
        for other in boxes.values():
            if one is not other and one["y"] == other["y"]:
                assert abs(one["x"] - other["x"]) >= one["w"] * 1.2


def _model(value: str) -> ET.Element:
    return ET.fromstring(
        f'<dgm:dataModel xmlns:dgm="{NS}"><dgm:ptLst><dgm:pt modelId="n"/>'
        '<dgm:pt modelId="p" type="pres"><dgm:prSet presAssocID="n" presName="hierRoot1">'
        f'<dgm:presLayoutVars><dgm:hierBranch val="{value}"/></dgm:presLayoutVars></dgm:prSet>'
        "</dgm:pt></dgm:ptLst></dgm:dataModel>"
    )


def test_the_arrangement_is_read_from_the_file() -> None:
    assert outline_tree(_model("l"))[0]["branch"] == "l"
    assert "branch" not in outline_tree(_model("init"))[0]
    assert "branch" not in outline_tree(_model("odd"))[0]


def test_an_edited_chart_keeps_its_arrangement(qapp) -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    diagram.sa["items"][0]["kids"][1]["branch"] = "l"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    kids = again.sa["items"][0]["kids"]
    assert [k.get("branch") for k in kids] == [None, "l"]
    assert SmartArtItem.from_dict(kids[1]).to_dict()["branch"] == "l"


def test_a_mirrored_chart_hangs_on_the_other_side(qapp) -> None:
    top = _item("a", _item("b", _item("c")), _item("e"))
    sa = {"layout": "orgChart", "items": [top.to_dict()], "rtl": True}
    diagram = Shape(id="d", type="group", x=0, y=0, w=500, h=400, sa=sa)
    relayout(diagram)
    boxes = {k.sa["item"]: k for k in diagram.kids if k.sa["role"] == "node"}
    assert boxes["c"].x < boxes["b"].x
    line = next(k for k in diagram.kids if k.sa == {"item": "c", "role": "conn"})
    assert line.cxn_end["idx"] == 3
