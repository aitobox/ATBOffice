# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1363: a Vertical Bracket List is an item, a brace and a card with its bullets."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, fixture, load, names, save

DECK = "vertical-bracket-list"
BOX = {"x": 10.0, "y": 20.0, "w": 600.0, "h": 400.0}
SCALE = 1108 / 720  # of PowerPoint's picture, in pixels for each point


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def _layout(items: list[dict], box: dict | None = None) -> list[dict]:
    return SmartArtEngine().layout("BracketList+Icon", items, box or BOX)["shapes"]


def _item(name: str, *kids: str) -> dict:
    return {"id": name, "text": name, "kids": [{"id": f"{name}{k}", "text": k} for k in kids]}


def test_the_parts_stand_where_powerpoint_has_them() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "BracketList+Icon"
    label, brace, card = diagram.kids
    assert (label.text.plain_text, brace.geom, card.text.plain_text) == ("1", "leftBrace", "A")
    assert brace.x * SCALE == pytest.approx(368, abs=3)
    assert (brace.x + brace.w) * SCALE == pytest.approx(406, abs=3)
    assert card.x * SCALE == pytest.approx(422, abs=3)
    assert (card.x + card.w) * SCALE == pytest.approx(921, abs=3)
    for shape in diagram.kids:
        assert shape.y * SCALE == pytest.approx(332, abs=3)
        assert shape.h * SCALE == pytest.approx(168, abs=3)
    runs = [p.runs[0] for shape in (label, card) for p in shape.text.paragraphs]
    assert [run.size for run in runs] == [65.0, 65.0]
    assert card.text.paragraphs[0].props["bu"]["t"] == "char"


def test_the_colours_are_those_of_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1108, 831)
    assert image.pixelColor(800, 416).getRgb()[:3] == pytest.approx((0x4F, 0x81, 0xBD), abs=1)
    bullet = image.pixelColor(478, 412).getRgb()[:3]
    assert min(bullet) > 240
    brace = [image.pixelColor(x, 370) for x in range(380, 395)]
    assert min(c.lightness() for c in brace) < 120
    label = [image.pixelColor(x, 416).lightness() for x in range(270, 310)]
    assert min(label) < 20


def test_rows_share_one_size_of_text_and_fit_the_frame() -> None:
    items = [_item("First", "one", "two", "three"), _item("Second"), _item("Third", "x" * 30)]
    shapes = _layout(items)
    assert len({s["fontSize"] for s in shapes if "text" in s}) == 1
    assert min(s["y"] for s in shapes) >= BOX["y"] - 1e-6
    assert max(s["y"] + s["h"] for s in shapes) <= BOX["y"] + BOX["h"] + 1e-6
    labels = [s for s in shapes if s["role"] == "node"]
    for above, below in zip(labels, labels[1:]):
        assert above["y"] + above["h"] < below["y"]


def test_an_item_without_sub_items_has_no_card() -> None:
    assert [s["role"] for s in _layout([_item("A")])] == ["node", "brace"]
    assert _layout([]) == []


def test_text_that_cannot_fit_still_has_a_place() -> None:
    shapes = _layout([_item("W" * 200, "b")] * 3, {"x": 0.0, "y": 0.0, "w": 60.0, "h": 30.0})
    assert len(shapes) == 9 and all(s["h"] > 0 for s in shapes)


def test_a_mirrored_list_has_its_brace_on_the_other_side() -> None:
    diagram = _diagram()
    diagram.sa["rtl"] = True
    relayout(diagram)
    label, brace, card = diagram.kids
    assert card.x < brace.x < label.x and brace.flip_h


def test_the_diagram_is_saved_with_all_its_parts() -> None:
    _before, _after, data = edited(DECK)
    assert names(fixture(DECK)) <= names(data)


def test_an_edited_list_is_one_when_it_is_read_again() -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    diagram.sa["items"][0]["text"] = "New"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "BracketList+Icon"
    assert [kid.text.plain_text for kid in again.kids if kid.text] == ["New", "A"]
