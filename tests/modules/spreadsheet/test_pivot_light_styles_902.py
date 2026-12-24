# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PivotStyleLight15-28 as Excel 2010 draws them, and PivotTable header text (#902)."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.spreadsheet.models.color_utils import DEFAULT_THEME_COLORS, apply_tint
from atboffice.modules.spreadsheet.models.pivot_view import (
    PivotView,
    builtin_pivot_style,
    filter_button_size,
    pivot_header_button,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport


def _view(style: str, stripes: bool = False) -> PivotView:
    view = PivotView(
        name="P",
        r1=0,
        c1=0,
        r2=5,
        c2=2,
        first_data_row=1,
        style=builtin_pivot_style(style),
        show_row_stripes=stripes,
        filter_cells=[(0, 0)],
    )
    view.heading_cells[(1, 0)] = 0
    view.row_roles[4] = ("subtotal", 0)
    view.row_roles[5] = ("grand", 0)
    return view


@pytest.mark.parametrize("n", range(22, 29))
def test_light_22_to_28_have_no_shading_and_no_bold(n: int) -> None:
    view = _view(f"PivotStyleLight{n}")
    for r in range(6):
        for c in range(3):
            style = view.cell_style(r, c)
            assert style is not None and style.fill is None and not style.bold
            assert style.borders["r"].style == "thin"
            assert {b.style for b in style.borders.values()} == {"thin"}
    assert "b" in view.cell_style(0, 1).borders  # under the header
    assert "t" in view.cell_style(5, 1).borders  # over the grand total
    assert "t" not in view.cell_style(4, 1).borders


def test_light_24_text_is_the_dark_accent() -> None:
    accent2 = DEFAULT_THEME_COLORS[5]
    style = _view("PivotStyleLight24").cell_style(2, 1)
    assert style.font_color == apply_tint(accent2, -0.25)


@pytest.mark.parametrize("n", [16, 24])
def test_stripes_show_only_when_asked_for(n: int) -> None:
    plain, striped = _view(f"PivotStyleLight{n}"), _view(f"PivotStyleLight{n}", stripes=True)
    assert plain.cell_style(1, 1) is None or plain.cell_style(1, 1).fill is None
    assert striped.cell_style(1, 1).fill
    assert striped.cell_style(2, 1) is None or striped.cell_style(2, 1).fill is None


def test_light_16_shades_header_and_total_without_an_outline() -> None:
    view = _view("PivotStyleLight16")
    header, total = view.cell_style(0, 0), view.cell_style(5, 0)
    assert header.fill and header.bold and set(header.borders) == {"b"}
    assert total.fill and total.bold and set(total.borders) == {"t"}
    assert view.cell_style(2, 0) is None


def _grid(qtbot, text: str, buttons: bool) -> tuple[GridViewport, QImage]:
    sheet = SheetDataModel("P")
    sheet.set_cell(0, 0, CellData(value=text))
    view = _view("PivotStyleLight24")
    if not buttons:
        view.filter_cells = []
    sheet.pivot_views = [view]
    grid = GridViewport(model=sheet)
    grid.selection.select_cell(9, 5)
    qtbot.addWidget(grid)
    grid.resize(500, 300)
    img = QImage(grid.viewport().size(), QImage.Format.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    painter = QPainter(img)
    grid._render_paint_event(painter, None)
    painter.end()
    return grid, img


@pytest.mark.parametrize("buttons", [False, True])
def test_header_text_runs_on_only_without_a_button(qtbot, buttons: bool) -> None:
    long, img = _grid(qtbot, "W" * 40, buttons=buttons)
    _short, ref = _grid(qtbot, "W", buttons=buttons)
    b1 = long.cell_rect(0, 1).adjusted(2, 2, -2, -2)
    assert (img.copy(b1) == ref.copy(b1)) is buttons


def test_header_text_ends_before_the_filter_button(qtbot) -> None:
    grid, img = _grid(qtbot, "W" * 40, buttons=True)
    _g, ref = _grid(qtbot, "W", buttons=True)
    a1 = grid.cell_rect(0, 0)
    button = a1.adjusted(a1.width() - filter_button_size(a1.height()), 2, -2, -2)
    assert img.copy(button) == ref.copy(button)


def test_header_button_lookup() -> None:
    sheet = SheetDataModel("P")
    sheet.pivot_views = [_view("PivotStyleLight16")]
    assert pivot_header_button(sheet, 0, 0) is True
    assert pivot_header_button(sheet, 0, 1) is False
    assert pivot_header_button(sheet, 1, 0) is None
    assert pivot_header_button(sheet, 9, 9) is None
