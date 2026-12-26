# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""w:cols w:sep: a line stands in each gap between columns (#1090)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    TextItem,
    reindex,
)
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

SEPARATOR = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__eb625ff5b1eb__multi-column-separator-with-line.docx"
)


def _columns(texts: list[str], num: int, sep: bool = True) -> Document:
    doc = Document()
    doc.sect.cols.num, doc.sect.cols.sep, doc.sect.cols.space = num, sep, 36.0
    runs: list[Any] = []
    for i, text in enumerate(texts):
        runs += [BreakItem(break_type="column")] if i else []
        runs.append(TextItem(text))
    doc.main.blocks = [Paragraph(runs=runs)]
    reindex(doc)
    return doc


def _dark_gaps(doc: Document) -> tuple[Any, list[tuple[float, int, int]]]:
    """(x in pt of the page, first and last dark row) of each line in a gap of the region."""
    canvas = WriterCanvasView(doc)
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas._paint_page_content(painter, rect, page)
    painter.end()
    px = canvas.pt_to_px(1.0)
    region, found = page.regions[0], []
    for col, following in zip(region.columns, region.columns[1:]):
        start = page.body_left + col.left + col.width
        end = page.body_left + following.left
        for x in range(int(start * px) + 2, int(end * px) - 2):
            rows = [y for y in range(image.height()) if image.pixelColor(x, y).lightness() < 128]
            if rows:
                found.append((x / px, rows[0], rows[-1]))
    return canvas, found


def test_the_line_of_the_file_is_between_its_columns(qapp: Any) -> None:
    canvas, found = _dark_gaps(read_docx(SEPARATOR))
    page = canvas.pagination.pages[0]
    region = page.regions[0]
    assert region.col_sep
    first, second = region.columns
    middle = page.body_left + (first.left + first.width + second.left) / 2.0
    assert 1 <= len(found) <= 2
    px = canvas.pt_to_px(1.0)
    for x, top, bottom in found:
        assert x == pytest.approx(middle, abs=1.0)
        assert top == pytest.approx((page.body_top + region.top) * px, abs=2)
        used = max(col.used_height for col in region.columns)
        assert bottom == pytest.approx((page.body_top + region.top + used) * px, abs=2)


def test_three_columns_have_two_lines(qapp: Any) -> None:
    _canvas, found = _dark_gaps(_columns(["a", "b", "c"], 3))
    assert len({round(x / 20.0) for x, _top, _bottom in found}) == 2


@pytest.mark.parametrize(
    ("texts", "num", "sep"),
    [(["a", "b"], 2, False), (["a"], 1, True), (["a"], 2, True)],
    ids=["no-separator", "one-column", "nothing-in-the-second"],
)
def test_no_line(qapp: Any, texts: list[str], num: int, sep: bool) -> None:
    canvas, found = _dark_gaps(_columns(texts, num, sep))
    assert not found
    assert canvas.pagination.pages[0].regions[0].col_sep is (sep and num > 1)
