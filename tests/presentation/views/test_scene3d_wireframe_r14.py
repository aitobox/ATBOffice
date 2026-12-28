# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1169: an extruded shape with a wireframe material shows its edges only."""

from __future__ import annotations

import io

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainterPath

from atboffice.drawing.scene3d import _edge_points, extrusion_vector, is_wireframe
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, SLIDE, edited, fixture, load, with_parts

DECK = "Scene3d_material_wireframe"
WIDTH = 1000


def _deck(*swaps: tuple[bytes, bytes]) -> Presentation:
    def slide(xml: bytes) -> bytes:
        for old, new in swaps:
            assert old in xml
            xml = xml.replace(old, new)
        return xml

    return read_pptx(io.BytesIO(with_parts(fixture(DECK), {SLIDE: slide})))


def _render(pres: Presentation) -> QImage:
    return render_slide_high_fidelity(pres.slides[0], pres, WIDTH, round(WIDTH * pres.h / pres.w))


def _dark(image: QImage, pres: Presentation, x: float, y: float) -> bool:
    """True where there is a dark pixel within two of the point (in slide points)."""
    k = WIDTH / pres.w
    px, py = round(x * k), round(y * k)
    return any(
        image.pixelColor(px + dx, py + dy).lightness() < 140
        for dx in range(-2, 3)
        for dy in range(-2, 3)
    )


def test_the_front_the_back_and_the_edges_between_them_are_drawn(qapp) -> None:
    pres = load(DECK)
    shape: Shape = pres.slides[0].shapes[0]
    ex, ey = extrusion_vector(shape.scene3d)
    assert ex < -10 and ey < -10  # the camera sees the top and the left
    image = _render(pres)
    x, y, w, h = shape.x, shape.y, shape.w, shape.h
    for left, top in ((x, y), (x + ex, y + ey)):
        for px, py in ((0.3, 0), (0.3, 1), (0, 0.6), (1, 0.6)):
            assert _dark(image, pres, left + px * w, top + py * h)
    for cx, cy in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
        assert _dark(image, pres, cx + ex / 2, cy + ey / 2)


def test_nothing_is_filled(qapp) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    image, k = _render(pres), WIDTH / pres.w
    for px, py in ((0.4, 0.4), (0.5, 0.6), (0.7, 0.3)):
        at = image.pixelColor(
            round((shape.x + px * shape.w) * k), round((shape.y + py * shape.h) * k)
        )
        assert at.name() == "#ffffff"


def test_without_a_line_the_edges_take_the_fill_colour(qapp) -> None:
    line = b'<a:ln><a:solidFill><a:schemeClr val="tx1"/></a:solidFill></a:ln>'
    pres = _deck((line, b"<a:ln><a:noFill/></a:ln>"))
    shape = pres.slides[0].shapes[0]
    image, k = _render(pres), WIDTH / pres.w
    x, y = round(shape.x * k), round((shape.y + shape.h * 0.6) * k)
    column = [image.pixelColor(x + d, y) for d in range(-2, 3)]
    assert any(c.blue() > c.red() + 40 for c in column)


def test_other_materials_stay_as_they_were(qapp) -> None:
    pres = _deck((b"legacyWireframe", b"matte"))
    shape = pres.slides[0].shapes[0]
    assert not is_wireframe(shape.scene3d)
    assert extrusion_vector(shape.scene3d) == (0.0, 0.0)
    image, k = _render(pres), WIDTH / pres.w
    middle = image.pixelColor(
        round((shape.x + shape.w / 2) * k), round((shape.y + shape.h / 2) * k)
    )
    assert middle.blue() > 150 and middle.red() < 120


def test_the_back_lies_within_the_item(qapp) -> None:
    shape = load(DECK).slides[0].shapes[0]
    ex, ey = extrusion_vector(shape.scene3d)
    assert (
        ShapeGraphicsItem(shape)
        .boundingRect()
        .contains(QRectF(0, 0, shape.w, shape.h).translated(ex, ey))
    )


def test_a_member_of_a_group_is_a_wireframe_too(qapp) -> None:
    pres = load(DECK)
    kid = pres.slides[0].shapes[0]
    group = Shape(id="g", type="group", x=kid.x, y=kid.y, w=kid.w, h=kid.h, kids=[kid])
    alone = _render(load(DECK))
    pres.slides[0].shapes[:] = [group]
    image, k = _render(pres), WIDTH / pres.w
    x, y = round((kid.x + kid.w * 0.4) * k), round((kid.y + kid.h * 0.4) * k)
    assert image.pixelColor(x, y) == alone.pixelColor(x, y)


@pytest.mark.parametrize("kind", ["rect", "ellipse"])
def test_where_edges_run_back(kind: str) -> None:
    path = QPainterPath()
    if kind == "rect":
        path.addRect(QRectF(0, 0, 100, 60))
    else:
        path.addEllipse(QRectF(0, 0, 100, 100))
    (outline,) = path.toSubpathPolygons()
    points = _edge_points(outline, -10.0, -10.0)
    assert len(points) == (4 if kind == "rect" else 2)


def test_the_markup_is_saved_as_it_was() -> None:
    before, after, _data = edited(DECK)
    for tag in ("scene3d", "sp3d"):
        was, now = (ET.tostring(r.find(f".//p:spPr/a:{tag}", NS)) for r in (before, after))
        assert was == now
