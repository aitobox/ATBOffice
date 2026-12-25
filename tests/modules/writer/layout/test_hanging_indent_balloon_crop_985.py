# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""List hanging indents, formatting balloons and crop marks beside a boxed heading (#985)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout import revisions
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.properties import (
    IndentProperties,
    NumberingRef,
    ParagraphProperties,
    RevisionStamp,
    SpacingProperties,
)
from atboffice.modules.writer.models.styles import merge_p_props, resolve_p_props
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

CRAFT = Path(__file__).resolve().parents[3] / "docs" / "word" / "craft"
BULLETS = "openxml-sdk__bullet-complex.docx"


def _canvas(qtbot: Any, doc: Document) -> WriterCanvasView:
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.set_document(doc)
    return view


def _craft_doc(name: str) -> Document:
    return read_docx((CRAFT / name).read_bytes())


def _indents(data: bytes) -> list[dict[str, str]]:
    from atboffice.vfs import etree as ET

    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    return [{k.rsplit("}", 1)[1]: v for k, v in el.attrib.items()} for el in root.iter("{*}ind")]


def test_first_line_chars_zero_keeps_the_hanging_indent_of_the_list() -> None:
    doc = _craft_doc(BULLETS)
    items = [p for p in doc.main.blocks if p.p_pr.ind.first_line_chars_zero]
    assert len(items) == 13
    for p in items[:8]:
        ind = resolve_p_props(doc, p).ind
        assert (ind.left, ind.first_line) == (21.0, -21.0), p.runs[0]


def test_first_line_chars_zero_is_written_back() -> None:
    source = (CRAFT / BULLETS).read_bytes()
    assert _indents(source).count({"firstLineChars": "0"}) == 13
    assert _indents(write_docx(read_docx(source))) == _indents(source)


@pytest.mark.parametrize("num", [None, NumberingRef(id="0")])
def test_first_line_chars_zero_takes_back_an_indent_without_a_list(num: Any) -> None:
    style = ParagraphProperties(ind=IndentProperties(first_line=-21.0))
    direct = ParagraphProperties(num=num, ind=IndentProperties(first_line_chars_zero=True))
    assert merge_p_props(style, direct).ind.first_line == 0.0


def test_first_line_chars_zero_takes_back_a_first_line_indent_in_a_list() -> None:
    style = ParagraphProperties(num=NumberingRef(id="1"), ind=IndentProperties(first_line=21.0))
    direct = ParagraphProperties(ind=IndentProperties(first_line_chars_zero=True))
    assert merge_p_props(style, direct).ind.first_line == 0.0


def test_hanging_indent_goes_when_the_person_removes_it() -> None:
    doc = _craft_doc(BULLETS)
    p = next(p for p in doc.main.blocks if p.p_pr.ind.first_line_chars_zero)
    p.p_pr.ind.first_line, p.p_pr.ind.first_line_explicit = 0.0, True
    assert resolve_p_props(doc, p).ind.first_line == 0.0
    assert {"firstLine": "0"} in _indents(write_docx(doc))


def _balloon_colors(view: WriterCanvasView) -> set[str]:
    page = view.pagination.pages[0]
    rect = QRectF(0, 0, view.pt_to_px(page.width), view.pt_to_px(page.height))
    image = QImage(int(rect.width()) + 400, int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    view._paint_comments(painter, rect, page)
    painter.end()
    return {
        image.pixelColor(x, y).name()
        for x in range(int(rect.width()), image.width())
        for y in range(0, 400)
    }


def test_format_balloon_has_the_colour_of_the_authors_insertions(qtbot: Any) -> None:
    doc = _craft_doc("libreoffice__afa3522eeb39__accept-all-overlap.docx")
    view = _canvas(qtbot, doc)
    stamp = next(
        r.r_pr.chg for p in doc.main.blocks for r in p.runs if getattr(r.r_pr, "chg", None)
    )
    color = QColor(revisions.author_color(stamp, doc))
    comment_color = view._author_comment_color(stamp.author)
    painted = _balloon_colors(view)
    assert color != comment_color
    assert {color.name(), view._pale_tint(color).name()} <= painted
    assert comment_color.name() not in painted


def test_format_balloon_without_an_author_is_painted(qtbot: Any) -> None:
    run = TextItem("bold")
    run.r_pr.b = True
    run.r_pr.chg = RevisionStamp(author="", old={"b": False})
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[run])]
    assert len(_balloon_colors(_canvas(qtbot, doc))) > 1


def _marks(view: WriterCanvasView) -> tuple[QImage, QRectF]:
    """The crop marks of the first page alone, and the text area, in pixels."""
    page = view.pagination.pages[0]
    rect = QRectF(0, 0, view.pt_to_px(page.width), view.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    view._paint_page_crop_marks(painter, rect, page)
    painter.end()
    sect = page.section
    left, right = page.body_left, page.body_left + page.body_width
    px = view.pt_to_px
    return image, QRectF(px(left), px(sect.mt), px(right - left), px(page.height - 2 * sect.mt))


def _inked(image: QImage, x: float, y: float, reach: int) -> bool:
    return any(
        image.pixelColor(int(x) + dx, int(y) + dy) != QColor("white")
        for dx in range(-reach, reach + 1)
        for dy in range(-reach, reach + 1)
    )


def test_crop_mark_keeps_off_a_boxed_heading(qtbot: Any) -> None:
    doc = _craft_doc("openxml-sdk__38054008ad6d__style2.docx")
    heading = doc.main.blocks[0]
    heading.p_pr.sp = SpacingProperties(before=0.0, after=0.0, before_explicit=True)
    image, area = _marks(_canvas(qtbot, doc))
    for x in (area.left(), area.right()):
        assert not _inked(image, x, area.top(), 1)
        assert _inked(image, x, area.top() - 8, 2)  # the rest of the mark is still there


def test_crop_mark_is_whole_above_a_boxed_heading_with_space_before(qtbot: Any) -> None:
    """As in the Word 2010 screenshot: the heading starts 24pt below the marks."""
    image, area = _marks(_canvas(qtbot, _craft_doc("openxml-sdk__38054008ad6d__style2.docx")))
    for x in (area.left(), area.right()):
        assert _inked(image, x, area.top(), 1)


def test_crop_mark_is_whole_beside_plain_text(qtbot: Any) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("plain")])]
    image, area = _marks(_canvas(qtbot, doc))
    for x in (area.left(), area.right()):
        assert _inked(image, x, area.top(), 1)
