# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""SmartArt text has the font of the document's theme, not of its paragraphs (#1245)."""

from __future__ import annotations

from typing import Any

import pytest

from atboffice.modules.writer.io.docx_fonts import ThemeFonts
from atboffice.modules.writer.io.docx_graphics import smartart_from_drawing
from atboffice.modules.writer.layout.shape_text import layout_shape_text
from atboffice.modules.writer.models.document import Document, TextItem
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.vfs import etree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
DSP = "http://schemas.microsoft.com/office/drawing/2008/diagram"
FONTS = ThemeFonts(major="Cambria", minor="Calibri", minor_ea="SimSun")


def _box(
    font_ref: str = '<a:fontRef idx="minor"/>', run: str = "", fonts: ThemeFonts | None = FONTS
) -> ShapeItem:
    drawing = ET.fromstring(
        f'<dsp:drawing xmlns:dsp="{DSP}" xmlns:a="{A}"><dsp:spTree><dsp:sp modelId="1"><dsp:spPr>'
        '<a:xfrm><a:off x="0" y="0"/><a:ext cx="790965" cy="474579"/></a:xfrm>'
        '<a:prstGeom prst="rect"/></dsp:spPr>'
        f"<dsp:style>{font_ref}</dsp:style><dsp:txBody>"
        '<a:bodyPr lIns="80010" tIns="80010" rIns="80010" bIns="80010" anchor="ctr"/>'
        f'<a:p><a:r><a:rPr sz="2100">{run}</a:rPr><a:t>Three</a:t></a:r></a:p></dsp:txBody>'
        "</dsp:sp></dsp:spTree></dsp:drawing>"
    )
    group = smartart_from_drawing(drawing, 200.0, 100.0, {}, None, fonts)
    assert group is not None
    item = group.children[0].item
    assert isinstance(item, ShapeItem)
    return item


def _run(shape: ShapeItem) -> TextItem:
    assert shape.story is not None
    return next(r for r in shape.story.blocks[0].runs if isinstance(r, TextItem))


@pytest.mark.parametrize(
    ("font_ref", "run", "face"),
    [
        ('<a:fontRef idx="minor"/>', "", "Calibri"),
        ('<a:fontRef idx="major"/>', "", "Cambria"),
        ('<a:fontRef idx="minor"/>', '<a:latin typeface="+mj-lt"/>', "Cambria"),
        ('<a:fontRef idx="major"/>', '<a:latin typeface="+mn-lt"/>', "Calibri"),
        ('<a:fontRef idx="minor"/>', '<a:latin typeface="Arial"/>', "Arial"),
        ("", '<a:latin typeface="Times New Roman"/>', "Times New Roman"),
    ],
)
def test_the_font_of_a_label(font_ref: str, run: str, face: str) -> None:
    r_pr = _run(_box(font_ref, run)).r_pr
    assert (r_pr.font, r_pr.font_explicit) == (face, True)


def test_the_east_asian_font_comes_from_the_theme_too() -> None:
    assert _run(_box()).r_pr.font_ea == "SimSun"
    assert not _run(_box('<a:fontRef idx="major"/>')).r_pr.font_ea_explicit


def test_without_a_theme_font_the_document_decides() -> None:
    assert not _run(_box('<a:fontRef idx="none"/>')).r_pr.font_explicit
    assert not _run(_box(fonts=None)).r_pr.font_explicit


def test_a_label_fits_its_box_in_a_document_with_wide_letters(qapp: Any) -> None:
    doc = Document()
    doc.styles["Normal"].r_pr.font = "Courier New"
    doc.styles["Normal"].r_pr.font_explicit = True
    lines = [b for b in layout_shape_text(_box(), doc) if b.kind == "line"]
    assert ["".join(p.text for p in b.layout.portions) for b in lines] == ["Three"]
