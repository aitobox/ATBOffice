# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1308: the blocks of a Continuous Block Process lie on one large arrow."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, fixture, load, names

DECK = "smartart-continuous-block-process"
BOX = {"x": 10.0, "y": 20.0, "w": 480.0, "h": 320.0}


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def test_the_arrow_is_behind_the_blocks_where_powerpoint_has_it() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "hProcess9"
    arrow, *blocks = diagram.kids
    assert arrow.geom == "rightArrow" and arrow.line.type == "none"
    assert (arrow.x, arrow.y, arrow.w, arrow.h) == pytest.approx((156, 110, 408, 320))
    assert [b.text.plain_text for b in blocks] == ["A", "B", "C"]
    assert [b.x for b in blocks] == pytest.approx([120, 288, 456])
    for block in blocks:
        assert (block.y, block.w, block.h) == pytest.approx((206, 144, 128))
        assert block.geom == "roundRect" and block.line.color == "#FFFFFF"
        assert block.text.paragraphs[0].runs[0].size == 65


def test_the_colours_are_those_of_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 720, 540)
    assert image.pixelColor(420, 160).getRgb()[:3] == (208, 216, 232)
    assert image.pixelColor(276, 270).getRgb()[:3] == (208, 216, 232)  # between two blocks
    assert image.pixelColor(150, 220).getRgb()[:3] == (79, 129, 189)
    assert image.pixelColor(130, 130).lightness() == 255  # no frame round the diagram


def test_the_saved_deck_keeps_every_part() -> None:
    _before, _after, data = edited(DECK)
    assert names(fixture(DECK)) <= names(data)
    assert _diagram(read_pptx(data)).sa["layout"] == "hProcess9"


@pytest.mark.parametrize("count", [1, 2, 3, 4, 8])
def test_the_blocks_share_the_row_evenly(count) -> None:
    items = [{"text": f"Item {i}"} for i in range(count)]
    shapes = SmartArtEngine().layout("hProcess9", items, BOX)["shapes"]
    _arrow, *blocks = shapes
    assert len(blocks) == count and len({round(b["w"], 6) for b in blocks}) == 1
    left, right = blocks[0]["x"] - 10.0, 490.0 - blocks[-1]["x"] - blocks[-1]["w"]
    assert left == pytest.approx(right) and left >= -0.01
    for one, other in zip(blocks, blocks[1:]):
        assert other["x"] - one["x"] - one["w"] == pytest.approx(one["w"] / 6)


def test_sub_items_are_bullets_in_their_block() -> None:
    items = [{"text": "Head", "kids": [{"text": "one"}, {"text": "two"}]}]
    _arrow, block = SmartArtEngine().layout("hProcess9", items, BOX)["shapes"]
    assert [(line["t"], line["lvl"]) for line in block["text"]["lines"]] == [
        ("Head", 0),
        ("one", 1),
        ("two", 1),
    ]
    assert SmartArtEngine().layout("hProcess9", [], BOX)["shapes"] == []
