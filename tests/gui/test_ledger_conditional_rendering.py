# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Opening scroll origin and the selection shade over filled cells (#781).

A WPS workbook saved at ``topLeftCell="B6"`` with ``D1:Q26`` selected (``D1`` merged
across ``D1:Q1``) opens in Excel 2010 at row 1, with the selection's light tint over
the white-filled cells and the merged active cell left clear.
"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor, QImage

from atboffice.modules.spreadsheet.models.sheet_model import (
    CellData,
    SheetDataModel,
    SheetViewState,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


@pytest.fixture
def make_view(qtbot):
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    def _make(wb: WorkbookModel) -> SpreadsheetView:
        view = SpreadsheetView(workbook=wb)
        qtbot.addWidget(view)
        view.resize(900, 600)
        view.show()
        return view

    return _make


def _sheet(top_left: str, active: str, sqref: str) -> SheetDataModel:
    sheet = SheetDataModel()
    sheet.view_state = SheetViewState(top_left_cell=top_left, active_cell=active, sqref=sqref)
    return sheet


def test_selection_running_past_the_origin_opens_with_its_active_cell(make_view) -> None:
    sheet = _sheet("B6", "D1", "D1:Q26")
    view = make_view(WorkbookModel(sheets=[sheet]))
    assert view.grid.verticalScrollBar().value() == 0
    assert view.grid.horizontalScrollBar().value() == sheet.geometry.col_pos(1)
    assert view.selection.active_cell == (0, 3)


@pytest.mark.parametrize(
    ("active", "sqref"),
    [
        ("A1", "A1"),  # scrolled away from a single active cell: Excel keeps the origin
        ("D1", "D1:Q3"),  # a selection that ends above the origin
    ],
)
def test_origin_is_kept_otherwise(make_view, active: str, sqref: str) -> None:
    sheet = _sheet("B6", active, sqref)
    view = make_view(WorkbookModel(sheets=[sheet]))
    assert view.grid.verticalScrollBar().value() == sheet.geometry.row_pos(5)


def _pixel(view, r: int, c: int) -> QColor:
    grid = view.grid
    geo = grid.geometry_mapper
    x = (
        grid.row_header_width
        + geo.col_pos(c)
        + geo.col_size(c) // 2
        - grid.horizontalScrollBar().value()
    )
    y = grid.col_header_height + geo.row_pos(r) + 3 - grid.verticalScrollBar().value()
    image: QImage = grid.viewport().grab().toImage()
    return QColor(image.pixel(x, y))


def test_selection_shade_covers_filled_cells_but_not_the_merged_active_cell(make_view) -> None:
    sheet = _sheet("A1", "D1", "D1:H10")
    for r in range(0, 12):
        for c in range(3, 10):
            sheet.set_cell(r, c, CellData(bg_color="#FFFFFF"))
    sheet.merges.append((0, 3, 0, 7))
    outside = (5, 9)
    view = make_view(WorkbookModel(sheets=[sheet]))
    view.grid.viewport().repaint()

    white = _pixel(view, *outside)
    assert (white.red(), white.green(), white.blue()) == (255, 255, 255)
    shaded = _pixel(view, 5, 5)
    assert shaded.blue() > shaded.red() and shaded != white
    merged_active = _pixel(view, 0, 6)
    assert (merged_active.red(), merged_active.green(), merged_active.blue()) == (255, 255, 255)


def test_selection_shade_is_the_excel_highlight(make_view) -> None:
    """The colours of 5ba20cb53b837.xlsx in Excel 2010 (#923)."""
    sheet = _sheet("A1", "D1", "D1:H10")
    fills = {4: "#FFFFFF", 5: "#FFC000"}
    for c, fill in fills.items():
        for r in range(0, 12):
            sheet.set_cell(r, c, CellData(bg_color=fill))
    view = make_view(WorkbookModel(sheets=[sheet]))
    view.grid.viewport().repaint()
    for c, expected in ((4, (165, 207, 241)), (5, (165, 166, 75))):
        shown = _pixel(view, 5, c)
        got = (shown.red(), shown.green(), shown.blue())
        assert all(abs(a - b) <= 2 for a, b in zip(got, expected, strict=True)), got


def test_first_scroll_starts_at_the_first_visible_column(make_view) -> None:
    """Hidden leading columns take no room, and no part of a column is cut off."""
    sheet = _sheet("B6", "D1", "D1:Q26")
    sheet.geometry.hidden_cols.update({0, 1})
    sheet.geometry.set_col_width(2, 17)
    view = make_view(WorkbookModel(sheets=[sheet]))
    assert view.grid.horizontalScrollBar().value() == 0 == sheet.geometry.col_pos(2)
    assert view.grid.cell_rect(0, 2).left() == view.grid.row_header_width
    assert view.grid.cell_rect(0, 2).width() == 17
