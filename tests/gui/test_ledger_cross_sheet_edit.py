# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#599 (L24, L33): edits survive sheet switches; the split pane follows the workbook."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.editor_controller import EditorMode
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.resize(900, 600)
    w.show()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _two_sheets(win: LedgerWindow) -> WorkbookModel:
    wb = win.spreadsheet_view.workbook
    if len(wb.sheets) < 2:
        wb.add_sheet()
    wb.rename_sheet(1, "Data Sheet")
    wb.sheets[1].set_cell_value(1, 1, 21)
    wb.set_active_sheet_index(0)
    return wb


def test_switching_sheets_while_pointing_inserts_a_cross_sheet_reference(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = _two_sheets(win)
    home = wb.sheets[0]
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="=2*")
    wb.set_active_sheet_index(1)
    assert ctrl.is_active, "the formula edit survives the sheet switch"
    assert view.grid.model is wb.sheets[1]
    assert not ctrl.in_cell_editor.isVisible()
    ctrl.mode = EditorMode.POINT
    ctrl._point_len = 0
    ctrl.in_cell_editor.setCursorPosition(len(ctrl.in_cell_editor.text()))
    ctrl.point_at(1, 1, 1, 1)
    assert ctrl.in_cell_editor.text() == "=2*'Data Sheet'!B2"
    assert ctrl.commit()
    assert wb.active_sheet_index == 0, "Enter returns to the sheet being edited"
    assert view.grid.model is home
    assert home.get_cell(0, 0).formula == "2*'Data Sheet'!B2"
    assert home.get_cell_value(0, 0) == 42
    assert wb.sheets[1].get_cell(0, 0) is None


def test_switching_sheets_commits_a_constant_entry(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = _two_sheets(win)
    ctrl = view.editor_controller
    ctrl.begin_edit(3, 0, mode=EditorMode.ENTER, initial_text="typed")
    wb.set_active_sheet_index(1)
    assert not ctrl.is_active
    assert wb.sheets[0].get_cell_value(3, 0) == "typed"
    assert wb.sheets[1].get_cell(3, 0) is None


def test_cancel_returns_to_the_home_sheet(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = _two_sheets(win)
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="=")
    wb.set_active_sheet_index(1)
    ctrl.cancel()
    assert wb.active_sheet_index == 0
    assert wb.sheets[0].get_cell(0, 0) is None


def test_reference_highlights_honour_sheet_names(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    _two_sheets(win)
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="=A1+'Data Sheet'!B2")
    ctrl.update_highlights(ctrl.in_cell_editor.text())
    sheets = sorted((h.sheet or "") for h in ctrl.highlights)
    assert sheets == ["", "Data Sheet"]
    assert [(h.r1, h.c1) for h in ctrl.visible_highlights(view.grid.model)] == [(0, 0)]
    ctrl.cancel()


def test_split_pane_follows_sheet_changes_and_file_open(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = _two_sheets(win)
    assert view.toggle_split()
    pane = view.split_grid
    wb.set_active_sheet_index(1)
    assert pane.model is wb.sheets[1]
    assert pane.editor_controller.model is wb.sheets[1]
    assert pane.object_layer.model is wb.sheets[1]
    new_wb = WorkbookModel(sheets=[SheetDataModel("Fresh")])
    view.workbook = new_wb
    assert pane.workbook is new_wb
    assert pane.model is new_wb.sheets[0]
    assert pane.editor_controller.model is new_wb.sheets[0]
    view.toggle_split()


def test_vertical_split_puts_panes_side_by_side(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    assert view.toggle_split(orientation=Qt.Orientation.Horizontal)
    assert view._split_splitter.orientation() == Qt.Orientation.Horizontal
    assert not view.toggle_split()
    assert win.action_registry.has_command("windowSplitVertical")
