# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""3-D bubbles look like balls, and the axes leave room for them (#1386)."""

from __future__ import annotations

import math
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.renderers.scatter_bubble import (
    draw_scatter_bubble,
    xy_scales,
)

#: The plot of ``chart-Bubble.docx`` in Quire, in points.
PLOT = QRectF(0.0, 0.0, 145.0, 96.0)
XS, YS, SIZES = [0.7, 1.8, 2.6], [2.7, 3.2, 0.8], [10.0, 4.0, 8.0]


def _chart(kind: str = "bubble", ball: bool = True, **axes: Any) -> ChartData:
    series = SeriesData(
        name="Y", vals=list(YS), xs=list(XS), sizes=list(SIZES), color="#9BBB59", bubble3d=ball
    )
    return ChartData(kind=kind, series=[series], ax=axes, fsz=10.0)


def _axes(chart: ChartData, plot: QRectF = PLOT) -> tuple[dict[str, Any], dict[str, Any]]:
    scales = xy_scales(chart, plot)
    assert scales is not None
    return scales


def _painted(chart: ChartData) -> QImage:
    image = QImage(290, 192, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    draw_scatter_bubble(painter, chart, QRectF(0.0, 0.0, 290.0, 192.0))
    painter.end()
    return image


def test_the_axes_are_those_of_word(qapp: Any) -> None:
    for axis in _axes(_chart(), QRectF(0.0, 0.0, 182.0, 120.0)):
        assert (axis["min"], axis["max"], axis["step"]) == (0.0, 4.0, 1.0)


@pytest.mark.parametrize("plot", [PLOT, QRectF(0, 0, 400, 300), QRectF(0, 0, 90, 300)])
def test_the_largest_bubble_fits_at_every_point(qapp: Any, plot: QRectF) -> None:
    radius = 0.15 * min(plot.width(), plot.height())
    for axis, values, length in zip(
        _axes(_chart(), plot), (XS, YS), (plot.width(), plot.height()), strict=True
    ):
        reach = radius / length * (axis["max"] - axis["min"])
        assert axis["min"] <= min(values) - reach
        assert axis["max"] >= max(values) + reach


def test_axes_set_by_hand_stay(qapp: Any) -> None:
    x, y = _axes(_chart(c={"min": 0.5, "max": 2.7}, v={"min": 0.0, "max": 3.3}))
    assert (x["min"], x["max"], y["min"], y["max"]) == (0.5, 2.7, 0.0, 3.3)
    x, y = _axes(_chart(c={"log": 10.0}, v={"log": 10.0}))
    assert x["min"] > 0.0
    assert y["min"] > 0.0


@pytest.mark.parametrize("kind", ["scatter", "bubble"])
def test_flat_charts_keep_their_axes(qapp: Any, kind: str) -> None:
    x, y = _axes(_chart(kind, ball=kind == "scatter"), QRectF(0.0, 0.0, 182.0, 120.0))
    assert (x["max"], y["max"], y["step"]) == (3.0, 3.5, 0.5)


@pytest.mark.parametrize(
    ("ys", "sizes"), [([math.nan, 1.0, 2.0], SIZES), (YS, []), (YS, [0.0, -1.0, 0.0]), ([5.0], [1])]
)
def test_odd_data_is_painted(qapp: Any, ys: list[float], sizes: list[float]) -> None:
    chart = _chart()
    chart.series[0].vals, chart.series[0].sizes = ys, sizes
    _painted(chart)


def _spot(chart: ChartData, index: int, dx: float = 0.0, dy: float = 0.0) -> QColor:
    """The colour in the bubble ``index``, off its middle by parts of the largest radius."""
    x, y = _axes(chart, QRectF(0.0, 0.0, 290.0, 192.0))
    radius = 0.15 * 192.0
    left = (XS[index] - x["min"]) / (x["max"] - x["min"]) * 290.0 + dx * radius
    top = 192.0 - (YS[index] - y["min"]) / (y["max"] - y["min"]) * 192.0 + dy * radius
    return _painted(chart).pixelColor(round(left), round(top))


def test_a_3d_bubble_is_lit_from_above(qapp: Any) -> None:
    light, edge = _spot(_chart(), 0, -0.1, -0.35), _spot(_chart(), 0, 0.0, 0.9)
    assert light.lightness() > QColor("#9BBB59").lightness() > edge.lightness()
    flat = _chart(ball=False)
    assert _spot(flat, 0, 0.0, -0.3) == _spot(flat, 0, 0.0, 0.3)


def test_the_areas_of_3d_bubbles_go_by_their_sizes(qapp: Any) -> None:
    white = QColor("white")
    # 4 of 10: 0.63 of the radius.
    assert _spot(_chart(), 1, 0.55) != white
    assert _spot(_chart(), 1, 0.72) == white


@pytest.mark.parametrize("ball", [True, False])
def test_the_3d_look_survives_a_round_trip(qapp: Any, ball: bool) -> None:
    chart = _chart(ball=ball)
    xml = chart_to_xml(chart)
    assert ("<c:bubble3D" in xml) is ball
    if ball:  # its place in the schema
        assert xml.index("</c:bubbleSize>") < xml.index("<c:bubble3D") < xml.index("</c:ser>")
    assert parse_chart_xml(xml).series[0].bubble3d is ball
    assert ChartData.from_dict(chart.to_dict()).series[0].bubble3d is ball


@pytest.mark.parametrize(
    ("tag", "ball"), [("<c:bubble3D/>", True), ('<c:bubble3D val="0"/>', False), ("", False)]
)
def test_what_the_file_says(qapp: Any, tag: str, ball: bool) -> None:
    xml = chart_to_xml(_chart()).replace('<c:bubble3D val="1"/>', tag)
    assert parse_chart_xml(xml).series[0].bubble3d is ball
