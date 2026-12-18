# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""LedgerSession and the shared changed-cell undo recorder (#689, Epic #687 L2)."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest

from atboffice.control.session import (
    DocumentSession,
    SessionManager,
    session_class_for,
)
from atboffice.modules.spreadsheet.commands.session import (
    LedgerSession,
    SpreadsheetDiffRecorder,
    SpreadsheetSelection,
)
from atboffice.modules.spreadsheet.models.selection_model import SelectionModel, SelectionRange
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _session() -> LedgerSession:
    data = SheetDataModel(name="Data")
    data.set_cell_value(0, 0, 1)
    data.set_cell_value(1, 0, 2)
    data.set_cell_value(2, 0, 3)
    data.set_cell(3, 0, _formula("=SUM(A1:A3)"))
    other = SheetDataModel(name="Other")
    other.set_cell(0, 0, _formula("=Data!A4*10"))
    workbook = WorkbookModel(sheets=[data, other])
    workbook.recalculate(force=True)
    return LedgerSession(model=workbook)


def _formula(text: str) -> Any:
    from atboffice.modules.spreadsheet.models.sheet_model import CellData

    return CellData(formula=text)


# -- the session class --------------------------------------------------------


def test_the_session_manager_makes_ledger_sessions_for_spreadsheets() -> None:
    manager = SessionManager()
    session = manager.create(kind="spreadsheet")
    assert isinstance(session, LedgerSession)
    assert isinstance(session.model, WorkbookModel)
    assert isinstance(session.selection, SpreadsheetSelection)
    assert session_class_for("presentation") is DocumentSession
    assert session_class_for("spreadsheet") is LedgerSession


def test_the_ledger_control_layer_loads_no_views() -> None:
    """No window code comes along with a headless session.

    (``atboffice.core``'s package import still loads the Qt widget module;
    the architecture gate checks this package's own imports statically.)
    """
    code = (
        "import sys\n"
        "import atboffice.modules.spreadsheet.commands.session as s\n"
        "s.LedgerSession()\n"
        "print([m for m in sys.modules if m.startswith('atboffice.ui')"
        " or '.spreadsheet.views' in m or '.spreadsheet.dialogs' in m])\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    assert out.stdout.strip() == "[]"


def test_sheet_lookup_by_name_or_active() -> None:
    session = _session()
    assert session.sheet().name == "Data"
    assert session.sheet("other").name == "Other"
    with pytest.raises(LookupError):
        session.sheet("Missing")


# -- headless undo --------------------------------------------------------------


def test_an_edit_records_only_the_cells_that_changed() -> None:
    session = _session()
    with session.undoable_edit("edit", label="Set A1") as sheet:
        sheet.set_cell_value(0, 0, 100)
    assert session.history.labels("undo") == ["Set A1"]
    data = _history_data(session.history)[0]
    assert set(data["after_delta_cells"]) == {(0, 0)}
    assert "before_merges" not in data


def test_undo_and_redo_restore_cells_and_recalculate_dependents() -> None:
    session = _session()
    sheet = session.sheet()
    with session.undoable_edit() as target:
        target.set_cell_value(0, 0, 10)
    session.recalculate(sheet, [(0, 0)])
    assert sheet.get_cell_value(3, 0) == 15
    assert session.sheet("Other").get_cell_value(0, 0) == 150

    events: list[Any] = []
    session.add_observer(events.append)
    assert session.history.undo()
    assert sheet.get_cell_value(0, 0) == 1
    assert sheet.get_cell_value(3, 0) == 6
    assert session.sheet("Other").get_cell_value(0, 0) == 60
    assert events and events[-1].scope == "cells"

    assert session.history.redo()
    assert sheet.get_cell_value(3, 0) == 15


def test_nothing_changed_means_nothing_recorded() -> None:
    session = _session()
    with session.undoable_edit():
        pass
    assert not session.history.can_undo()


def test_nested_edits_are_one_step() -> None:
    session = _session()
    with session.undoable_edit(label="Outer") as sheet:
        sheet.set_cell_value(5, 5, "a")
        with session.undoable_edit(label="Inner") as inner:
            inner.set_cell_value(6, 6, "b")
    assert session.history.labels("undo") == ["Outer"]
    session.history.undo()
    assert session.sheet().get_cell_value(5, 5) is None
    assert session.sheet().get_cell_value(6, 6) is None


def test_an_edit_can_target_another_sheet_and_a_scope() -> None:
    session = _session()
    with session.undoable_edit(sheet="Other", scope=[SelectionRange(4, 0, 4, 2)]) as sheet:
        sheet.set_cell_value(4, 1, "x")
    assert session.workbook.active_sheet.name == "Data"
    session.history.undo()
    assert session.sheet("Other").get_cell_value(4, 1) is None


def test_sheet_parts_are_recorded_too() -> None:
    session = _session()
    with session.undoable_edit(label="Merge") as sheet:
        sheet.merges.append(SelectionRange(0, 2, 1, 3))
        sheet.geometry.hidden_rows.add(9)
    session.history.undo()
    assert session.sheet().merges == []
    assert 9 not in session.sheet().geometry.hidden_rows
    session.history.redo()
    assert len(session.sheet().merges) == 1


def test_headless_selection_round_trips_through_undo() -> None:
    session = _session()
    session.selection.select(1, 1)
    with session.undoable_edit() as sheet:
        sheet.set_cell_value(2, 2, "y")
        session.selection.select(2, 2, 4, 4)
    session.history.undo()
    assert session.selection.active_cell == (1, 1)
    session.history.redo()
    assert session.selection.primary_range == SelectionRange(2, 2, 4, 4)


def test_recorder_entries_match_the_compact_shape() -> None:
    recorder = SpreadsheetDiffRecorder()
    sheet = SheetDataModel()
    sheet.set_cell_value(0, 0, "a")
    before = recorder.snapshot(sheet, None, None)
    sheet.set_cell_value(0, 0, "b")
    sheet.set_cell_value(1, 1, "c")
    entry = recorder.diff(before, "edit")
    assert entry is not None
    assert recorder.changed_cells(entry) == [(0, 0), (1, 1)]
    assert entry["before_delta_cells"][(1, 1)] is None
    recorder.apply(sheet, entry, undo=True)
    assert sheet.get_cell_value(0, 0) == "a"
    assert sheet.get_cell_value(1, 1) is None


# -- the selection ------------------------------------------------------------


def test_selection_mirrors_a_bound_selection_model() -> None:
    model = SelectionModel()
    selection = SpreadsheetSelection()
    selection.bind(model)
    selection.select(3, 4)
    assert model.active_cell == (3, 4)
    model.select_block(1, 1, 2, 2)
    assert selection.primary_range == SelectionRange(1, 1, 2, 2)
    selection.bind()
    model.select_cell(9, 9)
    assert selection.active_cell == (1, 1)


# -- with a window ---------------------------------------------------------------


@pytest.fixture
def ledger(qtbot: Any) -> Any:
    from atboffice.ui.shell.ledger_window import LedgerWindow

    win = LedgerWindow()
    qtbot.addWidget(win)
    return win


def test_a_window_session_records_through_the_grid(ledger: Any) -> None:
    session = ledger.ensure_session()
    assert isinstance(session, LedgerSession)
    grid = ledger.spreadsheet_view.grid
    grid.selection.select_cell(4, 2)
    assert session.selection.active_cell == (4, 2)

    with session.undoable_edit(label="Agent edit") as sheet:
        sheet.set_cell_value(0, 0, "agent")
    assert grid.history is session.history
    assert session.history.labels("undo")[0] == "Agent edit"

    assert grid.undo()
    assert grid.model.get_cell_value(0, 0) is None
    assert grid.redo()
    assert grid.model.get_cell_value(0, 0) == "agent"


def test_a_grid_edit_and_a_session_edit_record_the_same_entry(ledger: Any) -> None:
    grid = ledger.spreadsheet_view.grid
    session = ledger.ensure_session()
    with grid.undoable_edit("edit", label="Grid"):
        grid.model.set_cell_value(1, 1, "g")
    with session.undoable_edit("edit", label="Session") as sheet:
        sheet.set_cell_value(2, 2, "s")
    steps = [cmd for cmd in _history_data(grid.history)]
    grid_entry, session_entry = steps[-2], steps[-1]
    assert set(grid_entry) == set(session_entry)


def _history_data(history: Any) -> list[dict[str, Any]]:
    stack = history.stack
    return [stack.command(i).data for i in range(stack.count())]


def test_before_command_commits_a_half_typed_cell(ledger: Any) -> None:
    from atboffice.modules.spreadsheet.views.editor_controller import EditorMode

    session = ledger.ensure_session()
    controller = ledger.spreadsheet_view.editor_controller
    controller.begin_edit(0, 0, mode=EditorMode.ENTER, initial_text="typed")
    assert controller.is_active
    session.flush_before_command()
    assert not controller.is_active
    assert ledger.spreadsheet_view.grid.model.get_cell_value(0, 0) == "typed"
