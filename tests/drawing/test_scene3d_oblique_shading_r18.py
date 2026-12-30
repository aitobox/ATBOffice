# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1284: a solid under a three-point light and an oblique camera is lit as in PowerPoint."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing.scene3d import has_oblique_light, lit_front_color, paint_extrusion_walls
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

SCENE = {"camera": "obliqueTopRight", "rig": "threePt", "light_dir": "t", "extrusion_h": 60.0}
FILL = QColor(200, 200, 200)


def _walls(turn: float = 0.0) -> tuple[int, int]:
    """How light the upper and the right wall of a square are, on a painter turned by ``turn``."""
    image = QImage(240, 240, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.translate(120, 120)
    painter.rotate(turn)
    path = QPainterPath()
    path.addRect(QRectF(-50, -50, 100, 100))
    # Back and up to the right on the slide, however the shape is turned.
    back = painter.transform().inverted()[0]
    origin, end = back.map(0.0, 0.0), back.map(30.0, -30.0)
    vector = (end[0] - origin[0], end[1] - origin[1])
    assert paint_extrusion_walls(painter, path, SCENE, FILL, vector=vector, rotation=turn)
    painter.end()
    return image.pixelColor(135, 55).red(), image.pixelColor(185, 105).red()


def test_the_wall_turned_to_the_light_is_the_lit_one(qapp) -> None:
    top, right = _walls()
    assert top > 180 and right < 40


@pytest.mark.parametrize("turn", [90.0, 180.0, 270.0])
def test_the_light_stays_when_the_shape_is_turned(qapp, turn) -> None:
    assert _walls(turn) == pytest.approx(_walls(), abs=3)


def test_the_deck_has_a_light_front_a_sage_top_and_a_dark_end(qapp) -> None:
    pres = load("Scene3d_obliqueTopRight")
    image = render_slide_high_fidelity(pres.slides[0], pres, 960, 640)
    # The colours of PowerPoint 2010; its camera shows the solid from a little higher up.
    wanted = {(460, 310): (210, 238, 192), (485, 230): (145, 165, 133), (597, 335): (60, 68, 54)}
    wanted[(618, 418)] = (30, 32, 28)
    for place, color in wanted.items():
        assert image.pixelColor(*place).getRgb()[:3] == pytest.approx(color, abs=16), place


def test_only_modern_oblique_cameras_under_this_light_change() -> None:
    assert has_oblique_light(SCENE)
    for change in ({"camera": "legacyObliqueTopRight"}, {"camera": "isometricTopUp"}, {"rig": "x"}):
        assert not has_oblique_light({**SCENE, **change})
    assert not has_oblique_light(None)
    assert lit_front_color(FILL, SCENE).red() == 213
    assert lit_front_color(FILL, {**SCENE, "extrusion_h": 0.0}) == FILL
    legacy = {**SCENE, "camera": "legacyObliqueTopRight"}
    assert lit_front_color(FILL, legacy).red() == 255
