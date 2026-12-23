# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #557: shortcuts mean one thing per editor, and every advertised key works."""

from __future__ import annotations

import collections

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication

from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow

CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier
NONE = Qt.KeyboardModifier.NoModifier


def _make(cls):
    win = cls()
    win.show()
    QApplication.processEvents()
    return win


@pytest.fixture
def windows(qapp):
    made: list = []

    def factory(cls):
        win = _make(cls)
        made.append(win)
        return win

    yield factory
    for win in made:
        win.set_modified(False)
        win.close()
        win.deleteLater()


def _key_owners(win) -> dict[str, set[int]]:
    """Every enabled action or shortcut that answers each key in this window."""
    owners: dict[str, set[int]] = collections.defaultdict(set)
    for action in win.findChildren(QAction):
        if not action.isEnabled():
            continue
        for seq in action.shortcuts():
            if seq.toString():
                owners[seq.toString()].add(id(action))
    for sc in win.findChildren(QShortcut):
        if sc.isEnabled() and sc.key().toString():
            owners[sc.key().toString()].add(id(sc))
    return owners


def _action_keys(win, action_id: str) -> list[str]:
    action = win.menu_bar.action_map[action_id]
    return [s.toString() for s in action.shortcuts() if s.toString()]


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_no_key_has_two_owners(windows, cls):
    win = windows(cls)
    dupes = {k: v for k, v in _key_owners(win).items() if len(v) > 1}
    assert dupes == {}


def test_ctrl_d_is_font_only_in_quire(windows):
    assert _action_keys(windows(QuireWindow), "format_font") == ["Ctrl+D"]
    assert _action_keys(windows(LedgerWindow), "format_font") == []
    assert _action_keys(windows(LecternWindow), "format_font") == []


def test_shift_f3_is_insert_function_only_in_ledger(windows):
    assert _action_keys(windows(LedgerWindow), "insert_function") == ["Shift+F3"]
    assert _action_keys(windows(QuireWindow), "insert_function") == []
    assert _action_keys(windows(LecternWindow), "insert_function") == []


def test_ledger_leaves_excel_keys_to_the_grid(windows):
    owners = _key_owners(windows(LedgerWindow))
    for key in ("Ctrl+D", "Ctrl+R", "Ctrl+L", "Ctrl+0", "Ctrl+9", "Ctrl+-"):
        assert key not in owners, key


def _press(grid, key, mods=NONE, text=""):
    grid.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, mods, text))


def _select(win, r1, c1, r2, c2):
    sel = win.spreadsheet_view.selection
    sel.select_cell(r1, c1)
    sel.extend_to(r2, c2)


def test_ledger_ctrl_d_fills_down_and_undoes(windows):
    win = windows(LedgerWindow)
    grid = win.spreadsheet_view.grid
    model = win.spreadsheet_view.model
    model.set_cell_value(0, 0, "top")
    model.set_cell_value(0, 1, 7)
    _select(win, 0, 0, 3, 1)
    _press(grid, Qt.Key.Key_D, CTRL)
    assert [model.get_cell_value(r, 0) for r in range(4)] == ["top"] * 4
    assert [model.get_cell_value(r, 1) for r in range(4)] == [7] * 4
    grid.undo()
    assert model.get_cell_value(2, 0) in (None, "")


def test_ledger_ctrl_d_on_one_cell_copies_from_above(windows):
    win = windows(LedgerWindow)
    grid = win.spreadsheet_view.grid
    model = win.spreadsheet_view.model
    model.set_cell_value(4, 2, "above")
    _select(win, 5, 2, 5, 2)
    _press(grid, Qt.Key.Key_D, CTRL)
    assert model.get_cell_value(5, 2) == "above"


def test_ledger_ctrl_r_fills_right(windows):
    win = windows(LedgerWindow)
    grid = win.spreadsheet_view.grid
    model = win.spreadsheet_view.model
    model.set_cell_value(1, 0, "left")
    _select(win, 1, 0, 1, 3)
    _press(grid, Qt.Key.Key_R, CTRL)
    assert [model.get_cell_value(1, c) for c in range(4)] == ["left"] * 4
    grid.undo()
    assert model.get_cell_value(1, 3) in (None, "")


@pytest.mark.parametrize(
    ("key", "mods", "handler"),
    [
        (Qt.Key.Key_0, CTRL, "hide_selected_cols"),
        (Qt.Key.Key_9, CTRL, "hide_selected_rows"),
        (Qt.Key.Key_ParenRight, CTRL | SHIFT, "unhide_selected_cols"),
        (Qt.Key.Key_ParenLeft, CTRL | SHIFT, "unhide_selected_rows"),
        (Qt.Key.Key_Plus, CTRL | SHIFT, "insert_cells_dialog"),
        (Qt.Key.Key_Minus, CTRL, "delete_cells_dialog"),
        (Qt.Key.Key_L, CTRL, "create_list"),
        (Qt.Key.Key_Down, ALT, "pick_list"),
    ],
)
def test_context_menu_hint_keys_reach_their_command(windows, monkeypatch, key, mods, handler):
    win = windows(LedgerWindow)
    grid = win.spreadsheet_view.grid
    calls: list[str] = []
    monkeypatch.setattr(grid, handler, lambda *a, **k: calls.append(handler))
    _press(grid, key, mods)
    assert calls == [handler]


def test_shift_f2_inserts_or_edits_comment(windows, monkeypatch):
    win = windows(LedgerWindow)
    grid = win.spreadsheet_view.grid
    calls: list[tuple] = []
    monkeypatch.setattr(grid, "insert_comment", lambda r, c: calls.append(("insert", r, c)))
    monkeypatch.setattr(grid, "edit_comment", lambda r, c: calls.append(("edit", r, c)))
    _select(win, 2, 1, 2, 1)
    _press(grid, Qt.Key.Key_F2, SHIFT)
    grid.model.set_comment(2, 1, "note", visible=True)
    _press(grid, Qt.Key.Key_F2, SHIFT)
    assert calls == [("insert", 2, 1), ("edit", 2, 1)]


# Keys the grid's own keyPressEvent has always handled (Delete clears contents).
GRID_KEYS = {"Del"}


def test_grid_context_menu_hints_are_all_handled(windows):
    """Every key printed in the grid's context menus is answered by the grid or the window."""
    win = windows(LedgerWindow)
    grid = win.spreadsheet_view.grid
    window_keys = set(_key_owners(win))
    menus = (
        grid._build_cell_menu(0, 0),
        grid._build_col_header_menu(0),
        grid._build_row_header_menu(0),
    )
    hints = sorted({a.shortcut().toString() for m in menus for a in m.actions()} - {""})
    assert "Ctrl+Shift+(" in hints
    unhandled = []
    for hint in hints:
        combo = QKeySequence(hint)[0]
        event = QKeyEvent(QEvent.Type.KeyPress, combo.key(), combo.keyboardModifiers())
        if hint in GRID_KEYS or QKeySequence(hint).toString() in window_keys:
            continue
        if grid.excel_shortcut_command(event) is None:
            unhandled.append(hint)
    assert unhandled == []
