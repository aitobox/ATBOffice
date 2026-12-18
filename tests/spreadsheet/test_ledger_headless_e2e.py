# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger end to end with no window: open, read, edit, undo, save, reopen (#693, L6).

Everything goes through the command bus as an agent or a script would, and the
test checks that no widget was created on the way.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from atboffice.control.commands import CommandBus, CommandRegistry
from atboffice.control.runtime import open_headless_session, save_session
from atboffice.control.session import DocumentSession, SessionManager
from atboffice.modules.spreadsheet.commands import ledger_commands

CUSTOM_PART = "customXml/item1.xml"


class Agent:
    """A command bus over its own sessions, calling ``ledger.*`` commands by name."""

    def __init__(self) -> None:
        self.sessions = SessionManager()
        registry = CommandRegistry()
        registry.register_all(ledger_commands())
        self.bus = CommandBus(registry, self.sessions)
        self.session: DocumentSession | None = None

    def open(self, path: Path) -> DocumentSession:
        self.session = open_headless_session(path, sessions=self.sessions)
        return self.session

    def __call__(self, name: str, /, **params: Any) -> Any:
        assert self.session is not None
        result = self.bus.execute(self.session.session_id, name, params, origin="agent")
        assert result.ok, result.error.as_dict() if result.error else result
        return result.data

    def values(self, rng: str, sheet: str) -> list[list[Any]]:
        return self("ledger.read.range", range=rng, sheet=sheet, include=["values"])["values"]

    def undo(self) -> None:
        assert self.session is not None
        assert self.bus.undo(self.session.session_id).ok

    def redo(self) -> None:
        assert self.session is not None
        assert self.bus.redo(self.session.session_id).ok


_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


def _cell(ref: str, value: object) -> str:
    if isinstance(value, str) and value.startswith("="):
        return f'<c r="{ref}"><f>{value[1:]}</f></c>'
    if isinstance(value, str):
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'
    return f'<c r="{ref}"><v>{value}</v></c>'


def _sheet_xml(rows: list[list[object]]) -> str:
    body = "".join(
        f'<row r="{r}">' + "".join(_cell(f"{'ABC'[c]}{r}", v) for c, v in enumerate(row)) + "</row>"
        for r, row in enumerate(rows, start=1)
    )
    return f'<worksheet xmlns="{_NS}"><sheetData>{body}</sheetData></worksheet>'


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A minimal .xlsx written by hand, with a part Ledger does not model."""
    sheet = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    parts = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{sheet}.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            f'ContentType="{sheet}.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" '
            f'ContentType="{sheet}.worksheet+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{_PKG_REL}"><Relationship Id="rId1" '
            f'Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{_NS}" xmlns:r="{_REL}"><sheets>'
            '<sheet name="Data" sheetId="1" r:id="rId1"/>'
            '<sheet name="Summary" sheetId="2" r:id="rId2"/>'
            "</sheets></workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{_PKG_REL}">'
            f'<Relationship Id="rId1" Type="{_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
            "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": _sheet_xml(
            [["Item", "Qty", "Price"], ["pear", 3, 2.0], ["apple", 5, 1.5], ["fig", 1, 4.0]]
        ),
        "xl/worksheets/sheet2.xml": _sheet_xml([["Total qty", "=SUM(Data!B2:B4)"]]),
        CUSTOM_PART: "<keep-me/>",
    }
    path = tmp_path / "source.xlsx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        for name, text in parts.items():
            prolog = "" if name == CUSTOM_PART else '<?xml version="1.0" encoding="UTF-8"?>'
            package.writestr(name, prolog + text)
    return path


def _widget_count() -> int:
    app = QApplication.instance()
    return len(app.allWidgets()) if isinstance(app, QApplication) else 0


def test_open_edit_undo_save_and_reopen_without_a_window(source: Path, tmp_path: Path) -> None:
    widgets_before = _widget_count()
    agent = Agent()
    agent.open(source)

    # Inspect.
    sheets = agent("ledger.read.sheets")["sheets"]
    assert [s["name"] for s in sheets] == ["Data", "Summary"]
    assert sheets[0]["used_range"] == "A1:C4"
    agent("ledger.calc.recalculate")
    assert agent.values("B1", "Summary") == [[9]]
    formulas = agent("ledger.read.range", range="B1", sheet="Summary", include=["formulas"])
    assert formulas["formulas"] == [["=SUM(Data!B2:B4)"]]

    # Cells and formulas: the cross-sheet total follows.
    agent("ledger.cell.set_values", sheet="Data", range="B2", values=[[10]])
    agent(
        "ledger.cell.set_formulas",
        sheet="Data",
        range="D2",
        formulas=[["=B2*C2"], ["=B3*C3"], ["=B4*C4"]],
    )
    assert agent.values("B1", "Summary") == [[16]]
    assert agent.values("D2:D4", "Data") == [[20.0], [7.5], [4.0]]

    # Formatting.
    agent("ledger.format.font", sheet="Data", range="A1:D1", bold=True)
    agent("ledger.format.number_format", sheet="Data", range="D2:D4", format_code="0.00")
    assert agent("ledger.read.range", sheet="Data", range="D3", include=["text"])["text"] == [
        ["7.50"]
    ]

    # Sort by quantity, largest first; formulas move with their rows.
    agent(
        "ledger.data.sort",
        sheet="Data",
        range="A1:D4",
        keys=[{"column": "B", "descending": True}],
        has_header=True,
    )
    assert agent.values("A2:A4", "Data") == [["pear"], ["apple"], ["fig"]]
    assert agent.values("D2:D4", "Data") == [[20.0], [7.5], [4.0]]

    # Rows, columns and sheets.
    agent("ledger.row.insert", sheet="Data", row=2)
    agent("ledger.col.insert", sheet="Data", column="A")
    assert agent.values("B3", "Data") == [["pear"]]
    assert agent("ledger.read.range", sheet="Summary", range="B1", include=["formulas"])[
        "formulas"
    ] == [["=SUM(Data!C3:C5)"]]
    agent("ledger.sheet.add", name="Notes")
    agent("ledger.sheet.rename", sheet="Notes", new_name="Read me")
    agent("ledger.cell.set_values", sheet="Read me", range="A1", values=[["edited headless"]])

    # Undo and redo the last three steps.
    agent.undo()
    agent.undo()
    agent.undo()
    assert [s["name"] for s in agent("ledger.read.sheets")["sheets"]] == ["Data", "Summary"]
    agent.redo()
    agent.redo()
    agent.redo()
    assert agent.values("A1", "Read me") == [["edited headless"]]

    # Save and reopen in a fresh process-like registry.
    out = save_session(agent.session, tmp_path / "out.xlsx")
    reopened = Agent()
    reopened.open(out)
    assert [s["name"] for s in reopened("ledger.read.sheets")["sheets"]] == [
        "Data",
        "Summary",
        "Read me",
    ]
    assert reopened.values("B1:E1", "Data") == [["Item", "Qty", "Price", None]]
    assert reopened.values("B3:D5", "Data") == [
        ["pear", 10, 2],
        ["apple", 5, 1.5],
        ["fig", 1, 4],
    ]
    cells = reopened("ledger.read.range", sheet="Data", range="E3", include=["formulas", "styles"])
    assert cells["formulas"] == [["=C3*D3"]]
    header = reopened("ledger.read.range", sheet="Data", range="B1", include=["styles"])
    assert header["styles"][0][0]["bold"] is True
    assert reopened("ledger.read.range", sheet="Data", range="E3", include=["formats"])[
        "formats"
    ] == [["0.00"]]
    reopened("ledger.calc.recalculate")
    assert reopened.values("B1", "Summary") == [[16]]
    assert reopened.values("A1", "Read me") == [["edited headless"]]

    with zipfile.ZipFile(out) as package:
        assert package.read(CUSTOM_PART) == b"<keep-me/>"

    assert _widget_count() == widgets_before
