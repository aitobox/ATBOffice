# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1254: a soft edge eats away at a line from its sides, and a thin one is gone."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor, QImage

from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "AutoShapes_2D_Soft Edges (5 Point)"
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
SOFT = {"softEdge": f'<a:softEdge {A} rad="63500"/>'}
K = 2  # pixels to a point
WHITE = QColor("#FFFFFF")


def _render(pres) -> QImage:
    return render_slide_high_fidelity(pres.slides[0], pres, round(pres.w * K), round(pres.h * K))


def _line_deck(width: float, effects: dict | None = SOFT, grouped: bool = False, **line):
    pres = load(DECK)
    slide = pres.slides[0]
    slide.bg = Fill.solid("#FFFFFF")
    shape = Shape(
        id="line",
        type="line",
        geom="line",
        x=100,
        y=200,
        w=300,
        h=0.01,
        fill=Fill.none(),
        line=Line(color="#0000FF", width=width, **line),
        effects=effects,
    )
    if grouped:
        shape = Shape(id="g", type="group", x=100, y=200, w=300, h=0.01, kids=[shape])
    slide.shapes[:] = [shape]
    slide.hide_master = True
    return pres


def _inked(image: QImage, left: int, top: int, right: int, bottom: int) -> int:
    return sum(
        image.pixelColor(x, y) != WHITE for x in range(left, right) for y in range(top, bottom)
    )


def test_the_connector_of_the_deck_is_not_seen_and_the_shapes_are(qapp) -> None:
    pres = load(DECK)
    line = next(s for s in pres.slides[0].shapes if s.is_connector)
    shown = _render(pres)
    others = [s for s in pres.slides[0].shapes if not s.is_connector]
    pres.slides[0].shapes[:] = others
    assert shown == _render(pres)
    line.effects = None
    pres.slides[0].shapes.append(line)
    assert shown != _render(pres)  # without its soft edge the line is there


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("width", [0.75, 10.0])
def test_a_line_its_soft_edge_reaches_through_is_gone(qapp, width, grouped) -> None:
    pres = _line_deck(width, grouped=grouped, tail={"type": "arrow"}, head={"type": "oval"})
    image = _render(pres)
    assert _inked(image, 180, 340, 840, 460) == 0


@pytest.mark.parametrize("grouped", [False, True])
def test_a_thick_line_stays_with_soft_sides(qapp, grouped) -> None:
    image = _render(_line_deck(40.0, grouped=grouped))

    def blueness(off: float) -> int:
        return 255 - image.pixelColor(250 * K, round((200 + off) * K)).red()

    assert blueness(0) > 235
    assert 80 < blueness(15) < 190  # half is left at the radius, 5 points inside the edge
    assert blueness(19.5) < 50
    assert blueness(22) == 0


def test_the_arrowhead_of_a_thick_line_fades_with_it(qapp) -> None:
    tail = {"type": "triangle", "w": "med", "len": "med"}
    image = _render(_line_deck(20.0, tail=tail))
    x = 345 * K  # inside the head, beyond the sides of the line
    head = 255 - image.pixelColor(x, round((200 + 16) * K)).red()
    assert head > 60
    assert 255 - image.pixelColor(250 * K, round((200 + 16) * K)).red() == 0


def test_a_line_without_a_soft_edge_is_painted_as_ever(qapp) -> None:
    image = _render(_line_deck(4.0, effects=None, tail={"type": "arrow"}))
    assert image.pixelColor(250 * K, 200 * K) == QColor("#0000FF")
    assert _inked(image, 380 * K, 205 * K, 400 * K, 212 * K) > 0


def test_the_soft_edge_of_the_connector_is_saved() -> None:
    before, after, _data = edited(DECK)
    for xml in (before, after):
        assert xml.find(".//p:cxnSp/p:spPr/a:effectLst/a:softEdge", NS).get("rad") == "63500"
