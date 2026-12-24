# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The three-point light on an extruded shape seen obliquely (#890)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.drawing.scene3d import lit_front_color, paint_extrusion_walls
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

DOCS = Path(__file__).parents[2] / "docs/powerpoint"
OBLIQUE = DOCS / "craft/libreoffice__f56ab5384ade__Scene3d_legacyObliqueBottomRight.pptx"


def test_scene3d_three_point_light_matches_powerpoint(qapp) -> None:
    pres = read_pptx(OBLIQUE)
    star = next(s for s in pres.slides[0].shapes if s.geom == "plaque")
    img = render_slide_high_fidelity(pres.slides[0], pres, 960, int(960 * pres.h / pres.w))
    scale = 960 / pres.w
    front = img.pixelColor(int((star.x + star.w / 2) * scale), int((star.y + star.h / 2) * scale))
    want = QColor(255, 242, 192)  # PowerPoint 2010
    assert max(abs(a - b) for a, b in zip(front.getRgb(), want.getRgb())) <= 4


def test_scene3d_other_cameras_keep_their_front_colour() -> None:
    base = QColor("#4472C4")
    lit = {"camera": "legacyObliqueTop", "rig": "threePt", "extrusion_h": 36.0}
    assert lit_front_color(base, lit) != base
    for change in ({"camera": "legacyPerspectiveTopRight"}, {"rig": "flat"}, {"extrusion_h": 0}):
        assert lit_front_color(base, {**lit, **change}) == base
    assert lit_front_color(base, None) == base


def test_scene3d_walls_facing_down_are_the_lit_ones(qapp) -> None:
    from PySide6.QtGui import QPainterPath

    path = QPainterPath()
    path.addRect(QRectF(20, 20, 100, 100))
    scene = {
        "camera": "legacyObliqueBottomRight",
        "rig": "threePt",
        "light_dir": "t",
        "extrusion_h": 60.0,
    }
    img = QImage(200, 200, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    assert paint_extrusion_walls(painter, path, scene, QColor("#89C064"))
    painter.end()
    bottom, right = img.pixelColor(80, 130), img.pixelColor(130, 80)
    assert bottom.green() > 210 and right.green() < 90
