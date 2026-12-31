# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1330: ``isometricOffAxis...`` cameras and a turned ``harsh`` light, as in PowerPoint 2010."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

from atboffice.drawing.scene3d import (
    _ISOMETRIC_TURNS,
    extrusion_vector,
    has_isometric_light,
    lit_front_color,
    lit_outline_color,
    scene3d_transform,
    with_isometric_turn,
)
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import add_textbox, load, part, save

DECK = "Scene3d_lightRig_rot_rotation"
#: Places on the slide, 1319 x 879 pixels large, and their colours in PowerPoint 2010.
FACES = {
    "front, left bar": ((1005, 362), (0x58, 0x64, 0x50)),
    "front, right bar": ((1268, 362), (0x58, 0x64, 0x50)),
    "left side": ((949, 362), (0xFF, 0xD6, 0x63)),
    "top side": ((1100, 166), (0x6A, 0x38, 0x16)),
    "right side of the opening": ((1220, 362), (0xFF, 0xD6, 0x63)),
    "floor of the opening": ((1140, 652), (0x6A, 0x38, 0x16)),
    "through the opening": ((1100, 400), (0xFF, 0xFF, 0xFF)),
    "beside it": ((900, 362), (0xFF, 0xFF, 0xFF)),
}


def _solid(pres) -> Shape:
    (shape,) = [s for s in pres.slides[0].shapes if s.scene3d]
    return shape


def _seen(pres) -> dict[str, tuple[int, ...]]:
    image = render_slide_high_fidelity(pres.slides[0], pres, 1319, 879)
    return {name: image.pixelColor(*at).getRgb()[:3] for name, (at, _color) in FACES.items()}


def test_the_frame_looks_as_in_powerpoint(qapp) -> None:
    for name, color in _seen(load(DECK)).items():
        assert color == pytest.approx(FACES[name][1], abs=4), name


def test_a_member_of_a_group_is_painted_alike(qapp) -> None:
    pres = load(DECK)
    alone, kid = _seen(pres), _solid(pres)
    group = Shape(id="g", type="group", x=kid.x, y=kid.y, w=kid.w, h=kid.h, kids=[kid])
    pres.slides[0].shapes = [group]
    assert _seen(pres) == alone


def test_the_turn_of_the_light_is_read_and_saved() -> None:
    pres = load(DECK)
    assert _solid(pres).scene3d["light_rot"] == (315.0, 330.0, 0.0)
    add_textbox(pres)
    rig = part(save(pres)).find(".//{*}lightRig")
    assert dict(rig[0].attrib) == {"lat": "18900000", "lon": "19800000", "rev": "0"}
    assert "light_rot" not in _solid(load("Scene3d_lightRig_modernCamera")).scene3d


def test_front_and_depth_follow_the_turn_of_the_preset() -> None:
    scene = {"camera": "isometricOffAxis1Right", "extrusion_h": 72.0}
    front = scene3d_transform(170.0, 283.0, scene)
    left, right = front.map(0.0, 0.0), front.map(170.0, 0.0)
    # Measured in the picture: 298 and 45 pixels, at 1.94 pixels to a point.
    assert right[0] - left[0] == pytest.approx(298 / 1.94, abs=1.0)
    assert left[1] - right[1] == pytest.approx(45 / 1.94, abs=1.0)
    assert extrusion_vector(scene) == pytest.approx((-61 / 1.94, -39 / 1.94), abs=0.8)


@pytest.mark.parametrize("camera", [c for c in _ISOMETRIC_TURNS if "OffAxis" in c])
def test_every_off_axis_camera_turns_the_shape(camera) -> None:
    named = {"camera": camera, "extrusion_h": 20.0}
    assert not scene3d_transform(80.0, 40.0, named).isIdentity()
    stated = with_isometric_turn(named)
    assert scene3d_transform(80.0, 40.0, named) == scene3d_transform(80.0, 40.0, stated)
    ex, ey = extrusion_vector(named)
    if camera.endswith(("Right", "Left")):
        assert (ex < 0.0) == camera.endswith("Right")  # the left side shows
        assert (ey < 0.0) == ("Axis1" in camera or "Axis2" in camera)  # and the top one


def test_the_light_is_for_the_measured_camera_and_turn_only() -> None:
    scene = {"camera": "isometricOffAxis1Right", "rig": "harsh", "light_rot": (315.0, 330.0, 0.0)}
    scene["extrusion_h"] = 72.0
    assert has_isometric_light(scene)
    for other in (
        {"rig": "threePt"},
        {"camera": "isometricOffAxis1Left"},
        {"light_rot": (0.0, 0.0, 0.0)},
        {"light_rot": None},
    ):
        assert not has_isometric_light({**scene, **other})
    orange = QColor(237, 125, 49)
    assert lit_outline_color(orange, scene) == lit_front_color(orange, scene) != orange
    assert lit_outline_color(orange, {**scene, "rig": "threePt"}) == orange
    assert lit_outline_color(orange, None) == orange
