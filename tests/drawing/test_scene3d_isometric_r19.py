# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1305: an ``isometric...`` camera tilts a solid as PowerPoint 2010 does."""

from __future__ import annotations

import math

import pytest

from atboffice.drawing.scene3d import (
    depth_direction,
    extrusion_vector,
    has_isometric_light,
    lit_front_color,
    scene3d_transform,
)
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

DECK = "Scene3d_isometricRightUp"


def test_the_deck_looks_as_in_powerpoint(qapp) -> None:
    pres = load(DECK)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1280, 853)
    faces = {
        (426, 400): (191, 233, 163),  # front
        (377, 303): (125, 153, 104),  # top
        (227, 477): (143, 166, 127),  # left
        (620, 215): (76, 94, 62),  # the slope of the point
    }
    for place, color in faces.items():
        assert image.pixelColor(*place).getRgb()[:3] == pytest.approx(color, abs=16), place
    # Just outside the corners PowerPoint has at (253, 592), (707, 244) and (206, 390).
    for place in ((245, 598), (716, 250), (200, 384), (700, 420)):
        assert image.pixelColor(*place).lightness() > 250, place


def test_front_and_depth_follow_the_turn_of_the_preset() -> None:
    scene = {"camera": "isometricRightUp", "extrusion_h": 36.0}
    front = scene3d_transform(640.0, 213.0, scene)
    left, right = front.map(0.0, 106.5), front.map(640.0, 106.5)
    assert right[0] - left[0] == pytest.approx(640 * math.cos(math.radians(45)), abs=0.1)
    assert left[1] - right[1] == pytest.approx(259.6, abs=0.5)
    assert (left[0] + right[0]) / 2 == pytest.approx(320) and front.map(320.0, 106.5)[1] == 106.5
    assert extrusion_vector(scene) == pytest.approx((-25.46, -14.6), abs=0.05)


@pytest.mark.parametrize(
    "camera", ["isometricLeftDown", "isometricRightUp", "isometricTopUp", "isometricBottomDown"]
)
def test_the_named_camera_is_the_one_with_its_angles(camera) -> None:
    from atboffice.drawing.scene3d import with_isometric_turn

    named = {"camera": camera, "extrusion_h": 20.0}
    stated = with_isometric_turn(named)
    assert stated["lat"]
    assert scene3d_transform(80.0, 40.0, named) == scene3d_transform(80.0, 40.0, stated)
    assert depth_direction(named) == pytest.approx(depth_direction(stated))
    x, y = depth_direction(named)
    assert extrusion_vector(named) == pytest.approx((20 * x, 20 * y))


def test_an_isometric_camera_without_known_angles_stays_as_it_was() -> None:
    scene = {"camera": "isometricOffAxis1Right", "extrusion_h": 10.0}
    assert scene3d_transform(80.0, 40.0, scene).isIdentity()
    assert extrusion_vector(scene) == pytest.approx((6.0, 4.5))


def test_other_cameras_are_not_slanted() -> None:
    for camera in ("obliqueTopRight", "legacyObliqueTopRight", "orthographicFront"):
        xf = scene3d_transform(80.0, 40.0, {"camera": camera, "lat": 35.0, "lon": 315.0})
        assert xf.m12() == xf.m21() == 0.0


def test_the_light_is_for_the_measured_camera_and_rig_only() -> None:
    from PySide6.QtGui import QColor

    scene = {"camera": "isometricRightUp", "rig": "threePt", "extrusion_h": 36.0}
    assert has_isometric_light(scene) and not has_isometric_light({**scene, "rig": "flat"})
    assert not has_isometric_light(None)
    for camera in ("isometricTopUp", "isometricLeftDown", "isometricOffAxis1Right"):
        assert not has_isometric_light({**scene, "camera": camera})
    base = QColor(169, 209, 142)
    assert lit_front_color(base, scene).getRgb()[:3] == pytest.approx((191, 233, 163), abs=3)
    assert lit_front_color(base, {**scene, "extrusion_h": 0.0}) == base


def test_the_item_reaches_as_far_as_the_solid(qapp) -> None:
    pres = load(DECK)
    scene = SlideScene(slide=pres.slides[0], presentation=pres)
    (item,) = [i for i in scene._items_by_id.values() if getattr(i.model, "scene3d", None)]
    front = scene3d_transform(item.model.w, item.model.h, item.model.scene3d)
    ex, ey = extrusion_vector(item.model.scene3d)
    for corner in ((0.0, 0.0), (item.model.w, item.model.h)):
        x, y = front.map(*corner)
        assert item.boundingRect().contains(x, y) and item.boundingRect().contains(x + ex, y + ey)
