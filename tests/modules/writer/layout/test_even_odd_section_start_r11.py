# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A first section that starts on an even page starts on page 2 (#1110)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import Page, paginate_document
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.properties import PageNumberProperties, SectionProperties

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__a1f148f41b82__tdf135216_evenOddFooter.docx"


def _footer(page: Page) -> str:
    assert page.footer is not None
    return "".join(
        po.text for frag in page.footer.fragments for ln in frag.lines for po in ln.portions
    ).strip()


def _sections(*specs: tuple[str, int | None]) -> Document:
    """One page per ``(start type, first page number)``; left and right margins mirrored."""
    doc = Document()
    doc.settings["mirrorMargins"] = True
    props = [
        SectionProperties(sect_type=kind, ml=100.0, mr=50.0, pg_num=PageNumberProperties(start=n))
        for kind, n in specs
    ]
    doc.main.blocks = [
        Paragraph(runs=[TextItem(f"Section {i}")], sect=sect) for i, sect in enumerate(props[:-1])
    ]
    doc.main.blocks.append(Paragraph(runs=[TextItem("Last")]))
    doc.sect = props[-1]
    reindex(doc)
    return doc


def _pages(doc: Document) -> list[tuple[int, bool, bool]]:
    """Number, whether it is a left-hand page, and whether it is blank."""
    return [(p.page_number, p.body_left == 50.0, p.is_blank) for p in paginate_document(doc).pages]


def test_file_has_the_pages_and_footers_of_word() -> None:
    pages = paginate_document(read_docx(FIXTURE)).pages
    assert [p.page_number for p in pages] == [2, 3, 4, 5]
    assert not any(p.is_blank for p in pages)
    assert [_footer(p) for p in pages] == [
        "even page",
        "odd page - first footer",
        "even page",
        "odd page - first footer",
    ]


def test_numbering_goes_on_from_two() -> None:
    assert _pages(_sections(("evenPage", None), ("nextPage", None))) == [
        (2, True, False),
        (3, False, False),
    ]


@pytest.mark.parametrize("kind", ["nextPage", "oddPage", "continuous"])
def test_other_first_sections_start_on_page_one(kind: str) -> None:
    assert _pages(_sections((kind, None)))[0] == (1, False, False)


def test_an_odd_number_on_a_left_page_counts_as_even_at_the_next_break() -> None:
    """Page 1 is a left page, so the right page after it needs no blank one before it."""
    assert _pages(_sections(("evenPage", 1), ("oddPage", None), ("evenPage", None))) == [
        (1, True, False),
        (2, False, False),
        (3, True, False),
    ]


def test_a_number_a_later_section_states_sets_the_sides_again() -> None:
    assert _pages(_sections(("evenPage", 1), ("nextPage", 1), ("nextPage", None))) == [
        (1, True, False),
        (1, False, False),
        (2, True, False),
    ]


def test_an_edit_after_such_a_section_keeps_the_sides() -> None:
    doc = _sections(("evenPage", 1), ("nextPage", 1))
    doc.main.blocks += [Paragraph(runs=[TextItem(f"Line {i}")]) for i in range(150)]
    reindex(doc)
    before = paginate_document(doc)
    assert before.total_pages > 3
    para = doc.main.blocks[120]
    para.runs = [TextItem("Edited")]
    after = paginate_document(doc, prev_result=before, dirty_para_ids={para.id})
    fresh = paginate_document(doc)
    assert [(p.page_number, p.body_left) for p in after.pages] == [
        (p.page_number, p.body_left) for p in fresh.pages
    ]
