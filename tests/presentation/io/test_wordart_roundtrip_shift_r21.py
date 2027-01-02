# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1367: WordArt nobody edited is saved to the letter, and "Deflate" bends like PowerPoint's.

PowerPoint moved the letters of a saved deck although only defaults had been spelt out. That
can only be seen there, so these tests hold the markup to that of the file.
"""

from __future__ import annotations

import copy

import pytest

from atboffice.modules.presentation.io.source_text import kept_source_text
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, add_textbox, fixture, load, names, part, save

DECKS = ["tdf139618_ThemeColorTransparency", "ShapePlusImage"]


def _canonical(elem: ET.Element) -> str:
    return ET.tostring(elem, method="c14n", exclusive=True, with_tail=False).decode()


def _saved(pres):
    add_textbox(pres)
    data = save(pres)
    return data, part(data)


@pytest.mark.parametrize("deck", DECKS)
def test_untouched_wordart_is_saved_to_the_letter(qapp, deck: str) -> None:
    data, slide = _saved(load(deck))
    before, after = (s.find(".//p:sp/p:txBody", NS) for s in (part(fixture(deck)), slide))
    assert _canonical(after) == _canonical(before)
    assert names(fixture(deck)) <= names(data)


@pytest.mark.parametrize("deck", DECKS)
def test_shapes_keep_their_place_to_the_emu(qapp, deck: str) -> None:
    _data, slide = _saved(load(deck))
    before = part(fixture(deck)).findall(".//p:spPr/a:xfrm", NS)
    after = slide.findall(".//p:spPr/a:xfrm", NS)
    assert len(before) == 2
    assert [_canonical(x) for x in after[:2]] == [_canonical(x) for x in before]


def test_a_moved_shape_is_saved_where_it_is(qapp) -> None:
    pres = load("ShapePlusImage")
    pres.slides[0].shapes[0].x += 10.0
    _data, slide = _saved(pres)
    off = slide.find(".//p:spPr/a:xfrm/a:off", NS)
    assert int(off.get("x")) == pytest.approx(720000 + 127000, abs=64)


def test_edited_wordart_is_saved_as_edited(qapp) -> None:
    pres = load("ShapePlusImage")
    body = pres.slides[0].shapes[0].text
    body.paragraphs[0].runs[0].text = "New line"
    assert kept_source_text(body, "p:txBody") is None
    _data, slide = _saved(pres)
    texts = [t.text for t in slide.findall(".//p:sp", NS)[0].iter(f"{{{NS['a']}}}t")]
    assert texts == ["New line", "Text is left aligned", "Third line"]


def test_only_loaded_wordart_keeps_its_markup(qapp) -> None:
    wordart, plain = (s.text for s in load(DECKS[0]).slides[0].shapes[:2])
    assert kept_source_text(wordart, "p:txBody") and wordart.source is not None
    assert kept_source_text(wordart, "a:txBody") is None
    assert kept_source_text(copy.deepcopy(wordart), "p:txBody")
    assert plain.source is None
    assert TextBody.from_dict(wordart.to_dict()).source is None


def test_the_deflated_lines_lie_where_powerpoint_has_them(qapp) -> None:
    pres = load("ShapePlusImage")
    image = render_slide_high_fidelity(pres.slides[0], pres, 1415, round(1415 * pres.h / pres.w))

    def rows(cols: range) -> list[int]:
        return [
            y for y in range(100, 360) if any(image.pixelColor(x, y).lightness() < 90 for x in cols)
        ]

    everything = [
        x
        for x in range(100, 760)
        if any(image.pixelColor(x, y).lightness() < 90 for y in range(100, 360, 2))
    ]
    # In its picture the letters go from 119 to 707, and at their left end from 126 to 342.
    assert (min(everything), max(everything)) == (
        pytest.approx(119, abs=4),
        pytest.approx(707, abs=5),
    )
    left = rows(range(116, 150))
    assert (min(left), max(left)) == (pytest.approx(126, abs=9), pytest.approx(342, abs=9))
    # The feet of the first two lines are 85 apart: they keep the space between lines.
    gaps = [b for a, b in zip(left, left[1:]) if b - a > 15]
    assert len(gaps) == 2
