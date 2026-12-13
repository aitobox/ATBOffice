# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue 603 (L38): every saved Ledger option is read and applied."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import get_app_settings
from atboffice.modules.spreadsheet.dialogs.options_dialog import LedgerOptionsDialog
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.views import autofill
from atboffice.modules.spreadsheet.views.editor_controller import EditorMode
from atboffice.modules.spreadsheet.views.grid_types import HitZone
from atboffice.ui.shell.ledger_window import LedgerWindow


def _save(opts: dict) -> None:
    base = LedgerOptionsDialog().get_options()
    base.update(opts)
    get_app_settings().set_value("ledger/options", json.dumps(base))


@pytest.fixture
def make(qapp: QApplication) -> Iterator:
    wins: list[LedgerWindow] = []

    def _make() -> LedgerWindow:
        w = LedgerWindow()
        w.resize(900, 600)
        w.show()
        w.set_modified(False)
        wins.append(w)
        return w

    yield _make
    for w in wins:
        w.set_modified(False)
        w.close()
        w.deleteLater()


def test_calculation_mode_manual_waits_for_f9(make) -> None:
    _save({"calc_mode": "manual"})
    win = make()
    view = win.spreadsheet_view
    wb = view.workbook
    assert wb.manual_calc
    view.model.set_cell_value(0, 0, 2)
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 1, mode=EditorMode.ENTER, initial_text="=A1*10")
    assert ctrl.commit()
    assert view.model.get_cell_value(0, 1) == 20, "the entered formula is calculated"
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="5")
    assert ctrl.commit()
    assert view.model.get_cell_value(0, 1) == 20, "dependents wait in manual mode"
    view.grid.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_F9, Qt.KeyboardModifier.NoModifier)
    )
    assert view.model.get_cell_value(0, 1) == 50


def test_iteration_solves_a_circular_reference(make, tmp_path: Path) -> None:
    win = make()
    view = win.spreadsheet_view
    opts = win.ledger_options()
    opts.update({"iteration": True, "max_iterations": 100, "max_change": 0.0001})
    win.apply_ledger_options(opts)
    m = view.model
    m.set_cell(0, 0, CellData(formula="B1/2+1"))
    m.set_cell(0, 1, CellData(formula="A1"))
    view.workbook.recalculate()
    assert m.get_cell_value(0, 0) == pytest.approx(2.0, abs=0.01)
    path = tmp_path / "iter.xlsx"
    write_xlsx(view.workbook, str(path))
    assert read_xlsx(str(path)).iteration_settings()[0] is True


def test_display_options_apply_to_the_sheet_and_round_trip(make, tmp_path: Path) -> None:
    win = make()
    view = win.spreadsheet_view
    grid = view.grid
    view.model.set_cell(0, 0, CellData(value=0))
    view.model.set_cell(0, 1, CellData(value=3, formula="1+2"))
    opts = win.ledger_options()
    opts.update(
        {
            "show_formulas": True,
            "show_zeros": False,
            "show_headers": False,
            "show_page_breaks": True,
        }
    )
    win.apply_ledger_options(opts)
    assert grid.show_formulas and not grid.show_zero_values and grid.show_page_breaks
    assert grid.row_header_width == 0 and grid.col_header_height == 0
    fm = grid.fontMetrics()
    from PySide6.QtGui import QFontMetricsF

    fmf = QFontMetricsF(fm)
    assert grid._format_cell_for_paint(view.model.get_cell(0, 0), 0, fmf, 80).text == ""
    assert grid._format_cell_for_paint(view.model.get_cell(0, 1), 3, fmf, 80).text == "=1+2"
    grid.repaint()
    path = tmp_path / "view.xlsx"
    write_xlsx(view.workbook, str(path))
    vs = read_xlsx(str(path)).sheets[0].view_state
    assert vs.show_formulas and not vs.show_zeros and not vs.show_headers


def test_edit_options(make) -> None:
    _save(
        {
            "edit_in_cell": False,
            "drag_and_drop": False,
            "move_on_enter": True,
            "enter_direction": "right",
        }
    )
    win = make()
    view = win.spreadsheet_view
    grid = view.grid
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.EDIT)
    assert not ctrl.in_cell_editor.isVisible(), "F2 edits in the formula bar"
    ctrl.cancel()
    grid.select_at(0, 0)
    r = grid.cell_rect(0, 0)
    hit = grid.hit_test(r.right() + 1, r.bottom() + 1)
    assert hit.zone != HitZone.FILL_HANDLE, "no fill handle without drag-and-drop"
    grid.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    )
    assert grid.selection.active_cell == (0, 1)


def test_new_workbook_options_and_user_name(make) -> None:
    _save(
        {"sheets_count": 4, "default_font": "Courier New", "default_size": "12", "username": "Ada"}
    )
    win = make()
    wb = win.spreadsheet_view.workbook
    assert len(wb.sheets) == 4
    assert all(
        s.default_font_family == "Courier New" and s.default_font_size == 12 for s in wb.sheets
    )
    assert win.ledger_user_name() == "Ada"
    assert win.new_file()
    assert len(win.spreadsheet_view.workbook.sheets) == 4


def test_custom_lists_drive_autofill(make) -> None:
    _save({"custom_lists": [["Alpha", "Beta", "Gamma"]]})
    make()
    assert autofill._match_list("beta") == (["Alpha", "Beta", "Gamma"], 1)
    _save({"custom_lists": []})
    make()
    assert autofill._match_list("beta") is None


def test_error_checking_and_screentips(make) -> None:
    _save({"bg_error_checking": False, "show_screentips": False})
    win = make()
    assert not win.spreadsheet_view.grid.error_checking
    assert win._tooltip_blocker.enabled
    from atboffice.modules.spreadsheet.models.typed_input import number_stored_as_text

    assert number_stored_as_text(CellData(value="42"))
    assert not number_stored_as_text(CellData(value="42", quote_prefix=True))
    assert not number_stored_as_text(CellData(value="abc"))


def test_recalculate_before_save_in_manual_mode(make, tmp_path: Path) -> None:
    _save({"calc_mode": "manual", "recalc_before_save": True})
    win = make()
    view = win.spreadsheet_view
    view.model.set_cell(0, 0, CellData(value=4))
    view.model.set_cell(0, 1, CellData(formula="A1*2"))
    assert view.model.get_cell_value(0, 1) is None
    assert win.save_file(tmp_path / "m.xlsx", confirm_overwrite=False)
    assert view.model.get_cell_value(0, 1) == 8


def test_manual_calculation_survives_opening_a_file(make, tmp_path: Path) -> None:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    _save({"calc_mode": "manual"})
    win = make()
    win.spreadsheet_view.workbook = WorkbookModel()
    assert win.spreadsheet_view.workbook.manual_calc
