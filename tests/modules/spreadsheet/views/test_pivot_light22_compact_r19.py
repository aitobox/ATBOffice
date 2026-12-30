# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1290: a compact PivotTable in PivotStyleLight22 has bold labels in a grey grid."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from atboffice.modules.spreadsheet.io.xlsx_pivot_view import parse_pivot_view
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.pivot_view import PivotView, builtin_pivot_style
from atboffice.modules.spreadsheet.view import SpreadsheetView

CRAFT = Path(__file__).parents[3] / "docs/excel/craft"
COMPACT = CRAFT / "libreoffice__3b0d141fdf16__Pivot2_Row_Compact.xlsx"
SUBTOTALS = CRAFT / "libreoffice__35ff2246e844__Pivot2_Row_Grand_Subtotals.xlsx"
GREY = "#808080"


def _view(path: Path) -> PivotView:
    (view,) = read_xlsx(path).sheets[1].pivot_views
    return view


def _definition(attrs: str = "", style: str = "PivotStyleLight22", fields: str = "0") -> bytes:
    rows = "".join(f'<field x="{x}"/>' for x in fields.split(","))
    return (
        '<pivotTableDefinition xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<location ref="B2:D5" firstHeaderRow="1" firstDataRow="1" firstDataCol="1"/>'
        f'<pivotFields count="1"><pivotField axis="axisRow" {attrs}/></pivotFields>'
        f'<rowFields count="1">{rows}</rowFields>'
        f'<pivotTableStyleInfo name="{style}" showRowHeaders="1" showColHeaders="1"/>'
        "</pivotTableDefinition>"
    ).encode()


def test_headers_and_row_labels_are_bold_in_a_grey_grid() -> None:
    view = _view(COMPACT)
    for r in range(2, 11):
        for c in (0, 1):
            style = view.cell_style(r, c)
            assert style is not None
            assert bool(style.bold) is (r == 2 or c == 0), (r, c)
            assert {"b", "r"} <= set(style.borders)
            assert {(b.style, b.color) for b in style.borders.values()} == {("thin", GREY)}
    # the stripes stay: every other data row, from the first one
    assert [bool(view.cell_style(r, 1).fill) for r in range(3, 11)] == [True, False] * 4


def test_the_grid_and_the_bold_text_are_painted(qtbot) -> None:
    view = SpreadsheetView(workbook=read_xlsx(COMPACT))
    qtbot.addWidget(view)
    view.set_active_sheet_index(1)
    view.resize(500, 400)
    view.show()
    qtbot.waitExposed(view)
    grid = view.grid
    img: QImage = grid.viewport().grab().toImage()
    ratio = img.devicePixelRatio() or 1.0
    for r in range(3, 11):
        cell = grid.device_cell_rect(r, 1)
        x = int((cell.left() + 20) * ratio)
        near = {
            img.pixelColor(x, int(y * ratio)).name()
            for y in range(cell.bottom() - 1, cell.bottom() + 3)
        }
        assert GREY in near and "#000000" not in near, r


def test_showing_no_row_headers_leaves_the_labels_plain() -> None:
    view = _view(COMPACT)
    view.show_row_headers = False
    assert view.cell_style(2, 0).bold and not view.cell_style(4, 0).bold


def test_a_moved_report_keeps_its_bold_labels() -> None:
    moved = _view(COMPACT).moved(3, 2)
    assert moved.cell_style(8, 2).bold and not moved.cell_style(8, 3).bold


def test_the_subtotals_sample_stays_without_bold() -> None:
    view = _view(SUBTOTALS)
    cells = [(r, c) for r in range(view.r1, view.r2 + 1) for c in range(view.c1, view.c2 + 1)]
    assert not any(view.cell_style(*cell).bold for cell in cells)
    assert all(b.color != GREY for cell in cells for b in view.cell_style(*cell).borders.values())


@pytest.mark.parametrize(
    ("attrs", "fields", "bold"),
    [("", "0", True), ('compact="0"', "0", False), ('outline="0"', "0", False), ("", "-2", False)],
)
def test_only_the_compact_form_is_bold(attrs: str, fields: str, bold: bool) -> None:
    view = parse_pivot_view(_definition(attrs, fields=fields))
    assert view is not None and bool(view.cell_style(3, 1).bold) is bold


@pytest.mark.parametrize("n", [n for n in range(1, 29) if n != 22])
def test_the_other_light_styles_do_not_depend_on_the_form(n: int) -> None:
    name = f"PivotStyleLight{n}"
    assert builtin_pivot_style(name, compact=True) == builtin_pivot_style(name)
