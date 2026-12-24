# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Column widths at the screen's scaling, slicer number formats and the first scroll (#904)."""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator

import pytest

from atboffice.drawing.numfmt import format_value
from atboffice.modules.spreadsheet.io.xlsx_reader import BUILTIN_NUMFMTS, read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_slicers import read_slicers
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import excel_units as units
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.modules.spreadsheet.views.object_layer import object_sheet_rect

CHART_BOOK = "tests/docs/excel/xlsx/openxml-sdk__NoExtDataB1.xlsx"


@pytest.fixture
def at_200(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(units, "_screen_scale", 2.0)
    yield


def test_widths_at_100_percent_are_unchanged() -> None:
    assert units.excel_mdw("Arial", 10) == 7
    assert units.excel_mdw("宋体", 11) == 8
    assert units.default_col_px(7, None, None) == 64


@pytest.mark.parametrize(
    ("font", "size", "mdw"),
    [
        ("Arial", 10, 7.5),
        ("Calibri", 11, 7.5),
        ("宋体", 11, 7.5),
        ("宋体", 12, 8),
        ("Verdana", 10, 8.5),
    ],
)
def test_digit_width_rounds_to_a_device_pixel(at_200, font: str, size: int, mdw: float) -> None:
    assert units.excel_mdw(font, size) == mdw


def test_default_columns_at_200_percent(at_200) -> None:
    assert units.default_col_px(7.5, None, None) == 68
    assert units.default_col_px(8.5, None, 10) == 92  # Verdana 10, baseColWidth 10
    assert units.chars_to_px(units.px_to_chars(68, 7.5), 7.5) == 68


def test_scale_is_bounded_and_can_be_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(units, "_screen_scale", 1.0)
    monkeypatch.setattr(units, "_scale_pinned", False)
    units.set_screen_scale(0)
    assert units.screen_scale() == 1.0
    units.set_screen_scale(2.0, pin=True)
    units.set_screen_scale(1.0)
    assert units.screen_scale() == 2.0


def test_chart_ends_before_column_l(at_200) -> None:
    sheet = read_xlsx(CHART_BOOK).sheets[0]
    chart = next(d for d in sheet.drawings if d.anchor_type.value == "oneCell")
    x, _y, w, _h = object_sheet_rect(chart, sheet.geometry)
    assert x + w <= sheet.geometry.col_pos(11)


def test_saving_keeps_the_width_text_of_the_file(at_200) -> None:
    def widths(data: bytes) -> list[str]:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("xl/worksheets/sheet1.xml").decode()
        return [
            w
            for lo, hi, w in re.findall(r'<col min="(\d+)" max="(\d+)" width="([^"]+)"', xml)
            for _ in range(int(lo), int(hi) + 1)
        ]

    with open(CHART_BOOK, "rb") as fh:
        before = widths(fh.read())
    wb = read_xlsx(CHART_BOOK)
    wb.sheets[0].set_cell_value(60, 0, 1)
    wb.sheets[0].geometry.set_col_width(2, 150)
    out = io.BytesIO()
    write_xlsx(wb, out)
    after = widths(out.getvalue())
    assert float(after[2]) == pytest.approx(20.0)
    assert [w for i, w in enumerate(after) if i != 2] == [w for i, w in enumerate(before) if i != 2]


def _slicer_items(shared: str, fmt: str) -> list[str]:
    parts = {
        "xl/workbook.xml": '<workbook xmlns:r="r"><pivotCaches>'
        '<pivotCache cacheId="1" r:id="rId1"/></pivotCaches></workbook>',
        "xl/styles.xml": '<styleSheet><numFmts><numFmt numFmtId="165" '
        'formatCode=".0\\ &quot;kg&quot;"/></numFmts></styleSheet>',
        "xl/pivotCache/d.xml": '<pivotCacheDefinition><cacheFields><cacheField name="Size" '
        f"{fmt}><sharedItems>{shared}</sharedItems></cacheField></cacheFields>"
        "</pivotCacheDefinition>",
        "xl/slicerCaches/c.xml": '<slicerCacheDefinition name="C" sourceName="Size"><data>'
        '<tabular pivotCacheId="1"><items><i x="1" s="1"/><i x="0" s="1"/></items></tabular>'
        "</data></slicerCacheDefinition>",
        "xl/slicers/s.xml": '<slicers><slicer name="S" cache="C"/></slicers>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, xml in parts.items():
            z.writestr(name, xml)
    with zipfile.ZipFile(buf) as z:
        found = read_slicers(
            z, ["xl/slicers/s.xml"], {"rId1": "xl/pivotCache/d.xml"}, None, BUILTIN_NUMFMTS
        )
    return [label for label, _on in found["S"].items]


def test_slicer_buttons_use_the_cache_field_format() -> None:
    numbers = '<n v="1"/><n v="0.2"/>'
    assert _slicer_items(numbers, 'numFmtId="165"') == [".2 kg", "1.0 kg"]
    assert _slicer_items(numbers, "") == ["0.2", "1"]
    assert _slicer_items(numbers, 'numFmtId="9"') == ["20%", "100%"]
    # text, blanks, booleans and unreadable numbers
    assert _slicer_items('<s v="x"/><m/>', 'numFmtId="165"') == ["(blank)", "x"]
    assert _slicer_items('<b v="1"/><n v="?"/>', 'numFmtId="165"') == ["?", "TRUE"]
    assert _slicer_items('<d v="2020-01-02T00:00:00"/><m/>', 'numFmtId="1"') == ["(blank)", "43832"]


@pytest.mark.parametrize(
    ("value", "code", "shown"),
    [
        (1, '.0 "kg"', "1.0 kg"),
        (0.2, ".0", ".2"),
        (0, ".0", ".0"),
        (-3.25, ".00", "-3.25"),
        (1234.5, ".0", "1234.5"),
        (12345, ".00E+00", ".12E+05"),
    ],
)
def test_format_without_a_whole_part_placeholder(value: float, code: str, shown: str) -> None:
    assert format_value(value, code).text == shown


def test_first_scroll_stops_at_a_whole_row(qtbot) -> None:
    sheet = SheetDataModel("S")
    sheet.view_state.active_cell = "S42"
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(700, 507)
    grid.show()
    qtbot.waitExposed(grid)
    grid.grab()
    top = grid.verticalScrollBar().value()
    left = grid.horizontalScrollBar().value()
    geo = grid.geometry_mapper
    assert top > 0 and top == geo.row_pos(geo.find_row_at(top))
    assert left > 0 and left == geo.col_pos(geo.find_col_at(left))
    cell = grid.cell_rect(41, 18)
    assert cell.bottom() <= grid.viewport().height() and cell.right() <= grid.viewport().width()
