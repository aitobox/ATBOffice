# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.read.*`` and headless recalculation (#691, Epic #687 L4)."""

from __future__ import annotations

from tests.spreadsheet.ledger_command_helpers import Book


def test_sum_and_cross_sheet_formulas_read_back_recalculated() -> None:
    book = Book("Data", "Report")
    book.ok("ledger.cell.set_values", sheet="Data", range="A1", values=[[1], [2], [3]])
    book.ok("ledger.cell.set_formulas", sheet="Data", range="A4", formulas=[["=SUM(A1:A3)"]])
    book.ok("ledger.cell.set_formulas", sheet="Report", range="A1", formulas=[["=Data!A4*2"]])

    data = book.ok("ledger.read.range", sheet="Data", range="A1:A4")
    assert data["values"] == [[1], [2], [3], [6]]
    assert data["formulas"] == [[None], [None], [None], ["=SUM(A1:A3)"]]
    assert book.ok("ledger.read.range", sheet="Report", range="A1")["values"] == [[12]]

    book.ok("ledger.cell.set_values", sheet="Data", range="A3", values=[[30]])
    assert book.ok("ledger.read.range", sheet="Data", range="A4")["values"] == [[33]]
    assert book.ok("ledger.read.range", sheet="Report", range="A1")["values"] == [[66]]

    book.undo()
    assert book.ok("ledger.read.range", sheet="Report", range="A1")["values"] == [[12]]


def test_reads_do_not_change_the_revision_or_the_history() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[1]])
    revision, steps = book.session.revision, book.steps
    for name, params in (
        ("ledger.read.sheets", {}),
        ("ledger.read.used_range", {}),
        ("ledger.read.range", {"range": "A1:B2"}),
        ("ledger.read.find", {"query": "1"}),
    ):
        result = book.run(name, **params)
        assert result.ok, result.error
        assert result.revision == revision
    assert (book.session.revision, book.steps) == (revision, steps)
    described = book.bus.registry.get("ledger.read.range").describe()
    assert described["read_only"] is True


def test_text_formats_and_styles() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[0.25, "x"]])
    book.ok("ledger.format.number_format", range="A1", format_code="0%")
    book.ok("ledger.format.font", range="B1", bold=True, color="#FF0000")
    data = book.ok(
        "ledger.read.range", range="A1:C1", include=["text", "formats", "styles", "values"]
    )
    assert data["text"] == [["25%", "x", ""]]
    assert data["formats"] == [["0%", "General", "General"]]
    assert data["values"] == [[0.25, "x", None]]
    styles = data["styles"][0]
    assert styles[0] is None
    assert styles[1]["bold"] is True
    assert styles[1]["fg_color"].lower() == "#ff0000"
    assert styles[2] is None
    assert "formulas" not in data


def test_sheets_and_used_range() -> None:
    book = Book("One", "Two")
    book.ok("ledger.cell.set_values", sheet="Two", range="B3", values=[[1, 2], [3, 4]])
    sheets = book.ok("ledger.read.sheets")
    assert [s["name"] for s in sheets["sheets"]] == ["One", "Two"]
    assert sheets["sheets"][0]["active"] is True
    assert sheets["sheets"][0]["used_range"] is None
    assert sheets["sheets"][1]["used_range"] == "B3:C4"
    used = book.ok("ledger.read.used_range", sheet="Two")
    assert used == {"sheet": "Two", "range": "B3:C4", "rows": 2, "columns": 2}
    assert book.ok("ledger.read.used_range", sheet="One")["range"] is None


def test_whole_columns_are_cut_to_the_used_range_and_big_reads_refused() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="B2", values=[[1], [2]])
    data = book.ok("ledger.read.range", range="B:B", include=["values"])
    assert data["range"] == "B2:B3"
    assert data["values"] == [[1], [2]]
    empty = book.ok("ledger.read.range", range="D:D", include=["values"])
    assert empty["range"] is None
    assert empty["values"] == []
    assert book.error("ledger.read.range", range="A1:Z1000")["code"] == "invalid_params"
    assert book.error("ledger.read.range", range="A1", include=["colour"])["code"] == (
        "invalid_params"
    )


def test_find_by_value_and_by_formula() -> None:
    book = Book("A", "B")
    book.ok("ledger.cell.set_values", sheet="A", range="A1", values=[["Apple"], ["pineapple"]])
    book.ok("ledger.cell.set_formulas", sheet="B", range="C2", formulas=[["=LEN(A!A1)"]])
    found = book.ok("ledger.read.find", query="apple")
    assert [(m["sheet"], m["cell"]) for m in found["matches"]] == [("A", "A1"), ("A", "A2")]
    assert book.ok("ledger.read.find", query="apple", match_case=True)["count"] == 1
    assert book.ok("ledger.read.find", query="apple", whole_cell=True)["count"] == 1
    by_formula = book.ok("ledger.read.find", query="LEN(", look_in="formulas")
    assert by_formula["matches"] == [
        {"sheet": "B", "cell": "C2", "value": 5, "text": "5", "formula": "=LEN(A!A1)"}
    ]
    limited = book.ok("ledger.read.find", query="a", limit=1)
    assert limited["count"] == 1
    assert limited["truncated"] is True
    assert book.error("ledger.read.find", query="")["code"] == "invalid_params"


def test_batched_edits_without_recalculation_then_one_recalculation() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[1], [2]])
    book.ok("ledger.cell.set_formulas", range="A3", formulas=[["=A1+A2"]])
    book.ok("ledger.cell.set_values", range="A1", values=[[10]], recalculate=False)
    assert book.ok("ledger.read.range", range="A3")["values"] == [[3]]
    steps = book.steps
    book.ok("ledger.calc.recalculate")
    assert book.steps == steps
    assert book.ok("ledger.read.range", range="A3")["values"] == [[12]]
