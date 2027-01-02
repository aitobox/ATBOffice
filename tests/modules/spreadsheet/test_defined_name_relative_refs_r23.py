# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1410: relative references in a defined name count from the cell that uses the name."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.spreadsheet.calc.name_offsets import has_offsets, shown_at, typed_at
from atboffice.modules.spreadsheet.dialogs.name_manager_dialog import NameManagerDialog
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names, structure
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

LOAN = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__2f5faec9de3a__tdf171828_fail_to_import_file.xlsx"
)


@pytest.fixture
def wb(qapp: object) -> WorkbookModel:
    """Sheet1 with ``10 * row + column`` in A1:J10."""
    book = WorkbookModel()
    book.add_sheet("Other")
    for r in range(10):
        for c in range(10):
            book.sheets[0].cells[(r, c)] = CellData(value=10 * r + c)
    return book


def _value(book: WorkbookModel, ref: str, cell: tuple[int, int], formula: str = "=Near") -> Any:
    defined_names.set_name(book, "Near", ref)
    book.sheets[0].cells[cell] = CellData(formula=formula)
    book.recalculate()
    return book.sheets[0].cells[cell].value


@pytest.mark.parametrize(
    ("ref", "cell", "expected"),
    [
        ("Sheet1!$L1048576", (5, 11), None),  # the cell above, in an empty column
        ("Sheet1!$C1048576", (5, 11), 42),  # column C, one row up
        ("Sheet1!$C3", (5, 11), 72),  # column C, two rows down
        ("Sheet1!XFB1", (5, 11), 58),  # three columns to the left
        ("Sheet1!B1", (5, 11), None),  # one column to the right
        ("Sheet1!XFD1048576", (1, 1), 0),  # up and to the left
        ("Sheet1!C$2", (5, 11), None),
        ("Sheet1!XFC$2", (5, 11), 19),  # row 2, two columns to the left
        ("Sheet1!$G$8", (5, 11), 76),  # absolute: the same everywhere
    ],
)
def test_one_cell(wb: WorkbookModel, ref: str, cell: tuple[int, int], expected: Any) -> None:
    assert _value(wb, ref, cell) == expected


def test_areas_and_areas_round_the_edge(wb: WorkbookModel) -> None:
    assert _value(wb, "Sheet1!XFB1:XFD1", (5, 10), "=SUM(Near)") == 57 + 58 + 59
    assert _value(wb, "Sheet1!$A1:$C1", (4, 10), "=SUM(Near)") == 40 + 41 + 42
    assert _value(wb, "Sheet1!$A$1:$C$1", (4, 10), "=SUM(Near)") == 3
    # from one row up to one row down: in the name, the first corner stands below the other
    assert _value(wb, "Sheet1!$A1048576:$A2", (5, 12), "=SUM(Near)") == 40 + 50 + 60


def test_a_name_through_another_name(wb: WorkbookModel) -> None:
    defined_names.set_name(wb, "Twice", "Near*2")
    wb.sheets[0].cells[(3, 11)] = CellData(formula="=Twice")
    assert _value(wb, "Sheet1!$A1", (4, 11), "=Twice") == 80
    assert wb.sheets[0].cells[(3, 11)].value == 60


def test_every_user_follows_the_cells_it_reads(wb: WorkbookModel) -> None:
    sheet = wb.sheets[0]
    defined_names.set_name(wb, "Twice", "Near*2")
    defined_names.set_name(wb, "Near", "Sheet1!$A1")
    for r in range(10):
        sheet.cells[(r, 11)] = CellData(formula="=Twice")
    wb.recalculate()
    sheet.set_cell_value(6, 0, 7)
    wb.recalculate_cells("Sheet1", [(6, 0)])
    assert [sheet.cells[(r, 11)].value for r in (5, 6, 7)] == [100, 14, 140]


def test_a_running_total_through_a_name_is_calculated_in_order(wb: WorkbookModel) -> None:
    sheet = wb.sheets[0]
    defined_names.set_name(wb, "Total", "SUM(Sheet1!$A1,Sheet1!$L1048576)")
    for r in reversed(range(1, 10)):
        sheet.cells[(r, 11)] = CellData(formula="=Total")
    wb.recalculate()
    assert wb.circular_cells == []
    assert sheet.cells[(9, 11)].value == sum(range(10, 100, 10))


def test_rows_columns_and_moves_leave_distances_alone(wb: WorkbookModel) -> None:
    sheet = wb.sheets[0]
    defined_names.set_name(wb, "Above", "Sheet1!$C1048576+Sheet1!$A$5")
    structure.shift_rows(wb, sheet, 2, 1)
    assert defined_names.lookup(wb, "Above").ref == "Sheet1!$C1048576+Sheet1!$A$6"
    structure.shift_cols(wb, sheet, 1, 1)
    assert defined_names.lookup(wb, "Above").ref == "Sheet1!$D1048576+Sheet1!$A$6"
    defined_names.set_name(wb, "Here", "Sheet1!A1+Sheet1!$A$1")
    structure.move_cells(wb, sheet, (0, 0, 0, 0), sheet, 0, 20)
    assert defined_names.lookup(wb, "Here").ref == "Sheet1!A1+Sheet1!$U$1"


def test_text_shown_and_typed_in_a_cell() -> None:
    assert has_offsets("Sheet1!A$1") and not has_offsets("SUM(Sheet1!$A$1:$B$2,Sheet1!$C:$C)")
    assert shown_at("Sheet1!$L1048576", 5, 2) == "Sheet1!$L5"
    assert typed_at("Sheet1!$L5", 5, 2) == "Sheet1!$L1048576"
    assert typed_at("Sheet1!$L$5", 5, 2) == "Sheet1!$L$5"
    assert typed_at("not ( a formula", 5, 2) == "not ( a formula"


def test_name_manager_and_go_to_count_from_the_active_cell(wb: WorkbookModel) -> None:
    defined_names.set_name(wb, "Above", "Sheet1!$C1048576")
    above = defined_names.lookup(wb, "Above")
    dialog = NameManagerDialog([above], ["Sheet1"], "", active_cell=(5, 11))
    dialog.list.setCurrentRow(0)
    assert dialog.edit_ref.text() == "=Sheet1!$C5"
    assert dialog.add_or_update()
    assert dialog.result_names()[0].ref == "Sheet1!$C1048576"
    dialog.edit_ref.setText("=Sheet1!$C7")
    assert dialog.add_or_update()
    assert dialog.result_names()[0].ref == "Sheet1!$C2"
    dialog.deleteLater()
    assert defined_names.target_range(above, 5, 11) == ("Sheet1", 4, 2, 4, 2)


def test_index_in_its_own_column_is_no_circle(wb: WorkbookModel) -> None:
    sheet = wb.sheets[0]
    sheet.cells[(12, 1)] = CellData(formula="=INDEX(B:B,MATCH(30,A:A,0))")
    sheet.cells[(13, 1)] = CellData(formula="=B13+1")
    wb.recalculate()
    assert wb.circular_cells == []
    assert [sheet.cells[(r, 1)].value for r in (12, 13)] == [31, 32]
    sheet.set_cell_value(3, 1, 5)
    wb.recalculate_cells("Sheet1", [(3, 1)])
    assert [sheet.cells[(r, 1)].value for r in (12, 13)] == [5, 6]
    sheet.cells[(14, 1)] = CellData(formula="=INDEX(B:B,15)")
    wb.recalculate()
    assert ("Sheet1", 14, 1) in wb.circular_cells


def test_index_picking_its_own_cell_does_not_count_on(wb: WorkbookModel) -> None:
    sheet = wb.sheets[0]
    sheet.cells[(12, 1)] = CellData(formula="=INDEX(B:B,ROW())+1")
    for _ in range(3):
        wb.recalculate()
        assert sheet.cells[(12, 1)].value == 1


def test_a_print_area_always_moves_with_its_cells(wb: WorkbookModel) -> None:
    defined_names.set_name(wb, "_xlnm.Print_Area", "Sheet1!A5:B6", 0)
    structure.shift_rows(wb, wb.sheets[0], 2, 1)
    assert defined_names.read(wb)[0].ref == "Sheet1!A6:B7"


def test_match_passes_by_a_header_and_index_gives_a_value(wb: WorkbookModel) -> None:
    sheet = wb.sheets[0]
    sheet.cells[(0, 0)] = CellData(value="Header")
    sheet.cells[(0, 11)] = CellData(formula="=MATCH(45,A:A)")
    sheet.cells[(1, 11)] = CellData(formula="=ISNUMBER(INDEX(A:A,3))")
    sheet.cells[(2, 11)] = CellData(formula='=ISNA(MATCH("a",B:B))')
    wb.recalculate()
    assert [sheet.cells[(r, 11)].value for r in range(3)] == [5, True, True]


def test_loan_workbook_matches_excel() -> None:
    book = read_xlsx(LOAN)
    book.recalculate()
    sheet = book.get_sheet_by_name("Tilgungsverlauf")
    expected = {
        (18, 11): 527.24,  # L19
        (18, 13): 999.9985,  # N19
        (13, 11): 75680.95,  # L14
        (13, 12): 116318.77,  # M14
        (13, 13): 191999.72,  # N14
        (13, 6): 52962,  # G14, 31 December 2044
    }
    for cell, value in expected.items():
        assert sheet.cells[cell].value == pytest.approx(value, abs=0.005), cell
    assert sheet.cells[(12, 6)].value == ""  # G13
    values = [c.value for s in book.sheets for c in s.cells.values() if c.formula]
    assert not [v for v in values if str(v).startswith("#")]


def test_loan_workbook_keeps_its_names_and_parts(tmp_path: Path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(LOAN), out)
    with zipfile.ZipFile(LOAN) as before, zipfile.ZipFile(out) as after:
        assert set(before.namelist()) <= set(after.namelist())
    names = {d.name: d.ref for d in defined_names.read(read_xlsx(out))}
    assert names == {d.name: d.ref for d in defined_names.read(read_xlsx(LOAN))}
    assert "Tilgungsverlauf!$L1048576" in names["rechne.GesZins"]
