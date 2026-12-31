# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A column is as wide as the table in one of its cells (#1324)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.layout.table_layout import TableLayout, layout_table
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
    TextItem,
    plain_text,
)

MARGINS = 10.8


def _table(grid: list[float], cells: list[Cell], w: float = 0.0, layout: str = "autofit") -> Table:
    table = Table(grid=list(grid), rows=[Row(cells=cells)])
    table.tbl_pr.layout = layout
    table.tbl_pr.w = w
    table.tbl_pr.w_type = "dxa" if w else "auto"
    return table


def _cell(text: str, w: float, *tables: Table) -> Cell:
    cell = Cell(blocks=[*tables, Paragraph(runs=[TextItem(text)])])
    cell.tc_pr.w = w
    cell.tc_pr.w_type = "dxa"
    return cell


def _inner(w: float = 70.85) -> Table:
    return _table([w], [Cell(blocks=[Paragraph(runs=[TextItem("Inner, border")])])], w)


def _outer(
    inner: Table,
    grid: tuple[float, float] = (19.85, 205.5),
    w: float = 0.0,
    layout: str = "autofit",
) -> Table:
    cells = [_cell("", grid[0], inner), _cell("Outer", grid[1])]
    return _table(list(grid), cells, w, layout)


def _layout(table: Table, room: float = 400.0) -> TableLayout:
    doc = Document()
    doc.main.blocks = [table]
    return layout_table(table, room, doc)


def _nested(layout: TableLayout) -> TableLayout:
    return next(
        b for c in layout.rows[0].cells for b in c.block_layouts if isinstance(b, TableLayout)
    )


def test_the_column_grows_and_the_text_stays_on_one_line() -> None:
    layout = _layout(_outer(_inner()))
    assert layout.grid == pytest.approx([70.85 + MARGINS, 205.5], abs=0.02)
    nested = _nested(layout)
    assert nested.width == pytest.approx(70.85, abs=0.02)
    (paragraph,) = nested.rows[0].cells[0].paragraphs_layout
    assert len(paragraph.lines) == 1


def test_a_stated_width_is_shared_as_word_does() -> None:
    """Word 2010 makes the first column of the file in the issue 141 points wide."""
    layout = _layout(_outer(_inner(), w=494.65), room=500.0)
    assert layout.grid[0] == pytest.approx(140.7, abs=0.1)
    assert layout.width == pytest.approx(494.65, abs=0.05)


def test_other_columns_make_room_before_the_table_grows() -> None:
    layout = _layout(_outer(_inner(), w=225.35))
    assert layout.grid[0] == pytest.approx(70.85 + MARGINS, abs=0.02)
    assert layout.width == pytest.approx(225.35, abs=0.05)


def test_the_table_stays_in_the_room_there_is() -> None:
    layout = _layout(_outer(_inner(900.0)), room=300.0)
    assert layout.width <= 300.05
    assert layout.grid[0] > 200.0
    assert layout.grid[1] > 20.0  # its longest word still fits


def test_a_merged_cell_shares_the_need_among_its_columns() -> None:
    table = _outer(_inner(100.0), grid=(20.0, 40.0))
    table.rows[0].cells[0].tc_pr.grid_span = 2
    del table.rows[0].cells[1]
    assert sum(_layout(table).grid) == pytest.approx(100.0 + MARGINS, abs=0.05)


def _percent(table: Table) -> Table:
    table.tbl_pr.w, table.tbl_pr.w_type = 5000.0, "pct"
    return table


@pytest.mark.parametrize(
    "table",
    [
        _outer(_inner(), layout="fixed"),
        _outer(_percent(_inner())),
        _outer(_inner(189.6), grid=(200.0, 100.0)),
    ],
    ids=["fixed layout", "in percent of the cell", "as wide as its cell"],
)
def test_other_columns_keep_their_widths(table: Table) -> None:
    assert _layout(table).grid == table.grid


def test_the_file_keeps_its_widths() -> None:
    table = _outer(_inner())
    _layout(table)
    assert table.grid == [19.85, 205.5]
    assert plain_text(table.rows[0].cells[1].blocks[0]) == "Outer"
