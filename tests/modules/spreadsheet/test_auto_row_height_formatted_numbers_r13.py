# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Automatic heights of rows with wrapped, formatted numbers (#1153)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import _auto_fit_loaded_rows, read_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/poi__08f75ac60a35__StructuredRefs-lots-with-lookups.xlsx"
)
RAW = 0.0015427926878152005


def _height(value: object, code: str = "General", *, wrap: bool = True, **cell: object) -> int:
    """The height in pixels a 60 pixel wide cell gives a row of 20."""
    sheet = SheetDataModel()
    sheet.geometry.default_row_height = 20
    sheet.geometry.set_col_width(0, 60)
    sheet.set_cell_value(0, 0, value)
    stored = sheet.cells[(0, 0)]
    stored.format_code, stored.wrap_text = code, wrap
    for name, setting in cell.items():
        setattr(stored, name, setting)
    _auto_fit_loaded_rows(sheet, "Arial", 10.0, 15.0, set())
    return int(sheet.geometry.row_size(0))


def test_the_rows_of_the_workbook_are_one_line_high() -> None:
    geometry = read_xlsx(FIXTURE).get_sheet_by_name("List").geometry
    assert {geometry.row_size(r) for r in range(7, 47)} == {20}


@pytest.mark.parametrize(
    ("value", "code"),
    [
        (RAW, "0.0%"),
        (RAW, "General"),
        (586.1912568306011, "#,##0.0"),
        (123456789012.0, "#,##0.00"),  # wider than the cell, but one number
        (40179.4375, "yyyy-mm-dd hh:mm AM/PM"),
        (1234567.0, '_-* #,##0.00_-;-* #,##0.00_-;_-* "-"??_-'),
        (12, "0;0;"),
    ],
)
def test_a_number_stays_on_one_line(value: float, code: str) -> None:
    assert _height(value, code) == 20


def test_what_can_wrap_still_does() -> None:
    assert _height(5, '0"\n"0"\n"0') > 40
    assert _height(5, '0" kilometres a day on average"') > 40
    assert _height("several words that take some lines") > 40
    assert _height("0.0015427926878152005 and more") > 20
    assert _height(True, "General") == 20


def test_a_line_break_in_a_format_needs_wrapping() -> None:
    assert _height(5, '0"\n"0', wrap=False) == 20


def test_a_turned_number_is_as_high_as_it_is_shown() -> None:
    short = _height(RAW, "0%", wrap=False, text_rotation=90)
    long = _height(RAW, "0.000000000000", wrap=False, text_rotation=90)
    assert short < long
