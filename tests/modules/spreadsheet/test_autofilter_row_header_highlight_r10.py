# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Rows an active AutoFilter lets through have blue numbers in the row header (#1086)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.filter_model import (
    AutoFilter,
    ColumnFilter,
    apply_auto_filter,
    clear_auto_filter,
    filtering_ranges,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel, Table
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__52bed02cfe8a__tdf143068_top10filter.xlsx"
)


def _grid(qtbot, sheet) -> GridViewport:
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(500, 500)
    grid.show()
    return grid


def _blue_rows(grid: GridViewport, last: int = 14) -> list[int]:
    """Numbers of the visible rows whose row header has blue text."""
    image = grid.viewport().grab().toImage()
    out = []
    for r in range(last):
        cell = grid.cell_rect(r, 0)
        if grid.geometry_mapper.row_size(r) <= 0:
            continue
        box = QRect(2, cell.y() + 2, grid.row_header_width - 5, cell.height() - 4)
        colours = (
            QColor(image.pixel(x, y))
            for x in range(box.left(), box.right())
            for y in range(box.top(), box.bottom())
        )
        if any(c.blue() - max(c.red(), c.green()) > 120 for c in colours):
            out.append(r + 1)
    return out


def test_rows_of_the_saved_filter_are_blue(qtbot) -> None:
    grid = _grid(qtbot, read_xlsx(FIXTURE).sheets[0])
    assert grid.COLOR_HDR_FILTERED == QColor("#0000FF")
    assert _blue_rows(grid) == [8, 9, 10, 11]
    clear_auto_filter(grid.model, grid.model.auto_filter)
    grid.viewport().update()
    assert _blue_rows(grid) == []


@pytest.fixture
def sheet() -> SheetDataModel:
    model = SheetDataModel()
    for r in range(6):
        model.set_cell(r, 0, CellData(value="head" if r == 0 else r))
    return model


def test_filter_without_criteria_changes_nothing(qtbot, sheet) -> None:
    sheet.auto_filter = AutoFilter(0, 0, 5, 0)
    sheet.geometry.hidden_rows.add(2)  # hidden by hand
    assert filtering_ranges(sheet) == []
    assert _blue_rows(_grid(qtbot, sheet)) == []


def test_filter_that_every_row_passes_is_still_active(sheet) -> None:
    sheet.auto_filter = AutoFilter(
        0, 0, 5, 0, cols={0: ColumnFilter(custom_list=[("greaterThan", "0")])}
    )
    apply_auto_filter(sheet, sheet.auto_filter)
    assert not sheet.auto_filter.filtered_rows
    assert filtering_ranges(sheet) == [(1, 5)]


def test_filter_of_a_table_counts_too(qtbot, sheet) -> None:
    table = Table(id=1, name="T", display_name="T", r1=0, c1=0, r2=5, c2=0, has_auto_filter=True)
    sheet.tables.append(table)
    table.auto_filter = AutoFilter(0, 0, 5, 0, cols={0: ColumnFilter(values={"2", "4"})})
    apply_auto_filter(sheet, table.auto_filter)
    assert _blue_rows(_grid(qtbot, sheet)) == [3, 5]
