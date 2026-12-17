# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.row.*``, ``ledger.col.*`` and ``ledger.sheet.*`` commands (#690)."""

from __future__ import annotations

from tests.spreadsheet.ledger_command_helpers import Book


def test_insert_rows_shifts_cells_and_formulas_then_undoes() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[1], [2], [3]])
    book.ok("ledger.cell.set_formulas", range="A4", formulas=[["SUM(A1:A3)"]])
    steps = book.steps
    book.ok("ledger.row.insert", row=2, count=2)
    assert book.steps == steps + 1
    assert book.value("A1") == 1
    assert book.value("A4") == 2
    assert book.cell("A6").formula == "SUM(A1:A5)"
    assert book.value("A6") == 6
    book.undo()
    assert book.value("A2") == 2
    assert book.cell("A4").formula == "SUM(A1:A3)"


def test_delete_columns_turns_lost_references_into_ref_errors() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[1, 2, 3]])
    book.ok("ledger.cell.set_formulas", range="D1", formulas=[["B1*2"]])
    book.ok("ledger.col.delete", column="B")
    assert book.value("B1") == 3
    assert "#REF!" in book.cell("C1").formula
    book.undo()
    assert book.value("D1") == 4


def test_resize_and_hide_rows_and_columns() -> None:
    book = Book()
    book.ok("ledger.row.resize", row=3, height=30)
    book.ok("ledger.col.resize", column="C", width=20)
    book.ok("ledger.row.hide", row=5, count=2)
    book.ok("ledger.col.hide", column="B")
    geometry = book.sheet().geometry
    assert {4, 5} <= geometry.hidden_rows
    assert 1 in geometry.hidden_cols
    book.ok("ledger.row.hide", row=5, count=2, hidden=False)
    assert not ({4, 5} & geometry.hidden_rows)
    assert book.error("ledger.row.insert", row=0)["code"] == "invalid_params"
    assert book.error("ledger.col.insert", column="1A")["code"] == "invalid_params"


def test_sheet_add_rename_move_delete_and_undo() -> None:
    book = Book("Data")
    book.ok("ledger.cell.set_values", sheet="Data", range="A1", values=[[5]])
    book.ok("ledger.sheet.add", name="Report")
    book.ok("ledger.cell.set_formulas", sheet="Report", range="A1", formulas=[["Data!A1+1"]])
    book.ok("ledger.sheet.rename", sheet="Data", new_name="Inputs")
    assert [s.name for s in book.workbook.sheets] == ["Inputs", "Report"]
    assert book.cell("A1", "Report").formula == "Inputs!A1+1"
    assert book.value("A1", "Report") == 6

    book.ok("ledger.sheet.move", sheet="Report", index=0)
    assert [s.name for s in book.workbook.sheets] == ["Report", "Inputs"]
    assert book.error("ledger.sheet.rename", sheet="Report", new_name="Inputs")["code"] == (
        "invalid_params"
    )

    book.ok("ledger.sheet.delete", sheet="Inputs")
    assert [s.name for s in book.workbook.sheets] == ["Report"]
    assert "#REF!" in book.cell("A1", "Report").formula
    book.undo()
    assert [s.name for s in book.workbook.sheets] == ["Report", "Inputs"]
    assert book.value("A1", "Inputs") == 5


def test_the_last_sheet_cannot_be_deleted_and_tab_colour_undoes() -> None:
    book = Book()
    assert book.error("ledger.sheet.delete", sheet="Sheet1")["code"] == "invalid_params"
    book.ok("ledger.sheet.tab_color", sheet="Sheet1", color="#123456")
    assert book.sheet().extra.get("tab_color", "").lower() == "#123456"
    book.undo()
    assert not book.sheet().extra.get("tab_color")


def test_a_protected_workbook_structure_blocks_sheet_commands() -> None:
    book = Book()
    book.ok("ledger.protect.workbook", structure=True)
    assert book.error("ledger.sheet.add", name="More")["code"] == "protected"
    assert book.error("ledger.sheet.rename", sheet="Sheet1", new_name="X")["code"] == "protected"
    assert len(book.workbook.sheets) == 1
    book.ok("ledger.protect.unprotect_workbook")
    book.ok("ledger.sheet.add", name="More")
    assert len(book.workbook.sheets) == 2


def test_a_protected_sheet_blocks_row_insertion_unless_allowed() -> None:
    book = Book()
    book.ok("ledger.protect.sheet", sheet="Sheet1")
    assert book.error("ledger.row.insert", row=1)["code"] == "protected"
    book.ok("ledger.protect.unprotect_sheet", sheet="Sheet1")
    book.ok("ledger.protect.sheet", sheet="Sheet1", permissions={"insert_rows": True})
    book.ok("ledger.row.insert", row=1)
