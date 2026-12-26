# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared fixtures for the MCP tests: an isolated surface and a real workbook."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from atboffice.control.commands import CommandBus, CommandRegistry, CommandSpec
from atboffice.control.session import DocumentSession, SessionManager
from atboffice.mcp.tools import ToolSurface


@dataclass
class CellValue:
    """Parameters of the test spreadsheet write command."""

    row: int
    column: int
    value: str
    sheet: int = 0


@dataclass
class CellRead:
    """Parameters of the test spreadsheet read command."""

    row: int
    column: int
    sheet: int = 0


def _set_cell(session: DocumentSession, params: CellValue) -> dict[str, Any]:
    """Write one cell, recording how to undo it."""
    sheet = session.model.sheets[params.sheet]
    before = sheet.get_cell_value(params.row, params.column)
    sheet.set_cell_value(params.row, params.column, params.value)
    history = session.history
    if history is not None:
        history.record(
            "设置单元格",
            lambda: sheet.set_cell_value(params.row, params.column, before),
            lambda: sheet.set_cell_value(params.row, params.column, params.value),
        )
    return {"written": params.value, "previous": before}


def _read_cell(session: DocumentSession, params: CellRead) -> Any:
    """Read one cell."""
    return session.model.sheets[params.sheet].get_cell_value(params.row, params.column)


@pytest.fixture
def registry() -> CommandRegistry:
    """A registry holding a minimal spreadsheet command pair.

    The real `ledger.*` commands arrive with the Ledger epic (#687); these two
    stand in for them so the generic surface can be exercised end to end.
    """
    reg = CommandRegistry()
    reg.register_all(
        [
            CommandSpec(
                name="ledger.cell.set_value",
                label="设置单元格",
                summary="把一个值写入单元格",
                run=_set_cell,
                params_model=CellValue,
                kind="spreadsheet",
            ),
            CommandSpec(
                name="ledger.read.cell",
                label="读取单元格",
                summary="读取一个单元格的值",
                run=_read_cell,
                params_model=CellRead,
                kind="spreadsheet",
                read_only=True,
            ),
            CommandSpec(
                name="quire.format.bold",
                label="加粗",
                run=lambda session, params: None,
                kind="writer",
            ),
        ]
    )
    return reg


@pytest.fixture
def sessions() -> Iterator[SessionManager]:
    """An isolated session registry."""
    manager = SessionManager()
    yield manager
    manager.close_all()


@pytest.fixture
def surface(registry: CommandRegistry, sessions: SessionManager) -> ToolSurface:
    """The tool surface, wired to the isolated registry and sessions."""
    return ToolSurface(CommandBus(registry, sessions), sessions)


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    """A real .xlsx on disk with one value in it."""
    from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    sheet = SheetDataModel(name="Sheet1")
    sheet.set_cell_value(0, 0, "hello")
    target = tmp_path / "book.xlsx"
    write_xlsx(WorkbookModel(sheets=[sheet]), target)
    return target


@pytest.fixture
def on_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Act as a desktop process: the suite itself runs on the offscreen platform."""
    monkeypatch.setattr("atboffice.mcp.windows.is_offscreen", lambda: False)


class McpProcess:
    """``python -m atboffice --mcp`` as a client runs it: one request, one answer."""

    def __init__(self, *arguments: str) -> None:
        env = dict(os.environ)
        env.pop("QT_QPA_PLATFORM", None)  # A client knows nothing about Qt.
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "atboffice", "--mcp", *arguments],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        self._next = 0

    def send(self, message: dict[str, Any]) -> None:
        """Send one JSON-RPC message."""
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()

    def ask(self, method: str, **params: Any) -> dict[str, Any]:
        """Send a request and return the whole answer, result or error."""
        self._next += 1
        self.send({"jsonrpc": "2.0", "id": self._next, "method": method, "params": params})
        assert self.process.stdout is not None
        while line := self.process.stdout.readline():
            answer: dict[str, Any] = json.loads(line)
            if answer.get("id") == self._next:
                return answer
        raise AssertionError("the server ended without an answer")

    def hello(self) -> dict[str, Any]:
        """Complete the handshake."""
        answer = self.ask(
            "initialize",
            protocolVersion="2025-06-18",
            capabilities={},
            clientInfo={"name": "tests", "version": "1"},
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return answer

    def tool(self, name: str, /, **arguments: Any) -> dict[str, Any]:
        """Call a tool and return its payload."""
        answer = self.ask("tools/call", name=name, arguments=arguments)
        return dict(json.loads(answer["result"]["content"][0]["text"]))

    def command(self, session_id: str, name: str, /, **params: Any) -> Any:
        """Run a document command that must succeed; returns its data."""
        done = self.tool("execute_command", session_id=session_id, name=name, params=params)
        assert done["ok"] is True, done
        return done["data"]

    def close(self) -> int:
        """End the conversation as a client does, by closing the input."""
        assert self.process.stdin is not None
        self.process.stdin.close()
        try:
            return self.process.wait(timeout=30)
        finally:
            self.process.kill()


@pytest.fixture
def mcp_process() -> Iterator[Callable[..., McpProcess]]:
    """Starts headless ``--mcp`` processes, greeted already, and sees them end cleanly."""
    running: list[McpProcess] = []

    def start(*arguments: str) -> McpProcess:
        running.append(McpProcess(*arguments))
        running[-1].hello()
        return running[-1]

    yield start
    for process in running:
        assert process.close() == 0


@pytest.fixture
def off_thread(qapp: Any) -> Callable[[Callable[[], Any]], Any]:
    """Run a call on another thread while this one keeps Qt going, as the application does."""

    def run(call: Callable[[], Any]) -> Any:
        outcome: list[Any] = []
        problem: list[BaseException] = []

        def work() -> None:
            try:
                outcome.append(call())
            except BaseException as err:
                problem.append(err)

        worker = threading.Thread(target=work, name="agent")
        worker.start()
        while worker.is_alive():
            qapp.processEvents()
        worker.join()
        if problem:
            raise problem[0]
        return outcome[0]

    return run
