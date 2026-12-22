# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table and PivotTable details left from #749 (#771).

System short dates for built-in format 14, PivotStyleLight banding and
subheadings, sort arrows on filter buttons, the first header cell of a custom
table style, and the outline-only Light 8-14 table styles.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QLocale

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.color_utils import DEFAULT_THEME_COLORS
from atboffice.modules.spreadsheet.models.pivot_view import (
    PivotView,
    builtin_pivot_style,
)
from atboffice.modules.spreadsheet.models.sheet_model import (
    SheetDataModel,
    Table,
    TableStyleInfo,
)
from atboffice.modules.spreadsheet.models.table_style import (
    builtin_table_style,
    custom_table_style,
    table_style_at,
)
from atboffice.modules.spreadsheet.views import locale_dates

CORPUS = Path("tests/docs/excel/xlsx")
ACCENT1 = DEFAULT_THEME_COLORS[4]


# -- X-11: built-in short dates follow the system ---------------------------------------


@pytest.mark.parametrize(
    ("pattern", "code"),
    [
        ("M/d/yy", "m/d/yyyy"),
        ("dd/MM/yyyy", "dd/mm/yyyy"),
        ("d/M/yy", "d/m/yyyy"),
        ("yyyy/M/d", "yyyy/m/d"),
        ("dd.MM.yy", "dd.mm.yyyy"),
        ("dddd, d MMMM yyyy", None),
    ],
)
def test_qt_short_dates_become_excel_codes(pattern: str, code: str | None) -> None:
    assert locale_dates.excel_short_date(pattern) == code


def test_builtin_short_date_displays_in_the_system_format(monkeypatch) -> None:
    from atboffice.drawing.numfmt import format_value

    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_AU")))
    code = locale_dates.display_format("m/d/yyyy")
    assert code == "d/m/yyyy"
    # 2017-12-01 is serial 43070: Excel in Australia shows 1/12/2017 (tdf138089)
    assert format_value(43070, code).text == "1/12/2017"
    assert locale_dates.display_format("m/d/yyyy h:mm") == "d/m/yyyy h:mm"
    assert locale_dates.display_format("0.00") == "0.00"
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_US")))
    assert locale_dates.display_format("m/d/yyyy") == "m/d/yyyy"


# -- X-12: PivotStyleLight banding and subheadings -------------------------------------


def _outline_view(style: str = "PivotStyleLight2") -> PivotView:
    view = PivotView(
        name="P",
        r1=0,
        c1=0,
        r2=8,
        c2=3,
        first_data_row=2,
        style=builtin_pivot_style(style),
        show_row_stripes=True,
    )
    # outline form like RelationalPivotA4: levels 0, 1, 2, 3, 4 then a leaf
    for i, level in enumerate((0, 1, 2, 3, 4)):
        view.row_roles[2 + i] = ("heading", level)
    view.row_roles[8] = ("grand", 0)
    return view


def test_light_pivot_stripes_every_data_row_subheadings_included() -> None:
    view = _outline_view()
    pale = builtin_pivot_style("PivotStyleLight2").band1.fill
    assert view.cell_style(2, 3).fill == pale  # first data row (a heading) is striped
    assert view.cell_style(3, 3) is None or view.cell_style(3, 3).fill is None
    assert view.cell_style(4, 3).fill == pale


def test_light_pivot_subheadings_cycle_below_the_third_level() -> None:
    view = _outline_view()
    assert view.cell_style(2, 3).bold  # level 0: bold
    assert view.cell_style(3, 3).font_color == ACCENT1  # level 1: accent text
    level2 = view.cell_style(4, 3)
    assert level2.font_color is None and not level2.bold
    assert view.cell_style(5, 3).font_color == ACCENT1  # level 3 repeats level 1
    level4 = view.cell_style(6, 3)
    assert level4.font_color is None and not level4.bold  # level 4 repeats level 2


# -- X-12: sort arrows ---------------------------------------------------------------


def test_sort_state_is_read_for_the_filter_button() -> None:
    sheet = read_xlsx(CORPUS / "libreoffice__sortconditionref.xlsx").sheets[0]
    af = sheet.auto_filter
    assert af is not None
    assert af.sort_cols == {0: False}  # B2 ascending, the filter starts at B2


def test_sorted_column_button_shows_an_arrow(qtbot) -> None:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    sheet = read_xlsx(CORPUS / "libreoffice__sortconditionref.xlsx").sheets[0]
    view = SpreadsheetView(workbook=WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(700, 400)
    view.show()
    qtbot.waitExposed(view)
    grid = view.grid
    af = sheet.auto_filter
    img = grid.viewport().grab().toImage()
    dpr = img.devicePixelRatio()
    rect = grid.device_cell_rect(af.r1, af.c1)
    size = min(16, max(12, grid.geometry_mapper.row_size(af.r1) - 2))
    # the arrow's shaft runs down the right side of the button
    x = rect.right() - 5
    ys = range(rect.bottom() - size + 4, rect.bottom() - 4)
    dark = sum(1 for y in ys if img.pixelColor(int(x * dpr), int(y * dpr)).lightness() < 80)
    assert dark >= 4


# -- X-13: custom first header cell and Light 8-14 ---------------------------------------


def _table(style: str, **kw: bool) -> Table:
    return Table(
        id=1,
        name="T",
        r1=0,
        c1=0,
        r2=4,
        c2=2,
        style_info=TableStyleInfo(name=style, show_row_stripes=True, **kw),
        spec=builtin_table_style(style),
    )


def test_first_header_cell_of_a_custom_style_wins_over_the_header_row() -> None:
    styles = [
        {
            "name": "TestTableStyle",
            "elements": [
                {"type": "headerRow", "dxf_id": 0},
                {"type": "firstHeaderCell", "dxf_id": 1},
            ],
        }
    ]
    dxfs = [{"fg_color": "#FFFFFF", "bg_color": "#4F81BD"}, {"fg_color": "#FF0000"}]
    table = _table("TestTableStyle", show_first_column=True)
    table.spec = custom_table_style("TestTableStyle", styles, dxfs)
    sh = SheetDataModel("S")
    sh.tables.append(table)
    first = table_style_at(sh, 0, 0)
    assert first.font_color == "#FF0000" and first.fill == "#4F81BD"
    assert table_style_at(sh, 0, 1).font_color == "#FFFFFF"
    table.style_info.show_first_column = False
    assert table_style_at(sh, 0, 0).font_color == "#FFFFFF"


def test_light8_draws_only_the_outline_round_the_rows() -> None:
    sh = SheetDataModel("S")
    sh.tables.append(_table("TableStyleLight8"))
    inner = table_style_at(sh, 1, 1)  # first stripe, interior column
    assert inner is None or not ({"t", "b"} & set(inner.borders))
    assert {"l"} <= set(table_style_at(sh, 1, 0).borders)
