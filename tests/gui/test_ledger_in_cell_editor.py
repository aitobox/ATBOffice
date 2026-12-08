# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#526: multiline in-cell editing, F4, formula assist, validation rollback, row AutoFit."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.models.sheet_model import CellData, RichTextRun
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.views import formula_assist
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


def _press(widget: object, key: Qt.Key, mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier):
    widget.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, mods))  # type: ignore[attr-defined]


def test_formula_assist_helpers() -> None:
    assert formula_assist.completion_prefix("=SU", 3) == "SU"
    assert formula_assist.completion_prefix("=A1+vlo", 7) == "vlo"
    assert formula_assist.completion_prefix('="SU', 4) is None
    assert formula_assist.completion_prefix("SU", 2) is None
    assert formula_assist.completion_prefix("=Sheet1!A", 9) is None
    assert formula_assist.completions("SUM")[0] == "SUM"
    assert "SUMIF" in formula_assist.completions("sum")

    text = "=IF(A1>0,SUM(B1,"
    assert formula_assist.call_context(text, len(text)) == ("SUM", 1)
    assert formula_assist.call_context("=IF(A1,", 7) == ("IF", 1)
    assert formula_assist.call_context('=IF("a,b"', 9) == ("IF", 0)
    assert formula_assist.call_context("=SUM(A1)", 8) is None
    html = formula_assist.signature_html("SUM", 5)
    assert html.startswith("SUM(") and "<b>[number2]</b>" in html


def test_alt_enter_adds_a_line_and_commit_grows_the_row(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    ctrl = view.editor_controller
    grid = view.grid
    default_h = grid.geometry_mapper.row_size(0)
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="first")
    ed = ctrl.in_cell_editor
    h1 = ed.height()
    _press(ed, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)
    ed.insertPlainText("second")
    assert ctrl.is_active
    assert ed.text() == "first\nsecond"
    assert ed.height() > h1

    _press(ed, Qt.Key.Key_Return)
    assert view.model.get_cell_value(0, 0) == "first\nsecond"
    assert grid.geometry_mapper.row_size(0) > default_h

    grid.undo()
    assert view.model.get_cell(0, 0) is None or view.model.get_cell_value(0, 0) is None
    assert grid.geometry_mapper.row_size(0) == default_h


def test_fixed_row_height_is_not_auto_grown(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    grid.geometry_mapper.set_row_height(0, 18)
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="a")
    _press(ctrl.in_cell_editor, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)
    _press(ctrl.in_cell_editor, Qt.Key.Key_Return)
    assert grid.geometry_mapper.row_size(0) == 18


def test_f4_cycles_absolute_references(win: LedgerWindow) -> None:
    ctrl = win.spreadsheet_view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.EDIT, initial_text="=A1+B2")
    ed = ctrl.in_cell_editor
    ed.setCursorPosition(2)
    _press(ed, Qt.Key.Key_F4)
    assert ed.text() == "=$A$1+B2"
    _press(ed, Qt.Key.Key_F4)
    assert ed.text() == "=A$1+B2"
    _press(ed, Qt.Key.Key_F4)
    assert ed.text() == "=$A1+B2"
    _press(ed, Qt.Key.Key_F4)
    assert ed.text() == "=A1+B2"
    ctrl.cancel()


def test_typing_a_formula_offers_functions_and_argument_hint(win: LedgerWindow) -> None:
    ctrl = win.spreadsheet_view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="")
    ed = ctrl.in_cell_editor
    ed.insertPlainText("=VLO")
    assert ed.completion_list.isVisible()
    assert ed.completion_list.item(0).text() == "VLOOKUP"
    _press(ed, Qt.Key.Key_Tab)
    assert ed.text() == "=VLOOKUP("
    assert ctrl.is_active  # Tab took the completion, it did not commit
    assert not ed.completion_list.isVisible()
    assert ed.signature_tip.isVisible()
    assert "<b>lookup_value</b>" in ed.signature_tip.text()
    ed.insertPlainText("A1,")
    assert "<b>table_array</b>" in ed.signature_tip.text()
    _press(ed, Qt.Key.Key_Escape)
    assert not ctrl.is_active
    assert not ed.signature_tip.isVisible()


def test_rejected_validation_leaves_the_cell_untouched(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    sheet.cells[(0, 0)] = CellData(value=5)
    dv = DataValidation(sqref="A1", ranges=[(0, 0, 0, 0)])
    dv.type = "whole"
    dv.operator = "between"
    dv.formula1 = "1"
    dv.formula2 = "10"
    dv.show_error_alert = True
    dv.error_style = "stop"
    sheet.data_validations = [dv]
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="=50*2")
    with patch(
        "atboffice.modules.spreadsheet.dialogs.data_validation_dialog.ValidationAlertDialog.exec",
        return_value=0,
    ):
        assert not ctrl.commit()
    cell = sheet.get_cell(0, 0)
    assert cell.value == 5 and not cell.formula
    ctrl.cancel()


def test_unchanged_rich_text_keeps_its_runs(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    sheet = view.model
    runs = [RichTextRun(text="ab"), RichTextRun(text="cd", bold=True)]
    sheet.cells[(0, 0)] = CellData(value="abcd", rich_runs=runs)
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0)
    assert ctrl.commit()
    assert sheet.get_cell(0, 0).rich_runs is not None
    ctrl.begin_edit(0, 0)
    ctrl.in_cell_editor.setText("changed")
    assert ctrl.commit()
    assert sheet.get_cell(0, 0).rich_runs is None


def test_autofit_rows_measures_wrapped_cells_and_undoes(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    sheet = view.model
    sheet.cells[(2, 150)] = CellData(
        value="a long sentence that has to wrap over several lines", wrap_text=True
    )
    grid.geometry_mapper.set_col_width(150, 60)
    view.selection.select_cell(2, 0)
    grid.autofit_selected_rows()
    tall = grid.geometry_mapper.row_size(2)
    assert tall > 40  # column 150 counts and wraps
    assert win.is_modified
    grid.undo()
    assert grid.geometry_mapper.row_size(2) != tall
