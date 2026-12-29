# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1253: a paragraph that says it has no bullet does not inherit one."""

from __future__ import annotations

import io

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.text_editor import (
    ShapeTextEditorItem,
    compute_paragraph_prefixes,
)
from tests.presentation.pptx_r9_helpers import NS, SLIDE, edited, load, save, with_parts

DECK = "NumberedList-12ab-ab-34"
BLANK = "Blank second level"
PREFIXES = ["1.", "2.", "a.", "b.", "", "a.", "b.", "3.", "4."]


def _list_body(pres) -> TextBody:
    (shape,) = [s for s in pres.slides[0].shapes if s.text and BLANK in s.text.plain_text]
    return shape.text


def _shown(body: TextBody) -> list[str]:
    return [prefix.strip() for _kind, prefix in compute_paragraph_prefixes(body.paragraphs)]


def test_the_list_is_numbered_as_in_powerpoint() -> None:
    assert _shown(_list_body(load(DECK)))[: len(PREFIXES)] == PREFIXES


def test_a_paragraph_that_says_nothing_still_inherits_its_bullet() -> None:
    pres = load(DECK)
    source = save(pres)
    changed = _without_bu_none(source)
    body = _list_body(read_pptx(io.BytesIO(changed)))
    index = next(i for i, p in enumerate(body.paragraphs) if BLANK in p.runs[0].text)
    assert body.paragraphs[index].props["bu"]["t"] == "char"


def _without_bu_none(data: bytes) -> bytes:
    return with_parts(data, {SLIDE: lambda xml: xml.replace(b"<a:buNone/>", b"")})


def test_no_bullet_is_saved_as_such() -> None:
    before, after, data = edited(DECK)
    for xml in (before, after):
        (blank,) = [p for p in xml.iterfind(".//a:p", NS) if "".join(p.itertext()) == BLANK]
        assert blank.find("a:pPr/a:buNone", NS) is not None
    assert _shown(_list_body(read_pptx(io.BytesIO(data))))[: len(PREFIXES)] == PREFIXES


def test_no_bullet_survives_editing_the_text(qapp) -> None:
    body = _list_body(load(DECK))
    item = ShapeGraphicsItem(Shape(id="list", type="text", w=600, h=300, text=body))
    after = ShapeTextEditorItem(item).to_text_body()
    assert _shown(after) == _shown(body)
    blank = next(p for p in after.paragraphs if BLANK in "".join(r.text for r in p.runs))
    assert blank.props["bu"] == {"t": "none"}
