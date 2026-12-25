# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formulas of the corpus that never finished calculating (#995)."""

from __future__ import annotations

import pytest

from atboffice.modules.spreadsheet.calc.errors import NULL, NUM
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _result(formula: str):
    workbook = WorkbookModel()
    sheet = workbook.sheets[0] if workbook.sheets else workbook.add_sheet("Sheet1")
    for r in range(4):
        for c in range(4):
            sheet.set_cell_value(r, c, r * 10 + c)
    cell = sheet.ensure_cell(9, 9)
    cell.formula = formula
    workbook.recalculate(force=True)
    return cell.value


@pytest.mark.parametrize(
    ("formula", "want"),
    [("B:B 3:3", 21), ("SUM(A1:B2 B1:C3)", 12), ("SUM((A1:B2 B2:C3))", 11), ("A1:A2 C1:C2", NULL)],
)
def test_intersection_of_ranges(formula: str, want) -> None:
    assert _result(formula) == want


def test_bonds_without_a_settlement_day_finish() -> None:
    assert isinstance(_result("YIELD(Z1,42839,0.033,95.5,100,2,0)"), float)
    assert _result("YIELD(-5,42839,0.033,95.5,100,2,0)") == NUM
