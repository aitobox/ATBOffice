# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The gutter of a right-to-left section is at the right (#1158)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import BreakItem, Document, Paragraph, TextItem

FIXTURE = Path(__file__).parents[3] / "docs/word/craft/libreoffice__aa5a39ffab6d__rtl-gutter.docx"


def _source(gutter: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, src.read(name).replace(b"<w:rtlGutter/>", gutter))
    return out.getvalue()


def _document_xml(doc: Document) -> str:
    data = write_docx(doc)
    assert isinstance(data, bytes)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("word/document.xml").decode()


def test_the_gutter_of_the_file_is_at_the_right(qapp: Any) -> None:
    doc = read_docx(FIXTURE)
    assert doc.sect.rtl_gutter
    page = paginate_document(doc).pages[0]
    assert (page.body_left, page.body_right) == pytest.approx((18.0, 72.0))
    line = page.regions[0].columns[0].fragments[0].p_layout.lines[0]
    assert page.body_left + line.indent_left + line.width == pytest.approx(page.width - 72.0)


@pytest.mark.parametrize(
    ("markup", "on"),
    [
        (b"<w:rtlGutter/>", True),
        (b'<w:rtlGutter w:val="1"/>', True),
        (b'<w:rtlGutter w:val="0"/>', False),
        (b"", False),
    ],
)
def test_the_element_is_read_and_written(markup: bytes, on: bool) -> None:
    doc = read_docx(_source(markup))
    assert doc.sect.rtl_gutter is on
    xml = _document_xml(doc)
    assert xml.count("rtlGutter") == int(on)
    if on:
        assert xml.index("<w:bidi/>") < xml.index("<w:rtlGutter/>") < xml.index("<w:docGrid")
    page = paginate_document(doc).pages[0]
    want = (18.0, 72.0) if on else (72.0, 18.0)
    assert (page.body_left, page.body_right) == pytest.approx(want)


@pytest.mark.parametrize(
    ("rtl", "odd", "even"),
    [(True, (20.0, 84.0), (84.0, 20.0)), (False, (74.0, 30.0), (30.0, 74.0))],
)
def test_mirrored_pages(
    qapp: Any, rtl: bool, odd: tuple[float, float], even: tuple[float, float]
) -> None:
    doc = Document()
    doc.main.blocks = [
        Paragraph(runs=[TextItem("one"), BreakItem(break_type="page"), TextItem("two")])
    ]
    doc.sect.ml, doc.sect.mr, doc.sect.gutter = 20.0, 30.0, 54.0
    doc.sect.rtl_gutter = rtl
    doc.settings["mirrorMargins"] = True
    pages = paginate_document(doc).pages
    assert (pages[0].body_left, pages[0].body_right) == pytest.approx(odd)
    assert (pages[1].body_left, pages[1].body_right) == pytest.approx(even)


def test_a_gutter_at_the_top_stays_there(qapp: Any) -> None:
    doc = read_docx(FIXTURE)
    doc.settings["gutterAtTop"] = True
    page = paginate_document(doc).pages[0]
    assert (page.body_left, page.body_right) == pytest.approx((18.0, 18.0))
    assert page.body_top == pytest.approx(36.0 + 54.0)
