# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1259: header text ends at its AutoFilter button, and narrow Office faces stay narrow."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QFontDatabase, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.filter_model import AutoFilter
from atboffice.modules.spreadsheet.models.pivot_view import filter_button_size
from atboffice.modules.spreadsheet.models.sheet_model import RichTextRun, Table
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.utils.font_registry import worksheet_family

DONUT = (
    Path(__file__).parents[3]
    / "docs/excel/craft/openxml-sdk__c8a4a8300efd__DonutChart_TP10214150.xltx"
)
LONG = "WWWWWWWWWWWWWWWW"


def _grid(qtbot, book: WorkbookModel):
    view = SpreadsheetView(workbook=book)
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    qtbot.waitExposed(view)
    view.grid.selection.select_cell(25, 5)
    return view.grid


def _table_book(value: str = LONG, **cell) -> WorkbookModel:
    """A table over A1:B3 whose first header is ``value``."""
    book = WorkbookModel()
    sheet = book.sheets[0]
    for (r, c), text in {(0, 0): value, (0, 1): "b", (1, 0): "x", (2, 1): "y"}.items():
        sheet.set_cell_value(r, c, text)
    for name, setting in cell.items():
        setattr(sheet.cells[(0, 0)], name, setting)
    sheet.tables.append(
        Table(id=1, name="T", display_name="T", r1=0, c1=0, r2=2, c2=1, has_auto_filter=True)
    )
    return book


def _ink(grid, r: int, c: int) -> tuple[int, int]:
    """First and last column of the cell, from its left edge, that has text.

    Only the text is painted: the button would hide what runs on behind it.
    """
    rect = grid.cell_rect(r, c)
    cell, merge = grid.model.cells[(r, c)], grid.model.get_merge_range(r, c)
    cell.fg_color = "#000000"
    image = QImage(1000, 200, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    merges = {(r, col): merge for col in range(merge[1], merge[3] + 1)} if merge else {}
    grid._paint_cell_item_text(painter, r, c, cell, merge, rect, None, 0, 0, 20, merges)
    painter.end()
    dark = [
        x
        for x in range(image.width())
        if any(image.pixelColor(x, y).value() < 140 for y in range(rect.top(), rect.bottom()))
    ]
    return dark[0] - rect.left(), dark[-1] - rect.left()


def _room(grid, c: int = 0) -> tuple[int, int]:
    """Width of column ``c``, and of what the filter button in row 1 leaves of it."""
    width = grid.model.geometry.col_size(c)
    return width, width - filter_button_size(grid.model.geometry.row_size(0))


def test_a_table_header_ends_at_its_button(qtbot) -> None:
    grid = _grid(qtbot, _table_book())
    width, room = _room(grid)
    assert room - 16 < _ink(grid, 0, 0)[1] < room < width


def test_a_header_with_a_hidden_button_keeps_its_width(qtbot) -> None:
    book = _table_book()
    book.sheets[0].tables[0].hidden_buttons = {0}
    grid = _grid(qtbot, book)
    assert _ink(grid, 0, 0)[1] >= _room(grid)[1]


@pytest.mark.parametrize("change", [{"has_auto_filter": False}, {"header_row_count": 0}])
def test_a_table_without_buttons_keeps_its_first_row(qtbot, change) -> None:
    book = _table_book()
    for name, value in change.items():
        setattr(book.sheets[0].tables[0], name, value)
    grid = _grid(qtbot, book)
    assert _ink(grid, 0, 0)[1] >= _room(grid)[1]


def test_the_sheets_own_filter_counts_too(qtbot) -> None:
    book = _table_book()
    book.sheets[0].tables.clear()
    grid = _grid(qtbot, book)
    assert _ink(grid, 0, 0)[1] >= _room(grid)[1]
    grid.model.auto_filter = AutoFilter(0, 0, 2, 1)
    assert _ink(grid, 0, 0)[1] < _room(grid)[1]


def test_text_that_fits_is_centred_in_the_whole_cell(qtbot) -> None:
    grid = _grid(qtbot, _table_book("Hi", align_h="center"))
    left, right = _ink(grid, 0, 0)
    assert abs((left + right) / 2 - _room(grid)[0] / 2) <= 2


def test_right_aligned_text_stands_beside_the_button_or_keeps_its_start(qtbot) -> None:
    grid = _grid(qtbot, _table_book("Hi", align_h="right"))
    _width, room = _room(grid)
    assert room - 10 < _ink(grid, 0, 0)[1] < room
    # Too long for the room but not for the cell: the start stays.
    grid.model.set_cell_value(0, 0, "iiiiiiiiiiiiiiiiiii")
    left, right = _ink(grid, 0, 0)
    assert left >= 3 and right < room


def test_text_shrinks_to_the_room_beside_the_button(qtbot) -> None:
    grid = _grid(qtbot, _table_book("WWWWWWWW", shrink_to_fit=True))
    _width, room = _room(grid)
    assert room - 8 < _ink(grid, 0, 0)[1] < room - 1


def test_wrapped_and_printed_headers_keep_the_whole_cell(qtbot) -> None:
    grid = _grid(qtbot, _table_book(wrap_text=True))
    assert _ink(grid, 0, 0)[1] >= _room(grid)[1]
    grid.model.cells[(0, 0)].wrap_text = False
    grid._printing = True
    try:
        assert _ink(grid, 0, 0)[1] >= _room(grid)[1]
    finally:
        grid._printing = False


def test_rich_text_ends_at_the_button(qtbot) -> None:
    grid = _grid(qtbot, _table_book(rich_runs=[RichTextRun(LONG)]))
    assert _ink(grid, 0, 0)[1] < _room(grid)[1]


def test_a_merged_header_ends_at_the_button_of_its_last_column(qtbot) -> None:
    book = _table_book(LONG * 3)
    book.sheets[0].tables.clear()
    grid = _grid(qtbot, book)
    grid.model.auto_filter = AutoFilter(0, 0, 2, 1)
    grid.model.merges.append((0, 0, 0, 1))
    assert _ink(grid, 0, 0)[1] < _room(grid)[0] + _room(grid, 1)[1]


def test_task_numbers_of_the_template_are_whole(qtbot) -> None:
    if QFontDatabase.hasFamily("Tw Cen MT"):
        pytest.skip("Tw Cen MT is installed")
    grid = _grid(qtbot, read_xlsx(DONUT))
    sheet = grid.model
    assert worksheet_family("Tw Cen MT") == "Carlito"
    width = sheet.geometry.col_size(0)
    assert width == 45  # as the file has it
    for r in range(3, 12):
        cell = sheet.cells[(r, 0)]
        text_w = grid._fm(grid._cell_font(cell.font_family, cell.font_size)).horizontalAdvance(
            str(cell.value)
        )
        assert 3 + text_w < width - 1
    for c in range(3):
        assert _ink(grid, 2, c)[1] + grid.cell_rect(2, c).left() < (
            grid.cell_rect(2, c).left() + sheet.geometry.col_size(c) - filter_button_size(19)
        )


def test_other_faces_keep_their_names() -> None:
    assert [worksheet_family(f) for f in ("Arial", "Calibri", "Gill Sans MT")] == [
        "Arial",
        "Calibri",
        "Gill Sans MT",
    ]


def test_the_table_part_survives_a_save(tmp_path) -> None:
    saved = tmp_path / "out.xlsx"
    saved.write_bytes(write_xlsx(read_xlsx(DONUT)))

    def table(path: Path) -> str:
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if re.match(r"xl/tables/table\d*\.xml", n))
            return z.read(name).decode()

    before, after = table(DONUT), table(saved)
    for tag in ("autoFilter", "tableColumn ", "tableStyleInfo"):
        assert before.count(f"<{tag}") == after.count(f"<{tag}") > 0
