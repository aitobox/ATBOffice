# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1080: Office's Multidirectional Cycle has rounded boxes and arrows that point both ways."""

from __future__ import annotations

import io
import math
import zipfile

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine
from atboffice.modules.presentation.smartart.io import layout_xml
from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts import LAYOUTS, get_layout
from tests.presentation.pptx_r9_helpers import add_textbox, fixture, load, save

DECK = "smartart-multidirectional"
URN = "urn:microsoft.com/office/officeart/2005/8/layout/cycle7"
BOX = {"x": 10.0, "y": 20.0, "w": 480.0, "h": 320.0}


def _diagram(deck: str | bytes = DECK) -> Shape:
    pres = load(deck) if isinstance(deck, str) else read_pptx(io.BytesIO(deck))
    return next(s for s in pres.slides[0].shapes if s.is_diagram)


def _laid_out(count: int) -> tuple[list[dict], list[dict]]:
    items = [SmartArtItem(id=f"i{k}", text=chr(97 + k)) for k in range(count)]
    shapes = SmartArtEngine().layout("cycle7", items, BOX)["shapes"]
    return (
        [s for s in shapes if s["role"] == "node"],
        [s for s in shapes if s["role"] == "arrow"],
    )


def test_the_deck_shows_three_boxes_and_three_double_arrows(qapp) -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "cycle7"
    nodes = [k for k in diagram.kids if k.sa["role"] == "node"]
    arrows = [k for k in diagram.kids if k.sa["role"] == "arrow"]
    assert [n.text.plain_text for n in nodes] == ["a", "b", "c"]
    assert {n.geom for n in nodes} == {"roundRect"}
    assert [a.geom for a in arrows] == ["leftRightArrow"] * 3
    assert all(a.adj == {"adj1": 60000.0, "adj2": 50000.0} for a in arrows)


def test_the_nodes_stand_where_powerpoint_puts_them(qapp) -> None:
    diagram = _diagram()
    top, right, left = (k for k in diagram.kids if k.sa["role"] == "node")
    # Read off its window in #1080: "a" is 81 x 40 of 355 pixels for the 720 pt slide.
    scale = 720 / 355
    assert (top.w, top.h) == pytest.approx((81 * scale, 40 * scale), abs=3)
    assert top.y == pytest.approx(diagram.y, abs=0.1)
    assert right.y + right.h == pytest.approx(diagram.y + diagram.h, abs=0.1)
    assert right.y == pytest.approx(left.y) and right.x > left.x
    assert right.x - left.x - left.w == pytest.approx(0.65 * left.w, abs=0.1)


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 6, 8])
def test_any_number_of_steps_fits_the_box(count) -> None:
    nodes, arrows = _laid_out(count)
    assert len(nodes) == count
    assert len(arrows) == {1: 0, 2: 1}.get(count, count)
    for s in nodes:
        assert s["w"] == pytest.approx(2 * s["h"])
        assert BOX["x"] - 0.01 <= s["x"] and s["x"] + s["w"] <= BOX["x"] + BOX["w"] + 0.01
        assert BOX["y"] - 0.01 <= s["y"] and s["y"] + s["h"] <= BOX["y"] + BOX["h"] + 0.01
    for i, a in enumerate(nodes):
        for b in nodes[i + 1 :]:
            apart_x = abs(a["x"] - b["x"]) - a["w"]
            assert apart_x > -0.01 or abs(a["y"] - b["y"]) - a["h"] > -0.01
    assert len({round(a["w"], 6) for a in arrows}) <= 1


@pytest.mark.parametrize("count", [2, 3, 5])
def test_an_arrow_lies_between_its_two_steps(count) -> None:
    nodes, arrows = _laid_out(count)

    def centre(s: dict) -> tuple[float, float]:
        return s["x"] + s["w"] / 2, s["y"] + s["h"] / 2

    for i, arrow in enumerate(arrows):
        (x0, y0), (x1, y1) = centre(nodes[i]), centre(nodes[(i + 1) % count])
        assert centre(arrow) == pytest.approx(((x0 + x1) / 2, (y0 + y1) / 2))
        assert arrow["rot"] == pytest.approx(math.degrees(math.atan2(y1 - y0, x1 - x0)))
        # Its tips stay outside both nodes.
        a = math.radians(arrow["rot"])
        for sign, node in ((-1, nodes[i]), (1, nodes[(i + 1) % count])):
            cx, cy = centre(arrow)
            tip_x = cx + sign * math.cos(a) * arrow["w"] / 2
            tip_y = cy + sign * math.sin(a) * arrow["w"] / 2
            inside = (
                node["x"] < tip_x < node["x"] + node["w"]
                and node["y"] < tip_y < node["y"] + node["h"]
            )
            assert not inside


def test_only_this_cycle_changes() -> None:
    assert get_layout(URN.rsplit("/", 1)[-1])["id"] == "cycle7"
    # A layout Office files bring along; the gallery still offers the same ones.
    assert "cycle7" not in {lay["id"] for lay in LAYOUTS}
    from atboffice.modules.presentation.io.pptx_shape_parser import _normalize_smartart_layout

    for other in ("cycle1", "cycle2", "cycle5", "cycle8"):
        assert _normalize_smartart_layout(other, get_layout) == "cycle"


def test_the_diagram_parts_are_saved_as_they_were() -> None:
    pres = load(DECK)
    add_textbox(pres)
    data = save(pres)
    with zipfile.ZipFile(fixture(DECK)) as old, zipfile.ZipFile(io.BytesIO(data)) as new:
        parts = [n for n in old.namelist() if n.startswith("ppt/diagrams/")]
        assert len(parts) == 4
        for name in parts:
            assert new.read(name) == old.read(name)


def test_an_edited_diagram_stays_a_multidirectional_cycle(qapp) -> None:
    pres = load(DECK)
    diagram = next(s for s in pres.slides[0].shapes if s.is_diagram)
    diagram.sa["items"].append(SmartArtItem(id="new", text="d").to_dict())
    from atboffice.modules.presentation.smartart.engine import relayout

    relayout(diagram)
    assert 'layout/cycle7"' in layout_xml("cycle7")
    again = _diagram(save(pres))
    assert again.sa["layout"] == "cycle7"
    kinds = [k.geom for k in again.kids]
    assert (kinds.count("roundRect"), kinds.count("leftRightArrow")) == (4, 4)
