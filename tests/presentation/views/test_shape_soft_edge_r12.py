# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1122: shapes with a soft edge fade out inside their outline; their text stays sharp."""

from __future__ import annotations

import copy

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing.effect_painter import paint_soft_edge_shape, soft_edge_of
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, edited, load

DECK = "shape-soft-edges"
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
K = 2  # pixels to a point


def _soft(rad: object) -> dict[str, str]:
    return {"softEdge": f'<a:softEdge {A} rad="{rad}"/>'}


def _render(pres) -> QImage:
    return render_slide_high_fidelity(pres.slides[0], pres, round(pres.w * K), round(pres.h * K))


@pytest.mark.parametrize(
    ("effects", "radius"),
    [
        (_soft(127000), 10.0),
        (_soft(0), None),
        (_soft(-5), None),
        (_soft("odd"), None),
        (_soft("inf"), None),
        ({"softEdge": "<broken"}, None),
        ({}, None),
        (None, None),
    ],
)
def test_the_radius_is_read_from_its_markup(effects, radius) -> None:
    assert soft_edge_of(effects) == radius


def test_the_soft_edges_are_saved_as_they_were() -> None:
    before, after, _data = edited(DECK)
    for xml in (before, after):
        assert [e.get("rad") for e in xml.iterfind(".//a:softEdge", NS)] == ["228600", "127080"]


def test_the_rectangle_fades_as_in_powerpoint(qapp) -> None:
    pres = load(DECK)
    box = pres.slides[0].shapes[1]
    image = _render(pres)

    def blue(inside: float) -> int:
        x, y = round((box.x + inside) * K), round((box.y + box.h * 0.3) * K)
        return image.pixelColor(x, y).blue()

    # The fill is 81D41A on white; PowerPoint is half way 10 points in, at the radius.
    assert blue(0) > 240
    assert 90 < blue(10) < 190
    assert blue(20) < 50


def test_the_diamond_has_no_hard_outline_left(qapp) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    image = _render(pres)
    y = round((shape.y + shape.h / 2) * K)
    row = [image.pixelColor(x, y).red() for x in range(round(shape.x * K) - 20, image.width() // 2)]
    assert max(abs(a - b) for a, b in zip(row, row[1:])) < 25
    assert min(row) < 75


def test_the_text_stays_sharp_and_dark(qapp) -> None:
    pres = load(DECK)
    box = pres.slides[0].shapes[1]
    image = _render(pres)
    spots = (
        image.pixelColor(x, y).lightness()
        for x in range(round(box.x * K), round((box.x + box.w) * K))
        for y in range(round((box.y + box.h * 0.4) * K), round((box.y + box.h * 0.6) * K))
    )
    assert min(spots) < 30


def test_a_shape_in_a_group_is_soft_too(qapp) -> None:
    pres = load(DECK)
    slide = pres.slides[0]
    box = slide.shapes[1]
    alone = _render(pres)
    kid = copy.deepcopy(box)
    group = Shape(id="g", type="group", x=box.x, y=box.y, w=box.w, h=box.h, kids=[kid])
    slide.shapes[1] = group
    grouped = _render(pres)
    x, y = round((box.x + 8) * K), round((box.y + box.h * 0.3) * K)
    assert grouped.pixelColor(x, y).blue() == pytest.approx(alone.pixelColor(x, y).blue(), abs=12)


@pytest.mark.parametrize("radius", [0.2, 5.0, 60.0, 5000.0])
@pytest.mark.parametrize("size", [0.0, 40.0, 4000.0])
def test_any_radius_and_size_is_painted(qapp, radius, size) -> None:
    image = QImage(100, 100, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)
    path = QPainterPath()
    path.addRect(20, 20, size, size)
    painter = QPainter(image)
    paint_soft_edge_shape(
        painter, path, radius, lambda canvas: canvas.fillPath(path, QColor("red")), 1.0
    )
    painter.end()
    assert image.pixelColor(5, 5) == QColor("white")
    if radius >= 60.0 and size == 40.0:  # nothing is left of a shape this small
        assert image.pixelColor(40, 40).green() > 240
