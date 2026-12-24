# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``<col width>`` text of columns nobody resized survives a save (#922)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import excel_units, structure
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

MACROS = "tests/docs/excel/craft/libreoffice__4353ee73ebbf__VariousTestMacros.xlsm"
# B and C are the same whole number of pixels wide, D is hidden, E is resized below.
COLS = (
    '<cols><col min="2" max="2" width="9.06640625" customWidth="1"/>'
    '<col min="3" max="3" width="9.1" customWidth="1"/>'
    '<col min="4" max="4" width="12.65" hidden="1" customWidth="1"/>'
    '<col min="5" max="5" width="20.7109375" customWidth="1"/></cols>'
)


def _widths(data: bytes) -> dict[int, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        xml = package.read("xl/worksheets/sheet1.xml").decode()
    return {
        c: re.search(r'width="([^"]+)"', attrs)[1]
        for lo, hi, attrs in re.findall(r'<col min="(\d+)" max="(\d+)"([^>]*)>', xml)
        for c in range(int(lo), int(hi) + 1)
    }


def _book() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(WorkbookModel()))) as source:
        with zipfile.ZipFile(out, "w") as target:
            for name in source.namelist():
                data = source.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    data = data.replace(b"<sheetData", COLS.encode() + b"<sheetData", 1)
                target.writestr(name, data)
    return out.getvalue()


@pytest.fixture(params=[1.0, 2.0])
def scale(request, monkeypatch: pytest.MonkeyPatch) -> float:
    monkeypatch.setattr(excel_units, "_screen_scale", request.param)
    return request.param


def test_macro_workbook_keeps_its_fractional_width(scale: float) -> None:
    workbook = read_xlsx(MACROS)
    workbook.sheets[0].set_cell_value(40, 0, 1)
    assert _widths(write_xlsx(workbook, None, source_opc=MACROS)) == {
        2: "9.06640625",
        3: "9.06640625",
    }


def test_each_column_keeps_its_own_text_until_it_is_resized(scale: float) -> None:
    data = _book()
    workbook = read_xlsx(io.BytesIO(data))
    sheet = workbook.sheets[0]
    before = sheet.geometry.col_size(4)
    sheet.geometry.set_col_width(4, 150)
    sheet.dirty = True
    saved = _widths(write_xlsx(workbook, None, source_opc=data))
    assert (saved[2], saved[3], saved[4]) == ("9.06640625", "9.1", "12.65")
    mdw = sheet.extra["excel_mdw"]
    assert excel_units.width_to_px(float(saved[5]), mdw) == 150

    sheet.geometry.set_col_width(4, before)  # as undo does
    assert _widths(write_xlsx(workbook, None, source_opc=data))[5] == "20.7109375"


def test_width_text_moves_with_its_column_and_back() -> None:
    data = _book()
    workbook = read_xlsx(io.BytesIO(data))
    sheet = workbook.sheets[0]
    before = structure.capture(workbook)
    structure.shift_cols(workbook, sheet, 1, 1)
    saved = _widths(write_xlsx(workbook, None, source_opc=data))
    assert (saved[3], saved[4], saved[5]) == ("9.06640625", "9.1", "12.65")
    structure.restore(workbook, before)
    saved = _widths(write_xlsx(workbook, None, source_opc=data))
    assert (saved[2], saved[3], saved[4]) == ("9.06640625", "9.1", "12.65")
