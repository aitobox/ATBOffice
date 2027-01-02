# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1390: SmartArt text on its side that stands away from the middle of its shape."""

from __future__ import annotations

import pytest

from atboffice.drawing.diagram_text import diagram_text_frame
from atboffice.modules.presentation.models.shape import iter_shapes
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

SHAPE = (100.0, 50.0, 300.0, 200.0)


@pytest.mark.parametrize(
    ("angle", "direction", "sides"),
    [
        # Read upwards, the text begins at the bottom of the shape and its top is on the left.
        (270.0, "vert270", ("bottom", "left", "top", "right")),
        (90.0, "vert", ("top", "right", "bottom", "left")),
    ],
)
def test_the_insets_are_those_of_the_turned_text(angle, direction, sides) -> None:
    # Seen on the page the text takes up (110, 70, 40, 150); its own box lies level.
    seen = {"left": 10.0, "top": 20.0, "right": 250.0, "bottom": 30.0}
    level = (110.0 + 20.0 - 75.0, 70.0 + 75.0 - 20.0, 150.0, 40.0)
    got, insets = diagram_text_frame(SHAPE, level, angle)
    assert got == direction
    assert insets == pytest.approx(tuple(seen[side] for side in sides))


def test_text_turned_back_in_a_turned_shape_is_measured_on_the_page() -> None:
    # A shape on its side covers (150, 0, 200, 300); level text fills its upper part.
    got = diagram_text_frame(SHAPE, (150.0, 0.0, 200.0, 120.0), 90.0, 270.0)
    assert got == ("vert", pytest.approx((0.0, 0.0, 0.0, 180.0)))


def _ink(image, left: float, top: float, right: float, bottom: float) -> int:
    """Dark pixels in a part of the slide, given in shares of its size."""
    w, h = image.width(), image.height()
    return sum(
        image.pixelColor(x, y).lightness() < 90
        for x in range(round(left * w), round(right * w))
        for y in range(round(top * h), round(bottom * h))
    )


def test_the_labels_stand_at_the_left_edge_of_the_cards(qapp) -> None:
    pres = load("SmartArt_textposition")
    labels = [
        s
        for s in iter_shapes(pres.slides[0].shapes)
        if s.text is not None and s.text.vert == "vert270"
    ]
    assert len(labels) == 2
    image = render_slide_high_fidelity(pres.slides[0], pres, 480, 320)
    for left in (0.0, 0.51):
        assert _ink(image, left + 0.02, 0.02, left + 0.07, 0.4) > 100
        assert _ink(image, left + 0.1, 0.25, left + 0.4, 0.38) == 0  # where they used to be
