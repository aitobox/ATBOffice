# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formulas Excel refuses because a required argument is missing (issue #778)."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.modules.spreadsheet.calc.formula_checks import (
    formula_missing_argument,
    requires_argument,
)
from atboffice.modules.spreadsheet.models.selection_model import SelectionModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.editor_controller import EditorController
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("=SUM()", "SUM"),
        ("SUM()", "SUM"),
        ("=1+AVERAGE( )", "AVERAGE"),
        ("=IF(A1,MAX(),0)", "MAX"),
        ("=_xlfn.STDEV.S()", "STDEV.S"),
        ("=SUM(A1:A3)", None),
        ("=NOW()", None),
        ("=ROW()", None),
        ("=RAND()*TODAY()", None),
        ('="SUM()"', None),
        ("=SUM(", None),  # a syntax error is the parser's to report
        ("=MYUDF()", None),
    ],
)
def test_formula_missing_argument(formula: str, expected: str | None) -> None:
    assert formula_missing_argument(formula) == expected


def test_requires_argument_reads_the_catalog() -> None:
    assert requires_argument("SUM")
    assert requires_argument("_xlfn.CONCAT")
    assert not requires_argument("PI")
    assert not requires_argument("COLUMN")
    assert not requires_argument("NO_SUCH_FUNCTION")


def test_editor_refuses_to_commit_empty_sum(qapp, monkeypatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *a, **k: warnings.append(a[2]) or QMessageBox.StandardButton.Ok,
    )
    wb = WorkbookModel()
    sheet = wb.active_sheet
    sel = SelectionModel()
    grid = GridViewport(model=sheet, selection=sel)
    editor = EditorController(viewport=grid, model=sheet, selection=sel)

    editor.begin_edit(7, 4, initial_text="=SUM()")
    assert editor.commit() is False
    assert len(warnings) == 1
    assert editor.is_active
    assert editor.in_cell_editor.cursorPosition() == len("=SUM(")
    assert sheet.get_cell(7, 4) is None

    editor.in_cell_editor.setText("=SUM(E2:E7)")
    assert editor.commit() is True
    assert sheet.get_cell(7, 4).formula == "SUM(E2:E7)"
