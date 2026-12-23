# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Saving a changed sheet puts its rows in as text; loading holds the collector (#882)."""

from __future__ import annotations

import gc
import time

import pytest

from atboffice.modules.spreadsheet.io import xlsx_writer
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.vfs import etree as ET

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
ROWS = '<sheetData><row r="1"><c r="A1" t="str"><v>é &amp; b</v></c></row></sheetData>'


@pytest.mark.parametrize(
    "source",
    [
        f'<worksheet xmlns="{NS}"><dimension ref="A1"/><sheetData><row r="9"/></sheetData>'
        "<pageMargins/></worksheet>",
        f'<worksheet xmlns="{NS}"><dimension ref="A1"/><sheetData/><pageMargins/></worksheet>',
        f'<worksheet xmlns="{NS}"><dimension ref="A1"/><pageMargins/></worksheet>',
        f'<x:worksheet xmlns:x="{NS}"><x:dimension ref="A1"/><x:sheetData><x:row r="9"/>'
        "</x:sheetData><x:pageMargins/></x:worksheet>",
    ],
)
def test_rows_are_replaced_in_place(source: str) -> None:
    out = xlsx_writer._splice_sheet_data(source.encode(), ROWS, "A1:B2")
    root = ET.fromstring(out)
    assert [el.tag for el in root] == [
        f"{{{NS}}}{name}" for name in ("dimension", "sheetData", "pageMargins")
    ]
    assert root[0].get("ref") == "A1:B2"
    (cell,) = root.iter(f"{{{NS}}}c")
    assert cell[0].text == "é & b"
    assert [row.get("r") for row in root.iter(f"{{{NS}}}row")] == ["1"]


def test_a_large_sheet_is_saved_in_seconds() -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    for r in range(3000):
        for c in range(40):
            sheet.set_cell_value(r, c, r * c)
    loaded = read_xlsx(write_xlsx(wb))
    loaded.sheets[0].set_cell_value(0, 0, "changed")
    loaded.sheets[0].dirty = True
    start = time.perf_counter()
    again = read_xlsx(write_xlsx(loaded)).sheets[0]
    assert time.perf_counter() - start < 25
    assert again.get_cell_value(0, 0) == "changed"
    assert again.get_cell_value(2999, 39) == 2999 * 39


def test_the_collector_runs_again_after_loading() -> None:
    data = write_xlsx(WorkbookModel())
    assert gc.isenabled()
    read_xlsx(data)
    assert gc.isenabled()
    with pytest.raises(ValueError):
        read_xlsx(b"not a workbook")
    assert gc.isenabled()
