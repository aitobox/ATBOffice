# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A headless Ledger workbook behind a command bus, for the command tests (#690)."""

from __future__ import annotations

from typing import Any

from atboffice.control.commands import CommandBus, CommandRegistry, CommandResult
from atboffice.control.session import SessionManager
from atboffice.modules.spreadsheet.commands import ledger_commands
from atboffice.modules.spreadsheet.commands.session import LedgerSession
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


class Book:
    """A workbook, its session and a bus that knows every ``ledger.*`` command."""

    def __init__(self, *sheet_names: str) -> None:
        sheets = [SheetDataModel(name=name) for name in (sheet_names or ("Sheet1",))]
        self.workbook = WorkbookModel(sheets=sheets)
        self.manager = SessionManager()
        registry = CommandRegistry()
        registry.register_all(ledger_commands())
        self.bus = CommandBus(registry, self.manager)
        session = self.manager.create(kind="spreadsheet", model=self.workbook)
        assert isinstance(session, LedgerSession)
        self.session: LedgerSession = session

    def run(self, name: str, /, **params: Any) -> CommandResult:
        return self.bus.execute(self.session.session_id, name, params, origin="agent")

    def ok(self, name: str, /, **params: Any) -> Any:
        result = self.run(name, **params)
        assert result.ok, result.error.as_dict() if result.error else result
        return result.data

    def error(self, name: str, /, **params: Any) -> dict[str, Any]:
        result = self.run(name, **params)
        assert not result.ok, result.data
        assert result.error is not None
        return result.error.as_dict()

    def sheet(self, name: str | None = None) -> SheetDataModel:
        return self.session.sheet(name)

    def value(self, ref: str, sheet: str | None = None) -> Any:
        from atboffice.modules.spreadsheet.calc.references import parse_cell

        pos = parse_cell(ref)
        assert pos is not None
        return self.sheet(sheet).get_cell_value(pos["r"], pos["c"])

    def cell(self, ref: str, sheet: str | None = None) -> Any:
        from atboffice.modules.spreadsheet.calc.references import parse_cell

        pos = parse_cell(ref)
        assert pos is not None
        return self.sheet(sheet).get_cell(pos["r"], pos["c"])

    def undo(self) -> None:
        assert self.bus.undo(self.session.session_id).ok

    def redo(self) -> None:
        assert self.bus.redo(self.session.session_id).ok

    @property
    def steps(self) -> int:
        return len(self.session.history.labels("undo"))
