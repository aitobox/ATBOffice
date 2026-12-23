# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tables Quire creates look like Word's: Table Grid with visible borders (#831)."""

from __future__ import annotations

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import Document, Paragraph, Table, reindex
from atboffice.modules.writer.models.table import create_simple_table


def _cell_borders(doc: Document) -> list[dict]:
    pages = paginate_document(doc).pages
    return [
        cell.borders
        for frag in pages[0].regions[0].columns[0].fragments
        if frag.table_layout is not None
        for row in frag.table_layout.rows
        for cell in row.cells
    ]


def test_new_table_has_the_table_grid_style_and_visible_borders() -> None:
    table = create_simple_table(3, 3)
    assert table.tbl_pr.style == "TableGrid"
    doc = Document()
    doc.main.blocks = [table, Paragraph()]
    reindex(doc)
    cells = _cell_borders(doc)
    assert len(cells) == 9
    for borders in cells:
        for side in ("top", "left", "bottom", "right"):
            assert borders[side].val == "single" and borders[side].sz == 0.5


def test_borders_survive_a_round_trip(tmp_path) -> None:
    doc = Document()
    doc.main.blocks = [create_simple_table(2, 2), Paragraph()]
    reindex(doc)
    path = tmp_path / "grid.docx"
    write_docx(doc, path)
    saved = read_docx(path)
    table = next(b for b in saved.main.blocks if isinstance(b, Table))
    assert table.tbl_pr.style == "TableGrid"
    assert {b["top"].val for b in _cell_borders(saved)} == {"single"}


def test_two_tables_do_not_share_their_borders() -> None:
    first, second = create_simple_table(1, 1), create_simple_table(1, 1)
    first.tbl_pr.borders["top"].val = "double"
    assert second.tbl_pr.borders["top"].val == "single"
