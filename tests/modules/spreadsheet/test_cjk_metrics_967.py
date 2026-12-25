# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Digit widths and automatic rows measured in Excel 2010 at 200% (#967, #969)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import _grow_stored_rows, read_xlsx
from atboffice.modules.spreadsheet.models import excel_units as units
from atboffice.modules.spreadsheet.models.row_heights import height_attrs, record_stored
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel

CHART_BOOK = Path(__file__).parents[2] / "docs/excel/xlsx/openxml-sdk__NoExtDataB1.xlsx"
YAHEI = "微软雅黑"


@pytest.fixture
def at_200(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(units, "_screen_scale", 2.0)


@pytest.mark.parametrize("face", ["等线", "DengXian"])
def test_dengxian_columns_at_200_percent(at_200, face: str) -> None:
    mdw = units.excel_mdw(face, 11)
    assert mdw == 7.5
    assert units.width_to_px(8.5, mdw) == 64  # 63.5 in the capture
    assert units.default_col_px(mdw, 9, None) == 68


@pytest.mark.parametrize("face", [YAHEI, "Microsoft YaHei"])
def test_yahei_digits_keep_their_width_at_11pt(at_200, face: str) -> None:
    assert units.excel_mdw(face, 11) == 8


def test_simsun_columns_stay_as_measured(at_200) -> None:
    mdw = units.excel_mdw("宋体", 11)
    assert (mdw, units.width_to_px(27.125, mdw), units.default_col_px(mdw, 9, None)) == (
        7.5,
        203,
        68,
    )


@pytest.mark.parametrize("face", ["等线", YAHEI, "宋体"])
def test_widths_at_100_percent_are_unchanged(face: str) -> None:
    assert units.excel_mdw(face, 11) == 8


def _row(text: str, *cells: CellData, fixed: bool = False) -> SheetDataModel:
    sheet = SheetDataModel()
    px = round(float(text) / 0.75)
    for c, cell in enumerate(cells):
        sheet.set_cell(0, c, cell)
    sheet.geometry.set_row_height(0, px)
    record_stored(sheet, 0, px, text, fixed=fixed)
    _grow_stored_rows(sheet)
    return sheet


def _cell(face: str = YAHEI, size: float = 11, **kwargs) -> CellData:
    return CellData(value="x", font_family=face, font_size=size, **kwargs)


@pytest.mark.parametrize("text", ["16.5", "17.25"])
def test_automatic_yahei_rows_are_shorter_and_saved_as_they_were(at_200, text: str) -> None:
    sheet = _row(text, _cell(), _cell("宋体"))
    assert sheet.geometry.row_size(0) == 20
    assert height_attrs(sheet, 0) == f' ht="{text}"'


def test_other_rows_keep_their_height(at_200) -> None:
    assert _row("16.5", _cell(), fixed=True).geometry.row_size(0) == 22
    assert _row("30", _cell()).geometry.row_size(0) == 40
    assert _row("16.5", _cell("宋体")).geometry.row_size(0) == 22
    assert _row("16.5", _cell(), _cell("Arial", 14)).geometry.row_size(0) == 22
    assert _row("16.5", _cell(), _cell(wrap_text=True)).geometry.row_size(0) == 22


def test_rows_at_100_percent_keep_their_height() -> None:
    assert _row("16.5", _cell()).geometry.row_size(0) == 22


def test_rows_of_the_chart_book_line_up_with_its_chart(at_200) -> None:
    geo = read_xlsx(CHART_BOOK.read_bytes()).sheets[0].geometry
    assert {geo.row_size(r) for r in range(28)} == {19}
    # The chart: 400px from the top of row 7, so it ends in row 28 as in Excel.
    assert geo.find_row_at(geo.row_pos(6) + 400) == 27
