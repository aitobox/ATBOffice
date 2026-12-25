# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Row levels of a compact PivotTable step right with their buttons (#992)."""

from __future__ import annotations

import pytest

from atboffice.modules.spreadsheet.models import excel_units as units
from atboffice.modules.spreadsheet.models.pivot_view import (
    OUTLINE_BUTTON_INSET,
    PivotView,
    pivot_indent_px,
    pivot_text_inset,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.views import grid_paint_overlays
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

LABELS = ("USA", "Pacific Northwest", "OR", "Drink")


def _sheet(step: int = 0, *, buttons: bool = True) -> SheetDataModel:
    """Four row levels in A2:A5 under a header, as in Pivot4.xlsx."""
    sheet = SheetDataModel()
    sheet.set_cell(0, 0, CellData(value="Row Labels", indent=1))
    for level, text in enumerate(LABELS):
        sheet.set_cell(level + 1, 0, CellData(value=text, align_h="left", indent=level))
    sheet.set_cell(9, 0, CellData(value="below", align_h="left", indent=2))
    view = PivotView(name="P", r1=0, c1=0, r2=4, c2=2, first_data_row=1)
    if buttons:
        view.buttons = [(1, 0), (2, 0), (3, 0)]
    sheet.pivot_views = [view]
    sheet.geometry.set_col_width(0, 181)
    if step:
        sheet.extra["pivot_indent_px"] = step
    return sheet


@pytest.mark.parametrize(("measured", "step"), [(0, 9), (28, 28)])
def test_levels_step_right(measured: int, step: int) -> None:
    sheet = _sheet(measured)
    assert [pivot_indent_px(sheet, r, 0) for r in range(1, 5)] == [0, step, 2 * step, 3 * step]
    # the header and cells outside the report keep the ordinary indent
    assert pivot_indent_px(sheet, 0, 0) == 9
    assert pivot_indent_px(sheet, 9, 0) == 18


def test_innermost_items_line_up_with_the_text_beside_buttons() -> None:
    sheet = _sheet()
    assert [pivot_text_inset(sheet, r, 0) for r in range(1, 5)] == [OUTLINE_BUTTON_INSET] * 4
    assert pivot_text_inset(sheet, 0, 0) == pivot_text_inset(sheet, 9, 0) == 0


def test_a_report_without_buttons_keeps_the_ordinary_indent() -> None:
    sheet = _sheet(28, buttons=False)
    assert pivot_indent_px(sheet, 4, 0) == 27
    assert pivot_text_inset(sheet, 4, 0) == 0


def _button_offsets(qtbot, monkeypatch: pytest.MonkeyPatch, sheet: SheetDataModel) -> list[int]:
    drawn: list[int] = []
    monkeypatch.setattr(
        grid_paint_overlays, "paint_outline_button", lambda _p, x, _y: drawn.append(x)
    )
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(600, 300)
    grid.grab()
    return [x - grid.row_header_width for x in drawn[:3]]


def test_buttons_are_painted_beside_their_text(qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _button_offsets(qtbot, monkeypatch, _sheet(28)) == [3, 31, 59]


def test_no_button_is_painted_past_a_narrow_column(qtbot, monkeypatch: pytest.MonkeyPatch) -> None:
    sheet = _sheet(28)
    sheet.geometry.set_col_width(0, 45)
    drawn = _button_offsets(qtbot, monkeypatch, sheet)
    assert set(drawn) == {3, 31}


def test_level_width_is_only_known_for_simsun_at_200_percent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert units.pivot_indent_px("宋体") == 0
    monkeypatch.setattr(units, "_screen_scale", 2.0)
    assert units.pivot_indent_px("宋体") == 28
    assert units.pivot_indent_px("Calibri") == 0
