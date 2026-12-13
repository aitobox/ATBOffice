# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#597 (L16, L18): Excel grid keys and Enter/Tab cycling inside a selection."""

from __future__ import annotations

import datetime
from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
from atboffice.modules.spreadsheet.views.editor_controller import EditorMode
from atboffice.ui.shell.ledger_window import LedgerWindow

M = Qt.KeyboardModifier
K = Qt.Key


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


def _press(widget: object, key: Qt.Key, mods: Qt.KeyboardModifier = M.NoModifier, text: str = ""):
    widget.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, mods, text))  # type: ignore[attr-defined]


def _fill(grid, cells: dict[tuple[int, int], object]) -> None:
    for (r, c), v in cells.items():
        grid.model.set_cell_value(r, c, v)


def test_ctrl_arrow_jumps_and_ctrl_shift_arrow_extends(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    _fill(grid, {(0, 0): 1, (0, 1): 2, (0, 2): 3, (1, 0): 4, (2, 0): 5})
    grid.select_at(0, 0)
    _press(grid, K.Key_Right, M.ControlModifier)
    assert grid.selection.active_cell == (0, 2)
    grid.select_at(0, 0)
    _press(grid, K.Key_Down, M.ControlModifier | M.ShiftModifier)
    rg = grid.selection.primary_range
    assert (rg.min_r, rg.min_c, rg.max_r, rg.max_c) == (0, 0, 2, 0)


def test_home_ctrl_home_ctrl_end(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    _fill(grid, {(4, 2): "x", (7, 1): "y"})
    grid.select_at(5, 6)
    _press(grid, K.Key_Home)
    assert grid.selection.active_cell == (5, 0)
    _press(grid, K.Key_End, M.ControlModifier)
    assert grid.selection.active_cell == (7, 2)
    _press(grid, K.Key_Home, M.ControlModifier)
    assert grid.selection.active_cell == (0, 0)
    _press(grid, K.Key_End, M.ControlModifier | M.ShiftModifier)
    rg = grid.selection.primary_range
    assert (rg.min_r, rg.min_c, rg.max_r, rg.max_c) == (0, 0, 7, 2)


def test_page_down_and_page_up_move_by_a_screen(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.select_at(0, 1)
    _press(grid, K.Key_PageDown)
    r, c = grid.selection.active_cell
    assert r > 5 and c == 1
    _press(grid, K.Key_PageUp)
    assert grid.selection.active_cell == (0, 1)


def test_ctrl_page_down_switches_sheets_skipping_hidden(win: LedgerWindow) -> None:
    wb = win.spreadsheet_view.grid._resolve_workbook()
    while len(wb.sheets) < 3:
        wb.add_sheet()
    wb.sheets[1].extra["sheet_state"] = "hidden"
    wb.set_active_sheet_index(0)
    _press(win.spreadsheet_view.grid, K.Key_PageDown, M.ControlModifier)
    assert wb.active_sheet_index == 2
    _press(win.spreadsheet_view.grid, K.Key_PageUp, M.ControlModifier)
    assert wb.active_sheet_index == 0
    _press(win.spreadsheet_view.grid, K.Key_PageUp, M.ControlModifier)
    assert wb.active_sheet_index == 0


def test_shift_space_selects_row_ctrl_space_selects_column(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.select_at(3, 4)
    _press(grid, K.Key_Space, M.ShiftModifier, " ")
    rg = grid.selection.primary_range
    assert (rg.min_r, rg.max_r, rg.min_c, rg.max_c) == (3, 3, 0, grid.selection.max_cols - 1)
    assert not win.spreadsheet_view.editor_controller.is_active
    grid.select_at(3, 4)
    _press(grid, K.Key_Space, M.ControlModifier, " ")
    rg = grid.selection.primary_range
    assert (rg.min_c, rg.max_c, rg.min_r, rg.max_r) == (4, 4, 0, grid.selection.max_rows - 1)


def test_ctrl_semicolon_enters_date_and_ctrl_shift_colon_enters_time(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    grid.select_at(0, 0)
    _press(grid, K.Key_Semicolon, M.ControlModifier, ";")
    ctrl = view.editor_controller
    assert ctrl.is_active
    today = datetime.date.today()
    assert ctrl.in_cell_editor.text() == f"{today.year}/{today.month}/{today.day}"
    ctrl.cancel()
    _press(grid, K.Key_Colon, M.ControlModifier | M.ShiftModifier, ":")
    assert ctrl.is_active
    text = ctrl.in_cell_editor.text()
    hh, mm = text.split(":")
    assert hh.isdigit() and len(mm) == 2


def test_ctrl_enter_fills_the_selection(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    grid.select_at(0, 0)
    grid.extend_selection_to(2, 1)
    grid.selection.set_active_cell(0, 0)
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="7")
    _press(ctrl.in_cell_editor, K.Key_Return, M.ControlModifier)
    assert not ctrl.is_active
    for r in range(3):
        for c in range(2):
            assert grid.model.get_cell_value(r, c) == 7
    assert grid.selection.active_cell == (0, 0)
    grid.undo()
    assert grid.model.get_cell_value(2, 1) is None


@pytest.mark.parametrize(
    ("key", "mods", "action_id"),
    [
        (K.Key_F4, M.NoModifier, "redo"),
        (K.Key_F5, M.NoModifier, "goTo"),
        (K.Key_F11, M.NoModifier, "chartWizard"),
        (K.Key_Equal, M.AltModifier, "autoSum"),
    ],
)
def test_function_keys_route_to_window_commands(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch, key: Qt.Key, mods, action_id: str
) -> None:
    called: list[str] = []
    monkeypatch.setattr(
        win.action_registry, "trigger_action", lambda aid: called.append(aid) or True
    )
    _press(win.spreadsheet_view.grid, key, mods)
    assert called == [action_id]


def test_f9_recalculates(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    wb = win.spreadsheet_view.grid._resolve_workbook()
    calls: list[int] = []
    monkeypatch.setattr(wb, "recalculate", lambda **_k: calls.append(1))
    _press(win.spreadsheet_view.grid, K.Key_F9)
    assert calls


def test_goto_handler_selects_reference(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    from atboffice.modules.spreadsheet.dialogs import goto_dialog

    monkeypatch.setattr(goto_dialog, "ask_goto_reference", lambda *a, **k: "C5:D6")
    assert win.action_registry.has_command("goTo")
    win.action_registry.trigger_action("goTo")
    rg = win.spreadsheet_view.grid.selection.primary_range
    assert (rg.min_r, rg.min_c, rg.max_r, rg.max_c) == (4, 2, 5, 3)


def test_enter_and_tab_cycle_inside_a_selection(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.select_at(0, 0)
    grid.extend_selection_to(1, 1)
    grid.selection.set_active_cell(0, 0)
    seen = []
    for _ in range(4):
        _press(grid, K.Key_Return)
        seen.append(grid.selection.active_cell)
    assert seen == [(1, 0), (0, 1), (1, 1), (0, 0)]
    rg = grid.selection.primary_range
    assert (rg.min_r, rg.min_c, rg.max_r, rg.max_c) == (0, 0, 1, 1)
    seen = []
    for _ in range(4):
        _press(grid, K.Key_Tab)
        seen.append(grid.selection.active_cell)
    assert seen == [(0, 1), (1, 0), (1, 1), (0, 0)]
    _press(grid, K.Key_Return, M.ShiftModifier)
    assert grid.selection.active_cell == (1, 1)


def test_editor_commit_cycles_inside_a_selection(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    grid.select_at(0, 0)
    grid.extend_selection_to(1, 1)
    grid.selection.set_active_cell(1, 1)
    ctrl = view.editor_controller
    ctrl.begin_edit(1, 1, mode=EditorMode.ENTER, initial_text="5")
    _press(ctrl.in_cell_editor, K.Key_Return)
    assert grid.model.get_cell_value(1, 1) == 5
    assert grid.selection.active_cell == (0, 0)
    assert len(grid.selection.ranges) == 1
    assert grid.selection.primary_range == SelectionRange(0, 0, 1, 1)


def test_tab_then_enter_returns_to_the_starting_column(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    grid = view.grid
    ctrl = view.editor_controller
    grid.select_at(2, 1)
    for text in ("a", "b"):
        r, c = grid.selection.active_cell
        ctrl.begin_edit(r, c, mode=EditorMode.ENTER, initial_text=text)
        _press(ctrl.in_cell_editor, K.Key_Tab)
    assert grid.selection.active_cell == (2, 3)
    ctrl.begin_edit(2, 3, mode=EditorMode.ENTER, initial_text="c")
    _press(ctrl.in_cell_editor, K.Key_Return)
    assert grid.selection.active_cell == (3, 1)
    # Grid-only Tab/Enter does the same; a click in between breaks the chain.
    _press(grid, K.Key_Tab)
    _press(grid, K.Key_Return)
    assert grid.selection.active_cell == (4, 1)
    _press(grid, K.Key_Tab)
    grid.select_at(6, 5)
    _press(grid, K.Key_Return)
    assert grid.selection.active_cell == (7, 5)
