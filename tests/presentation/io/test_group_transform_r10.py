# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1076: turned members of an unevenly stretched group, on the slide and in the file."""

from __future__ import annotations

import io
import math

import pytest

from atboffice.modules.presentation.io.group_space import Stretch, lies_on_its_side
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, edited, load, part, save

DECK = "tdf141463_GroupTransform"
#: The model keeps hundredths of a point.
GRAIN = 130
Numbers = tuple[int, ...]


def _box(xfrm, off: str = "off", ext: str = "ext") -> Numbers:
    a, b = xfrm.find(f"a:{off}", NS), xfrm.find(f"a:{ext}", NS)
    return tuple(int(v) for v in (a.get("x"), a.get("y"), b.get("cx"), b.get("cy")))


def _corners(shape: Shape, group: Shape) -> list[tuple[float, float]]:
    """The corners of a member on the slide, both turns applied."""

    def turn(px: float, py: float, about: Shape) -> tuple[float, float]:
        cx, cy, a = about.x + about.w / 2, about.y + about.h / 2, math.radians(about.rot)
        dx, dy = px - cx, py - cy
        return cx + dx * math.cos(a) - dy * math.sin(a), cy + dx * math.sin(a) + dy * math.cos(a)

    x, y, w, h = shape.x, shape.y, shape.w, shape.h
    corners = ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
    return [turn(*turn(px, py, shape), group) for px, py in corners]


def test_a_member_on_its_side_swaps_the_stretch() -> None:
    (group,) = load(DECK).slides[0].shapes
    red, green = group.kids
    # 2880000 x 1440000 turned by 80 degrees in a group stretched to 1 x 2/3.
    assert (red.w, red.h) == pytest.approx((2880000 / 12700 * 2 / 3, 1440000 / 12700), abs=0.02)
    assert (green.w, green.h) == pytest.approx((group.w, group.h), abs=0.02)


def test_the_red_shape_sits_inside_the_green_one(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 900, round(900 * pres.h / pres.w))
    red = [
        (x * pres.w / 900, y * pres.w / 900)
        for x in range(900)
        for y in range(image.height())
        if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 120
    ]
    # The corners PowerPoint draws it at (read off its window in #1076), in slide widths.
    left, right = min(p[0] for p in red) / pres.w, max(p[0] for p in red) / pres.w
    top, bottom = min(p[1] for p in red) / pres.w, max(p[1] for p in red) / pres.w
    assert (left, right) == pytest.approx((193 / 423, 272 / 423), abs=0.006)
    assert (top, bottom) == pytest.approx((88 / 423, 193 / 423), abs=0.006)


def test_the_child_space_and_member_sizes_are_saved_as_loaded() -> None:
    before, after, _data = edited(DECK)
    path = ".//p:grpSp/p:grpSpPr/a:xfrm"
    old, new = before.find(path, NS), after.find(path, NS)
    assert _box(new, "chOff", "chExt") == _box(old, "chOff", "chExt")
    assert _box(new) == pytest.approx(_box(old), abs=GRAIN)
    members = ".//p:grpSp/p:sp/p:spPr/a:xfrm"
    pairs = list(zip(before.findall(members, NS), after.findall(members, NS), strict=True))
    assert len(pairs) == 2
    for was, now in pairs:
        assert _box(now) == pytest.approx(_box(was), abs=GRAIN)
        assert now.get("rot") == was.get("rot")


def _reloaded(pres: Presentation) -> Presentation:
    return read_pptx(io.BytesIO(save(pres)))


def test_moving_and_resizing_the_group_is_saved() -> None:
    pres = load(DECK)
    (group,) = pres.slides[0].shapes
    group.translate(30, -20)
    for kid in group.kids:
        kid.x = group.x + (kid.x - group.x) * 1.5
        kid.w *= 1.5
    group.w *= 1.5
    (again,) = _reloaded(pres).slides[0].shapes
    assert again.child_space == group.child_space
    for kid, was in zip(again.kids, group.kids, strict=True):
        for a, b in zip(_corners(kid, again), _corners(was, group), strict=True):
            assert a == pytest.approx(b, abs=0.05)


def test_a_nested_group_goes_with_the_box_of_its_group() -> None:
    pres = load(DECK)
    leaf = Shape(id="leaf", x=40, y=50, w=30, h=10, rot=60)
    inner = Shape(id="in", type="group", x=30, y=40, w=60, h=40, rot=90, kids=[leaf])
    inner.child_space = (0.0, 0.0, 600.0, 100.0)
    outer = Shape(id="out", type="group", x=10, y=20, w=200, h=100, kids=[inner])
    outer.child_space = (5.0, 5.0, 100.0, 400.0)
    pres.slides[0].shapes[:] = [outer]
    (again,) = _reloaded(pres).slides[0].shapes
    (nested,) = again.kids
    (inmost,) = nested.kids
    for now, was in ((again, outer), (nested, inner), (inmost, leaf)):
        assert (now.x, now.y, now.w, now.h) == pytest.approx((was.x, was.y, was.w, was.h), abs=0.1)
    assert again.child_space == pytest.approx(outer.child_space, abs=0.001)
    assert nested.child_space == pytest.approx(inner.child_space, abs=0.001)


def test_a_new_group_is_written_in_its_own_box() -> None:
    pres = load(DECK)
    kid = Shape(id="k", x=20, y=30, w=40, h=50, rot=90)
    pres.slides[0].shapes[:] = [
        Shape(id="g", type="group", x=10, y=20, w=100, h=80, kids=[kid]),
        Shape(id="s", x=1, y=2, w=3, h=4),
    ]
    root = part(save(pres))
    xfrm = root.find(".//p:grpSp/p:grpSpPr/a:xfrm", NS)
    assert _box(xfrm, "chOff", "chExt") == _box(xfrm)
    member = root.find(".//p:grpSp/p:sp/p:spPr/a:xfrm", NS)
    assert _box(member) == (254000, 381000, 508000, 635000)
    after = root.findall("p:cSld/p:spTree/p:sp/p:spPr/a:xfrm", NS)[0]
    assert _box(after) == (12700, 25400, 38100, 50800)  # not in the group's space


def test_a_group_dict_keeps_its_child_space() -> None:
    (group,) = load(DECK).slides[0].shapes
    assert group.child_space is not None
    assert Shape.from_dict(group.to_dict()).child_space == group.child_space


@pytest.mark.parametrize(
    ("rot", "side"),
    [(0, False), (44.9, False), (45, True), (90, True), (134.9, True), (135, False)]
    + [(180, False), (225, True), (270, True), (315, False), (-80, True)],
)
def test_which_turns_lie_on_their_side(rot, side) -> None:
    assert lies_on_its_side(rot) is side


@pytest.mark.parametrize("rot", [0.0, 30.0, 90.0])
def test_a_stretch_can_be_undone(rot) -> None:
    here, there = (10.0, 20.0, 300.0, 50.0), (0.0, -5.0, 60.0, 200.0)
    box = (40.0, 30.0, 25.0, 10.0)
    out = Stretch.between(here, there).box(box, rot)
    assert Stretch.between(there, here).box(out, rot) == pytest.approx(box)
