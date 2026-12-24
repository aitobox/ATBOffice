# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text wraps around objects anchored further down, and on a new page (#936)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.layout import pagination
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import (
    BreakItem,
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

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "


def _shape(rel: str, offset: float, wrap=WrapMode.SQUARE, w: float = 150.0, h: float = 60.0):
    shape = ShapeItem(width=w, height=h)
    shape.float_pr = FloatProperties(
        wrap=wrap,
        side=WrapSide.BOTH,
        pos_h=PositionH(rel="column", offset=100.0),
        pos_v=PositionV(rel=rel, offset=offset),
    )
    return shape


def _doc(*blocks: Paragraph) -> Document:
    doc = Document()
    doc.main.blocks = list(blocks)
    reindex(doc)
    return doc


def _para(repeat: int = 3, *items) -> Paragraph:
    return Paragraph(runs=[*items, TextItem(TEXT * repeat)])


def _overlaps(result) -> list[str]:
    """Text of the lines that run into an object of their page."""
    out = []
    for page in result.pages:
        for region in page.regions:
            for col in region.columns:
                for frag in col.fragments:
                    for line in frag.lines:
                        top = page.body_top + col.top + frag.top + line.top
                        left = page.body_left + col.left + line.indent_left
                        for fb in page.float_boxes:
                            if (
                                top + line.height > fb.y + 0.1
                                and top < fb.y + fb.h - 0.1
                                and left + line.width > fb.x + 0.1
                                and left < fb.x + fb.w - 0.1
                            ):
                                out.append("".join(p.text or "" for p in line.portions))
    return out


def _homes(result, item) -> list[int]:
    return [i for i, p in enumerate(result.pages) for fb in p.float_boxes if fb.item is item]


@pytest.mark.parametrize("wrap", [WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.TOP_BOTTOM])
@pytest.mark.parametrize(
    ("rel", "offset"), [("page", 110.0), ("margin", 30.0), ("paragraph", -90.0)]
)
def test_earlier_text_wraps_around_an_object_placed_above_its_anchor(rel, offset, wrap) -> None:
    shape = _shape(rel, offset, wrap)
    result = paginate_document(_doc(_para(), _para(), _para(), _para(3, shape), _para()))
    assert _homes(result, shape) == [0]
    assert _overlaps(result) == []


def test_text_is_left_alone_when_the_object_is_not_in_its_way(monkeypatch) -> None:
    runs = []
    real = pagination._execute_single_pagination_pass

    def counted(*args, **kwargs):
        runs.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(pagination, "_execute_single_pagination_pass", counted)
    paginate_document(_doc(_para(), _para(3, _shape("paragraph", 0.0)), _para()))
    assert len(runs) == 1


def test_the_number_of_layouts_is_bounded(monkeypatch) -> None:
    runs = []
    real = pagination._execute_single_pagination_pass

    def counted(*args, **kwargs):
        runs.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(pagination, "_execute_single_pagination_pass", counted)
    blocks = [_para(2, _shape("paragraph", -70.0 - 10 * i)) for i in range(12)]
    paginate_document(_doc(_para(), _para(), *blocks))
    assert len(runs) <= 4


def test_an_object_that_would_push_its_anchor_away_is_on_one_page_only() -> None:
    # Room for the anchor at the foot of page 1 only while nothing above wraps.
    base = [_para(1) for _ in range(100)]
    result = paginate_document(_doc(*base))
    on_first = len(result.pages[0].regions[0].columns[0].fragments)
    shape = _shape("page", 100.0, WrapMode.TOP_BOTTOM, h=300.0)
    blocks = [_para(1) for _ in range(on_first - 1)] + [_para(1, shape), _para(1)]
    result = paginate_document(_doc(*blocks))
    assert len(_homes(result, shape)) == 1


@pytest.mark.parametrize("keep_lines", [False, True])
def test_a_paragraph_wraps_around_its_object_on_the_next_page(keep_lines) -> None:
    base = [_para(1) for _ in range(100)]
    on_first = len(paginate_document(_doc(*base)).pages[0].regions[0].columns[0].fragments)
    shape = _shape("paragraph", 5.0)
    anchor = _para(8, shape)
    anchor.p_pr.keep_lines = keep_lines
    anchor.p_pr.keep_next = keep_lines
    result = paginate_document(_doc(*[_para(1) for _ in range(on_first)], anchor, _para(4)))
    assert _homes(result, shape) == [1]
    assert _overlaps(result) == []
    frag = result.pages[1].regions[0].columns[0].fragments[0]
    assert frag.paragraph is anchor
    beside = [line for line in frag.lines if line.top < 60.0]
    assert len({round(line.top, 1) for line in beside}) < len(beside)  # text on both sides


def test_lines_left_for_the_next_page_are_not_narrowed_by_the_first_ones_object() -> None:
    base = [_para(1) for _ in range(100)]
    on_first = len(paginate_document(_doc(*base)).pages[0].regions[0].columns[0].fragments)
    shape = _shape("paragraph", 0.0, w=200.0, h=400.0)
    shape.float_pr.pos_h.offset = 0.0
    anchor = _para(12, shape)
    result = paginate_document(_doc(*[_para(1) for _ in range(on_first - 4)], anchor))
    assert len(result.pages) == 2
    text = ""
    for page in result.pages:
        for frag in page.regions[0].columns[0].fragments:
            if frag.paragraph is anchor:
                text += "".join(p.text or "" for ln in frag.lines for p in ln.portions)
    assert text == TEXT * 12
    assert result.pages[1].regions[0].columns[0].fragments[0].lines[0].indent_left == 0.0


def test_a_rolled_back_heading_takes_its_object_along_once() -> None:
    base = [_para(1) for _ in range(100)]
    on_first = len(paginate_document(_doc(*base)).pages[0].regions[0].columns[0].fragments)
    shape = _shape("paragraph", 0.0, WrapMode.SQUARE, w=40.0, h=10.0)
    heading = Paragraph(runs=[shape, TextItem("Heading")])
    heading.p_pr.keep_next = True
    body = _para(6)
    body.p_pr.keep_lines = True
    result = paginate_document(_doc(*[_para(1) for _ in range(on_first - 1)], heading, body))
    assert _homes(result, shape) == [1]


def test_an_empty_last_line_moves_on_without_repeating_the_text() -> None:
    base = [_para(1) for _ in range(100)]
    on_first = len(paginate_document(_doc(*base)).pages[0].regions[0].columns[0].fragments)
    shape = _shape("paragraph", 0.0, w=40.0, h=10.0)
    anchor = Paragraph(runs=[shape, TextItem("one"), BreakItem(break_type="line")])
    anchor.p_pr.widow_control = False
    result = paginate_document(_doc(*[_para(1) for _ in range(on_first - 1)], anchor, _para(1)))
    text = "".join(
        p.text or ""
        for page in result.pages
        for frag in page.regions[0].columns[0].fragments
        if frag.paragraph is anchor
        for ln in frag.lines
        for p in ln.portions
    )
    assert text.strip() == "one"


def _bottoms(result) -> list[float]:
    """How far below the body's end each column reaches (negative: above it)."""
    return [
        col.top + frag.top + line.top + line.height - page.body_height
        for page in result.pages
        for region in page.regions
        for col in region.columns
        for frag in col.fragments
        for line in frag.lines
    ]


@pytest.mark.parametrize(
    ("before", "wrap", "size", "offset"),
    [
        (22, WrapMode.TOP_BOTTOM, (430.0, 150.0), 0.0),
        (24, WrapMode.SQUARE, (200.0, 200.0), 200.0),
        (0, WrapMode.TOP_BOTTOM, (200.0, 300.0), 0.0),
    ],
)
def test_text_pushed_down_by_an_object_stays_on_the_page(before, wrap, size, offset) -> None:
    shape = _shape("margin", offset, wrap, *size)
    shape.float_pr.pos_h = PositionH(rel="margin", offset=0.0)
    lead = [_para(before)] if before else []
    doc = _doc(*lead, _para(40, shape))
    if before:
        doc.sect.cols.num, doc.sect.cols.space = 2, 20.0
    result = paginate_document(doc)
    assert max(_bottoms(result)) <= 3.0  # the last line's leading may hang
    text = "".join(
        p.text or ""
        for page in result.pages
        for col in page.regions[0].columns
        for frag in col.fragments
        for ln in frag.lines
        for p in ln.portions
    )
    assert text == TEXT * (before + 40)


def test_a_column_beside_a_narrow_object_is_filled() -> None:
    shape = _shape("paragraph", 0.0, w=100.0, h=500.0)
    shape.float_pr.pos_h = PositionH(rel="column", align="center")
    result = paginate_document(_doc(_para(80, shape)))
    first = [b for b in _bottoms(result) if b <= 3.0]
    assert max(first) > -40.0
    assert max(_bottoms(result)) <= 3.0


def test_an_object_starts_level_with_its_paragraph_after_space() -> None:
    above, shape = _para(1), _shape("paragraph", 0.0)
    above.p_pr.sp.after = 24.0
    result = paginate_document(_doc(above, _para(3, shape)))
    page = result.pages[0]
    frag = page.regions[0].columns[0].fragments[1]
    (fb,) = page.float_boxes
    assert fb.y == pytest.approx(page.body_top + frag.top)


def test_objects_and_text_agree_on_a_page_with_a_gutter() -> None:
    doc = _doc(_para(), _para(), _para(3, _shape("paragraph", -60.0)))
    doc.sect.gutter = 60.0
    result = paginate_document(doc)
    assert _overlaps(result) == []
    assert result.pages[0].float_boxes[0].x == pytest.approx(result.pages[0].body_left + 100.0)
