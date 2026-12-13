# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#602 (L31, L32): hide/unhide, drag reorder, grouping, delete confirmation, insert."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.views import sheet_tab_ops
from atboffice.modules.spreadsheet.views.editor_controller import EditorMode
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.resize(900, 600)
    w.show()
    w.set_modified(False)
    wb = w.spreadsheet_view.workbook
    while len(wb.sheets) < 3:
        wb.add_sheet()
    wb.set_active_sheet_index(0)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _bar(win: LedgerWindow):
    return win.spreadsheet_view.sheet_tab_bar


def _names(win: LedgerWindow) -> list[str]:
    return [s.name for s in win.spreadsheet_view.workbook.sheets]


def test_hide_and_unhide_with_undo(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    bar = _bar(win)
    wb = bar.workbook
    name = wb.sheets[0].name
    assert bar.hide_sheet(0)
    assert sheet_tab_ops.is_hidden(wb.sheets[0])
    assert wb.active_sheet_index == 1, "the next visible sheet becomes active"
    bar.repaint()
    assert bar._strip._tab_rects[0].isEmpty(), "a hidden sheet shows no tab"
    win.spreadsheet_view.grid.undo()
    assert not sheet_tab_ops.is_hidden(wb.sheets[0])
    win.spreadsheet_view.grid.redo()
    monkeypatch.setattr(sheet_tab_ops, "ask_unhide_sheet", lambda names, parent=None: names[0])
    assert bar.hidden_sheet_names() == [name]
    assert bar.unhide_sheet()
    assert not sheet_tab_ops.is_hidden(wb.sheets[0]) and wb.active_sheet_index == 0


def test_last_visible_sheet_cannot_be_hidden(win: LedgerWindow) -> None:
    bar = _bar(win)
    assert bar.hide_sheet(0) and bar.hide_sheet(1)
    assert not bar.hide_sheet(2)


def test_hidden_state_round_trips(win: LedgerWindow, tmp_path: Path) -> None:
    bar = _bar(win)
    bar.hide_sheet(1)
    path = tmp_path / "hidden.xlsx"
    write_xlsx(bar.workbook, str(path))
    wb2 = read_xlsx(str(path))
    assert [s.extra.get("sheet_state") for s in wb2.sheets][:3] == [None, "hidden", None]


def test_drag_reorders_and_ctrl_drag_copies(win: LedgerWindow) -> None:
    bar = _bar(win)
    before = _names(win)
    assert bar.finish_tab_drag(0, 3)
    assert _names(win) == [before[1], before[2], before[0]]
    win.spreadsheet_view.grid.undo()
    assert _names(win) == before
    assert bar.finish_tab_drag(0, 1, copy=True)
    assert len(_names(win)) == 4 and _names(win)[1].startswith(before[0])


def test_real_mouse_drag_moves_a_tab(win: LedgerWindow) -> None:
    bar = _bar(win)
    strip = bar._strip
    strip.repaint()
    before = _names(win)
    r0, r2 = strip._tab_rects[0], strip._tab_rects[2]
    drop = QPoint(r2.right() - 2, r2.center().y())
    QTest.mousePress(strip, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r0.center())
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(drop),
        QPointF(strip.mapToGlobal(drop)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    strip.mouseMoveEvent(move)
    QTest.mouseRelease(strip, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, drop)
    assert _names(win) == [before[1], before[2], before[0]]


def test_ctrl_and_shift_click_group_sheets_and_typing_fills_the_group(win: LedgerWindow) -> None:
    bar = _bar(win)
    wb = bar.workbook
    bar.click_tab(2, Qt.KeyboardModifier.ControlModifier)
    assert bar.selected_sheet_indices == {0, 2} and wb.active_sheet_index == 2
    bar.click_tab(0, Qt.KeyboardModifier.ShiftModifier)
    assert bar.selected_sheet_indices == {0, 1, 2} and wb.active_sheet_index == 0
    ctrl = win.spreadsheet_view.editor_controller
    ctrl.begin_edit(1, 1, mode=EditorMode.ENTER, initial_text="42")
    assert ctrl.commit()
    assert [s.get_cell_value(1, 1) for s in wb.sheets] == [42, 42, 42]
    win.spreadsheet_view.grid.undo()
    assert [s.get_cell_value(1, 1) for s in wb.sheets] == [None, None, None]
    bar.click_tab(1, Qt.KeyboardModifier.NoModifier)  # a plain click in a full group ungroups
    assert bar.selected_sheet_indices == {1}


def test_delete_sheet_asks_first(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    bar = _bar(win)
    wb = bar.workbook
    wb.sheets[0].set_cell_value(0, 0, "data")
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.No)
    )
    assert not bar.delete_sheet(0)
    assert len(wb.sheets) == 3
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    )
    assert bar.delete_sheet(0)
    assert len(wb.sheets) == 2


def test_insert_worksheet_goes_before_the_active_sheet(win: LedgerWindow) -> None:
    bar = _bar(win)
    wb = bar.workbook
    wb.set_active_sheet_index(1)
    old_second = wb.sheets[1]
    new = bar.insert_sheet()
    assert wb.sheet_index(new) == 1 and wb.sheet_index(old_second) == 2
    win.spreadsheet_view.grid.undo()
    assert new not in wb.sheets
