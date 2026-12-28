# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""New cells take the format of their row; a selection needs no active cell (#1183)."""

from __future__ import annotations

import re
import zipfile
from io import BytesIO

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.structure import capture, restore, shift_rows
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

SHEET = "xl/worksheets/sheet1.xml"


def _xml(data: bytes) -> str:
    with zipfile.ZipFile(BytesIO(data)) as package:
        return package.read(SHEET).decode()


def _with_sheet(data: bytes, pattern: str, text: str) -> bytes:
    """``data`` with the match of ``pattern`` in its first sheet replaced by ``text``."""
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            part = source.read(name)
            if name == SHEET:
                xml, found = re.subn(pattern, lambda _m: text, part.decode(), flags=re.S)
                assert found == 1
                part = xml.encode()
            target.writestr(name, part)
    return out.getvalue()


def _styled_row_file() -> bytes:
    """Row 2 has a tiny bold font on yellow; B2 is a cell without a format in it."""
    wb = WorkbookModel()
    cell = CellData(value="x", font_size=4, bold=True, bg_color="#FFFF00")
    wb.sheets[0].set_cell(1, 0, cell)
    data = write_xlsx(wb)
    style = re.search(r'<c r="A2" s="(\d+)"', _xml(data)).group(1)
    return _with_sheet(
        data,
        r"<sheetData>.*</sheetData>",
        f'<sheetData><row r="2" s="{style}" customFormat="1" ht="5.25">'
        f'<c r="A2" s="{style}"><v>1</v></c><c r="B2" s="0"><v>2</v></c></row></sheetData>',
    )


def _styles(data: bytes) -> dict[str, str | None]:
    cells = re.findall(r'<c r="([A-Z]+\d+)"([^>]*)>', _xml(data))
    return {
        ref: (m.group(1) if (m := re.search(r'\bs="(\d+)"', rest)) else None) for ref, rest in cells
    }


def test_new_cells_take_the_format_of_their_row():
    source = _styled_row_file()
    wb = read_xlsx(source)
    sheet = wb.sheets[0]
    sheet.set_cell_value(1, 25, "new")
    sheet.set_cell_value(2, 25, "other row")
    assert sheet.get_cell(1, 25).font_size == 4
    assert sheet.get_cell(1, 25).bold
    assert sheet.get_cell(2, 25).font_size != 4

    saved = write_xlsx(wb, None, source)
    styles = _styles(saved)
    assert styles["Z2"] == styles["A2"]
    assert styles["Z2"] not in (None, "0")
    assert styles["Z3"] is None


def test_a_cell_keeps_its_own_format_in_a_formatted_row():
    source = _styled_row_file()
    wb = read_xlsx(source)
    sheet = wb.sheets[0]
    assert not sheet.get_cell(1, 1).bold
    sheet.set_cell_value(1, 2, "italic")
    sheet.get_cell(1, 2).italic = True
    saved = write_xlsx(wb, None, source)
    styles = _styles(saved)
    assert styles["B2"] == "0"  # said outright, as the row has another
    assert styles["C2"] not in (None, "0", styles["A2"])
    again = read_xlsx(saved).sheets[0]
    assert not again.get_cell(1, 1).bold
    assert again.get_cell(1, 2).italic
    assert again.get_cell(1, 2).font_size == 4


def test_a_cleared_cell_has_no_format_left():
    wb = read_xlsx(_styled_row_file())
    sheet = wb.sheets[0]
    sheet.reset_cell(1, 0)
    sheet.set_cell_value(1, 0, 5)
    assert not sheet.get_cell(1, 0).bold
    assert sheet.get_cell(1, 0).bg_color is None
    sheet.set_cell_value(4, 4, 1)
    sheet.reset_cell(4, 4)
    assert (4, 4) not in sheet.cells


def test_a_column_format_set_later_wins_where_no_row_was_formatted_here():
    wb = read_xlsx(_styled_row_file())
    sheet = wb.sheets[0]
    sheet.col_styles[5] = CellData(font_size=20)
    assert sheet.new_cell(1, 5).font_size == 20
    sheet.row_styles[1] = CellData(font_size=30)
    assert sheet.new_cell(1, 5).font_size == 30


def test_row_formats_move_with_their_rows_and_back():
    source = _styled_row_file()
    wb = read_xlsx(source)
    sheet = wb.sheets[0]
    before = capture(wb)
    shift_rows(wb, sheet, 0, 2)
    assert sheet.new_cell(3, 9).font_size == 4
    assert sheet.new_cell(1, 9).font_size != 4
    assert sheet.default_fill_at(3, 9) == "#FFFF00"
    assert sheet.default_fill_at(1, 9) is None
    assert re.search(r'<row r="4"[^>]*customFormat="1"', _xml(write_xlsx(wb, None, source)))
    restore(wb, before)
    assert sheet.new_cell(1, 9).font_size == 4
    assert sheet.default_fill_at(1, 9) == "#FFFF00"


def _selection_after_edit(view: str) -> list[str]:
    source = _with_sheet(
        write_xlsx(WorkbookModel()),
        r"<sheetViews>.*</sheetViews>",
        f'<sheetViews><sheetView workbookViewId="0">{view}</sheetView></sheetViews>',
    )
    wb = read_xlsx(source)
    wb.sheets[0].set_cell_value(0, 25, "edited")
    return re.findall(r"<selection\b[^>]*/>", _xml(write_xlsx(wb, None, source)))


@pytest.mark.parametrize(
    ("view", "expected"),
    [
        ('<selection sqref="A1:E10"/>', ['<selection sqref="A1:E10"/>']),
        ('<selection sqref="A1:B2 D4"/>', ['<selection sqref="A1:B2 D4"/>']),
        ('<selection sqref="A1:B2 junk!"/>', ['<selection sqref="A1:B2"/>']),
        ('<selection sqref="junk!"/>', []),
        (
            '<selection activeCell="B2" sqref="A1:E10"/>',
            ['<selection activeCell="B2" sqref="A1:E10"/>'],
        ),
        ('<selection activeCell="B2"/>', ['<selection activeCell="B2" sqref="B2"/>']),
    ],
)
def test_selected_ranges_are_kept(view, expected):
    assert _selection_after_edit(view) == expected


def test_opening_such_a_file_selects_its_ranges(qtbot):
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    source = _with_sheet(
        write_xlsx(WorkbookModel()),
        r"<sheetViews>.*</sheetViews>",
        '<sheetViews><sheetView workbookViewId="0"><selection sqref="B2:E10"/>'
        "</sheetView></sheetViews>",
    )
    wb = read_xlsx(source)
    view = SpreadsheetView(workbook=wb)
    qtbot.addWidget(view)
    assert view.selection.active_cell == (1, 1)
    view.selection.select_cell(4, 4)
    view.model.set_cell_value(0, 25, "edited")
    assert '<selection activeCell="E5" sqref="E5"/>' in _xml(write_xlsx(wb, None, source))
