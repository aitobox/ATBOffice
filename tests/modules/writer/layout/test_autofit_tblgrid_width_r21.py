# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""An autofit table keeps columns that are wider together than its w:tblW (#1382)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.table_layout import TableLayout, layout_table
from atboffice.modules.writer.models.document import Cell, Document, Paragraph, Row, Table, TextItem
from atboffice.modules.writer.models.table import apply_table_properties

#: The nested table of ``tdf79272_strictDxa.docx``: its columns, and the width it states.
GRID, STATED = [34.55, 43.25, 54.60], 122.40


def _table(layout: str = "autofit", w: float = STATED, w_type: str = "dxa") -> Table:
    rows = []
    for texts in (("USA", "West", "Approved"), ("", "Central", "Pending")):
        cells = [Cell(blocks=[Paragraph(runs=[TextItem(t)])]) for t in texts]
        for cell, width in zip(cells, GRID, strict=True):
            cell.tc_pr.w, cell.tc_pr.w_type = width, "dxa"
        rows.append(Row(cells=cells))
    table = Table(grid=list(GRID), rows=rows)
    table.tbl_pr.layout, table.tbl_pr.w, table.tbl_pr.w_type = layout, w, w_type
    return table


def _layout(table: Table, room: float) -> TableLayout:
    doc = Document()
    doc.styles["Normal"].r_pr.font = "Calibri"
    doc.styles["Normal"].r_pr.sz = 11.0
    doc.main.blocks = [table]
    return layout_table(table, room, doc)


def _line_counts(layout: TableLayout) -> list[list[int]]:
    return [[len(p.lines) for c in r.cells for p in c.paragraphs_layout] for r in layout.rows]


def test_words_stay_whole_where_the_columns_fit(qapp: Any) -> None:
    layout = _layout(_table(), 132.9)
    assert layout.grid == pytest.approx(GRID)
    assert _line_counts(layout) == [[1, 1, 1], [1, 1, 1]]


@pytest.mark.parametrize(
    ("layout", "room", "width"),
    [
        ("fixed", 400.0, STATED),
        ("autofit", 130.0, STATED),  # its columns do not fit
        ("autofit", 100.0, 100.0),
    ],
)
def test_other_tables_are_as_wide_as_before(
    qapp: Any, layout: str, room: float, width: float
) -> None:
    assert _layout(_table(layout), room).width == pytest.approx(width, abs=0.05)


def test_a_wider_table_still_spreads_its_columns(qapp: Any) -> None:
    assert _layout(_table(w=264.8), 400.0).width == pytest.approx(264.8, abs=0.05)
    assert _layout(_table(w=2500.0, w_type="pct"), 200.0).width == pytest.approx(100.0, abs=0.05)


def _properties(table: Table, **changed: Any) -> dict[str, Any]:
    """What Table Properties returns when only ``changed`` is set in it."""
    props = copy.deepcopy(table.tbl_pr)
    for name, value in changed.items():
        setattr(props, name, value)
    row = table.rows[0]
    return {
        "table_props": props,
        "row_props": copy.deepcopy(row.tr_pr),
        "cell_props": copy.deepcopy(row.cells[0].tc_pr),
        "col_width": None,
    }


@pytest.mark.parametrize(("before", "kind"), [(sum(GRID), "dxa"), (0.0, "auto")])
def test_a_smaller_width_from_table_properties_holds(qapp: Any, before: float, kind: str) -> None:
    table = _table(w=before, w_type=kind)
    apply_table_properties(table, _properties(table, w=90.0, w_type="dxa"), 0, 0)
    assert _layout(table, 400.0).width == pytest.approx(90.0, abs=0.05)
    assert table.grid[0] / table.grid[2] == pytest.approx(GRID[0] / GRID[2], abs=0.01)


def test_other_changes_in_table_properties_leave_the_columns(qapp: Any) -> None:
    table = _table()
    apply_table_properties(table, _properties(table, jc="center"), 0, 0)
    assert table.grid == GRID


def test_saving_changes_neither_the_columns_nor_the_width(qapp: Any, tmp_path: Any) -> None:
    doc = Document()
    doc.main.blocks = [_table(), Paragraph()]
    write_docx(doc, tmp_path / "a.docx")
    again = read_docx(tmp_path / "a.docx").main.blocks[0]
    assert isinstance(again, Table)
    assert again.grid == pytest.approx(GRID, abs=0.05)
    assert again.tbl_pr.w == pytest.approx(STATED, abs=0.05)
