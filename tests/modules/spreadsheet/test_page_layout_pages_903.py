# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page Layout view: separate sheets of paper, the blank ones dimmed (#903)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage

from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetGeometry
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.modules.spreadsheet.views.page_geometry import PagedGeometry, paged_geometry
from atboffice.ui.styles.luna_2003 import current_theme_tokens


def _paged(geo: SheetGeometry, rows=(0, 40), cols=(0, 5, 9)) -> PagedGeometry:
    return paged_geometry(geo, list(rows), list(cols), (650.0, 930.0), (149, 197))


def test_positions_skip_the_paper_between_pages() -> None:
    geo = SheetGeometry()
    paged = _paged(geo)
    assert paged.col_pos(4) == geo.col_pos(4)
    # page 1 holds 5 columns (320 of 650 px), then the margins and the gutter
    assert paged.col_pos(5) == 650 + 149
    assert paged.col_pos(9) == 2 * (650 + 149)
    assert paged.col_end(4) == geo.col_pos(5)
    assert paged.row_pos(39) == geo.row_pos(39)


@pytest.mark.parametrize("custom", [{}, {3: 100, 12: 700, 30: 20}])
def test_lines_and_positions_agree(custom: dict[int, int]) -> None:
    geo = SheetGeometry()
    geo.custom_col_widths.update(custom)
    geo.hidden_cols.add(14)
    paged = _paged(geo)
    previous = -1
    for c in [*range(200), 5000, 16383]:
        if not geo.col_size(c):
            continue
        x = paged.col_pos(c)
        assert x > previous
        assert paged.find_col_at(x) == c
        assert paged.find_col_at(paged.col_end(c) - 1) == c
        previous = x
    for r in (0, 39, 40, 41, 1000, 1048575):
        assert paged.find_row_at(paged.row_pos(r)) == r


def test_between_two_pages_is_the_last_line_of_the_first() -> None:
    paged = _paged(SheetGeometry())
    assert paged.find_col_at(paged.col_end(4) + 50) == 4
    assert paged.find_col_at(paged.col_pos(5) - 1) == 4


def test_a_sheet_without_default_rows_ends() -> None:
    geo = SheetGeometry(default_row_height=0)
    geo.custom_row_heights.update({0: 20, 1: 20})
    paged = _paged(geo, rows=(0, 2))
    assert paged.find_row_at(25) == 1
    assert paged.row_pos(1) == 20


def test_everything_else_is_the_sheets_own_geometry() -> None:
    geo = SheetGeometry()
    paged = _paged(geo)
    paged.set_col_width(2, 99)
    paged.default_col_width = 80
    paged.hidden_rows.add(3)
    assert (geo.col_size(2), geo.default_col_width, geo.hidden_rows) == (99, 80, {3})


def test_sheet_and_view_points_convert_back() -> None:
    paged = _paged(SheetGeometry())
    for point in ((10, 10), (330, 820), (640, 5000)):
        assert paged.to_sheet(*paged.to_view(*point)) == point


# ---------------------------------------------------------------- the view


@pytest.fixture
def view(qtbot) -> SpreadsheetView:
    wb = WorkbookModel()
    wb.sheets[0].set_cell(0, 0, CellData(value="x"))
    v = SpreadsheetView(workbook=wb)
    qtbot.addWidget(v)
    v.resize(1500, 700)
    v.show()
    qtbot.waitExposed(v)
    v.set_view_mode("page_layout")
    v.grid.selection.select_cell(3, 3)
    return v


def _image(view: SpreadsheetView) -> QImage:
    return view.grid.viewport().grab().toImage()


def _second_page_first_col(grid) -> int:
    return grid.geometry_mapper.cols.starts[1]


def test_blank_page_is_dimmed_and_the_printed_one_is_white(view) -> None:
    grid = view.grid
    img, tokens = _image(view), current_theme_tokens(grid)
    a1 = grid.cell_rect(0, 0)
    next_page = grid.cell_rect(0, _second_page_first_col(grid))
    assert img.pixelColor(a1.left() - 10, a1.top() + 5) == QColor("white")
    assert img.pixelColor(next_page.left() - 10, a1.top() + 5) == QColor(tokens.page_blank)
    assert img.pixelColor(next_page.left() + 5, a1.top() + 45) == QColor(tokens.page_blank)


def test_the_desk_shows_between_two_pages(view) -> None:
    grid = view.grid
    img, tokens = _image(view), current_theme_tokens(grid)
    sx, sy = grid.horizontalScrollBar().value(), grid.verticalScrollBar().value()
    first = grid._page_layout_pages(sx, sy)[0][0]
    clip = QRect(0, 0, 1500, 700)
    second = min((r for r in grid._page_layout_blank_pages(clip, sx, sy)), key=QRect.left)
    assert second.left() - first.right() - 1 == grid.PAGE_LAYOUT_GUTTER
    middle = (first.right() + second.left()) // 2
    assert img.pixelColor(middle, first.top() + 200) == QColor(tokens.page_desk)


def test_clicks_on_the_second_page_hit_its_cells(view) -> None:
    grid = view.grid
    c = _second_page_first_col(grid)
    rect = grid.cell_rect(2, c)
    hit = grid.hit_test(rect.center().x(), rect.center().y())
    assert (hit.row, hit.col) == (2, c)


def test_frozen_panes_are_off_until_the_view_is_left(view) -> None:
    grid = view.grid
    grid.model.freeze_rows = 2
    assert grid.freeze_rows == 0
    view.set_view_mode("normal")
    assert grid.freeze_rows == 2
    assert grid.geometry_mapper is grid.model.geometry


def test_an_object_on_the_second_page_moves_with_its_cells(view) -> None:
    grid = view.grid
    c = _second_page_first_col(grid)
    obj = FloatingObject(
        id=1,
        kind="rect",
        anchor_type=AnchorType.TWO_CELL,
        from_point=CellAnchorPoint(col=c, row=2),
        to_point=CellAnchorPoint(col=c + 2, row=5),
    )
    grid.model.drawings.append(obj)
    layer = view.object_layer
    rect = layer.get_object_rect(obj)
    assert rect.topLeft() == grid.cell_rect(2, c).topLeft()
    layer.move_objects_by([obj], 5, 3)
    assert (obj.from_point.col, obj.from_point.col_off, obj.from_point.row_off) == (c, 5, 3)
    assert layer.get_object_rect(obj).size() == rect.size()


def test_printing_leaves_the_gutters_out(view) -> None:
    from PySide6.QtGui import QPainter

    grid = view.grid
    seen = []
    grid._paint_pane = lambda _p, _r1, _r2, _c1, _c2, _x, _y, clip: seen.append(clip.width())
    img = QImage(10, 10, QImage.Format.Format_RGB32)
    painter = QPainter(img)
    grid.paint_print_region(painter, 0, 0, 0, 20)
    painter.end()
    assert seen == [grid.model.geometry.col_pos(21)]
    assert isinstance(grid.geometry_mapper, PagedGeometry)
