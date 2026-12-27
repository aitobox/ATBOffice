# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1141: the 3-D look of WordArt text (``a:bodyPr`` with ``a:scene3d``/``a:sp3d``)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor

from atboffice.drawing.scene3d import (
    scene3d_transform,
    text_wall_color,
    turned_plane_transform,
)
from atboffice.modules.common.wordart_textpath import fitted_text_path, textpath_font
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, edited, load, part, save

DECK = "tdf140865Wordart3D"
BOX = QRectF(0, 0, 300, 100)


def _canonical(el) -> bytes:
    return ET.tostring(el, method="c14n", exclusive=True)


def _body(pres) -> TextBody:
    return pres.slides[0].shapes[0].text


def test_the_scene_survives_saving_in_schema_order() -> None:
    before, after, _data = edited(DECK)
    old, new = (xml.find(".//p:sp/p:txBody/a:bodyPr", NS) for xml in (before, after))
    order = ["prstTxWarp", "spAutoFit", "scene3d", "sp3d"]
    assert [ET.QName(kid).localname for kid in new] == order
    for name in ("a:scene3d", "a:sp3d"):
        assert _canonical(old.find(name, NS)) == _canonical(new.find(name, NS))
    assert [r.get("sz") for r in after.iterfind(".//p:sp[1]//a:rPr", NS)][:1] == [None]


def test_a_scene_taken_away_is_gone_from_the_file() -> None:
    pres = load(DECK)
    _body(pres).scene3d = None
    assert part(save(pres)).find(".//a:bodyPr/a:scene3d", NS) is None


def test_copies_and_typing_keep_the_scene(qapp) -> None:
    shape = load(DECK).slides[0].shapes[0]
    scene = shape.text.scene3d
    assert scene["extrusion_color"] == "#990000" and scene["contour_color"] == "#009876"
    assert scene["extrusion_h"] == pytest.approx(27.0) and scene["contour_w"] == 1.0
    assert TextBody.from_dict(shape.text.to_dict()).scene3d == scene
    assert ShapeTextEditorItem(ShapeGraphicsItem(shape)).to_text_body().scene3d == scene


def test_the_slide_shows_the_turned_solid_letters(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1320, 880)

    def box(match) -> QRectF:
        spots = [
            (x, y)
            for y in range(0, 880, 2)
            for x in range(0, 1320, 2)
            if match(image.pixelColor(x, y))
        ]
        xs, ys = [x for x, _y in spots], [y for _x, y in spots]
        return QRectF(QPointF(min(xs), min(ys)), QPointF(max(xs), max(ys)))

    front = box(lambda c: c.red() > 200 and c.green() > 200 and c.blue() < 60)
    walls = box(lambda c: c.red() > 60 and c.green() < 20 and c.blue() < 20)
    # In PowerPoint's picture the letters span 261..833 by 285..552 and the walls start at 235.
    assert front.left() == pytest.approx(261, abs=8) and front.right() == pytest.approx(833, abs=8)
    # (287 there: in Arial Black the W is as tall as the d.)
    assert front.top() == pytest.approx(300, abs=14)
    assert front.bottom() == pytest.approx(552, abs=12)
    assert walls.left() == pytest.approx(235, abs=8)
    assert walls.top() < front.top() - 8


def test_the_item_covers_the_whole_solid(qapp) -> None:
    shape = load(DECK).slides[0].shapes[0]
    flat = load(DECK).slides[0].shapes[0]
    flat.text.scene3d = None
    solid, plain = (ShapeGraphicsItem(s).boundingRect() for s in (shape, flat))
    assert solid.contains(plain) and solid != plain


def test_a_plane_turned_about_both_axes_is_slanted() -> None:
    scene = {"camera": "orthographicFront", "lat": 20.0, "lon": 330.0}
    turn = turned_plane_transform(200, 100, scene)
    left, right = turn.map(QPointF(0, 50)), turn.map(QPointF(200, 50))
    assert right.x() - left.x() == pytest.approx(173.2, abs=0.1)
    assert right.y() - left.y() == pytest.approx(-34.2, abs=0.1)
    assert turn.map(QPointF(100, 50)) == QPointF(100, 50)
    perspective = {"camera": "perspectiveFront", "lat": 20.0, "lon": 330.0}
    expected = scene3d_transform(200, 100, perspective)
    assert turned_plane_transform(200, 100, perspective) == expected
    assert turned_plane_transform(200, 100, None).isIdentity()


def test_walls_facing_the_light_are_brighter() -> None:
    base = QColor("#990000")
    shades = [text_wall_color(base, n / 10).red() for n in range(-10, 11)]
    assert shades == sorted(shades) and shades[0] < 60 and shades[-1] > 200


@pytest.mark.parametrize("adj", [None, 0.2, 0.56338, 0.9])
def test_the_curve_presets_mirror_each_other(qapp, adj) -> None:
    font = textpath_font("Arial")
    down = fitted_text_path(
        "HHHHHHHHH", font, BOX, "textCurveDown", adj=adj, trim=True
    ).boundingRect()
    up = fitted_text_path("HHHHHHHHH", font, BOX, "textCurveUp", adj=adj, trim=True).boundingRect()
    assert down.top() == pytest.approx(up.top(), abs=0.5)
    assert down.top() == pytest.approx(0.0, abs=0.5)
    assert down.bottom() == pytest.approx(100.0, abs=0.5)


def test_curve_down_falls_to_its_adjustment(qapp) -> None:
    font = textpath_font("Arial")
    path = fitted_text_path("HHHHHHHH", font, BOX, "textCurveDown", adj=0.5, trim=True)
    right_edge = path.intersected(_strip(296, 300)).boundingRect()
    assert right_edge.top() == pytest.approx(51, abs=2)
    assert right_edge.bottom() == pytest.approx(82, abs=2)


def _strip(left: float, right: float):
    from PySide6.QtGui import QPainterPath

    strip = QPainterPath()
    strip.addRect(QRectF(left, -50, right - left, 300))
    return strip
