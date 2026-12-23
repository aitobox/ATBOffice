# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The window past the last visible column or row shows the gray workspace (#877)."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.ui.styles.luna_2003 import theme_tokens

WORKSPACE = QColor(theme_tokens().workspace)
WHITE = QColor("#FFFFFF")
ROW = SheetDataModel().geometry.default_row_height


def _grid(sheet: SheetDataModel) -> GridViewport:
    grid = GridViewport(sheet)
    grid.resize(800, 600)
    return grid


def _ends_after(cols: int | None = None, rows: int | None = None) -> SheetDataModel:
    sheet = SheetDataModel()
    geo = sheet.geometry
    if cols is not None:
        geo.hidden_cols = set(range(cols, geo.max_cols))
    if rows is not None:
        # as a file says it: zeroHeight hides every row that has no height of its own
        height, geo.default_row_height, geo.zero_height = geo.default_row_height, 0, True
        geo.custom_row_heights = dict.fromkeys(range(rows), height)
    return sheet


def _colors(grid: GridViewport) -> tuple[QColor, QColor, QColor]:
    """Colors inside a cell, right of the third column and below the third row."""
    image = grid.viewport().grab().toImage()
    geo = grid.geometry_mapper
    x0, y0 = grid.row_header_width, grid.col_header_height
    inside = (x0 + geo.col_pos(1) + 20, y0 + geo.row_pos(1) + 8)
    right = (x0 + geo.default_col_width * 3 + 40, inside[1])
    below = (inside[0], y0 + ROW * 3 + 28)
    return tuple(image.pixelColor(*p) for p in (inside, right, below))  # type: ignore[return-value]


def test_plain_sheet_stays_white(qapp) -> None:
    assert _colors(_grid(SheetDataModel())) == (WHITE, WHITE, WHITE)


@pytest.mark.parametrize(
    ("cols", "rows", "expected"),
    [
        (3, None, (WHITE, WORKSPACE, WHITE)),
        (None, 3, (WHITE, WHITE, WORKSPACE)),
        (3, 3, (WHITE, WORKSPACE, WORKSPACE)),
    ],
)
def test_hidden_tail_shows_the_workspace(qapp, cols, rows, expected) -> None:
    assert _colors(_grid(_ends_after(cols, rows))) == expected


def test_workspace_covers_the_header_strip(qapp) -> None:
    grid = _grid(_ends_after(cols=3))
    image = grid.viewport().grab().toImage()
    assert image.pixelColor(image.width() - 30, grid.col_header_height // 2) == WORKSPACE


def test_workspace_with_frozen_panes_and_zoom(qapp) -> None:
    sheet = _ends_after(cols=3)
    sheet.freeze_rows = sheet.freeze_cols = 1
    grid = _grid(sheet)
    grid.set_zoom(1.25)
    image = grid.viewport().grab().toImage()
    edge = round((grid.row_header_width + grid.geometry_mapper.default_col_width * 3) * 1.25)
    assert image.pixelColor(edge + 10, 300) == WORKSPACE
    assert image.pixelColor(edge - 10, 290) != WORKSPACE
