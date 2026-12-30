# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1306: the sides of a solid without a colour of their own have that of its outline."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import load

DECK = "Scene3d_lightRig_modernCamera"
TAIL, TAB, FRONT = (210, 126), (650, 60), (450, 126)


def _seen(pres, place: tuple[int, int]) -> tuple[int, ...]:
    image = render_slide_high_fidelity(pres.slides[0], pres, 1280, 853)
    return image.pixelColor(*place).getRgb()[:3]


def _arrow(pres) -> Shape:
    (shape,) = [s for s in pres.slides[0].shapes if s.scene3d]
    return shape


def test_the_sides_are_forest_green_and_the_front_is_peach(qapp) -> None:
    pres = load(DECK)
    # PowerPoint 2010 has (0, 103, 47) and (50, 133, 87); the issue names #1D723B.
    assert _seen(pres, TAIL) == pytest.approx((0x1D, 0x72, 0x3B), abs=12)
    assert _seen(pres, TAB) == pytest.approx((0x1D, 0x72, 0x3B), abs=12)
    assert _seen(pres, FRONT) == pytest.approx((247, 225, 211), abs=6)


def _hidden_gradient() -> Line:
    line = Line()
    stops = [{"p": p, "c": "#0000FF", "a": 0.0} for p in (0.0, 1.0)]
    line.set_gradient(Fill.gradient(stops))
    return line


@pytest.mark.parametrize(
    "line", [Line.none(), Line(color="#00B050", alpha=0.0), _hidden_gradient()]
)
def test_without_an_outline_to_see_the_sides_have_the_colour_of_the_fill(qapp, line) -> None:
    pres = load(DECK)
    _arrow(pres).line = line
    red, green, blue = _seen(pres, TAIL)
    assert red > green > blue


def test_a_colour_of_their_own_comes_first(qapp) -> None:
    pres = load(DECK)
    _arrow(pres).scene3d["extrusion_color"] = "#0000FF"
    red, green, blue = _seen(pres, TAIL)
    assert blue > 100 and red < 60 and green < 60


def test_a_member_of_a_group_is_painted_alike(qapp) -> None:
    pres = load(DECK)
    kid = _arrow(pres)
    alone = _seen(pres, TAIL)
    group = Shape(id="g", type="group", x=kid.x, y=kid.y, w=kid.w, h=kid.h, kids=[kid])
    pres.slides[0].shapes = [group]
    assert _seen(pres, TAIL) == alone
