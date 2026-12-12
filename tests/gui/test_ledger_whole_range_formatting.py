# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formatting whole columns, rows and the sheet visits only used cells (#587)."""

from __future__ import annotations

import time

import pytest

from atboffice.modules.spreadsheet.models.sheet_model import (
    CellData,
    FormatDelta,
    SheetDataModel,
)
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qtbot):
    w = LedgerWindow()
    qtbot.addWidget(w)
    return w


def test_bold_whole_column_is_fast_and_applies_to_new_cells(win):
    model = win.spreadsheet_view.model
    model.set_cell_value(3, 1, "x")
    win.spreadsheet_view.grid.selection.select_cols(1, 1)

    start = time.perf_counter()
    win._toggle_bold()
    assert time.perf_counter() - start < 2.0

    assert model.get_cell(3, 1).bold is True
    assert len(model.cells) == 1  # no million empty cells
    model.set_cell_value(500_000, 1, "typed below")
    assert model.get_cell(500_000, 1).bold is True
    model.set_cell_value(5, 2, "other column")
    assert model.get_cell(5, 2).bold is False


def test_select_all_fill_is_fast_and_undoable(win):
    model = win.spreadsheet_view.model
    grid = win.spreadsheet_view.grid
    model.set_cell_value(0, 0, 1)
    grid.selection.select_all()

    start = time.perf_counter()
    win._apply_fill_color("#FF0000")
    assert time.perf_counter() - start < 5.0

    assert model.get_cell(0, 0).bg_color == "#FF0000"
    assert model.default_fill_at(900_000, 9_000) == "#FF0000"
    grid.undo()
    assert model.get_cell(0, 0).bg_color is None
    assert model.col_styles == {}
    assert model.default_fill_at(900_000, 9_000) is None


def test_whole_row_number_format_and_typed_cell(win):
    model = win.spreadsheet_view.model
    win.spreadsheet_view.grid.selection.select_rows(2, 2)
    win.apply_number_format("0.00")
    assert model.cells == {}
    model.set_cell_value(2, 10_000, 3)
    assert model.get_cell(2, 10_000).format_code == "0.00"


def test_typing_in_editor_inherits_column_style(win):
    view = win.spreadsheet_view
    model = view.model
    view.grid.selection.select_cols(0, 0)
    win._toggle_italic()
    ctrl = view.editor_controller
    ctrl.begin_edit(40, 0)
    ctrl.in_cell_editor.setText("abc")
    assert ctrl.commit()
    assert model.get_cell(40, 0).value == "abc"
    assert model.get_cell(40, 0).italic is True


def test_format_range_crossing_row_style_materialises_cells():
    model = SheetDataModel()
    geo = model.geometry
    model.format_range(4, 0, 4, geo.max_cols - 1, lambda c, _r, _c: setattr(c, "italic", True))
    model.format_range(0, 2, geo.max_rows - 1, 2, lambda c, _r, _c: setattr(c, "bold", True))
    cell = model.get_cell(4, 2)
    assert cell is not None and cell.bold and cell.italic
    assert model.new_cell(4, 7).italic and not model.new_cell(4, 7).bold


def test_format_cells_dialog_delta_on_whole_column_is_sparse():
    model = SheetDataModel()
    model.set_cell(1, 0, CellData(value=2))
    delta = FormatDelta(bold=True)
    model.format_range(
        0, 0, model.geometry.max_rows - 1, 0, lambda c, _r, _c: model.apply_delta_to(c, delta)
    )
    assert model.get_cell(1, 0).bold
    assert len(model.cells) == 1
    assert model.new_cell(77, 0).bold


def test_merge_check_on_whole_column_is_fast(win):
    model = win.spreadsheet_view.model
    model.add_merge(0, 0, 1, 1)
    win.spreadsheet_view.grid.selection.select_cols(0, 3)
    start = time.perf_counter()
    win.toggle_merge_and_center()
    assert time.perf_counter() - start < 2.0
    assert model.merges == []
