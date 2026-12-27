# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table cells whose text runs up or down the page (w:textDirection, #1108)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.cell_direction import TurnedFrame, turned_frame
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.table_layout import (
    CellLayout,
    TableLayout,
    layout_table,
    split_table_for_page,
)
from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.modules.writer.views.doc_actions import new_hf_story
from atboffice.modules.writer.views.float_edit import inline_boxes

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__819243e935d5__table-btlr-center.docx"


def _table(direction: str | None, text: str = "hello", height: float | None = 90.0) -> Any:
    doc = Document()
    table = create_simple_table(2, 2, col_widths=[60.0, 120.0])
    cell = table.rows[0].cells[0]
    cell.blocks = [Paragraph(runs=[TextItem(text)])]
    cell.tc_pr.text_direction = direction
    if height is not None:
        table.rows[0].tr_pr.h, table.rows[0].tr_pr.h_rule = height, "atLeast"
    doc.main.blocks = [Paragraph(), table, Paragraph()]
    reindex(doc)
    return doc, table, cell


def _texts(cl: CellLayout) -> list[str]:
    return [
        "".join(po.text for po in ln.portions) for pl in cl.paragraphs_layout for ln in pl.lines
    ]


def _drawn_table(view: WriterCanvasView) -> tuple[TableLayout, float, float]:
    page = view.pagination.pages[0]
    col = page.regions[0].columns[0]
    frag = next(f for f in col.fragments if f.table_layout)
    tl = frag.table_layout
    return tl, page.body_left + col.left + tl.x, page.body_top + col.top + frag.top


def test_file_wraps_as_in_word_and_its_empty_rows_stay_low() -> None:
    doc = read_docx(FIXTURE)
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    tl = layout_table(table, 468.0, doc)
    assert all(row.height == pytest.approx(2.15) for row in tl.rows)
    cl = tl.rows[1].cells[0]
    assert cl.text_direction == "btLr"
    assert _texts(cl) == ["he", "llo"]
    lines = cl.paragraphs_layout[0].lines
    room = cl.height - cl.mar_l - cl.mar_r
    assert all(ln.indent_left == pytest.approx((room - ln.width) / 2, abs=0.1) for ln in lines)


def test_an_empty_cell_that_shows_its_mark_keeps_its_height() -> None:
    doc = read_docx(FIXTURE)
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    table.rows[0].cells[0].tc_pr.hide_mark = None
    assert layout_table(table, 468.0, doc).rows[0].height > 12.0


@pytest.mark.parametrize("up", [True, False])
def test_points_of_the_lying_cell_and_the_page(up: bool) -> None:
    frame = TurnedFrame(10.0, 20.0, 40.0, 100.0, up)
    assert frame.to_page(10.0, 20.0) == ((10.0, 120.0) if up else (50.0, 20.0))
    for point in ((10.0, 20.0), (35.0, 31.0), (110.0, 60.0)):
        assert frame.from_page(*frame.to_page(*point)) == pytest.approx(point)


@pytest.mark.parametrize("direction", ["btLr", "tbRl", "tbRlV"])
def test_lines_are_as_long_as_the_cell_is_tall(direction: str) -> None:
    doc, table, _cell = _table(direction, "one two three four five", 90.0)
    row = layout_table(table, 468.0, doc).rows[0]
    assert row.height == pytest.approx(90.0)
    assert len(_texts(row.cells[0])) == 2  # one line would be longer than 90 points


def test_an_automatic_row_holds_the_longest_word() -> None:
    doc, table, _cell = _table("btLr", "a remarkable word", None)
    row = layout_table(table, 468.0, doc).rows[0]
    assert "remarkable" in {t.strip() for t in _texts(row.cells[0])}


@pytest.mark.parametrize("v_align", ["top", "center", "bottom"])
def test_v_align_shares_out_the_width(v_align: str) -> None:
    doc, table, cell = _table("btLr")
    cell.tc_pr.v_align, cell.tc_pr.v_align_explicit = v_align, True
    cl = layout_table(table, 468.0, doc).rows[0].cells[0]
    free = cl.width - cl.content_height
    assert free > 0
    share = {"top": 0.0, "center": 0.5, "bottom": 1.0}[v_align]
    assert cl.content_offset_y == pytest.approx(free * share)


@pytest.mark.parametrize("direction", [None, "lrTb", "lrTbV"])
def test_other_directions_are_laid_out_as_before(direction: str | None) -> None:
    doc, table, _cell = _table(direction)
    cl = layout_table(table, 468.0, doc).rows[0].cells[0]
    assert turned_frame(cl, 0.0, 0.0) is None
    assert (cl.mar_l, cl.mar_r, _texts(cl)) == (5.4, 5.4, ["hello"])


def test_a_change_of_direction_is_laid_out_again() -> None:
    doc, _table_, cell = _table(None)
    paginate_document(doc)
    cell.tc_pr.text_direction = "tbRl"
    frags = paginate_document(doc).pages[0].regions[0].columns[0].fragments
    (tl,) = [f.table_layout for f in frags if f.table_layout]
    assert tl.rows[0].cells[0].text_direction == "tbRl"


def test_a_label_beside_a_long_row_stays_on_the_first_page() -> None:
    doc, table, cell = _table("btLr", "Label", None)
    cell.blocks[0].p_pr.align("center")
    table.rows[0].cells[1].blocks = [Paragraph(runs=[TextItem(f"line {i}")]) for i in range(40)]
    reindex(doc)
    whole = layout_table(table, 468.0, doc)
    first, row = split_table_for_page(whole, 0, 200.0)
    assert first is not None and row == 0
    label = first.rows[0].cells[0]
    line = label.paragraphs_layout[0].lines[0]
    middle = label.mar_l + line.indent_left + line.width / 2
    assert middle == pytest.approx(label.height / 2, abs=1.0)
    rest, _row = split_table_for_page(
        whole, 0, 2000.0, is_first_page=False, start_cell_state=first.continuation_cell_state
    )
    assert rest is not None and _texts(rest.rows[0].cells[0]) == []
    # The layout both pages came from is untouched.
    assert whole.rows[0].cells[0].paragraphs_layout[0].lines[0].indent_left > line.indent_left


@pytest.mark.parametrize("direction", ["btLr", "tbRl"])
def test_caret_and_clicks_follow_the_turned_text(qtbot: Any, direction: str) -> None:
    doc, _table_, cell = _table(direction, "hello world")
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    view.resize(900, 700)
    view.show()
    tl, x, y = _drawn_table(view)
    cl = tl.rows[0].cells[0]
    tops = []
    for offset in (1, 5, 9):
        pos = DocPos(cell.blocks[0].id, offset)
        page, start, end = view.caret_line(pos)
        assert start.y() == pytest.approx(end.y())  # it lies across the line
        assert x <= min(start.x(), end.x()) and max(start.x(), end.x()) <= x + cl.width
        assert y <= start.y() <= y + cl.height
        middle = QPointF((start.x() + end.x()) / 2, start.y())
        assert view.controller.canvas_to_pos(page, middle) == pos
        tops.append(start.y())
    assert tops == sorted(tops, reverse=direction == "btLr")
    view.controller.set_pos(DocPos(cell.blocks[0].id, 5))
    rect = view._caret_viewport_rect()
    assert rect.width() > rect.height() == 2


def test_text_is_painted_along_the_height_of_the_cell(qtbot: Any) -> None:
    doc, _table_, cell = _table("btLr", "mmmmmm")
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    view.resize(900, 700)
    view.show()
    view.controller.selection = Selection(
        DocPos(cell.blocks[0].id, 0), DocPos(cell.blocks[0].id, 6)
    )
    tl, x, y = _drawn_table(view)
    cl = tl.rows[0].cells[0]
    image = view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    origin = view.page_rect_canvas(0).topLeft() - QPointF(
        view.horizontalScrollBar().value(), view.verticalScrollBar().value()
    )
    inked = []
    for px in range(2, int(view.pt_to_px(cl.width)) - 2):
        for py in range(2, int(view.pt_to_px(cl.height)) - 2):
            at = origin + QPointF(view.pt_to_px(x) + px, view.pt_to_px(y) + py)
            if image.pixelColor(int(at.x() * ratio), int(at.y() * ratio)).lightness() < 90:
                inked.append((px, py))
    assert inked
    wide = max(p[0] for p in inked) - min(p[0] for p in inked)
    tall = max(p[1] for p in inked) - min(p[1] for p in inked)
    assert tall > 3 * wide


@pytest.mark.parametrize("lines_beside", [2, 12])
def test_a_row_too_low_for_its_turned_text_goes_to_the_next_page(lines_beside: int) -> None:
    doc, table, _cell = _table("btLr", "Responsibilities", None)
    table.rows[0].cells[1].blocks = [
        Paragraph(runs=[TextItem(f"line {i}")]) for i in range(lines_beside)
    ]
    reindex(doc)
    whole = layout_table(table, 468.0, doc)
    line = whole.rows[0].cells[0].paragraphs_layout[0].lines[0]
    assert split_table_for_page(whole, 0, 50.0, is_page_empty=False) == (None, 0)
    part, _row = split_table_for_page(whole, 0, line.width + 15.0, is_page_empty=False)
    assert part is not None and part.rows[0].height >= line.width


@pytest.mark.parametrize("direction", [None, "btLr", "tbRl"])
def test_floating_objects_stay_in_a_turned_cell(direction: str | None) -> None:
    doc, _table_, cell = _table(direction, "hello", 200.0)
    shape = ShapeItem(width=20.0, height=20.0)
    shape.float_pr = FloatProperties(wrap=WrapMode.SQUARE)
    shape.float_pr.pos_h.rel, shape.float_pr.pos_h.align = "column", "right"
    shape.float_pr.pos_v.rel = "paragraph"
    cell.blocks[0].runs.append(shape)
    reindex(doc)
    page = paginate_document(doc).pages[0]
    (box,) = [fb for fb in page.float_boxes if fb.item is not None]
    left, frag = page.body_left, page.regions[0].columns[0].fragments[1]
    top = page.body_top + frag.top
    assert left - 1 <= box.x and box.x + box.w <= left + 61.0
    assert top - 1 <= box.y and box.y + box.h <= top + 201.0


def test_an_inline_picture_is_hit_where_it_is_drawn(qtbot: Any) -> None:
    doc, _table_, cell = _table("btLr", "", 150.0)
    cell.blocks[0].runs = [PictureItem(width=30.0, height=20.0)]
    reindex(doc)
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    tl, x, y = _drawn_table(view)
    cl = tl.rows[0].cells[0]
    (box,) = inline_boxes(view.pagination.pages[0])
    assert (box.w, box.h) == pytest.approx((20.0, 30.0))
    assert x <= box.x and box.x + box.w <= x + cl.width
    assert box.y + box.h == pytest.approx(y + cl.height, abs=1.0)  # it starts at the bottom


def test_caret_and_clicks_in_a_header(qtbot: Any) -> None:
    doc, table, cell = _table("btLr", "Header", 100.0)
    doc.main.blocks = [Paragraph(runs=[TextItem("Body")])]
    story = new_hf_story(doc, doc.sect, "hdr")
    story.blocks = [table, Paragraph()]
    reindex(doc)
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    for offset in (1, 5):
        pos = DocPos(cell.blocks[0].id, offset)
        view.controller.set_pos(pos)
        page, start, end = view.caret_line(pos)
        assert start.y() == pytest.approx(end.y())
        middle = QPointF((start.x() + end.x()) / 2, start.y())
        assert view.controller.canvas_to_pos(page, middle) == pos
