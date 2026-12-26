# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Data bars whose ends Excel 2010 chooses: autoMin and autoMax (#1058)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.conditional_format import (
    CFVO,
    CFRule,
    ConditionalFormat,
    DataBarRule,
    evaluate_cf_for_cell,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__cbecab61bfad__cond_format_theme_color3.xlsx"
)
COLUMNS = (3, 5, 7, 9)  # D, F, H, J


def _fractions(sheet, col: int) -> list[float]:
    return [
        evaluate_cf_for_cell(sheet, r, col).data_bar["frac"]
        for r in (2, 3, 4)
    ]


@pytest.mark.parametrize("col", COLUMNS)
def test_bars_start_at_zero(col) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    assert _fractions(sheet, col) == pytest.approx([1 / 3, 2 / 3, 1.0])


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([1, 2, 4], [0.25, 0.5, 1.0]),
        ([-4, -2, -1], [0.0, 0.5, 0.75]),
        ([-1, 1, 3], [0.0, 0.5, 1.0]),
    ],
)
def test_ends_reach_zero_and_no_further(values, expected) -> None:
    sheet = WorkbookModel().sheets[0]
    for r, value in enumerate(values):
        sheet.set_cell_value(r, 0, value)
    bar = DataBarRule(cfvos=[CFVO("autoMin"), CFVO("autoMax")], min_len=0.0, max_len=1.0)
    rule = CFRule(type="dataBar", data_bar=bar)
    sheet.add_conditional_format(ConditionalFormat(ranges=[(0, 0, 2, 0)], rules=[rule]))
    got = [evaluate_cf_for_cell(sheet, r, 0).data_bar["frac"] for r in range(3)]
    assert got == pytest.approx(expected)


def test_automatic_ends_survive_writing_the_rules_anew(tmp_path) -> None:
    book = read_xlsx(FIXTURE)
    book.sheets[0].extra["cf_dirty"] = True
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    with zipfile.ZipFile(out) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    assert xml.count('<x14:cfvo type="autoMin"/>') == 4
    # Excel 2007 knows no automatic ends, and refuses a main rule that has them.
    assert '<cfvo type="auto' not in xml
    sheet = read_xlsx(out).sheets[0]
    for col in COLUMNS:
        assert _fractions(sheet, col) == pytest.approx([1 / 3, 2 / 3, 1.0])
