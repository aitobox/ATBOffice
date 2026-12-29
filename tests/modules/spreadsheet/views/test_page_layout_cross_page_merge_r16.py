# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1221: in Page Layout view a merged cell across pages is laid out without the desk between.

In ``openxml-sdk__e4ee9baa19d9__Styles.xlsx`` the text of G6:K6 is centred on column I, on the
second page; Ledger centred it between the pages, where nothing is drawn.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect

from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView

RED = "#FF0000"
BLUE = "#0000FF"


def _view(qtbot, merges: dict[tuple[int, int, int, int], CellData]) -> SpreadsheetView:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.set_cell(0, 0, CellData(value="x"))
    for rect, cell in merges.items():
        sheet.set_cell(rect[0], rect[1], cell)
        sheet.merges.append(rect)
    view = SpreadsheetView(workbook=wb)
    qtbot.addWidget(view)
    view.resize(1900, 1500)
    view.show()
    qtbot.waitExposed(view)
    view.set_view_mode("page_layout")
    view.grid.selection.select_cell(3, 3)
    return view


def _breaks(qtbot) -> tuple[int, int]:
    """The first row and column of the second page."""
    geo = _view(qtbot, {}).grid.geometry_mapper
    row = next(r for r in range(1, 500) if geo.row_pos(r) != geo.row_end(r - 1))
    col = next(c for c in range(1, 100) if geo.col_pos(c) != geo.col_end(c - 1))
    return row, col


def _ink(view: SpreadsheetView, color: str) -> QRect:
    """The bounds of what is painted in about ``color``."""
    img = view.grid.viewport().grab().toImage()
    red = color == RED
    spots = []
    for y in range(view.grid.col_header_height, img.height()):
        for x in range(view.grid.row_header_width, img.width()):
            rgb = img.pixel(x, y)
            r, g, b = rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255
            if g < 110 and ((r > 200 and b < 110) if red else (b > 200 and r < 110)):
                spots.append((x, y))
    if not spots:
        return QRect()
    xs, ys = [x for x, _ in spots], [y for _, y in spots]
    return QRect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


def _text(value: str, **kwargs) -> CellData:
    return CellData(value=value, fg_color=RED, bold=True, **kwargs)


def test_text_is_centred_on_the_columns_alone(qtbot) -> None:
    _row, col = _breaks(qtbot)
    # Two columns on the first page and three on the second: the middle one is the page's first.
    view = _view(qtbot, {(5, col - 2, 5, col + 2): _text("CF", align_h="center")})
    grid = view.grid
    middle = QRect(grid.cell_rect(5, col))
    ink = _ink(view, RED)
    assert not ink.isEmpty()
    assert abs(ink.center().x() - middle.center().x()) <= 2


def test_text_is_centred_on_the_rows_alone(qtbot) -> None:
    row, _col = _breaks(qtbot)
    view = _view(qtbot, {(row - 2, 1, row + 2, 2): _text("CF", align_h="center", align_v="center")})
    grid = view.grid
    grid.verticalScrollBar().setValue(grid.geometry_mapper.row_pos(row) - 400)
    middle = grid.cell_rect(row, 1)
    ink = _ink(view, RED)
    assert not ink.isEmpty()
    assert abs(ink.center().y() - middle.center().y()) <= 4


def test_long_text_goes_on_on_the_next_page(qtbot) -> None:
    _row, col = _breaks(qtbot)
    text = "M" * 60
    view = _view(qtbot, {(5, col - 2, 5, col + 2): _text(text, align_h="left")})
    grid = view.grid
    ink = _ink(view, RED)
    assert ink.left() < grid.cell_rect(5, col - 1).left()
    assert ink.right() > grid.cell_rect(5, col + 1).right()


def test_the_fill_covers_the_cells_of_both_pages_only(qtbot) -> None:
    _row, col = _breaks(qtbot)
    view = _view(qtbot, {(5, col - 2, 5, col + 2): CellData(value="", bg_color=BLUE)})
    grid = view.grid
    img = view.grid.viewport().grab().toImage()
    y = grid.cell_rect(5, col).center().y()
    for c in range(col - 2, col + 3):
        assert img.pixelColor(grid.cell_rect(5, c).center().x(), y).name() == "#0000ff"
    gap = (grid.cell_rect(5, col - 1).right() + grid.cell_rect(5, col).left()) // 2
    assert img.pixelColor(gap, y).name() != "#0000ff"
    ink = _ink(view, BLUE)
    assert ink.left() == grid.cell_rect(5, col - 2).left()
    assert ink.right() <= grid.cell_rect(5, col + 2).right() + 1


@pytest.mark.parametrize("mode", ["normal", "page_break", "page_layout"])
def test_other_merges_are_where_they_were(qtbot, mode: str) -> None:
    row, col = _breaks(qtbot)
    rects = [(5, 1, 6, 2), (7, col, 8, col + 2)]
    if mode != "page_layout":
        rects.append((10, col - 2, row + 2, col + 2))
    view = _view(qtbot, {r: _text("CF") for r in rects})
    view.set_view_mode(mode)
    grid = view.grid
    geo = grid.geometry_mapper
    items, _ = grid._collect_pane_items(0, row + 5, 0, col + 5, 0, 0)
    found = {merge: rect for _r, _c, _cell, merge, rect, _cf in items if merge}
    assert set(found) == set(rects)
    for (r1, c1, r2, c2), rect in found.items():
        left, top = (
            grid.row_header_width + geo.col_pos(c1),
            grid.col_header_height + geo.row_pos(r1),
        )
        size = geo.col_end(c2) - geo.col_pos(c1), geo.row_end(r2) - geo.row_pos(r1)
        assert rect == QRect(left, top, *size)


def test_a_merge_over_three_pages(qtbot) -> None:
    _row, col = _breaks(qtbot)
    merge = (5, col - 1, 5, 2 * col + 1)
    view = _view(qtbot, {merge: _text("CF")})
    grid = view.grid
    flat = grid.model.geometry
    geo = grid.geometry_mapper
    third = next(c for c in range(col + 1, 100) if geo.col_pos(c) != geo.col_end(c - 1))
    assert third < 2 * col + 1
    width = flat.col_end(merge[3]) - flat.col_pos(merge[1])
    for first, last in ((0, col - 1), (col, third - 1), (third, third + 3)):
        items, _ = grid._collect_pane_items(0, 10, first, last, 0, 0)
        rect = next(i[4] for i in items if i[3] == merge)
        line = max(first, merge[1])
        assert rect.width() == width
        here = grid.row_header_width + geo.col_pos(line)
        assert here - rect.left() == flat.col_pos(line) - flat.col_pos(merge[1])
