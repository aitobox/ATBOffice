# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""An edit recalculates what depends on it, and nothing it needs is left stale (#1024)."""

from __future__ import annotations

import copy
import random
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.calc import evaluator
from atboffice.modules.spreadsheet.calc.errors import SPILL
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names
from atboffice.modules.spreadsheet.models.sheet_model import CellData, Table, TableColumn
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _put(sheet, entries: dict[tuple[int, int], object]) -> None:
    for (r, c), entry in entries.items():
        if isinstance(entry, str) and entry.startswith("="):
            sheet.set_cell(r, c, CellData(formula=entry[1:]))
        else:
            sheet.set_cell(r, c, CellData(value=entry))


def _reopen(workbook: WorkbookModel, tmp_path: Path) -> WorkbookModel:
    path = tmp_path / "book.xlsx"
    write_xlsx(workbook, path)
    return read_xlsx(path)


def _values(workbook: WorkbookModel) -> dict[tuple[str, int, int], object]:
    return {
        (sh.name, r, c): cell.value
        for sh in workbook.sheets
        for (r, c), cell in sh.cells.items()
        if cell.value is not None
    }


@pytest.fixture
def evaluated(monkeypatch) -> list[str]:
    """The formulas evaluated from here on."""
    seen: list[str] = []
    real = evaluator.evaluate

    def spy(formula, *args, **kwargs):
        seen.append(formula)
        return real(formula, *args, **kwargs)

    monkeypatch.setattr(evaluator, "evaluate", spy)
    return seen


def _chain_book() -> WorkbookModel:
    wb = WorkbookModel()
    _put(wb.sheets[0], {(0, 0): 2, (0, 1): "=A1*10", (0, 2): "=B1+1", (5, 0): 7, (5, 1): "=A6*2"})
    wb.recalculate()
    return wb


def test_first_edit_after_open_evaluates_only_dependents(tmp_path, evaluated) -> None:
    wb = _reopen(_chain_book(), tmp_path)
    sheet = wb.sheets[0]
    evaluated.clear()
    sheet.set_cell_value(0, 25, 10)
    wb.recalculate_cells(sheet.name, [(0, 25)])
    assert evaluated == []
    sheet.set_cell_value(0, 0, 3)
    wb.recalculate_cells(sheet.name, [(0, 0)])
    assert evaluated == ["A1*10", "B1+1"]
    assert (sheet.get_cell(0, 2).value, sheet.get_cell(5, 1).value) == (31, 14)


def test_results_the_file_did_not_store_are_calculated(tmp_path) -> None:
    wb = WorkbookModel()
    _put(wb.sheets[0], {(0, 0): 2, (0, 1): "=A1*10", (0, 2): "=B1+1"})  # never calculated
    wb = _reopen(wb, tmp_path)
    sheet = wb.sheets[0]
    assert sheet.get_cell(0, 1).value is None
    wb.recalculate_cells(sheet.name, [(9, 9)])
    assert [sheet.get_cell(0, c).value for c in (1, 2)] == [20, 21]


def test_a_file_asking_for_full_calculation_gets_it(tmp_path) -> None:
    wb = _chain_book()
    wb.sheets[0].get_cell(0, 1).value = 999  # a stale result, stored by some other program
    wb.extra["calc_pr"] = {"calcId": "191029", "fullCalcOnLoad": "1"}
    wb = _reopen(wb, tmp_path)
    wb.recalculate_cells(wb.sheets[0].name, [(9, 9)])
    assert wb.sheets[0].get_cell(0, 1).value == 20


def test_preparing_in_slices_leaves_the_same_graph_and_no_changes(tmp_path) -> None:
    book = _chain_book()
    _put(book.sheets[0], {(r, 3): f"=A{r + 1}+{r}" for r in range(100)})
    wb = _reopen(book, tmp_path)
    before = _values(wb)
    slices = 1
    while not wb.prepare_recalculation(0.0):
        slices += 1
    assert slices > 3
    assert _values(wb) == before
    assert wb.dirty is False
    wb.sheets[0].set_cell_value(0, 0, 5)
    wb.recalculate_cells(wb.sheets[0].name, [(0, 0)])
    assert wb.sheets[0].get_cell(0, 2).value == 51


def test_an_edit_made_while_preparing_is_not_lost(tmp_path) -> None:
    book = _chain_book()
    _put(book.sheets[0], {(r, 3): f"=A{r + 1}+{r}" for r in range(100)})
    wb = _reopen(book, tmp_path)
    assert wb.prepare_recalculation(0.0) is False
    sheet = wb.sheets[0]
    sheet.set_cell(0, 1, CellData(formula="A1*100"))
    wb.recalculate_cells(sheet.name, [(0, 1)])
    assert sheet.get_cell(0, 2).value == 201
    copy.deepcopy(wb).recalculate()  # autosave copies a workbook at any moment


def test_manual_calculation_does_not_trust_stored_values_afterwards(tmp_path) -> None:
    wb = _reopen(_chain_book(), tmp_path)
    sheet = wb.sheets[0]
    wb.manual_calc = True
    sheet.set_cell_value(0, 0, 3)
    wb.recalculate_cells(sheet.name, [(0, 0)])
    assert sheet.get_cell(0, 1).value == 20
    wb.manual_calc = False
    wb.recalculate_cells(sheet.name, [(9, 9)])
    assert sheet.get_cell(0, 1).value == 30


def _symbol_book() -> WorkbookModel:
    wb = WorkbookModel()
    data = wb.sheets[0]
    data.name = "Data"
    _put(data, {(0, 0): "Item", (0, 1): "Amt", (0, 2): "Twice"})
    for r in range(1, 5):
        _put(data, {(r, 0): f"i{r}", (r, 1): r, (r, 2): "=T1[[#This Row],[Amt]]*2"})
    columns = [TableColumn(1, "Item"), TableColumn(2, "Amt"), TableColumn(3, "Twice")]
    data.tables.append(Table(1, "T1", 0, 0, 4, 2, ref="A1:C5", display_name="T1", columns=columns))
    wb.add_sheet("Calc")
    defined_names.set_name(wb, "Amounts", "Data!$B$2:$B$5")
    defined_names.set_name(wb, "Moving", "OFFSET(Data!$B$2,0,0,4,1)")
    defined_names.set_name(wb, "Indirect2", "SUM(Amounts)")
    _put(
        wb.sheets[1],
        {
            (0, 0): "=SUM(Amounts)",
            (1, 0): "=SUM(T1[Amt])",
            (2, 0): "=SUM(T1[Twice])",
            (3, 0): "=data!B2+1",
            (4, 0): "=SUM(Data!B2:INDEX(Data!A:B,5,2))",
            (5, 0): "=SUM(Moving)",
            (6, 0): "=Indirect2*1",
            (7, 0): '=SUMIF(Data!A2:A5,"i4",Data!B2)',
            (8, 0): "=LET(x,Data!B5,x+1)",
            (9, 0): "=A1+A2",
        },
    )
    return wb


@pytest.mark.parametrize("row", range(1, 5))
def test_names_tables_and_other_indirect_reads_follow_every_edit(tmp_path, row) -> None:
    book = _symbol_book()
    book.recalculate()
    wb = _reopen(book, tmp_path)
    data = wb.sheets[0]
    for value in (50, 70):  # the second edit reuses the graph of the first
        data.set_cell_value(row, 1, value)
        wb.recalculate_cells("Data", [(row, 1)])
        full = copy.deepcopy(wb)
        full.recalculate(force=True)
        assert _values(wb) == _values(full)
    assert wb.sheets[1].get_cell(0, 0).value == 70 + sum({1, 2, 3, 4} - {row})


def test_redefining_a_name_or_resizing_a_table_reaches_its_formulas(tmp_path) -> None:
    book = _symbol_book()
    book.recalculate()
    wb = _reopen(book, tmp_path)
    data, calc = wb.sheets
    defined_names.set_name(wb, "Amounts", "Data!$B$2:$B$3")  # before anything is calculated
    wb.recalculate_cells("Data", [(20, 20)])
    assert calc.get_cell(0, 0).value == 3
    table = data.tables[0]
    table.r2, table.ref = 3, "A1:C4"
    wb.recalculate_cells("Data", [(20, 20)])
    assert calc.get_cell(1, 0).value == 6
    assert calc.get_cell(9, 0).value == 9


def test_a_table_total_inside_its_own_sheet_is_not_circular() -> None:
    wb = _symbol_book()
    _put(wb.sheets[0], {(2, 2): "=ROWS(T1[Twice])"})  # names its own column, reads no value
    wb.recalculate()
    assert wb.sheets[0].get_cell(2, 2).value == 4
    assert wb.circular_cells == []


def test_typing_over_a_spill_blocks_it_and_clearing_lets_it_spill_again() -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    _put(
        sheet, {(0, 0): 1, (1, 0): 2, (2, 0): 3, (0, 2): "=SORT(A1:A3,1,-1)", (0, 4): "=SUM(C1:C3)"}
    )
    wb.recalculate()
    assert sheet.get_cell(0, 4).value == 6
    sheet.set_cell(1, 2, CellData(value="x"))
    wb.recalculate_cells(sheet.name, [(1, 2)])
    assert sheet.get_cell(0, 2).value == SPILL
    sheet.cells.pop((1, 2))
    wb.recalculate_cells(sheet.name, [(1, 2)])
    assert [sheet.get_cell(r, 2).value for r in range(3)] == [3, 2, 1]
    assert sheet.get_cell(0, 4).value == 6


def test_random_edits_match_a_full_recalculation(tmp_path) -> None:
    rng = random.Random(1024)
    book = WorkbookModel()
    sheet = book.sheets[0]
    for r in range(60):
        _put(sheet, {(r, 0): rng.randint(0, 9), (r, 1): f"k{r % 5}"})
        a, b = sorted(rng.sample(range(1, 61), 2))
        _put(
            sheet,
            {
                (r, 2): f"=SUM(A{a}:A{b})",
                (r, 3): f"=SUMIF(B$1:B$60,B{r + 1},A$1:A$60)+C{r + 1}",
                (r, 4): f"=IF(D{r + 1}>50,C{b},A{a})",
            },
        )
    book.recalculate()
    wb = _reopen(book, tmp_path)
    sheet = wb.sheets[0]
    for size in [1, 1, 3, 100, 1, 90]:
        cells = [(rng.randrange(60), rng.choice([0, 0, 1, 2])) for _ in range(size)]
        for r, c in cells:
            if c == 1:
                sheet.set_cell_value(r, c, f"k{rng.randrange(5)}")
            elif c == 0:
                sheet.set_cell_value(r, c, rng.randint(0, 9))
            else:
                sheet.set_cell(r, c, CellData(formula=f"A{r + 1}*{rng.randint(2, 5)}"))
        wb.recalculate_cells(sheet.name, cells)
        full = copy.deepcopy(wb)
        full.recalculate()
        assert _values(wb) == _values(full)


def test_undo_redo_paste_fill_and_delete_stay_incremental(qtbot, tmp_path, evaluated) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from atboffice.modules.spreadsheet.view import SpreadsheetView

    book = _chain_book()
    view = SpreadsheetView()
    qtbot.addWidget(view)
    view.workbook = _reopen(book, tmp_path)
    grid, sheet = view.grid, view.model
    qtbot.waitUntil(lambda: view.workbook._graph is not None)  # prepared while idle
    evaluated.clear()

    def enter(r: int, c: int, text: str) -> None:
        grid.selection.select_cell(r, c)
        view.editor_controller.begin_edit(r, c)
        view.editor_controller.in_cell_editor.setText(text)
        assert view.editor_controller.commit()

    enter(0, 25, "10")
    enter(1, 25, "25")
    enter(2, 25, "=Z1+Z2")
    assert sheet.get_cell(2, 25).value == 35
    enter(0, 25, "11")
    assert grid.undo()
    assert sheet.get_cell(2, 25).value == 35
    assert grid.redo()
    assert sheet.get_cell(2, 25).value == 36
    grid.selection.select_cell(1, 25)
    qtbot.keyClick(grid, Qt.Key.Key_Delete)
    assert sheet.get_cell(2, 25).value == 11
    QApplication.clipboard().setText("5\n")
    grid._internal_clipboard = None
    grid.paste()
    assert sheet.get_cell(2, 25).value == 16
    grid.selection.select_block(0, 25, 1, 25)
    assert grid.fill_down()
    assert sheet.get_cell(2, 25).value == 22
    for expected in (16, 11, 36, 35):
        assert grid.undo()
        assert sheet.get_cell(2, 25).value == expected
    assert set(evaluated) == {"Z1+Z2"}  # the rest of the workbook was never touched


_COPIED = [
    "A1+$B$2*C$3-$D4",
    "SUM(A1:B9,$A$1:A5)",
    "SUM($C$9:C5)",
    "LOG10(A5)+A1B2+Q1!A5",
    '\'A1 x\'!B7&"B7"&"say ""C7"""',
    "SUM(A:A)+SUM(4:5)+A6",
    "INDEX($A$1:B9,2):C7",
    "IF(a5>0,Prices*T1[Amt],OFFSET(A5,1,0))",
    'SUMIF(A5:A9,"x",B5)',
    "SUM(Sheet2!A5:B$9)",
    "_xlfn.XLOOKUP(A5,B5:B9,C5:C9)",
    "LET(x,A5,x+B$6)",
]


@pytest.mark.parametrize("formula", _COPIED)
def test_copies_of_a_formula_share_its_precedents_correctly(formula) -> None:
    from atboffice.modules.spreadsheet.calc.dag import _TemplateCache, extract_precedents
    from atboffice.modules.spreadsheet.calc.parser import parse
    from atboffice.modules.spreadsheet.calc.references import translate

    cache = _TemplateCache()
    for dr, dc in [(0, 0), (1, 0), (0, 3), (7, 2), (-3, 0), (40, 30)]:
        text = translate(formula, dr, dc)
        if "#REF!" in text:
            continue
        expected = extract_precedents(parse(text), default_sheet="S")
        shared = cache.precedents(text, "S", 10 + dr, 10 + dc)
        assert shared.refs == expected.refs, text
        assert shared.soft_refs == expected.soft_refs
        assert (shared.volatile, shared.opaque) == (expected.volatile, expected.opaque)
        assert shared.symbols == expected.symbols


def test_positions_with_every_column_and_row_customised() -> None:
    from atboffice.modules.spreadsheet.models.sheet_model import SheetGeometry

    rng = random.Random(5)
    geo = SheetGeometry()
    geo.custom_col_widths = {c: rng.randint(0, 90) for c in rng.sample(range(400), 300)}
    geo.custom_row_heights = {r: rng.randint(0, 40) for r in rng.sample(range(400), 300)}
    geo.hidden_cols = set(rng.sample(range(400), 40))
    geo.hidden_rows = set(rng.sample(range(400), 40))
    for i in (0, 1, 7, 150, 299, 339, 340, 341, 399, 400, 5000):
        assert geo.col_pos(i) == sum(geo.col_size(c) for c in range(i))
        assert geo.row_pos(i) == sum(geo.row_size(r) for r in range(i))


# -- found in review: what the full recalculations used to make up for -----------------


def _same_as_full(wb: WorkbookModel) -> None:
    full = copy.deepcopy(wb)
    full.recalculate(force=True)
    assert _values(wb) == _values(full)


def test_formulas_inside_a_name_they_read_do_not_disturb_the_order() -> None:
    wb = WorkbookModel()
    first = wb.sheets[0]
    wb.add_sheet("ZData")
    data = wb.sheets[1]
    for r in range(1, 4):
        _put(data, {(r, 0): f"k{r}", (r, 1): r, (r, 2): f"k{r}"})
        _put(data, {(r, 3): f"=VLOOKUP(C{r + 1},Items,2,FALSE)*10"})
    defined_names.set_name(wb, "Items", "ZData!$A$2:$D$4")
    _put(first, {(0, 0): "=ZData!D3", (1, 0): "=SUM(ZData!D2:D4)", (2, 0): "=A2+1"})
    wb.recalculate()
    for value, full in ((50, True), (70, False)):
        data.set_cell_value(2, 1, value)
        if full:
            wb.recalculate()
        else:
            wb.recalculate_cells("ZData", [(2, 1)])
        total = value * 10 + 40
        assert [first.get_cell(r, 0).value for r in range(3)] == [value * 10, total, total + 1]


@pytest.mark.parametrize(
    "formula",
    ['=SUMIF(Cats,"x",B1:B2)', '=SUMIF((A1:A3),"x",B1:B2)', '=SUMIF(A1:A3,"x",B1:B2)'],
)
def test_sumif_reads_past_a_short_sum_range(tmp_path, formula) -> None:
    book = WorkbookModel()
    sheet = book.sheets[0]
    for r in range(3):
        _put(sheet, {(r, 0): "x", (r, 1): r + 1})
    defined_names.set_name(book, "Cats", "Sheet1!$A$1:$A$3")
    _put(sheet, {(0, 3): formula})
    book.recalculate()
    wb = _reopen(book, tmp_path)
    wb.sheets[0].set_cell_value(2, 1, 30)
    wb.recalculate_cells("Sheet1", [(2, 1)])
    assert wb.sheets[0].get_cell(0, 3).value == 33


def test_filled_sumif_whose_ranges_grow_differently(tmp_path) -> None:
    book = WorkbookModel()
    sheet = book.sheets[0]
    for r in range(6):
        _put(sheet, {(r, 0): "x", (r, 1): r + 1})
        _put(sheet, {(r, 3): f'=SUMIF(A$1:A{r + 1},"x",B$1:B$2)'})
    book.recalculate()
    wb = _reopen(book, tmp_path)
    for value in (100, 200):
        wb.sheets[0].set_cell_value(5, 1, value)
        wb.recalculate_cells("Sheet1", [(5, 1)])
        assert wb.sheets[0].get_cell(5, 3).value == 15 + value


@pytest.mark.parametrize("attr", [{"calcCompleted": "0"}, {"forceFullCalc": "1"}])
def test_files_with_unfinished_results_are_calculated(tmp_path, attr) -> None:
    wb = _chain_book()
    wb.sheets[0].get_cell(0, 1).value = 999
    wb.extra["calc_pr"] = {"calcId": "191029", **attr}
    wb = _reopen(wb, tmp_path)
    wb.recalculate_cells(wb.sheets[0].name, [(9, 9)])
    assert wb.sheets[0].get_cell(0, 1).value == 20


def test_circular_references_of_the_file_stay_known(tmp_path) -> None:
    book = _chain_book()
    _put(book.sheets[0], {(7, 0): "=B8", (7, 1): "=A8"})
    book.recalculate()
    wb = _reopen(book, tmp_path)
    while not wb.prepare_recalculation(0.0):
        pass
    circular = [("Sheet1", 7, 0), ("Sheet1", 7, 1)]
    assert wb.circular_cells == circular
    sheet = wb.sheets[0]
    sheet.set_cell_value(0, 0, 4)
    wb.recalculate_cells("Sheet1", [(0, 0)])
    assert wb.circular_cells == circular
    sheet.set_cell(7, 1, CellData(value=5))
    wb.recalculate_cells("Sheet1", [(7, 1)])
    assert wb.circular_cells == []
    assert sheet.get_cell(7, 0).value == 5


def test_an_edit_while_circular_references_are_sought_restarts_the_search(tmp_path) -> None:
    book = _chain_book()
    _put(book.sheets[0], {(r, 3): f"=A{r + 1}+{r}" for r in range(60)})
    wb = _reopen(book, tmp_path)
    wb.recalculate_cells("Sheet1", [(50, 0)])  # finishes the graph, leaves the search
    assert wb.prepare_recalculation(0.0) is False
    _put(wb.sheets[0], {(7, 0): "=B8", (7, 1): "=A8"})
    wb.recalculate_cells("Sheet1", [(7, 0), (7, 1)])
    while not wb.prepare_recalculation(0.0):
        pass
    assert wb.circular_cells == [("Sheet1", 7, 0), ("Sheet1", 7, 1)]


def test_editing_in_manual_mode_drops_the_graph(tmp_path) -> None:
    wb = _reopen(_chain_book(), tmp_path)
    wb.prepare_recalculation()
    wb.manual_calc = True
    _put(wb.sheets[0], {(8, 0): "=A1+1"})
    wb.recalculate_cells("Sheet1", [(8, 0)])
    wb.manual_calc = False
    wb.recalculate_cells("Sheet1", [(9, 9)])
    assert wb.sheets[0].get_cell(8, 0).value == 3


@pytest.fixture
def window(qapp, tmp_path):
    from atboffice.ui.shell.ledger_window import LedgerWindow

    book = WorkbookModel()
    _put(book.sheets[0], {(0, 0): 1, (1, 0): 2, (2, 0): 3, (0, 1): "=A1*2", (0, 2): "=B4*2"})
    _put(book.sheets[0], {(0, 5): "=SUBTOTAL(109,A1:A3)", (0, 6): "=SUM(A1:A9)"})
    book.add_sheet("S2")
    _put(book.sheets[1], {(0, 0): 1, (0, 1): "=A1*2"})
    book.recalculate()
    path = tmp_path / "window.xlsx"
    write_xlsx(book, path)
    win = LedgerWindow()
    assert win.do_open(path)
    win.spreadsheet_view.workbook.prepare_recalculation()
    yield win
    win.set_modified(False)
    win.close()
    win.deleteLater()


def _type(win, r: int, c: int, text: str) -> None:
    view = win.spreadsheet_view
    view.selection.select_cell(r, c)
    view.editor_controller.begin_edit(r, c)
    view.editor_controller.in_cell_editor.setText(text)
    assert view.editor_controller.commit()


def test_total_row_follows_later_edits(window) -> None:
    view = window.spreadsheet_view
    view.selection.select_block(0, 0, 2, 1)
    window.toggle_total_row()
    _type(window, 1, 0, "10")
    _same_as_full(view.workbook)
    window.toggle_total_row()
    _same_as_full(view.workbook)
    assert view.grid.undo()
    _same_as_full(view.workbook)


def test_a_ctrl_dragged_copy_follows_later_edits(window) -> None:
    from atboffice.modules.spreadsheet.models.selection_model import SelectionRange

    view = window.spreadsheet_view
    assert view.grid.move_range(SelectionRange(0, 1, 0, 1), SelectionRange(4, 1, 4, 1), copy=True)
    _same_as_full(view.workbook)
    _type(window, 4, 0, "50")
    assert view.model.get_cell(4, 1).value == 100
    assert view.grid.undo() and view.grid.undo()
    _same_as_full(view.workbook)


def test_hidden_rows_reach_subtotal_with_the_next_calculation(window) -> None:
    view = window.spreadsheet_view
    view.model.geometry.hidden_rows.add(1)
    _type(window, 20, 20, "x")
    assert view.model.get_cell(0, 5).value == 4
    view.model.geometry.hidden_rows.clear()
    assert view.grid.undo()
    assert view.model.get_cell(0, 5).value == 6


def test_undoing_an_entry_in_grouped_sheets_undoes_every_result(window, monkeypatch) -> None:
    view = window.spreadsheet_view
    other = view.workbook.sheets[1]
    monkeypatch.setattr(view.editor_controller, "group_provider", lambda: [other])
    _type(window, 0, 0, "5")
    assert other.get_cell(0, 1).value == 10
    for step, expected in ((view.grid.undo, 2), (view.grid.redo, 10)):
        assert step()
        assert other.get_cell(0, 1).value == expected
        _same_as_full(view.workbook)


def test_a_recorded_edit_nobody_calculated_is_made_up_for(window) -> None:
    view = window.spreadsheet_view
    with view.grid.undoable_edit("edit"):
        view.model.set_cell(30, 0, CellData(formula="A1*7"))
        view.model.set_cell_value(8, 0, 100)
    _type(window, 20, 20, "x")
    assert view.model.get_cell(30, 0).value == 7
    _same_as_full(view.workbook)
