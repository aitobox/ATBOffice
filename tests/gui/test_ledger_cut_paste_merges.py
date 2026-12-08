# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#525: cut/paste move semantics, Paste Special link/validation, merged-cell interaction."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.models import structure
from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
from atboffice.modules.spreadsheet.models.sheet_model import CellComment, CellData
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.autofill import AutoFillEngine
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _select(win: LedgerWindow, r1: int, c1: int, r2: int, c2: int) -> None:
    sel = win.spreadsheet_view.selection
    sel.select_cell(r1, c1)
    sel.extend_to(r2, c2)


def _key(grid: object, key: Qt.Key, mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier):
    grid.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, mods))  # type: ignore[attr-defined]


def test_move_cells_keeps_formula_targets_and_rewrites_dependents(qapp: object) -> None:
    wb = WorkbookModel()
    wb.add_sheet("Other")
    s = wb.sheets[0]
    s.cells[(0, 0)] = CellData(value=2)
    s.cells[(0, 1)] = CellData(formula="=A1*10")  # inside the block, points inside
    s.cells[(0, 2)] = CellData(formula="=Z9")  # inside the block, points outside
    s.cells[(5, 0)] = CellData(formula="=A1+B1")  # outside, points into the block
    s.cells[(3, 3)] = CellData(value="overwritten")
    s.cells[(6, 0)] = CellData(formula="=D4")  # points at a cell the paste overwrites
    s.comments = {(0, 0): CellComment(text="note")}
    s.merges = [(0, 1, 0, 2)]
    wb.sheets[1].cells[(0, 0)] = CellData(formula="=Sheet1!B1")

    structure.move_cells(wb, s, (0, 0, 0, 2), s, 3, 3)

    assert (0, 0) not in s.cells and s.cells[(3, 3)].value == 2
    assert s.cells[(3, 4)].formula == "=D4*10"
    assert s.cells[(3, 5)].formula == "=Z9"
    assert s.cells[(5, 0)].formula == "=D4+E4"
    assert "#REF!" in s.cells[(6, 0)].formula
    assert wb.sheets[1].cells[(0, 0)].formula == "=Sheet1!E4"
    assert set(s.comments) == {(3, 3)}
    assert s.merges == [(3, 4, 3, 5)]


def test_overlapping_cut_paste_keeps_destination_and_undoes(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    sheet = view.model
    for r in range(3):
        sheet.cells[(r, 0)] = CellData(value=r + 1)
    sheet.cells[(5, 0)] = CellData(formula="=SUM(A1:A3)")
    view.workbook.recalculate()
    _select(win, 0, 0, 2, 0)
    grid.cut()
    view.selection.select_cell(1, 0)  # overlaps the source
    grid.paste()

    assert [sheet.get_cell_value(r, 0) for r in range(4)] == [None, 1, 2, 3]
    assert sheet.cells[(5, 0)].formula == "=SUM(A2:A4)"
    assert sheet.cells[(5, 0)].value == 6
    assert win.is_modified
    assert grid._internal_clipboard is None

    grid.undo()
    assert [sheet.get_cell_value(r, 0) for r in range(3)] == [1, 2, 3]
    assert sheet.cells[(5, 0)].formula == "=SUM(A1:A3)"


def test_cut_paste_to_another_sheet(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = view.workbook
    wb.add_sheet("Target")
    view.set_active_sheet_index(0)
    sheet = view.model
    sheet.cells[(0, 0)] = CellData(value=7)
    sheet.cells[(1, 0)] = CellData(formula="=A1")
    sheet.cells[(0, 1)] = CellData(formula="=A1+C9")  # moves too; C9 stays on Sheet1
    _select(win, 0, 0, 0, 1)
    view.grid.cut()
    view.set_active_sheet_index(1)
    view.selection.select_cell(2, 2)
    view.grid.paste()
    assert wb.sheets[1].get_cell_value(2, 2) == 7
    assert wb.sheets[1].cells[(2, 3)].formula == "=Target!C3+Sheet1!C9"
    assert sheet.cells[(1, 0)].formula == "=Target!C3"


def test_copy_paste_brings_merges_and_comments(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    sheet.cells[(0, 0)] = CellData(value="head")
    sheet.merges = [(0, 0, 0, 1)]
    sheet.comments = {(0, 0): CellComment(text="c")}
    _select(win, 0, 0, 0, 1)
    view.grid.copy()
    view.selection.select_cell(4, 4)
    view.grid.paste()
    assert (4, 4, 4, 5) in sheet.merges
    assert sheet.get_comment(4, 4).text == "c"
    view.grid.undo()
    assert sheet.merges == [(0, 0, 0, 1)] and (4, 4) not in sheet.comments


def test_paste_link_quotes_sheet_names(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = view.workbook
    wb.rename_sheet(0, "My Data")
    wb.add_sheet("Report")
    view.set_active_sheet_index(0)
    view.model.cells[(0, 0)] = CellData(value=5)
    _select(win, 0, 0, 0, 0)
    view.grid.copy()
    view.set_active_sheet_index(1)
    view.selection.select_cell(0, 0)
    view.grid.paste_special({"what": "all", "link": True})
    cell = wb.sheets[1].cells[(0, 0)]
    assert cell.formula == "='My Data'!A1"
    assert cell.value == 5


def test_paste_validation_targets_the_destination(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    rule = DataValidation(sqref="A1", ranges=[(0, 0, 0, 0)])
    rule.type = "whole"
    sheet.data_validations = [rule]
    _select(win, 0, 0, 0, 0)
    view.grid.copy()
    view.selection.select_cell(3, 2)
    view.grid.paste_special({"what": "validation"})
    got = sheet.get_validation_at(3, 2)
    assert got is not None and got is not rule and got.ranges == [(3, 2, 3, 2)]
    assert sheet.get_validation_at(0, 0) is rule
    view.grid.undo()
    assert sheet.get_validation_at(3, 2) is None


def test_merged_cells_snap_selection_and_navigation(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    view.model.merges = [(1, 1, 2, 3)]  # B2:D3

    grid.select_at(2, 2)
    assert view.selection.active_cell == (1, 1)
    pr = view.selection.primary_range
    assert (pr.min_r, pr.min_c, pr.max_r, pr.max_c) == (1, 1, 2, 3)

    _key(grid, Qt.Key.Key_Right)
    assert view.selection.active_cell == (1, 4)
    _key(grid, Qt.Key.Key_Left)
    assert view.selection.active_cell == (1, 1)
    _key(grid, Qt.Key.Key_Down)
    assert view.selection.active_cell == (3, 1)

    view.selection.select_cell(0, 0)
    grid.extend_selection_to(1, 1)
    pr = view.selection.primary_range
    assert (pr.min_r, pr.min_c, pr.max_r, pr.max_c) == (0, 0, 2, 3)

    # Typing into an interior cell lands in the anchor.
    view.editor_controller.begin_edit(2, 3)
    assert (view.editor_controller.active_row, view.editor_controller.active_col) == (1, 1)
    view.editor_controller.cancel()


def test_autofill_repeats_merged_blocks(qapp: object) -> None:
    wb = WorkbookModel()
    s = wb.sheets[0]
    s.cells[(0, 0)] = CellData(value="a")
    s.merges = [(0, 0, 0, 1), (5, 0, 5, 0)]
    AutoFillEngine.auto_fill(s, SelectionRange(0, 0, 1, 1), SelectionRange(0, 0, 6, 1))
    assert sorted(s.merges) == [(0, 0, 0, 1), (2, 0, 2, 1), (4, 0, 4, 1), (6, 0, 6, 1)]
