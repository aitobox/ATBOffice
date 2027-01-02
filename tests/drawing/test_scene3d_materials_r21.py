# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1364: under a ``twoPt`` rig each material shines in its own way."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

from atboffice.drawing.scene3d import extrusion_vector, lit_front_color, scene3d_transform
from atboffice.drawing.scene3d_materials import lit_material, shows_its_back
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

DECK = "Scene3d_material_highlight"
#: The middle of each ring's hole, on a slide 1603 pixels wide.
RINGS = {
    "legacyPlastic": 82,
    None: 335,
    "metal": 583,
    "matte": 831,
    "dkEdge": 1080,
    "legacyMetal": 1328,
}
#: Colours in PowerPoint 2010's picture, 100 right of that middle, by the height on the slide.
WALLS = {
    "legacyPlastic": {50: (215, 161, 124), 110: (255, 255, 255), 220: (146, 106, 79)},
    None: {50: (217, 163, 126), 110: (249, 197, 162), 220: (150, 110, 83)},
    "metal": {50: (238, 178, 137), 110: (255, 255, 253), 220: (151, 110, 82)},
    "matte": {50: (196, 142, 105), 110: (187, 136, 101), 220: (145, 105, 78)},
    "dkEdge": {50: (156, 114, 85), 110: (255, 255, 255), 220: (132, 95, 71)},
    "legacyMetal": {50: (150, 111, 85), 110: (255, 255, 219), 220: (98, 71, 52)},
}
FACES = {"dkEdge": (57, 52, 48), "legacyMetal": (41, 38, 35)}
SCENE = {
    "camera": "orthographicFront",
    "lon": 225.0,
    "rig": "twoPt",
    "light_dir": "t",
    "light_rot": (0.0, 0.0, 90.0),
    "extrusion_h": 72.0,
}


def _image(pres):
    return render_slide_high_fidelity(pres.slides[0], pres, 1603, 902)


def test_the_rings_look_as_in_powerpoint(qapp) -> None:
    image = _image(load(DECK))
    for material, middle in RINGS.items():
        face = image.pixelColor(middle - 53, 170).getRgb()[:3]
        assert face == pytest.approx(FACES.get(material, (63, 57, 53)), abs=3), material
        for y, color in WALLS[material].items():
            seen = image.pixelColor(middle + 100, y).getRgb()[:3]
            assert seen == pytest.approx(color, abs=16), (material, y)


def test_the_inside_of_a_ring_shows_through_its_hole(qapp) -> None:
    image = _image(load(DECK))
    # Lit at the foot of the hole, dark at its top; the slide does not show through.
    for middle in RINGS.values():
        assert image.pixelColor(middle, 225).lightness() > image.pixelColor(middle, 80).lightness()
        assert image.pixelColor(middle + 20, 110) != QColor("white")


def test_a_member_of_a_group_is_painted_alike(qapp) -> None:
    pres = load(DECK)
    alone = _image(pres)
    kids = pres.slides[0].shapes
    pres.slides[0].shapes = [
        Shape(id="g", type="group", x=0, y=0, w=pres.w, h=pres.h, kids=kids),
    ]
    grouped = _image(pres)
    kid = kids[0]
    at = (RINGS["legacyPlastic"] - 53, 170), (RINGS["legacyPlastic"] + 100, 220)
    assert kid.scene3d and all(alone.pixelColor(*p) == grouped.pixelColor(*p) for p in at)


def test_a_shape_repaints_all_that_it_shows(qapp) -> None:
    shape = load(DECK).slides[0].shapes[0]
    solid = scene3d_transform(shape.w, shape.h, shape.scene3d).mapRect(
        ShapeGraphicsItem(shape).shape().boundingRect()
    )
    ex, ey = extrusion_vector(shape.scene3d)
    box = ShapeGraphicsItem(shape).boundingRect()
    assert box.contains(solid) and box.contains(solid.translated(ex, ey))


def test_only_the_light_that_was_measured_is_used() -> None:
    fill = QColor(200, 100, 40)
    assert shows_its_back(SCENE)
    assert lit_front_color(fill, SCENE).getRgb()[:3] == (50, 25, 10)
    for other in (
        {"rig": "threePt"},
        {"light_rot": None},
        {"light_rot": (0.0, 0.0, 0.0)},
        {"camera": "perspectiveLeft"},
        {"extrusion_h": 0.0},
    ):
        scene = {**SCENE, **other}
        assert lit_material(scene) is None and not shows_its_back(scene)
        assert lit_front_color(fill, scene) == fill
    assert not shows_its_back(None) and lit_material(None) is None


def test_a_solid_seen_from_the_front_keeps_its_face() -> None:
    fill = QColor(200, 100, 40)
    scene = {**SCENE, "lon": 45.0}
    assert lit_material(scene) is not None and not shows_its_back(scene)
    assert lit_front_color(fill, scene) == fill


def test_materials_without_a_picture_look_like_the_default_one() -> None:
    assert lit_material({**SCENE, "material": "powder"}) is lit_material(SCENE)
