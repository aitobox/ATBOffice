# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Up, Down, Enter and Ctrl+Shift+Enter in tables, and clicks in nested tables (#935)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt

from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    Table,
    TextItem,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import create_simple_table, merge_cells

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "


def _para(text: str = "") -> Paragraph:
    return Paragraph(runs=[TextItem(text)] if text else [])


def _table(rows: int, cols: int, width: float = 300.0) -> Table:
    """A table whose cells say r0c0, r0c1, ..."""
    table = create_simple_table(rows, cols, width=width)
    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            cell.blocks = [_para(f"r{r}c{c}")]
    return table


def _shape(blocks) -> list[str]:
    return ["T" if isinstance(b, Table) else ptext(b) for b in blocks]


@pytest.fixture
def view_of(qtbot):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    def make(*blocks):
        doc = Document()
        doc.main.blocks = list(blocks)
        reindex(doc)
        view = WriterCanvasView()
        qtbot.addWidget(view)
        view.resize(1000, 1000)
        view.set_document(doc)
        view.show()
        return view

    return make


def _at(view) -> str:
    return ptext(view.controller._paragraph_by_id(view.controller.pos.para_id))


def _walk(view, down: bool, steps: int) -> list[str]:
    out = []
    for _ in range(steps):
        (view.controller.move_down if down else view.controller.move_up)()
        out.append(_at(view))
    return out


@pytest.mark.parametrize("v_align", ["top", "center", "bottom"])
def test_up_and_down_cross_tall_rows_and_leave_the_table(view_of, v_align) -> None:
    table = _table(3, 2)
    for row in table.rows:
        row.tr_pr.h, row.tr_pr.h_rule = 90.0, "atLeast"
        for cell in row.cells:
            cell.tc_pr.v_align = v_align
            cell.tc_pr.tc_mar = {"t": 20.0, "b": 20.0}
    above, below = _para("above"), _para("below")
    view = view_of(above, table, below)
    view.controller.set_pos(DocPos(table.rows[0].cells[1].blocks[0].id, 2))
    assert _walk(view, True, 4) == ["r1c1", "r2c1", "below", "below"]
    assert _walk(view, False, 4) == ["r2c1", "r1c1", "r0c1", "above"]


def test_down_visits_every_line_of_a_cell(view_of) -> None:
    table = _table(2, 2, width=200.0)
    table.rows[0].cells[0].blocks = [_para(TEXT), _para("second")]
    view = view_of(_para("above"), table, _para("below"))
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    seen = [view.controller.pos_to_canvas(view.controller.pos)[1].y()]
    while _at(view) != "r1c0":
        view.controller.move_down()
        seen.append(view.controller.pos_to_canvas(view.controller.pos)[1].y())
        assert len(seen) < 20
    assert seen == sorted(set(seen))
    assert len(seen) > 4


def test_down_enters_a_table_and_skips_through_merged_and_nested_cells(view_of) -> None:
    table = _table(3, 2)
    merge_cells(table, 0, 1, 0, 0)
    inner = _table(2, 2, width=100.0)
    for row in inner.rows:
        for cell in row.cells:
            cell.blocks[0].runs[0].text = "n" + cell.blocks[0].runs[0].text
    table.rows[2].cells[0].blocks = [_para("before"), inner, _para("after")]
    view = view_of(_para("above"), table, _para("below"))
    view.controller.set_pos(DocPos(view.doc.main.blocks[0].id, 0))
    down = _walk(view, True, 12)
    want = ["before", "nr0c0", "nr1c0", "after", "below"]
    assert down[down.index("before") : down.index("below") + 1] == want
    up = _walk(view, False, 5)
    assert up[:4] == ["after", "nr1c0", "nr0c0", "before"]


def test_a_table_over_two_pages_is_crossed_line_by_line(view_of) -> None:
    table = _table(30, 1)
    for row in table.rows:
        row.tr_pr.h, row.tr_pr.h_rule = 40.0, "atLeast"
    table.rows[0].tr_pr.tbl_header = True
    view = view_of(_para("above"), table, _para("below"))
    assert len(view.pagination.pages) > 1
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    names = [f"r{i}c0" for i in range(30)]
    assert _walk(view, True, 30) == [*names[1:], "below"]
    assert _walk(view, False, 30) == names[::-1]


def test_up_and_down_stay_put_with_nothing_beyond_the_table(view_of) -> None:
    table = _table(1, 1)
    view = view_of(table)
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 1))
    assert _walk(view, False, 1) == ["r0c0"]


def test_down_leaves_a_wrapped_line_of_body_text(view_of) -> None:
    para = _para(TEXT * 3)
    view = view_of(para, _para("below"))
    ctl = view.controller
    ctl.set_pos(DocPos(para.id, 0))
    tops = [ctl.pos_to_canvas(ctl.pos)[1].y()]
    while _at(view) != "below":
        ctl.move_down()
        tops.append(ctl.pos_to_canvas(ctl.pos)[1].y())
        assert len(tops) < 10
    assert tops == sorted(set(tops))
    ctl.move_up()
    ctl.move_up()
    y = ctl.pos_to_canvas(ctl.pos)[1].y()
    ctl.move_line_end()
    ctl.move_line_start()
    assert ctl.pos_to_canvas(ctl.pos)[1].y() == y


def test_enter_at_the_start_of_a_leading_table_makes_room_above(view_of) -> None:
    table = _table(2, 2)
    view = view_of(table, _para("below"))
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    view.controller.insert_paragraph_break()
    assert _shape(view.doc.main.blocks) == ["", "T", "below"]
    assert view.controller.pos == DocPos(view.doc.main.blocks[0].id, 0)
    view.undo()
    assert _shape(view.doc.main.blocks) == ["T", "below"]


@pytest.mark.parametrize(
    ("lead", "row", "col", "offset"), [(1, 0, 0, 0), (0, 0, 1, 0), (0, 0, 0, 2)]
)
def test_enter_elsewhere_in_a_table_splits_the_paragraph(view_of, lead, row, col, offset) -> None:
    table = _table(2, 2)
    view = view_of(*[_para("above")] * lead, table, _para("below"))
    view.controller.set_pos(DocPos(table.rows[row].cells[col].blocks[0].id, offset))
    view.controller.insert_paragraph_break()
    assert len(view.doc.main.blocks) == lead + 2
    table = view.doc.main.blocks[lead]
    assert len(table.rows[row].cells[col].blocks) == 2


def test_pasted_lines_stay_in_the_first_cell(view_of) -> None:
    table = _table(1, 1)
    table.rows[0].cells[0].blocks = [_para()]
    view = view_of(table, _para("below"))
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    view.controller.insert_multiline_text("\nsecond")
    assert _shape(view.doc.main.blocks) == ["T", "below"]
    assert _shape(view.doc.main.blocks[0].rows[0].cells[0].blocks) == ["", "second"]


def test_ctrl_shift_enter_splits_the_table(view_of, qtbot) -> None:
    keys = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    table = _table(3, 2)
    view = view_of(_para("above"), table, _para("below"))
    view.controller.set_pos(DocPos(table.rows[1].cells[1].blocks[0].id, 1))
    qtbot.keyClick(view, Qt.Key.Key_Return, keys)
    assert _shape(view.doc.main.blocks) == ["above", "T", "", "T", "below"]
    assert [len(b.rows) for b in view.doc.main.blocks if isinstance(b, Table)] == [1, 2]
    assert view.controller.pos.para_id == view.doc.main.blocks[2].id
    view.undo()
    assert _shape(view.doc.main.blocks) == ["above", "T", "below"]

    first = view.doc.main.blocks[1].rows[0].cells[0].blocks[0]
    view.controller.set_pos(DocPos(first.id, 0))
    qtbot.keyClick(view, Qt.Key.Key_Return, keys)
    assert _shape(view.doc.main.blocks) == ["above", "", "T", "below"]

    # Outside a table it is still a column break.
    view.controller.set_pos(DocPos(view.doc.main.blocks[-1].id, 0))
    qtbot.keyClick(view, Qt.Key.Key_Return, keys)
    runs = view.doc.main.blocks[-1].runs
    assert any(isinstance(r, BreakItem) and r.break_type == "column" for r in runs)


def test_a_click_in_a_nested_table_lands_in_its_cell(view_of) -> None:
    table = _table(1, 2)
    inner = _table(2, 2, width=120.0)
    table.rows[0].cells[1].blocks = [_para("before"), inner, _para("after")]
    view = view_of(_para("above"), table, _para("below"))
    ctl = view.controller
    for row in inner.rows:
        for cell in row.cells:
            para = cell.blocks[0]
            page, pt, height = ctl.pos_to_canvas(DocPos(para.id, 2))
            found = ctl.canvas_to_pos(page, QPointF(pt.x() + 0.5, pt.y() + height / 2))
            assert found == DocPos(para.id, 2)
    after = table.rows[0].cells[1].blocks[2]
    page, pt, height = ctl.pos_to_canvas(DocPos(after.id, 3))
    assert ctl.canvas_to_pos(page, QPointF(pt.x(), pt.y() + height / 2)) == DocPos(after.id, 3)


def test_up_and_down_pass_a_table_beside_the_text(view_of) -> None:
    table = _table(3, 2, width=150.0)
    table.tbl_pr.tblp = {"vertAnchor": "text", "tblpY": "1"}
    view = view_of(_para("above"), table, _para("x"), _para("y"), _para("end"))
    view.controller.set_pos(DocPos(view.doc.main.blocks[0].id, 0))
    assert _walk(view, True, 7)[-5:] == ["r2c0", "x", "y", "end", "end"]
    assert _walk(view, False, 7)[-1] == "above"


def test_home_and_end_stay_in_the_cell(view_of) -> None:
    table = _table(2, 3)
    table.rows[1].cells[1].blocks = [_para(TEXT)]
    view = view_of(_para("above"), table, _para("below"))
    ctl = view.controller
    para = table.rows[1].cells[1].blocks[0]
    ctl.set_pos(DocPos(para.id, 2))
    ctl.move_down()
    y = ctl.pos_to_canvas(ctl.pos)[1].y()
    ctl.move_line_end()
    end = ctl.pos
    ctl.move_line_start()
    assert end.para_id == ctl.pos.para_id == para.id
    assert 0 < ctl.pos.offset < end.offset < len(TEXT)
    assert ctl.pos_to_canvas(ctl.pos)[1].y() == y


def test_down_crosses_the_page_inside_a_long_cell(view_of) -> None:
    table = _table(1, 1)
    table.rows[0].cells[0].blocks = [_para(TEXT * 60)]
    view = view_of(_para("above"), table, _para("below"))
    assert len(view.pagination.pages) > 1
    ctl = view.controller
    ctl.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    spots = []
    while _at(view) != "below":
        page, pt, _h = ctl.pos_to_canvas(ctl.pos)
        spots.append((page, pt.y()))
        ctl.move_down()
        assert len(spots) < 200
    assert spots == sorted(set(spots))
    assert spots[-1][0] == 1


def test_up_visits_every_wrapped_line_of_the_body(view_of) -> None:
    view = view_of(_para(TEXT * 5), _para("below"))
    ctl = view.controller
    lines = len(view.pagination.pages[0].regions[0].columns[0].fragments[0].lines)
    ctl.set_pos(DocPos(view.doc.main.blocks[1].id, 0))
    tops = []
    for _ in range(lines):
        ctl.move_up()
        tops.append(ctl.pos_to_canvas(ctl.pos)[1].y())
    assert tops == sorted(set(tops), reverse=True)
    assert ctl.pos.offset == 0
