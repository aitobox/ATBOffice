# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Array (CSE) formulas of a file keep their range through calculation and saving (#1054)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.calc.errors import CALC, SPILL
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import structure
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__31ed97c6f4e0__matrix-multiplication.xlsx"
)


def _array_sheet(book):
    return next(sh for sh in book.sheets if sh.extra.get("xlsx_array_formulas"))


@pytest.fixture
def book():
    return read_xlsx(FIXTURE)


def _cell_xml(path: Path, ref: str) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    found = re.search(rf'<c r="{ref}"[^>]*?(?:/>|>.*?</c>)', xml)
    assert found is not None
    return found.group()


def _values(sheet, *cells):
    return [pytest.approx(sheet.get_cell_value(r, c)) for r, c in cells]


def test_unrelated_edit_keeps_the_array(book, tmp_path) -> None:
    sheet = _array_sheet(book)
    sheet.set_cell_value(0, 25, "edited")
    book.recalculate()
    assert _values(sheet, (4, 6), (5, 6)) == [49.2, 103.6]

    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    assert '<f t="array" ref="G5:G6">MMULT(A1:C2,E1:E3)</f>' in _cell_xml(out, "G5")
    assert "#" not in _cell_xml(out, "G5")
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(out) as b:
        lost = set(a.namelist()) - set(b.namelist())
        assert lost <= {"xl/calcChain.xml"}  # Excel builds it again

    again = _array_sheet(read_xlsx(out))
    assert _values(again, (4, 6), (5, 6)) == [49.2, 103.6]


def test_array_follows_its_sources(book) -> None:
    sheet = _array_sheet(book)
    sheet.set_cell_value(0, 0, 2)
    book.recalculate()
    assert _values(sheet, (4, 6), (5, 6)) == [54.4, 103.6]


def test_user_data_in_the_range_still_blocks_it(book, tmp_path) -> None:
    sheet = _array_sheet(book)
    book.recalculate()
    sheet.set_cell_value(5, 6, 1)
    book.recalculate()
    assert sheet.get_cell_value(4, 6) == SPILL
    assert sheet.get_cell_value(5, 6) == 1

    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    xml = _cell_xml(out, "G5")
    assert 't="e"' in xml and "<v>#VALUE!</v>" in xml and "#SPILL!" not in xml


def test_array_moves_with_inserted_rows_and_undo(book, tmp_path) -> None:
    sheet = _array_sheet(book)
    snap = structure.capture(book)
    structure.shift_rows(book, sheet, 0, 1)
    book.recalculate()
    assert _values(sheet, (5, 6), (6, 6)) == [49.2, 103.6]
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    assert '<f t="array" ref="G6:G7">MMULT(A2:C3,E2:E4)</f>' in _cell_xml(out, "G6")

    structure.restore(book, snap)
    book.recalculate()
    assert _values(sheet, (4, 6), (5, 6)) == [49.2, 103.6]
    write_xlsx(book, out)
    assert '<f t="array" ref="G5:G6">MMULT(A1:C2,E1:E3)</f>' in _cell_xml(out, "G5")


def test_deleting_the_anchor_leaves_plain_values(book) -> None:
    sheet = _array_sheet(book)
    structure.shift_rows(book, sheet, 4, -1)
    assert not sheet.extra["xlsx_array_formulas"] and not sheet.extra["_spills"]
    assert sheet.get_cell(4, 6).spill_origin is None
    assert _values(sheet, (4, 6)) == [103.6]


def _workbook_with(tmp_path, rows: str) -> WorkbookModel:
    """The fixture with other cells in its first sheet."""
    path = tmp_path / "in.xlsx"
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(path, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                xml = re.sub(
                    r"<sheetData>.*</sheetData>",
                    lambda _m: f"<sheetData>{rows}</sheetData>",
                    data.decode(),
                    flags=re.S,
                )
                data = xml.encode()
            dst.writestr(name, data)
    return read_xlsx(path)


def test_one_row_and_one_column_results_fill_the_range(tmp_path) -> None:
    book = _workbook_with(
        tmp_path,
        '<row r="1"><c r="A1"><v>1</v></c><c r="B1"><v>2</v></c>'
        '<c r="D1"><f t="array" ref="D1:F2">A1:B1*10</f><v>10</v></c><c r="E1"><v>20</v></c></row>'
        '<row r="2"><c r="A2"><v>3</v></c></row>'
        '<row r="4"><c r="D4"><f t="array" ref="D4:E5">A1:A2*10</f><v>10</v></c></row>',
    )
    sheet = _array_sheet(book)
    book.recalculate()
    got = [[str(sheet.get_cell_value(r, c)) for c in range(3, 6)] for r in (0, 1)]
    assert got[0] == got[1]
    assert [float(v) for v in got[0][:2]] == [10, 20] and got[0][2] == "#N/A"
    assert [[sheet.get_cell_value(r, c) for c in (3, 4)] for r in (3, 4)] == [[10, 10], [30, 30]]


def test_dynamic_array_changes_size(tmp_path) -> None:
    book = _workbook_with(
        tmp_path,
        '<row r="1"><c r="A1"><v>2</v></c><c r="C1" cm="1">'
        '<f t="array" ref="C1:C2">_xlfn.SEQUENCE(A1)</f><v>1</v></c></row>'
        '<row r="2"><c r="C2"><v>2</v></c></row>',
    )
    sheet = _array_sheet(book)
    sheet.set_cell_value(0, 0, 3)
    book.recalculate()
    assert [sheet.get_cell_value(r, 2) for r in range(3)] == [1, 2, 3]
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    assert 'ref="C1:C3"' in _cell_xml(out, "C1")


def test_huge_array_range_is_not_filled(tmp_path) -> None:
    book = _workbook_with(
        tmp_path,
        '<row r="1"><c r="A1"><v>2</v></c>'
        '<c r="C1"><f t="array" ref="C1:XFD1048576">A1*2</f><v>4</v></c></row>',
    )
    book.recalculate()
    assert _array_sheet(book).get_cell_value(0, 2) == 4


@pytest.mark.parametrize("error", [SPILL, CALC])
def test_errors_unknown_to_excel_2010_are_not_written(book, tmp_path, error) -> None:
    sheet = _array_sheet(book)
    sheet.get_cell(4, 6).value = error
    sheet.dirty = True
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    assert "<v>#VALUE!</v>" in _cell_xml(out, "G5")
