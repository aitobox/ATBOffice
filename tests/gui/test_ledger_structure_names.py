# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#524: row/column/cell insertion, sheet rename and defined names in the Ledger window."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from atboffice.modules.spreadsheet.dialogs.name_manager_dialog import NameManagerDialog
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.writer.dialogs.table_dialogs import DeleteCellsDialog, InsertCellsDialog
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    sheet = w.spreadsheet_view.model
    for r in range(4):
        sheet.cells[(r, 0)] = CellData(value=r + 1)
    sheet.cells[(5, 0)] = CellData(formula="=SUM(A1:A4)")
    w.spreadsheet_view.workbook.recalculate()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _select(win: LedgerWindow, r1: int, c1: int, r2: int, c2: int) -> None:
    sel = win.spreadsheet_view.selection
    sel.select_cell(r1, c1)
    sel.extend_to(r2, c2)


def test_insert_rows_command_adjusts_formulas_and_undoes(win: LedgerWindow) -> None:
    sheet = win.spreadsheet_view.model
    grid = win.spreadsheet_view.grid
    _select(win, 1, 0, 2, 0)
    win.action_registry.trigger_action("insertRows")
    assert sheet.cells[(7, 0)].formula == "=SUM(A1:A6)"
    assert sheet.cells[(7, 0)].value == 10
    assert win.is_modified

    grid.undo()
    assert sheet.cells[(5, 0)].formula == "=SUM(A1:A4)"
    assert (7, 0) not in sheet.cells
    grid.redo()
    assert sheet.cells[(7, 0)].formula == "=SUM(A1:A6)"


def test_delete_columns_command_is_one_undo_step(win: LedgerWindow) -> None:
    sheet = win.spreadsheet_view.model
    sheet.cells[(0, 2)] = CellData(formula="=A1+B1")
    _select(win, 0, 1, 0, 1)
    win.action_registry.trigger_action("deleteCols")
    assert sheet.cells[(0, 1)].formula.startswith("=A1+#REF!")
    win.spreadsheet_view.grid.undo()
    assert sheet.cells[(0, 2)].formula == "=A1+B1"


def test_insert_cells_dialog_shifts_down_and_undoes(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    sheet = win.spreadsheet_view.model
    grid = win.spreadsheet_view.grid
    sheet.cells[(0, 1)] = CellData(value="keep")
    monkeypatch.setattr(InsertCellsDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    _select(win, 1, 0, 1, 0)
    assert grid.insert_cells_dialog()
    assert sheet.cells[(2, 0)].value == 2 and (1, 0) not in sheet.cells
    assert sheet.cells[(6, 0)].formula == "=SUM(A1:A5)"
    assert sheet.cells[(0, 1)].value == "keep"
    grid.undo()
    assert sheet.cells[(1, 0)].value == 2


def test_delete_cells_dialog_cancel_changes_nothing(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    grid = win.spreadsheet_view.grid
    monkeypatch.setattr(DeleteCellsDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    _select(win, 1, 0, 1, 0)
    assert not grid.delete_cells_dialog()
    assert not win.is_modified


def test_shift_cells_through_merge_warns_and_keeps_sheet(win: LedgerWindow) -> None:
    sheet = win.spreadsheet_view.model
    sheet.merges = [(3, 0, 3, 1)]
    _select(win, 1, 0, 1, 0)
    with patch.object(QMessageBox, "warning") as warn:
        assert not win.spreadsheet_view.grid.shift_selected_cells("down")
    assert warn.called
    assert sheet.cells[(1, 0)].value == 2 and sheet.merges == [(3, 0, 3, 1)]


def test_rename_sheet_rewrites_cross_sheet_formulas_with_undo(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = view.workbook
    wb.add_sheet("Second")
    other = wb.sheets[1]
    other.cells[(0, 0)] = CellData(formula="=Sheet1!A1*2")
    bar = view.sheet_tab_bar
    bar.start_rename(0)
    assert bar.commit_rename("Data 2026")
    assert wb.sheets[0].name == "Data 2026"
    assert other.cells[(0, 0)].formula == "='Data 2026'!A1*2"

    view.grid.undo()
    assert wb.sheets[0].name == "Sheet1"
    assert other.cells[(0, 0)].formula == "=Sheet1!A1*2"
    assert bar.tab_text(0) == "Sheet1"


def test_name_box_defines_and_jumps_to_names(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    fb = view.formula_bar
    _select(win, 0, 0, 3, 0)
    fb.name_box.setText("Amounts")
    fb._on_name_box_return()
    assert defined_names.lookup(view.workbook, "amounts").ref == "Sheet1!$A$1:$A$4"
    assert view.defined_name_list() == ["Amounts"]

    view.model.cells[(6, 0)] = CellData(formula="=SUM(Amounts)")
    view.workbook.recalculate()
    assert view.model.cells[(6, 0)].value == 10

    _select(win, 9, 9, 9, 9)
    assert view.go_to_name("AMOUNTS")
    pr = view.selection.primary_range
    assert (pr.min_r, pr.min_c, pr.max_r, pr.max_c) == (0, 0, 3, 0)

    menu = fb.names_menu()
    assert [a.text() for a in menu.actions()] == ["Amounts"]

    view.grid.undo()
    assert defined_names.read(view.workbook) == []


def test_name_manager_edits_and_deletes_undoably(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = view.workbook
    assert win.ledger_commands.define_name("First")
    dlg = NameManagerDialog(defined_names.read(wb), ["Sheet1"], "=Sheet1!$B$2")
    dlg.edit_name.setText("Second")
    assert dlg.add_or_update()
    dlg.list.setCurrentRow(0)
    assert dlg.edit_name.text() == "First"
    assert dlg.delete_current()
    assert [d.name for d in dlg.result_names()] == ["Second"]
    dlg.edit_name.setText("A1")
    with patch.object(QMessageBox, "warning") as warn:
        assert not dlg.add_or_update()
    assert warn.called
    dlg.deleteLater()

    def fake_exec(self: NameManagerDialog) -> QDialog.DialogCode:
        self.edit_name.setText("Third")
        self.edit_ref.setText("=Sheet1!$C$1")
        self.add_or_update()
        return QDialog.DialogCode.Accepted

    with patch.object(NameManagerDialog, "exec", fake_exec):
        win.action_registry.trigger_action("defineName")
    assert [d.name for d in defined_names.read(wb)] == ["First", "Third"]
    view.grid.undo()
    assert [d.name for d in defined_names.read(wb)] == ["First"]


def test_inserted_rows_and_names_survive_xlsx_round_trip(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    _select(win, 0, 0, 3, 0)
    assert win.ledger_commands.define_name("Amounts")
    view.model.cells[(6, 0)] = CellData(formula="=SUM(Amounts)")
    _select(win, 2, 0, 2, 0)
    win.action_registry.trigger_action("insertRows")
    assert defined_names.read(view.workbook)[0].ref == "Sheet1!$A$1:$A$5"

    data = write_xlsx(view.workbook)
    back = read_xlsx(data)
    back.recalculate()
    sheet = back.sheets[0]
    # The reader keeps formulas without the leading "=".
    assert sheet.cells[(6, 0)].formula.lstrip("=") == "SUM(A1:A5)"
    assert sheet.cells[(7, 0)].formula.lstrip("=") == "SUM(Amounts)"
    assert sheet.cells[(7, 0)].value == 10
