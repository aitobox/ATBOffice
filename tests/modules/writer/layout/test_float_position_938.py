# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Positions of floating objects, objects that may not overlap, and wrapping in cells (#938)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs
from atboffice.modules.writer.layout.wrap import resolve_float_box
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.models.groups import move_object
from atboffice.modules.writer.models.table import create_simple_table

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "


def _shape(
    h: PositionH | None = None,
    v: PositionV | None = None,
    wrap: WrapMode = WrapMode.SQUARE,
    size: tuple[float, float] = (80.0, 50.0),
    **kw,
) -> ShapeItem:
    shape = ShapeItem(width=size[0], height=size[1])
    shape.float_pr = FloatProperties(
        wrap=wrap, side=WrapSide.BOTH, pos_h=h or PositionH(), pos_v=v or PositionV(), **kw
    )
    return shape


def _doc(*blocks) -> Document:
    doc = Document()
    doc.main.blocks = list(blocks)
    reindex(doc)
    return doc


def _box(result, item):
    (fb,) = [fb for page in result.pages for fb in page.float_boxes if fb.item is item]
    return fb


def _resolve(shape, odd: bool = True):
    return resolve_float_box(
        shape, (600.0, 800.0), (90.0, 70.0, 60.0, 50.0), (90.0, 440.0), 200.0, odd_page=odd
    )


def test_a_simple_position_counts_from_the_corner_of_the_page() -> None:
    shape = _shape(PositionH(offset=5.0), use_simple_pos=True, simple_pos=(33.0, 44.0))
    fb = _resolve(shape)
    assert (fb.x, fb.y) == (33.0, 44.0)
    move_object(shape, fb.x, fb.y, 10.0, 20.0)
    fb = _resolve(shape)
    assert not shape.float_pr.use_simple_pos
    assert (fb.x, fb.y) == (43.0, 64.0)


@pytest.mark.parametrize(
    ("rel", "odd", "want"),
    [
        ("insideMargin", True, 7.0),
        ("insideMargin", False, 757.0),
        ("outsideMargin", True, 757.0),
        ("outsideMargin", False, 7.0),
    ],
)
def test_inside_and_outside_margins_swap_on_even_pages(rel, odd, want) -> None:
    assert _resolve(_shape(v=PositionV(rel=rel, offset=7.0)), odd).y == want


@pytest.mark.parametrize("wrap", [WrapMode.SQUARE, WrapMode.IN_FRONT])
def test_an_object_follows_its_character_and_line(wrap) -> None:
    lead = TextItem(TEXT * 2 + "Lorem ipsum dolor sit ")
    shape = _shape(
        PositionH(rel="character", offset=60.0), PositionV(rel="line", offset=20.0), wrap
    )
    para = Paragraph(runs=[lead, shape, TextItem(TEXT * 3)])
    result = paginate_document(_doc(Paragraph(runs=[TextItem("above")]), para))
    page = result.pages[0]
    col = page.regions[0].columns[0]
    frag = col.fragments[1]
    offset = len(lead.text) + 1
    line = next(
        ln for ln in frag.lines if ln.portions[-1].char_offset + ln.portions[-1].length > offset
    )
    fb = _box(result, shape)
    assert line is not frag.lines[0]
    assert fb.y == pytest.approx(page.body_top + col.top + frag.top + line.top + 20.0, abs=0.6)
    assert fb.x > page.body_left + 60.0


def test_objects_that_may_not_overlap_are_stacked(tmp_path) -> None:
    first = _shape(PositionH(offset=0.0), PositionV(offset=0.0))
    second = _shape(PositionH(offset=10.0), PositionV(offset=10.0), allow_overlap=False)
    beside = _shape(PositionH(offset=200.0), PositionV(offset=10.0), allow_overlap=False)
    free = _shape(PositionH(offset=100.0), PositionV(offset=10.0))
    under = _shape(PositionH(offset=10.0), PositionV(offset=10.0))  # one of them is enough (#948)
    para = Paragraph(runs=[first, second, beside, free, under, TextItem(TEXT * 4)])
    doc = _doc(para)
    result = paginate_document(doc)
    one, two, side = (_box(result, s) for s in (first, second, beside))
    assert two.y >= one.y + one.h
    assert side.y == pytest.approx(one.y + 10.0)
    assert _box(result, free).y == pytest.approx(one.y + 10.0)
    assert _box(result, under).y >= two.y + two.h

    path = tmp_path / "t.docx"
    write_docx(doc, path)
    back = [r for r in read_docx(path).main.blocks[0].runs if getattr(r, "float_pr", None)]
    assert [r.float_pr.allow_overlap for r in back] == [True, False, False, True, True]


def test_an_object_that_may_not_overlap_stays_on_the_page() -> None:
    first = _shape(PositionH(), PositionV(rel="page", offset=600.0), size=(80.0, 150.0))
    second = _shape(
        PositionH(), PositionV(rel="page", offset=620.0), size=(80.0, 100.0), allow_overlap=False
    )
    result = paginate_document(_doc(Paragraph(runs=[first, second, TextItem(TEXT)])))
    fb = _box(result, second)
    assert fb.y + fb.h <= result.pages[0].height + 0.01


def _cell_doc(*runs, width: float = 400.0, more: int = 0):
    table = create_simple_table(1, 1, width=width)
    cell = table.rows[0].cells[0]
    cell.blocks = [Paragraph(runs=[*runs, TextItem(TEXT * 3)])]
    cell.blocks += [Paragraph(runs=[TextItem(TEXT * 2)]) for _ in range(more)]
    return _doc(table, Paragraph()), table


def _cell_lines(result):
    """Lines of the first table on each page with their page position."""
    out = []
    for page in result.pages:
        for col in page.regions[0].columns:
            for frag in col.fragments:
                if frag.table_layout is None:
                    continue
                tl = frag.table_layout
                x, y = page.body_left + col.left + tl.x, page.body_top + col.top + frag.top
                for _p, pl, top, left in iter_table_paragraphs(tl, x, y):
                    out += [(page, left + ln.indent_left, top + ln.top, ln) for ln in pl.lines]
    return out


def _hits(result) -> int:
    return sum(
        1
        for page, x, y, ln in _cell_lines(result)
        for fb in page.float_boxes
        if x + ln.width > fb.x + 0.1
        and x < fb.x + fb.w - 0.1
        and y + ln.height > fb.y + 0.1
        and y < fb.y + fb.h - 0.1
    )


@pytest.mark.parametrize("wrap", [WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.TOP_BOTTOM])
@pytest.mark.parametrize("v_align", ["top", "bottom"])
def test_text_in_a_cell_wraps_around_its_object(wrap, v_align) -> None:
    shape = _shape(PositionH(offset=120.0), PositionV(offset=4.0), wrap)
    doc, table = _cell_doc(shape, more=1)
    table.rows[0].cells[0].tc_pr.v_align = v_align
    table.rows[0].tr_pr.h, table.rows[0].tr_pr.h_rule = 300.0, "atLeast"
    result = paginate_document(doc)
    assert _hits(result) == 0
    lines = _cell_lines(result)
    assert len(lines) > 3
    if wrap != WrapMode.TOP_BOTTOM:  # both sides of the object are used
        tops = [round(y, 1) for _pg, _x, y, _ln in lines]
        assert len(set(tops)) < len(tops)


def test_an_object_not_laid_out_in_the_cell_does_not_move_its_text() -> None:
    shape = _shape(PositionH(offset=0.0), PositionV(offset=0.0), layout_in_cell=False)
    doc, _table = _cell_doc(shape)
    lines = _cell_lines(paginate_document(doc))
    assert {ln.indent_left for _pg, _x, _y, ln in lines} == {0.0}


def test_a_wrapped_cell_that_breaks_across_pages_keeps_its_rows_and_text() -> None:
    shape = _shape(PositionH(offset=120.0), PositionV(offset=0.0), size=(100.0, 60.0))
    doc, table = _cell_doc(shape, more=60)
    result = paginate_document(doc)
    assert len(result.pages) > 1
    assert _box(result, shape) in result.pages[0].float_boxes
    assert _hits(result) == 0
    lines = _cell_lines(result)
    text = "".join(p.text or "" for _pg, _x, _y, ln in lines for p in ln.portions)
    assert text == TEXT * 3 + TEXT * 2 * 60
    for page, _x, y, ln in lines:
        assert y + ln.height <= page.height - page.body_bottom_gap + 1.0


def test_positions_survive_a_docx_round_trip(tmp_path) -> None:
    shapes = [
        _shape(use_simple_pos=True, simple_pos=(33.0, 44.0)),
        _shape(PositionH(rel="character", offset=4.0), PositionV(rel="line", offset=6.0)),
        _shape(v=PositionV(rel="insideMargin", offset=8.0)),
        _shape(v=PositionV(rel="outsideMargin", offset=9.0), layout_in_cell=False),
    ]
    path = tmp_path / "t.docx"
    write_docx(_doc(Paragraph(runs=[*shapes, TextItem("x")])), path)
    back = [r.float_pr for r in read_docx(path).main.blocks[0].runs if getattr(r, "float_pr", None)]
    for fp, shape in zip(back, shapes, strict=True):
        want = shape.float_pr
        assert (fp.use_simple_pos, fp.simple_pos) == (want.use_simple_pos, want.simple_pos)
        assert (fp.pos_h.rel, fp.pos_h.offset) == (want.pos_h.rel, want.pos_h.offset)
        assert (fp.pos_v.rel, fp.pos_v.offset) == (want.pos_v.rel, want.pos_v.offset)
        assert fp.layout_in_cell == want.layout_in_cell


def test_a_moved_object_no_longer_uses_its_simple_position(tmp_path) -> None:
    shape = _shape(use_simple_pos=True, simple_pos=(33.0, 44.0))
    path, again = tmp_path / "t.docx", tmp_path / "again.docx"
    write_docx(_doc(Paragraph(runs=[shape, TextItem("x")])), path)
    doc = read_docx(path)
    item = next(r for r in doc.main.blocks[0].runs if getattr(r, "float_pr", None))
    move_object(item, 33.0, 44.0, 10.0, 0.0)
    write_docx(doc, again)
    fp = next(
        r.float_pr for r in read_docx(again).main.blocks[0].runs if getattr(r, "float_pr", None)
    )
    assert not fp.use_simple_pos
    assert (fp.pos_h.rel, fp.pos_h.offset, fp.pos_v.offset) == ("page", 43.0, 44.0)


@pytest.mark.parametrize(
    ("wrap", "h", "v"),
    [
        (WrapMode.SQUARE, "character", "paragraph"),
        (WrapMode.SQUARE, "character", "line"),
        (WrapMode.TOP_BOTTOM, "column", "line"),
    ],
)
def test_text_in_a_cell_avoids_an_object_that_follows_it(wrap, h, v) -> None:
    shape = _shape(PositionH(rel=h), PositionV(rel=v), wrap)
    doc, _table = _cell_doc(shape, more=1)
    result = paginate_document(doc)
    _box(result, shape)
    assert _hits(result) == 0


def test_an_object_in_a_split_cell_is_on_the_page_its_text_makes_room() -> None:
    shape = _shape(PositionH(offset=120.0), PositionV(offset=0.0), size=(40.0, 20.0))
    table = create_simple_table(1, 1, width=400.0)
    runs = [TextItem(TEXT * 20), shape, TextItem(TEXT * 30)]
    table.rows[0].cells[0].blocks = [Paragraph(runs=runs)]
    lead = [Paragraph(runs=[TextItem(TEXT)]) for _ in range(30)]
    result = paginate_document(_doc(*lead, table, Paragraph()))
    assert len(result.pages) > 1
    assert _box(result, shape) in result.pages[0].float_boxes  # and on no other
    assert _hits(result) == 0
