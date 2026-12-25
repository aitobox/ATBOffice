# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""There is a place for the caret below a table on its own page (#944)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt

from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    SectionProperties,
    Table,
    TextItem,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import ParagraphProperties
from atboffice.modules.writer.models.table import create_simple_table, insert_table_at


def _para(text: str = "", **p_pr) -> Paragraph:
    return Paragraph(runs=[TextItem(text)] if text else [], p_pr=ParagraphProperties(**p_pr))


def _doc(*blocks) -> Document:
    doc = Document()
    doc.main.blocks = list(blocks)
    reindex(doc)
    return doc


def _shape(blocks) -> list[str]:
    return ["T" if isinstance(b, Table) else ptext(b).strip() for b in blocks]


@pytest.fixture
def view_of(qtbot):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    def make(*blocks):
        view = WriterCanvasView()
        qtbot.addWidget(view)
        view.resize(1000, 1200)
        view.set_document(_doc(*blocks))
        view.show()
        return view

    return make


def _next_page(kind: str) -> Paragraph:
    if kind == "property":
        return _para("page two", page_break_before=True)
    return Paragraph(runs=[BreakItem(break_type="page"), TextItem("page two")])


@pytest.mark.parametrize("kind", ["property", "break"])
@pytest.mark.parametrize("offset", [0, 8])
def test_down_from_a_table_before_a_page_break_stays_on_the_page(view_of, kind, offset) -> None:
    para = _para("page one")
    view = view_of(para, _next_page(kind))
    ctl = view.controller
    ctl.set_pos(DocPos(para.id, offset))
    view.insert_table(3, 3)
    assert _shape(view.doc.main.blocks) == ["page one", "T", "", "page two"]
    below = view.doc.main.blocks[2]
    for _ in range(3):
        ctl.move_down()
    assert ctl.pos.para_id == below.id
    assert ctl.pos_to_canvas(ctl.pos)[0] == 0
    if kind == "property":  # the break character itself is on a line below this one
        assert ctl.canvas_to_pos(0, QPointF(150.0, 400.0)).para_id == below.id
    view.undo()
    assert _shape(view.doc.main.blocks) == ["page one", "page two"]


def test_a_page_break_from_the_style_counts() -> None:
    doc = _doc(_para("one"), _para("two", style="Heading1"))
    style = next(iter(doc.styles.values()))
    style = type(style)(**{**vars(style), "id": "Chapter", "based_on": None})
    style.p_pr = ParagraphProperties(page_break_before=True)
    doc.styles["Chapter"] = style
    doc.main.blocks[1].p_pr.style = "Chapter"
    assert insert_table_at(doc, doc.main.blocks[0], 3, create_simple_table(1, 1))
    assert _shape(doc.main.blocks) == ["one", "T", "", "two"]


def test_ordinary_text_after_the_table_gets_no_extra_paragraph() -> None:
    doc = _doc(_para("one"), Paragraph(runs=[TextItem("two"), BreakItem(break_type="page")]))
    assert insert_table_at(doc, doc.main.blocks[0], 3, create_simple_table(1, 1))
    assert _shape(doc.main.blocks) == ["one", "T", "two"]


@pytest.mark.parametrize("offset", [0, 3])
def test_a_table_at_the_end_of_a_section_stays_in_it(offset) -> None:
    para = _para("one")
    para.sect = sect = SectionProperties()
    doc = _doc(para, _para("next section"))
    assert insert_table_at(doc, para, offset, create_simple_table(1, 1))
    assert _shape(doc.main.blocks) == ["one", "T", "", "next section"]
    assert para.sect is None
    assert doc.main.blocks[2].sect is sect


def _viewport_point(view, page: int, x: float, y: float) -> QPoint:
    rect = view.page_rect_canvas(page)
    scale = rect.width() / view.pagination.pages[page].width
    corner = rect.topLeft() + QPointF(x * scale, y * scale)
    return view.canvas_to_viewport(corner).toPoint()


def _table_end(view) -> float:
    page = view.pagination.pages[0]
    col = page.regions[0].columns[0]
    return page.body_top + col.top + col.fragments[-1].top + col.fragments[-1].height


def test_a_double_click_below_a_table_that_ends_the_page_starts_a_paragraph(view_of, qtbot) -> None:
    view = view_of(_para("one"), create_simple_table(2, 2), _next_page("property"))
    before = _shape(view.doc.main.blocks)
    x, y = 200.0, _table_end(view) + 60.0
    view.controller.set_pos(DocPos(view.doc.main.blocks[0].id, 0))
    at = _viewport_point(view, 0, x, y)
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=at)
    assert _shape(view.doc.main.blocks) == before  # a click alone changes nothing
    qtbot.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=at)
    ctl = view.controller
    assert _shape(view.doc.main.blocks) == ["one", "T", "", "page two"]
    assert ctl.pos == DocPos(view.doc.main.blocks[2].id, 0)
    page, pt, _h = ctl.pos_to_canvas(ctl.pos)
    assert page == 0 and pt.y() >= _table_end(view) - 60.0
    ctl.type_text("below")
    assert ptext(view.doc.main.blocks[2]) == "below"
    view.undo()
    view.undo()
    assert _shape(view.doc.main.blocks) == before


def test_no_paragraph_is_made_where_there_is_text_or_no_room(view_of) -> None:
    view = view_of(_para("one"), create_simple_table(2, 2), _para("two"))
    assert not view.controller.type_below_table(0, QPointF(200.0, 500.0))

    tall = create_simple_table(80, 1)  # it goes on on the next page
    view = view_of(tall, _para("end"))
    page = view.pagination.pages[0]
    bottom = page.height - page.body_bottom_gap - 0.5
    assert not view.controller.type_below_table(0, QPointF(200.0, bottom))

    view = view_of(_para("one"), create_simple_table(2, 2), _next_page("property"))
    end = _table_end(view)
    assert not view.controller.type_below_table(0, QPointF(200.0, end - 5.0))
    assert not view.controller.type_below_table(0, QPointF(20.0, end + 60.0))  # in the margin
    assert not view.controller.type_below_table(1, QPointF(200.0, end + 60.0))


def test_a_tracked_paragraph_below_a_table_is_an_insertion(view_of) -> None:
    view = view_of(_para("one"), create_simple_table(2, 2), _next_page("property"))
    view.doc.settings["track"] = True
    assert view.controller.type_below_table(0, QPointF(200.0, _table_end(view) + 60.0))
    assert view.doc.main.blocks[2].mark_ins is not None
