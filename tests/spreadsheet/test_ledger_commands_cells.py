# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.cell.*`` commands, headless (#690, Epic #687 L3)."""

from __future__ import annotations

from tests.spreadsheet.ledger_command_helpers import Book


def test_set_values_enters_values_as_typed() -> None:
    book = Book()
    data = book.ok(
        "ledger.cell.set_values",
        range="A1",
        values=[[1, "12%", "'007"], ["2.5", True, None], ["text  ", "=A1+A2", ""]],
    )
    assert data == {"sheet": "Sheet1", "range": "A1:C3", "cells": 9}
    assert book.value("A1") == 1
    assert book.value("B1") == 0.12
    assert book.cell("B1").format_code == "0%"
    assert book.value("C1") == "007"
    assert book.cell("C1").quote_prefix
    assert book.value("A2") == 2.5
    assert book.value("B2") is True
    assert book.value("A3") == "text  "
    assert book.cell("B3").formula == "A1+A2"
    assert book.value("B3") == 3.5


def test_one_value_fills_a_larger_range_and_shapes_must_match() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="B2:C3", values=[[7]])
    assert [book.value(ref) for ref in ("B2", "C2", "B3", "C3")] == [7, 7, 7, 7]
    error = book.error("ledger.cell.set_values", range="A1:B2", values=[[1, 2, 3]])
    assert error["code"] == "invalid_params"
    assert book.error("ledger.cell.set_values", range="nowhere", values=[[1]])["code"] == (
        "invalid_params"
    )
    assert book.error("ledger.cell.set_values", range="A1", values=[])["code"] == "invalid_params"


def test_formulas_recalculate_across_sheets_and_undo_in_one_step() -> None:
    book = Book("Data", "Report")
    book.ok("ledger.cell.set_values", sheet="Data", range="A1", values=[[1], [2], [3]])
    book.ok("ledger.cell.set_formulas", sheet="Data", range="A4", formulas=[["SUM(A1:A3)"]])
    book.ok("ledger.cell.set_formulas", sheet="Report", range="B2", formulas=[["=Data!A4*10"]])
    assert book.value("A4", "Data") == 6
    assert book.value("B2", "Report") == 60

    steps = book.steps
    book.ok("ledger.cell.set_values", sheet="Data", range="A2", values=[[20]])
    assert book.steps == steps + 1
    assert book.value("A4", "Data") == 24
    assert book.value("B2", "Report") == 240

    book.undo()
    assert book.value("A2", "Data") == 2
    assert book.value("A4", "Data") == 6
    assert book.value("B2", "Report") == 60
    book.redo()
    assert book.value("B2", "Report") == 240


def test_a_formula_that_does_not_parse_changes_nothing() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[5]])
    revision = book.session.revision
    steps = book.steps
    error = book.error("ledger.cell.set_formulas", range="A1", formulas=[["SUM(("]])
    assert error["code"] == "invalid_params"
    assert book.value("A1") == 5
    assert book.steps == steps
    assert book.session.revision == revision


def test_an_unknown_sheet_is_an_invalid_parameter() -> None:
    book = Book("Data")
    error = book.error("ledger.cell.set_values", sheet="Nope", range="A1", values=[[1]])
    assert error["code"] == "invalid_params"
    assert error["detail"]["sheets"] == ["Data"]


def test_clear_contents_formats_comments_and_all() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[1, 2], [3, 4]])
    book.ok("ledger.format.font", range="A1:B2", bold=True)
    book.ok("ledger.comment.set", cell="A1", text="note")

    book.ok("ledger.cell.clear", range="A1", what="contents")
    assert book.value("A1") is None
    assert book.cell("A1").bold
    book.ok("ledger.cell.clear", range="B1", what="formats")
    assert book.value("B1") == 2
    assert not book.cell("B1").bold
    book.ok("ledger.cell.clear", range="A1:B2", what="comments")
    assert book.sheet().get_comment(0, 0) is None
    book.ok("ledger.cell.clear", range="A2:B2", what="all")
    assert book.cell("A2") is None and book.cell("B2") is None
    book.undo()
    assert book.value("A2") == 3 and book.cell("B2").bold


def test_fill_series_continues_numbers_and_copies_text() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[1, "x"], [3, None]])
    book.ok("ledger.cell.fill_series", range="A1:B5")
    assert [book.value(f"A{r}") for r in range(1, 6)] == [1, 3, 5, 7, 9]
    assert [book.value(f"B{r}") for r in range(1, 6)] == ["x"] * 5
    book.ok("ledger.cell.set_values", range="D1", values=[[10]])
    book.ok("ledger.cell.fill_series", range="D1:G1", direction="right", step=0.5)
    assert [book.value(ref) for ref in ("D1", "E1", "F1", "G1")] == [10, 10.5, 11, 11.5]


def test_merge_keeps_the_top_left_value_and_unmerge_removes_it() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[["keep", "drop"]])
    data = book.ok("ledger.cell.merge", range="A1:B2")
    assert data["dropped_values"] == ["B1"]
    assert book.sheet().merges == [(0, 0, 1, 1)]
    assert book.cell("A1").align_h == "center"
    assert book.value("B1") is None
    assert book.error("ledger.cell.merge", range="C3")["code"] == "invalid_params"

    assert book.ok("ledger.cell.unmerge", range="B2")["unmerged"] == ["A1:B2"]
    assert book.sheet().merges == []
    book.undo()
    book.undo()
    assert book.sheet().merges == []
    assert book.value("B1") == "drop"


def test_protection_refuses_locked_cells_and_allows_unlocked_ones() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[1, 2]])
    book.sheet().get_cell(0, 1).locked = False
    book.ok("ledger.protect.sheet")

    error = book.error("ledger.cell.set_values", range="A1", values=[[9]])
    assert error["code"] == "protected"
    assert error["detail"]["reason"] == "locked"
    assert book.value("A1") == 1
    # A cell that does not exist yet is locked, as in Excel.
    assert book.error("ledger.cell.set_values", range="Z9", values=[[9]])["code"] == "protected"
    book.ok("ledger.cell.set_values", range="B1", values=[[20]])
    assert book.value("B1") == 20
