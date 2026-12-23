# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Floating tables (w:tblpPr) in sections with several columns (#836)."""

from __future__ import annotations

from pathlib import Path

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import Table

CRAFT = Path(__file__).parents[3] / "docs" / "word" / "craft"
COLUMNS = CRAFT / "libreoffice__a68747925ca8__floating-table-section-columns.docx"


def _lines(page) -> list[list[tuple[str, float, float]]]:
    """(text, top, bottom) of each line with text, per column of the first region."""
    out = []
    for col in page.regions[0].columns:
        rows = []
        for frag in col.fragments:
            for line in frag.lines or []:
                text = "".join(po.text for po in line.portions)
                top = page.body_top + col.top + frag.top + line.top
                if text:
                    rows.append((text, top, top + line.height))
        out.append(rows)
    return out


def test_columns_balance_around_a_table_that_spans_them() -> None:
    page = paginate_document(read_docx(COLUMNS)).pages[0]
    left, right = _lines(page)
    assert [t for t, *_ in left] == ["A1", "A2"]
    assert [t for t, *_ in right] == ["A3", "A4"]
    (box,) = page.table_wrap_boxes
    assert abs(box.w - 549.9) < 0.5  # as wide as the file says, across both columns
    for _text, top, bottom in left + right:
        assert bottom <= box.y + 0.01 or top >= box.y + box.h - 0.01
    assert left[0][1] == right[0][1] and left[1][1] == right[1][1]


def test_a_table_beside_part_of_a_column_leaves_the_text_as_it_was_broken() -> None:
    doc = read_docx(COLUMNS)
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    table.tbl_pr.w = 100.0
    page = paginate_document(doc).pages[0]
    assert [t for col in _lines(page) for t, *_ in col] == ["A1", "A2", "A3", "A4"]
    assert len(page.table_wrap_boxes) == 1


def test_a_table_too_tall_to_float_stays_within_its_column() -> None:
    doc = read_docx(COLUMNS)
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    table.rows[0].tr_pr.h, table.rows[0].tr_pr.h_rule = 900.0, "atLeast"
    pages = paginate_document(doc).pages
    widths = [
        frag.table_layout.width
        for page in pages
        for region in page.regions
        for col in region.columns
        for frag in col.fragments
        if frag.table_layout is not None
    ]
    assert widths and max(widths) <= 252.1
