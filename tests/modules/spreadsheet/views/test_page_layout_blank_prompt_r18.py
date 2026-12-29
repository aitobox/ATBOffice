# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1261: empty pages beside a filled one stay blank in Page Layout view until they are used."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.ui.shell.ledger_window import LedgerWindow

DOCS = Path(__file__).parents[3] / "docs" / "excel"
PROMPT = "单击可添加数据"


def _prompts(grid, monkeypatch: pytest.MonkeyPatch) -> list[QRect]:
    """Where the prompts for data are painted."""
    drawn: list[tuple[QRect, str]] = []
    size = grid.viewport().size()
    image = QImage(size, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    with monkeypatch.context() as patch:
        patch.setattr(
            QPainter, "drawText", lambda _p, *args: drawn.append((args[0], str(args[-1])))
        )
        grid._paint_page_layout_margins(
            painter,
            QRect(QPoint(grid.row_header_width, grid.col_header_height), size),
            grid.horizontalScrollBar().value(),
            grid.verticalScrollBar().value(),
        )
    painter.end()
    return [rect for rect, text in drawn if text == PROMPT]


@pytest.fixture
def view(qtbot) -> SpreadsheetView:
    book = WorkbookModel()
    book.sheets[0].set_cell_value(0, 0, "x")
    v = SpreadsheetView(workbook=book)
    qtbot.addWidget(v)
    v.resize(1600, 700)
    v.show()
    qtbot.waitExposed(v)
    v.set_view_mode("page_layout")
    v.grid.selection.select_cell(0, 0)
    QApplication.processEvents()
    return v


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.resize(1500, 900)
    w.show()
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _open(win: LedgerWindow, path: Path):
    assert win.do_open(path)
    win.spreadsheet_view.set_view_mode("page_layout")
    grid = win.spreadsheet_view.grid
    for bar in (grid.horizontalScrollBar(), grid.verticalScrollBar()):
        bar.setValue(bar.minimum())
    QApplication.processEvents()
    return grid


def _second_page(grid) -> QPoint:
    """A point on the empty page to the right."""
    return grid.cell_rect(2, grid.geometry_mapper.cols.starts[1]).center()


def test_the_page_beside_the_form_is_blank(win, monkeypatch) -> None:
    grid = _open(win, DOCS / "xlsx" / "poi__45540_form_Header.xlsx")
    clip = grid.viewport().rect()
    sx, sy = grid.horizontalScrollBar().value(), grid.verticalScrollBar().value()
    assert grid._page_layout_blank_pages(clip, sx, sy)  # one is in view
    assert _prompts(grid, monkeypatch) == []


def test_an_empty_sheet_asks_on_every_empty_page(view, monkeypatch) -> None:
    grid = view.grid
    assert _prompts(grid, monkeypatch) == []
    grid.model.set_cell_value(0, 0, "")
    assert _prompts(grid, monkeypatch)


def test_the_page_under_the_pointer_asks(qtbot, view, monkeypatch) -> None:
    grid = view.grid
    qtbot.mouseMove(grid.viewport(), _second_page(grid))
    (prompt,) = _prompts(grid, monkeypatch)
    first = grid.cell_rect(0, grid.geometry_mapper.cols.starts[1])
    assert (prompt.left(), prompt.top()) == (first.left() + 6, first.top() + 3)
    qtbot.mouseMove(grid.viewport(), grid.cell_rect(2, 1).center())
    assert _prompts(grid, monkeypatch) == []
    qtbot.mouseMove(grid.viewport(), _second_page(grid))
    grid.leaveEvent(None)
    assert _prompts(grid, monkeypatch) == []


def test_the_headers_are_no_part_of_a_page(qtbot, view, monkeypatch) -> None:
    grid = view.grid
    qtbot.mouseMove(grid.viewport(), QPoint(_second_page(grid).x(), 5))
    assert _prompts(grid, monkeypatch) == []


def test_the_page_of_the_active_cell_asks(view, monkeypatch) -> None:
    grid = view.grid
    grid.selection.select_cell(3, grid.geometry_mapper.cols.starts[1] + 1)
    assert len(_prompts(grid, monkeypatch)) == 1


def test_another_view_or_sheet_forgets_the_pointer(qtbot, view, monkeypatch) -> None:
    grid = view.grid
    point = _second_page(grid)
    qtbot.mouseMove(grid.viewport(), point)
    assert grid._hover_blank_page is not None
    view.set_view_mode("normal")
    qtbot.mouseMove(grid.viewport(), point + QPoint(3, 3))
    assert grid._hover_blank_page is None


def test_the_first_row_of_58616_stands_where_excel_has_it(win) -> None:
    """Excel 2010 leaves about 7px above the paper, and the top margin (72px) above row 1."""
    grid = _open(win, DOCS / "craft" / "poi__0ef0aa7c0ed8__58616.xlsx")
    sx, sy = grid.horizontalScrollBar().value(), grid.verticalScrollBar().value()
    paper = grid._page_layout_pages(sx, sy)[0][0]
    assert 5 <= paper.top() - grid.col_header_height <= 8
    assert grid.cell_rect(0, 0).top() - paper.top() == 72
    assert grid.cell_rect(1, 0).top() - grid.cell_rect(0, 0).top() == 36
