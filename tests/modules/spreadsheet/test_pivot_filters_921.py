# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Report filters, grand total columns and header text of PivotTables (#921)."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_pivot_view import parse_pivot_view
from atboffice.modules.spreadsheet.models import excel_units, structure
from atboffice.modules.spreadsheet.models.pivot_view import PivotView, pivot_header_button
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport


def _view(
    pages: int = 1,
    layout: str = 'rowPageCount="1" colPageCount="1"',
    attrs: str = "",
    ref: str = "A3:E8",
    style: str = "PivotStyleLight16",
) -> PivotView:
    """Two measures by a column field, like Pivot4.xlsx: D and E are grand totals."""
    fields = "".join(f'<pageField fld="{i}"/>' for i in range(pages))
    page_fields = f'<pageFields count="{pages}">{fields}</pageFields>' if pages else ""
    view = parse_pivot_view(
        f'<pivotTableDefinition name="P" {attrs}><location ref="{ref}" firstHeaderRow="1" '
        f'firstDataRow="3" firstDataCol="1" {layout}/><pivotFields count="2"><pivotField/>'
        '<pivotField/></pivotFields><rowFields><field x="0"/></rowFields><rowItems><i/><i/>'
        '<i t="grand"/></rowItems><colFields><field x="1"/><field x="-2"/></colFields>'
        '<colItems><i/><i/><i t="grand"/><i t="grand"/></colItems>'
        f'{page_fields}<pivotTableStyleInfo name="{style}" showRowHeaders="1" '
        'showColHeaders="1" showLastColumn="1"/></pivotTableDefinition>'.encode()
    )
    assert view is not None
    return view


def test_grand_total_columns_look_like_the_others_in_light_16() -> None:
    view = _view()
    assert view.grand_col == 4
    assert [view.cell_style(5, c) for c in (2, 3, 4)] == [None, None, None]
    assert view.cell_style(7, 4).bold  # the grand total row stays bold


def test_grand_total_column_stays_bold_in_other_styles() -> None:
    assert _view(style="PivotStyleLight2").cell_style(5, 4).bold


def test_report_filter_is_shaded_and_has_a_button() -> None:
    view = _view()
    assert view.page_cells == [(0, 1)] and (0, 1) in view.filter_cells
    header = view.cell_style(2, 0)
    for c in (0, 1):
        assert view.cell_style(0, c).fill == header.fill
        assert not view.cell_style(0, c).bold
    assert view.cell_style(0, 2) is None and view.cell_style(1, 0) is None
    sheet = SheetDataModel("P")
    sheet.pivot_views = [view]
    assert pivot_header_button(sheet, 0, 1) is True
    assert pivot_header_button(sheet, 0, 0) is False


@pytest.mark.parametrize(
    ("layout", "attrs", "cells"),
    [
        ('rowPageCount="3" colPageCount="1"', "", [(4, 1), (5, 1), (6, 1)]),
        ("", "", [(4, 1), (5, 1), (6, 1)]),
        ('rowPageCount="2" colPageCount="2"', "", [(5, 1), (6, 1), (5, 4)]),
        ('rowPageCount="2" colPageCount="2"', 'pageOverThenDown="1"', [(5, 1), (5, 4), (6, 1)]),
    ],
)
def test_several_report_filters(layout: str, attrs: str, cells: list[tuple[int, int]]) -> None:
    assert _view(3, layout, attrs, ref="A9:E14").page_cells == cells


def test_filters_that_do_not_fit_above_the_table_are_ignored() -> None:
    assert _view(3, 'rowPageCount="3"').page_cells == []
    assert _view(0, "").page_cells == []


def test_report_filters_move_with_the_table() -> None:
    workbook = WorkbookModel()
    sheet = workbook.sheets[0]
    sheet.pivot_views = [_view()]
    structure.shift_rows(workbook, sheet, 0, 2)
    assert sheet.pivot_views[0].page_cells == [(2, 1)]
    assert (2, 1) in sheet.pivot_views[0].filter_cells
    structure.shift_rows(workbook, sheet, 3, 1)  # between the filter and the table
    (view,) = sheet.pivot_views
    assert (view.r1, view.page_cells) == (5, [(2, 1)])
    assert (2, 1) in view.filter_cells and (3, 1) not in view.filter_cells
    structure.shift_rows(workbook, sheet, 2, -1)  # the filter's own row is deleted
    (view,) = sheet.pivot_views
    assert (view.r1, view.page_cells) == (4, [])
    assert view.filter_cells and all(r >= view.r1 for r, _c in view.filter_cells)


def test_report_filter_button_is_painted(qtbot) -> None:
    def image(with_button: bool) -> tuple[GridViewport, QImage]:
        sheet = SheetDataModel("P")
        sheet.set_cell(0, 1, CellData(value="M"))
        view = _view()
        if not with_button:
            view.filter_cells.remove((0, 1))
        sheet.pivot_views = [view]
        grid = GridViewport(model=sheet)
        grid.selection.select_cell(12, 5)
        qtbot.addWidget(grid)
        grid.resize(500, 400)
        img = QImage(grid.viewport().size(), QImage.Format.Format_ARGB32)
        img.fill(0xFFFFFFFF)
        painter = QPainter(img)
        grid._render_paint_event(painter, None)
        painter.end()
        return grid, img

    grid, shown = image(True)
    _grid, plain = image(False)
    b1 = grid.cell_rect(0, 1)
    right = b1.adjusted(b1.width() - 14, 2, -2, -2)
    left = b1.adjusted(2, 2, -20, -2)
    assert shown.copy(right) != plain.copy(right)
    assert shown.copy(left) == plain.copy(left)


def test_aptos_narrow_columns_as_excel_2010_sizes_them(monkeypatch: pytest.MonkeyPatch) -> None:
    assert excel_units.excel_mdw("Aptos Narrow", 11) == 7
    assert excel_units.font_row_pt("Aptos Narrow", 11) == 15
    monkeypatch.setattr(excel_units, "_screen_scale", 2.0)
    assert excel_units.excel_mdw("Aptos Narrow", 11) == 7.5
    assert excel_units.width_to_px(12.6640625, 7.5) == 95
    assert excel_units.font_row_pt("Aptos Narrow", 11) == 14.25
