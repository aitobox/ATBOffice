# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page setup, breaks, header/footer, ungroup, outline, freeze panes, AutoFilter,
PivotTables and sheet copies are each one undo step (#592)."""

from __future__ import annotations

import dataclasses

import pytest
from PySide6.QtWidgets import QDialog

from atboffice.modules.spreadsheet.printing.setup import get_print_setup
from atboffice.modules.spreadsheet.views.object_layer import AnchorType, FloatingObject
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qtbot):
    w = LedgerWindow()
    qtbot.addWidget(w)
    w.set_modified(False)
    return w


def _grid(win):
    return win.spreadsheet_view.grid


def _undo_redo(win, check_before, check_after):
    grid = _grid(win)
    check_after()
    assert grid.undo()
    check_before()
    assert grid.redo()
    check_after()


def test_page_setup_is_undoable(win, monkeypatch):
    from atboffice.modules.spreadsheet.dialogs import page_setup_dialog

    sheet = win.spreadsheet_view.model
    before = get_print_setup(sheet)

    def fake_exec(dlg):
        dlg.setup = dataclasses.replace(dlg.setup, header="&CNew header")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(page_setup_dialog.LedgerPageSetupDialog, "exec", fake_exec)
    assert win.open_page_setup()
    _undo_redo(
        win,
        lambda: get_print_setup(sheet).header == before.header or pytest.fail("not undone"),
        lambda: get_print_setup(sheet).header == "&CNew header" or pytest.fail("not redone"),
    )


def test_page_break_is_undoable(win):
    sheet = win.spreadsheet_view.model
    _grid(win).selection.select_cell(5, 0)
    win.ledger_commands.toggle_page_break()

    def before():
        assert 5 not in sheet.view_state.row_breaks

    def after():
        assert 5 in sheet.view_state.row_breaks

    _undo_redo(win, before, after)


def test_header_footer_is_undoable(win, monkeypatch):
    from atboffice.ui.shell import ledger_commands

    monkeypatch.setattr(
        ledger_commands.HeaderFooterDialog, "exec", lambda self: QDialog.DialogCode.Accepted
    )
    monkeypatch.setattr(ledger_commands.HeaderFooterDialog, "values", lambda self: ("Top", "Bot"))
    sheet = win.spreadsheet_view.model
    old = get_print_setup(sheet).header
    win.ledger_commands.header_footer()

    def before():
        assert get_print_setup(sheet).header == old

    def after():
        assert "Top" in get_print_setup(sheet).header

    _undo_redo(win, before, after)


def test_ungroup_is_undoable(win):
    layer = win.spreadsheet_view.object_layer
    group = FloatingObject(
        id=1, kind="rect", anchor_type=AnchorType.ABSOLUTE, abs_rect=(100, 100, 200, 100)
    )
    group.children = [
        FloatingObject(id=2, kind="oval", group_frac=(0.0, 0.0, 0.5, 1.0)),
        FloatingObject(id=3, kind="rect", group_frac=(0.5, 0.0, 0.5, 1.0)),
    ]
    layer.add_object(group)
    layer.select_object(group)
    assert win.ledger_commands.ungroup()
    sheet = win.spreadsheet_view.model

    def before():
        assert len(sheet.drawings) == 1 and sheet.drawings[0].children

    def after():
        assert sorted(o.kind for o in sheet.drawings) == ["oval", "rect"]

    _undo_redo(win, before, after)


def test_outline_group_and_clear_are_undoable(win):
    sheet = win.spreadsheet_view.model
    _grid(win).selection.select_block(1, 0, 3, 0)
    win.ledger_commands.outline_group()
    grouped = dict(sheet.extra.get("outline_rows", {}))
    assert grouped

    def before():
        assert not sheet.extra.get("outline_rows")

    def after():
        assert sheet.extra.get("outline_rows") == grouped

    _undo_redo(win, before, after)
    win.ledger_commands.outline_clear()
    assert not sheet.extra.get("outline_rows")
    assert _grid(win).undo()
    assert sheet.extra.get("outline_rows") == grouped


def test_freeze_panes_is_undoable(win):
    sheet = win.spreadsheet_view.model
    _grid(win).selection.select_cell(2, 1)
    win.ledger_commands.freeze_panes()

    def before():
        assert (sheet.freeze_rows, sheet.freeze_cols) == (0, 0)

    def after():
        assert (sheet.freeze_rows, sheet.freeze_cols) == (2, 1)

    _undo_redo(win, before, after)


def test_auto_filter_is_undoable(win):
    sheet = win.spreadsheet_view.model
    for r, v in enumerate(["H", 1, 2]):
        sheet.set_cell_value(r, 0, v)
    _grid(win).selection.select_cell(1, 0)
    win.toggle_auto_filter()

    def before():
        assert sheet.auto_filter is None

    def after():
        assert sheet.auto_filter is not None

    _undo_redo(win, before, after)


def test_cancelled_pivot_wizard_leaves_workbook_clean(win, monkeypatch):
    from atboffice.modules.spreadsheet.dialogs import pivot_dialog

    monkeypatch.setattr(pivot_dialog.PivotTableWizardDialog, "exec", lambda self: 0)
    win.open_pivot_wizard()
    assert not win.isWindowModified()


def test_create_pivot_table_is_undoable(win, monkeypatch):
    from atboffice.modules.spreadsheet.dialogs import pivot_dialog
    from atboffice.modules.spreadsheet.models.pivot_model import PivotConfig, build_pivot_table

    sheet = win.spreadsheet_view.model
    for r, (k, v) in enumerate([("K", "V"), ("a", 1), ("b", 2), ("a", 3)]):
        sheet.set_cell_value(r, 0, k)
        sheet.set_cell_value(r, 1, v)
    wb = win.spreadsheet_view.workbook
    count = len(wb.sheets)

    def fake_exec(dlg):
        cfg = PivotConfig(
            source_sheet=sheet.name, source_range=(0, 0, 3, 1), row_field_col=0, data_field_col=1
        )
        dlg.created_sheet, dlg.result_bbox = build_pivot_table(wb, cfg)
        return 1

    monkeypatch.setattr(pivot_dialog.PivotTableWizardDialog, "exec", fake_exec)
    monkeypatch.setattr(win, "open_pivot_fields_pane", lambda *_a: None, raising=False)
    win.open_pivot_wizard()

    def before():
        assert len(wb.sheets) == count

    def after():
        assert len(wb.sheets) == count + 1

    _undo_redo(win, before, after)


def test_duplicate_sheet_is_undoable(win):
    tabs = win.spreadsheet_view.sheet_tab_bar
    wb = win.spreadsheet_view.workbook
    count = len(wb.sheets)
    assert tabs.duplicate_sheet(0) is not None

    def before():
        assert len(wb.sheets) == count

    def after():
        assert len(wb.sheets) == count + 1

    _undo_redo(win, before, after)


def test_copy_sheet_respects_structure_lock(win, monkeypatch):
    tabs = win.spreadsheet_view.sheet_tab_bar
    wb = win.spreadsheet_view.workbook
    monkeypatch.setattr(tabs, "structure_locked", lambda: True)
    count = len(wb.sheets)
    assert tabs.copy_sheet(0, 1) is None
    assert len(wb.sheets) == count


def test_copy_sheet_is_undoable(win):
    tabs = win.spreadsheet_view.sheet_tab_bar
    wb = win.spreadsheet_view.workbook
    count = len(wb.sheets)
    copied = tabs.copy_sheet(0, count)
    assert copied is not None and copied.name.endswith("(2)")

    def before():
        assert len(wb.sheets) == count

    def after():
        assert len(wb.sheets) == count + 1

    _undo_redo(win, before, after)
