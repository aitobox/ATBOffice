# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for verified crash paths in Quire, Ledger and Lectern (issue #503)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QWidget

from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import Table
from atboffice.ui.dialogs.zoom_dialog import ZoomDialog
from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture
def ledger(qtbot) -> Any:
    win = LedgerWindow()
    qtbot.addWidget(win)
    yield win
    win.set_modified(False)


@pytest.fixture
def quire(qtbot) -> Any:
    win = QuireWindow()
    qtbot.addWidget(win)
    yield win
    win.set_modified(False)


def _items(spec: Any) -> list[Any]:
    tabs = list(spec.tabs) + [t for ctx in getattr(spec, "contextual", ()) for t in ctx.tabs]
    return [item for tab in tabs for grp in tab.groups for item in grp.items]


def test_ledger_ribbon_view_tab_builds_and_zoom_controls_the_sheet(ledger, monkeypatch) -> None:
    spec = build_ledger_ribbon_spec(ledger)
    items = _items(spec)
    factories = [getattr(i, "widget_factory", None) for i in items]
    host = QWidget()
    for factory in filter(None, factories):
        factory(host)  # used to raise AttributeError for the zoom combo
    cmds = {getattr(i, "cmd", None) for i in items}
    assert "sheet_zoom" in cmds and "window_zoom" not in cmds

    monkeypatch.setattr(ZoomDialog, "exec", lambda _dialog: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(ZoomDialog, "choice", lambda _dialog: 50)
    ledger.action_registry.get_action("sheet_zoom").trigger()
    assert ledger.spreadsheet_view.grid.zoom == pytest.approx(0.5)
    assert not ledger.isMaximized()


def test_grid_input_method_query_uses_existing_header_sizes(ledger, monkeypatch) -> None:
    grid = ledger.spreadsheet_view.grid
    from PySide6.QtCore import QRect

    monkeypatch.setattr(grid, "cell_rect", lambda r, c: QRect())
    assert grid.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle) is not None


def test_object_layer_and_sheet_tabs_mark_the_window_modified(ledger) -> None:
    ledger.set_modified(False)
    ledger.spreadsheet_view.object_layer.mark_dirty()
    assert ledger.is_modified
    ledger.set_modified(False)
    ledger.spreadsheet_view.sheet_tab_bar.mark_dirty()
    assert ledger.is_modified


def test_paste_merges_keeps_tuple_model_and_xlsx_saves(ledger, tmp_path) -> None:
    grid = ledger.spreadsheet_view.grid
    model = ledger.spreadsheet_view.model
    model.set_cell_value(0, 0, "m")
    model.merges.append((0, 0, 1, 1))
    grid.selection.select_cell(0, 0)
    grid.selection.extend_to(1, 1)
    grid.copy()
    grid.selection.select_cell(4, 4)
    grid.paste_special({"what": "all"})
    assert (4, 4, 5, 5) in model.merges
    assert all(isinstance(m, tuple) for m in model.merges)
    out = tmp_path / "m.xlsx"
    write_xlsx(ledger.workbook, out)
    assert out.stat().st_size > 0


def test_table_helpers_accept_table_objects(ledger) -> None:
    grid = ledger.spreadsheet_view.grid
    model = ledger.spreadsheet_view.model
    model.set_cell_value(0, 0, "Head")
    model.tables.append(Table(id=1, name="T1", r1=0, c1=0, r2=3, c2=1))
    assert grid.table_at(1, 1) is model.tables[0]
    grid.toggle_total_row(model.tables[0])
    assert model.tables[0].totals_row_count == 1


def test_create_list_appends_a_table_model(ledger) -> None:
    grid = ledger.spreadsheet_view.grid
    ledger.spreadsheet_view.model.set_cell_value(0, 0, "Name")
    grid.selection.select_cell(0, 0)
    grid.selection.extend_to(2, 1)
    grid.create_list()
    assert isinstance(ledger.spreadsheet_view.model.tables[-1], Table)


def test_delete_all_comments_is_undoable_and_keeps_dict(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("hello")
    canvas.controller.select_all()
    canvas.insert_comment(author="A", text="note")
    assert canvas.doc.comments
    quire.action_registry.get_action("rev_delete_all_comments").trigger()
    assert isinstance(canvas.doc.comments, dict) and not canvas.doc.comments
    quire.undo()
    assert canvas.doc.comments


def test_insert_merge_field_at_caret(quire, monkeypatch) -> None:
    from atboffice.modules.writer.dialogs import mailmerge_wizard

    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Dear ")

    def fake_exec(dlg: Any) -> int:
        dlg.field_selected.emit("FirstName")
        return 1

    monkeypatch.setattr(mailmerge_wizard.InsertMergeFieldDialog, "exec", fake_exec)
    quire.writer_view.insert_merge_field()
    para = canvas.doc.main.blocks[0]
    assert any("MERGEFIELD" in str(getattr(r, "instr", "")) for r in para.runs) or any(
        "FirstName" in str(getattr(r, "text", "")) for r in para.runs
    )


def test_cell_valign_uses_caret_cell_in_merged_table(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.insert_table(2, 3)
    from atboffice.modules.writer.models.table import Table as WTable

    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, WTable))
    # Merge the first two cells of row 0: the row now has fewer cells than grid columns.
    row = tbl.rows[0]
    first, second = row.cells[0], row.cells[1]
    first.tc_pr.grid_span = 2
    row.cells.remove(second)
    target = row.cells[1]
    para = target.blocks[0] if hasattr(target, "blocks") else target.paras[0]
    canvas.doc._idx_dirty = True
    canvas.controller.set_caret(para.id if hasattr(para, "id") else para._id, 0)
    quire.set_table_cell_valign("bottom")
    assert target.tc_pr.v_align == "bottom"
