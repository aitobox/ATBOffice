# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Visual defects of the Word R1 audit: placeholders (#791), balloons, tracked changes,
right-to-left lines and math (#795)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

WORD = Path(__file__).parents[3] / "docs" / "word"
SDSD = WORD / "craft" / "openxml-sdk__8ebf4a8ee5a2__sdsd.docx"


@pytest.fixture
def show(qtbot):
    def open_(path: Path) -> WriterCanvasView:
        canvas = WriterCanvasView(read_docx(path))
        qtbot.addWidget(canvas)
        canvas.resize(1200, 900)
        return canvas

    return open_


def _paint(canvas: WriterCanvasView, page_index: int = 0) -> QImage:
    page = canvas.pagination.pages[page_index]
    image = QImage(int(page.width), int(page.height), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas.render_page_to_painter(painter, page)
    painter.end()
    return image


def test_empty_pict_elements_draw_no_placeholder(show) -> None:
    canvas = show(SDSD)
    pictures = [
        item
        for block in canvas.doc.main.blocks
        for item in block.runs
        if isinstance(item, PictureItem)
    ]
    assert len(pictures) == 4 and all(p.empty_container for p in pictures)
    image = _paint(canvas)
    fill = QColor("#F4F4F4")  # a placeholder is a filled 72 pt square
    assert (
        sum(
            image.pixelColor(x, y) == fill
            for y in range(image.height())
            for x in range(image.width())
        )
        < 200
    )
