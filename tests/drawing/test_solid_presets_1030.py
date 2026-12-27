# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Presets made of overlapping parts fill solid; those with an opening keep it (#1030)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.modules.presentation.views.geometry_helper import create_shape_path, flip_transform

W, H = 200.0, 150.0


def _holes(path) -> int:
    """White pixels that the outside of the shape does not reach."""
    image = QImage(int(W) + 40, int(H) + 80, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.translate(20, 20)
    painter.fillPath(path, QColor("black"))
    painter.end()
    blank = {
        (x, y)
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).lightness() > 128
    }
    todo = [(0, 0)]
    while todo:
        x, y = todo.pop()
        if (x, y) in blank:
            blank.remove((x, y))
            todo += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return len(blank)


@pytest.mark.parametrize(
    "geom",
    [
        "cloud",
        "cloudCallout",
        "bevel",
        "flowChartMultidocument",
        "leftRightArrowCallout",
        "quadArrowCallout",
        "sun",
        "upDownArrowCallout",
    ],
)
def test_overlapping_parts_leave_no_holes(qtbot, geom: str) -> None:
    path = create_preset_path(geom, W, H)
    assert path.fillRule() == Qt.FillRule.WindingFill
    assert _holes(path) == 0
    # A flipped shape is mapped through a transform, which must not bring them back.
    assert _holes(flip_transform(W, H, True, False).map(path)) == 0


@pytest.mark.parametrize("geom", ["donut", "frame", "noSmoking", "gear6", "gear9"])
def test_real_openings_stay_open(qtbot, geom: str) -> None:
    assert _holes(create_preset_path(geom, W, H)) > 50


def test_cloud_callout_has_one_outline_and_three_bubbles(qtbot) -> None:
    """The puffs' own edges are not stroked across the text."""
    path = create_shape_path("cloudCallout", W, H, {"adj1": -20833, "adj2": 90000})
    assert len(path.toSubpathPolygons()) == 4
    assert path.contains(QPointF(W * 0.45, H * 0.4))
