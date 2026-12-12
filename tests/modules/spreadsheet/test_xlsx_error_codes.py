# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Only standard Excel error codes are written as t="e" (#590)."""

from __future__ import annotations

import io
import re
import zipfile

from atboffice.modules.spreadsheet.calc.errors import CYCLE, DIV0
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import XLSX_ERROR_CODES, write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _sheet_xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("xl/worksheets/sheet1.xml").decode("utf-8")


def _cell_xml(xml: str, ref: str) -> str:
    m = re.search(rf'<c r="{ref}"[^>]*?(?:/>|>.*?</c>)', xml)
    assert m, ref
    return m.group(0)


def _workbook() -> WorkbookModel:
    wb = WorkbookModel()
    sheet = wb.active_sheet
    sheet.set_cell(0, 0, CellData(formula='"#tag"', value="#tag"))
    sheet.set_cell(1, 0, CellData(formula="A2", value="#CYCLE!"))
    sheet.set_cell(2, 0, CellData(formula="1/0", value="#DIV/0!"))
    sheet.set_cell(3, 0, CellData(formula="A4", value=CYCLE))
    sheet.set_cell(4, 0, CellData(formula="1/0", value=DIV0))
    sheet.set_cell(5, 0, CellData(value="#CYCLE!"))  # typed text
    sheet.set_cell(6, 0, CellData(value="#N/A"))
    return wb


def test_only_standard_codes_are_errors():
    xml = _sheet_xml(write_xlsx(_workbook()))
    a1 = _cell_xml(xml, "A1")
    assert 't="str"' in a1 and "<v>#tag</v>" in a1
    for ref in ("A2", "A4"):
        assert 't="e"' in _cell_xml(xml, ref) and "<v>#NUM!</v>" in _cell_xml(xml, ref)
    for ref in ("A3", "A5"):
        assert 't="e"' in _cell_xml(xml, ref) and "<v>#DIV/0!</v>" in _cell_xml(xml, ref)
    assert 't="s"' in _cell_xml(xml, "A6")
    assert 't="e"' in _cell_xml(xml, "A7")
    for v in re.findall(r't="e"[^>]*>(?:<f>.*?</f>)?<v>(.*?)</v>', xml):
        assert v in XLSX_ERROR_CODES


def test_error_values_round_trip():
    back = read_xlsx(write_xlsx(_workbook())).active_sheet
    assert str(back.get_cell(0, 0).value) == "#tag"
    assert back.get_cell(0, 0).formula
    assert str(back.get_cell(2, 0).value) == "#DIV/0!"
    assert str(back.get_cell(1, 0).value) == "#NUM!"
    assert back.get_cell(5, 0).value == "#CYCLE!"
