# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text wraps around objects placed from the margin of their cell, and around objects in
tables and floating tables that reach over earlier text (#946)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.layout import pagination
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs
from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.models.table import create_simple_table

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "


def _shape(h: PositionH, v: PositionV, wrap=WrapMode.SQUARE, size=(80.0, 50.0), **kw) -> ShapeItem:
    shape = ShapeItem(width=size[0], height=size[1])
    shape.float_pr = FloatProperties(wrap=wrap, side=WrapSide.BOTH, pos_h=h, pos_v=v, **kw)
    return shape


def _doc(*blocks) -> Document:
    doc = Document()
    doc.main.blocks = list(blocks)
    reindex(doc)
    return doc


def _para(repeat: int = 3, *items) -> Paragraph:
    return Paragraph(runs=[*items, TextItem(TEXT * repeat)])


def _table(*runs, cols: int = 2) -> tuple[Table, Paragraph]:
    """A table with ``runs`` and text in the last cell of its first row."""
    table = create_simple_table(1, cols, width=400.0)
    table.tbl_pr.layout = "fixed"
    para = _para(3, *runs)
    table.rows[0].cells[-1].blocks = [para]
    return table, para


def _lines(result):
    """``(page, paragraph, left, top, line)`` of all lines, those in tables included."""
    for page in result.pages:
        for region in page.regions:
            for col in region.columns:
                x, y = page.body_left + col.left, page.body_top + col.top
                for frag in col.fragments:
                    if frag.table_layout is not None:
                        tl = frag.table_layout
                        for p, pl, top, left in iter_table_paragraphs(tl, x + tl.x, y + frag.top):
                            for ln in pl.lines:
                                yield page, p, left + ln.indent_left, top + ln.top, ln
                        continue
                    for ln in frag.lines:
                        yield page, frag.paragraph, x + ln.indent_left, y + frag.top + ln.top, ln


def _hits(result, boxes_of, *but: Table) -> int:
    """How many lines run into the boxes, those in the tables ``but`` not counted."""
    own = {b.id for table in but for r in table.rows for c in r.cells for b in c.blocks}
    return sum(
        1
        for page, para, x, y, ln in _lines(result)
        for fb in boxes_of(page)
        if para.id not in own
        and x + ln.width > fb.x + 0.1
        and x < fb.x + fb.w - 0.1
        and y + ln.height > fb.y + 0.1
        and y < fb.y + fb.h - 0.1
    )


def _homes(result, item) -> list[int]:
    return [i for i, p in enumerate(result.pages) for fb in p.float_boxes if fb.item is item]


@pytest.mark.parametrize("wrap", [WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.THROUGH])
@pytest.mark.parametrize("place", [{"offset": 60.0}, {"align": "center"}, {"align": "right"}])
def test_a_margin_position_counts_from_the_cell_and_its_text_wraps(wrap, place) -> None:
    shape = _shape(PositionH(rel="margin", **place), PositionV(offset=2.0), wrap)
    table, para = _table(shape)
    result = paginate_document(_doc(table, Paragraph()))
    (fb,) = result.pages[0].float_boxes
    lines = [(x, y, ln) for _pg, p, x, y, ln in _lines(result) if p is para]
    left = min(x for x, _y, _ln in lines)
    width = 200.0 - 10.8
    want = {"offset": 60.0, "center": (width - 80.0) / 2.0, "right": width - 80.0}
    assert fb.x - left == pytest.approx(want[place.get("align", "offset")], abs=0.1)
    assert _hits(result, lambda pg: pg.float_boxes) == 0
    assert any(y < fb.y + fb.h and ln.width > 0 for _x, y, ln in lines)  # text beside it


def test_an_object_not_laid_out_in_its_cell_counts_from_the_page_margin() -> None:
    shape = _shape(
        PositionH(rel="margin", offset=60.0), PositionV(offset=2.0), layout_in_cell=False
    )
    page = paginate_document(_doc(_table(shape)[0], Paragraph())).pages[0]
    assert page.float_boxes[0].x == pytest.approx(page.body_left + 60.0)


@pytest.mark.parametrize("wrap", ["square", "tight", "through"])
@pytest.mark.parametrize("cols", [1, 2])
def test_a_picture_in_a_cell_wraps_where_it_was_once_it_floats(qtbot, wrap, cols) -> None:
    from atboffice.modules.writer.views import canvas_object_commands as cmds
    from atboffice.modules.writer.views import float_edit
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    shape = ShapeItem(width=70.0, height=40.0)
    table, para = _table(shape, cols=cols)
    view = WriterCanvasView()
    qtbot.addWidget(view)
    view.set_document(_doc(_para(1), table, Paragraph()))
    old = float_edit.box_for_item(view.pagination.pages[0], shape)
    view.select_float(0, shape)
    assert cmds.set_wrap_mode(view, wrap)
    assert (shape.float_pr.pos_h.rel, shape.float_pr.pos_v.rel) == ("column", "paragraph")
    result = view.pagination
    (fb,) = [b for b in result.pages[0].float_boxes if b.item is shape]
    assert (fb.x, fb.y) == pytest.approx((old.x, old.y), abs=0.5)
    assert _hits(result, lambda pg: pg.float_boxes) == 0
    beside = [x for _pg, p, x, y, ln in _lines(result) if p is para and y < fb.y + fb.h - 1.0]
    assert beside and min(beside) >= fb.x + fb.w - 0.1


@pytest.mark.parametrize("wrap", [WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.TOP_BOTTOM])
@pytest.mark.parametrize(("rel", "offset"), [("page", 110.0), ("paragraph", -90.0)])
def test_earlier_text_wraps_around_an_object_in_a_table(wrap, rel, offset) -> None:
    shape = _shape(PositionH(offset=20.0), PositionV(rel=rel, offset=offset), wrap)
    table, _p = _table(shape)
    result = paginate_document(_doc(_para(), _para(), _para(), table, _para()))
    assert _homes(result, shape) == [0]
    assert _hits(result, lambda pg: pg.float_boxes, table) == 0


def _floating(rows: int = 3, width: float = 160.0, **tblp: str) -> Table:
    table = create_simple_table(rows, 2, width=width)
    table.tbl_pr.layout = "fixed"
    table.tbl_pr.tblp = {"horzAnchor": "margin", "tblpX": "2000", **tblp}
    return table


@pytest.mark.parametrize(
    "place",
    [
        {"vertAnchor": "page", "tblpY": "1800"},
        {"vertAnchor": "margin", "tblpY": "400"},
        {"vertAnchor": "text", "tblpY": "-1200"},
    ],
)
def test_earlier_text_wraps_around_a_floating_table(place) -> None:
    table = _floating(**place)
    result = paginate_document(_doc(_para(), _para(), _para(), table, _para(), _para()))
    page = result.pages[0]
    (box,) = page.table_wrap_boxes
    assert box.table is table
    assert _hits(result, lambda pg: pg.table_wrap_boxes, table) == 0
    (frag,) = [f for f in page.regions[0].columns[0].fragments if f.table_layout is not None]
    col = page.regions[0].columns[0]
    assert page.body_top + col.top + frag.top == pytest.approx(box.y)
    assert page.body_left + col.left + frag.table_layout.x == pytest.approx(box.x)


def test_an_object_in_a_floating_table_moves_with_it() -> None:
    shape = _shape(PositionH(offset=0.0), PositionV(offset=0.0), size=(30.0, 20.0))
    table = _floating(vertAnchor="page", tblpY="1800")
    table.rows[0].cells[0].blocks = [Paragraph(runs=[shape])]
    result = paginate_document(_doc(_para(), _para(), _para(), table, _para()))
    (box,) = result.pages[0].table_wrap_boxes
    assert _homes(result, shape) == [0]
    (fb,) = result.pages[0].float_boxes
    assert box.x <= fb.x and fb.x + fb.w <= box.x + box.w
    assert box.y <= fb.y <= box.y + box.h


def test_a_floating_table_that_would_push_its_anchor_away_is_on_one_page_only() -> None:
    base = paginate_document(_doc(*[_para(1) for _ in range(100)]))
    on_first = len(base.pages[0].regions[0].columns[0].fragments)
    table = _floating(rows=12, width=460.0, vertAnchor="page", tblpX="1", tblpY="1800")
    blocks = [_para(1) for _ in range(on_first - 1)]
    result = paginate_document(_doc(*blocks, table, _para(1), _para(1)))
    assert sum(len(page.table_wrap_boxes) for page in result.pages) == 1
    shown = [
        frag.table_layout.table
        for page in result.pages
        for frag in page.regions[0].columns[0].fragments
        if frag.table_layout is not None
    ]
    assert shown == [table]


def test_a_floating_table_out_of_the_way_needs_one_layout(monkeypatch) -> None:
    runs = []
    real = pagination._execute_single_pagination_pass

    def counted(*args, **kwargs):
        runs.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(pagination, "_execute_single_pagination_pass", counted)
    paginate_document(_doc(_para(), _floating(vertAnchor="text", tblpY="1"), _para(), _para()))
    assert len(runs) == 1


def test_tables_that_may_not_overlap_are_still_stacked_when_text_is_set_again() -> None:
    first = _floating(vertAnchor="page", tblpY="1800")
    second = _floating(vertAnchor="page", tblpY="1800")
    second.tbl_pr.overlap = "never"
    result = paginate_document(_doc(_para(), _para(), _para(), first, second, _para()))
    boxes = {id(b.table): b for b in result.pages[0].table_wrap_boxes}
    assert len(boxes) == 2
    a, b = boxes[id(first)], boxes[id(second)]
    assert b.y >= a.y + a.h - 0.01
    assert _hits(result, lambda pg: pg.table_wrap_boxes, first, second) == 0


@pytest.mark.parametrize("first_y", ["-1600", "-1000"])
@pytest.mark.parametrize("second_y", ["3500", "4000", "5000"])
def test_tables_stay_apart_when_the_text_does_not_settle(first_y, second_y) -> None:
    first = _floating(rows=4, vertAnchor="text", tblpX="1200", tblpY=first_y)
    second = _floating(rows=4, vertAnchor="page", tblpX="1000", tblpY=second_y)
    second.tbl_pr.overlap = "never"
    blocks = [_para(5), _para(5), _para(5), first, _para(3), second, _para(3), _para(3)]
    for page in paginate_document(_doc(*blocks)).pages:
        for a in page.table_wrap_boxes:
            for b in page.table_wrap_boxes:
                assert a is b or a.y >= b.y + b.h - 0.6 or b.y >= a.y + a.h - 0.6
