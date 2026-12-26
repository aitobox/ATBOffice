# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A protected sheet warns once per attempt, in the UI's own words, and greys commands (#1025)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.views import grid_viewport
from atboffice.ui.shell.ledger_protection import COMMAND_PERMISSIONS
from atboffice.ui.shell.ledger_window import LedgerWindow

DOCS = Path(__file__).parents[1] / "docs" / "excel" / "xlsx"


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _protect(win: LedgerWindow, **permissions: bool) -> None:
    assert win.run_ledger_command("ledger.protect.sheet", {"permissions": permissions})


def test_typing_a_word_warns_once(win: LedgerWindow, monkeypatch) -> None:
    clock = [100.0]
    monkeypatch.setattr(grid_viewport.time, "monotonic", lambda: clock[0])
    _protect(win)
    grid = win.spreadsheet_view.grid
    grid.selection.select_cell(0, 0)
    with patch.object(QMessageBox, "warning") as warn:
        for ch in "Quarterly report 2026":
            QTest.keyClicks(grid, ch)
            clock[0] += 0.3
        assert warn.call_count == 1
        assert not win.spreadsheet_view.editor_controller.is_active
        clock[0] += grid_viewport.TYPING_PAUSE_S + 1  # a new attempt is answered again
        QTest.keyClicks(grid, "x")
        assert warn.call_count == 2
        grid.selection.select_cell(3, 3)  # and so is another cell
        QTest.keyClicks(grid, "yz")
        assert warn.call_count == 3
        QTest.keyClick(grid, Qt.Key.Key_F2)
        assert warn.call_count == 4
    assert win.spreadsheet_view.model.get_cell(0, 0) is None


def test_the_warning_time_is_not_a_pause(win: LedgerWindow, monkeypatch) -> None:
    clock = [100.0]
    monkeypatch.setattr(grid_viewport.time, "monotonic", lambda: clock[0])
    _protect(win)
    grid = win.spreadsheet_view.grid
    grid.selection.select_cell(0, 0)

    def read_slowly(*_args) -> None:
        clock[0] += 30

    with patch.object(QMessageBox, "warning", side_effect=read_slowly) as warn:
        QTest.keyClicks(grid, "abc")
    assert warn.call_count == 1


def test_formula_bar_typing_warns_once(win: LedgerWindow) -> None:
    _protect(win)
    view = win.spreadsheet_view
    view.selection.select_cell(0, 0)
    with patch.object(QMessageBox, "warning") as warn:
        for text in ("a", "b", "c"):
            view.formula_bar.formula_input.setText(text)
    assert warn.call_count == 1
    assert view.formula_bar.formula_input.text() == ""


def test_unlocked_cells_still_take_typing(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    view.model.set_cell(0, 1, CellData(value=None, locked=False))
    _protect(win)
    view.selection.select_cell(0, 1)
    with patch.object(QMessageBox, "warning") as warn:
        QTest.keyClicks(view.grid, "7")
        assert view.editor_controller.is_active
        assert view.editor_controller.commit()
    assert not warn.called
    assert view.model.get_cell(0, 1).value == 7


@pytest.mark.parametrize(
    ("style", "expected", "absent"),
    [("ribbon", "审阅 > 撤消工作表保护", "工具"), ("classic", "“工具”菜单的“保护”子菜单", "审阅")],
)
def test_the_warning_names_the_menus_on_screen(win: LedgerWindow, style, expected, absent) -> None:
    win.set_theme("blue", style=style)
    _protect(win)
    win.spreadsheet_view.selection.select_cell(0, 0)
    with patch.object(QMessageBox, "warning") as warn:
        win.spreadsheet_view.grid.guard_protect(cell_edit=True)
        win.run_ledger_command("ledger.cell.set_values", {"range": "A1", "values": [[1]]})
    texts = [call.args[2] for call in warn.call_args_list]
    assert len(texts) == 2
    for text in texts:
        assert expected in text
        assert absent not in text


def test_protection_greys_commands_and_undo_brings_them_back(win: LedgerWindow) -> None:
    win.set_theme("blue", style="ribbon")
    reg = win.action_registry
    missing = [aid for aid in COMMAND_PERMISSIONS if not reg.has_action(aid)]
    assert missing == []
    before = {aid: reg.is_enabled(aid) for aid in COMMAND_PERMISSIONS}
    assert all(before.values())
    boxes = win._format_widgets  # font, size, number format and both colours on the Ribbon
    assert len(boxes) >= 5 and all(b.isEnabledTo(b.parentWidget()) for b in boxes)
    _protect(win)
    assert not any(reg.is_enabled(aid) for aid in COMMAND_PERMISSIONS)
    assert not any(b.isEnabledTo(b.parentWidget()) for b in boxes)
    assert not win.font_combo.isEnabled()
    assert reg.is_enabled("copy") and reg.is_enabled("protectSheet") and reg.is_enabled("find")
    assert win.spreadsheet_view.grid.undo()
    assert {aid: reg.is_enabled(aid) for aid in COMMAND_PERMISSIONS} == before
    assert all(b.isEnabledTo(b.parentWidget()) for b in boxes)


def test_allowed_permissions_keep_their_commands(win: LedgerWindow) -> None:
    _protect(win, format_cells=True, insert_rows=True, format_columns=True)
    reg = win.action_registry
    on = {aid for aid in COMMAND_PERMISSIONS if reg.is_enabled(aid)}
    assert {"bold", "condFormat", "format_cells", "insertRows", "insertCellsMenu"} <= on
    assert "colWidth" in on
    assert not on & {"cut", "mergeCenter", "formatAsTable", "deleteCellsMenu", "rowHeight"}
    assert win.font_combo.isEnabled()


def test_commands_follow_the_sheet_and_the_workbook_shown(win: LedgerWindow) -> None:
    workbook = win.spreadsheet_view.workbook
    workbook.add_sheet("Open")
    _protect(win)
    reg = win.action_registry
    assert not reg.is_enabled("bold")
    workbook.set_active_sheet_index(1)
    assert reg.is_enabled("bold")
    workbook.set_active_sheet_index(0)
    assert not reg.is_enabled("bold")
    assert win.do_open(DOCS / "libreoffice__empty.xlsx")
    assert reg.is_enabled("bold")
    assert win.do_open(DOCS / "libreoffice__enhanced-protection.xlsx")
    protected = bool((win.spreadsheet_view.model.protection or {}).get("enabled"))
    assert protected
    assert not reg.is_enabled("cut")
