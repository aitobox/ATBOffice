# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Ledger window runs its edits as ``ledger.*`` commands (#690, Epic #687 L3)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.control.commands import get_command_bus
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def ledger(qtbot):
    win = LedgerWindow()
    qtbot.addWidget(win)
    yield win
    win.set_modified(False)


def _warnings(monkeypatch) -> list[tuple[str, str]]:
    shown: list[tuple[str, str]] = []

    def warning(_parent: Any, title: str, text: str, *args: Any, **kwargs: Any) -> Any:
        shown.append((title, text))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "warning", warning)
    monkeypatch.setattr(QMessageBox, "information", warning)
    return shown


def test_bold_from_the_window_is_one_undo_step_by_the_person(ledger) -> None:
    grid = ledger.spreadsheet_view.grid
    grid.model.set_cell(0, 0, CellData(value="a"))
    grid.selection.select_cell(0, 0)
    before = len(grid.history)
    ledger._toggle_bold()
    assert grid.model.get_cell(0, 0).bold
    assert len(grid.history) == before + 1
    assert grid.history.origins()[-1] == "ui"
    ledger.undo()
    assert not grid.model.get_cell(0, 0).bold


def test_a_protected_sheet_refuses_bold_with_a_message(ledger, monkeypatch) -> None:
    shown = _warnings(monkeypatch)
    session = ledger.ensure_session()
    assert session is not None
    bus = get_command_bus()
    assert bus.execute(session.session_id, "ledger.protect.sheet", {}, origin="ui").ok
    grid = ledger.spreadsheet_view.grid
    grid.selection.select_cell(2, 2)
    ledger._toggle_bold()
    cell = grid.model.get_cell(2, 2)
    assert cell is None or not cell.bold
    assert shown


def test_insert_and_delete_rows_from_the_window_undo(ledger) -> None:
    grid = ledger.spreadsheet_view.grid
    grid.model.set_cell(2, 0, CellData(value="keep"))
    grid.selection.select_cell(1, 0)
    ledger.insert_rows()
    assert grid.model.get_cell_value(3, 0) == "keep"
    ledger.delete_rows()
    assert grid.model.get_cell_value(2, 0) == "keep"
    ledger.undo()
    ledger.undo()
    assert grid.model.get_cell_value(2, 0) == "keep"
    assert grid.model.get_cell(3, 0) is None


def test_an_agent_command_lands_in_the_open_window_and_its_undo(ledger) -> None:
    session = ledger.ensure_session()
    assert session is not None
    bus = get_command_bus()
    result = bus.execute(
        session.session_id,
        "ledger.cell.set_values",
        {"range": "B2", "values": [[3], [4]]},
        origin="agent",
    )
    assert result.ok, result.error
    result = bus.execute(
        session.session_id,
        "ledger.cell.set_formulas",
        {"range": "B4", "formulas": [["SUM(B2:B3)"]]},
        origin="agent",
    )
    assert result.ok, result.error
    grid = ledger.spreadsheet_view.grid
    assert grid.model.get_cell_value(3, 1) == 7
    assert grid.history.origins()[-1] == "agent"
    ledger.undo()
    assert grid.model.get_cell(3, 1) is None
    assert grid.model.get_cell_value(1, 1) == 3


def test_an_agent_row_insert_goes_through_the_grid(ledger) -> None:
    session = ledger.ensure_session()
    assert session is not None
    grid = ledger.spreadsheet_view.grid
    grid.model.set_cell(0, 0, CellData(value="top"))
    result = get_command_bus().execute(
        session.session_id, "ledger.row.insert", {"row": 1, "count": 2}, origin="agent"
    )
    assert result.ok, result.error
    assert grid.model.get_cell_value(2, 0) == "top"
    ledger.undo()
    assert grid.model.get_cell_value(0, 0) == "top"
