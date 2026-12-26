# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1031: curly quotes in vertical text, and where a two-line badge starts."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.modules.presentation.views.vertical_layout import (
    layout_columns,
    render_vertical_text,
)

FONTS = ["Noto Serif CJK SC", "Noto Sans CJK SC", "Times New Roman"]
ZOOM = 4


def _black(_name: object) -> QColor:
    return QColor("black")


def _vertical(text: str, vert: str = "eaVert", font: str = FONTS[0]) -> TextBody:
    run = TextRun(text=text, size=20.0, font=font, font_ea="Noto Serif CJK SC")
    return TextBody(vert=vert, paragraphs=[Paragraph(runs=[run])])


def _ink(body: TextBody, box: QRectF, vertical: bool) -> QRectF:
    image = QImage(200 * ZOOM, 200 * ZOOM, QImage.Format.Format_Grayscale8)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.scale(ZOOM, ZOOM)
    render = render_vertical_text if vertical else ShapeTextEditorItem.render_static_text
    render(painter, body, box, _black)
    painter.end()
    dark = [
        (x, y)
        for y in range(image.height())
        for x, value in enumerate(bytes(image.constScanLine(y))[: image.width()])
        if value < 128
    ]
    xs, ys = [x / ZOOM for x, _ in dark], [y / ZOOM for _, y in dark]
    return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def test_columns_break_where_powerpoint_breaks_them(qapp) -> None:
    """The first column of the Mid-Autumn template in PowerPoint 2010's own rendering."""
    text = "中秋节，又称“月夕”、“秋节”、“仲秋节”、“八月节”、“八月会”"
    columns = layout_columns(_vertical(text), 440.0, _black, 1.0)
    assert (
        "".join(c.text for c in columns[0].cells) == "中秋节，又称“月夕”、“秋节”、“仲秋节”、“八月"
    )


@pytest.mark.parametrize("font", FONTS)
def test_curly_quotes_lie_on_their_side_and_take_half_a_character(qapp, font: str) -> None:
    (column,) = layout_columns(_vertical("月“‘夕’”", font=font), 400.0, _black, 1.0)
    quotes = [c for c in column.cells if c.text in "“‘’”"]
    assert len(quotes) == 4
    assert all(c.sideways and c.step <= 10.0 for c in quotes)
    assert [c.step for c in column.cells if c.text in "月夕"] == [20.0, 20.0]


@pytest.mark.parametrize("font", FONTS)
@pytest.mark.parametrize("quote", "“”")
def test_quote_stands_in_its_cell_on_the_right(qapp, quote: str, font: str) -> None:
    box = QRectF(100, 40, 24, 100)
    body = _vertical(quote, font=font)
    (column,) = layout_columns(body, box.height(), _black, 1.0)
    ink = _ink(body, box, vertical=True)
    assert ink.top() >= box.top() - 0.5
    assert ink.bottom() <= box.top() + column.cells[0].step + 0.5
    assert ink.center().x() > box.center().x()


def test_stacked_letters_keep_their_quotes_upright(qapp) -> None:
    (column,) = layout_columns(_vertical("“月”", "wordArtVert"), 400.0, _black, 1.0)
    assert not any(c.sideways for c in column.cells)


@pytest.mark.parametrize("wrap", [True, False])
@pytest.mark.parametrize("width", [90.0, 40.0])
@pytest.mark.parametrize("algn", ["l", "just", "dist"])
def test_badge_text_never_starts_left_of_its_box(qapp, wrap: bool, width: float, algn: str) -> None:
    """``团圆佳节 / LI YU ZHONG QIU`` stands right of a seal, also when it is too wide."""
    paragraphs = [
        Paragraph(runs=[TextRun(text=t, size=9.0, font=FONTS[0])], props={"algn": algn})
        for t in ("团圆佳节", "LI YU ZHONG QIU")
    ]
    ink = _ink(TextBody(wrap=wrap, paragraphs=paragraphs), QRectF(60, 40, width, 60), False)
    assert ink.left() >= 59.5
