# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.data.*``, ``ledger.name.*``, comment and hyperlink commands (#690)."""

from __future__ import annotations

from atboffice.modules.spreadsheet.models import defined_names
from tests.spreadsheet.ledger_command_helpers import Book


def test_sort_by_a_column_with_a_header_and_undo() -> None:
    book = Book()
    book.ok(
        "ledger.cell.set_values",
        range="A1",
        values=[["name", "n"], ["b", 2], ["c", 3], ["a", 1]],
    )
    book.ok("ledger.data.sort", range="A1:B4", keys=[{"column": "B"}], has_header=True)
    assert [book.value(f"A{r}") for r in range(1, 5)] == ["name", "a", "b", "c"]
    book.ok(
        "ledger.data.sort",
        range="A2:B4",
        keys=[{"column": "A", "descending": True}],
    )
    assert [book.value(f"B{r}") for r in range(2, 5)] == [3, 2, 1]
    book.undo()
    book.undo()
    assert [book.value(f"A{r}") for r in range(2, 5)] == ["b", "c", "a"]
    assert book.error("ledger.data.sort", range="A1:B4", keys=[{"column": "Z"}])["code"] == (
        "invalid_params"
    )


def test_autofilter_on_and_off() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[["h"], [1], [2]])
    book.ok("ledger.data.autofilter", range="A1:A3")
    assert book.sheet().auto_filter is not None
    book.ok("ledger.data.autofilter", enabled=False)
    assert book.sheet().auto_filter is None
    book.undo()
    assert book.sheet().auto_filter is not None


def test_define_and_delete_a_name() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[2], [3]])
    book.ok("ledger.name.define", name="Inputs", range="A1:A2")
    assert defined_names.lookup(book.workbook, "Inputs") is not None
    book.ok("ledger.cell.set_formulas", range="B1", formulas=[["SUM(Inputs)"]])
    assert book.value("B1") == 5
    assert book.error("ledger.name.define", name="1bad", range="A1")["code"] == "invalid_params"
    book.ok("ledger.name.delete", name="Inputs")
    assert defined_names.lookup(book.workbook, "Inputs") is None
    book.undo()
    assert defined_names.lookup(book.workbook, "Inputs") is not None


def test_comments_set_replace_and_delete() -> None:
    book = Book()
    book.ok("ledger.comment.set", cell="B2", text="check this", author="Ana")
    comment = book.sheet().get_comment(1, 1)
    assert comment is not None
    book.ok("ledger.comment.delete", range="A1:C3")
    assert book.sheet().get_comment(1, 1) is None
    book.undo()
    assert book.sheet().get_comment(1, 1) is not None


def test_hyperlinks_set_and_delete() -> None:
    book = Book()
    book.ok("ledger.hyperlink.set", range="A1", target="https://example.com", display="Site")
    links = book.sheet().links
    assert any(link["target"] == "https://example.com" for link in links)
    assert book.value("A1") == "Site"
    book.ok("ledger.hyperlink.delete", range="A1")
    assert not book.sheet().links
    book.undo()
    assert book.sheet().links
