# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1251: a Cycle Matrix without a drawing is laid out with its quarters and cards."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.layouts import get_layout
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, load, save

DECK = "smartart-cycle-matrix"
BOX = {"x": 100.0, "y": 50.0, "w": 480.0, "h": 320.0}


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def _texts(diagram: Shape, role: str) -> list[list[str]]:
    return [
        [p.plain_text for p in kid.text.paragraphs] if kid.text else []
        for kid in diagram.kids
        if kid.sa["role"] == role
    ]


def _center(shape: Shape) -> tuple[float, float]:
    return shape.x + shape.w / 2.0, shape.y + shape.h / 2.0


def _items(count: int, kids: int = 1) -> list[dict]:
    return [
        {"id": f"n{i}", "text": f"N{i}", "kids": [{"id": f"k{i}{j}"} for j in range(kids)]}
        for i in range(count)
    ]


def test_the_deck_has_four_quarters_four_cards_and_two_arrows() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "cycleMatrix"
    assert _texts(diagram, "node") == [["A1"], ["B1"], ["C1"], ["D1"]]
    assert _texts(diagram, "child") == [["A2"], ["B2"], ["C2-1", "C2-2", "C2-3", "C2-4"], ["D2"]]
    assert len(_texts(diagram, "arrow")) == 2
    bullets = [
        p.props["bu"]["t"]
        for k in diagram.kids
        if k.sa["role"] == "child"
        for p in k.text.paragraphs
    ]
    assert bullets == ["char"] * 7


def test_the_quarters_go_round_clockwise_over_their_cards() -> None:
    diagram = _diagram()
    mid_x, mid_y = _center(diagram)
    wanted = [(True, True), (False, True), (False, False), (True, False)]  # left, top
    for role in ("node", "child"):
        found = [_center(k) for k in diagram.kids if k.sa["role"] == role]
        assert [(x < mid_x, y < mid_y) for x, y in found] == wanted
    roles = [kid.sa["role"] for kid in diagram.kids]
    assert roles == ["child"] * 4 + ["node"] * 4 + ["arrow"] * 2  # the later are on top


def test_the_sizes_are_those_of_powerpoint() -> None:
    diagram = _diagram()
    nodes = [k for k in diagram.kids if k.sa["role"] == "node"]
    cards = [k for k in diagram.kids if k.sa["role"] == "child"]
    assert nodes[0].w == pytest.approx(0.433 * diagram.h, abs=0.5)
    assert cards[0].w == pytest.approx(0.38 * 1.3 * diagram.h, abs=0.5)
    assert cards[0].h == pytest.approx(0.32 * diagram.h, abs=0.5)
    assert 38 <= nodes[0].text.paragraphs[0].runs[0].size <= 44  # PowerPoint has 40 or 41
    assert 11 <= cards[0].text.paragraphs[0].runs[0].size <= 13  # and 12


def test_a_node_keeps_the_colours_of_its_own(qapp) -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    nodes = [k for k in diagram.kids if k.sa["role"] == "node"]
    cards = [k for k in diagram.kids if k.sa["role"] == "child"]
    assert nodes[1].fill.color == cards[1].line.color == "accent6"
    assert nodes[0].fill.color != "accent6" and cards[0].line.color != "accent6"
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))
    for index, name in enumerate(("#4F81BD", "#F79646", "#4F81BD", "#4F81BD")):
        node = nodes[index]
        # Beside the text, where the disc is widest.
        x = node.x + node.w * (0.35 if index in (0, 3) else 0.65)
        y = node.y + node.h * (0.93 if index < 2 else 0.07)
        assert image.pixelColor(round(x), round(y)).name().upper() == name


def test_the_diagram_is_saved_with_all_its_parts() -> None:
    _before, _after, data = edited(DECK)
    again = _diagram(read_pptx(io.BytesIO(data)))
    assert _texts(again, "child") == _texts(_diagram(), "child")


def test_an_edited_diagram_is_a_cycle_matrix_when_it_is_read_again() -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    diagram.sa["items"][0]["text"] = "New"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "cycleMatrix"
    assert _texts(again, "node")[0] == ["New"]
    assert _texts(again, "child")[2] == ["C2-1", "C2-2", "C2-3", "C2-4"]


@pytest.mark.parametrize(
    ("count", "kids", "nodes", "cards"),
    [(0, 0, 0, 0), (1, 1, 4, 1), (3, 0, 4, 0), (4, 2, 4, 4), (6, 1, 4, 4)],
)
def test_other_numbers_of_items(count, kids, nodes, cards) -> None:
    shapes = SmartArtEngine().layout("cycleMatrix", _items(count, kids), BOX)["shapes"]
    roles = [s["role"] for s in shapes]
    assert (roles.count("node"), roles.count("child")) == (nodes, cards)
    for s in shapes:
        assert BOX["x"] <= s["x"] and s["x"] + s["w"] <= BOX["x"] + BOX["w"]
        assert BOX["y"] <= s["y"] and s["y"] + s["h"] <= BOX["y"] + BOX["h"]


def test_deeper_items_are_bullets_too() -> None:
    items = _items(1)
    items[0]["kids"][0].update(text="one", kids=[{"id": "deep", "text": "two"}])
    shapes = SmartArtEngine().layout("cycleMatrix", items, BOX)["shapes"]
    lines = next(s for s in shapes if s["role"] == "child")["text"]["lines"]
    assert [(ln["t"], ln["lvl"]) for ln in lines] == [("one", 1), ("two", 2)]


def test_right_to_left_starts_at_the_top_right() -> None:
    diagram = Shape(
        id="d", type="group", sa={"layout": "cycleMatrix", "items": _items(4), "rtl": True}, **BOX
    )
    relayout(diagram)
    first = next(k for k in diagram.kids if k.sa["item"] == "n0" and k.sa["role"] == "node")
    assert _center(first)[0] > _center(diagram)[0]
    for kid in diagram.kids:
        if kid.poly:  # its points move along with its box and are not flipped once more
            xs = [x for x, _y in kid.poly]
            assert (min(xs), max(xs)) == pytest.approx((kid.x, kid.x + kid.w))
            assert not kid.flip_h


def test_it_is_known_but_not_offered_as_a_cycle() -> None:
    assert get_layout("cycleMatrix")["name"] == "Cycle Matrix"
    assert get_layout("cycle")["name"] == "Basic Cycle"
