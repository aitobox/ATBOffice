# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #558: no error is swallowed without a log line or a stated reason (AGENTS.md rule 6)."""

from __future__ import annotations

import ast
import io
import logging
import tokenize
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "atboffice"


def _silent_handlers(path: Path) -> list[int]:
    """Line numbers of ``except ...: pass`` blocks with no comment saying why."""
    text = path.read_text(encoding="utf-8")
    commented = {
        tok.start[0]
        for tok in tokenize.generate_tokens(io.StringIO(text).readline)
        if tok.type == tokenize.COMMENT
    }
    found = []
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.ExceptHandler)
            and len(node.body) == 1
            and isinstance(node.body[0], ast.Pass)
            and node.lineno not in commented
            and node.body[0].lineno not in commented
        ):
            found.append(node.lineno)
    return found


def test_no_silent_except_pass_in_product_code() -> None:
    offenders = [
        f"{path.relative_to(SRC)}:{line}"
        for path in sorted(SRC.rglob("*.py"))
        for line in _silent_handlers(path)
    ]
    assert offenders == []


def test_xmlss_reader_logs_malformed_attributes(caplog) -> None:
    from atboffice.modules.spreadsheet.io.xmlss_io import read_xmlss_workbook

    xml = b"""<?xml version="1.0"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
 <Worksheet ss:Name="Sheet1">
  <Table>
   <Column ss:Width="wide"/>
   <Row ss:Height="tall"><Cell ss:MergeAcross="many"><Data ss:Type="String">x</Data></Cell></Row>
  </Table>
 </Worksheet>
</Workbook>"""
    with caplog.at_level(logging.DEBUG, logger="atboffice.modules.spreadsheet.io.xmlss_io"):
        wb = read_xmlss_workbook(xml)
    assert wb.sheets[0].get_cell_value(0, 0) == "x"
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "column width" in messages
    assert "row height" in messages
    assert "MergeAcross" in messages


def test_formula_crash_is_logged_and_shows_value_error(caplog, monkeypatch) -> None:
    from atboffice.modules.spreadsheet.calc import evaluator
    from atboffice.modules.spreadsheet.models.sheet_model import CellData
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.set_cell(0, 0, CellData(formula="=1+1"))

    def boom(*_args, **_kwargs):
        raise RuntimeError("evaluator bug")

    monkeypatch.setattr(evaluator, "evaluate", boom)
    with caplog.at_level(logging.DEBUG, logger="atboffice.modules.spreadsheet.calc.dag"):
        wb.recalculate()
    assert str(sheet.get_cell_value(0, 0)) == "#VALUE!"
    assert any("raised" in r.getMessage() and r.exc_info for r in caplog.records)
