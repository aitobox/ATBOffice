# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1365: solids that face right, and the border and sides of a picture in space."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF

from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.drawing.scene3d import has_right_facing_light, is_lit_as_measured, scene3d_transform
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

CORNER = "Scene3d_shape_rotation"
PICTURE = "Scene3d_pureImage"
#: Places on the slide, 1319 pixels wide, and their colours in PowerPoint 2010.
FACES = {
    "left": ((450, 450), (27, 176, 176)),
    "top": ((487, 336), (0, 189, 189)),
    "step": ((670, 421), (0, 189, 189)),
    "front": ((537, 459), (255, 212, 180)),
    "foot": ((753, 475), (255, 212, 180)),
}


def _image(pres):
    return render_slide_high_fidelity(pres.slides[0], pres, 1319, round(1319 * pres.h / pres.w))


def _seen(pres) -> dict[str, tuple[int, ...]]:
    image = _image(pres)
    return {name: image.pixelColor(*at).getRgb()[:3] for name, (at, _color) in FACES.items()}


def test_the_sides_are_muted_teal(qapp) -> None:
    for name, color in _seen(load(CORNER)).items():
        assert color == pytest.approx(FACES[name][1], abs=8), name


def test_a_member_of_a_group_is_painted_alike(qapp) -> None:
    pres = load(CORNER)
    alone = _seen(pres)
    (kid,) = [s for s in pres.slides[0].shapes if s.scene3d]
    group = Shape(id="g", type="group", x=kid.x, y=kid.y, w=kid.w, h=kid.h, kids=[kid])
    pres.slides[0].shapes = [group]
    assert _seen(pres) == alone


def test_other_cameras_and_rigs_keep_their_light() -> None:
    scene = {"camera": "perspectiveHeroicRightFacing", "rig": "threePt"}
    assert has_right_facing_light(scene) and is_lit_as_measured(scene)
    for other in ({"camera": "perspectiveRight"}, {"rig": "twoPt"}, {"camera": "isometricRightUp"}):
        assert not has_right_facing_light({**scene, **other})
    assert not has_right_facing_light(None)


def test_the_legs_of_a_corner_are_measured_in_its_shorter_side() -> None:
    path = create_preset_path("corner", 200.0, 100.0)
    assert path.contains(QPointF(40, 20)) and not path.contains(QPointF(60, 20))
    assert path.contains(QPointF(150, 60)) and not path.contains(QPointF(150, 40))
    wide = create_preset_path("corner", 200.0, 100.0, {"adj1": 50000, "adj2": 150000})
    assert wide.contains(QPointF(140, 20)) and not wide.contains(QPointF(160, 20))


def _picture(pres) -> Shape:
    (shape,) = [s for s in pres.slides[0].shapes if s.scene3d]
    return shape


def test_no_flat_border_crosses_the_picture(qapp) -> None:
    pres = load(PICTURE)
    image, shape = _image(pres), _picture(pres)
    k = 1319 / pres.w
    x, y = round((shape.x + 12) * k), round((shape.y + shape.h / 2) * k)
    for column in range(round(shape.x * k) - 3, x):  # where its left edge was
        color = image.pixelColor(column, y)
        assert color.green() - max(color.red(), color.blue()) < 40


def test_the_border_and_the_sides_of_the_picture_are_green(qapp) -> None:
    pres = load(PICTURE)
    image, shape = _image(pres), _picture(pres)
    k = 1319 / pres.w
    turned = scene3d_transform(shape.w, shape.h, shape.scene3d)

    def greenest(at: QPointF, reach: int) -> tuple[int, ...]:
        x, y = round((shape.x + at.x()) * k), round((shape.y + at.y()) * k)
        near = [image.pixelColor(x + i, y) for i in range(-reach, reach + 1)]
        return max(near, key=lambda c: c.green() - c.red()).getRgb()[:3]

    # Turned, its lower edge is at the left and its upper one at the right, with the side.
    red, green, blue = greenest(turned.map(QPointF(shape.w / 2, shape.h)), 3)
    assert green > red + 40 and green > blue
    side = turned.map(QPointF(shape.w / 2, 0.0))
    red, green, blue = greenest(side + QPointF(3.0, -1.0), 3)
    assert (red, green, blue) == pytest.approx((0, 131, 59), abs=16)


def test_a_picture_without_a_border_has_grey_sides(qapp) -> None:
    pres = load(PICTURE)
    shape = _picture(pres)
    shape.line = None
    image, k = _image(pres), 1319 / pres.w
    at = scene3d_transform(shape.w, shape.h, shape.scene3d).map(QPointF(shape.w / 2, 0.0))
    color = image.pixelColor(round((shape.x + at.x() + 3) * k), round((shape.y + at.y() - 1) * k))
    assert color.saturation() < 20
