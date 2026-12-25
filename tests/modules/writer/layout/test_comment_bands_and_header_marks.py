# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Comment shading covers exactly the commented text, without gaps (#959)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.portions import decompose_paragraph_to_portions
from atboffice.modules.writer.models.document import (
    CommentRangeEnd,
    CommentRangeStart,
    CommentRefItem,
    Document,
    Paragraph,
    TextItem,
    reindex,
)
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

CRAFT = Path(__file__).resolve().parents[3] / "docs" / "word" / "craft"


def _craft_doc(name: str) -> Document:
    return read_docx((CRAFT / name).read_bytes())


def _shaded(doc: Document, p: Paragraph) -> str:
    return "".join(pt.text for pt in decompose_paragraph_to_portions(p, doc) if pt.comment_ids)


def test_comment_references_do_not_shift_the_ranges_after_them(qapp):
    p = Paragraph(
        runs=[
            TextItem(text="one "),
            *(CommentRangeStart(comment_id=i) for i in "12"),
            TextItem(text="two"),
            CommentRangeEnd(comment_id="1"),
            CommentRefItem(comment_id="1"),
            CommentRangeEnd(comment_id="2"),
            CommentRefItem(comment_id="2"),
            TextItem(text=" three "),
            CommentRangeStart(comment_id="3"),
            TextItem(text="four"),
            CommentRangeEnd(comment_id="3"),
            CommentRefItem(comment_id="3"),
            TextItem(text=" five"),
        ]
    )
    doc = Document()
    doc.main.blocks = [p]
    reindex(doc)
    portions = decompose_paragraph_to_portions(p, doc)
    assert [pt.text for pt in portions if pt.comment_ids] == ["two", "four"]
    # A reference takes one position in the paragraph, so the text after it must too.
    offsets = {pt.text: pt.char_offset for pt in portions if pt.text.strip()}
    assert offsets == {"one": 0, "two": 4, "three": 10, "four": 16, "five": 22}


def test_comment_of_the_reported_document_covers_one_word(qapp):
    doc = _craft_doc("openxml-sdk__7bff767f0b3d__Comment033.docx")
    shaded = [_shaded(doc, p) for p in doc.main.blocks if isinstance(p, Paragraph)]
    assert shaded[:6] == ["tables", "directly", "Set"] * 2


def test_comment_shading_leaves_the_list_label_out(qapp):
    doc = _craft_doc("openxml-sdk__f9de47fa6ebb__header.docx")
    p = next(p for p in doc.main.blocks if _shaded(doc, p).startswith("Remove VBA"))
    label = decompose_paragraph_to_portions(p, doc)[0]
    assert label.length == 0 and not label.comment_ids


@pytest.fixture
def canvas(qapp):
    view = WriterCanvasView()
    view.set_document(_craft_doc("openxml-sdk__f9de47fa6ebb__header.docx"))
    yield view
    view.deleteLater()


def test_comment_band_has_no_gaps_between_words(canvas):
    page = canvas.pagination.pages[0]
    line = next(
        ln
        for reg in page.regions
        for col in reg.columns
        for frag in col.fragments
        for ln in frag.lines or ()
        if "VBA" in "".join(p.text for p in ln.portions)
    )
    image = QImage(700, 40, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    canvas._paint_line_portions(painter, QRectF(0, 0, 700, 40), line, 0.3, 5.0, check_spell=False)
    painter.end()
    # A row above the letters: every pixel between the first and the last shaded one is alike.
    y = int(canvas.pt_to_px(5.0 + line.baseline - line.top - line.ascent)) + 2
    row = [image.pixel(x, y) for x in range(700)]
    inked = [x for x, colour in enumerate(row) if colour != 0xFFFFFFFF]
    assert len(inked) > 200
    odd = [x - inked[0] for x in inked[1:-1] if row[x] != row[inked[1]]]
    assert odd == []


def test_crop_mark_stays_behind_a_right_aligned_header(canvas):
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    right = canvas.pt_to_px(page.body_left + page.body_width)
    top = canvas.pt_to_px(page.section.mt)
    ink = canvas._header_footer_ink(rect, page)
    # The vertical arm of the mark crosses two header lines and the space between them.
    assert ink.contains(QRectF(right - 1, top - 14, 1, 14))
    left = canvas.pt_to_px(page.body_left)
    assert not ink.intersects(QRectF(left - 1, top - 14, 2, 14))
