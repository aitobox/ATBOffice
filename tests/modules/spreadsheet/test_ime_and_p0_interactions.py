# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Ledger native Qt IME, Formula Bar, and P0 interaction fixes."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.models.selection_model import SelectionModel
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.editor_controller import EditorController, EditorMode
from atboffice.modules.spreadsheet.views.formula_bar import FormulaBar
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport


def _make_grid_with_controller(qtbot):
    wb = WorkbookModel()
    model = wb.active_sheet
    selection = SelectionModel()
    fbar = FormulaBar()
    grid = GridViewport(model=model, selection=selection)
    grid.workbook = wb
    ctrl = EditorController(viewport=grid, model=model, selection=selection, formula_bar=fbar)
    grid.editor_controller = ctrl
    qtbot.addWidget(fbar)
    qtbot.addWidget(grid)
    fbar.show()
    grid.resize(800, 500)
    grid.show()
    QApplication.processEvents()
    return wb, model, selection, fbar, grid, ctrl


def test_ledger_direct_cell_ime_and_query(qtbot) -> None:
    _wb, model, selection, _fbar, grid, ctrl = _make_grid_with_controller(qtbot)
    selection.select_cell(1, 1)
    grid.setFocus()
    QApplication.processEvents()

    assert grid.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
    assert grid.inputMethodQuery(Qt.InputMethodQuery.ImEnabled) is True
    rect = grid.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    assert rect is not None and rect.height() >= 16

    # Direct IME composition on selected cell opens InCellEditor without prior F2/dblclick
    ev = QInputMethodEvent("pin", [])
    grid.inputMethodEvent(ev)
    assert ctrl.is_active
    assert ctrl.mode == EditorMode.ENTER

    commit_ev = QInputMethodEvent()
    commit_ev.setCommitString("中文单元格")
    grid.inputMethodEvent(commit_ev)
    assert ctrl.in_cell_editor.text() == "中文单元格"

    assert ctrl.commit()
    assert model.get_cell_value(1, 1) == "中文单元格"


def test_ledger_formula_bar_typing_keeps_focus_and_no_overwrite(qtbot) -> None:
    _wb, model, selection, fbar, _grid, ctrl = _make_grid_with_controller(qtbot)
    selection.select_cell(0, 0)
    fbar.formula_input.setFocus()
    QApplication.processEvents()

    # Typing first char in formula bar must NOT steal focus or selectAll()
    fbar.formula_input.setText("你")
    fbar.text_changed.emit("你")
    assert ctrl.is_active
    assert not ctrl.in_cell_editor.hasFocus()
    assert not ctrl.in_cell_editor.hasSelectedText()

    # Typing second char appends cleanly instead of overwriting first
    fbar.formula_input.setText("你好")
    fbar.text_changed.emit("你好")
    assert ctrl.in_cell_editor.text() == "你好"
    assert ctrl.commit()
    assert model.get_cell_value(0, 0) == "你好"


def test_ledger_click_other_cell_commits_and_whitespace_and_recalc(qtbot) -> None:
    wb, model, selection, _fbar, grid, ctrl = _make_grid_with_controller(qtbot)
    model.set_cell(0, 1, CellData(value=10, formula="A1*2"))
    selection.select_cell(0, 0)

    ctrl.begin_edit(0, 0, mode=EditorMode.EDIT, initial_text="5")
    # Click cell (2, 2) while editing -> commits (0, 0) first!
    c_rect = grid.cell_rect(2, 2)
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(c_rect.center()),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    grid.mousePressEvent(press)
    assert not ctrl.is_active
    assert model.get_cell_value(0, 0) == 5
    assert selection.active_cell == (2, 2)

    # Whitespace preserved on literal commit
    ctrl.begin_edit(0, 2, mode=EditorMode.ENTER, initial_text="  padded  ")
    assert ctrl.commit()
    assert model.get_cell_value(0, 2) == "  padded  "


def test_ledger_delete_undoable_sparse_backtab_shift_enter_and_dv(qtbot) -> None:
    _wb, model, selection, fbar, grid, ctrl = _make_grid_with_controller(qtbot)
    model.set_cell(0, 0, CellData(value="Alpha"))
    model.set_cell(0, 1, CellData(value="Beta"))

    # Whole-row Delete is sparse-safe and undoable
    selection.select_rows(0, 0)
    ev_del = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)
    grid.keyPressEvent(ev_del)
    assert model.get_cell_value(0, 0) is None
    assert model.get_cell_value(0, 1) is None
    assert grid.history.can_undo()
    grid.history.undo()
    assert model.get_cell_value(0, 0) == "Alpha"

    # Shift+Tab (Key_Backtab) inside InCellEditor commits left
    ctrl.begin_edit(0, 1, mode=EditorMode.ENTER, initial_text="Updated")
    ev_backtab = QKeyEvent(
        QKeyEvent.Type.KeyPress, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier
    )
    ctrl.in_cell_editor.keyPressEvent(ev_backtab)
    assert not ctrl.is_active
    assert model.get_cell_value(0, 1) == "Updated"
    assert selection.active_cell == (0, 0)

    # Idle Shift+Enter moves up
    selection.select_cell(2, 0)
    ev_shift_enter = QKeyEvent(
        QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier
    )
    grid.keyPressEvent(ev_shift_enter)
    assert selection.active_cell == (1, 0)

    # Data Validation list dropdown uses formula_bar.set_text (no AttributeError)
    dv = DataValidation(sqref="A1", type="list", formula1='"One,Two"')
    model.data_validations.append(dv)
    selection.select_cell(0, 0)
    grid.viewport().repaint()
    QApplication.processEvents()
    # Smoke-check formula_bar has set_text and not set_cell_value crash path
    fbar.set_text("One")
    assert fbar.formula_input.text() == "One"
