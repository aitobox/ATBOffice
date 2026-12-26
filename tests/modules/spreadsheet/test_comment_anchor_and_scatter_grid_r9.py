# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Notes stand where their file has them; scatter charts show upright gridlines (#1059)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_comments import note_anchor
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import CellComment
from atboffice.modules.spreadsheet.view import SpreadsheetView

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
NOTES = CRAFT / "poi__dad04af602b4__45544.xlsx"
SCATTER = CRAFT / "poi__6acb06354673__SimpleScatterChart.xlsx"
A2 = (1, 0)
NOTE_COLOUR = QColor("#FFFFE1")


@pytest.fixture
def view(qtbot) -> SpreadsheetView:
    v = SpreadsheetView(workbook=read_xlsx(NOTES))
    qtbot.addWidget(v)
    v.resize(1200, 600)
    v.show()
    qtbot.waitExposed(v)
    return v


def _colour_at(view: SpreadsheetView, x: int, y: int) -> QColor:
    return view.grid.viewport().grab(QRect(x, y, 1, 1)).toImage().pixelColor(0, 0)


def test_note_stands_at_its_anchor(view) -> None:
    grid = view.grid
    comment = grid.model.comments[A2]
    assert note_anchor(A2, comment) == (4, 95, 5, 3, 5, 33, 9, 6)
    box = grid._comment_anchor_rect(*A2, comment, 0, 0)
    e6, f10 = grid.cell_rect(5, 4), grid.cell_rect(9, 5)
    assert (box.x(), box.y()) == (e6.x() + 95, e6.y() + 3)
    assert (box.x() + box.width(), box.y() + box.height()) == (f10.x() + 33, f10.y() + 6)
    assert _colour_at(view, box.x() + 100, box.y() + 60) == NOTE_COLOUR


def test_title_beside_the_cell_is_free(view) -> None:
    b1 = view.grid.cell_rect(0, 1)
    image = view.grid.viewport().grab(b1).toImage()
    colours = {image.pixelColor(x, y).name() for x in range(b1.width()) for y in range(b1.height())}
    assert NOTE_COLOUR.name() not in colours


def test_note_stays_when_its_cell_is_scrolled_away(view) -> None:
    grid = view.grid
    grid.verticalScrollBar().setValue(grid.geometry_mapper.row_pos(4))
    scroll = grid.cell_rect(4, 0).y() - grid.col_header_height
    assert abs(scroll) < 20
    e6 = grid.cell_rect(5, 4)
    assert _colour_at(view, e6.x() + 95 + 100, e6.y() + 3 + 60) == NOTE_COLOUR


def test_anchor_moves_with_the_cell(view) -> None:
    comment = view.grid.model.comments[A2]
    assert note_anchor((3, 1), comment) == (5, 95, 7, 3, 6, 33, 11, 6)
    assert note_anchor(A2, CellComment(text="new")) is None


def test_new_note_stands_beside_its_cell(view) -> None:
    grid = view.grid
    grid.model.comments[(2, 2)] = CellComment(text="new", visible=True)
    cell = grid.cell_rect(2, 2)
    box = grid._comment_callout_rect(2, 2, grid.model.comments[(2, 2)])
    assert box.x() == cell.x() + cell.width() + grid._COMMENT_GAP
    assert _colour_at(view, box.center().x(), box.bottom() - 5) == NOTE_COLOUR


# ---------------------------------------------------------------- scatter charts


def _chart_xml() -> bytes:
    with zipfile.ZipFile(SCATTER) as z:
        return z.read("xl/charts/chart1.xml")


def _without_grid(axis: int) -> bytes:
    """The chart without the gridlines of its first (X) or second (Y) axis."""
    parts = _chart_xml().decode().split("<c:majorGridlines>")
    tail = parts[axis + 1].split("</c:majorGridlines>", 1)[1]
    parts[axis] += tail
    del parts[axis + 1]
    return "<c:majorGridlines>".join(parts).encode()


def _render(chart: ChartData) -> QImage:
    image = QImage(480, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 480, 300))
    painter.end()
    return image


def _lines(image: QImage) -> tuple[int, int]:
    """How many upright and level lines cross the middle of the plot."""

    def count(pixels: list[QColor]) -> int:
        dark = [p.lightness() < 250 for p in pixels]
        return sum(now and not before for before, now in zip([False, *dark], dark, strict=False))

    row = count([image.pixelColor(x, 128) for x in range(45, 480)])
    return row, count([image.pixelColor(90, y) for y in range(50, 210)])


def test_gridlines_of_each_axis_are_read_apart() -> None:
    both = parse_chart_xml(_chart_xml())
    assert (both.grid_x, both.grid_y) == (True, True)
    only_y, only_x = parse_chart_xml(_without_grid(0)), parse_chart_xml(_without_grid(1))
    assert (only_y.grid_x, only_y.grid_y) == (False, True)
    assert (only_x.grid_x, only_x.grid_y) == (True, False)


def test_upright_gridlines_are_painted() -> None:
    upright, level = _lines(_render(parse_chart_xml(_chart_xml(), worksheet_defaults=True)))
    without, same = _lines(_render(parse_chart_xml(_without_grid(0), worksheet_defaults=True)))
    assert upright - without >= 5
    assert level == same and level >= 6


def test_upright_gridlines_are_kept() -> None:
    chart = parse_chart_xml(_chart_xml())
    assert ChartData.from_dict(chart.to_dict()).grid_x is True
    assert parse_chart_xml(chart_to_xml(chart).encode()).grid_x is True
    chart.grid_x = False
    again = parse_chart_xml(chart_to_xml(chart).encode())
    assert (again.grid_x, again.grid_y) == (False, True)
