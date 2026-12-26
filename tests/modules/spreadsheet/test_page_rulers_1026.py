# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page Layout rulers measure a page that is in view, wherever the active cell is (#1026)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from atboffice.ui.shell.ledger_window import LedgerWindow

DOCS = Path(__file__).parents[2] / "docs" / "excel"
SHEET_58616 = DOCS / "craft" / "poi__0ef0aa7c0ed8__58616.xlsx"


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _colours(ruler) -> int:
    """How many colours the ruler shows: one means a blank strip."""
    image = ruler.grab().toImage()
    return len({image.pixel(x, y) for x in range(image.width()) for y in range(image.height())})


def _open(win: LedgerWindow, path: Path, size: tuple[int, int]) -> None:
    win.resize(*size)
    win.show()
    assert win.do_open(path)
    win.spreadsheet_view.set_view_mode("page_layout")
    QApplication.processEvents()


@pytest.mark.parametrize("size", [(1360, 860), (1600, 1000), (2200, 1300)])
def test_the_vertical_ruler_has_ticks_when_the_active_cell_is_far_below(win, size) -> None:
    _open(win, SHEET_58616, size)
    view = win.spreadsheet_view
    assert view.selection.active_cell == (102, 3)  # as the file was saved
    first_cell = view.grid.cell_rect(0, 0)
    ((_page, lo, _hi),) = view.page_ruler_v.page_spans()
    assert lo == first_cell.top() + view.grid.viewport().y()  # zero stands at the first row
    assert _colours(view.page_ruler_v) > 10
    assert _colours(view.page_ruler) > 10


def test_the_ruler_follows_scrolling_and_goes_back_to_the_active_page(win) -> None:
    _open(win, SHEET_58616, (1360, 860))
    view, grid = win.spreadsheet_view, win.spreadsheet_view.grid
    bar, geo = grid.verticalScrollBar(), grid.geometry_mapper
    for page in (1, 2, 4):
        start = geo.rows.starts[page]
        bar.setValue(geo.row_pos(start))
        ((_page, lo, _hi),) = view.page_ruler_v.page_spans()
        assert lo == grid.cell_rect(start, 0).top() + grid.viewport().y()
        assert _colours(view.page_ruler_v) > 10
    # Two pages show and the active cell is on the upper one: that page is measured.
    view.selection.select_cell(geo.rows.starts[2] - 1, 0)
    bar.setValue(geo.row_pos(geo.rows.starts[2] - 4))
    ((_page, lo, _hi),) = view.page_ruler_v.page_spans()
    assert lo < 0


def test_the_last_rows_of_the_first_block_are_drawn_to_their_bottom_border(win) -> None:
    _open(win, SHEET_58616, (1600, 1000))
    grid = win.spreadsheet_view.grid
    row = next(r for (r, c), x in grid.model.cells.items() if x.value == "Total Individual Rolls")
    rect = grid.cell_rect(row, 0)
    assert rect.bottom() < grid.viewport().height()
    image = grid.viewport().grab().toImage()
    x = rect.left() + 8
    dark = [y for y in range(rect.top(), rect.bottom() + 3) if image.pixelColor(x, y).value() < 60]
    assert dark and max(dark) >= rect.bottom() - 1


def test_other_page_layout_captures_measure_the_active_page(win) -> None:
    _open(win, DOCS / "xlsx" / "poi__45540_form_Header.xlsx", (1360, 860))
    view = win.spreadsheet_view
    for ruler in (view.page_ruler, view.page_ruler_v):
        assert ruler._active_span() == ruler._span_of(*view.selection.active_cell)
        assert _colours(ruler) > 10
