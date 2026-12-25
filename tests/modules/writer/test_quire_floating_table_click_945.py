# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Clicks beside and below a floating table go to the text, not into the table (#945)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF

from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem, reindex
from atboffice.modules.writer.models.table import create_simple_table

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "


def _para(text: str = "") -> Paragraph:
    return Paragraph(runs=[TextItem(text)] if text else [])


def _floating(place: dict[str, str], rows: int = 3, width: float = 200.0) -> Table:
    table = create_simple_table(rows, 2, width=width)
    table.tbl_pr.layout = "fixed"
    table.tbl_pr.tblp = {"vertAnchor": "text", "horzAnchor": "text", "tblpY": "1", **place}
    return table


@pytest.fixture
def ctl_of(qtbot):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    def make(*blocks):
        view = WriterCanvasView()
        qtbot.addWidget(view)
        doc = Document()
        doc.main.blocks = list(blocks)
        reindex(doc)
        view.set_document(doc)
        view._keep = view  # the controller does not own its view
        return view.controller

    return make


def _cells(table: Table) -> set[int]:
    return {b.id for row in table.rows for cell in row.cells for b in cell.blocks}


@pytest.mark.parametrize("place", [{"tblpX": "1"}, {"tblpXSpec": "center"}, {"tblpXSpec": "right"}])
def test_only_clicks_on_a_floating_table_go_into_it(ctl_of, place) -> None:
    table = _floating(place)
    wrapped, last = _para(TEXT * 6), _para("last")
    ctl = ctl_of(table, wrapped, last)
    page = ctl.pagination.pages[0]
    (box,) = page.table_wrap_boxes
    middle = box.y + box.h / 2.0

    for x in (box.x + 5.0, box.x + box.w - 5.0):
        assert ctl.canvas_to_pos(0, QPointF(x, middle)).para_id in _cells(table)

    right = page.body_left + page.body_width
    sides = [x for x in (page.body_left + 5.0, right - 5.0) if not box.x <= x <= box.x + box.w]
    assert sides
    for x in sides:
        assert ctl.canvas_to_pos(0, QPointF(x, middle)).para_id == wrapped.id

    for x in (box.x + 5.0, page.body_left + 5.0, right - 5.0):
        assert ctl.canvas_to_pos(0, QPointF(x, 600.0)).para_id == last.id


def test_a_click_beside_the_table_finds_the_character_there(ctl_of) -> None:
    wrapped = _para(TEXT * 6)
    ctl = ctl_of(_floating({"tblpX": "1"}), wrapped)
    (box,) = ctl.pagination.pages[0].table_wrap_boxes
    hit = ctl.canvas_to_pos(0, QPointF(box.x + box.w + 60.0, box.y + 20.0))
    page, pt, height = ctl.pos_to_canvas(hit)
    assert page == 0 and hit.para_id == wrapped.id and hit.offset > 0
    assert abs(pt.x() - box.x - box.w - 60.0) < 10.0
    assert pt.y() <= box.y + 20.0 <= pt.y() + height


def test_a_page_with_only_a_floating_table_uses_the_text_after_it(ctl_of) -> None:
    after = _para("after")
    after.p_pr.page_break_before = True
    table = _floating({"tblpX": "1"})
    ctl = ctl_of(table, after)
    assert ctl.canvas_to_pos(0, QPointF(300.0, 500.0)).para_id == after.id


def test_a_table_too_tall_to_float_is_hit_as_part_of_the_text(ctl_of) -> None:
    table = _floating({"tblpX": "1"}, rows=80)
    ctl = ctl_of(table, _para("end"))
    page = ctl.pagination.pages[0]
    assert not page.table_wrap_boxes
    right = page.body_left + page.body_width
    assert ctl.canvas_to_pos(0, QPointF(right - 5.0, 300.0)).para_id in _cells(table)


def test_the_upper_of_two_floating_tables_takes_the_click(ctl_of) -> None:
    lower, upper = _floating({"tblpX": "1"}), _floating({"tblpX": "1"})
    ctl = ctl_of(lower, _para(), upper, _para(TEXT))
    first, second = ctl.pagination.pages[0].table_wrap_boxes
    y = (max(first.y, second.y) + min(first.y + first.h, second.y + second.h)) / 2.0
    assert ctl.canvas_to_pos(0, QPointF(second.x + 5.0, y)).para_id in _cells(upper)
