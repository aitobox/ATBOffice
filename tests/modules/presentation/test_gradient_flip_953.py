# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#953: the gradient fill of a flipped shape is mirrored with it."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.views.slide_canvas import SlideScene

STOPS = [{"p": 0.0, "c": "#FF0000", "a": 1.0}, {"p": 1.0, "c": "#0000FF", "a": 1.0}]
#: Corners of the 100 x 100 shape at (100, 100).
CORNERS = {"tl": (105, 105), "tr": (195, 105), "bl": (105, 195), "br": (195, 195)}


def _shape(fill: Fill, **props) -> Shape:
    return Shape(
        id="g", type="shape", x=100, y=100, w=100, h=100, fill=fill, line=Line.none(), **props
    )


def _render(shape: Shape) -> QImage:
    pres = Presentation.create_new()
    pres.slides[0].shapes = [shape]
    scene = SlideScene(pres.slides[0], pres)
    image = QImage(300, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    scene.render(painter, QRectF(0, 0, 300, 300), QRectF(0, 0, 300, 300))
    painter.end()
    return image


def _red_corners(shape: Shape) -> set[str]:
    image = _render(shape)
    colors = {name: image.pixelColor(*at) for name, at in CORNERS.items()}
    return {name for name, c in colors.items() if c.red() > 180 and c.blue() < 80}


def _linear(angle: float, turns: bool = True) -> Fill:
    fill = Fill.gradient(STOPS, angle=angle)
    fill.rot_with_shape = turns
    return fill


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize(
    ("angle", "flips", "red"),
    [
        (0, (), {"tl", "bl"}),
        (0, ("flip_h",), {"tr", "br"}),
        (180, ("flip_h",), {"tl", "bl"}),  # the banner of the issue
        (0, ("flip_v",), {"tl", "bl"}),
        (90, ("flip_v",), {"bl", "br"}),
        (90, ("flip_h",), {"tl", "tr"}),
        (45, ("flip_h",), {"tr"}),
        (45, ("flip_v",), {"bl"}),
        (45, ("flip_h", "flip_v"), {"br"}),
    ],
)
def test_linear_gradient_is_mirrored(qapp, angle, flips, red, grouped: bool) -> None:
    shape = _shape(_linear(angle), **dict.fromkeys(flips, True))
    if grouped:
        shape = Shape(id="grp", type="group", x=100, y=100, w=100, h=100, kids=[shape])
    assert _red_corners(shape) == red


@pytest.mark.parametrize("flips", [("flip_h",), ("flip_v",), ("flip_h", "flip_v")])
def test_gradient_that_does_not_turn_with_the_shape_stays(qapp, flips) -> None:
    shape = _shape(_linear(45, turns=False), **dict.fromkeys(flips, True))
    assert _red_corners(shape) == {"tl"}


@pytest.mark.parametrize("path", ["circle", "rect", "shape"])
def test_path_gradient_centre_is_mirrored(qapp, path: str) -> None:
    def red(turns: bool = True, **flips: bool) -> set[str]:
        fill = Fill.gradient(STOPS, path=path, fill_to_rect=(0.0, 0.0, 1.0, 1.0))
        fill.rot_with_shape = turns
        return _red_corners(_shape(fill, **flips))

    assert red() == {"tl"}
    assert red(flip_h=True) == {"tr"}
    assert red(flip_v=True) == {"bl"}
    assert red(flip_h=True, flip_v=True) == {"br"}
    assert red(turns=False, flip_h=True) == {"tl"}


def test_outline_of_a_flipped_gradient_shape_stays_in_place(qapp) -> None:
    """The mirroring is for the fill alone: the flipped triangle is not flipped back."""
    image = _render(_shape(_linear(0), geom="rtTriangle", flip_h=True))
    white = QColor("white").rgb()
    assert image.pixel(*CORNERS["br"]) != white
    assert image.pixel(*CORNERS["tl"]) == white


@pytest.mark.parametrize("turns", [True, False])
def test_rot_with_shape_survives_a_save(turns: bool) -> None:
    pres = Presentation.create_new()
    pres.slides[0].shapes = [_shape(_linear(30, turns), flip_h=True)]
    data = write_pptx(pres)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("ppt/slides/slide1.xml").decode()
    assert f'<a:gradFill rotWithShape="{int(turns)}">' in xml
    shape = read_pptx(data).slides[0].shapes[0]
    assert (shape.fill.rot_with_shape, shape.flip_h) == (turns, True)
    assert Fill.from_dict(shape.fill.to_dict()).rot_with_shape is turns
