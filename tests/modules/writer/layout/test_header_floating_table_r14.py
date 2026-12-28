# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Floating tables (w:tblpPr) in headers and footers are where they say (#1177)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import Page, paginate_document
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    Story,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.table import create_simple_table

SAMPLE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__03a67359f6e8__floating-table-header.docx"
)


def _table(tblp: dict[str, str] | None, rows: int = 4, width: float = 100.0) -> Table:
    table = create_simple_table(rows, 1, width=width)
    table.tbl_pr.tblp = tblp
    table.tbl_pr.w, table.tbl_pr.w_type = width, "dxa"
    return table


def _doc(kind: str, *blocks: Any, body: int = 3) -> Document:
    doc = Document()
    doc.hf["x"] = Story(blocks=list(blocks))
    doc.sect.refs["hdr" if kind == "header" else "ftr"]["default"] = "x"
    doc.main.blocks = [Paragraph(runs=[TextItem("body")]) for _ in range(body)]
    reindex(doc)
    return doc


def _hf_table(page: Page, kind: str = "header") -> tuple[float, float]:
    """Page position of the table in the header or footer, as it is painted."""
    hf = getattr(page, kind)
    frag = next(f for f in hf.fragments if f.table_layout is not None)
    return page.body_left + frag.table_layout.x, hf.y + frag.top


def _body_lines(page: Page) -> list[tuple[float, float, str]]:
    return [
        (
            page.body_left + col.left + line.indent_left,
            page.body_top + col.top + frag.top + line.top,
            "".join(p.text for p in line.portions),
        )
        for region in page.regions
        for col in region.columns
        for frag in col.fragments
        for line in frag.lines
    ]


def test_sample_keeps_the_body_on_the_first_page() -> None:
    doc = read_docx(SAMPLE)
    (page,) = paginate_document(doc).pages
    assert _hf_table(page) == pytest.approx((311.35, 0.05), abs=0.01)
    lines = _body_lines(page)
    assert [text for _x, _y, text in lines] == ["B", "B", "B"]
    assert lines[-1][1] < page.height - page.body_bottom_gap

    # Only the two empty paragraphs of the header count for its height, as without the table.
    story = page.header.story
    story.blocks = [b for b in story.blocks if isinstance(b, Paragraph)]
    reindex(doc)
    (bare,) = paginate_document(doc).pages
    assert page.body_top == pytest.approx(bare.body_top)


def test_page_anchored_table_leaves_the_top_margin_alone() -> None:
    tblp = {"vertAnchor": "page", "horzAnchor": "page", "tblpX": "4000", "tblpY": "1"}
    doc = _doc("header", _table(tblp), Paragraph())
    (page,) = paginate_document(doc).pages
    assert page.body_top == pytest.approx(doc.sect.mt)
    assert _hf_table(page) == pytest.approx((200.0, 0.05))


@pytest.mark.parametrize("kind", ["header", "footer"])
def test_inline_table_still_makes_room(kind: str) -> None:
    (page,) = paginate_document(_doc(kind, _table(None, rows=9), Paragraph())).pages
    hf = getattr(page, kind)
    frag = hf.fragments[0]
    assert frag.top == 0.0 and frag.table_layout.x == 0.0
    assert hf.fragments[1].top >= frag.height
    assert hf.height > frag.height
    assert not hf.float_boxes
    room = page.body_top if kind == "header" else page.body_bottom_gap
    edge = page.section.hdr if kind == "header" else page.section.ftr
    assert room == pytest.approx(edge + hf.height)


def test_header_text_goes_below_a_table_as_wide_as_the_text() -> None:
    doc = _doc("header", _table({"vertAnchor": "text", "tblpY": "1"}, rows=9), Paragraph())
    doc.sect.pg_w = doc.sect.ml + doc.sect.mr + 105.0
    page = paginate_document(doc).pages[0]
    table = next(f for f in page.header.fragments if f.table_layout is not None)
    assert page.header.height > table.top + table.height
    assert page.body_top >= page.header.y + table.top + table.height


def test_body_text_is_set_around_a_table_that_reaches_into_it() -> None:
    tblp = {"vertAnchor": "page", "horzAnchor": "margin", "tblpX": "0", "tblpY": "1000"}
    (page,) = paginate_document(_doc("header", _table(tblp, rows=8), Paragraph())).pages
    x, y = _hf_table(page)
    assert y == 50.0
    assert all(left >= x + 100.0 for left, _top, _text in _body_lines(page))


def test_body_table_starts_below_a_table_that_reaches_into_it() -> None:
    tblp = {"vertAnchor": "page", "horzAnchor": "margin", "tblpX": "0", "tblpY": "1000"}
    doc = _doc("header", _table(tblp, rows=8), Paragraph())
    doc.main.blocks = [_table(None, rows=1), Paragraph()]
    reindex(doc)
    (page,) = paginate_document(doc).pages
    (box,) = page.hf_wrap_boxes
    frag = page.regions[0].columns[0].fragments[0]
    assert page.body_top + frag.top >= box.y + box.h


def test_footer_table_is_counted_from_the_footer_text_or_the_page() -> None:
    text = {"vertAnchor": "text", "tblpX": "4000", "tblpY": "-200"}
    (page,) = paginate_document(_doc("footer", _table(text, rows=1), Paragraph())).pages
    assert _hf_table(page, "footer")[1] == pytest.approx(page.footer.y - 10.0)
    paged = {"vertAnchor": "page", "horzAnchor": "page", "tblpX": "200", "tblpY": "14000"}
    (page,) = paginate_document(_doc("footer", _table(paged, rows=1), Paragraph())).pages
    assert _hf_table(page, "footer") == pytest.approx((10.0, 700.0))
    assert page.body_bottom_gap == pytest.approx(page.section.mb)


def test_place_on_the_page_is_the_same_on_mirrored_pages() -> None:
    tblp = {"vertAnchor": "page", "horzAnchor": "page", "tblpX": "4000", "tblpY": "1"}
    doc = _doc("header", _table(tblp), Paragraph())
    doc.main.blocks = [Paragraph(runs=[BreakItem("page"), TextItem("x")])]
    reindex(doc)
    doc.settings["mirrorMargins"] = True
    doc.sect.ml, doc.sect.mr = 120.0, 60.0
    first, second = paginate_document(doc).pages
    assert first.body_left != second.body_left
    assert _hf_table(first)[0] == pytest.approx(200.0)
    assert _hf_table(second)[0] == pytest.approx(200.0)


def test_table_higher_than_the_page_stays_in_the_text() -> None:
    doc = _doc("header", _table({"vertAnchor": "page", "tblpY": "1"}, rows=90), Paragraph())
    page = paginate_document(doc).pages[0]
    assert page.header.fragments[0].top == 0.0
    assert page.header.height > page.height


@pytest.mark.parametrize("beside", [-20.0, 0.0, 22.0])
@pytest.mark.parametrize("kind", ["header", "footer"])
def test_frame_around_the_page_does_not_drive_the_body_away(kind: str, beside: float) -> None:
    tblp = {"vertAnchor": "page", "horzAnchor": "margin", "tblpX": "1", "tblpY": "400"}
    sect = Document().sect
    table = _table(tblp, rows=1, width=sect.pg_w - sect.ml - sect.mr - beside)
    table.rows[0].tr_pr.h, table.rows[0].tr_pr.h_rule = 700.0, "exact"
    (page,) = paginate_document(_doc(kind, table, Paragraph(), body=5)).pages
    assert len(_body_lines(page)) == 5
    assert page.body_top == pytest.approx(page.section.mt)
    assert _hf_table(page, kind)[1] == pytest.approx(20.0)
