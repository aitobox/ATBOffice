# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word's table move and corner resize handles (#840)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import create_simple_table, scale_table
from atboffice.modules.writer.views import table_handles

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 4


def _view(qtbot, rows: int = 3, cols: int = 3, width: float = 240.0, paras: int = 8):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    table = create_simple_table(rows, cols, width=width)
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(TEXT)]), table] + [
        Paragraph(runs=[TextItem(TEXT)]) for _ in range(paras)
    ]
    reindex(doc)
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.resize(1000, 1000)
    view.set_document(doc)
    view.show()
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    return view, table


def _box(view, page: int = 0):
    (box,) = table_handles.table_boxes(view, page)
    return box


def _table(view) -> Table:
    return next(b for b in view.doc.main.blocks if isinstance(b, Table))


def _drag(qtbot, view, rect, dx: float, dy: float, release: bool = True) -> None:
    start = rect.center().toPoint()
    end = start + QPoint(round(view.pt_to_px(dx)), round(view.pt_to_px(dy)))
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(view.viewport(), end)
    if release:
        qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=end)


def _hover(view, pos: QPoint) -> None:
    """Move the pointer to ``pos`` with no button held."""
    none = Qt.MouseButton.NoButton
    where = QPointF(view.viewport().mapToGlobal(pos))
    view.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove, QPointF(pos), where, none, none, Qt.KeyboardModifier.NoModifier
        )
    )


def _render(view) -> QImage:
    image = QImage(view.viewport().size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    view.viewport().render(image)
    return image


def test_handles_show_for_the_caret_and_under_the_pointer(qtbot) -> None:
    view, table = _view(qtbot)
    move = table_handles.move_handle_rect(view, _box(view)).center().toPoint()
    assert table_handles.handle_at(view, 0, move)[0] == "move"
    with_caret = _render(view)

    view.controller.set_pos(DocPos(view.doc.main.blocks[0].id, 0))
    assert table_handles.handle_at(view, 0, move) is None
    without = _render(view)
    area = table_handles.move_handle_rect(view, _box(view)).toRect()
    assert with_caret.copy(area) != without.copy(area)

    inside = table_handles._box_vp(view, _box(view)).center().toPoint()
    _hover(view, inside)
    assert view._table_hover == table.id
    assert table_handles.handle_at(view, 0, move)[0] == "move"


def test_dragging_the_move_handle_floats_the_table(qtbot, tmp_path) -> None:
    view, table = _view(qtbot)
    old = _box(view)
    _drag(qtbot, view, table_handles.move_handle_rect(view, old), 80.0, 100.0)
    new = _box(view)
    assert new.x == pytest.approx(old.x + 80.0, abs=1.0)
    assert new.y == pytest.approx(old.y + 100.0, abs=1.5)
    tblp = table.tbl_pr.tblp
    assert tblp["horzAnchor"] == "page" and tblp["vertAnchor"] == "text"

    # The text goes round it.
    page = view.pagination.pages[0]
    for col in page.regions[0].columns:
        for frag in col.fragments:
            for line in frag.lines or []:
                top = page.body_top + col.top + frag.top + line.top
                left = page.body_left + col.left + line.indent_left
                if top + line.height > new.y + 0.5 and top < new.y + new.h - 0.5 and line.width:
                    assert left + line.width <= new.x + 0.5 or left >= new.x + new.w - 0.5

    write_docx(view.doc, tmp_path / "float.docx")
    saved = next(b for b in read_docx(tmp_path / "float.docx").main.blocks if isinstance(b, Table))
    assert saved.tbl_pr.tblp == tblp

    view.undo()  # one step
    assert _table(view).tbl_pr.tblp is None
    assert view.doc.main.blocks[1] is _table(view)
    assert not view.can_undo()


def test_a_floating_table_can_be_moved_again(qtbot) -> None:
    view, _t = _view(qtbot)
    _drag(qtbot, view, table_handles.move_handle_rect(view, _box(view)), 80.0, 100.0)
    old = _box(view)
    _drag(qtbot, view, table_handles.move_handle_rect(view, old), -30.0, 60.0)
    new = _box(view)
    assert (new.x, new.y) == (
        pytest.approx(old.x - 30.0, abs=1.0),
        pytest.approx(old.y + 60.0, abs=1.5),
    )


def test_a_table_at_the_end_of_the_document_keeps_a_paragraph_after_it(qtbot) -> None:
    view, table = _view(qtbot, paras=0)
    _drag(qtbot, view, table_handles.move_handle_rect(view, _box(view)), 40.0, 60.0)
    blocks = view.doc.main.blocks
    at = next(i for i, b in enumerate(blocks) if b is table)
    assert isinstance(blocks[at + 1], Paragraph)
    assert table.tbl_pr.tblp is not None


def test_a_click_on_the_move_handle_selects_the_table(qtbot) -> None:
    view, table = _view(qtbot)
    centre = table_handles.move_handle_rect(view, _box(view)).center().toPoint()
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=centre)
    selection = view.controller.selection
    ends = {selection.anchor.para_id, selection.focus.para_id}
    assert ends == {
        table.rows[0].cells[0].blocks[0].id,
        table.rows[-1].cells[-1].blocks[0].id,
    }
    assert table.tbl_pr.tblp is None and not view.can_undo()


def test_dragging_the_corner_resizes_in_proportion(qtbot) -> None:
    view, table = _view(qtbot)
    table.grid = [40.0, 80.0, 120.0]
    view.refresh_layout()
    old = _box(view)
    _drag(qtbot, view, table_handles.corner_handle_rect(view, old), 120.0, 60.0)
    new = _box(view)
    assert new.w == pytest.approx(old.w + 120.0, abs=1.5)
    assert new.h == pytest.approx(old.h + 60.0, abs=1.5)
    assert table.grid[1] / table.grid[0] == pytest.approx(2.0, abs=0.01)
    assert table.grid[2] / table.grid[0] == pytest.approx(3.0, abs=0.01)
    view.undo()
    assert _table(view).grid == [40.0, 80.0, 120.0]
    assert _table(view).rows[0].tr_pr.h is None


def test_the_corner_stops_at_the_column_and_at_the_smallest_table(qtbot) -> None:
    view, table = _view(qtbot)
    _drag(qtbot, view, table_handles.corner_handle_rect(view, _box(view)), 250.0, 0.0)
    column = view.pagination.pages[0].regions[0].columns[0].width
    assert _box(view).w <= column + 0.1
    _drag(qtbot, view, table_handles.corner_handle_rect(view, _box(view)), -430.0, 0.0)
    assert min(table.grid) >= 11.9
    assert table.rows[0].tr_pr.h is None  # a sideways drag leaves the rows alone


def test_escape_cancels_the_drag(qtbot) -> None:
    view, table = _view(qtbot)
    rect = table_handles.move_handle_rect(view, _box(view))
    _drag(qtbot, view, rect, 80.0, 80.0, release=False)
    _render(view)  # with the outline
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center().toPoint())
    assert table.tbl_pr.tblp is None and not view.can_undo()


def test_a_table_over_several_pages_has_each_handle_once_and_stays_put(qtbot) -> None:
    view, table = _view(qtbot, rows=90)
    boxes = [
        b for i in range(len(view.pagination.pages)) for b in table_handles.table_boxes(view, i)
    ]
    assert len(boxes) > 1
    assert [b.first for b in boxes] == [True] + [False] * (len(boxes) - 1)
    assert [b.last for b in boxes] == [False] * (len(boxes) - 1) + [True]
    _drag(qtbot, view, table_handles.move_handle_rect(view, boxes[0]), 50.0, 50.0)
    assert table.tbl_pr.tblp is None


def test_scaling_turns_a_percent_width_into_points() -> None:
    table = create_simple_table(1, 2, width=200.0)
    table.tbl_pr.w, table.tbl_pr.w_type = 5000.0, "pct"
    scale_table(table, 300.0, {})
    assert (table.tbl_pr.w, table.tbl_pr.w_type) == (300.0, "dxa")
    assert table.grid == [150.0, 150.0]
