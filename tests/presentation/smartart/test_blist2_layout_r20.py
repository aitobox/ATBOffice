# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1328: Picture Accent Blocks without a usable drawing are cards in rows, in order."""

from __future__ import annotations

import io

import pytest

from atboffice.drawing.diagram_layouts import picture_accent_parts
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.smartart.engine import relayout
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import edited, fixture, load, names, part, save

DECK = "smartart-snake-rows"


def _diagram(pres=None) -> Shape:
    (shape,) = [s for s in (pres or load(DECK)).slides[0].shapes if s.sa]
    return shape


def _kids(diagram: Shape, role: str) -> list[Shape]:
    return [k for k in diagram.kids if k.sa["role"] == role]


def test_the_blocks_stand_in_two_rows_in_the_order_of_the_outline() -> None:
    diagram = _diagram()
    assert diagram.sa["layout"] == "bList2"
    bars, cards = _kids(diagram, "node"), _kids(diagram, "child")
    assert [b.text.plain_text for b in bars] == [f"Parent {i}" for i in range(1, 7)]
    assert [c.text.plain_text for c in cards] == [f"Child {i}" for i in range(1, 7)]
    assert len(_kids(diagram, "picture")) == 6
    assert bars[0].y == bars[1].y == bars[2].y < bars[3].y == bars[4].y == bars[5].y
    assert bars[0].x == bars[3].x < bars[1].x == bars[4].x < bars[2].x == bars[5].x


def test_the_places_are_those_of_powerpoint() -> None:
    diagram = _diagram()
    card, bar, disc = diagram.kids[:3]
    # Measured in the picture of PowerPoint 2010, which has 1.625 pixels to a point.
    assert (card.x, card.y) == pytest.approx((228.3, 109.5), abs=1.0)
    assert (card.w, card.h) == pytest.approx((147.4, 109.8), abs=1.0)
    assert (bar.y, bar.h) == pytest.approx((219.4, 47.7), abs=1.0)
    assert (disc.x, disc.w) == pytest.approx((336.0, 52.0), abs=1.0)
    assert disc.geom == "ellipse" and card.geom == "round2SameRect"


def test_the_text_looks_as_the_file_says() -> None:
    diagram = _diagram()
    (child,) = _kids(diagram, "child")[0].text.paragraphs
    (parent,) = _kids(diagram, "node")[0].text.paragraphs
    assert child.props["bu"]["t"] == "char" and child.runs[0].size == 16.0
    assert parent.props["bu"]["t"] == "none"
    assert (parent.runs[0].size, parent.runs[0].bold) == (11.0, True)
    assert parent.runs[0].color.upper() == "#FFFFFF"


def test_the_colours_are_those_of_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, 540)
    card, bar, disc = _diagram(pres).kids[:3]

    def seen(x: float, y: float) -> str:
        return image.pixelColor(round(x), round(y)).name().upper()

    assert seen(card.x + 80, card.y + 70) == "#FFFFFF"
    assert seen(bar.x + 80, bar.y + 10) == "#A5A5A5"
    assert seen(disc.x + 45, disc.y + 40) == "#E4E4E4"


@pytest.mark.parametrize(("count", "rows"), [(0, 0), (1, 1), (2, 1), (5, 2), (12, 3)])
def test_any_number_of_blocks_stays_in_the_frame(count: int, rows: int) -> None:
    parts = picture_accent_parts(count, 640.0, 360.0)
    assert len(parts) == 3 * count
    assert len({round(p.y, 3) for p in parts if p.kind == "node"}) == rows
    for p in parts:
        assert p.x >= -0.01 and p.x + p.w <= 640.01
        assert p.y >= -0.01 and p.y + p.h <= 360.01


def test_the_last_row_is_centred() -> None:
    bars = [p for p in picture_accent_parts(5, 640.0, 360.0) if p.kind == "node"]
    # Three above two: the lower ones stand below the gaps.
    assert bars[3].x == pytest.approx((bars[0].x + bars[1].x) / 2.0)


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
    assert again.sa["layout"] == "bList2"
    assert [i["text"] for i in again.sa["items"]][:2] == ["New", "Parent 2"]
    assert again.sa["items"][0]["kids"][0]["text"] == "Child 1"
