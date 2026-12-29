# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1258: a gradient data bar ends in a pale tint of its colour, not in white."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor, QImage

from atboffice.modules.spreadsheet.models.conditional_format import (
    CFVO,
    CFRule,
    ConditionalFormat,
    DataBarRule,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView


def _cell_image(qtbot, values: list[float], row: int, fill: str = "", **options) -> QImage:
    """The cell in ``row`` of a column of ``values`` with automatic data bars."""
    book = WorkbookModel()
    sheet = book.sheets[0]
    for r, value in enumerate(values):
        sheet.set_cell_value(r, 0, value)
        if fill:
            sheet.cells[(r, 0)].bg_color = fill
    ends = [CFVO("autoMin"), CFVO("autoMax")]
    bar = DataBarRule(cfvos=ends, min_len=0.0, max_len=1.0, border=False, **options)
    rule = CFRule(type="dataBar", data_bar=bar)
    ranges = [(0, 0, len(values) - 1, 0)]
    sheet.add_conditional_format(ConditionalFormat(ranges=ranges, rules=[rule]))
    view = SpreadsheetView(workbook=book)
    qtbot.addWidget(view)
    view.resize(900, 700)
    view.show()
    qtbot.waitExposed(view)
    grid = view.grid
    grid.selection.select_cell(20, 3)
    geo = grid.geometry_mapper
    x = grid.row_header_width + geo.col_pos(0)
    y = grid.col_header_height + geo.row_pos(row)
    flat = sheet.geometry
    return grid.viewport().grab().toImage().copy(x, y, flat.col_size(0) - 1, flat.row_size(row))


def _near(got: QColor, want: str, by: int = 8) -> bool:
    w = QColor(want)
    pairs = zip(got.getRgb()[:3], w.getRgb()[:3], strict=True)
    return all(abs(a - b) <= by for a, b in pairs)


# The outer ends as Excel 2010 paints them in databar.xlsx and tdf158802.xlsx.
@pytest.mark.parametrize(
    ("color", "end"), [("#0000FF", "#D6D6FF"), ("#00FF00", "#D4FFD4"), ("#FF555A", "#FFE4E5")]
)
@pytest.mark.parametrize("fill", ["", "#A3CEF0"])
def test_the_outer_end_is_a_pale_tint(qtbot, color, end, fill) -> None:
    img = _cell_image(qtbot, [1, 4], 1, fill, color=color)
    assert _near(img.pixelColor(2, 2), color)
    assert _near(img.pixelColor(img.width() - 3, 2), end)


def test_a_negative_bar_pales_to_the_left(qtbot) -> None:
    img = _cell_image(qtbot, [4, -4], 1, color="#0000FF", neg_color="#FF0000")
    middle = img.width() // 2
    assert _near(img.pixelColor(2, 2), "#FFD6D6")
    assert _near(img.pixelColor(middle - 5, 2), "#FF0000", by=40)


def test_a_solid_bar_keeps_one_colour(qtbot) -> None:
    img = _cell_image(qtbot, [1, 4], 1, color="#0000FF", gradient=False)
    assert {img.pixelColor(x, 2).name() for x in range(2, img.width() - 3)} == {"#0000ff"}
