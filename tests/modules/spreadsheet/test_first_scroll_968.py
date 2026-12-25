# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A sheet without ``topLeftCell`` opens scrolled to whole rows, as in Excel 2010 (#968)."""

from __future__ import annotations

import pytest

from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel, SheetViewState
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport


@pytest.mark.parametrize("zoom", [None, 85, 115])
def test_active_cell_below_the_window_opens_at_a_whole_row(qtbot, zoom: int | None) -> None:
    """The dashboard of coffeeSalesProject.xlsx: S42 active, no saved scroll origin."""
    sheet = SheetDataModel()
    sheet.geometry.default_row_height = 19
    sheet.view_state = SheetViewState(active_cell="S42", sqref="S42", zoom_scale=zoom)
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(1428, 600)
    grid.show()
    qtbot.waitExposed(grid)
    grid.grab()

    top = grid.verticalScrollBar().value()
    room = grid._view_size()[1] - grid.col_header_height
    first = sheet.geometry.find_row_at(top)
    assert top > 0
    assert sheet.geometry.row_pos(first) == top  # no row is cut off at the top
    assert sheet.geometry.row_end(41) <= top + room  # row 42 is shown whole
    assert sheet.geometry.row_end(41) > top - 19 + room  # and no row is hidden needlessly
