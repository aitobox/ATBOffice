# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lines beside objects: clicks, the first-line indent, and many objects at once (#934)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.layout.wrap import FloatBox
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapDist,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.models.position import DocPos

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 8
CJK = "中文段落首行缩进两个字符并且环绕图片排列文字" * 10


def _box(x: float, y: float, w: float, h: float) -> FloatBox:
    return FloatBox(x, y, w, h, WrapMode.SQUARE, WrapSide.BOTH, WrapDist(0, 0, 9, 9))


def _lines(text: str, boxes: list[FloatBox], left: float = 0.0, first: float = 0.0):
    para = Paragraph(runs=[TextItem(text)])
    para.p_pr.ind.left, para.p_pr.ind.first_line = left, first
    return layout_paragraph(para, 432.0, doc=Document(), float_boxes=boxes).lines


def test_a_click_right_of_a_centred_float_stays_right_of_it(qtbot) -> None:
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    shape = ShapeItem(width=100.0, height=80.0)
    shape.float_pr = FloatProperties(
        wrap=WrapMode.SQUARE,
        side=WrapSide.BOTH,
        pos_h=PositionH(rel="column", align="center"),
        pos_v=PositionV(rel="paragraph", offset=0.0),
    )
    para = Paragraph(runs=[shape, TextItem(TEXT)])
    doc = Document()
    doc.main.blocks = [para]
    reindex(doc)
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.set_document(doc)
    ctl = view.controller
    page = view.pagination.pages[0]
    col = page.regions[0].columns[0]
    frag = col.fragments[0]
    left, right = frag.lines[0], frag.lines[1]
    assert left.top == right.top
    x0 = page.body_left + col.left
    y = page.body_top + col.top + frag.top + left.top + left.height / 2
    for line in (left, right):
        first = line.portions[0].char_offset
        last = line.portions[-1].char_offset + line.portions[-1].length
        middle = x0 + line.indent_left + line.width / 2
        assert first < ctl.canvas_to_pos(0, QPointF(middle, y)).offset < last
    # Past the end of the row, and down through the rows on the right side.
    last = right.portions[-1].char_offset + right.portions[-1].length
    assert ctl.canvas_to_pos(0, QPointF(page.width, y)).offset >= last - 1
    ctl.set_pos(DocPos(para.id, right.portions[0].char_offset + 3))
    ctl.move_down()
    _page, pt, _h = ctl.pos_to_canvas(ctl.pos)
    assert pt.x() >= x0 + right.indent_left
    assert pt.y() > page.body_top + frag.top + left.top


@pytest.mark.parametrize(
    ("left", "first", "want_first", "want_next"),
    [
        (0.0, 24.0, 109.0, 109.0),  # the indent ends behind the object
        (0.0, 130.0, 130.0, 109.0),  # it reaches past the object
        (120.0, 24.0, 144.0, 120.0),
        (24.0, -24.0, 109.0, 109.0),  # hanging
        (130.0, -10.0, 120.0, 130.0),
    ],
)
def test_the_first_line_indent_counts_from_the_paragraph(
    left, first, want_first, want_next
) -> None:
    lines = _lines(CJK, [_box(0.0, 0.0, 100.0, 60.0)], left, first)
    assert lines[0].indent_left == pytest.approx(want_first)
    assert lines[1].indent_left == pytest.approx(want_next)


@pytest.mark.parametrize("count", [3, 12, 40])
def test_text_goes_below_any_number_of_stacked_objects(count) -> None:
    boxes = [_box(0.0, 20.0 * i, 432.0, 20.0) for i in range(count)]
    lines = _lines(TEXT, boxes)
    assert lines[0].top == pytest.approx(20.0 * count, abs=0.02)


def test_no_line_overlaps_one_of_many_staggered_objects() -> None:
    boxes = [_box(25.0 * (i % 5), 30.0 * i, 300.0, 24.0) for i in range(15)]
    for line in _lines(TEXT, boxes):
        for fb in boxes:
            if line.top + line.height > fb.y + 0.01 and line.top < fb.y + fb.h - 0.01:
                assert (
                    line.indent_left + line.width <= fb.x + 0.01
                    or line.indent_left >= fb.x + fb.w - 0.01
                )
