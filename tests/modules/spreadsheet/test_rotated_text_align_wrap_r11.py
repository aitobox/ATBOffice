# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Alignment and wrapping of rotated cell text (#1115)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.views.grid_paint import _wrapped_lines
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
ANGLED = CRAFT / "libreoffice__0b43d4d0f70e__tdf120168.xlsx"
WRAPPED = CRAFT / "poi__880073bc86bc__LIBRE_OFFICE-128382-0.xlsx"


def _image(qtbot, sheet: SheetDataModel) -> tuple[GridViewport, QImage]:
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(1000, 700)
    grid.show()
    grid.select_at(30, 8)
    return grid, grid.grab().toImage()


def _ink(image: QImage, cell: QRect) -> QRect:
    dark = [
        (x, y)
        for x in range(cell.left() + 2, cell.right() - 1)
        for y in range(cell.top() + 2, cell.bottom() - 1)
        if QColor(image.pixel(x, y)).lightness() < 120
    ]
    assert dark
    xs, ys = [p[0] for p in dark], [p[1] for p in dark]
    return QRect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


def test_text_running_down_is_at_the_right_edge(qtbot) -> None:
    grid, image = _image(qtbot, read_xlsx(ANGLED).sheets[0])
    for row in (0, 1):
        up, down = QRect(grid.cell_rect(row, 0)), QRect(grid.cell_rect(row, 1))
        assert _ink(image, up).left() - up.left() < 15
        assert down.right() - _ink(image, down).right() < 15


@pytest.mark.parametrize(
    ("value", "align", "side"),
    [
        ("Text", "general", "right"),
        ("Text", "left", "left"),
        ("Text", "center", "middle"),
        (12, "general", "right"),
        (True, "general", "middle"),
    ],
)
def test_only_text_without_an_alignment_moves(qtbot, value, align: str, side: str) -> None:
    sheet = SheetDataModel()
    cell = sheet.ensure_cell(0, 0)
    cell.value, cell.align_h, cell.text_rotation = value, align, 135
    sheet.geometry.set_col_width(0, 200)
    sheet.geometry.set_row_height(0, 80)
    grid, image = _image(qtbot, sheet)
    rect = QRect(grid.cell_rect(0, 0))
    middle = _ink(image, rect).center().x() - rect.left()
    assert {"left": middle < 60, "middle": 60 < middle < 140, "right": middle > 140}[side]


def test_wrapped_text_of_the_file_has_a_line_beside_the_other(qtbot) -> None:
    sheet = read_xlsx(WRAPPED).sheets[0]
    sheet.drawings = []
    grid, image = _image(qtbot, sheet)
    area = QRect(grid.cell_rect(14, 0)).united(QRect(grid.cell_rect(18, 0)))
    # The text is white on green; a column of pixels without white is a gap between lines.
    white = [
        any(
            QColor(image.pixel(x, y)).lightness() > 200
            for y in range(area.top() + 2, area.bottom() - 1)
        )
        for x in range(area.left() + 2, area.right() - 1)
    ]
    lines = sum(1 for a, b in zip([False, *white], white, strict=False) if b and not a)
    assert lines >= 5
    assert not any(white[: len(white) // 4])  # right-aligned


def _painted(text: str, rotation: int, align_v: str = "center", wrap: bool = True) -> QRect:
    font = QFont("Arial", 10)
    image = QImage(200, 100, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setFont(font)
    GridViewport._paint_rotated_text(
        painter,
        text,
        QRectF(2, 2, 196, 96),
        rotation,
        "center",
        align_v,
        QFontMetricsF(font),
        wrap=wrap,
    )
    painter.end()
    return _ink(image, QRect(0, 0, 200, 100))


@pytest.mark.parametrize("rotation", [90, 180])
def test_line_breaks_are_kept_only_when_wrapping(qapp, rotation: int) -> None:
    height = QFontMetricsF(QFont("Arial", 10)).height()
    assert _painted("ab\ncd\nef", rotation).width() > 2 * height
    assert _painted("ab\ncd\nef", rotation, wrap=False).width() < height


@pytest.mark.parametrize("rotation", [90, 180])
@pytest.mark.parametrize("align_v", ["top", "center", "bottom"])
def test_short_lines_follow_the_vertical_alignment(qapp, rotation: int, align_v: str) -> None:
    both = _painted("MMMMMM\nM", rotation, align_v)
    # The first line is on the left when the text runs up, on the right when it runs down.
    font_h = QFontMetricsF(QFont("Arial", 10)).height()
    alone = _painted("M", rotation, align_v)
    if align_v == "top":
        assert abs(alone.top() - both.top()) <= 2
    elif align_v == "bottom":
        assert abs(alone.bottom() - both.bottom()) <= 2
    else:
        assert abs(alone.center().y() - both.center().y()) <= 2
    assert both.width() > font_h


def test_wrapping_breaks_between_words_and_keeps_every_letter(qapp) -> None:
    font = QFont("Arial", 10)
    fm = QFontMetricsF(font)
    room = fm.horizontalAdvance("some words")
    text = "some words in 😀 here"
    lines = _wrapped_lines(text, font, fm, room)
    assert len(lines) > 1
    assert " ".join(lines) == text
    assert all(fm.horizontalAdvance(line) <= room + 1 for line in lines)
    assert "".join(_wrapped_lines("unbreakableword", font, fm, 30.0)) == "unbreakableword"
    assert _wrapped_lines("a\n\nb", font, fm, room) == ["a", "", "b"]
