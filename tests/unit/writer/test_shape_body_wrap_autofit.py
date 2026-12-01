# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML ``bodyPr/@wrap`` and autofit in floating text boxes (#477)."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_shapes import load_theme_colors, parse_wsp
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import layout_hf_story
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    Story,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.properties import ParagraphProperties
from atboffice.modules.writer.views.shape_painter import layout_shape_text
from atboffice.vfs import etree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"


def _wsp(body_pr: str) -> ShapeItem:
    el = ET.fromstring(f'<wps:wsp xmlns:a="{A}" xmlns:wps="{WPS}">{body_pr}</wps:wsp>')
    return parse_wsp(el, 5.05, 7.45, load_theme_colors(None), lambda _el, _blocks: None)


@pytest.mark.parametrize(
    ("body_pr", "wrap", "autofit"),
    [
        ('<wps:bodyPr wrap="none" lIns="0"><a:spAutoFit/></wps:bodyPr>', "none", "shape"),
        ('<wps:bodyPr wrap="square"><a:normAutofit/></wps:bodyPr>', "square", "norm"),
        ("<wps:bodyPr/>", "square", "none"),
        ("", "square", "none"),
    ],
)
def test_parse_body_wrap_and_autofit(body_pr: str, wrap: str, autofit: str) -> None:
    shape = _wsp(body_pr)
    assert shape.text_wrap == wrap
    assert shape.autofit == autofit


def _narrow_shape(text_runs: list, wrap: str = "none") -> ShapeItem:
    para = Paragraph(runs=text_runs, p_pr=ParagraphProperties(jc="center"))
    return ShapeItem(
        width=5.05,
        height=7.45,
        insets=(0.0, 0.0, 0.0, 0.0),
        text_wrap=wrap,
        autofit="shape",
        float_pr=FloatProperties(
            wrap=WrapMode.IN_FRONT,
            pos_h=PositionH(rel="page", offset=58.0),
            pos_v=PositionV(rel="page", offset=636.2),
        ),
        story=Story(kind="textbox", blocks=[para]),
    )


def _line_texts(shape: ShapeItem, doc: Document) -> list[str]:
    return [
        "".join(po.text for po in tb.layout.portions if po.text)
        for tb in layout_shape_text(shape, doc)
        if tb.kind == "line"
    ]


def test_wrap_none_keeps_multi_digit_number_on_one_line() -> None:
    doc = Document()
    assert _line_texts(_narrow_shape([TextItem(text="338")]), doc) == ["338"]


def test_wrap_square_still_wraps_in_narrow_shape() -> None:
    doc = Document()
    assert len(_line_texts(_narrow_shape([TextItem(text="338")], wrap="square"), doc)) > 1


def test_wrap_none_centered_overflow_grows_both_ways() -> None:
    doc = Document()
    shape = _narrow_shape([TextItem(text="338")])
    (tb,) = layout_shape_text(shape, doc)
    # Centred text wider than the box straddles the box centre.
    centre = tb.x + tb.layout.width / 2.0
    assert tb.x < 0.0
    assert abs(centre - shape.width / 2.0) < 0.5


def test_page_field_in_narrow_footer_shape_renders_on_one_line() -> None:
    doc = Document()
    runs = [
        FieldBeginItem(field_type="PAGE", instr=" PAGE "),
        FieldSeparateItem(),
        TextItem(text="1"),
        FieldEndItem(),
    ]
    shape = _narrow_shape(runs)
    story = Story(kind="footer", blocks=[Paragraph(runs=[shape])])
    hf = layout_hf_story(doc, story, doc.sect, 400.0, "footer", 700.0, page_number=21)
    (fb,) = hf.float_boxes
    assert _line_texts(fb.item, doc) == ["21"]


def _shape_doc() -> Document:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[_narrow_shape([TextItem(text="21")])])]
    reindex(doc)
    return doc


def _document_xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def test_new_shape_saves_wrap_none_and_autofit() -> None:
    xml = _document_xml(write_docx(_shape_doc()))
    assert 'wrap="none"' in xml
    assert "spAutoFit" in xml


def test_wrap_and_autofit_round_trip() -> None:
    first = write_docx(_shape_doc())
    doc = read_docx(first)
    shapes = [r for p in doc.main.blocks for r in p.runs if isinstance(r, ShapeItem)]
    assert shapes and shapes[0].text_wrap == "none" and shapes[0].autofit == "shape"
    # The loaded shape keeps its XML on a second save.
    xml = _document_xml(write_docx(doc))
    assert 'wrap="none"' in xml and "spAutoFit" in xml


def test_wrap_none_justified_text_is_measured_unstretched() -> None:
    doc = Document()
    # A line ending in a manual break is justified; the probe must not stretch it.
    shape = _narrow_shape([TextItem(text="1 2\n3 4")])
    shape.story.blocks[0].p_pr.jc = "both"
    tbs = layout_shape_text(shape, doc)
    assert len(tbs) == 2
    assert all(abs(tb.x) < 100.0 and tb.layout.width < 100.0 for tb in tbs)
