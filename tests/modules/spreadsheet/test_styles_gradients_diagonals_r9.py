# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Gradient and hatched fills, diagonal borders, rich text and header codes (#1056)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.dialogs.pattern_defs import (
    PATTERNS,
    SHEET_PATTERNS,
    create_pattern_pixmap,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle, CellData, FormatDelta
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.printing import header_footer
from atboffice.modules.spreadsheet.printing.setup import get_print_setup, set_print_setup
from atboffice.modules.spreadsheet.view import SpreadsheetView

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/openxml-sdk__0e3494804149__Styles.xlsx"
D1, D2, D3, D4, A8 = (0, 3), (1, 3), (2, 3), (3, 3), (7, 0)
ACCENT = "#B83D68"


@pytest.fixture
def book():
    return read_xlsx(FIXTURE)


def _styles(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read("xl/styles.xml").decode()


def _cell_image(qtbot, book, cell) -> QImage:
    """What the grid paints in ``cell``: its fill and borders."""
    view = SpreadsheetView(workbook=book)
    qtbot.addWidget(view)
    grid = view.grid
    image = QImage(80, 40, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    rect = QRect(0, 0, 80, 40)
    data = book.sheets[0].get_cell(*cell)
    grid._paint_cell_item_fill(painter, *cell, data, None, rect, None, 0, 9, 0, 9, 0, 0)
    grid._paint_cell_item_borders(painter, data, None, rect)
    painter.end()
    return image


# ---------------------------------------------------------------- reading and painting


def test_gradients_are_read(book) -> None:
    sheet = book.sheets[0]
    gradient = sheet.get_cell(*D1).active_gradient()
    assert gradient["type"] == "linear" and gradient["degree"] == 90
    assert [(p, c.upper()) for p, c, _s in gradient["stops"]] == [(0, "#FFFFFF"), (1, ACCENT)]
    assert sheet.get_cell(*A8).active_gradient() is not None


def test_gradient_runs_down_the_cell(qtbot, book) -> None:
    image = _cell_image(qtbot, book, D1)
    top, middle, bottom = (image.pixelColor(40, y) for y in (1, 20, 38))
    assert top.green() > 240 and top.green() > middle.green() > bottom.green()
    assert abs(bottom.red() - 0xB8) < 12
    assert image.pixelColor(2, 20) == image.pixelColor(77, 20)


def test_light_grid_is_painted(qtbot, book) -> None:
    image = _cell_image(qtbot, book, D2)
    colours = {image.pixelColor(x, y).name() for x in range(8) for y in range(8)}
    assert colours == {"#ffffff", ACCENT.lower()}


def test_diagonals_cross_the_cell(qtbot, book) -> None:
    cell = book.sheets[0].get_cell(*D3)
    assert cell.border_diag_up.style == cell.border_diag_down.style == "thick"
    image = _cell_image(qtbot, book, D3)
    for x, y in ((20, 10), (60, 30), (20, 30), (60, 10)):
        assert image.pixelColor(x, y).name() == ACCENT.lower()
    assert image.pixelColor(40, 8).name() == "#ffffff"


def test_diagonals_need_no_other_border(qtbot) -> None:
    book = WorkbookModel()
    cell = CellData(border_diag_up=None)
    cell.border_diag_down = BorderStyle(style="medium", color="#FF0000")
    book.sheets[0].set_cell(0, 0, cell)
    image = _cell_image(qtbot, book, (0, 0))
    assert image.pixelColor(40, 20).name() == "#ff0000"
    assert image.pixelColor(20, 30).name() == "#ffffff"


def test_path_gradient_starts_at_its_inner_rectangle(qtbot) -> None:
    book = WorkbookModel()
    cell = CellData(pattern="gradient")
    cell.gradient = {
        "type": "path",
        "degree": 0.0,
        **dict.fromkeys(("left", "right", "top", "bottom"), 0.5),
        "stops": [(0.0, "#FFFFFF", None), (1.0, "#0000FF", None)],
    }
    book.sheets[0].set_cell(0, 0, cell)
    image = _cell_image(qtbot, book, (0, 0))
    assert image.pixelColor(40, 20).red() > 230 > 60 > image.pixelColor(1, 1).red()


@pytest.mark.parametrize("name", [*SHEET_PATTERNS, "lightTrellis"])
def test_every_file_pattern_has_a_bitmap(qtbot, name) -> None:
    image = create_pattern_pixmap(name, "#000000", "#FFFFFF", (8, 8)).toImage()
    colours = {image.pixelColor(x, y).name() for x in range(8) for y in range(8)}
    assert colours == {"#000000", "#ffffff"}
    assert SHEET_PATTERNS.get(name, "pct5") in PATTERNS


# ---------------------------------------------------------------- saving


def test_edited_cell_keeps_gradient_and_diagonals(book, tmp_path) -> None:
    sheet = book.sheets[0]
    for cell in (D1, D2, D3):
        sheet.get_cell(*cell).italic = True
    sheet.dirty = True
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    styles = _styles(out)
    assert styles.count("<gradientFill") == 3
    assert re.search(r'<border diagonalUp="1" diagonalDown="1">(?:(?!</border>).)*thick', styles)

    before, after = book.sheets[0], read_xlsx(out).sheets[0]
    for cell in (D1, D2, D3, D4, A8):
        a, b = before.get_cell(*cell), after.get_cell(*cell)
        assert a.active_gradient() == b.active_gradient()
        assert (a.pattern, a.pattern_color) == (b.pattern, b.pattern_color)
        assert a.border_diag_up == b.border_diag_up and a.border_diag_down == b.border_diag_down


def test_new_fill_replaces_the_gradient(book, tmp_path) -> None:
    sheet = book.sheets[0]
    sheet.apply_format_delta(*D1, FormatDelta(bg_color="#00FF00"))
    sheet.apply_format_delta(*A8, FormatDelta(clear_fill=True))
    sheet.dirty = True
    assert sheet.get_cell(*D1).active_gradient() is None
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    after = read_xlsx(out).sheets[0]
    assert after.get_cell(*D1).bg_color == "#00FF00"
    assert after.get_cell(*D1).pattern == "solid"
    assert after.get_cell(*A8) is None or after.get_cell(*A8).pattern is None


def test_rich_text_properties_are_in_excels_order(book, tmp_path) -> None:
    book.sheets[0].set_cell_value(20, 0, "x")
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    with zipfile.ZipFile(out) as z:
        strings = z.read("xl/sharedStrings.xml").decode()
    order = ["b", "i", "strike", "u", "vertAlign", "sz", "color", "rFont"]
    runs = re.findall(r"<rPr>(.*?)</rPr>", strings)
    assert len(runs) >= 4
    for run in runs:
        places = [order.index(tag) for tag in re.findall(r"<(\w+)", run)]
        assert places == sorted(places)
    cell = read_xlsx(out).sheets[0].get_cell(2, 0)
    text = next(r for r in cell.rich_runs if r.text == "Te")
    assert text.bold and text.italic and text.underline and text.fg_color == ACCENT


# ---------------------------------------------------------------- headers


@pytest.mark.parametrize(
    ("section", "shown"),
    [
        ('&"+,Regular"&K05+000Heading', "Heading"),
        ("&K04-249Body", "Body"),
        ("&KFF0000Red", "Red"),
        ("&Bfacade", "facade"),
        ("&12&KFF00001st", "1st"),
    ],
)
def test_colour_codes_are_not_shown(section, shown) -> None:
    assert header_footer.expand(section, 1, 1) == shown


def test_header_with_a_trailing_line_break_is_not_cut(qtbot) -> None:
    def top_margin(header: str) -> QImage:
        book = WorkbookModel()
        book.sheets[0].set_cell_value(0, 0, "x")
        setup = get_print_setup(book.sheets[0])
        setup.header = header
        set_print_setup(book.sheets[0], setup)
        view = SpreadsheetView(workbook=book)
        qtbot.addWidget(view)
        view.resize(1200, 600)
        view.show()
        qtbot.waitExposed(view)
        view.set_view_mode("page_layout")
        return view.grid.viewport().grab(QRect(0, 0, 1000, 120)).toImage()

    plain = top_margin("&LHeading")
    assert plain != top_margin("&L ")
    assert plain == top_margin("&LHeading\n")
