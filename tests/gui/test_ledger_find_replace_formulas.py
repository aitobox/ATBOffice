# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Find and Replace on formula cells, numbers, protection and Excel options (#589)."""

from __future__ import annotations

import pytest

from atboffice.core.search import SearchOptions
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qtbot):
    w = LedgerWindow()
    qtbot.addWidget(w)
    return w


def _recalc(win):
    win.spreadsheet_view.workbook.recalculate()


def test_replace_all_edits_the_formula_and_survives_recalc(win):
    model = win.spreadsheet_view.model
    model.set_cell_value(0, 0, 1)
    model.set_cell_value(0, 1, 2)
    model.set_cell(1, 0, CellData(formula="A1+10"))
    _recalc(win)
    assert model.get_cell_value(1, 0) == 11

    count = win.search_adapter.replace_all(SearchOptions(text="A1", replace_text="B1"))
    assert count == 1
    assert model.get_cell(1, 0).formula == "B1+10"
    _recalc(win)
    assert model.get_cell_value(1, 0) == 12
    win.spreadsheet_view.grid.undo()
    assert model.get_cell(1, 0).formula == "A1+10"


def test_numbers_stay_numbers(win):
    model = win.spreadsheet_view.model
    model.set_cell_value(0, 0, 150)
    assert win.search_adapter.replace_all(SearchOptions(text="5", replace_text="7")) == 1
    assert model.get_cell_value(0, 0) == 170
    assert isinstance(model.get_cell_value(0, 0), int)


def test_protected_cells_are_skipped_and_not_counted(win):
    model = win.spreadsheet_view.model
    model.set_cell_value(0, 0, "apple")
    model.set_cell_value(1, 0, "apple")
    model.get_cell(1, 0).locked = False
    model.protection = {"enabled": True, "attrs": {}}
    count = win.search_adapter.replace_all(SearchOptions(text="apple", replace_text="pear"))
    assert count == 1
    assert model.get_cell_value(0, 0) == "apple"
    assert model.get_cell_value(1, 0) == "pear"


def test_match_entire_cell_contents(win):
    model = win.spreadsheet_view.model
    model.set_cell_value(0, 0, "cat")
    model.set_cell_value(1, 0, "catalog")
    opts = SearchOptions(text="cat", replace_text="dog", whole_cell=True)
    assert [m.target_id for m in win.search_adapter.find_all(opts)] == [(0, 0)]
    assert win.search_adapter.replace_all(opts) == 1
    assert model.get_cell_value(1, 0) == "catalog"


def test_look_in_values_and_comments(win):
    model = win.spreadsheet_view.model
    model.set_cell(0, 0, CellData(formula="1+1"))
    _recalc(win)
    model.set_comment(2, 2, "check totals")
    adapter = win.search_adapter
    assert adapter.find_all(SearchOptions(text="2", look_in="formulas")) == []
    assert [m.target_id for m in adapter.find_all(SearchOptions(text="2", look_in="values"))] == [
        (0, 0)
    ]
    hits = adapter.find_all(SearchOptions(text="totals", look_in="comments"))
    assert [m.target_id for m in hits] == [(2, 2)]


def test_within_workbook_finds_other_sheets_and_activates_them(win):
    view = win.spreadsheet_view
    wb = view.workbook
    view.model.set_cell_value(0, 0, "none here")
    second = wb.add_sheet("Other")
    second.set_cell_value(3, 1, "needle")
    opts = SearchOptions(text="needle", within="workbook")
    assert win.search_controller.find_next(opts) is not None
    assert view.model is second
    assert view.selection.active_cell == (3, 1)


def test_dialog_builds_sheet_options(win):
    dlg = win._ensure_find_replace_dialog()
    dlg.find_edit.setText("x")
    dlg.look_in_combo.setCurrentIndex(2)
    dlg.within_combo.setCurrentIndex(1)
    dlg.whole_cell_checkbox.setChecked(True)
    opts = dlg.get_search_options()
    assert (opts.look_in, opts.within, opts.whole_cell) == ("comments", "workbook", True)
