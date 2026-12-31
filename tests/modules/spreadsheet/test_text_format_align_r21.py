# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1340: a number in the Text format (``@``) stands at the left, as in Excel."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellData

FILE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__105341a2b106__textLengthDataValidity.xlsx"
)


def test_the_file_has_only_its_text_number_at_the_left() -> None:
    sheet = read_xlsx(FILE).sheets[0]
    cell = sheet.get_cell(1, 0)
    assert (cell.value, cell.format_code) == (1234, "@")
    aligned = [sheet.get_cell(r, 0).get_effective_align_h() for r in range(4)]
    assert aligned == ["right", "left", "right", "right"]


@pytest.mark.parametrize("value", [0, 1234, -1.5])
@pytest.mark.parametrize("align", ["general", "", None])
def test_numbers_as_text_are_left(value, align) -> None:
    assert CellData(value=value, format_code="@", align_h=align).get_effective_align_h() == "left"
    assert CellData(value=value, format_code="0", align_h=align).get_effective_align_h() == "right"


@pytest.mark.parametrize("align", ["right", "center", "left", "justify"])
def test_an_alignment_of_the_cell_wins(align) -> None:
    assert CellData(value=1, format_code="@", align_h=align).get_effective_align_h() == align


def test_other_values_in_the_text_format_are_as_before() -> None:
    def align(value, **more) -> str:
        return CellData(value=value, format_code="@", **more).get_effective_align_h()

    assert align(True) == "center"
    assert align("#DIV/0!") == "center"
    assert align(datetime.date(2026, 1, 1)) == "right"
    assert align("abc") == "left"
    assert align("abc", text_direction="rtl") == align(1, text_direction="rtl") == "right"
