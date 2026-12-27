# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1142: inherited sizes stay inherited, and ``anchorCtr`` centres vertical text."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.models.shape import PlaceholderInfo
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import NS, add_textbox, edited, load, part, save

DECK = "tdf151008_eaVertAnchor"


def _runs(pres):
    return [r for s in pres.slides[0].shapes for p in s.text.paragraphs for r in p.runs]


def _sizes(data: bytes, shape: int = 1) -> set[str | None]:
    sp = part(data).findall(".//p:sp", NS)[shape - 1]
    return {r.get("sz") for r in sp.iterfind(".//a:rPr", NS)}


def test_text_takes_the_size_of_the_presentation_defaults() -> None:
    # defaultTextStyle says 18 pt, the master's otherStyle 15.12; PowerPoint draws 18.
    assert {r.size for r in _runs(load(DECK))} == {18.0}


def test_no_size_is_written_where_the_file_had_none() -> None:
    before, after, _data = edited(DECK)
    for xml in (before, after):
        shapes = xml.findall(".//p:sp", NS)[:6]
        found = {r.get("sz") for s in shapes for r in s.iterfind(".//a:rPr", NS)}
        assert found == {None}


def test_a_size_the_person_sets_is_written() -> None:
    pres = load(DECK)
    for run in pres.slides[0].shapes[0].text.paragraphs[0].runs:
        run.size = 30.0
    assert _sizes(save(pres)) == {"3000", None}


def test_typing_keeps_the_size_inherited(qapp) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    shape.text = ShapeTextEditorItem(ShapeGraphicsItem(shape)).to_text_body()
    add_textbox(pres)
    assert _sizes(save(pres)) == {None}


def test_text_that_would_inherit_another_size_says_its_own() -> None:
    pres = load(DECK)
    first, second, third = pres.slides[0].shapes[:3]
    for para in first.text.paragraphs:
        para.level = 1
    second.placeholder = PlaceholderInfo(type="body", idx=1)
    third.text = TextBody.from_dict(third.text.to_dict())  # pasted from anywhere
    data = save(pres)
    assert [_sizes(data, n) for n in (1, 2, 3, 4)] == [{"1800"}, {"1800"}, {"1800"}, {None}]


def test_a_slide_on_another_layout_says_its_sizes() -> None:
    pres = load(DECK)
    pres.slides[0].layout = "another"
    assert _sizes(save(pres)) == {"1800"}


@pytest.mark.parametrize("row", [0, 1])
def test_anchor_ctr_centres_the_columns(qapp, row) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1320, 880)
    k = 1320 / pres.w
    for shape in pres.slides[0].shapes:
        centred = shape.text.anchor_ctr
        if centred != bool(row):
            continue
        top, bottom = max(0, round((shape.y - 60) * k)), round((shape.y + shape.h + 70) * k)
        left, right = round((shape.x - 40) * k), round((shape.x + shape.w + 40) * k)
        inked = [
            y
            for y in range(top, bottom)
            if any(image.pixelColor(x, y).lightness() < 90 for x in range(left, right))
        ]
        middle = (inked[0] + inked[-1]) / 2 / k
        if centred:
            assert middle == pytest.approx(shape.y + shape.h / 2, abs=2.5)
        else:
            assert inked[0] / k == pytest.approx(shape.y, abs=3.5)
