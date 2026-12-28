# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The cells of a PivotTable cannot be edited, only refreshed (#1190)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.spreadsheet.calc.pivots import refresh_pivot_report
from atboffice.modules.spreadsheet.commands.protection import (
    PIVOT_TABLE_MESSAGE,
    pivot_table_rects,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.pivot_model import PivotConfig, build_pivot_table
from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from tests.spreadsheet.ledger_command_helpers import Book

ROWS = [["Region", "Sales"], ["East", 10], ["West", 20], ["East", 5]]
# The report is built at E3:F7 of the sheet that holds its data: two header rows, East,
# West and the grand total.
TABLE = (2, 4, 6, 5)


def _made() -> Book:
    book = Book("Data")
    book.ok("ledger.cell.set_values", range="A1", values=ROWS)
    config = PivotConfig(
        source_sheet="Data",
        source_range=(0, 0, 3, 1),
        row_field_col=0,
        data_field_col=1,
        target_sheet="Data",
        target_cell=(2, 4),
    )
    build_pivot_table(book.workbook, config)
    assert pivot_table_rects(book.sheet()) == [TABLE]
    return book


def _loaded() -> Book:
    """The same report, read back from a file: Ledger keeps its part and shows its cells."""
    loaded = read_xlsx(write_xlsx(_made().workbook))
    assert not loaded.sheets[0].pivot_reports
    book = Book()
    book.workbook.sheets[0].name = "Old"
    book.workbook.add_sheet("Data", index=0, sheet=loaded.sheets[0])
    assert pivot_table_rects(book.sheet("Data")) == [TABLE]
    return book


@pytest.fixture(params=[_made, _loaded], ids=["made in Ledger", "read from a file"])
def book(request: pytest.FixtureRequest) -> Book:
    return request.param()


@pytest.mark.parametrize(
    ("command", "params"),
    [
        ("ledger.cell.set_values", {"range": "F4", "values": [[1]]}),
        ("ledger.cell.set_values", {"range": "D1:E3", "values": [[1, 2]] * 3}),
        ("ledger.cell.set_formulas", {"range": "F6", "formulas": [["1+1"]]}),
        ("ledger.cell.clear", {"range": "F4", "what": "contents"}),
        ("ledger.cell.clear", {"range": "A1:Z9", "what": "all"}),
        ("ledger.cell.fill_series", {"range": "F1:F4"}),
        ("ledger.cell.merge", {"range": "E4:F4"}),
    ],
)
def test_edits_that_touch_the_table_are_refused(book: Book, command: str, params: dict) -> None:
    before = {k: (c.value, c.formula) for k, c in book.sheet("Data").cells.items()}
    steps = book.steps
    error = book.error(command, sheet="Data", **params)
    assert error["code"] == "protected"
    assert error["detail"] == {"sheet": "Data", "reason": "pivot_table"}
    assert {k: (c.value, c.formula) for k, c in book.sheet("Data").cells.items()} == before
    assert book.steps == steps


def test_cells_beside_the_table_and_other_sheets_stay_editable(book: Book) -> None:
    for ref in ("D4", "G4", "E2", "E8"):
        book.ok("ledger.cell.set_values", sheet="Data", range=ref, values=[["x"]])
        assert book.value(ref, "Data") == "x"
    book.workbook.add_sheet("Other")
    book.ok("ledger.cell.set_values", sheet="Other", range="F4", values=[["x"]])


def test_looks_and_attachments_of_the_cells_can_change(book: Book) -> None:
    book.ok("ledger.cell.clear", sheet="Data", range="E3:F7", what="formats")
    book.ok("ledger.cell.clear", sheet="Data", range="E3:F7", what="comments")
    assert book.value("F7", "Data") == 35


def test_refresh_still_writes_the_table() -> None:
    book = _made()
    book.ok("ledger.cell.set_values", range="B2", values=[[100]])
    assert refresh_pivot_report(book.workbook, book.sheet().pivot_reports[0])
    assert book.value("F7") == 125
    book.ok("ledger.cell.set_values", range="B2", values=[[10]])
    assert book.ok("ledger.data.refresh_all")["pivot_tables"] == 1
    assert book.value("F7") == 35


def test_the_refused_area_follows_the_table(book: Book) -> None:
    book.ok("ledger.col.insert", sheet="Data", column="C", count=2)
    assert pivot_table_rects(book.sheet("Data")) == [(2, 6, 6, 7)]
    book.ok("ledger.cell.set_values", sheet="Data", range="E4", values=[["free"]])
    book.error("ledger.cell.set_values", sheet="Data", range="H4", values=[["x"]])
    if book.sheet("Data").pivot_reports:
        book.ok("ledger.data.refresh_all")
        assert book.value("E4") == "free"
        assert book.value("H7") == 35
        book.undo()
    book.undo()
    book.undo()
    assert pivot_table_rects(book.sheet("Data")) == [TABLE]


def test_deleting_all_its_rows_removes_the_table(book: Book) -> None:
    book.ok("ledger.row.delete", sheet="Data", row=3, count=5)
    assert pivot_table_rects(book.sheet("Data")) == []
    book.ok("ledger.cell.set_values", sheet="Data", range="E3", values=[["free"]])


# ------------------------------------------------------------------ in the window


@pytest.fixture
def warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    return shown


@pytest.fixture
def grid(qtbot, book: Book) -> GridViewport:
    viewport = GridViewport(book.sheet("Data"))
    qtbot.addWidget(viewport)
    return viewport


def _values(sheet: SheetDataModel) -> dict:
    return {k: c.value for k, c in sheet.cells.items() if c.value is not None}


def test_grid_refuses_the_same_edits(grid: GridViewport, warnings: list[str]) -> None:
    before = _values(grid.model)

    def in_table() -> None:
        grid.selection.select_cell(3, 5)

    def paste_text() -> None:
        # Pasted beside the table, two columns wide: the second one is in it.
        grid.selection.select_cell(3, 3)
        mime = QMimeData()
        mime.setText("1\t2\n3\t4")
        QApplication.clipboard().setMimeData(mime)
        grid.paste()

    def move_onto() -> None:
        grid.move_range(SelectionRange(0, 0, 0, 0), SelectionRange(3, 5, 3, 5))

    def cut_out() -> None:
        in_table()
        grid.cut()
        grid.selection.select_cell(10, 10)
        grid.paste()

    actions = [
        lambda: (in_table(), grid.clear_contents()),
        lambda: (in_table(), grid.fill_down()),
        lambda: (in_table(), grid.fill_right()),
        paste_text,
        move_onto,
        cut_out,
    ]
    for action in actions:
        warnings.clear()
        action()
        assert warnings == [PIVOT_TABLE_MESSAGE]
        assert _values(grid.model) == before


def test_typing_warns_once_and_opens_no_editor(book: Book, qtbot, warnings: list[str]) -> None:
    book.workbook.set_active_sheet(book.sheet("Data"))
    view = SpreadsheetView(book.workbook)
    qtbot.addWidget(view)
    view.selection.select_cell(3, 5)
    for key in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3):
        QTest.keyClick(view.grid, key)
    assert warnings == [PIVOT_TABLE_MESSAGE]
    assert not view.editor_controller.is_active

    view.selection.select_cell(3, 6)
    QTest.keyClick(view.grid, Qt.Key.Key_1)
    assert view.editor_controller.is_active


def test_an_object_over_the_table_can_be_deleted(grid: GridViewport, warnings: list[str]) -> None:
    class Layer:
        selected_object = object()
        deleted = False

        def delete_selected(self) -> None:
            self.deleted = True

    grid.selection.select_cell(3, 5)
    grid.object_layer = Layer()
    grid.clear_contents()
    assert grid.object_layer.deleted and not warnings
    grid.object_layer = None


def test_typing_beside_the_table_is_free_when_the_selection_crosses_it(
    book: Book, qtbot, warnings: list[str]
) -> None:
    book.workbook.set_active_sheet(book.sheet("Data"))
    view = SpreadsheetView(book.workbook)
    qtbot.addWidget(view)
    view.selection.select_cell(3, 0)
    view.selection.extend_to(3, 8)
    QTest.keyClick(view.grid, Qt.Key.Key_1)
    assert view.editor_controller.is_active and not warnings
    # Ctrl+Enter would enter it in every selected cell, those of the table too.
    before = _values(view.model)
    assert not view.editor_controller.commit_fill()
    view.editor_controller.in_cell_editor.setText("=1")
    assert not view.editor_controller.commit_array()
    assert warnings == [PIVOT_TABLE_MESSAGE] * 2
    assert {k: v for k, v in _values(view.model).items() if k[1] in (4, 5)} == {
        k: v for k, v in before.items() if k[1] in (4, 5)
    }


def test_a_fill_may_read_the_table(grid: GridViewport, warnings: list[str]) -> None:
    grid.selection.select_cell(7, 5)  # below the grand total
    assert grid.fill_down()
    assert grid.model.get_cell_value(7, 5) == 35
    grid.selection.select_cell(6, 6)  # right of it
    assert grid.fill_right()
    assert grid.model.get_cell_value(6, 6) == 35
    assert not warnings


def test_a_fill_that_shrinks_into_the_table_is_refused(
    grid: GridViewport, warnings: list[str]
) -> None:
    src, dest = SelectionRange(5, 5, 8, 5), SelectionRange(5, 5, 5, 5)
    assert grid.guard_pivot_fill(src, dest)
    assert not grid.guard_pivot_fill(SelectionRange(6, 5, 8, 5), SelectionRange(6, 5, 6, 5))
    assert warnings == [PIVOT_TABLE_MESSAGE]


def test_converting_a_sheet_leaves_the_table_alone(book: Book) -> None:
    sheet = book.sheet("Data")
    sheet.set_cell_value(4, 4, "东区")
    sheet.set_cell_value(9, 0, "东区")
    book.ok("ledger.text.convert_chinese", sheet="Data", to="traditional")
    assert (book.value("A10", "Data"), book.value("E5", "Data")) == ("東區", "东区")
    book.error("ledger.text.convert_chinese", sheet="Data", to="traditional", range="E5")


def test_tracked_changes_can_be_rejected_after_a_refresh() -> None:
    book = _made()
    book.ok("ledger.changes.track", on=True)
    book.ok("ledger.cell.set_values", range="B2", values=[[100]])
    book.ok("ledger.data.refresh_all")
    assert book.value("F7") == 125
    book.ok("ledger.changes.reject")
    assert (book.value("B2"), book.value("F7")) == (10, 35)
