# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger dialogs return command parameters; the window runs the command (#692, L5)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtWidgets import QDialog

from atboffice.modules.spreadsheet.dialogs.format_cells import FormatCellsDialog
from atboffice.modules.spreadsheet.dialogs.protect_dialog import (
    ProtectSheetDialog,
    ProtectWorkbookDialog,
    UnprotectSheetDialog,
)
from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.ui.shell.ledger_window import LedgerWindow
from tests.spreadsheet.ledger_command_helpers import Book


@pytest.fixture
def ledger(qtbot):
    win = LedgerWindow()
    qtbot.addWidget(win)
    yield win
    win.set_modified(False)


def _accept_with(monkeypatch, cls: type, setup: Any, seen: list[dict[str, Any]]) -> None:
    def exec_(dialog: Any) -> int:
        setup(dialog)
        dialog._on_ok() if hasattr(dialog, "_on_ok") else dialog._on_accept()
        seen.append(dialog.command_params())
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(cls, "exec", exec_)


def test_format_cells_runs_the_same_command_an_agent_can(ledger, monkeypatch) -> None:
    grid = ledger.spreadsheet_view.grid
    grid.model.set_cell(0, 0, CellData(value=500))
    grid.selection.select_cell(0, 0)
    grid.selection.add_range(SelectionRange(0, 0, 1, 1))
    seen: list[dict[str, Any]] = []

    def setup(dialog: FormatCellsDialog) -> None:
        assert dialog.apply_on_accept is False
        dialog.tab_font.set_bold(True)
        dialog.tab_font.set_font_size(12)

    _accept_with(monkeypatch, FormatCellsDialog, setup, seen)
    before = len(grid.history)
    grid.open_format_cells_dialog()

    params = seen[0]
    assert params["delta"]["bold"] is True
    assert params["delta"]["font_size"] == 12
    assert len(grid.history) == before + 1
    assert grid.model.get_cell(1, 1).bold
    assert grid.model.get_cell_value(0, 0) == 500

    book = Book(params["sheet"])
    book.ok("ledger.format.cells", **params)
    assert book.cell("B2").bold
    assert book.cell("B2").font_size == 12

    ledger.undo()
    assert not grid.model.get_cell(0, 0).bold


def test_protect_sheet_dialog_goes_through_the_command(ledger, monkeypatch) -> None:
    seen: list[dict[str, Any]] = []

    def setup(dialog: ProtectSheetDialog) -> None:
        assert dialog.apply_on_accept is False

    _accept_with(monkeypatch, ProtectSheetDialog, setup, seen)
    ledger.open_protect_sheet_dialog()
    sheet = ledger.spreadsheet_view.model
    assert sheet.protection and sheet.protection["enabled"]
    assert seen[0]["sheet"] == sheet.name

    _accept_with(monkeypatch, UnprotectSheetDialog, lambda d: None, seen)
    ledger.open_protect_sheet_dialog()
    assert not sheet.protection
    ledger.undo()
    assert sheet.protection


def test_protect_workbook_dialog_goes_through_the_command(ledger, monkeypatch) -> None:
    seen: list[dict[str, Any]] = []
    _accept_with(monkeypatch, ProtectWorkbookDialog, lambda d: None, seen)
    ledger.open_protect_workbook_dialog()
    workbook = ledger.spreadsheet_view.workbook
    assert workbook.extra.get("protection", {}).get("lockStructure") == "1"
    assert seen == [{"structure": True, "windows": False, "password": ""}]
    ledger.undo()
    assert not workbook.extra.get("protection")


def test_comment_dialog_runs_the_comment_command(ledger, monkeypatch) -> None:
    from atboffice.modules.spreadsheet.dialogs.comment_dialog import CommentDialog

    monkeypatch.setattr(CommentDialog, "exec", lambda self: True)
    monkeypatch.setattr(CommentDialog, "get_text", lambda self: "check")
    monkeypatch.setattr(CommentDialog, "get_author", lambda self: "Ana")
    grid = ledger.spreadsheet_view.grid
    grid.selection.select_cell(2, 1)
    ledger.insert_comment()
    comment = ledger.spreadsheet_view.model.get_comment(2, 1)
    assert comment is not None and comment.text == "check"
    assert grid.history.origins()[-1] == "ui"
    ledger.undo()
    assert ledger.spreadsheet_view.model.get_comment(2, 1) is None


def test_hyperlink_dialog_runs_the_hyperlink_command(ledger, monkeypatch) -> None:
    from atboffice.modules.spreadsheet.dialogs.hyperlink_dialog import HyperlinkDialog

    monkeypatch.setattr(HyperlinkDialog, "exec", lambda self: True)
    monkeypatch.setattr(
        HyperlinkDialog,
        "get_data",
        lambda self: {
            "is_removed": False,
            "display": "Site",
            "target": "https://example.com",
            "location": "",
            "tooltip": "",
        },
    )
    grid = ledger.spreadsheet_view.grid
    grid.selection.select_cell(0, 0)
    ledger.insert_hyperlink()
    model = ledger.spreadsheet_view.model
    assert any(link["target"] == "https://example.com" for link in model.links)
    assert model.get_cell_value(0, 0) == "Site"
    ledger.undo()
    assert not model.links
