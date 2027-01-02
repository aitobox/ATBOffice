# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1392: the front of a solid that a ``legacyObliqueFront`` camera turns lies in the shade."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

from atboffice.drawing.scene3d import lit_front_color, lit_outline_color
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

PEACH = QColor(251, 229, 214)
SCENE = {
    "camera": "legacyObliqueFront",
    "lon": 300.0,
    "rig": "twoPt",
    "light_dir": "t",
    "extrusion_h": 36.0,
}


def test_the_arrow_is_dark_as_in_powerpoint(qapp) -> None:
    pres = load("lightRig_legacyCamera")
    (shape,) = pres.slides[0].shapes
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, 640)
    scale = 960 / pres.w
    middle = (round((shape.x + shape.w / 2) * scale), round((shape.y + shape.h / 2) * scale))
    assert image.pixelColor(*middle).getRgb()[:3] == pytest.approx((94, 86, 80), abs=3)


def test_the_front_gets_darker_the_further_it_turns() -> None:
    green = [lit_front_color(PEACH, {**SCENE, "lon": lon}).green() for lon in (0, 330, 300, 270)]
    assert green[0] == PEACH.green()
    assert green == sorted(green, reverse=True) and len(set(green)) == 4
    assert lit_front_color(PEACH, {**SCENE, "lon": 60.0}) == lit_front_color(PEACH, SCENE)


def test_the_outline_is_lit_like_the_front() -> None:
    line = QColor(0, 176, 80)
    assert lit_outline_color(line, SCENE) == lit_front_color(line, SCENE) != line


@pytest.mark.parametrize(
    "other",
    [
        {"lon": 0.0},
        {"extrusion_h": 0.0},
        {"rig": "harsh"},
        {"light_dir": "b"},
        {"light_rot": (0.0, 0.0, 90.0)},
        {"camera": "orthographicFront"},
        {"camera": "legacyObliqueTopRight"},
    ],
)
def test_other_cameras_and_lights_leave_the_front_alone(other) -> None:
    assert lit_front_color(PEACH, {**SCENE, **other}) == PEACH
    assert lit_outline_color(PEACH, {**SCENE, **other}) == PEACH
