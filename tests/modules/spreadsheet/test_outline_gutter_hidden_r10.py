# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Only visible summary rows and columns have a button in the outline gutter (#1084)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models import outline
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/poi__e5bfa5174a0f__GroupTest.xlsx"


def _grid(qtbot, sheet) -> GridViewport:
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(900, 900)
    grid.show()
    grid.outline_changed()
    return grid


def _toggles(grid: GridViewport, axis: str) -> dict[tuple[int, int], str]:
    """``(summary number, level) -> "+" or "-"`` of the group buttons, numbered from 1."""
    return {
        (grp.summary + 1, grp.level): "+" if outline.is_collapsed(grid.model, axis, grp) else "-"
        for _rect, kind, grp in grid.outline_gutter.buttons()
        if kind == f"toggle-{axis}"
    }


def _click(grid: GridViewport, axis: str, summary: int, level: int) -> None:
    rect = next(
        rect
        for rect, kind, grp in grid.outline_gutter.buttons()
        if kind == f"toggle-{axis}" and (grp.summary + 1, grp.level) == (summary, level)
    )
    assert grid.outline_gutter.click(rect.center())


OPENED = {
    (3, 3): "-",
    (4, 2): "-",
    (5, 1): "-",
    (12, 1): "+",
    (17, 3): "+",
    (18, 2): "-",
    (19, 1): "-",
    (24, 2): "+",
    (25, 1): "-",
    (32, 1): "+",
}


def test_buttons_of_the_file_match_excel(qtbot) -> None:
    grid = _grid(qtbot, read_xlsx(FIXTURE).sheets[0])
    assert _toggles(grid, "row") == OPENED
    grid.grab()


def test_expanding_the_outer_group_brings_the_inner_buttons_back(qtbot) -> None:
    grid = _grid(qtbot, read_xlsx(FIXTURE).sheets[0])
    _click(grid, "row", 12, 1)
    expanded = _toggles(grid, "row")
    assert {(10, 3), (11, 2)} <= set(expanded)
    assert expanded[12, 1] == "-"
    _click(grid, "row", 12, 1)
    assert _toggles(grid, "row") == OPENED


@pytest.mark.parametrize("axis", ["row", "col"])
def test_nested_groups_on_either_axis(qtbot, axis: str) -> None:
    sheet = SheetDataModel()
    sheet.extra[f"outline_{axis}s"] = {1: 2, 2: 2, 3: 1}
    grid = _grid(qtbot, sheet)
    assert _toggles(grid, axis) == {(4, 2): "-", (5, 1): "-"}
    _click(grid, axis, 5, 1)
    assert _toggles(grid, axis) == {(5, 1): "+"}
    _click(grid, axis, 5, 1)
    assert _toggles(grid, axis) == {(4, 2): "-", (5, 1): "-"}
