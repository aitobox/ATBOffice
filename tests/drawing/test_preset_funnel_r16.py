# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1216: the ``funnel`` preset is a cup with a hollow rim, as in ECMA-376."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF

from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.modules.presentation.views.geometry_helper import create_shape_path
from tests.presentation.pptx_r9_helpers import edited, load


@pytest.mark.parametrize(("w", "h"), [(200.0, 200.0), (400.0, 100.0), (60.0, 300.0)])
def test_the_cup_fills_its_box_and_is_open(w: float, h: float) -> None:
    path = create_preset_path("funnel", w, h, {})
    box = path.boundingRect()
    assert box.getRect() == pytest.approx((0.0, 0.0, w, h), abs=0.5)
    assert not path.contains(QPointF(w / 2, h / 4))  # the opening
    assert path.contains(QPointF(w / 2, h * 0.75))  # the wall
    assert path.contains(QPointF(w / 2, min(w, h) / 40))  # the rim
    assert path.contains(QPointF(w / 2, h - 1))
    assert not path.contains(QPointF(w * 0.1, h * 0.9))
    assert not path.contains(QPointF(w * 0.9, h * 0.9))


def test_it_matches_the_same_shape_drawn_by_its_formulas() -> None:
    """The deck has the preset beside a custom geometry with the formulas of the standard."""
    preset, custom = load("tdf144742_funnel").slides[0].shapes[:2]
    assert preset.geom == "funnel" and custom.custom_path
    w, h = custom.w, custom.h
    ours = create_shape_path("funnel", w, h, {}, None)
    theirs = create_shape_path(custom.geom, w, h, {}, custom.custom_path)
    steps = 40
    differ = [
        (x, y)
        for x in range(steps)
        for y in range(steps)
        if ours.contains(p := QPointF((x + 0.5) * w / steps, (y + 0.5) * h / steps))
        != theirs.contains(p)
    ]
    assert len(differ) <= steps * steps * 0.03, differ


def test_the_preset_survives_a_save() -> None:
    _before, after, _data = edited("tdf144742_funnel")
    assert [g.get("prst") for g in after.findall(".//{*}prstGeom")].count("funnel") == 1
