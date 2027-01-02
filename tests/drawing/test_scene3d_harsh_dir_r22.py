# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1391: a ``harsh`` light from the right on an off-axis frame, as in PowerPoint 2010."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

from atboffice.drawing.scene3d import has_isometric_light, lit_front_color, lit_outline_color
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

ORANGE, AMBER, GREEN = (205, 108, 42), (255, 189, 74), (165, 187, 150)
SCENE = {
    "camera": "isometricOffAxis1Right",
    "rig": "harsh",
    "light_dir": "r",
    "extrusion_h": 72.0,
}


def test_the_walls_and_the_front_have_the_colours_of_powerpoint(qapp) -> None:
    pres = load("lightRig_dir_rotation")
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, 640)
    colors: dict[tuple[int, ...], int] = {}
    for x in range(0, image.width(), 2):
        for y in range(0, image.height(), 2):
            rgb = image.pixelColor(x, y).getRgb()[:3]
            colors[rgb] = colors.get(rgb, 0) + 1
    common = sorted(colors, key=colors.__getitem__, reverse=True)[:4]
    assert common[0] == (255, 255, 255)
    for wanted in (ORANGE, AMBER, GREEN):
        assert any(got == pytest.approx(wanted, abs=3) for got in common[1:]), (wanted, common)


def test_only_the_measured_direction_is_lit_like_this() -> None:
    assert has_isometric_light(SCENE)
    assert has_isometric_light({**SCENE, "light_rot": (0.0, 0.0, 0.0)})
    for other in (
        {"light_dir": "t"},
        {"light_rot": (0.0, 0.0, 90.0)},
        {"rig": "threePt"},
        {"camera": "isometricOffAxis1Left"},
    ):
        assert not has_isometric_light({**SCENE, **other})


def test_the_outline_is_lit_like_the_front() -> None:
    line = QColor(237, 125, 49)
    assert lit_outline_color(line, SCENE) == lit_front_color(line, SCENE) != line
