# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Fonts in headers and footers, and showRuler / showWhiteSpace (#1154)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.printing.header_footer import (
    RunFont,
    TextRun,
    expand,
    expand_runs,
    split_sections,
)
from atboffice.modules.spreadsheet.printing.header_footer_paint import _font, draw_section
from atboffice.modules.spreadsheet.printing.render import _paint_header_footer
from atboffice.modules.spreadsheet.printing.setup import get_print_setup
from atboffice.modules.spreadsheet.view import SpreadsheetView

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
FONTS = CRAFT / "poi__03978ccf1b19__HeaderFooterComplexFormats.xlsx"
FLAGS = CRAFT / "libreoffice__3b43d29551b3__tdf134769.xlsx"
CENTER = Qt.AlignmentFlag.AlignHCenter


def _looks(section: str) -> dict[str, RunFont]:
    return {run.text.strip(): run.font for run in expand_runs(section, 1, 1)}


# -- reading the codes ---------------------------------------------------------------------


def test_the_header_and_footer_of_the_workbook() -> None:
    setup = get_print_setup(read_xlsx(FONTS).sheets[0])
    runs = {
        run.text: run
        for text in (setup.header, setup.footer)
        for run in expand_runs(split_sections(text)[1], 1, 1)
        if run.text.strip()
    }
    assert runs["Header "].font == RunFont()
    assert runs["Bold"].font == RunFont(bold=True)
    assert runs["RedUnderlined"].font == RunFont(underline="single")
    assert runs["RedUnderlined"].color == "#FF0000"
    assert runs["Bolditalics"].font == RunFont(bold=True, italic=True)
    assert runs["ArialBlue"].font == RunFont(family="Arial")
    assert runs["TahomaBoldGreen"].font == RunFont(family="Tahoma", bold=True)
    assert runs["TahomaBoldGreen"].color == "#00B050"


def test_every_code_is_a_switch() -> None:
    looks = _looks("a&Bb&Ic&B&Id&Ee&Uf&Ug&Sh&S&Xi&Yj&Yk")
    assert looks["a"] == looks["d"] == looks["g"] == looks["k"] == RunFont()
    assert looks["b"] == RunFont(bold=True)
    assert looks["c"] == RunFont(bold=True, italic=True)
    assert looks["e"] == RunFont(underline="double")
    assert looks["f"] == RunFont(underline="single")
    assert looks["h"] == RunFont(strike=True)
    assert looks["i"] == RunFont(script="super")
    assert looks["j"] == RunFont(script="sub")


def test_families_styles_and_sizes() -> None:
    looks = _looks('&"Arial,Bold Italic"&24big &"-,Regular"plain &8small &"Tahoma"face')
    assert looks["big"] == RunFont("Arial", 24, bold=True, italic=True)
    assert looks["plain"] == RunFont("", 24)
    assert looks["small"] == RunFont("", 8)
    assert looks["face"] == RunFont("Tahoma", 8)
    assert _looks('&"宋体,加粗"x')["x"] == RunFont("宋体", bold=True)
    assert _looks("&0x")["x"].size is None
    assert _looks("&&Bx") == {"&Bx": RunFont()}


def test_the_text_is_that_of_expand() -> None:
    section = '&"Arial,Bold"&14&KFF0000Page &P&"-,Regular" of &N&&&U&A&K'
    runs = expand_runs(section, 3, 7, "S")
    assert "".join(run.text for run in runs) == expand(section, 3, 7, "S") == "Page 3 of 7&S"


# -- painting ------------------------------------------------------------------------------


def _ink(image: QImage) -> QRect:
    """The box around everything that is not white."""
    dark = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).lightness() < 128
    ]
    assert dark
    xs, ys = [x for x, _ in dark], [y for _, y in dark]
    return QRect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


def _drawn(section: str, rect: QRectF | None = None, **kwargs) -> QImage:
    image = QImage(500, 160, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    font = QFont("Arial")
    font.setPointSizeF(10.0)
    painter.setFont(font)
    runs = expand_runs(section, 1, 1)
    draw_section(painter, rect or QRectF(0, 60, 500, 16), CENTER, runs, QColor(0, 0, 0), **kwargs)
    painter.end()
    return image


def test_fonts_are_applied(qapp: QApplication) -> None:
    base = QFont("Arial")
    base.setPointSizeF(10.0)
    font = _font(base, RunFont("Tahoma", 20, bold=True, italic=True, strike=True))
    assert font.families()[0] == "Tahoma"
    assert (font.pointSizeF(), font.bold(), font.italic(), font.strikeOut()) == (20, 1, 1, 1)
    assert _font(base, RunFont(underline="single")).underline()
    assert not _font(base, RunFont(underline="double")).underline()  # drawn as two lines
    assert _font(base, RunFont(script="sub")).pointSizeF() == 6.5
    assert _font(base, RunFont()).family() == "Arial"


def test_painted_sizes_and_underlines(qapp: QApplication) -> None:
    plain, large = _ink(_drawn("Text")), _ink(_drawn("&20Text"))
    assert large.height() > 1.6 * plain.height()
    single, double = _ink(_drawn("&UTEXT")), _ink(_drawn("&ETEXT"))
    assert double.bottom() > single.bottom() > _ink(_drawn("TEXT")).bottom()
    # The parts of a line stand on one baseline.
    assert abs(_ink(_drawn("H&20H")).bottom() - _ink(_drawn("&20H")).bottom()) <= 1


def test_a_large_header_grows_down_and_a_footer_up(qapp: QApplication) -> None:
    rect = QRectF(0, 60, 500, 16)
    header, footer = _ink(_drawn("&36H", rect)), _ink(_drawn("&36H", rect, footer=True))
    assert header.top() >= 60
    assert footer.bottom() <= 76
    assert header.bottom() > 76 and footer.top() < 60


def test_text_without_codes_is_drawn_as_before(qapp: QApplication) -> None:
    image = QImage(500, 160, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    font = QFont("Arial")
    font.setPointSizeF(10.0)
    painter.setFont(font)
    flags = int(CENTER | Qt.AlignmentFlag.AlignVCenter)
    painter.setPen(QColor(0, 0, 0))
    painter.drawText(QRectF(0, 60, 500, 16), flags, "Plain text")
    painter.end()
    assert _drawn("Plain text") == image


@pytest.mark.parametrize("black_white", [False, True])
def test_printing_uses_the_fonts(qapp: QApplication, monkeypatch, black_white: bool) -> None:
    from atboffice.modules.spreadsheet.printing import render

    calls: list[tuple[list[TextRun], bool]] = []
    monkeypatch.setattr(
        render,
        "draw_section",
        lambda _p, _r, _a, runs, _d, footer=False: calls.append((runs, footer)),
    )
    setup = get_print_setup(read_xlsx(FONTS).sheets[0])
    setup.black_white = black_white
    image = QImage(600, 800, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    _paint_header_footer(painter, setup, 595, 842, 1, 1, "Sheet1", "f", "p")
    painter.end()
    (header, is_footer), (_footer, under) = calls
    assert (is_footer, under) == (False, True)
    bold = next(run for run in header if run.text == "Bold")
    assert bold.font.bold
    assert any(run.color for run in header) is not black_white


# -- Page Layout view ----------------------------------------------------------------------


@pytest.fixture()
def shown(qapp: QApplication):
    views = []

    def show(path: Path) -> SpreadsheetView:
        view = SpreadsheetView(read_xlsx(path))
        view.resize(1200, 800)
        view.show()
        qapp.processEvents()
        views.append(view)
        return view

    yield show
    for view in views:
        view.close()


def test_the_rulers_stay_hidden(shown) -> None:
    view = shown(FLAGS)
    assert view.grid.view_mode == "page_layout"
    assert not view.show_ruler
    assert not view.page_ruler.isVisible() and not view.page_ruler_v.isVisible()
    assert view.grid.viewportMargins().top() == 0
    view.set_show_ruler(True)
    assert view.show_ruler and view.page_ruler.isVisible()
    view.set_show_ruler(False)
    assert not view.page_ruler.isVisible()


def test_pages_without_white_space_adjoin(shown) -> None:
    grid = shown(FLAGS).grid
    assert not grid.shows_white_space
    assert grid.page_layout_inset() == (0, 0)
    geo = grid.geometry_mapper
    assert geo.col_pos(0) == geo.row_pos(0) == 0
    end = geo.cols.starts[1]
    printable = grid._page_layout_bounds()[2]
    assert geo.col_pos(end) <= printable + 1  # only a line parts the pages
    # Rows opened at A13 start right below the column headers.
    assert grid.verticalScrollBar().value() == geo.row_pos(12)


def test_other_sheets_keep_rulers_and_margins(shown) -> None:
    view = shown(FONTS)
    grid = view.grid
    assert view.show_ruler and view.page_ruler.isVisible()
    margins = get_print_setup(grid.model).margins
    assert grid.page_layout_margins() == margins
    assert grid.page_layout_inset()[1] == grid.PAGE_LAYOUT_GAP + round(margins["top"] * 4 / 3)
    # The flags belong to a sheet, not to the window.
    grid.model.view_state.source_attrs["showRuler"] = "0"
    view.set_active_sheet_index(1)
    view.set_view_mode("page_layout")
    assert view.page_ruler.isVisible()
    view.set_active_sheet_index(0)
    assert not view.page_ruler.isVisible()


def test_the_flags_survive_an_edit() -> None:
    workbook = read_xlsx(FLAGS)
    sheet = workbook.sheets[0]
    sheet.set_cell_value(40, 0, "x")
    sheet.dirty = workbook.dirty = True
    state = read_xlsx(write_xlsx(workbook)).sheets[0].view_state
    assert not state.show_ruler and not state.show_white_space


def test_metrics_are_those_of_the_device(qapp: QApplication) -> None:
    # A line in the header's own font keeps the height the caller reserved for it.
    font = QFont("Arial")
    font.setPointSizeF(10.0)
    height = QFontMetricsF(font).height()
    ink = _ink(_drawn("&BH", QRectF(0, 60, 500, height + 4)))
    assert 60 <= ink.top() and ink.bottom() <= 60 + height + 4
