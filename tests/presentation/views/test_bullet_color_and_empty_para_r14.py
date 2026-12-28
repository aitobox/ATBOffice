# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1166: bullets keep their colour, and an empty paragraph shows none."""

from __future__ import annotations

import io

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.text import Paragraph, Run
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import (
    ShapeTextEditorItem,
    drawn_paragraph_prefixes,
)
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    load,
    part,
    save,
    with_parts,
)

DECK = "bulletColor"
RED = b'<a:buClr><a:srgbClr val="FF0000"/></a:buClr>'
MASTER = "ppt/slideMasters/slideMaster1.xml"


def _deck(own: bytes, level: bytes = b"", bullet: bool = True) -> Presentation:
    """The deck with ``own`` as the bullet colour, and ``level`` in the box's list style."""

    def slide(xml: bytes) -> bytes:
        xml = xml.replace(RED, own)
        if not bullet:
            start = xml.index(b"<a:buFont")
            first = xml[start : xml.index(b"</a:pPr>", start)]
            xml = xml.replace(first, b"")
            level_xml = level + first
        else:
            level_xml = level
        style = b"<a:lstStyle><a:lvl1pPr>" + level_xml + b"</a:lvl1pPr></a:lstStyle>"
        return xml.replace(b"<a:lstStyle/>", style)

    return read_pptx(io.BytesIO(with_parts(fixture(DECK), {SLIDE: slide})))


def _bullets(pres: Presentation) -> list[dict]:
    return [p.props["bu"] for p in pres.slides[0].shapes[0].text.paragraphs]


def _colours(pres: Presentation) -> list[str | None]:
    return [b.get("c") for b in _bullets(pres)]


def _reddish_rows(pres: Presentation) -> list[int]:
    width = 960
    image = render_slide_high_fidelity(pres.slides[0], pres, width, round(width * pres.h / pres.w))
    rows = []
    for y in range(image.height()):
        for x in range(150, 450):
            c = image.pixelColor(x, y)
            if c.red() > 200 and c.green() < 120 and c.blue() < 120:
                rows.append(y)
                break
    return rows


def _groups(rows: list[int]) -> int:
    return sum(1 for i, y in enumerate(rows) if i == 0 or y - rows[i - 1] > 4)


def test_the_colour_is_read_and_saved() -> None:
    assert _colours(load(DECK)) == ["#FF0000"] * 4
    before, after, data = edited(DECK)
    for tag in ("buClr", "buFont", "buChar"):
        was, now = (
            [ET.tostring(el) for el in root.findall(f".//a:pPr/a:{tag}", NS)]
            for root in (before, after)
        )
        assert was and now[: len(was)] == was  # the empty paragraph keeps its bullet too
    assert _colours(read_pptx(io.BytesIO(data))) == ["#FF0000"] * 4


def test_three_red_bullets_are_drawn(qapp) -> None:
    assert _groups(_reddish_rows(load(DECK))) == 3


def test_a_theme_colour_stays_a_theme_colour(qapp) -> None:
    pres = _deck(b'<a:buClr><a:schemeClr val="accent2"/></a:buClr>')
    assert _colours(pres)[0] == "accent2"
    add_textbox(pres)
    found = part(save(pres)).find(".//a:buClr/a:schemeClr", NS)
    assert found.get("val") == "accent2"


@pytest.mark.parametrize("bullet", [True, False])
def test_the_colour_of_the_list_style_is_inherited(bullet: bool) -> None:
    assert _colours(_deck(b"", RED, bullet)) == ["#FF0000"] * 4


def test_the_colour_of_the_paragraph_wins_over_an_inherited_bullet() -> None:
    blue = b'<a:buClr><a:srgbClr val="0000FF"/></a:buClr>'
    assert _colours(_deck(blue, RED, bullet=False)) == ["#0000FF"] * 4


def test_a_bullet_that_follows_the_text_does_not_inherit(qapp) -> None:
    pres = _deck(b"<a:buClrTx/>", RED)
    assert _colours(pres) == [None] * 4
    assert _reddish_rows(pres) == []
    add_textbox(pres)
    after = part(save(pres))
    assert len(after.findall(".//a:pPr/a:buClrTx", NS)) == 4
    assert after.find(".//a:buClr", NS) is None


def test_no_leftover_key_reaches_the_model() -> None:
    for pres in (load(DECK), _deck(b"<a:buClrTx/>", RED), _deck(b"", RED, False)):
        assert all("buClr" not in p.props for p in pres.slides[0].shapes[0].text.paragraphs)


def test_the_editor_keeps_the_colour(qapp) -> None:
    item = ShapeGraphicsItem(load(DECK).slides[0].shapes[0])
    before = [p.props["bu"]["c"] for p in item.model.text.paragraphs]
    editor = ShapeTextEditorItem(item)
    assert [p.props["bu"]["c"] for p in editor.to_text_body().paragraphs] == before


def test_an_empty_paragraph_shows_no_number_but_counts() -> None:
    def item(text: str) -> Paragraph:
        runs = [Run(text=text)] if text else []
        return Paragraph(level=0, props={"bu": {"t": "auto"}}, runs=runs)

    found = drawn_paragraph_prefixes([item("a"), item(""), item("b")])
    assert [prefix for _kind, prefix in found] == ["1.", "", "3."]
