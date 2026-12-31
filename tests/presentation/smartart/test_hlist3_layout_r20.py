# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1329: a Table List without a usable drawing is a bar over cells side by side."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import SmartArtEngine, relayout
from atboffice.modules.presentation.smartart.palettes import shade_hex
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, fixture, load, names, part, save

DECK = "table-list"
BOX = {"x": 10.0, "y": 20.0, "w": 600.0, "h": 400.0}


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def _layout(items: list[dict]) -> list[dict]:
    return SmartArtEngine().layout("hList3", items, BOX)["shapes"]


def test_the_bar_is_as_wide_as_the_cells_below_it() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "hList3"
    roof, first, second, base = diagram.kids
    assert [k.text.plain_text for k in (roof, first, second)] == ["Parent", "Child 1", "Child 2"]
    assert roof.w == base.w == pytest.approx(diagram.w)
    assert first.w == second.w == pytest.approx(diagram.w / 2.0)
    assert second.x == pytest.approx(first.x + first.w)
    assert roof.h == pytest.approx(0.3 * diagram.h)
    assert first.y == second.y == pytest.approx(roof.y + roof.h)
    assert base.y == pytest.approx(first.y + first.h)
    assert base.y + base.h == pytest.approx(diagram.y + diagram.h)
    assert base.h == pytest.approx(0.07 * diagram.h)
    assert not base.text


def test_the_colours_are_those_of_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w), round(pres.h))
    diagram = _diagram(pres)

    def seen(x: float, y: float) -> tuple[int, ...]:
        at = image.pixelColor(round(diagram.x + x * diagram.w), round(diagram.y + y * diagram.h))
        return at.getRgb()[:3]

    dark, light = (0x47, 0x74, 0xAB), (0x4F, 0x81, 0xBD)
    assert seen(0.05, 0.05) == pytest.approx(dark, abs=1)
    assert seen(0.05, 0.96) == pytest.approx(dark, abs=1)
    assert seen(0.05, 0.4) == seen(0.95, 0.4) == pytest.approx(light, abs=1)
    assert min(seen(0.5, 0.6)) > 200  # the white line between the cells


def test_sub_items_of_a_cell_are_its_bullets() -> None:
    kids = [{"id": "b", "text": "B", "kids": [{"id": "c", "text": "C"}]}, {"id": "d", "text": "D"}]
    _roof, cell, other, _base = _layout([{"id": "a", "text": "A", "kids": kids}])
    assert [(line["t"], line["lvl"]) for line in cell["text"]["lines"]] == [("B", 0), ("C", 1)]
    assert other["text"]["align"] == "ctr"


def test_an_item_without_sub_items_has_an_empty_cell() -> None:
    roof, cell, base = _layout([{"id": "a", "text": "A"}])
    assert roof["text"]["lines"][0]["t"] == "A"
    assert "text" not in cell and cell["w"] == base["w"] == 600.0
    assert _layout([]) == []


def test_the_diagram_is_saved_with_all_its_parts() -> None:
    _before, _after, data = edited(DECK)
    name = "ppt/diagrams/data1.xml"
    texts = [[t.text for t in part(src, name).iter("{*}t")] for src in (fixture(DECK), data)]
    assert texts[0] == texts[1]
    assert names(fixture(DECK)) <= names(data)


def test_an_edited_list_is_one_when_it_is_read_again() -> None:
    pres = load(DECK)
    diagram = _diagram(pres)
    diagram.sa["items"][0]["text"] = "New"
    relayout(diagram)
    again = _diagram(read_pptx(io.BytesIO(save(pres))))
    assert again.sa["layout"] == "hList3"
    assert [k["text"] for k in again.sa["items"][0]["kids"]] == ["Child 1", "Child 2"]


def test_a_shade_darkens_light_not_numbers() -> None:
    assert shade_hex("#4F81BD", 0.8) == "#4774AB"
    assert shade_hex("#4F81BD", 1.0) == "#4F81BD"
