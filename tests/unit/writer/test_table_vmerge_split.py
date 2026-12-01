# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for vMerge-safe table splitting, overflowing first rows, and pageBreakBefore (#482)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.table_layout import layout_table, split_table_for_page
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
    TextItem,
)
from atboffice.modules.writer.models.properties import (
    CellProperties,
    ParagraphProperties,
    RowProperties,
    SectionProperties,
    TableProperties,
)


def _make_row(
    texts: list[str],
    *,
    height: float = 40.0,
    is_header: bool = False,
    v_merges: list[str | None] | None = None,
) -> Row:
    cells: list[Cell] = []
    for idx, txt in enumerate(texts):
        vm = v_merges[idx] if v_merges and idx < len(v_merges) else None
        cells.append(
            Cell(
                blocks=[Paragraph(runs=[TextItem(txt)])],
                tc_pr=CellProperties(v_merge=vm),
            )
        )
    return Row(
        cells=cells,
        tr_pr=RowProperties(h=height, h_rule="exact", tbl_header=is_header),
    )


def _page_table_row_indices(page) -> list[list[int]]:
    out: list[list[int]] = []
    for reg in page.regions:
        for col in reg.columns:
            for frag in col.fragments:
                if frag.table_layout is not None:
                    out.append([rl.row_idx for rl in frag.table_layout.rows])
    return out


def test_vmerge_group_not_bisected_across_page_split() -> None:
    """split_table_for_page must never split inside an active vMerge rowspan group."""
    doc = Document()
    # Row 0: normal (40pt)
    # Rows 1-3: chained vMerge group (col 0 merges 1-2, col 1 merges 2-3) -> atomic (1, 4), 120pt
    # Row 4: normal (40pt)
    tbl = Table(
        grid=[100.0, 100.0],
        tbl_pr=TableProperties(w=200.0, w_type="dxa"),
        rows=[
            _make_row(["R0C0", "R0C1"], height=40.0),
            _make_row(["Span12", "R1C1"], height=40.0, v_merges=["restart", None]),
            _make_row(["", "Span23"], height=40.0, v_merges=["continue", "restart"]),
            _make_row(["R3C0", ""], height=40.0, v_merges=[None, "continue"]),
            _make_row(["R4C0", "R4C1"], height=40.0),
        ],
    )
    tl = layout_table(tbl, container_width=200.0, doc=doc)

    # avail_height=100 fits Row 0 (40pt) + Row 1 (40pt), NOT the whole (1, 4) group (120pt).
    # Must split BEFORE Row 1 rather than bisecting the vMerge group.
    s1, next_r = split_table_for_page(tl, start_row=0, avail_height=100.0, is_first_page=True)
    assert s1 is not None
    assert [r.row_idx for r in s1.rows] == [0]
    assert next_r == 1

    # Next page has 170pt: whole (1, 4) group (120pt) + Row 4 (40pt) = 160pt fits together.
    s2, next_r2 = split_table_for_page(tl, start_row=1, avail_height=170.0, is_first_page=False)
    assert s2 is not None
    assert [r.row_idx for r in s2.rows] == [1, 2, 3, 4]
    assert next_r2 is None


def test_oversized_vmerge_group_bisects_only_on_empty_page_and_clamps_cells() -> None:
    """When a single vMerge group exceeds an empty page, bisect safely and clamp cell height."""
    doc = Document()
    tbl = Table(
        grid=[100.0, 100.0],
        tbl_pr=TableProperties(w=200.0, w_type="dxa"),
        rows=[
            _make_row(["TallSpan", "R0"], height=60.0, v_merges=["restart", None]),
            _make_row(["", "R1"], height=60.0, v_merges=["continue", None]),
            _make_row(["", "R2"], height=60.0, v_merges=["continue", None]),
        ],
    )
    tl = layout_table(tbl, container_width=200.0, doc=doc)

    # Non-empty page (avail=130pt < group 180pt): refuse to bisect; push to next page.
    s_non_empty, next_ne = split_table_for_page(
        tl, start_row=0, avail_height=130.0, is_first_page=True, is_page_empty=False
    )
    assert s_non_empty is None
    assert next_ne == 0

    # Empty page (avail=130pt < group 180pt): bisect cleanly after row 1 (120pt) and clamp cell.
    s_empty, next_e = split_table_for_page(
        tl, start_row=0, avail_height=130.0, is_first_page=True, is_page_empty=True
    )
    assert s_empty is not None
    assert [r.row_idx for r in s_empty.rows] == [0, 1]
    assert s_empty.height == pytest.approx(120.0)
    assert s_empty.rows[0].cells[0].height <= s_empty.height + 0.01
    assert next_e == 2

    # Remaining row 2 finishes cleanly on the following page.
    s_tail, next_t = split_table_for_page(
        tl, start_row=2, avail_height=130.0, is_first_page=False, is_page_empty=True
    )
    assert s_tail is not None
    assert [r.row_idx for r in s_tail.rows] == [2]
    assert next_t is None


def test_repeated_tblheader_with_vmerge_and_vmerge_body() -> None:
    """Multi-row vMerge tblHeader repeats intact on continuation pages without bisecting body."""
    doc = Document()
    tbl = Table(
        grid=[100.0, 100.0],
        tbl_pr=TableProperties(w=200.0, w_type="dxa"),
        rows=[
            # 2-row header (total 50pt) with vMerge in col 0
            _make_row(["HdrSpan", "H0"], height=25.0, is_header=True, v_merges=["restart", None]),
            _make_row(["", "H1"], height=25.0, is_header=True, v_merges=["continue", None]),
            # Body row 2 (30pt)
            _make_row(["B0", "B0"], height=30.0),
            # Body vMerge group rows 3-4 (60pt)
            _make_row(["BSpan", "B1"], height=30.0, v_merges=["restart", None]),
            _make_row(["", "B2"], height=30.0, v_merges=["continue", None]),
        ],
    )
    tl = layout_table(tbl, container_width=200.0, doc=doc)

    # Page 1: avail=115pt fits headers (50) + row 2 (30) = 80; group (3,5) (60) won't fit.
    s1, next1 = split_table_for_page(tl, start_row=0, avail_height=115.0, is_first_page=True)
    assert s1 is not None
    assert [r.row_idx for r in s1.rows] == [0, 1, 2]
    assert next1 == 3

    # Page 2: repeats both header rows (50pt) with col 0 spanning 50pt + body group (3, 4) (60pt).
    s2, next2 = split_table_for_page(tl, start_row=3, avail_height=115.0, is_first_page=False)
    assert s2 is not None
    assert [r.row_idx for r in s2.rows] == [0, 1, 3, 4]
    assert s2.rows[0].is_repeated_header is True
    assert s2.rows[1].is_repeated_header is True
    assert s2.rows[0].cells[0].height == pytest.approx(50.0)
    assert s2.rows[2].is_repeated_header is False
    assert next2 is None


def test_overflowing_first_row_and_header_on_non_empty_page_moves_to_next_page() -> None:
    """When a page has preceding content and header+first row don't fit, move table to next page."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=400.0, pg_h=220.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    # Body height = 180pt. Put enough paragraphs to leave ~65pt on page 1.
    doc.main.blocks = [Paragraph(runs=[TextItem(f"Filler line {i}")]) for i in range(6)]

    # Table has header (40pt) + first data row (50pt) = 90pt > remaining ~65pt.
    tbl = Table(
        grid=[150.0, 150.0],
        tbl_pr=TableProperties(w=300.0, w_type="dxa"),
        rows=[
            _make_row(["Header A", "Header B"], height=40.0, is_header=True),
            _make_row(["Data 1A", "Data 1B"], height=50.0),
            _make_row(["Data 2A", "Data 2B"], height=50.0),
        ],
    )
    doc.main.blocks.append(tbl)

    res = paginate_document(doc)
    assert res.total_pages == 2
    assert _page_table_row_indices(res.pages[0]) == []
    assert _page_table_row_indices(res.pages[1]) == [[0, 1, 2]]


def test_table_first_cell_page_break_before() -> None:
    """pageBreakBefore on the first paragraph of the table's first cell breaks before the table."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=400.0, pg_h=400.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    doc.main.blocks = [Paragraph(runs=[TextItem("Intro paragraph")])]

    p0 = Paragraph(
        runs=[TextItem("Starts on page 2")],
        p_pr=ParagraphProperties(page_break_before=True),
    )
    tbl = Table(
        grid=[200.0],
        tbl_pr=TableProperties(w=200.0, w_type="dxa"),
        rows=[Row(cells=[Cell(blocks=[p0])], tr_pr=RowProperties(h=30.0, h_rule="exact"))],
    )
    doc.main.blocks.append(tbl)

    res = paginate_document(doc)
    assert res.total_pages == 2
    assert _page_table_row_indices(res.pages[0]) == []
    assert _page_table_row_indices(res.pages[1]) == [[0]]

    # When table is already the first block on an empty page, no leading blank page is emitted.
    doc.main.blocks = [tbl]
    res_first = paginate_document(doc)
    assert res_first.total_pages == 1
    assert _page_table_row_indices(res_first.pages[0]) == [[0]]


def test_keep_next_heading_moves_with_overflowing_table_and_clears_when_placed() -> None:
    """A keepNext heading preceding an overflowing table rolls back onto the table's page."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=400.0, pg_h=220.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    # Body height = 180pt. 5 filler paragraphs + 1 keep_next heading leave ~55pt.
    doc.main.blocks = [Paragraph(runs=[TextItem(f"Filler {i}")]) for i in range(5)]
    heading = Paragraph(
        runs=[TextItem("Table Heading")],
        p_pr=ParagraphProperties(keep_next=True),
    )
    doc.main.blocks.append(heading)

    # 5 filler paragraphs + 1 keep_next heading take ~93.6pt out of 180pt, leaving ~86.4pt.
    # First row is 100pt, so it overflows page 1 and pulls the keep_next heading to page 2.
    tbl = Table(
        grid=[200.0],
        tbl_pr=TableProperties(w=200.0, w_type="dxa"),
        rows=[
            _make_row(["Row 0"], height=100.0),
            _make_row(["Row 1"], height=40.0),
        ],
    )
    doc.main.blocks.append(tbl)

    res = paginate_document(doc)
    assert res.total_pages == 2
    p0_pids = [
        f.paragraph.id
        for reg in res.pages[0].regions
        for col in reg.columns
        for f in col.fragments
        if f.paragraph is not None
    ]
    p1_pids = [
        f.paragraph.id
        for reg in res.pages[1].regions
        for col in reg.columns
        for f in col.fragments
        if f.paragraph is not None
    ]
    assert heading.id not in p0_pids
    assert heading.id in p1_pids
    assert _page_table_row_indices(res.pages[1]) == [[0, 1]]

    # When Row 0 DOES fit on page 1 (60pt <= 86.4pt), keep_chain is cleared so a
    # subsequent overflowing paragraph does not pull the heading off page 1.
    tbl.rows[0].tr_pr.h = 60.0
    tbl.rows[1].tr_pr.h = 20.0
    doc.main.blocks.append(Paragraph(runs=[TextItem("After table\n" * 4)]))
    res_fit = paginate_document(doc)
    p0_fit_pids = [
        f.paragraph.id
        for reg in res_fit.pages[0].regions
        for col in reg.columns
        for f in col.fragments
        if f.paragraph is not None
    ]
    assert heading.id in p0_fit_pids
    assert _page_table_row_indices(res_fit.pages[0]) == [[0, 1]]
