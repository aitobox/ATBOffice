# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.format.*`` commands, headless (#690, Epic #687 L3)."""

from __future__ import annotations

from tests.spreadsheet.ledger_command_helpers import Book


def test_font_changes_only_the_named_attributes_and_undoes_in_one_step() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[["a", "b"]])
    steps = book.steps
    book.ok("ledger.format.font", range="A1:B1", bold=True, size=14, color="#ff0000")
    assert book.steps == steps + 1
    for ref in ("A1", "B1"):
        cell = book.cell(ref)
        assert cell.bold
        assert cell.font_size == 14
        assert cell.fg_color.lower() == "#ff0000"
        assert not cell.italic
    book.undo()
    assert not book.cell("A1").bold
    book.redo()
    assert book.cell("B1").bold


def test_fill_alignment_and_number_format() -> None:
    book = Book()
    book.ok("ledger.cell.set_values", range="A1", values=[[0.5]])
    book.ok("ledger.format.fill", range="A1", color="#00FF00")
    book.ok("ledger.format.alignment", range="A1", horizontal="center", wrap=True)
    book.ok("ledger.format.number_format", range="A1", format_code="0.00%")
    cell = book.cell("A1")
    assert cell.bg_color.lower() == "#00ff00"
    assert cell.align_h == "center"
    assert cell.wrap_text
    assert cell.format_code == "0.00%"
    assert book.value("A1") == 0.5


def test_bad_colours_and_alignments_are_refused() -> None:
    book = Book()
    assert book.error("ledger.format.fill", range="A1", color="green")["code"] == ("invalid_params")
    assert book.error("ledger.format.alignment", range="A1", horizontal="middle")["code"] == (
        "invalid_params"
    )
    assert book.steps == 0


def test_outline_border_only_touches_the_edge() -> None:
    book = Book()
    book.ok("ledger.format.border", range="B2:D4", edges="outline", style="thin")
    assert book.cell("B2").border_top is not None
    assert book.cell("B2").border_left is not None
    assert book.cell("D4").border_bottom is not None
    assert book.cell("D4").border_right is not None
    middle = book.sheet().get_cell(2, 2)
    assert middle is None or (middle.border_top is None and middle.border_left is None)
    book.ok("ledger.format.border", range="B2:D4", edges="none")
    assert book.cell("B2").border_top is None


def test_formatting_a_protected_sheet_is_refused() -> None:
    book = Book()
    book.ok("ledger.protect.sheet", sheet="Sheet1")
    error = book.error("ledger.format.font", range="A1", bold=True)
    assert error["code"] == "protected"
    cell = book.cell("A1")
    assert cell is None or not cell.bold


def test_format_cells_applies_a_delta_borders_and_merge_as_one_step() -> None:
    book = Book()
    steps = book.steps
    book.ok(
        "ledger.format.cells",
        range="B2:C3,E5",
        delta={"bold": True, "format_code": "0.00", "align_h": "center", "locked": False},
        borders={"top": {"style": "thick", "color": "#000000"}, "inside_h": {"style": "thin"}},
        merge=True,
    )
    assert book.steps == steps + 1
    for ref in ("B2", "C3", "E5"):
        cell = book.cell(ref)
        assert cell.bold and cell.format_code == "0.00" and cell.align_h == "center"
        assert not cell.locked
    assert book.cell("B2").border_top.style == "thick"
    assert book.cell("B3").border_top.style == "thin"  # line between the range's rows
    assert book.cell("B2").border_bottom.style == "thin"
    assert book.cell("E5").border_top.style == "thick"
    assert (1, 1, 2, 2) in [tuple(m) for m in book.sheet().merges]
    book.undo()
    assert not book.sheet().merges
    cell = book.cell("B2")
    assert cell is None or not cell.bold


def test_format_cells_refuses_unknown_attributes_and_border_positions() -> None:
    book = Book()
    assert book.error("ledger.format.cells", range="A1", delta={"colour": "red"})["code"] == (
        "invalid_params"
    )
    assert book.error("ledger.format.cells", range="A1", delta={"bold": "yes"})["code"] == (
        "invalid_params"
    )
    assert book.error("ledger.format.cells", range="A1", borders={"middle": None})["code"] == (
        "invalid_params"
    )
    assert book.steps == 0
