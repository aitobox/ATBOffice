# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Clear Contents recalculates, real errors replace cached values, and edits
recalculate only dependents (#591)."""

from __future__ import annotations

import logging

import pytest

from atboffice.modules.spreadsheet.calc import dag as dag_module
from atboffice.modules.spreadsheet.calc.dag import DependencyGraph
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qtbot):
    w = LedgerWindow()
    qtbot.addWidget(w)
    return w


def test_clear_contents_recalculates_dependents_and_undoes(win):
    view = win.spreadsheet_view
    model = view.model
    model.set_cell_value(0, 0, 5)
    model.set_cell(0, 1, CellData(formula="A1*2"))
    view.workbook.recalculate()
    assert model.get_cell_value(0, 1) == 10

    view.grid.selection.select_cell(0, 0)
    win.clear_contents() if hasattr(win, "clear_contents") else view.grid.clear_contents()
    assert model.get_cell_value(0, 0) is None
    assert model.get_cell_value(0, 1) == 0

    view.grid.undo()
    assert model.get_cell_value(0, 0) == 5
    assert model.get_cell_value(0, 1) == 10


def test_clear_contents_snapshots_only_the_selection(win, monkeypatch):
    view = win.spreadsheet_view
    for r in range(50):
        view.model.set_cell_value(r, 3, r)
    scopes = []
    real = view.grid._snapshot_state

    def spy(scope=None):
        scopes.append(scope)
        return real(scope)

    monkeypatch.setattr(view.grid, "_snapshot_state", spy)
    view.grid.selection.select_cell(4, 3)
    view.grid.clear_contents()
    assert scopes and scopes[0] is not None


def test_clear_contents_removes_spilled_cells(win):
    view = win.spreadsheet_view
    model = view.model
    model.set_cell(0, 0, CellData(formula="SEQUENCE(3)"))
    view.workbook.recalculate()
    if model.get_cell(2, 0) is None or model.get_cell(2, 0).spill_origin is None:
        pytest.skip("SEQUENCE does not spill in this build")
    view.grid.selection.select_cell(0, 0)
    view.grid.clear_contents()
    assert model.get_cell_value(2, 0) is None
    assert model.get_cell(2, 0).spill_origin is None


def test_new_error_replaces_cached_value():
    sheet = SheetDataModel(name="Sheet1")
    sheet.set_cell(0, 0, CellData(value=0))
    sheet.set_cell(0, 1, CellData(formula="1/A1", value=0.5, cached_value=0.5))
    wb = WorkbookModel(sheets=[sheet])
    wb.recalculate()
    assert str(sheet.get_cell(0, 1).value) == "#DIV/0!"
    assert str(sheet.get_cell(0, 1).get_display_value()) == "#DIV/0!"


def test_unknown_function_keeps_cached_value():
    sheet = SheetDataModel(name="Sheet1")
    sheet.set_cell(0, 0, CellData(formula="NOSUCHFUNCTION(1)", cached_value=7))
    wb = WorkbookModel(sheets=[sheet])
    wb.recalculate()
    assert sheet.get_cell(0, 0).get_display_value() == 7


def test_evaluation_exception_is_logged(monkeypatch, caplog):
    sheet = SheetDataModel(name="Sheet1")
    sheet.set_cell(0, 0, CellData(formula="1+1", cached_value=2))
    wb = WorkbookModel(sheets=[sheet])

    def boom(*_a, **_k):
        raise RuntimeError("engine bug")

    import atboffice.modules.spreadsheet.calc.evaluator as evaluator

    monkeypatch.setattr(evaluator, "evaluate", boom)
    with caplog.at_level(logging.ERROR, logger=dag_module.logger.name):
        wb.recalculate()
    assert "raised" in caplog.text
    assert str(sheet.get_cell(0, 0).value) == "#VALUE!"


def test_single_cell_edit_recalculates_only_dependents(win, monkeypatch):
    view = win.spreadsheet_view
    model = view.model
    model.set_cell_value(0, 0, 1)
    model.set_cell(0, 1, CellData(formula="A1+1"))
    model.set_cell(5, 5, CellData(formula="10*2"))
    view.workbook.recalculate()

    full = []
    monkeypatch.setattr(
        DependencyGraph, "recalculate", lambda *a, **k: full.append(1) or None, raising=True
    )
    evaluated = []
    real_eval = DependencyGraph._evaluate_order

    def spy(self, order, *a, **k):
        evaluated.extend(order)
        return real_eval(self, order, *a, **k)

    monkeypatch.setattr(DependencyGraph, "_evaluate_order", spy)

    ctrl = view.editor_controller
    ctrl.begin_edit(0, 0)
    ctrl.in_cell_editor.setText("41")
    assert ctrl.commit()
    assert full == []
    assert [(a.r, a.c) for a in evaluated] == [(0, 1)]
    assert model.get_cell_value(0, 1) == 42


def test_edited_formula_registers_new_precedents(win):
    view = win.spreadsheet_view
    model = view.model
    model.set_cell_value(0, 0, 1)
    model.set_cell_value(1, 0, 100)
    model.set_cell(0, 1, CellData(formula="A1"))
    view.workbook.recalculate()
    ctrl = view.editor_controller
    ctrl.begin_edit(0, 1)
    ctrl.in_cell_editor.setText("=A2*2")
    assert ctrl.commit()
    assert model.get_cell_value(0, 1) == 200
    ctrl.begin_edit(1, 0)
    ctrl.in_cell_editor.setText("7")
    assert ctrl.commit()
    assert model.get_cell_value(0, 1) == 14
