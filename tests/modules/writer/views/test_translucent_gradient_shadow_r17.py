# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The shadow under a see-through fill is as weak as the fill, as in Word (#1242)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.drawing.dml import DmlFill
from atboffice.drawing.effect_painter import shadow_brush
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.shape_painter import paint_shape

SHADOW = {"blur": 5.0, "dist": 2.0, "angle": 245.0, "color": "#000000", "alpha": 0.5}


def _paint(fill: DmlFill, shadow: dict[str, Any] | None, scale: float = 1.0) -> QImage:
    shape = ShapeItem(geometry="rect", width=150, height=130, fill=fill, line=DmlLine())
    if shadow:
        shape.raw_data = {"shadow": shadow}
    image = QImage(int(200 * scale), int(200 * scale), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(25 * scale, 35 * scale, 150 * scale, 130 * scale), scale)
    painter.end()
    return image


def _gradient(middle: float) -> DmlFill:
    stops = [(0.0, "#FFFF00", 1.0), (0.5, "#FFFF33", middle), (1.0, "#FF0000", 1.0)]
    return DmlFill(kind="gradient", stops=stops, angle=90.0)


def test_the_middle_of_a_see_through_gradient_stays_pale_yellow(qapp: Any) -> None:
    middle = _paint(_gradient(0.2), SHADOW).pixelColor(100, 100)
    # Word paints #E7E7BE there.
    for got, want in zip(middle.getRgb()[:3], (0xE7, 0xE7, 0xBE), strict=True):
        assert abs(got - want) <= 8, middle.name()


def test_the_shadow_stays_round_the_opaque_ends(qapp: Any) -> None:
    image = _paint(_gradient(0.2), SHADOW)
    assert image.pixelColor(100, 33).red() < 215


@pytest.mark.parametrize("scale", [1.0, 12.0])
def test_a_plain_see_through_fill_weakens_its_shadow(qapp: Any, scale: float) -> None:
    # The larger one is past the size up to which shadows are blurred.
    image = _paint(DmlFill(color="#FFFFFF", alpha=0.2), SHADOW, scale)
    centre = image.pixelColor(int(100 * scale), int(100 * scale))
    assert 230 <= centre.red() <= 240


def test_opaque_fills_keep_their_shadow(qapp: Any) -> None:
    rect = QRectF(0, 0, 10, 10)
    for fill in (_gradient(1.0), DmlFill(color="#FF0000"), DmlFill(kind="none"), None):
        assert shadow_brush(fill, QColor("black"), rect) is None


def test_the_outline_of_a_clear_shape_keeps_its_shadow(qapp: Any) -> None:
    shape = ShapeItem(width=150, height=130, geometry="rect", fill=DmlFill(alpha=0.0))
    shape.line = DmlLine(visible=True, color="#0000FF", width=4.0)
    shape.raw_data = {"shadow": {**SHADOW, "dist": 12.0, "angle": 0.0, "blur": 0.0}}
    image = QImage(220, 200, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(25, 35, 150, 130), 1.0)
    painter.end()
    assert image.pixelColor(187, 100).red() < 140  # of the right edge
    assert image.pixelColor(100, 100).red() > 250  # nothing under the clear fill
