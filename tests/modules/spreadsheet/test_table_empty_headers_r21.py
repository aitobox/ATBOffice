# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1339: a table heading whose cell is empty shows the name of its column, as in Excel."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.core.i18n import get_i18n_manager, load_locale
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel, Table, TableColumn
from atboffice.modules.spreadsheet.tools.tables import blank_heading
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

EMPTY = (
    Path(__file__).parents[2] / "docs/excel/craft/libreoffice__35d821135eaa__TableEmptyHeaders.xlsx"
)


@pytest.fixture(autouse=True)
def _locale():
    before = get_i18n_manager().current_locale
    yield
    load_locale(before)


def _painted(view: GridViewport) -> list[tuple[str, QRectF]]:
    texts: list[tuple[str, QRectF]] = []

    class Log(QPainter):
        def drawText(self, *args) -> None:  # noqa: N802 - Qt's name
            if isinstance(args[0], (QRect, QRectF)):
                texts.append((args[2], QRectF(args[0])))
            super().drawText(*args)

    image = QImage(500, 200, QImage.Format.Format_RGB32)
    painter = Log(image)
    view.paint_print_region(painter, 0, 3, 0, 3)
    painter.end()
    return texts


def _sheet(*names: str, **more) -> SheetDataModel:
    sheet = SheetDataModel(name="S")
    columns = [TableColumn(id=i, name=name) for i, name in enumerate(names, start=1)]
    sheet.tables.append(
        Table(id=1, name="T", r1=1, c1=1, r2=3, c2=len(names), columns=columns, **more)
    )
    return sheet


@pytest.mark.parametrize(("locale", "word"), [("zh-CN", "列"), ("en", "Column")])
def test_the_file_shows_its_headings(qapp, qtbot, locale, word) -> None:
    load_locale(locale)
    (sheet,) = read_xlsx(EMPTY).sheets
    view = GridViewport(sheet)
    qtbot.addWidget(view)
    assert [text for text, _r in _painted(view)] == [f"{word}1", f"{word}2"]
    assert sheet.is_empty(0, 0) and sheet.is_empty(0, 1)  # only shown, not entered
    assert not sheet.dirty


def test_saving_leaves_the_table_and_its_cells_alone(tmp_path) -> None:
    out = tmp_path / "out.xlsx"
    book = read_xlsx(EMPTY)
    write_xlsx(book, out)
    with zipfile.ZipFile(EMPTY) as old, zipfile.ZipFile(out) as new:
        assert set(old.namelist()) <= set(new.namelist())
        part = "xl/tables/table1.xml"
        assert new.read(part) == old.read(part)
    (sheet,) = read_xlsx(out).sheets
    assert sheet.is_empty(0, 0) and sheet.is_empty(0, 1)


def test_only_empty_cells_of_a_heading_row_get_a_name() -> None:
    load_locale("zh-CN")
    sheet = _sheet("Column1", "Total", "Column 3")
    sheet.set_cell_value(1, 2, "Mine")
    assert [blank_heading(sheet, 1, c) for c in range(5)] == ["", "列1", "", "Column 3", ""]
    assert blank_heading(sheet, 2, 1) == ""  # data
    sheet.set_cell_value(1, 1, 0)
    assert blank_heading(sheet, 1, 1) == ""  # 0 is a value
    assert blank_heading(_sheet("Column1", header_row_count=0), 1, 1) == ""
    assert blank_heading(SheetDataModel(name="S"), 1, 1) == ""


def test_text_beside_the_table_does_not_run_into_a_heading(qapp, qtbot) -> None:
    sheet = _sheet("Name")
    view = GridViewport(sheet)
    qtbot.addWidget(view)
    assert view.calculate_spill_bounds(1, 0, 500.0, 64, "left") == (0, 0)
    assert view.calculate_spill_bounds(2, 0, 500.0, 64, "left")[1] > 0
