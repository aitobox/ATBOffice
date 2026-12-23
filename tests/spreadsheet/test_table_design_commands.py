# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table rename, resize and header row; names from a selection; refresh; outline (#881)."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names, outline
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.tools.table_design import _renamed
from atboffice.vfs import etree as ET
from tests.spreadsheet.ledger_command_helpers import Book

ROWS = [["Item", "Qty", None], ["a", 1, 10], ["b", 2, 20], ["c", 3, 30]]


def _source() -> bytes:
    """The bytes of a workbook with table ``Sales`` in A2:B4 of sheet ``Data``."""
    book = Book("Data")
    book.ok("ledger.cell.set_values", range="A2", values=[row[:2] for row in ROWS[:3]])
    book.ok("ledger.table.format", range="A2:B4", style="TableStyleMedium2")
    book.ok("ledger.table.rename", table="Table1", name="Sales")
    book.ok("ledger.cell.set_formulas", range="E1", formulas=[["SUM(Sales[Qty])"]])
    return write_xlsx(book.workbook)


def _loaded() -> Book:
    book = Book()
    loaded = read_xlsx(_source())
    book.workbook.sheets[0].name = "Old"
    # the helper owns its workbook: move the loaded sheet into it
    book.workbook.add_sheet("Data", index=0, sheet=loaded.sheets[0])
    return book


def _made() -> Book:
    book = Book()
    book.ok("ledger.cell.set_values", range="A2", values=ROWS)
    book.ok("ledger.table.format", range="A2:B5", style="TableStyleMedium2")
    book.ok("ledger.cell.set_formulas", range="E1", formulas=[["SUM(Table1[Qty])"]])
    return book


def _excel_view(workbook: WorkbookModel) -> tuple[str, str, int, list[str], bool]:
    """(name, ref, header rows, columns, has filter) as the saved table part states them."""
    with zipfile.ZipFile(io.BytesIO(write_xlsx(workbook))) as zf:
        (part,) = [n for n in zf.namelist() if n.startswith("xl/tables/")]
        root = ET.fromstring(zf.read(part))
    columns = root.find("{*}tableColumns")
    assert columns is not None
    assert int(columns.get("count", "0")) == len(columns)
    assert root.get("name") == root.get("displayName")
    return (
        root.get("displayName", ""),
        root.get("ref", ""),
        int(root.get("headerRowCount", "1")),
        [c.get("name", "") for c in columns],
        root.find("{*}autoFilter") is not None,
    )


# ------------------------------------------------------------------ tables


def test_rename_follows_into_formulas_and_undoes() -> None:
    book = _made()
    assert book.value("E1") == 6
    book.ok("ledger.table.rename", table="table1", name="Stock")
    assert book.cell("E1").formula == "SUM(Stock[Qty])"
    assert book.value("E1") == 6
    assert _excel_view(book.workbook)[0] == "Stock"
    book.undo()
    assert book.cell("E1").formula == "SUM(Table1[Qty])"
    assert book.sheet().tables[0].name == "Table1"


@pytest.mark.parametrize("name", ["", "two words", "A1", "R1C1", "1st"])
def test_rename_refuses_names_excel_does_not_take(name: str) -> None:
    book = _made()
    assert book.error("ledger.table.rename", table="Table1", name=name)["code"] == "invalid_params"
    assert book.sheet().tables[0].name == "Table1"


def test_rename_refuses_a_name_in_use() -> None:
    book = _made()
    book.ok("ledger.name.define", name="Taken", range="H1")
    assert book.error("ledger.table.rename", table="Table1", name="taken")["code"]


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("SUM(T[Qty])", "SUM(New[Qty])"),
        ("ROWS(t)+T[@Qty]", "ROWS(New)+New[@Qty]"),
        ('"T"&T[[#Headers],[T]]', '"T"&New[[#Headers],[T]]'),
        ("'T'!A1+T.x+xT+T(1)", "'T'!A1+T.x+xT+T(1)"),
    ],
)
def test_only_references_to_the_table_are_renamed(formula: str, expected: str) -> None:
    assert _renamed(formula, "T", "New") == expected


def test_resize_adds_a_column_and_rows() -> None:
    book = _made()
    book.ok("ledger.table.resize", table="Table1", range="A2:C4")
    table = book.sheet().tables[0]
    assert [c.name for c in table.columns] == ["Item", "Qty", "Column3"]
    assert book.value("C2") == "Column3"  # an empty heading is filled in
    assert book.value("E1") == 3  # the last row is outside now
    assert _excel_view(book.workbook)[1:4] == ("A2:C4", 1, ["Item", "Qty", "Column3"])
    book.undo()
    assert book.value("C2") is None
    assert book.value("E1") == 6


@pytest.mark.parametrize("target", ["A3:B5", "A2:B2", "G2:H5"])
def test_resize_keeps_the_header_row_and_some_data(target: str) -> None:
    book = _made()
    assert book.error("ledger.table.resize", table="Table1", range=target)["code"]
    assert book.sheet().tables[0].ref in ("", "A2:B5")


def test_resize_refuses_another_table() -> None:
    book = _made()
    book.ok("ledger.cell.set_values", range="C2", values=[["X", "Y"], [1, 2]])
    book.ok("ledger.table.format", range="C2:D3", style="TableStyleMedium2")
    assert book.error("ledger.table.resize", table="Table1", range="A2:C5")["code"]


def test_header_row_goes_and_comes_back() -> None:
    book = _made()
    book.ok("ledger.table.header_row", table="Table1", show=False)
    assert (book.value("A2"), book.value("A3")) == (None, "a")
    assert book.value("E1") == 6
    assert _excel_view(book.workbook) == ("Table1", "A3:B5", 0, ["Item", "Qty"], False)
    book.ok("ledger.table.header_row", table="Table1", show=True)
    assert (book.value("A2"), book.value("B2")) == ("Item", "Qty")
    assert _excel_view(book.workbook) == ("Table1", "A2:B5", 1, ["Item", "Qty"], True)


def test_header_row_needs_an_empty_row_above() -> None:
    book = _made()
    book.ok("ledger.table.header_row", table="Table1", show=False)
    book.ok("ledger.cell.set_values", range="B2", values=[["mine"]])
    assert book.error("ledger.table.header_row", table="Table1", show=True)["code"]
    assert book.value("B2") == "mine"


def test_a_table_of_the_file_is_saved_with_its_changes() -> None:
    wb = read_xlsx(_source())
    assert _excel_view(wb) == ("Sales", "A2:B4", 1, ["Item", "Qty"], True)
    book = _loaded()
    book.ok("ledger.table.rename", table="Sales", name="Stock")
    assert book.cell("E1", "Data").formula == "SUM(Stock[Qty])"

    from atboffice.modules.spreadsheet.tools import table_design

    sheet = wb.sheets[0]
    table_design.rename_table(wb, sheet.tables[0], "Stock")
    table_design.resize_table(wb, sheet, sheet.tables[0], (1, 0, 4, 2))
    assert _excel_view(wb)[:4] == ("Stock", "A2:C5", 1, ["Item", "Qty", "Column3"])


def test_rows_inserted_above_move_the_saved_table() -> None:
    """The table part of the file used to keep the old range."""
    from atboffice.modules.spreadsheet.models import structure

    wb = read_xlsx(_source())
    structure.shift_rows(wb, wb.sheets[0], 0, 2)
    assert _excel_view(wb)[1] == "A4:B6"


# ------------------------------------------------- names, refresh, outline


def test_names_from_the_top_row_and_left_column() -> None:
    book = Book("My Sheet")
    book.ok(
        "ledger.cell.set_values",
        range="A1",
        values=[[None, "Unit price", "A1"], ["2019", 1, 2], ["", 3, 4]],
    )
    result = book.ok(
        "ledger.name.create_from_selection", range="A1:C3", top_row=True, left_column=True
    )
    assert result["names"] == {
        "Unit_price": "'My Sheet'!$B$2:$B$3",
        "A1_": "'My Sheet'!$C$2:$C$3",  # not a cell reference
        "_2019": "'My Sheet'!$B$2:$C$2",
    }
    book.ok("ledger.cell.set_formulas", range="E1", formulas=[["SUM(Unit_price)"]])
    assert book.value("E1") == 4
    book.undo()
    book.undo()
    assert defined_names.read(book.workbook) == []


def test_names_need_a_side_and_a_label() -> None:
    book = Book()
    assert book.error("ledger.name.create_from_selection", range="A1:B2")["code"]
    assert book.error("ledger.name.create_from_selection", range="A1:B2", top_row=True)["code"]


def test_refresh_all_without_pivots_recalculates() -> None:
    book = Book()
    book.ok("ledger.cell.set_formulas", range="A1", formulas=[["1+1"]])
    assert book.ok("ledger.data.refresh_all") == {"pivot_tables": 0, "failed": []}
    assert book.value("A1") == 2


def test_outline_settings_move_the_summary_and_are_saved() -> None:
    book = Book()
    sheet = book.sheet()
    outline.group(sheet, "row", 2, 4)
    assert outline.groups(sheet, "row")[0].summary == 5
    result = book.ok("ledger.outline.settings", summary_below=False)
    assert (result["summary_below"], result["summary_right"]) == (False, True)
    assert outline.groups(sheet, "row")[0].summary == 1
    again = read_xlsx(write_xlsx(book.workbook))
    assert outline.summary_first(again.sheets[0], "row")

    again.sheets[0].extra["outline_pr"] = {"summaryBelow": "1", "summaryRight": "0"}
    again.sheets[0].dirty = True
    third = read_xlsx(write_xlsx(again)).sheets[0]  # a sheet that came from a file
    assert (outline.summary_first(third, "row"), outline.summary_first(third, "col")) == (
        False,
        True,
    )
    book.undo()
    assert outline.groups(sheet, "row")[0].summary == 5


def test_headings_with_line_breaks_keep_the_part_untouched() -> None:
    from atboffice.modules.spreadsheet.io.xlsx_tables import parse_table_part, patch_table_part
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    part = (
        f'<table xmlns="{ns}" id="1" name="T" displayName="T" ref="A1:B2"><autoFilter ref="A1:B2"/>'
        '<tableColumns count="2"><tableColumn id="1" name="Unit_x000D__x000a_price"/>'
        '<tableColumn id="2" name="2019"/></tableColumns></table>'
    ).encode()
    table = parse_table_part(part, "t.xml", 1)
    assert table is not None
    sheet = SheetDataModel()
    sheet.set_cell_value(0, 0, "Unit\r\nprice")
    sheet.set_cell_value(0, 1, 2019)
    sheet.dirty = True
    assert patch_table_part(part, table, sheet) is None
    sheet.set_cell_value(0, 0, "New\nname")  # a heading typed over
    patched = patch_table_part(part, table, sheet)
    assert patched is not None and b'name="New_x000a_name"' in patched
