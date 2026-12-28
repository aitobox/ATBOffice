# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1168: groups with a tiny child space, and text that says it has no warp."""

from __future__ import annotations

import io
import re

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    load,
    part,
    save,
    with_parts,
)

DECK = "tdf165321"
OFF_X, SCALE_X = 395288, 8424863 / 5307
OFF_Y, SCALE_Y = 984251, 1382713 / 871


def _numbers(xfrm) -> dict[str, tuple[str, ...]]:
    return {el.tag.split("}")[1]: tuple(el.attrib.values()) for el in xfrm}


def _transforms(root) -> list[dict[str, tuple[str, ...]]]:
    return [_numbers(x) for x in root.findall(".//p:grpSp//a:xfrm", NS)]


def _reopened(pres: Presentation) -> Presentation:
    return read_pptx(io.BytesIO(save(pres)))


def test_the_transforms_are_saved_to_the_unit() -> None:
    before, after, _data = edited(DECK)
    assert len(_transforms(before)) == 3
    assert _transforms(after) == _transforms(before)


def test_the_members_are_where_the_file_puts_them() -> None:
    first, second = load(DECK).slides[0].shapes[0].kids
    for kid, (x, y, w, h) in ((first, (311, 1208, 1495, 816)), (second, (4166, 1263, 1452, 816))):
        assert kid.x == pytest.approx((OFF_X + (x - 311) * SCALE_X) / 12700, abs=0.01)
        assert kid.y == pytest.approx((OFF_Y + (y - 1208) * SCALE_Y) / 12700, abs=0.01)
        assert (kid.w, kid.h) == pytest.approx((w * SCALE_X / 12700, h * SCALE_Y / 12700), abs=0.01)


def test_moving_the_group_leaves_its_child_space_alone() -> None:
    pres = load(DECK)
    was = _transforms(part(fixture(DECK)))
    pres.slides[0].shapes[0].translate(36.0, 12.0)
    now = _transforms(part(save(pres)))
    assert now[1:] == was[1:]
    assert (now[0]["chOff"], now[0]["chExt"]) == (was[0]["chOff"], was[0]["chExt"])
    x, y = (int(v) for v in now[0]["off"])
    assert (x, y) == pytest.approx((OFF_X + 36 * 12700, OFF_Y + 12 * 12700), abs=130)


def test_a_moved_member_is_saved_where_it_went() -> None:
    pres = load(DECK)
    kid = pres.slides[0].shapes[0].kids[0]
    kid.x += 50.0
    kid.w += 20.0
    want = (kid.x, kid.y, kid.w, kid.h)
    again = _reopened(pres).slides[0].shapes[0].kids
    # One unit of this child space is an eighth of a point on the slide.
    assert (again[0].x, again[0].y, again[0].w, again[0].h) == pytest.approx(want, abs=0.13)
    assert _transforms(part(save(pres)))[2] == _transforms(part(fixture(DECK)))[2]


def _nested() -> bytes:
    """The deck with its first member in a group of its own, a tenth of the size again."""

    def slide(xml: bytes) -> bytes:
        start = xml.index(b"<p:sp>")
        end = xml.index(b"</p:sp>") + len(b"</p:sp>")
        member = re.sub(
            rb'<a:off x="311" y="1208"/><a:ext cx="1495" cy="816"/>',
            b'<a:off x="7" y="9"/><a:ext cx="150" cy="82"/>',
            xml[start:end],
        )
        head = (
            b'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="40" name="Inner"/><p:cNvGrpSpPr/><p:nvPr/>'
            b'</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="311" y="1208"/><a:ext cx="1495" cy="816"/>'
            b'<a:chOff x="7" y="9"/><a:chExt cx="150" cy="82"/></a:xfrm></p:grpSpPr>'
        )
        return xml[:start] + head + member + b"</p:grpSp>" + xml[end:]

    return with_parts(fixture(DECK), {SLIDE: slide})


def test_a_group_in_a_tiny_space_keeps_its_members() -> None:
    source = _nested()
    pres = read_pptx(io.BytesIO(source))
    inner = pres.slides[0].shapes[0].kids[0]
    (leaf,) = inner.kids
    plain = load(DECK).slides[0].shapes[0].kids[0]
    for shape in (inner, leaf):
        assert (shape.x, shape.y, shape.w, shape.h) == pytest.approx(
            (plain.x, plain.y, plain.w, plain.h), abs=0.02
        )
    add_textbox(pres)
    assert _transforms(part(save(pres))) == _transforms(part(source))


def test_a_mirrored_group_mirrors_its_members() -> None:
    flipped = with_parts(
        fixture(DECK),
        {SLIDE: lambda xml: xml.replace(b'"auto"><a:xfrm>', b'"auto"><a:xfrm flipH="1">', 1)},
    )
    pres = read_pptx(io.BytesIO(flipped))
    group, plain = pres.slides[0].shapes[0], load(DECK).slides[0].shapes[0]
    for kid, was in zip(group.kids, plain.kids, strict=True):
        assert kid.x + kid.w == pytest.approx(2 * group.x + group.w - was.x, abs=0.03)
    add_textbox(pres)
    again = _reopened(pres).slides[0].shapes[0]
    assert [k.x for k in again.kids] == pytest.approx([k.x for k in group.kids], abs=0.03)


def test_a_copy_of_the_group_is_saved_the_same() -> None:
    pres = load(DECK)
    shapes = pres.slides[0].shapes
    shapes[0] = Shape.from_dict(shapes[0].to_dict())
    add_textbox(pres)
    assert _transforms(part(save(pres))) == _transforms(part(fixture(DECK)))


def test_no_warp_is_kept_and_not_drawn_as_one(qapp) -> None:
    text = load(DECK).slides[0].shapes[0].kids[0].text
    assert text.warp is None and text.says_no_warp
    assert TextBody.from_dict(text.to_dict()).says_no_warp
    before, after, _data = edited(DECK)
    for root in (before, after):
        found = root.findall(".//a:bodyPr/a:prstTxWarp", NS)
        assert [w.get("prst") for w in found] == ["textNoShape"] * 2
    editor = ShapeTextEditorItem(ShapeGraphicsItem(load(DECK).slides[0].shapes[0].kids[0]))
    assert editor.to_text_body().says_no_warp


def test_text_that_does_not_mention_a_warp_stays_so() -> None:
    _before, after, _data = edited("bulletColor")
    assert after.find(".//a:prstTxWarp", NS) is None
