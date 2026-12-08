# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#530: sort, table filters, Total Row, conditional formats, Remove Duplicates, subtotals."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.spreadsheet.dialogs.conditional_format_dialog import (
    ConditionalFormatDialog,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import outline
from atboffice.modules.spreadsheet.models.conditional_format import (
    CFRule,
    ConditionalFormat,
    evaluate_cf_for_cell,
)
from atboffice.modules.spreadsheet.models.filter_model import AutoFilter, ColumnFilter
from atboffice.modules.spreadsheet.models.sheet_model import CellComment, CellData, Table
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.tools.data_tools import apply_subtotals, remove_duplicates
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _rows(sheet: object, rows: list[list[object]]) -> None:
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            sheet.set_cell_value(r, c, v)  # type: ignore[attr-defined]


def test_sort_moves_formulas_comments_and_undoes(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    sheet = win.spreadsheet_view.model
    _rows(sheet, [["Name", "Qty"], ["b", 2], ["a", 1]])
    sheet.cells[(1, 2)] = CellData(formula="=B2*10")
    sheet.comments = {(2, 0): CellComment(text="first")}
    assert grid.sort_range(0, 0, 2, 2, [(0, False)], has_header=True)
    assert sheet.get_cell_value(1, 0) == "a"
    assert sheet.cells[(2, 2)].formula == "=B3*10"  # follows its row
    assert sheet.get_comment(1, 0).text == "first"
    assert win.is_modified
    grid.undo()
    assert sheet.get_cell_value(1, 0) == "b"
    assert sheet.cells[(1, 2)].formula == "=B2*10"


def test_sort_refuses_merged_rows(win: LedgerWindow) -> None:
    sheet = win.spreadsheet_view.model
    _rows(sheet, [["h"], ["b"], ["a"]])
    sheet.merges = [(1, 0, 1, 1)]
    with patch.object(QMessageBox, "warning") as warn:
        assert not win.spreadsheet_view.grid.sort_range(0, 0, 2, 1, [(0, False)])
    assert warn.called and sheet.get_cell_value(1, 0) == "b"


def test_table_header_arrows_filter_the_table(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    sheet = win.spreadsheet_view.model
    _rows(sheet, [["Fruit"], ["Apple"], ["Pear"]])
    sheet.tables = [Table(id=1, name="T", r1=0, c1=0, r2=2, c2=0, has_auto_filter=True)]
    af = grid.filter_at(0, 0)
    assert af is not None and af is sheet.tables[0].auto_filter
    grid._apply_column_filter(af, 0, ColumnFilter(values={"Apple"}))
    assert 2 in sheet.geometry.hidden_rows
    rect = grid.cell_rect(0, 0)
    hit = grid.hit_test(rect.right() - 6, rect.bottom() - 6) if hasattr(grid, "hit_test") else None
    if hit is not None:
        assert hit.col == 0


def test_filter_criteria_survive_xlsx(qapp: object) -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    _rows(sheet, [["k"], ["a"], ["b"], ["c"]])
    sheet.auto_filter = AutoFilter(0, 0, 3, 0, cols={0: ColumnFilter(values={"a", "c"})})
    sheet.geometry.hidden_rows = {2}
    back = read_xlsx(write_xlsx(wb)).sheets[0]
    assert back.auto_filter.cols[0].values == {"a", "c"}
    assert back.auto_filter.filtered_rows == {2}


def test_total_row_state_is_per_sheet(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    _rows(view.model, [["k", "n"], ["a", 1], ["b", 2]])
    view.selection.select_cell(0, 0)
    view.selection.extend_to(2, 1)
    win.toggle_total_row()
    assert win._total_row_active
    view.workbook.add_sheet("Other")
    view.set_active_sheet_index(1)
    assert not win._total_row_active
    view.set_active_sheet_index(0)
    assert win._total_row_active


def test_in_table_context_follows_the_active_cell(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    view.model.tables = [Table(id=1, name="T", r1=0, c1=0, r2=3, c2=1)]
    view.selection.select_cell(1, 1)
    assert win._toolbar_context["in_table"]
    view.selection.select_cell(10, 10)
    assert not win._toolbar_context["in_table"]


def test_cf_dialog_keeps_rules_it_cannot_edit(qapp: object) -> None:
    dup = CFRule(type="duplicateValues", priority=1, bg_color="#FFC7CE", stop_if_true=True)
    rules = [
        CFRule(type="cellIs", operator="equal", formula=[str(i)], priority=i + 2) for i in range(4)
    ]
    cf = ConditionalFormat(sqref="A1:A5", ranges=[(0, 0, 4, 0)], rules=[dup, *rules])
    dlg = ConditionalFormatDialog(existing_cf=cf, sqref="A1:A5", ranges=[(0, 0, 4, 0)])
    assert len(dlg.rows) == 5  # more than three rules
    out = dlg.get_conditional_format()
    assert out.rules[0].type == "duplicateValues" and out.rules[0].stop_if_true
    for _ in range(5):
        dlg._delete_last_row()
    assert dlg.get_conditional_format().rules == []
    dlg.deleteLater()


def test_cf_applies_to_blank_cells(qapp: object) -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    rule = CFRule(
        type="containsBlanks", priority=1, bg_color="#FFFF00", formula=["LEN(TRIM(A1))=0"]
    )
    sheet.conditional_formats = [
        ConditionalFormat(sqref="A1:A3", ranges=[(0, 0, 2, 0)], rules=[rule])
    ]
    res = evaluate_cf_for_cell(sheet, 1, 0)
    assert res is not None and res.bg_color == "#FFFF00"


def test_remove_duplicates(win: LedgerWindow) -> None:
    sheet = win.spreadsheet_view.model
    _rows(sheet, [["k", "v"], ["a", 1], ["A", 2], ["b", 3], ["a", 4]])
    assert remove_duplicates(WorkbookModel().sheets[0], (0, 0, 1, 0), [0]) == 0
    win.spreadsheet_view.selection.select_cell(0, 0)
    win.spreadsheet_view.selection.extend_to(4, 1)
    with patch.object(QMessageBox, "information"):
        assert win.remove_duplicates(cols=[0], has_header=True) == 2
    assert [sheet.get_cell_value(r, 0) for r in range(1, 5)] == ["a", "b", None, None]
    win.spreadsheet_view.grid.undo()
    assert sheet.get_cell_value(4, 0) == "a"


def test_subtotals_shift_refs_and_outline(qapp: object) -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    _rows(sheet, [["g", "n"], ["x", 1], ["x", 2], ["y", 3]])
    sheet.cells[(6, 0)] = CellData(formula="=B7+B4")
    sheet.set_cell_value(6, 1, 5)
    apply_subtotals(sheet, (0, 0, 3, 1), {"group_by_col": 0, "subtotal_cols": [1]})
    # Three summary rows were inserted above row 7; its reference to row 7 follows.
    assert sheet.cells[(9, 0)].formula == "=B10+B4"
    levels = outline.levels(sheet, "row")
    assert levels and max(levels.values()) == 2
