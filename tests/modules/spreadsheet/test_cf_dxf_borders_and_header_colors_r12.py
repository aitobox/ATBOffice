# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Borders of conditional formats, and colours of headers and footers (#1131)."""

from __future__ import annotations

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.dialogs.conditional_format_dialog import (
    ConditionRow,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.conditional_format import (
    CF_BORDERS,
    CFRule,
    ConditionalFormat,
    evaluate_cf_for_cell,
)
from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle, SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.printing.header_footer import expand, expand_runs
from atboffice.modules.spreadsheet.printing.header_footer_paint import draw_section
from atboffice.modules.spreadsheet.printing.render import _paint_header_footer
from atboffice.modules.spreadsheet.printing.setup import get_print_setup
from atboffice.modules.spreadsheet.view import SpreadsheetView

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/openxml-sdk__7c8af01fc362__Styles.xlsx"
ACCENT = "#B83D68"  # theme colour 4 of the workbook


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(BytesIO(data)) as package:
        return package.read(name).decode()


def _colors(image: QImage, box: QRect) -> set[str]:
    box = box.intersected(image.rect())
    return {
        QColor(image.pixel(x, y)).name().upper()
        for x in range(box.left(), box.right() + 1)
        for y in range(box.top(), box.bottom() + 1)
    }


def _border(sheet: SheetDataModel, r: int, c: int) -> list[BorderStyle | None]:
    result = evaluate_cf_for_cell(sheet, r, c)
    return [getattr(result, side) if result else None for side in CF_BORDERS]


# -- borders of conditional formats --------------------------------------------------------


def test_the_borders_of_a_rule_apply_where_it_matches() -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    assert _border(sheet, 0, 9) == [None] * 4  # J1 is 1, not between 2 and 3
    for row in (1, 2):
        assert [(b.style, b.color) for b in _border(sheet, row, 9)] == [("thin", ACCENT)] * 4


def test_the_first_rule_with_a_side_wins() -> None:
    red, blue = BorderStyle("thin", "#FF0000"), BorderStyle("thin", "#0000FF")
    sheet = SheetDataModel()
    sheet.set_cell_value(0, 0, 5)
    rules = [
        CFRule(operator="equal", formula=["5"], priority=2, border_top=blue, border_left=blue),
        CFRule(operator="equal", formula=["5"], priority=1, border_top=red),
    ]
    sheet.add_conditional_format(ConditionalFormat("A1", [(0, 0, 0, 0)], rules))
    result = evaluate_cf_for_cell(sheet, 0, 0)
    assert (result.border_top, result.border_left, result.border_right) == (red, blue, None)


@pytest.mark.parametrize("value", [5, None])
def test_the_grid_draws_the_borders(qtbot, value: int | None) -> None:
    sheet = SheetDataModel()
    if value is not None:
        sheet.set_cell_value(1, 1, value)
        sheet.get_cell(1, 1).border_top = BorderStyle("thin", "#00FF00")
    side = BorderStyle("thin", "#FF0000")
    rule = CFRule(type="expression", formula=["TRUE"], **dict.fromkeys(CF_BORDERS, side))
    sheet.add_conditional_format(ConditionalFormat("B2", [(1, 1, 1, 1)], [rule]))
    view = SpreadsheetView(WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(500, 300)
    view.show()
    grid = view.grid
    geo = grid.geometry_mapper
    left, top = grid.row_header_width + geo.col_pos(1), grid.col_header_height + geo.row_pos(1)
    width, height = geo.col_size(1), geo.row_size(1)
    image = grid.viewport().grab().toImage()
    for box in (
        QRect(left + 10, top, 5, 1),
        QRect(left + 10, top + height, 5, 1),
        QRect(left, top + 5, 1, 5),
        QRect(left + width, top + 5, 1, 5),
    ):
        assert _colors(image, box) == {"#FF0000"}


def test_an_edited_rule_keeps_its_borders(qtbot) -> None:
    source = FIXTURE.read_bytes()
    workbook = read_xlsx(source)
    sheet = workbook.sheets[0]
    cf = next(cf for cf in sheet.conditional_formats if cf.sqref == "J1:J3")
    row = ConditionRow(0)
    qtbot.addWidget(row)
    row.load_rule(cf.rules[0])
    cf.rules[0] = row.to_rule(cf.rules[0].priority)
    sheet.extra["cf_dirty"] = True
    saved = write_xlsx(workbook, None, source)
    again = read_xlsx(saved).sheets[0]
    assert [(b.style, b.color) for b in _border(again, 1, 9)] == [("thin", ACCENT)] * 4
    assert '<left style="thin"><color theme="4"/></left>' in _part(saved, "xl/styles.xml")


def test_an_edit_elsewhere_leaves_formats_and_header_alone() -> None:
    source = FIXTURE.read_bytes()
    workbook = read_xlsx(source)
    workbook.sheets[0].set_cell_value(0, 25, "edited")
    saved = write_xlsx(workbook, None, source)
    for name, pattern in (
        ("xl/styles.xml", r"<dxfs.*</dxfs>"),
        ("xl/worksheets/sheet1.xml", r"<oddHeader.*</oddHeader>"),
        ("xl/worksheets/sheet1.xml", r"<conditionalFormatting.*</conditionalFormatting>"),
    ):
        before, after = (re.search(pattern, _part(d, name), re.S) for d in (source, saved))
        assert before and after
        assert before[0].replace("\r\n", "\n") == after[0]  # XML reads both the same


# -- colours of headers and footers --------------------------------------------------------


def test_colour_codes_split_a_section_into_runs() -> None:
    theme = ["#FFFFFF", "#000000", "#EEEEEE", "#111111", "#B83D68", "#AC66BB"]
    section = 'a&K05+000b&&z&"Arial,Bold"&12 c&KFF0000&P/&N&K04+000'
    runs = expand_runs(section, 2, 9, theme_colors=theme)
    assert [(run.text, run.color) for run in runs] == [
        ("a", None),
        ("b&z", "#AC66BB"),
        (" c", "#AC66BB"),  # in a font of its own (#1154)
        ("2/9", "#FF0000"),
    ]
    joined = "".join(run.text for run in runs)
    assert joined == expand(section, 2, 9)


def test_tints_are_hundredths() -> None:
    theme = ["#FFFFFF", "#000000"]
    (half,) = expand_runs("&K01+050x", 1, 1, theme_colors=theme)
    assert half.text == "x" and half.color in ("#808080", "#7F7F7F")
    assert expand_runs("&K00-100x", 1, 1, theme_colors=theme)[0].color == "#000000"
    assert expand_runs("&K99+000x", 1, 1)[0][0] == "x"  # no such theme colour


def _canvas() -> QImage:
    image = QImage(600, 80, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    return image


def test_pieces_of_one_line_have_their_own_colours(qapp) -> None:
    image = _canvas()
    painter = QPainter(image)
    runs = [("\u2588\u2588", "#FF0000"), ("\u2588\u2588\n\u2588", None)]
    right = Qt.AlignmentFlag.AlignRight
    draw_section(painter, QRectF(0, 0, 600, 80), right, runs, QColor("#0000FF"))
    painter.end()
    columns = {
        color: [x for x in range(600) if color in _colors(image, QRect(x, 0, 1, 80))]
        for color in ("#FF0000", "#0000FF")
    }
    assert columns["#FF0000"] and columns["#0000FF"]
    assert max(columns["#FF0000"]) <= min(columns["#0000FF"]) + 1
    assert max(columns["#0000FF"]) > 590


@pytest.mark.parametrize("black_white", [False, True])
def test_printed_headers_have_the_colours_of_the_file(qapp, black_white: bool) -> None:
    workbook = read_xlsx(FIXTURE)
    setup = get_print_setup(workbook.sheets[0])
    setup.black_white = black_white
    image = QImage(1800, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    painter.scale(3, 3)
    _paint_header_footer(painter, setup, 600, 800, 1, 1, "Sheet1", "", "", workbook.theme_colors)
    painter.end()
    seen = _colors(image, image.rect())
    assert (ACCENT in seen) is not black_white
    assert (workbook.theme_colors[5].upper() in seen) is not black_white
    assert ("#000000" in seen) is black_white


def test_page_layout_view_shows_the_colours(qtbot) -> None:
    workbook = read_xlsx(FIXTURE)
    view = SpreadsheetView(workbook)
    qtbot.addWidget(view)
    view.resize(1300, 700)
    view.show()
    assert view.grid._view_mode == "page_layout"
    image = view.grid.viewport().grab().toImage()
    seen = _colors(image, QRect(0, 0, 700, 130))
    assert workbook.theme_colors[5].upper() in seen
