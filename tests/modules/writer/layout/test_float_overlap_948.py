# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Objects that may not overlap (allowOverlap="0") are kept apart (#948)."""

from __future__ import annotations

import itertools

import pytest

from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import Document, Paragraph, Story, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapDist,
    WrapMode,
)


def _shape(
    x: float, y: float, size=(80.0, 50.0), wrap=WrapMode.SQUARE, rotation: float = 0.0, **kw
) -> ShapeItem:
    shape = ShapeItem(width=size[0], height=size[1], rotation=rotation)
    shape.float_pr = FloatProperties(
        wrap=wrap, pos_h=PositionH(offset=x), pos_v=PositionV(rel="page", offset=y), **kw
    )
    return shape


def _lay_out(*shapes, header=()):
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[*shapes, TextItem("text")])]
    if header:
        doc.hf["r1"] = Story(kind="hdr", blocks=[Paragraph(runs=list(header))])
        doc.sect.refs = {"hdr": {"default": "r1"}}
    reindex(doc)
    result = paginate_document(doc)
    boxes = [fb for page in result.pages for fb in page.float_boxes]
    return [next(fb for fb in boxes if fb.item is s) for s in shapes]


def _overlap(a, b) -> bool:
    (al, at, ar, ab), (bl, bt, br, bb) = a.wrap_rect(), b.wrap_rect()
    return al < br - 0.02 and bl < ar - 0.02 and at < bb - 0.02 and bt < ab - 0.02


MODES = [WrapMode.SQUARE, WrapMode.TOP_BOTTOM, WrapMode.IN_FRONT, WrapMode.BEHIND]


@pytest.mark.parametrize(("one", "two"), list(itertools.product(MODES, MODES)))
def test_no_wrap_mode_may_overlap(one, two) -> None:
    a, b = _lay_out(
        _shape(0.0, 200.0, wrap=one), _shape(10.0, 210.0, wrap=two, allow_overlap=False)
    )
    assert not _overlap(a, b)
    assert a.y == 200.0 and b.y >= 250.0


@pytest.mark.parametrize("wrap", [WrapMode.SQUARE, WrapMode.IN_FRONT])
@pytest.mark.parametrize(
    ("first", "second", "apart"),
    [(True, True, False), (True, False, True), (False, True, True), (False, False, True)],
)
def test_one_object_is_enough_to_forbid_it(wrap, first, second, apart) -> None:
    a, b = _lay_out(
        _shape(0.0, 200.0, wrap=wrap, allow_overlap=first),
        _shape(10.0, 210.0, wrap=wrap, allow_overlap=second),
    )
    assert _overlap(a, b) != apart
    assert a.y == 200.0
    if not apart:
        assert b.y == 210.0


def test_a_turned_object_keeps_what_it_covers_free() -> None:
    # 100 x 20 turned upright covers 100 points in height, 40 above and below its box.
    turned = _shape(0.0, 240.0, (100.0, 20.0), rotation=90.0)
    below = _shape(20.0, 270.0, (60.0, 20.0), allow_overlap=False)
    a, b = _lay_out(turned, below)
    assert b.y == pytest.approx(300.0)
    # Beside it there is room that its box without the turn would take.
    a, b = _lay_out(turned, _shape(70.0, 245.0, (20.0, 10.0), allow_overlap=False))
    assert b.y == 245.0
    # It is itself moved until its upper end is clear.
    a, b = _lay_out(
        _shape(0.0, 200.0, (100.0, 30.0)),
        _shape(0.0, 240.0, (100.0, 20.0), rotation=90.0, allow_overlap=False),
    )
    assert b.wrap_rect()[1] == pytest.approx(230.0)


def test_the_room_for_effects_counts() -> None:
    glow = _shape(0.0, 200.0, effect_extent=WrapDist(0.0, 12.0, 0.0, 0.0))
    _a, b = _lay_out(glow, _shape(0.0, 255.0, allow_overlap=False))
    assert b.y == pytest.approx(262.0)


def test_objects_that_touch_are_left_where_they_are() -> None:
    _a, b, c = _lay_out(
        _shape(0.0, 200.0),
        _shape(0.0, 250.0, allow_overlap=False),
        _shape(80.0, 200.0, allow_overlap=False),
    )
    assert (b.y, c.y) == (250.0, 200.0)


def test_a_turned_object_stays_on_the_page() -> None:
    _a, b = _lay_out(
        _shape(0.0, 600.0, (100.0, 150.0)),
        _shape(0.0, 640.0, (100.0, 20.0), rotation=90.0, allow_overlap=False),
    )
    assert b.wrap_rect()[3] <= 792.0 + 0.01


def test_an_object_of_the_header_does_not_push_those_of_the_body() -> None:
    logo = _shape(0.0, 200.0, allow_overlap=False)
    (fb,) = _lay_out(_shape(10.0, 210.0), header=[logo])
    assert fb.y == 210.0
