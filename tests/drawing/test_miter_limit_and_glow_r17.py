# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Corners of thick outlines and the glow round shapes in Quire (#1243)."""

from __future__ import annotations

import math
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPainterPathStroker, QPen

from atboffice.drawing.dml import DmlFill
from atboffice.drawing.dml_painter import build_dml_pen
from atboffice.drawing.shape_style import DmlLine, resolve_shape_line
from atboffice.modules.presentation.views.geometry_helper import create_shape_path
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.shape_painter import outline_pen, paint_shape
from atboffice.vfs import etree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
ARC = {"adj1": 2556587.0, "adj2": 8365415.0, "adj3": 32599.0}


def _line(inner: str) -> DmlLine:
    sp_pr = f'<a:spPr xmlns:a="{A}"><a:ln w="152400">{inner}</a:ln></a:spPr>'
    return resolve_shape_line(ET.fromstring(sp_pr), None, {})


@pytest.mark.parametrize(
    ("inner", "limit"),
    [
        ('<a:miter lim="800000"/>', 8.0),
        ('<a:miter lim="400%"/>', 4.0),
        ("<a:miter/>", 8.0),
        ('<a:miter lim="x"/>', 8.0),
        ("<a:round/>", None),
        ("", None),
    ],
)
def test_the_miter_limit_is_read(inner: str, limit: float | None) -> None:
    assert _line(inner).miter_limit == limit


def test_the_pen_takes_the_limit(qapp: Any) -> None:
    red = '<a:solidFill><a:srgbClr val="FF0000"/></a:solidFill>'
    assert outline_pen(_line(f'{red}<a:miter lim="800000"/>'), 1.0).miterLimit() == 4.0
    assert build_dml_pen(QColor("red"), 3.0).miterLimit() == QPen().miterLimit()


def test_a_block_arc_has_no_stray_segments_and_no_spike(qapp: Any) -> None:
    path = create_shape_path("blockArc", 67.5, 87.0, ARC, None)
    points = [path.elementAt(i) for i in range(path.elementCount())]
    for a, b in zip(points, points[1:], strict=False):
        assert math.hypot(a.x - b.x, a.y - b.y) > 0.01
    stroker = QPainterPathStroker(build_dml_pen(QColor("black"), 12.0, miter_limit=8.0))
    outline = stroker.createStroke(path)
    left = outline.intersected(_box(0, 33.75)).boundingRect().top()
    right = outline.intersected(_box(33.75, 67.5)).boundingRect().top()
    # The tips on both sides are about as high; there was a spike 10 points higher on the left.
    assert abs(left - right) < 2.0


def _box(left: float, right: float) -> QPainterPath:
    box = QPainterPath()
    box.addRect(QRectF(left, -50, right - left, 200))
    return box


@pytest.mark.parametrize("width", [0.0, 12.0])
def test_the_glow_is_strong_at_the_outline_and_gone_at_its_radius(qapp: Any, width: float) -> None:
    line = DmlLine(visible=width > 0, width=width)
    shape = ShapeItem(geometry="rect", width=80, height=80, fill=DmlFill(), line=line)
    shape.raw_data = {"glow": {"rad": 18.0, "color": "#7E4DB9", "alpha": 1.0}}
    image = QImage(200, 200, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(60, 60, 80, 80), 1.0)
    painter.end()

    def strength(distance: int) -> float:
        green = image.pixelColor(59 - int(width / 2) - distance, 100).green()
        return (255 - green) / (255 - 0x4D)

    assert strength(1) > 0.85
    assert 0.3 < strength(9) < 0.7
    assert strength(20) < 0.05


def test_a_see_through_glow_is_even_under_the_shape(qapp: Any) -> None:
    shape = ShapeItem(geometry="rect", width=80, height=80, fill=DmlFill(alpha=0.0), line=DmlLine())
    shape.raw_data = {"glow": {"rad": 18.0, "color": "#000000", "alpha": 0.4}}
    image = QImage(200, 200, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(60, 60, 80, 80), 1.0)
    painter.end()
    for x in (62, 66, 100):
        assert abs(image.pixelColor(x, 100).red() - 153) <= 2
