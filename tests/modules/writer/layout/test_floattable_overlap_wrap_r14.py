# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text starts beside a floating table that another one pushed down (#1178)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import Page, paginate_document
from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem, reindex
from atboffice.modules.writer.models.table import create_simple_table

SAMPLE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__1b61d27bcd15__floattable-tbl-overlap.docx"
)


def _lines(page: Page) -> dict[str, tuple[float, float]]:
    """Page position of the lines of the body, by their text."""
    return {
        "".join(p.text for p in line.portions): (
            page.body_left + col.left + line.indent_left,
            page.body_top + col.top + frag.top + line.top,
        )
        for region in page.regions
        for col in region.columns
        for frag in col.fragments
        for line in frag.lines
    }


def _floating(x: int, y: int, *, anchor: str = "text", overlap: str | None = None) -> Table:
    table = create_simple_table(2, 1, width=120.0)
    table.tbl_pr.w, table.tbl_pr.w_type = 120.0, "dxa"
    table.tbl_pr.tblp = {
        "vertAnchor": anchor,
        "horzAnchor": "margin",
        "tblpX": str(x),
        "tblpY": str(y),
    }
    table.tbl_pr.overlap = overlap
    return table


def _page(second: Table) -> Page:
    doc = Document()
    doc.main.blocks = [
        _floating(0, 1),
        Paragraph(runs=[TextItem("one")]),
        second,
        Paragraph(runs=[TextItem("two")]),
    ]
    reindex(doc)
    (page,) = paginate_document(doc).pages
    return page


def test_sample_text_is_beside_both_tables() -> None:
    (page,) = paginate_document(read_docx(SAMPLE)).pages
    first, second = page.table_wrap_boxes
    lines = _lines(page)
    assert second.y >= first.y + first.h
    x, y = lines["After table1"]
    assert x < first.x and y == pytest.approx(first.y, abs=0.5)
    x, y = lines["After table2"]
    assert x >= second.x + second.w + 9.0
    assert second.y - 0.5 <= y < second.y + second.h / len(second.table.rows)


def test_text_follows_the_pushed_table() -> None:
    page = _page(_floating(0, 1, overlap="never"))
    _first, second = page.table_wrap_boxes
    lines = _lines(page)
    assert lines["one"][1] < second.y
    assert lines["two"][1] == pytest.approx(second.y, abs=0.5)
    assert lines["two"][0] >= second.x + second.w


@pytest.mark.parametrize(
    "second",
    [
        _floating(0, 1),  # may overlap
        _floating(4000, 1, overlap="never"),  # nothing in its way
        _floating(0, 2000, anchor="margin", overlap="never"),  # not anchored to text
    ],
)
def test_text_stays_where_it_was_when_the_table_is_not_pushed(second: Table) -> None:
    lines = _lines(_page(second))
    height = lines["two"][1] - lines["one"][1]
    assert 0 < height < 20.0


def test_table_on_the_page_that_is_pushed_leaves_the_text_alone() -> None:
    page = _page(_floating(0, 1, anchor="margin", overlap="never"))
    first, second = page.table_wrap_boxes
    assert second.y >= first.y + first.h
    lines = _lines(page)
    assert 0 < lines["two"][1] - lines["one"][1] < 20.0


def test_text_moves_as_far_as_the_table_not_to_its_top() -> None:
    first = _floating(0, 6000, anchor="page", overlap=None)
    second = _floating(0, 4000, overlap="never")  # 200 pt below its paragraph
    doc = Document()
    doc.main.blocks = [first, second, Paragraph(runs=[TextItem("two")])]
    reindex(doc)
    (page,) = paginate_document(doc).pages
    one, two = page.table_wrap_boxes
    assert two.y == pytest.approx(one.y + one.h)
    assert _lines(page)["two"][1] == pytest.approx(two.y - 200.0, abs=0.5)


def test_text_stays_on_the_page_when_the_pushed_table_does_not_fit() -> None:
    doc = Document()
    first = _floating(0, 13600, anchor="page")  # near the bottom margin
    doc.main.blocks = [
        first,
        *(Paragraph(runs=[TextItem(f"line {i}")]) for i in range(40)),
        _floating(0, 1, overlap="never"),
        Paragraph(runs=[TextItem("two")]),
    ]
    reindex(doc)
    pages = paginate_document(doc).pages
    assert "two" in _lines(pages[0])
