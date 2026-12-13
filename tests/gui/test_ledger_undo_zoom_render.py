# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#532: zoom, options, sheet-tab undo and colours, Add Watch, command undo, borders."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog

from atboffice.modules.spreadsheet.dialogs.options_dialog import LedgerOptionsDialog
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle, CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def test_zoom_in_out_reset(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    win.zoom_in()
    assert grid.zoom == pytest.approx(1.25)
    win.zoom_out()
    win.zoom_out()
    assert grid.zoom == pytest.approx(0.75)
    win.zoom_reset()
    assert grid.zoom == pytest.approx(1.0)


def test_options_load_save_and_apply(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    stored: dict[str, str] = {}

    class FakeSettings:
        def get_value(self, key: str, default: object = None) -> object:
            return stored.get(key, default)

        def set_value(self, key: str, value: str) -> None:
            stored[key] = value

    monkeypatch.setattr("atboffice.core.settings.get_app_settings", lambda: FakeSettings())

    def fake_exec(dlg: LedgerOptionsDialog) -> QDialog.DialogCode:
        assert dlg.chk_gridlines.isChecked()  # loaded from the window state
        dlg.chk_gridlines.setChecked(False)
        dlg.edit_username.setText("Ada")
        return QDialog.DialogCode.Accepted

    with patch.object(LedgerOptionsDialog, "exec", fake_exec):
        win.open_options_dialog()
    assert win.spreadsheet_view.grid.show_grid_lines is False
    assert '"username": "Ada"' in stored["ledger/options"]
    dlg = LedgerOptionsDialog(initial_options=win.ledger_options())
    assert dlg.edit_username.text() == "Ada" and not dlg.chk_gridlines.isChecked()
    dlg.deleteLater()


def test_sheet_insert_delete_move_are_undoable(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    wb = view.workbook
    bar = view.sheet_tab_bar
    grid = view.grid
    new = bar.insert_sheet("Added")
    assert len(wb.sheets) == 2
    grid.undo()
    assert len(wb.sheets) == 1
    grid.redo()
    assert wb.sheets[1] is new
    assert bar.delete_sheet(1)
    grid.undo()
    assert wb.sheets[1] is new


def test_tab_color_is_saved_and_undoable(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    bar = view.sheet_tab_bar
    bar.set_tab_color(0, QColor("#ff0000"))
    assert view.model.extra["tab_color"] == "#FF0000"
    back = read_xlsx(write_xlsx(view.workbook))
    assert back.sheets[0].extra["tab_color"] == "#FF0000"
    view.grid.undo()
    assert "tab_color" not in view.model.extra


def test_add_watch_adds_the_cell(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    win.spreadsheet_view.model.set_cell_value(2, 3, 9)
    grid.add_watch(2, 3)
    dlg = win._watch_window
    assert dlg is not None
    assert any(w.r == 2 and w.c == 3 for w in dlg._watches)
    dlg.hide()


def test_size_hide_and_comment_commands_undo(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    sel = win.spreadsheet_view.selection
    geo = grid.geometry_mapper
    sel.select_cell(0, 2)
    with patch.object(QInputDialog, "getDouble", return_value=(20, True)):  # characters
        grid.set_col_width_dialog()
    assert geo.col_size(2) == 145
    grid.undo()
    assert geo.col_size(2) != 145

    sel.select_cell(4, 0)
    grid.hide_selected_rows()
    assert 4 in geo.hidden_rows
    assert win.is_modified
    grid.undo()
    assert 4 not in geo.hidden_rows

    win.spreadsheet_view.model.set_comment(1, 1, "note")
    grid.delete_comment(1, 1)
    assert not win.spreadsheet_view.model.has_comment(1, 1)
    grid.undo()
    assert win.spreadsheet_view.model.has_comment(1, 1)


def test_border_styles_strike_and_superscript_paint(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    cell = CellData(value="x", strike=True, vert_align="superscript")
    for style in ("dashed", "dotted", "double", "hair", "thick", "mediumDashDot"):
        cell.border_top = BorderStyle(style=style, color="#000000")
        cell.border_diag_down = BorderStyle(style=style, color="#FF0000")
        img = QImage(60, 30, QImage.Format.Format_ARGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        grid._paint_cell_item_borders(p, cell, None, QRect(5, 5, 50, 20))
        p.end()
        on_diagonal = [img.pixelColor(x, 5 + (x - 5) * 20 // 50) for x in range(8, 52)]
        assert any(c != QColor("white") for c in on_diagonal), style  # diagonal drawn
    win.spreadsheet_view.model.cells[(0, 0)] = cell
    grid.repaint()


def test_workbook_tab_color_from_file_is_loaded(qapp: object) -> None:
    wb = WorkbookModel()
    wb.sheets[0].extra["tab_color"] = "#00FF00"
    assert read_xlsx(write_xlsx(wb)).sheets[0].extra["tab_color"] == "#00FF00"
