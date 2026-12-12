# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quick Sort, the Sort dialog and AutoFilter use the current region (#588)."""

from __future__ import annotations

import pytest

from atboffice.modules.spreadsheet.dialogs import sort_dialog
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qtbot):
    w = LedgerWindow()
    qtbot.addWidget(w)
    model = w.spreadsheet_view.model
    # Table 1 in A1:B4, blank row 5, table 2 in A6:B8.
    for r, (k, v) in enumerate([("Name", "N"), ("c", 3), ("a", 1), ("b", 2)]):
        model.set_cell_value(r, 0, k)
        model.set_cell_value(r, 1, v)
    for r, (k, v) in enumerate([("z", 9), ("y", 8), ("x", 7)], start=5):
        model.set_cell_value(r, 0, k)
        model.set_cell_value(r, 1, v)
    return w


def _col(model, rows):
    return [model.get_cell_value(r, 0) for r in rows]


def test_quick_sort_keeps_separate_tables_apart(win):
    model = win.spreadsheet_view.model
    win.spreadsheet_view.grid.selection.select_cell(1, 1)
    win.quick_sort()
    assert _col(model, range(4)) == ["Name", "a", "b", "c"]
    assert _col(model, range(5, 8)) == ["z", "y", "x"]


def test_auto_filter_covers_only_the_current_region(win):
    grid = win.spreadsheet_view.grid
    grid.selection.select_cell(6, 0)
    grid.toggle_auto_filter()
    af = win.spreadsheet_view.model.auto_filter
    assert (af.r1, af.c1, af.r2, af.c2) == (5, 0, 7, 1)


def test_sort_dialog_opens_on_the_current_region(win, monkeypatch):
    seen = {}

    def fake_exec(self):
        seen["range"] = (self.r1, self.c1, self.r2, self.c2)
        return sort_dialog.SortDialog.DialogCode.Rejected

    monkeypatch.setattr(sort_dialog.SortDialog, "exec", fake_exec)
    grid = win.spreadsheet_view.grid
    grid.selection.select_cell(2, 0)
    grid.open_sort_dialog()
    assert seen["range"] == (0, 0, 3, 1)
