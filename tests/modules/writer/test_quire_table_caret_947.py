# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Up and Down in tables of headers, footers, footnotes and text boxes, and in tables over
many pages (#947)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.writer.models.document import (
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    Table,
    TextItem,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    LinkedTextBoxChain,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import create_simple_table


def _para(text: str = "") -> Paragraph:
    return Paragraph(runs=[TextItem(text)] if text else [])


def _table(rows: int, cols: int = 2, height: float = 0.0, v_align: str = "top") -> Table:
    table = create_simple_table(rows, cols, width=200.0)
    table.tbl_pr.layout = "fixed"
    for r, row in enumerate(table.rows):
        if height:
            row.tr_pr.h, row.tr_pr.h_rule = height, "atLeast"
        for c, cell in enumerate(row.cells):
            cell.blocks = [_para(f"{r}{'abc'[c]}")]
            cell.tc_pr.v_align = v_align
    return table


@pytest.fixture
def view_of(qtbot):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    def make(doc: Document):
        reindex(doc)
        view = WriterCanvasView()
        qtbot.addWidget(view)
        view.set_document(doc)
        return view

    return make


def _story_doc(where: str, blocks: list) -> Document:
    doc = Document()
    doc.main.blocks = [_para("body")]
    if where in ("hdr", "ftr"):
        doc.hf["r1"] = Story(kind=where, blocks=blocks)
        doc.sect.refs = {where: {"default": "r1"}}
    elif where == "fn":
        doc.fn["1"] = Story(kind="fn", blocks=blocks)
        doc.main.blocks[0].runs.append(NoteRefItem(kind="fn", note_id="1"))
    else:
        shape = ShapeItem(width=260.0, height=400.0)
        shape.float_pr = FloatProperties(wrap=WrapMode.SQUARE)
        shape.story = Story(kind="txbx", blocks=blocks)
        doc.main.blocks[0].runs.append(shape)
    return doc


def _walk(view, down: bool, steps: int) -> list[str]:
    ctl = view.controller
    out = []
    for _ in range(steps):
        (ctl.move_down if down else ctl.move_up)()
        out.append(ptext(ctl._paragraph_by_id(ctl.pos.para_id)))
    return out


@pytest.mark.parametrize("where", ["hdr", "ftr", "fn", "txbx"])
@pytest.mark.parametrize("v_align", ["top", "center"])
def test_up_and_down_cross_a_table_in_any_story(view_of, where, v_align) -> None:
    first, last = _para("first"), _para("last")
    view = view_of(_story_doc(where, [first, _table(3, 2, 60.0, v_align), last]))
    view.controller.set_pos(DocPos(first.id, 0))
    assert _walk(view, True, 4) == ["0a", "1a", "2a", "last"]
    assert _walk(view, False, 4) == ["2a", "1a", "0a", "first"]


@pytest.mark.parametrize("where", ["hdr", "txbx"])
def test_the_caret_stays_put_at_the_edge_of_the_story(view_of, where) -> None:
    table = _table(2)
    view = view_of(_story_doc(where, [table, _para("last")]))
    view.controller.set_pos(DocPos(table.rows[0].cells[1].blocks[0].id, 1))
    assert _walk(view, False, 2) == ["0b", "0b"]


def test_up_from_a_table_leaves_its_footnote_for_the_one_above(view_of) -> None:
    table = _table(2)
    doc = _story_doc("fn", [_para("note one")])
    doc.fn["2"] = Story(kind="fn", blocks=[table, _para("end")])
    doc.main.blocks[0].runs.append(NoteRefItem(kind="fn", note_id="2"))
    view = view_of(doc)
    view.controller.set_pos(DocPos(table.rows[1].cells[0].blocks[0].id, 0))
    assert _walk(view, False, 2) == ["0a", "note one"]


def test_a_table_in_a_footnote_takes_room_and_can_be_clicked(view_of) -> None:
    table = _table(3, 2, 30.0)
    view = view_of(_story_doc("fn", [_para("note"), table, _para("end")]))
    page = view.pagination.pages[0]
    area = page.footnote_area
    (frag,) = [f for f in area.fragments if f.table_layout is not None]
    assert frag.height >= 90.0
    assert area.fragments[-1].top >= frag.top + frag.height
    assert area.y + area.height == pytest.approx(page.height - page.body_bottom_gap, abs=1.0)
    cell = table.rows[1].cells[1].blocks[0]
    ctl = view.controller
    at, pt, height = ctl.pos_to_canvas(DocPos(cell.id, 1))
    assert at == 0 and pt.y() > area.y + frag.top + 29.0
    assert ctl.canvas_to_pos(0, QPointF(pt.x(), pt.y() + height / 2)) == DocPos(cell.id, 1)


def test_a_footnote_table_too_tall_for_the_page_leaves_the_notes_on_it(view_of) -> None:
    view = view_of(_story_doc("fn", [_para("note"), _table(40, 2, 40.0), _para("end")]))
    page = view.pagination.pages[0]
    area = page.footnote_area
    assert area.y > page.body_top
    assert [ptext(f.paragraph) for f in area.fragments] == ["note", "end"]


def test_the_caret_goes_through_a_table_in_linked_text_boxes(view_of) -> None:
    first, last = _para("first"), _para("last")
    doc = _story_doc("txbx", [first, _table(2), last])
    head = doc.main.blocks[0].runs[-1]
    head.chain = LinkedTextBoxChain("c", 0)
    tail = ShapeItem(width=260.0, height=100.0)
    tail.float_pr = FloatProperties(wrap=WrapMode.SQUARE, pos_v=PositionV(offset=450.0))
    tail.story = Story(kind="txbx", blocks=[])
    tail.chain = LinkedTextBoxChain("c", 1)
    doc.main.blocks[0].runs.append(tail)
    view = view_of(doc)
    view.controller.set_pos(DocPos(first.id, 0))
    assert "last" in _walk(view, True, 8)
    assert _walk(view, False, 8)[-1] == "first"


def test_a_table_over_many_pages_keeps_every_cell_in_reach(view_of) -> None:
    table = _table(3, 2)
    tall, short = table.rows[1].cells
    tall.blocks = [_para(f"line {i}") for i in range(180)]
    end = _para("end")
    doc = Document()
    doc.main.blocks = [table, end]
    view = view_of(doc)
    ctl = view.controller
    assert len(view.pagination.pages) >= 4
    # Beside the tall cell: its neighbour is on the first page, the next row on the last.
    short.blocks = [_para("one"), _para("two")]
    ctl.repaginate_and_refresh()
    ctl.set_pos(DocPos(short.blocks[1].id, 0))
    assert _walk(view, True, 2) == ["2b", "end"]
    ctl.set_pos(DocPos(table.rows[2].cells[1].blocks[0].id, 0))
    assert _walk(view, False, 3) == ["two", "one", "0b"]
    ctl.set_pos(DocPos(tall.blocks[0].id, 0))
    lines = _walk(view, True, 181)
    assert lines == [f"line {i}" for i in range(1, 180)] + ["2a", "end"]


def test_a_merged_cell_over_many_pages_is_entered_at_its_last_line(view_of) -> None:
    table = _table(6, 2, 330.0)
    for row in table.rows[1:5]:
        row.cells[0].tc_pr.v_merge = "continue"
        row.cells[0].blocks = [_para()]
    table.rows[1].cells[0].tc_pr.v_merge = "restart"
    table.rows[1].cells[0].blocks = [_para("m1"), _para("m2")]
    doc = Document()
    doc.main.blocks = [table, _para("end")]
    view = view_of(doc)
    ctl = view.controller
    ctl.set_pos(DocPos(table.rows[5].cells[0].blocks[0].id, 0))
    assert ctl.pos_to_canvas(ctl.pos)[0] >= 2
    assert _walk(view, False, 3) == ["m2", "m1", "0a"]
    assert _walk(view, True, 3) == ["m1", "m2", "5a"]
