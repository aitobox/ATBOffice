# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A VML polyline is filled unless it says otherwise, a line never is (#1157)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import _get_attr, read_docx
from atboffice.modules.writer.io.docx_shapes import parse_vml_shape
from atboffice.modules.writer.models.document import Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.vfs import etree as ET

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__033db5ce61f6__tdf112450_vml_polyline.docx"
)


def _parse(markup: str) -> ShapeItem:
    element = ET.fromstring(markup.replace(" ", ' xmlns:v="urn:schemas-microsoft-com:vml" ', 1))
    return parse_vml_shape(element, 10.0, 10.0, lambda *_: None, _get_attr)


def test_the_fills_of_the_file() -> None:
    shapes = {
        r.name: r.fill
        for p in read_docx(FIXTURE).main.blocks
        if isinstance(p, Paragraph)
        for r in p.runs
        if isinstance(r, ShapeItem)
    }
    assert shapes["Polyline with 3 corners 1"].kind == "none"
    for name, color in (("Polygon 4 corners 1", "#FFE4E1"), ("Polygon 4 corners 2", "#7FFFD4")):
        assert shapes[name].kind == "solid"
        assert shapes[name].color.upper() == color


def test_the_default_of_each_shape() -> None:
    assert _parse('<v:polyline points="0,0,9pt,9pt,0,9pt"/>').fill.kind == "solid"
    assert _parse('<v:line from="0,0" to="9pt,9pt"/>').fill.kind == "none"
    assert (
        _parse('<v:polyline points="0,0,9pt,9pt"><v:fill on="f"/></v:polyline>').fill.kind == "none"
    )


def test_the_polygons_are_painted(qapp: Any) -> None:
    canvas = WriterCanvasView(read_docx(FIXTURE))
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas._paint_page_content(painter, rect, page)
    painter.end()
    count = {"#ffe4e1": 0, "#7fffd4": 0}
    for y in range(image.height()):
        for x in range(image.width()):
            name = image.pixelColor(x, y).name()
            if name in count:
                count[name] += 1
    assert count["#ffe4e1"] > 1000
    assert count["#7fffd4"] > 3000
