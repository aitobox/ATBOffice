# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1331: a solid that a perspective camera shows facing left has a dark right side."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

from atboffice.drawing.scene3d import (
    has_left_facing_light,
    is_lit_as_measured,
    lit_front_color,
)
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

DECK = "Scene3d_perspectiveContrastingLeft"
#: Places on the slide, 1319 x 879 pixels large, and their colours in PowerPoint 2010.
FACES = {
    "front": ((350, 400), (0xFF, 0xE2, 0x6B)),
    "right": ((570, 500), (0x1E, 0x1A, 0x0C)),
    "slope": ((530, 300), (0x4E, 0x42, 0x1E)),
    "top": ((450, 215), (0xC2, 0xA4, 0x51)),
}


def _seen(pres) -> dict[str, tuple[int, ...]]:
    image = render_slide_high_fidelity(pres.slides[0], pres, 1319, 879)
    return {name: image.pixelColor(*at).getRgb()[:3] for name, (at, _color) in FACES.items()}


def test_the_faces_are_as_dark_as_in_powerpoint(qapp) -> None:
    for name, color in _seen(load(DECK)).items():
        assert color == pytest.approx(FACES[name][1], abs=8), name


def test_a_member_of_a_group_is_painted_alike(qapp) -> None:
    pres = load(DECK)
    alone = _seen(pres)
    (kid,) = [s for s in pres.slides[0].shapes if s.scene3d]
    group = Shape(id="g", type="group", x=kid.x, y=kid.y, w=kid.w, h=kid.h, kids=[kid])
    pres.slides[0].shapes = [group]
    assert _seen(pres) == alone


def test_the_light_stays_in_place_when_the_shape_is_turned(qapp) -> None:
    pres = load(DECK)
    (shape,) = [s for s in pres.slides[0].shapes if s.scene3d]
    shape.geom, shape.rot = "rect", 180.0
    image = render_slide_high_fidelity(pres.slides[0], pres, 1319, 879)
    # What was the right side is at the left now, where more of the light falls on it.
    dark = QColor(*FACES["right"][1]).lightness()
    side = [image.pixelColor(x, 440).lightness() for x in range(100, 700)]
    assert min(side) > dark


def test_other_cameras_and_rigs_keep_their_light() -> None:
    scene = {"camera": "perspectiveContrastingLeftFacing", "rig": "threePt", "extrusion_h": 144.0}
    assert has_left_facing_light(scene) and is_lit_as_measured(scene)
    fill = QColor(0xFF, 0xD9, 0x66)
    assert lit_front_color(fill, scene).getRgb()[:3] == (255, 226, 106)
    for other in (
        {"camera": "perspectiveLeft"},
        {"camera": "orthographicFront"},
        {"rig": "twoPt"},
    ):
        assert not has_left_facing_light({**scene, **other})
        assert lit_front_color(fill, {**scene, **other}) == fill
    assert not has_left_facing_light(None)
    # Facing right, it has a light of its own (#1365).
    assert not has_left_facing_light({**scene, "camera": "perspectiveContrastingRightFacing"})
