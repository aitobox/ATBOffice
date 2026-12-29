# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What a vertically merged cell covers is not counted by lists (#1200)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import compute_lists
from atboffice.modules.writer.models.document import Document, Paragraph, Row, Table

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__2e22b7515701__tdf147646_mergedCellNumbering.docx"
)


def _table(doc: Document) -> Table:
    return next(b for b in doc.main.blocks if isinstance(b, Table))


def _labels(rows: list[Row], *, covered: bool) -> list[str]:
    cells = [row.cells[0] for row in rows]
    return [
        p.label
        for cell in cells
        if (cell.tc_pr.v_merge == "continue") == covered
        for p in cell.blocks
        if isinstance(p, Paragraph)
    ]


def test_the_merged_rows_of_the_file_count_once(tmp_path: Path) -> None:
    doc = read_docx(FIXTURE)
    write_docx(doc, str(tmp_path / "saved.docx"))
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(tmp_path / "saved.docx") as b:
        assert set(a.namelist()) <= set(b.namelist())
        assert a.read("word/numbering.xml") == b.read("word/numbering.xml")
    for shown in (doc, read_docx(tmp_path / "saved.docx")):
        compute_lists(shown)
        rows = _table(shown).rows
        assert _labels(rows, covered=False) == ["1.", "2.", "3.", "4.", "5.", "6."]
        assert set(_labels(rows, covered=True)) == {""}


def test_a_cell_counts_again_once_it_is_split() -> None:
    doc = read_docx(FIXTURE)
    compute_lists(doc)
    rows = _table(doc).rows
    assert rows[1].cells[0].tc_pr.v_merge == "continue"
    rows[1].cells[0].tc_pr.v_merge = None
    compute_lists(doc)
    assert _labels(rows[:4], covered=False) == ["1.", "2.", "3."]


@pytest.mark.parametrize(("merge", "want"), [("restart", "2."), ("continue", ""), (None, "2.")])
def test_a_table_inside_a_cell_follows_the_cell(merge: str | None, want: str) -> None:
    doc = read_docx(FIXTURE)
    rows = _table(doc).rows
    inner = rows[3].cells[0]
    outer = rows[1].cells[0]
    outer.tc_pr.v_merge = merge
    outer.blocks = [Table(rows=[Row(cells=[inner])])]
    rows[3].cells = rows[3].cells[1:]
    inner.blocks[0].label = "9."
    compute_lists(doc)
    assert inner.blocks[0].label == want
