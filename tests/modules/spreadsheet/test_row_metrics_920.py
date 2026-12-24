# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Gridline colour, row heights and header height measured in Excel 2010 captures (#920)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import excel_units
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.ui.styles.luna_2003 import THEME_KEYS, theme_tokens


@pytest.fixture
def at_200(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(excel_units, "_screen_scale", 2.0)


def _book(size: float, sheet_format: str, rows: str) -> bytes:
    """A workbook whose default font is 宋体 ``size``, with these rows in its sheet."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(WorkbookModel()))) as source:
        with zipfile.ZipFile(out, "w") as target:
            for name in source.namelist():
                text = source.read(name).decode()
                if name == "xl/worksheets/sheet1.xml":
                    text = re.sub(r"<sheetFormatPr[^>]*/>", sheet_format, text)
                    text = re.sub(
                        r"<sheetData\s*/>|<sheetData>.*?</sheetData>",
                        f"<sheetData>{rows}</sheetData>",
                        text,
                        flags=re.DOTALL,
                    )
                    assert sheet_format in text and rows in text
                elif name == "xl/styles.xml":
                    fonts = "".join(
                        f'<font><sz val="{sz}"/><name val="宋体"/></font>' for sz in (size, 12)
                    )
                    text = re.sub(
                        r"<fonts.*?</fonts>",
                        f'<fonts count="2">{fonts}</fonts>',
                        text,
                        flags=re.DOTALL,
                    )
                    xf = '<xf numFmtId="0" fontId="%d" fillId="0" borderId="0" applyFont="1"/>'
                    text = re.sub(
                        r"<cellXfs.*?</cellXfs>",
                        f'<cellXfs count="2">{xf % 0}{xf % 1}</cellXfs>',
                        text,
                        flags=re.DOTALL,
                    )
                target.writestr(name, text.encode())
    return out.getvalue()


ROWS = (
    '<row r="1" ht="14.25"><c r="A1" s="1"><v>1</v></c></row>'  # 宋体 12, automatic
    '<row r="2" ht="14.25" customHeight="1"><c r="A2" s="1"><v>1</v></c></row>'  # fixed
    '<row r="3" ht="14.25"><c r="A3"><v>1</v></c></row>'  # not the height of 宋体 11
    '<row r="4" ht="30"><c r="A4" s="1"><v>1</v></c></row>'  # taller for another reason
    '<row r="5"><c r="A5"><v>1</v></c></row>'
)


def _heights(data: bytes) -> list[int]:
    geo = read_xlsx(io.BytesIO(data)).sheets[0].geometry
    return [geo.row_size(r) for r in range(5)]


def test_automatic_rows_are_measured_for_the_screen(at_200) -> None:
    data = _book(11, '<sheetFormatPr defaultRowHeight="13.5"/>', ROWS)
    assert _heights(data) == [21, 19, 19, 40, 18]


def test_rows_at_100_percent_keep_the_stored_heights() -> None:
    data = _book(11, '<sheetFormatPr defaultRowHeight="13.5"/>', ROWS)
    assert _heights(data) == [19, 19, 19, 40, 18]


def test_a_measured_row_is_saved_with_the_height_of_the_file(at_200) -> None:
    data = _book(11, '<sheetFormatPr defaultRowHeight="13.5"/>', ROWS)
    workbook = read_xlsx(io.BytesIO(data))
    workbook.sheets[0].set_cell_value(8, 0, 1)
    with zipfile.ZipFile(io.BytesIO(write_xlsx(workbook, None, source_opc=data))) as package:
        xml = package.read("xl/worksheets/sheet1.xml").decode()
    first = re.search(r'<row r="1"[^>]*>', xml)[0]
    assert 'ht="14.25"' in first and "customHeight" not in first


@pytest.mark.parametrize(("scale", "height"), [(1.0, 19), (2.0, 21)])
def test_zero_height_sheet_rows_follow_the_default_font(
    qtbot, monkeypatch: pytest.MonkeyPatch, scale: float, height: int
) -> None:
    monkeypatch.setattr(excel_units, "_screen_scale", scale)
    rows = '<row r="1"><c r="A1" s="1"/></row><row r="2"><c r="A2"><v>1</v></c></row>'
    data = _book(12, '<sheetFormatPr defaultRowHeight="14.25" zeroHeight="1"/>', rows)
    grid = GridViewport(model=read_xlsx(io.BytesIO(data)).sheets[0])
    qtbot.addWidget(grid)
    grid.update_header_dimensions()
    assert [grid.geometry_mapper.row_size(r) for r in range(3)] == [height, height, 0]
    assert grid.col_header_height == height


def test_fixed_default_row_height_does_not_stretch_the_column_header(qtbot) -> None:
    rows = '<row r="1"><c r="A1"><v>1</v></c></row>'
    data = _book(11, '<sheetFormatPr defaultRowHeight="30" customHeight="1"/>', rows)
    grid = GridViewport(model=read_xlsx(io.BytesIO(data)).sheets[0])
    qtbot.addWidget(grid)
    grid.update_header_dimensions()
    assert grid.geometry_mapper.default_row_height == 40
    assert grid.col_header_height == 18


@pytest.mark.parametrize("theme", THEME_KEYS)
def test_gridlines_are_a_light_neutral_token_in_every_theme(theme: str) -> None:
    color = QColor(theme_tokens(theme).gridline)
    channels = (color.red(), color.green(), color.blue())
    assert max(channels) - min(channels) <= 12
    assert 200 <= min(channels) and max(channels) < 235  # visible on white


def test_printed_gridlines_stay_darker(qtbot) -> None:
    sheet = SheetDataModel()
    sheet.set_cell(0, 0, CellData(value=1))
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(300, 200)
    tokens = theme_tokens()

    def colors(paint) -> set[str]:
        image = QImage(300, 200, QImage.Format.Format_RGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        paint(painter)
        painter.end()
        return {image.pixelColor(x, 150).name().upper() for x in range(100, 300)}

    screen = colors(lambda p: grid._render_paint_event(p, None))
    paper = colors(lambda p: grid.paint_print_region(p, 0, 9, 0, 4, gridlines=True))
    assert tokens.gridline in screen and tokens.print_gridline not in screen
    assert tokens.print_gridline in paper and tokens.gridline not in paper
