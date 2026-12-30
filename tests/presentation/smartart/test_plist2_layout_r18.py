# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1280: a Picture Caption List without a usable drawing has its pictures and captions."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.palettes import tint_hex
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, fixture, load, part, save

DECK = "smartart-missing-bullet"


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def test_a_card_with_its_bullet_hangs_from_the_band() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "pList2"
    band, picture, card = diagram.kids
    assert [k.sa["role"] for k in diagram.kids] == ["band", "picture", "node"]
    assert (band.x, band.y, band.w) == pytest.approx((diagram.x, diagram.y, diagram.w))
    assert band.h == pytest.approx(0.45 * diagram.h)
    assert picture.w == card.w == pytest.approx(0.94 * diagram.w)
    assert picture.y > band.y and picture.y + picture.h < band.y + band.h
    assert card.y == pytest.approx(band.y + band.h)
    assert card.y + card.h == pytest.approx(diagram.y + diagram.h)
    assert card.adj == {"adj1": 0.0, "adj2": 10500.0}  # round at the bottom only


def test_the_heading_has_no_bullet_and_the_item_below_it_has() -> None:
    head, item = _diagram().kids[2].text.paragraphs
    assert (head.plain_text, item.plain_text) == ("Bullet no", "Bullet yes")
    assert (head.props["bu"]["t"], item.props["bu"]["t"]) == ("none", "char")
    assert head.props["algn"] == item.props["algn"] == "l"
    assert head.runs[0].bold and not item.runs[0].bold
    assert 36 <= head.runs[0].size <= 46  # PowerPoint has about 40
    assert item.runs[0].size == pytest.approx(0.78 * head.runs[0].size)


def test_the_colours_are_those_of_powerpoint(qapp) -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))

    def seen(x: float, y: float) -> str:
        at = image.pixelColor(round(diagram.x + x * diagram.w), round(diagram.y + y * diagram.h))
        return at.name().upper()

    assert seen(0.01, 0.2) == "#254153"  # tx2, the band's own colour, at 90 %
    assert seen(0.5, 0.2) == "#BCEAC5"
    assert seen(0.8, 0.8) == "#02D35F"


def test_the_diagram_is_saved_with_all_its_parts() -> None:
    _before, _after, data = edited(DECK)
    name = "ppt/diagrams/data1.xml"
    texts = [[t.text for t in part(src, name).iter("{*}t")] for src in (fixture(DECK), data)]
    assert texts[0] == texts[1]
    assert len(_diagram(read_pptx(io.BytesIO(data))).kids) == 3


def test_an_edited_list_is_one_when_it_is_read_again() -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    diagram.sa["items"][0]["text"] = "New"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "pList2"
    assert [i["text"] for i in again.sa["items"]] == ["New"]


@pytest.mark.parametrize("count", [0, 1, 3])
def test_each_item_has_a_picture_and_a_card(count: int) -> None:
    items = [{"id": f"n{i}", "text": f"N{i}"} for i in range(count)]
    box = {"x": 10.0, "y": 20.0, "w": 640.0, "h": 400.0}
    shapes = SmartArtEngine().layout("pList2", items, box)["shapes"]
    roles = [s["role"] for s in shapes]
    assert roles == (["band"] + ["picture", "node"] * count if count else [])
    assert all(10.0 <= s["x"] and s["x"] + s["w"] <= 650.01 for s in shapes)
    cards = [s for s in shapes if s["role"] == "node"]
    assert all(b["x"] - a["x"] == pytest.approx(1.1 * a["w"]) for a, b in zip(cards, cards[1:]))
    assert all(s["text"]["align"] == "ctr" for s in cards)  # there are no bullets


def test_a_tint_mixes_light_not_numbers() -> None:
    assert tint_hex("#02D35F", 0.5) == "#BCEAC5"
    assert tint_hex("#02D35F", 1.0) == "#02D35F"
