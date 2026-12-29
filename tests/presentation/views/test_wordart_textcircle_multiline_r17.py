# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1252: each paragraph of WordArt round a circle has a circle of its own."""

from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QFont, QPainterPath

from atboffice.modules.common.wordart_arcs import follow_path_lines
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_warp import warp_overhang
from tests.presentation.pptx_r9_helpers import edited, load

DECK = "tdf125582_TextOnCircle"
RECT = QRectF(-80, -80, 160, 160)  # the centre of the circle is at 0, 0
HALF = {"adj": 16200000.0}  # from the top, clockwise, to the bottom
LINES = ["Fontwork 40pt", "type Circle curve"]


def _radii(path: QPainterPath) -> tuple[float, float]:
    points = [path.pointAtPercent(i / 2000) for i in range(2001)]
    radii = [math.hypot(p.x(), p.y()) for p in points]
    return min(radii), max(radii)


def _angles(path: QPainterPath) -> tuple[float, float]:
    points = [path.pointAtPercent(i / 2000) for i in range(2001)]
    angles = [math.degrees(math.atan2(p.y(), p.x())) for p in points]
    return min(angles), max(angles)


def _lines(lines, size=40.0, warp="textCircle", rect=RECT, guides=HALF, align="l"):
    return follow_path_lines(lines, QFont("Liberation Sans"), size, warp, rect, guides, align)


def test_the_last_line_stands_on_the_circle_and_the_first_outside_it(qapp) -> None:
    outer, inner = _lines(LINES)
    line = 40.0 * 1.117  # the line height of the font
    assert _radii(inner)[1] == pytest.approx(80 + 26, abs=2.5)
    assert _radii(outer)[1] - _radii(inner)[1] == pytest.approx(line, abs=2.5)
    assert _radii(outer)[0] > _radii(inner)[1] - 10


def test_the_lines_reach_as_far_round_as_in_powerpoint(qapp) -> None:
    outer, inner = _lines(LINES)
    assert _angles(outer) == pytest.approx((-89, 9), abs=4)
    assert _angles(inner) == pytest.approx((-88, 89), abs=4)


def test_the_lines_are_made_smaller_alike(qapp) -> None:
    alone = _lines(["HHH", "HHH"])
    beside_a_long_one = _lines(["HHH", "a text far too long for this circle"])
    heights = [_radii(p[0])[1] - _radii(p[0])[0] for p in (alone, beside_a_long_one)]
    assert heights[1] < heights[0] * 0.7


@pytest.mark.parametrize("align", ["l", "ctr", "r"])
def test_alignment_is_along_the_arc(qapp, align) -> None:
    outer, _inner = _lines(["I", "I"], align=align)
    middle = sum(_angles(outer)) / 2
    assert middle == pytest.approx({"l": -88, "ctr": 0, "r": 88}[align], abs=4)


def test_one_line_is_where_it_was(qapp) -> None:
    (path,) = _lines(["One line"])
    low, high = _radii(path)
    assert low == pytest.approx(80, abs=2.5) and high == pytest.approx(80 + 29, abs=2.5)


def test_text_as_large_as_the_box_allows_stays_inside(qapp) -> None:
    paths = _lines(["one", "two", "three"], size=None, guides={"adj": 10819354.0})
    assert len(paths) == 3
    tops = [_radii(path)[1] for path in paths]
    assert tops == sorted(tops, reverse=True)


@pytest.mark.parametrize("size", [0.0, -3.0, 0.5, 4000.0])
@pytest.mark.parametrize("rect", [QRectF(0, 0, 1, 1), QRectF(0, 0, 900, 2), RECT])
def test_odd_sizes_do_no_harm(qapp, size, rect) -> None:
    for path in _lines(LINES, size=size, rect=rect):
        box = path.boundingRect()
        assert all(math.isfinite(v) for v in (box.x(), box.y(), box.width(), box.height()))


def test_a_button_still_shares_out_its_lines(qapp) -> None:
    assert len(_lines(["a", "b", "c", "d"], warp="textButton", guides=None)) == 3


def test_the_deck_shows_two_arcs(qapp) -> None:
    pres = load(DECK)
    k = 2
    image = render_slide_high_fidelity(pres.slides[0], pres, round(pres.w * k), round(pres.h * k))
    (shape,) = [s for s in pres.slides[0].shapes if s.text and s.text.warp]
    y = round((shape.y + shape.h / 2) * k)
    row = [
        any(image.pixelColor(x, y + dy).lightness() < 128 for dy in range(-30, 31))
        for x in range(round((shape.x + shape.w / 2) * k), image.width())
    ]
    bands = sum(1 for before, now in zip(row, row[1:]) if now and not before)
    assert bands == 2


def test_the_canvas_repaints_all_of_the_text(qapp) -> None:
    pres = load(DECK)
    (shape,) = [s for s in pres.slides[0].shapes if s.text and s.text.warp]
    bounds = ShapeGraphicsItem(shape).boundingRect()
    assert bounds.right() > shape.w / 2 + 150 and bounds.top() < shape.h / 2 - 150
    assert warp_overhang(TextBody.from_text("a\nb")) == warp_overhang(None) == 0.0


def test_the_deck_is_saved_as_it_was() -> None:
    before, after, _data = edited(DECK)
    for xml in (before, after):
        assert "Fontwork 40pt" in "".join(xml.itertext())
