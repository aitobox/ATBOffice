# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1307: an Accent Process shows its sub-items on cards that overlap their steps."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.layouts import LAYOUTS
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, fixture, load, names

DECK = "smartart-accent-process"
BOX = {"x": 10.0, "y": 20.0, "w": 480.0, "h": 320.0}


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def _shapes(items, box=BOX) -> list[dict]:
    return SmartArtEngine().layout("process3", items, box)["shapes"]


def test_steps_cards_and_arrow_stand_where_powerpoint_has_them() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "process3"
    first, card, arrow, second, _card2 = diagram.kids
    roles = [k.sa["role"] for k in diagram.kids]
    assert roles == ["node", "child", "arrow", "node", "child"]
    # Measured on PowerPoint 2010's picture, in points on the slide.
    for shape, box in (
        (first, (120.0, 159, 170.7, 114)),
        (card, (155.0, 227, 170.7, 155)),
        (arrow, (317, 173, 54.6, 42)),
        (second, (394.3, 159, 170.7, 114)),
    ):
        assert (shape.x, shape.y, shape.w, shape.h) == pytest.approx(box, abs=4)
    assert (first.geom, card.geom, arrow.geom) == ("roundRect", "roundRect", "rightArrow")


def test_the_texts_are_level_with_their_outline_and_unspaced() -> None:
    texts = [k.text.plain_text for k in _diagram().kids if k.text]
    assert texts == ["a", "b", "cc", "d"]
    step, card = _diagram().kids[:2]
    assert step.text.paragraphs[0].props["algn"] == card.text.paragraphs[0].props["algn"] == "l"
    assert card.text.paragraphs[0].props["bu"]["t"] == "char"
    assert step.text.paragraphs[0].runs[0].size == pytest.approx(34, abs=2)
    assert card.text.paragraphs[0].runs[0].size == step.text.paragraphs[0].runs[0].size


def test_the_colours_are_those_of_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1440, 1080)

    def seen(x: float, y: float) -> tuple[int, ...]:
        return image.pixelColor(round(2 * x), round(2 * y)).getRgb()[:3]

    assert seen(260, 180) == (79, 129, 189)
    assert seen(260, 250) == pytest.approx((238, 243, 249), abs=2)  # the step through the card
    assert seen(260, 330) == (255, 255, 255)
    assert seen(330, 194) == pytest.approx((178, 193, 219), abs=2)


def test_the_saved_deck_keeps_every_part() -> None:
    before, after, data = edited(DECK)
    assert names(fixture(DECK)) <= names(data)
    again = _diagram(read_pptx(data))
    assert again.sa["layout"] == "process3" and len(again.kids) == 5


def test_right_to_left_mirrors_the_diagram() -> None:
    diagram = _diagram()
    diagram.sa["rtl"] = True
    relayout(diagram)
    first, card, arrow, second, _card2 = diagram.kids
    assert first.x > second.x and card.x < first.x and arrow.flip_h


@pytest.mark.parametrize("count", [1, 2, 5, 9])
@pytest.mark.parametrize("kids", [0, 1, 6])
def test_any_outline_stays_in_the_frame(count, kids) -> None:
    items = [
        {"text": f"Step number {i}", "kids": [{"text": "a longer remark"}] * kids}
        for i in range(count)
    ]
    for shape in _shapes(items):
        assert shape["x"] >= BOX["x"] - 0.01 and shape["y"] >= BOX["y"] - 0.01
        assert shape["x"] + shape["w"] <= BOX["x"] + BOX["w"] + 0.01
        assert shape["y"] + shape["h"] <= BOX["y"] + BOX["h"] + 0.01


def test_a_flat_frame_and_a_long_word_still_give_a_diagram() -> None:
    word = [{"text": "x" * 400, "kids": [{"text": "y" * 400}]}] * 3
    assert len(_shapes(word)) == 8
    for shape in _shapes(word, {**BOX, "h": 12.0}):
        assert shape["h"] > 0 and shape["y"] + shape["h"] <= BOX["y"] + 12.01
    assert _shapes([]) == []


def test_the_gallery_and_the_basic_process_are_as_before() -> None:
    assert "process3" not in {layout["id"] for layout in LAYOUTS}
    items = [{"text": "a"}, {"text": "b"}]
    shapes = SmartArtEngine().layout("process", items, BOX)["shapes"]
    assert [s["role"] for s in shapes] == ["node", "arrow", "node"]


@pytest.mark.parametrize(
    ("texts", "box"),
    [
        (["Responsibilities"] * 3, (600.0, 400.0)),
        (["Internationalization strategy"] * 3, (600.0, 400.0)),
        (["A rather long description of this step"] * 5, (600.0, 400.0)),
        (["Plan"], (600.0, 200.0)),
        (["Plan"], (480.0, 192.0)),
    ],
)
def test_the_card_lies_on_its_step_whatever_the_text(texts, box) -> None:
    items = [{"text": text, "kids": [{"text": "why"}]} for text in texts]
    shapes = _shapes(items, {"x": 0.0, "y": 0.0, "w": box[0], "h": box[1]})
    for step, card in zip(shapes, shapes[1:]):
        if (step["role"], card["role"]) == ("node", "child"):
            assert step["y"] + step["h"] >= card["y"] + 0.2 * step["h"]
    if len(texts) == 1:
        assert shapes[0]["fontSize"] >= 20
