# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page Layout view: rulers, page size, prompts and padding as in Excel 2010 (#990)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.printing.setup import SheetPrintSetup, get_print_setup
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.modules.spreadsheet.views.page_ruler import RULER_HEIGHT
from atboffice.ui.styles.luna_2003 import current_theme_tokens


@pytest.fixture
def view(qtbot) -> SpreadsheetView:
    wb = WorkbookModel()
    for r in range(3):
        for c in range(3):
            wb.sheets[0].set_cell_value(r, c, r + c)
    margins = {"left": 72.0, "right": 36.0, "top": 54.0, "bottom": 36.0, "header": 22, "footer": 22}
    wb.sheets[0].extra["print_setup"] = SheetPrintSetup(margins=margins).to_dict()
    v = SpreadsheetView(workbook=wb)
    qtbot.addWidget(v)
    v.resize(1500, 700)
    v.show()
    v.set_view_mode("page_layout")
    return v


def test_rulers_take_room_only_in_page_layout_view(view) -> None:
    grid, bars = view.grid, (view.page_ruler, view.page_ruler_v)
    assert all(b.isVisible() for b in bars)
    margins = grid.viewportMargins()
    assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (16, 16, 0, 0)
    assert view.object_layer.geometry() == grid.viewport().rect()
    view.set_show_ruler(False)
    assert not any(b.isVisible() for b in bars) and grid.viewportMargins().top() == 0
    view.set_show_ruler(True)
    view.set_view_mode("normal")
    assert not any(b.isVisible() for b in bars) and grid.viewportMargins().top() == 0
    assert view.object_layer.geometry() == grid.viewport().rect()


def test_rulers_follow_the_viewport_when_the_window_changes_size(view) -> None:
    for size in ((900, 500), (1300, 640)):
        view.resize(*size)
        area = view.grid.viewport().geometry()
        across, down = view.page_ruler.geometry(), view.page_ruler_v.geometry()
        assert (across.left(), across.right(), across.bottom() + 1) == (
            area.left(),
            area.right(),
            area.top(),
        )
        assert (down.right() + 1, down.bottom()) == (area.left(), area.bottom())
        assert view.object_layer.geometry() == view.grid.viewport().rect()


def test_rulers_measure_from_the_margins_of_the_page(view) -> None:
    grid = view.grid
    a1 = grid.cell_rect(0, 0)
    (page, lo, hi) = view.page_ruler.page_spans()[0]
    assert (lo - page, lo) == (96, a1.left())
    _page, _lo, _hi, end = view.page_ruler._active_span()
    assert end - hi == 48  # the right margin, not the left one again
    top, lo_v, _hi_v = view.page_ruler_v.page_spans()[0]
    assert (lo_v - top, lo_v) == (72, a1.top() + view.page_ruler_v._origin())


def test_rulers_move_to_the_page_of_the_active_cell(view) -> None:
    before = view.page_ruler.page_spans()[0]
    first = view.grid.geometry_mapper.cols.starts[1]
    view.grid.selection.select_cell(0, first)
    after = view.page_ruler.page_spans()[0]
    assert after[0] > before[2]
    assert after[1] == view.grid.cell_rect(0, first).left()


def test_ruler_marks_the_selected_cells(view) -> None:
    view.grid.selection.select_cell(1, 1)
    tokens = current_theme_tokens(view.grid)
    b2 = view.grid.cell_rect(1, 1)
    across = view.page_ruler.grab().toImage()
    row = {across.pixelColor(x, RULER_HEIGHT - 4).name() for x in range(b2.left(), b2.right())}
    assert tokens.ruler_selected.lower() in row and tokens.ruler_page.lower() not in row
    down = view.page_ruler_v.grab().toImage()
    y = b2.center().y() + view.page_ruler_v._origin()
    assert down.pixelColor(RULER_HEIGHT - 4, y) == QColor(tokens.ruler_selected)
    # the corner and the desk around the page
    assert down.pixelColor(2, 2) == QColor(tokens.page_desk)


@pytest.mark.parametrize("zoom", [0.1, 0.5, 1.0, 4.0])
def test_rulers_paint_at_any_zoom_and_scroll(view, zoom: float) -> None:
    view.grid.set_zoom(zoom)
    bar = view.grid.verticalScrollBar()
    for value in (bar.minimum(), bar.maximum()):
        bar.setValue(value)
        assert not view.page_ruler.grab().isNull()
        assert not view.page_ruler_v.grab().isNull()


def test_nothing_shows_beside_the_headers_when_scrolled(view) -> None:
    grid = view.grid
    grid.horizontalScrollBar().setValue(30)
    grid.verticalScrollBar().setValue(30)
    desk = QColor(current_theme_tokens(grid).page_desk)
    assert view.page_ruler.grab().toImage().pixelColor(grid.row_header_width - 3, 8) == desk
    y = view.page_ruler_v._origin() + grid.col_header_height - 3
    assert view.page_ruler_v.grab().toImage().pixelColor(8, y) == desk


def test_rulers_follow_the_sheet(view) -> None:
    view.workbook.add_sheet(name="Normal")
    view.set_active_sheet_index(1)
    assert view.page_ruler.isVisible() == (view.grid.view_mode == "page_layout")
    view.set_active_sheet_index(0)
    assert view.page_ruler.isVisible() == (view.grid.view_mode == "page_layout")


def test_split_window_keeps_working_with_rulers(qtbot, view) -> None:
    view.toggle_split()
    view.set_view_mode("page_layout")
    assert view.grid.viewportMargins().top() == RULER_HEIGHT
    view.toggle_split()
    assert view.page_ruler.parent() is view.grid
    qtbot.waitUntil(view.page_ruler.isVisible)


def _margin_texts(grid, monkeypatch: pytest.MonkeyPatch) -> list[tuple[QRect, str]]:
    drawn: list[tuple[QRect, str]] = []
    image = QImage(1500, 700, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    sx, sy = grid.horizontalScrollBar().value(), grid.verticalScrollBar().value()
    with monkeypatch.context() as patch:
        patch.setattr(
            QPainter, "drawText", lambda _p, *args: drawn.append((args[0], str(args[-1])))
        )
        grid._paint_page_layout_margins(painter, image.rect(), sx, sy)
    painter.end()
    return drawn


def test_only_pages_without_data_ask_for_it(view, monkeypatch: pytest.MonkeyPatch) -> None:
    grid = view.grid
    grid.selection.select_cell(0, grid.geometry_mapper.cols.starts[1])  # only the page in use
    drawn = _margin_texts(grid, monkeypatch)
    second = grid.cell_rect(0, grid.geometry_mapper.cols.starts[1])
    prompts = [rect for rect, text in drawn if text == "单击可添加数据"]
    assert [(r.left(), r.top()) for r in prompts] == [(second.left() + 6, second.top() + 3)]
    headers = [rect for rect, text in drawn if text == "单击可添加页眉"]
    assert len(headers) == 1 and headers[0].right() < second.left()


def test_no_prompt_over_cells_outside_the_print_area(view, monkeypatch) -> None:
    grid = view.grid
    setup = get_print_setup(grid.model)
    setup.print_area = (0, 0, 2, 2)
    grid.model.extra["print_setup"] = setup.to_dict()
    grid._sync_page_geometry()
    second = grid.geometry_mapper.cols.starts[1]

    def prompts() -> int:
        return sum(text == "单击可添加数据" for _r, text in _margin_texts(grid, monkeypatch))

    grid.selection.select_cell(0, second)
    assert prompts() == 1
    grid.model.set_cell_value(4, second + 1, "outside")
    assert prompts() == 0


def _with_page_setup(attrs: str) -> bytes:
    wb = WorkbookModel()
    wb.sheets[0].set_cell_value(0, 0, 1)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                text = re.sub(r"<pageSetup\b[^>]*/>", "", data.decode())
                data = text.replace("</sheetData>", f"</sheetData>{attrs}").encode()
            dst.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize(
    ("page_setup", "paper"),
    [
        ('<pageSetup orientation="landscape"/>', "Letter"),
        ('<pageSetup paperSize="9" orientation="landscape"/>', "A4"),
        ("", "A4"),
    ],
)
def test_page_setup_without_a_paper_size_is_letter(page_setup: str, paper: str) -> None:
    wb = read_xlsx(_with_page_setup(page_setup))
    assert get_print_setup(wb.sheets[0]).paper == paper
    wb.sheets[0].set_cell_value(1, 0, 2)
    wb.sheets[0].dirty = wb.dirty = True
    with zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    assert (page_setup in xml) if page_setup else ("<pageSetup" not in xml)


def test_top_padding_never_pushes_text_out_of_its_row(qapp) -> None:
    fm = QFontMetrics(QFont("Arial", 10))
    line = fm.height()
    pad = GridViewport._top_padding
    assert pad(fm, "x", QRect(0, 0, 100, line + 10), False) == 2
    assert pad(fm, "x", QRect(0, 0, 100, line + 1), False) == 1
    assert pad(fm, "x", QRect(0, 0, 100, line - 5), False) == 0
    long = "word " * 30
    assert pad(fm, long, QRect(0, 0, 60, line + 10), True) == 0
    assert pad(fm, long, QRect(0, 0, 60, 3000), True) == 2
