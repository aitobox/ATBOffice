# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1123: the glow of a shape is a ring of its radius, not a fog three times as wide."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from atboffice.drawing.effect_painter import paint_glow
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, edited, load


def _beside(deck: str, *distances: float) -> list[QColor]:
    """The colours at ``distances`` points to the left of the deck's shape."""
    pres = load(deck)
    shape = pres.slides[0].shapes[0]
    image = render_slide_high_fidelity(pres.slides[0], pres, 1920, round(1920 * pres.h / pres.w))
    k = 1920 / pres.w
    y = round((shape.y + shape.h / 2) * k)
    return [image.pixelColor(round((shape.x - d) * k), y) for d in distances]


def test_the_ring_falls_off_as_in_powerpoint(qapp) -> None:
    seen = _beside("shape-text-glow-effect", 2.0, 5.1, 10.2, 14.3, 19.4, 24.6, 30.7, 45.0)
    # The blue of PowerPoint's window at these distances, read off the picture in #1123.
    assert [c.blue() for c in seen] == pytest.approx([61, 66, 99, 154, 223, 251, 255, 255], abs=14)


def test_a_small_glow_is_still_bright(qapp) -> None:
    near, away = _beside("shape-glow-effect", 2.0, 12.0)
    assert near.red() > 250 and near.blue() < 225
    assert away == QColor("white")


def test_the_glow_is_saved_as_it_was() -> None:
    before, after, _data = edited("shape-text-glow-effect")
    for xml in (before, after):
        rads = [e.get("rad") for e in xml.iterfind(".//a:glow", NS)]
        assert set(rads) == {"254000", "381000"} and rads.count("381000") == 1


def test_the_glow_of_a_line_has_no_inside(qapp) -> None:
    image = QImage(120, 120, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)
    path = QPainterPath()
    path.moveTo(20, 100)
    path.lineTo(20, 20)
    path.lineTo(100, 20)
    painter = QPainter(image)
    paint_glow(painter, path, QColor("red"), 12.0, is_open=True, line_width=4.0)
    painter.end()
    assert image.pixelColor(23, 60).green() < 40
    assert image.pixelColor(55, 65) == QColor("white")
