# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Object hit-testing and dragging: behind-text click-through, cross-page and inline drag (#565)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    WrapMode,
)
from atboffice.modules.writer.views import float_edit

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 6


def _pic(name: str, float_pr: FloatProperties | None = None) -> PictureItem:
    return PictureItem(
        name=name,
        width=100.0,
        height=80.0,
        raw_data={"bytes": b"", "ext": "png"},
        image_part=f"media/{name}",
        float_pr=float_pr,
    )


def _canvas(doc: Document):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    reindex(doc)
    view = WriterCanvasView()
    view.resize(900, 700)
    view.set_document(doc)
    return view


def _first_line_point(page, para) -> QPointF:
    col = page.regions[0].columns[0]
    frag = next(f for f in col.fragments if f.paragraph is para)
    line = frag.lines[0]
    return QPointF(
        page.body_left + col.left + line.indent_left + 20.0,
        page.body_top + col.top + frag.top + line.top + line.height / 2,
    )


def test_click_on_text_over_behind_text_object_places_the_caret(qapp) -> None:
    mark = _pic(
        "mark.png",
        FloatProperties(
            wrap=WrapMode.BEHIND,
            behind=True,
            pos_h=PositionH(rel="margin", offset=0.0),
            pos_v=PositionV(rel="paragraph", offset=0.0),
        ),
    )
    para = Paragraph(runs=[TextItem(TEXT), mark])
    doc = Document()
    doc.main.blocks = [para]
    view = _canvas(doc)
    page = view.pagination.pages[0]
    pt = _first_line_point(page, para)
    fb = next(b for b in page.float_boxes if b.item is mark)
    assert fb.x <= pt.x() <= fb.x + fb.w and fb.y <= pt.y() <= fb.y + fb.h

    assert float_edit.float_at(page, pt).item is mark
    assert float_edit.float_at(page, pt, click_through_text=True) is None
    assert view._float_press(0, pt) is False  # the caret goes to the text
    assert view.selected_float() is None
    assert view._float_press(0, pt, ctrl=True) is True  # Ctrl+click reaches the object
    assert view.selected_float() is mark
    view._float_drag = None


def test_behind_text_object_without_text_on_top_is_still_hit(qapp) -> None:
    mark = _pic(
        "mark.png",
        FloatProperties(
            wrap=WrapMode.BEHIND,
            behind=True,
            pos_h=PositionH(rel="page", offset=10.0),
            pos_v=PositionV(rel="page", offset=500.0),
        ),
    )
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Short"), mark])]
    view = _canvas(doc)
    page = view.pagination.pages[0]
    fb = next(b for b in page.float_boxes if b.item is mark)
    pt = QPointF(fb.x + 5, fb.y + 5)
    assert float_edit.float_at(page, pt, click_through_text=True).item is mark


def test_dragging_a_float_across_a_page_boundary_keeps_it_under_the_pointer(qapp) -> None:
    pic = _pic(
        "float.png",
        FloatProperties(
            wrap=WrapMode.IN_FRONT,
            pos_h=PositionH(rel="column", offset=50.0),
            pos_v=PositionV(rel="paragraph", offset=0.0),
        ),
    )
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Anchor"), pic])] + [
        Paragraph(runs=[TextItem(f"Line {i}")]) for i in range(80)
    ]
    view = _canvas(doc)
    pages = view.pagination.pages
    assert len(pages) >= 2
    fb = next(b for b in pages[0].float_boxes if b.item is pic)
    grab = QPointF(fb.x + 10.0, fb.y + 10.0)
    assert view._float_press(0, grab)
    drop = QPointF(200.0, 300.0)  # on page 2
    view._float_release(drop, page_idx=1)

    pages = view.pagination.pages
    on_page = [i for i, pg in enumerate(pages) for b in pg.float_boxes if b.item is pic]
    assert on_page == [1]
    moved = next(b for b in pages[1].float_boxes if b.item is pic)
    assert moved.x == pytest.approx(drop.x() - 10.0, abs=0.5)
    assert moved.y == pytest.approx(drop.y() - 10.0, abs=0.5)
    assert view.history.can_undo()


def test_dragging_an_inline_picture_moves_it_in_the_text(qapp) -> None:
    pic = _pic("inline.png")
    pic.width, pic.height = 30.0, 20.0
    para = Paragraph(runs=[TextItem("Hello world and more words"), pic])
    doc = Document()
    doc.main.blocks = [para]
    view = _canvas(doc)
    page = view.pagination.pages[0]
    box = float_edit.box_for_item(page, pic, view._line_geometry)
    assert box is not None
    before = len(view.history)

    # Dropping it on itself changes nothing and records no undo step.
    assert view._float_press(0, QPointF(box.x + box.w / 2, box.y + box.h / 2))
    view._float_release(QPointF(box.x + box.w / 2 + 1, box.y + box.h / 2 + 1), page_idx=0)
    assert len(view.history) == before
    assert para.runs[-1] is pic

    # Dropping it at the start of the line moves it there in one undo step.
    col = page.regions[0].columns[0]
    frag = col.fragments[0]
    start = QPointF(
        page.body_left + col.left + frag.lines[0].indent_left + 0.5,
        page.body_top + col.top + frag.top + frag.lines[0].baseline - 2.0,
    )
    box = float_edit.box_for_item(view.pagination.pages[0], pic, view._line_geometry)
    assert view._float_press(0, QPointF(box.x + box.w / 2, box.y + box.h / 2))
    view._float_release(start, page_idx=0)
    assert para.runs[0] is pic
    assert len(view.history) == before + 1
    view.history.undo()
    assert doc.main.blocks[0].runs[-1].t == "picture" or isinstance(
        doc.main.blocks[0].runs[-1], PictureItem
    )


def test_apply_drag_on_inline_object_reports_no_change() -> None:
    pic = _pic("inline.png")
    drag = float_edit.FloatDrag(0, pic, None, QPointF(0, 0), (0.0, 0.0, 30.0, 20.0))
    assert float_edit.apply_drag(drag, QPointF(40.0, 40.0)) is False
