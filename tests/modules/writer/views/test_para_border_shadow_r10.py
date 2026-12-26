# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paragraph boxes with w:shadow have black strips right of and below them (#1091)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.properties import BorderProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.paragraph_frame import FrameLine, frame_shadows

SHADOW = Path(__file__).parents[3] / "docs/word/craft/libreoffice__0a655c701a14__para-shadow.docx"
SIDES = ("top", "left", "bottom", "right")


def _dark(doc: Document) -> tuple[float, list[int], list[int]]:
    """Pixels per point, and the dark rows below and columns right of the box's middle."""
    canvas = WriterCanvasView(doc)
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas._paint_page_content(painter, rect, page)
    painter.end()
    px = canvas.pt_to_px(1.0)
    column = page.regions[0].columns[0]
    frag = next(f for f in column.fragments if "B" in "".join(p.text for p in f.lines[0].portions))
    y = int((page.body_top + frag.top + frag.lines[0].height / 2.0) * px)
    x = image.width() // 2
    rows = [r for r in range(y, y + 40) if image.pixelColor(x, r).lightness() < 100]
    cols = [c for c in range(x, image.width()) if image.pixelColor(c, y).lightness() < 100]
    return px, rows, cols


def _boxed(shadow: bool) -> Document:
    doc = Document()
    para = Paragraph(runs=[TextItem("B")])
    para.p_pr.borders = {
        side: BorderProperties(val="single", sz=3.0, color="FF0000", space=1.0, shadow=shadow)
        for side in SIDES
    }
    doc.main.blocks = [para]
    reindex(doc)
    return doc


def test_the_box_of_the_file_has_its_shadow(qapp: Any) -> None:
    px, rows, cols = _dark(read_docx(SHADOW))
    # A border of 3 pt and a strip as wide beside it, without a gap
    for found in (rows, cols):
        assert found == list(range(found[0], found[-1] + 1))
        assert len(found) == pytest.approx(6.0 * px, abs=2)


def test_the_shadow_is_black_and_only_there_when_asked_for(qapp: Any) -> None:
    red = QColor("#FF0000").lightness()
    assert red > 100  # so that only the strips count as dark
    px, rows, cols = _dark(_boxed(True))
    assert len(rows) == pytest.approx(3.0 * px, abs=2)
    assert len(cols) == pytest.approx(3.0 * px, abs=2)
    assert _dark(_boxed(False))[1:] == ([], [])


def test_strips_start_a_border_away_from_the_corner() -> None:
    border = BorderProperties(val="single", sz=2.0, shadow=True)
    bottom = FrameLine(10.0, 50.0, 100.0, 50.0, border, "bottom")
    right = FrameLine(100.0, 20.0, 100.0, 50.0, border, "right")
    top = FrameLine(10.0, 20.0, 100.0, 20.0, border, "top")

    def width(bp: Any) -> float:
        return float(bp.sz)

    assert frame_shadows([top, bottom, right], width) == [
        (101.0, 21.0, 2.0, 30.0),
        (11.0, 51.0, 92.0, 2.0),
    ]
    assert frame_shadows([top, right], width) == [(101.0, 21.0, 2.0, 29.0)]
    assert frame_shadows([top], width) == []
