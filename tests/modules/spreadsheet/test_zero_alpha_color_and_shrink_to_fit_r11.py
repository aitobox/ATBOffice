# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Colours written as 00RRGGBB are opaque and "Shrink to fit" shrinks the text (#1114)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.color_utils import resolve_color_spec
from atboffice.modules.spreadsheet.models.sheet_model import RichTextRun, SheetDataModel
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/poi__685bfb5be582__ShrinkToFit.xlsx"
LONG = "This text is too long for the cell and must be scaled."


@pytest.mark.parametrize(
    ("rgb", "shown"),
    [
        ("00000000", "#000000"),
        ("00FF8000", "#FF8000"),
        ("80FF0000", "#FF0000"),
        ("FF112233", "#112233"),
        ("112233", "#112233"),
    ],
)
def test_alpha_byte_is_ignored(rgb: str, shown: str) -> None:
    assert resolve_color_spec({"rgb": rgb}) == shown


def test_tint_still_applies() -> None:
    assert resolve_color_spec({"rgb": "00000000", "tint": 0.5}) == resolve_color_spec(
        {"rgb": "FF000000", "tint": 0.5}
    )


def _ink(qtbot, sheet: SheetDataModel, r: int = 0, c: int = 0) -> tuple[QRect, QRect]:
    """The cell, and the box around the dark pixels in it, without its edges."""
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(900, 500)
    grid.show()
    grid.select_at(8, 8)
    image: QImage = grid.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
    assert image.devicePixelRatio() == 1.0
    cell = QRect(grid.cell_rect(r, c))
    dark = [
        (x, y)
        for x in range(cell.left() + 2, cell.right() - 1)
        for y in range(cell.top() + 2, cell.bottom() - 1)
        if QColor(image.pixel(x, y)).lightness() < 190
    ]
    assert dark, "nothing is drawn in the cell"
    xs, ys = [p[0] for p in dark], [p[1] for p in dark]
    return cell, QRect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


def test_text_of_the_file_is_black_and_fits_its_column(qtbot) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    assert sheet.get_cell(0, 0).fg_color == "#000000"
    cell, ink = _ink(qtbot, sheet)
    assert 0.75 * cell.width() < ink.width() < cell.width() - 4
    assert ink.height() < 7


def _sheet(value, **attrs) -> SheetDataModel:
    sheet = SheetDataModel()
    cell = sheet.ensure_cell(0, 0)
    cell.value = value
    cell.shrink_to_fit = True
    for name, val in attrs.items():
        setattr(cell, name, val)
    return sheet


@pytest.mark.parametrize("align", ["general", "left", "center", "right"])
def test_shrunk_text_spans_the_cell_whatever_its_alignment(qtbot, align: str) -> None:
    cell, ink = _ink(qtbot, _sheet("M" * 30, align_h=align))
    assert ink.left() - cell.left() <= 6
    assert cell.right() - ink.right() <= 6


def test_long_number_is_shrunk_not_cut(qtbot) -> None:
    cell, ink = _ink(qtbot, _sheet(12345678.25, format_code="#,##0.00000"))
    assert ink.left() - cell.left() <= 6
    assert cell.right() - ink.right() <= 6


def test_rich_text_shrinks_as_well(qtbot) -> None:
    runs = [RichTextRun(text="M" * 15, bold=True), RichTextRun(text="M" * 15, font_size=20)]
    cell, ink = _ink(qtbot, _sheet("M" * 30, rich_runs=runs))
    assert ink.left() - cell.left() <= 6
    assert cell.right() - ink.right() <= 6


def test_text_that_fits_keeps_its_size(qtbot) -> None:
    _cell, shrinking = _ink(qtbot, _sheet("Hxg"))
    _cell, plain = _ink(qtbot, _sheet("Hxg", shrink_to_fit=False))
    assert shrinking == plain


def test_wrapped_text_is_not_shrunk(qtbot) -> None:
    _cell, wrapped = _ink(qtbot, _sheet("MM MM MM MM", wrap_text=True))
    _cell, plain = _ink(qtbot, _sheet("MM MM MM MM", wrap_text=True, shrink_to_fit=False))
    assert wrapped == plain


def test_colour_is_written_back_as_it_was(tmp_path: Path) -> None:
    book = read_xlsx(FIXTURE)
    book.sheets[0].set_cell_value(9, 9, 1)
    out = tmp_path / "out.xlsx"
    write_xlsx(book, out)
    with zipfile.ZipFile(FIXTURE) as before, zipfile.ZipFile(out) as after:
        assert set(before.namelist()) <= set(after.namelist())
        assert b'rgb="00000000"' in after.read("xl/styles.xml")
    cell = read_xlsx(out).sheets[0].get_cell(0, 0)
    assert (cell.value, cell.shrink_to_fit) == (LONG, True)
