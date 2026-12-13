# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire rendering parity with Word 2010 (Epic #633: #634, #635, #636)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_graphics import smartart_text_colors
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_shapes import load_theme_colors
from atboffice.modules.writer.models import Paragraph, ShapeItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.vfs import etree as ET

DOCX_DIR = Path(__file__).parent / "docs" / "word" / "docx"
SMARTART = DOCX_DIR / "libreoffice__tdf54095_SmartArtThemeTextColor.docx"
THEME = load_theme_colors(None)
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _render(canvas: WriterCanvasView, page_index: int = 0) -> QImage:
    page = canvas.pagination.pages[page_index]
    img = QImage(int(page.width) + 1, int(page.height) + 1, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    try:
        canvas.render_page_to_painter(p, page)
    finally:
        p.end()
    return img


def _diagram(doc) -> ShapeItem:
    (diagram,) = [
        r
        for b in doc.main.blocks
        if isinstance(b, Paragraph)
        for r in b.runs
        if isinstance(r, ShapeItem)
    ]
    return diagram


# --- #634 SmartArt text colors ------------------------------------------------


def test_smartart_text_colors_follow_colors_part_style_label() -> None:
    data = ET.fromstring(
        f'<dgm:dataModel xmlns:dgm="{DGM}"><dgm:ptLst>'
        '<dgm:pt modelId="{A}" type="pres"><dgm:prSet presStyleLbl="node1" '
        'presStyleIdx="0" presStyleCnt="2"/></dgm:pt>'
        '<dgm:pt modelId="{B}" type="pres"><dgm:prSet presStyleLbl="node1" '
        'presStyleIdx="1" presStyleCnt="2"/></dgm:pt>'
        '<dgm:pt modelId="{C}" type="pres"><dgm:prSet presStyleLbl="sibTrans2D1"/></dgm:pt>'
        "</dgm:ptLst></dgm:dataModel>"
    )
    colors = ET.fromstring(
        f'<dgm:colorsDef xmlns:dgm="{DGM}" xmlns:a="{A}">'
        '<dgm:styleLbl name="node1"><dgm:txFillClrLst meth="cycle">'
        '<a:schemeClr val="dk2"/><a:srgbClr val="FF0000"/></dgm:txFillClrLst></dgm:styleLbl>'
        "</dgm:colorsDef>"
    )
    got = smartart_text_colors(data, colors, THEME)
    assert got["{A}"].upper() == THEME["dk2"].upper()
    assert got["{B}"].upper() == "#FF0000"
    assert "{C}" not in got  # no text fill for that label: the drawing's fontRef stays
    assert smartart_text_colors(None, colors, THEME) == {}


def test_smartart_boxes_take_text_color_from_colors_part() -> None:
    diagram = _diagram(read_docx(SMARTART))
    boxes = [c.item for c in diagram.children]
    texts = [b.story.blocks[0].runs[0].text for b in boxes]
    assert texts == ["One", "Two", "Three"]
    # The cached drawing says lt1 (white on a white box); Word paints dk2 (#1F497D).
    assert {b.text_color.upper() for b in boxes} == {"#1F497D"}


def test_smartart_box_text_is_painted(qapp) -> None:
    canvas = WriterCanvasView(doc=read_docx(SMARTART))
    page = canvas.pagination.pages[0]
    (fb,) = [fb for fb in page.float_boxes if isinstance(fb.item, ShapeItem)]
    img = _render(canvas)
    for ch in fb.item.children:
        x0, y0 = fb.x + ch.x, fb.y + ch.y
        w, h = ch.item.width, ch.item.height
        dark = 0
        for yy in range(int(y0 + h * 0.25), int(y0 + h * 0.75)):
            for xx in range(int(x0 + w * 0.15), int(x0 + w * 0.85)):
                c = QColor(img.pixel(xx, yy))
                if c.blue() > c.red() + 40 and c.red() < 120:
                    dark += 1
        assert dark > 20, f"no dark-blue text inside box at {x0:.0f},{y0:.0f}"
