# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shapes with ``a:scene3d`` and ``a:sp3d`` look like solids in Quire too (#1269).

The places and colours are those of Word 2010's picture of four ovals of 113 x 111 points.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.drawing.scene3d import depth_direction, with_isometric_turn
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.shape_painter import paint_shape
from tests.modules.writer._word_r18 import docx, saved_part, shape_xml, shapes

W, H = 113.0, 111.4
FILL = "4F81BD"
SHADOW = (
    '<a:effectLst><a:outerShdw blurRad="50800" dist="38100" dir="2700000"><a:srgbClr val="000000">'
    '<a:alpha val="40000"/></a:srgbClr></a:outerShdw></a:effectLst>'
)
RIG = '<a:lightRig rig="threePt" dir="t"/>'
PERSPECTIVE = (
    '<a:scene3d><a:camera prst="perspectiveRelaxedModerately" zoom="150000">'
    f'<a:rot lat="19490639" lon="0" rev="12900001"/></a:camera>{RIG}</a:scene3d>'
    '<a:sp3d z="488950" extrusionH="63500"/>'
)
ISOMETRIC = (
    f'<a:scene3d><a:camera prst="isometricLeftDown"/>{RIG}</a:scene3d>'
    '<a:sp3d extrusionH="25400" prstMaterial="metal"/>'
)
FRONT = f'<a:scene3d><a:camera prst="orthographicFront"/>{RIG}</a:scene3d>'
CONTOUR = (
    f'{FRONT}<a:sp3d contourW="50800" prstMaterial="plastic"><a:contourClr>'
    '<a:srgbClr val="3333FF"/></a:contourClr></a:sp3d>'
)
WIREFRAME = f'{FRONT}<a:sp3d prstMaterial="legacyWireframe"/>'


def _doc(tmp_path: Path, solid: str, effects: str = "") -> Any:
    props = (
        f'<a:solidFill><a:srgbClr val="{FILL}"/></a:solidFill><a:ln w="25400"><a:solidFill>'
        f'<a:srgbClr val="385D8A"/></a:solidFill></a:ln>{effects}{solid}'
    )
    body = shape_xml(geometry="ellipse", size=(W, H), props=props)
    return read_docx(docx(tmp_path / "solid.docx", body))


def _paint(shape: ShapeItem) -> QImage:
    """The shape with its box in the middle of a 300 x 300 picture, a pixel to a point."""
    image = QImage(300, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(150 - W / 2, 150 - H / 2, W, H), 1.0)
    painter.end()
    return image


def _box(image: QImage, wanted: Any) -> QRectF:
    """The box round the pixels whose colour is ``wanted``."""
    found = [(x, y) for x in range(300) for y in range(300) if wanted(image.pixelColor(x, y))]
    assert found
    xs, ys = [x for x, _y in found], [y for _x, y in found]
    return QRectF(QPointF(min(xs), min(ys)), QPointF(max(xs) + 1, max(ys) + 1))


def _is_front(color: QColor) -> bool:
    return color.name().upper() == f"#{FILL}"


def test_a_perspective_solid_is_turned_enlarged_and_above_its_shadow(
    qapp: Any, tmp_path: Path
) -> None:
    (shape,) = shapes(_doc(tmp_path, PERSPECTIVE, SHADOW))
    image = _paint(shape)
    front = _box(image, _is_front)
    # In Word's picture it is 1.48 times as wide as the box and 1.4 times as high.
    assert front.width() / W == pytest.approx(1.42, abs=0.1)
    assert front.height() / H == pytest.approx(1.35, abs=0.1)
    assert front.center().x() > 160.0 and front.center().y() > 165.0
    grey = _box(image, lambda c: c.red() == c.green() == c.blue() and 140 < c.red() < 170)
    assert grey.left() < front.left() - 8.0 and grey.top() < front.top() - 15.0
    # Its side shows at the top left, dark; it rises from the lower left to the upper right.
    assert _box(image, lambda c: c.lightness() < 45).center().x() < front.center().x()
    lower_left = image.pixelColor(int(front.left()) + 15, int(front.bottom()) - 45)
    upper_left = image.pixelColor(int(front.left()) + 15, int(front.top()) + 15)
    assert _is_front(lower_left) and not _is_front(upper_left)


def test_an_isometric_camera_slants_the_shape(qapp: Any, tmp_path: Path) -> None:
    (shape,) = shapes(_doc(tmp_path, ISOMETRIC))
    image = _paint(shape)
    front = _box(image, _is_front)
    assert (front.width() + 2.0) / W == pytest.approx(0.70, abs=0.03)  # with half the outline
    assert front.height() / H == pytest.approx(0.91, abs=0.04)
    assert _is_front(image.pixelColor(int(front.left()) + 8, int(front.top()) + 25))
    assert not _is_front(image.pixelColor(int(front.right()) - 8, int(front.top()) + 10))


def test_the_contour_is_a_ring_round_the_outline(qapp: Any, tmp_path: Path) -> None:
    (shape,) = shapes(_doc(tmp_path, CONTOUR))
    image = _paint(shape)
    ring = _box(image, lambda c: c.name() == "#3333ff")
    # Four points on each side of an outline that is two wide.
    assert ring.width() == pytest.approx(W + 2.0 + 8.0, abs=2.5)
    assert _is_front(image.pixelColor(150, 150))


def test_a_wireframe_shows_its_shadow_through(qapp: Any, tmp_path: Path) -> None:
    (shape,) = shapes(_doc(tmp_path, WIREFRAME, SHADOW))
    image = _paint(shape)
    middle = image.pixelColor(150, 150)
    assert middle.red() == middle.green() == middle.blue() == pytest.approx(153, abs=3)
    assert _box(image, lambda c: c.lightness() < 90).width() == pytest.approx(W, abs=2.0)


@pytest.mark.parametrize("solid", ["", FRONT])
def test_flat_shapes_are_painted_as_before(qapp: Any, tmp_path: Path, solid: str) -> None:
    (shape,) = shapes(_doc(tmp_path, solid))
    assert "scene3d" not in shape.raw_data
    assert _box(_paint(shape), _is_front).width() == pytest.approx(W - 2.0, abs=1.5)


def test_angles_of_an_isometric_camera() -> None:
    named = with_isometric_turn({"camera": "isometricLeftDown"})
    assert (named["lat"], named["lon"]) == (35.0, 45.0)
    own = {"camera": "isometricLeftDown", "lat": 10.0}
    assert with_isometric_turn(own) is own
    x, y = depth_direction(named)
    assert x > 0.5 and y < -0.3  # the back is at the upper right


def test_the_solid_survives_saving(qapp: Any, tmp_path: Path) -> None:
    saved = saved_part(_doc(tmp_path, PERSPECTIVE, SHADOW), "word/document.xml")
    for piece in (b'prst="perspectiveRelaxedModerately"', b'zoom="150000"', b'extrusionH="63500"'):
        assert piece in saved
