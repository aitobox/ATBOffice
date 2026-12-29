# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Right-to-left list items: number, indents and wrapped lines from the right (#1202)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import PageFragment
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.properties import NumberingRef, RunProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos

FIXTURE = (
    Path(__file__).parents[3] / "docs/word/craft/libreoffice__1b1486ce185f__tdf87533_bidi.docx"
)
HEBREW = "שלום עולם זה משפט ארוך שנמשך על פני כמה שורות " * 6


def _view(qtbot: Any, doc: Document) -> WriterCanvasView:
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    return view


def _fragments(view: WriterCanvasView) -> list[PageFragment]:
    return list(view.pagination.pages[0].regions[0].columns[0].fragments)


def _edges(view: WriterCanvasView, line: Any) -> tuple[float, float]:
    """Left and right end of the text of ``line`` without its number, in column points."""
    geom = view._line_geometry(line)
    slots = [s for s in geom.slots if s.portion.length]
    k = view.pt_to_px(1.0)
    return (
        line.indent_left + min(s.x for s in slots) / k,
        line.indent_left + max(s.x + s.advance for s in slots) / k,
    )


def _list_doc(text: str, *, bidi: bool = True, fmt: str = "decimal", jc: str = "left") -> Document:
    doc = Document()
    level = {"ilvl": 0, "start": 1, "fmt": fmt, "text": "%1." if fmt != "bullet" else "•"}
    level |= {"jc": "left", "suff": "tab", "ind": {"l": 36.0, "fl": -18.0}}
    doc.numbering = {
        "abs": {"0": {"id": "0", "levels": [dict(level) for _ in range(9)]}},
        "nums": {"1": {"id": "1", "abs": "0", "ov": {}}},
    }
    para = Paragraph(runs=[TextItem(text, r_pr=RunProperties(rtl=bidi))] if text else [])
    para.p_pr.bidi = bidi
    para.p_pr.num = NumberingRef(id="1", lvl=0)
    para.p_pr.ind.left, para.p_pr.ind.first_line = 36.0, -18.0
    para.p_pr.jc = jc
    doc.main.blocks = [para]
    reindex(doc)
    return doc


def test_the_bullets_of_the_file_are_on_the_right(qtbot: Any) -> None:
    view = _view(qtbot, read_docx(FIXTURE))
    width = view.pagination.pages[0].body_width
    items = [f for f in _fragments(view) if f.paragraph is not None and f.paragraph.label]
    assert len(items) == 3
    for frag in items:
        for n, line in enumerate(frag.lines):
            geom = view._line_geometry(line)
            assert geom.mode == "rtl"
            left, right = _edges(view, line)
            assert right == pytest.approx(width - 36.0, abs=1.0)
            assert left > -1.0
            assert (geom.rtl_label is not None) == (n == 0)
            if geom.rtl_label is not None:
                slot = geom.rtl_label[0]
                end = line.indent_left + (slot.x + slot.advance) / view.pt_to_px(1.0)
                assert end == pytest.approx(width - 18.0, abs=0.5)


def test_wrapped_lines_are_spread_to_both_margins(qtbot: Any) -> None:
    view = _view(qtbot, read_docx(FIXTURE))
    width = view.pagination.pages[0].body_width
    spread = [
        line for f in _fragments(view) for line in f.lines if line.is_rtl and line.jc == "both"
    ]
    assert len(spread) >= 4
    for line in spread:
        assert _edges(view, line)[0] == pytest.approx(0.0, abs=1.5)
        assert line.indent_left + line.width + line.indent_right == pytest.approx(width)


def test_the_bullet_is_painted(qtbot: Any) -> None:
    view = _view(qtbot, _list_doc("שלום", fmt="bullet"))
    line = _fragments(view)[0].lines[0]
    slot = view._line_geometry(line).rtl_label[0]  # type: ignore[index]
    image = QImage(1000, 60, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    view._paint_line_portions(painter, QRectF(0, 0, 1000, 60), line, line.indent_left, 5.0)
    painter.end()
    dark = [
        x
        for x in range(1000)
        if any(QColor(image.pixel(x, y)).lightness() < 128 for y in range(60))
    ]
    at = view.pt_to_px(line.indent_left) + slot.x
    assert at <= max(dark) <= at + slot.advance


def test_caret_and_clicks_follow_the_text(qtbot: Any) -> None:
    view = _view(qtbot, _list_doc(HEBREW, jc="both"))
    for line in _fragments(view)[0].lines:
        geom = view._line_geometry(line)
        first = next(s.portion.char_offset for s in geom.slots if s.portion.length)
        for offset in range(first, first + 20):
            assert geom.x_to_offset(geom.offset_to_x(offset)) == offset
        xs = [geom.offset_to_x(o) for o in range(first, first + 20)]
        assert xs == sorted(xs, reverse=True)


def test_an_item_without_text_has_its_number_and_caret_on_the_right(qtbot: Any) -> None:
    doc = _list_doc("")
    view = _view(qtbot, doc)
    page, line = view.pagination.pages[0], _fragments(view)[0].lines[0]
    geom = view._line_geometry(line)
    assert geom.rtl_label is not None and geom.x_to_offset(0.0) == 0
    _page, point, _h = view.controller.pos_to_canvas(DocPos(doc.main.blocks[0].id, 0))
    want = page.body_left + page.body_width - 36.0
    start = line.indent_left + geom.offset_to_x(0) / view.pt_to_px(1.0)
    assert page.body_left + start == pytest.approx(want, abs=0.5)
    assert point.x() > page.width / 2
    image = QImage(1000, 60, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    view._paint_line_portions(painter, QRectF(0, 0, 1000, 60), line, line.indent_left, 5.0)
    painter.end()


@pytest.mark.parametrize("fmt", ["decimal", "bullet"])
def test_left_to_right_lists_stay_as_they_were(qtbot: Any, fmt: str) -> None:
    view = _view(qtbot, _list_doc("Some words that wrap. " * 12, bidi=False, fmt=fmt))
    lines = _fragments(view)[0].lines
    assert [ln.indent_left for ln in lines[:2]] == [18.0, 36.0]
    geom = view._line_geometry(lines[0])
    assert geom.mode == "normal" and geom.rtl_label is None and geom.slots[0].x == 0.0


def test_right_to_left_text_outside_lists_keeps_its_indents(qtbot: Any) -> None:
    doc = _list_doc(HEBREW)
    doc.main.blocks[0].p_pr.num = None
    reindex(doc)
    view = _view(qtbot, doc)
    width = view.pagination.pages[0].body_width
    for line in _fragments(view)[0].lines:
        assert line.indent_right == 0.0
        assert line.indent_left + line.width == pytest.approx(width)
