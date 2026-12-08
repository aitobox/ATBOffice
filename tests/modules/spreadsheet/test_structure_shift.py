# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#524: structural edits move formulas, names and every position-addressed sheet part."""

from __future__ import annotations

import pytest

from atboffice.modules.spreadsheet.models import defined_names, structure
from atboffice.modules.spreadsheet.models.conditional_format import ConditionalFormat
from atboffice.modules.spreadsheet.models.filter_model import AutoFilter, ColumnFilter
from atboffice.modules.spreadsheet.models.sheet_model import CellComment, CellData
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)


@pytest.fixture
def wb(qapp: object) -> WorkbookModel:
    book = WorkbookModel()
    book.add_sheet("Other")
    s = book.sheets[0]
    for r in range(5):
        s.cells[(r, 0)] = CellData(value=r + 1)
    s.cells[(6, 0)] = CellData(formula="=SUM(A1:A5)")
    s.cells[(6, 1)] = CellData(formula="=A3*2")
    book.sheets[1].cells[(0, 0)] = CellData(formula="=Sheet1!A5+Sheet1!$A$1")
    return book


def test_insert_rows_moves_formulas_on_every_sheet(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    structure.shift_rows(wb, s, 2, 2)
    assert s.cells[(8, 0)].formula == "=SUM(A1:A7)"
    assert s.cells[(8, 1)].formula == "=A5*2"
    assert wb.sheets[1].cells[(0, 0)].formula == "=Sheet1!A7+Sheet1!$A$1"
    assert (2, 0) not in s.cells and s.cells[(4, 0)].value == 3


def test_delete_rows_makes_deleted_refs_ref_errors(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    structure.shift_rows(wb, s, 2, -1)
    assert s.cells[(5, 0)].formula == "=SUM(A1:A4)"
    assert "#REF!" in s.cells[(5, 1)].formula
    wb.recalculate()
    assert s.cells[(5, 0)].value == 1 + 2 + 4 + 5


def test_columns_move_sizes_hidden_and_outline(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    s.geometry.custom_col_widths = {0: 90, 3: 40}
    s.geometry.hidden_cols = {3}
    s.extra["outline_cols"] = {3: 1}
    structure.shift_cols(wb, s, 1, 2)
    assert s.geometry.custom_col_widths == {0: 90, 5: 40}
    assert s.geometry.hidden_cols == {5}
    assert s.extra["outline_cols"] == {5: 1}
    structure.shift_cols(wb, s, 5, -1)
    assert s.geometry.custom_col_widths == {0: 90}
    assert s.geometry.hidden_cols == set()


def test_parts_follow_and_partial_merge_shrinks(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    s.merges = [(1, 1, 3, 2), (2, 4, 3, 4)]
    s.comments = {(4, 0): CellComment(text="hi")}
    s.links = [{"r": 4, "c": 0, "target": "x"}, {"ref": "C5", "target": "y"}]
    s.conditional_formats = [ConditionalFormat(sqref="A3:A5", ranges=[(2, 0, 4, 0)])]
    s.data_validations = [DataValidation(sqref="B3", ranges=[(2, 1, 2, 1)])]
    s.auto_filter = AutoFilter(0, 0, 6, 1, cols={0: ColumnFilter(blank=True)})
    obj = FloatingObject(
        anchor_type=AnchorType.TWO_CELL,
        from_point=CellAnchorPoint(col=0, row=3),
        to_point=CellAnchorPoint(col=2, row=8),
    )
    s.drawings = [obj]

    structure.shift_rows(wb, s, 2, -1)  # delete row 3

    assert s.merges == [(1, 1, 2, 2)]  # (2,4)-(3,4) became one cell: unmerged
    assert set(s.comments) == {(3, 0)}
    assert s.links[0]["r"] == 3 and s.links[1]["ref"] == "C4"
    assert s.conditional_formats[0].ranges == [(2, 0, 3, 0)]
    assert s.conditional_formats[0].sqref == "A3:A4"
    assert s.data_validations == []  # its only cell was deleted
    assert (s.auto_filter.r1, s.auto_filter.r2) == (0, 5)
    assert (obj.from_point.row, obj.to_point.row) == (2, 7)


def test_shift_cells_only_moves_the_band(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    s.cells[(0, 1)] = CellData(value="b1")
    s.cells[(7, 0)] = CellData(formula="=A2+B1")
    structure.shift_cells(wb, s, (1, 0, 1, 0), "down")
    assert s.cells[(2, 0)].value == 2 and s.cells[(0, 1)].value == "b1"
    # A2 moved to A3; B1 is outside the band and stays.
    assert s.cells[(8, 0)].formula == "=A3+B1"
    assert s.cells[(7, 0)].formula == "=SUM(A1:A6)"
    structure.shift_cells(wb, s, (1, 0, 1, 0), "up")
    assert s.cells[(7, 0)].formula == "=A2+B1"


def test_shift_cells_refuses_to_split_a_merge(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    s.merges = [(3, 0, 3, 1)]
    with pytest.raises(structure.StructureError):
        structure.shift_cells(wb, s, (1, 0, 1, 0), "down")


def test_capture_restore_round_trip(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    defined_names.set_name(wb, "Data", "Sheet1!$A$1:$A$5")
    before = structure.capture(wb)
    structure.shift_rows(wb, s, 0, 3)
    structure.rename_sheet_refs(wb, "Sheet1", "Data Sheet")
    wb.rename_sheet(0, "Data Sheet")
    assert defined_names.read(wb)[0].ref == "'Data Sheet'!$A$4:$A$8"
    structure.restore(wb, before)
    assert s.name == "Sheet1"
    assert s.cells[(6, 0)].formula == "=SUM(A1:A5)"
    assert wb.sheets[1].cells[(0, 0)].formula == "=Sheet1!A5+Sheet1!$A$1"
    assert defined_names.read(wb)[0].ref == "Sheet1!$A$1:$A$5"


def test_defined_names_evaluate_with_sheet_scope(wb: WorkbookModel) -> None:
    s = wb.sheets[0]
    defined_names.set_name(wb, "Rate", "Sheet1!$A$2")
    defined_names.set_name(wb, "Rate", "Sheet1!$A$5", local_sheet_id=1)
    s.cells[(8, 0)] = CellData(formula="=SUM(Data)*Rate")
    defined_names.set_name(wb, "Data", "Sheet1!$A$1:$A$3")
    wb.sheets[1].cells[(1, 0)] = CellData(formula="=Rate")
    s.cells[(9, 0)] = CellData(formula="=Missing")
    wb.recalculate()
    assert s.cells[(8, 0)].value == 6 * 2
    assert wb.sheets[1].cells[(1, 0)].value == 5  # the sheet-scoped name wins
    assert str(s.cells[(9, 0)].value) == "#NAME?"


def test_defined_name_cycle_is_an_error(wb: WorkbookModel) -> None:
    defined_names.set_name(wb, "Loop", "Loop+1")
    s = wb.sheets[0]
    s.cells[(9, 0)] = CellData(formula="=Loop")
    wb.recalculate()
    assert str(s.cells[(9, 0)].value).startswith("#")


def test_defined_names_keep_hidden_and_builtin_entries(qapp: object) -> None:
    book = WorkbookModel()
    book.extra["defined_names"] = (
        '<definedNames><definedName name="_xlnm.Print_Area" localSheetId="0">'
        "Sheet1!$A$1:$B$2</definedName>"
        '<definedName name="Secret" hidden="1">1</definedName>'
        '<definedName name="Tax">0.2</definedName></definedNames>'
    )
    assert [d.name for d in defined_names.visible(book)] == ["Tax"]
    defined_names.set_name(book, "Tax", "0.25")
    xml = book.extra["defined_names"]
    assert 'localSheetId="0"' in xml and 'hidden="1"' in xml and ">0.25<" in xml
    assert defined_names.is_valid_name("Sales_2026")
    for bad in ("A1", "R1C1", "1abc", "has space"):
        assert not defined_names.is_valid_name(bad)
