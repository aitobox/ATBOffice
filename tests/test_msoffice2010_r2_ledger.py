# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger differences against Excel 2010, round 2 (Epic #644).

Issue #651: the scroll position frozen panes open at, and drawings that paint over the
row and column headers once the sheet is scrolled.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel, SheetViewState
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import CellAnchorPoint, FloatingObject


@pytest.fixture
def make_view(qtbot):
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    def _make(wb: WorkbookModel) -> SpreadsheetView:
        view = SpreadsheetView(workbook=wb)
        qtbot.addWidget(view)
        view.resize(900, 600)
        return view

    return _make


def _sheet_xml(wb: WorkbookModel) -> str:
    buf = io.BytesIO()
    write_xlsx(wb, buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
        return zf.read("xl/worksheets/sheet1.xml").decode("utf-8")


def _frozen_sheet(pane_top_left: str = "C40") -> SheetDataModel:
    sheet = SheetDataModel()
    sheet.freeze_rows = 1
    sheet.freeze_cols = 1
    sheet.view_state = SheetViewState(top_left_cell="A1", pane_top_left_cell=pane_top_left)
    return sheet


# -- #651 X-03: where frozen panes open ---------------------------------------------------


def test_frozen_panes_open_at_the_scrolling_pane_top_left_cell(make_view) -> None:
    sheet = _frozen_sheet()
    view = make_view(WorkbookModel(sheets=[sheet]))
    geo = sheet.geometry
    # C40 starts the scrolling pane, right under row 1 and right of column A.
    assert view.grid.verticalScrollBar().value() == geo.row_pos(39) - geo.row_pos(1)
    assert view.grid.horizontalScrollBar().value() == geo.col_pos(2) - geo.col_pos(1)


def test_pane_top_left_cell_is_read_and_written_back() -> None:
    wb = WorkbookModel(sheets=[_frozen_sheet()])
    xml = _sheet_xml(wb)
    assert 'topLeftCell="C40"' in xml and 'state="frozen"' in xml
    buf = io.BytesIO()
    write_xlsx(wb, buf)
    back = read_xlsx(buf.getvalue()).sheets[0]
    assert back.view_state.pane_top_left_cell == "C40"
    assert (back.freeze_rows, back.freeze_cols) == (1, 1)


def test_pane_top_left_cell_inside_the_frozen_panes_is_moved_out() -> None:
    xml = _sheet_xml(WorkbookModel(sheets=[_frozen_sheet("A1")]))
    assert 'topLeftCell="B2"' in xml


# -- #651 X-03: drawings stay off the headers -------------------------------------------


def _layer_after_scroll(make_view, qtbot, freeze_rows: int = 0):
    sheet = SheetDataModel()
    sheet.freeze_rows = freeze_rows
    sheet.drawings = [
        FloatingObject(
            fill_color="#FF0000",
            line_color="#FF0000",
            from_point=CellAnchorPoint(col=1, row=1),
            to_point=CellAnchorPoint(col=4, row=8),
        )
    ]
    view = make_view(WorkbookModel(sheets=[sheet]))
    view.show()
    qtbot.waitExposed(view)
    view.resize(901, 601)  # the layer follows the grid viewport on resize
    grid, layer = view.grid, view.object_layer
    qtbot.waitUntil(lambda: layer.height() > 200)
    grid.verticalScrollBar().setValue(sheet.geometry.row_pos(4))
    img = layer.grab().toImage()
    x = grid.row_header_width + sheet.geometry.col_pos(2)
    return sheet, grid, img, x


def _red(img, x: int, y: int) -> bool:
    c = QColor(img.pixel(x, y))
    return c.red() > 200 and c.green() < 60 and c.blue() < 60 and c.alpha() > 200


def test_scrolled_drawing_does_not_paint_over_the_column_headers(make_view, qtbot) -> None:
    _sheet, grid, img, x = _layer_after_scroll(make_view, qtbot)
    assert not any(_red(img, x, y) for y in range(grid.col_header_height))
    assert _red(img, x, grid.col_header_height + 2)


def test_scrolled_drawing_stays_under_frozen_rows(make_view, qtbot) -> None:
    sheet, grid, img, x = _layer_after_scroll(make_view, qtbot, freeze_rows=1)
    frozen_bottom = grid.col_header_height + sheet.geometry.row_pos(1)
    assert not any(_red(img, x, y) for y in range(frozen_bottom))
    assert _red(img, x, frozen_bottom + 2)
