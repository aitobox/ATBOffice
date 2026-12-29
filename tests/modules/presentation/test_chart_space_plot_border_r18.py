# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1271: width, colour and dashes of the outlines of the chart area and the plot area."""

from __future__ import annotations

import re

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter

EDGE = 10  # pixels of white round the chart
SPACE_LINE = (
    '<a:ln w="57150"><a:solidFill><a:schemeClr val="accent5"><a:lumMod val="75000"/></a:schemeClr>'
    '</a:solidFill><a:prstDash val="sysDash"/><a:round/></a:ln>'
)
PLOT_LINE = (
    '<a:ln w="38100"><a:solidFill><a:schemeClr val="accent2"><a:lumMod val="60000"/>'
    '<a:lumOff val="40000"/></a:schemeClr></a:solidFill><a:prstDash val="lgDashDot"/></a:ln>'
)
ACCENTS = ["#4472C4", "#ED7D31", "#A5A5A5", "#FFC000", "#5B9BD5", "#70AD47"]
BLUE, PEACH = "#2e75b6", "#f4b184"


def _xml(space: str = "", plot: str = "", kind: str = "line") -> str:
    chart = ChartData.create_sample(kind)
    chart.title, chart.legend = "", "none"
    xml = re.sub(r"</c:chart><c:spPr>.*?</c:spPr>", "</c:chart>", chart_to_xml(chart))
    if plot:
        props = f"<c:spPr><a:noFill/>{plot}</c:spPr>"
        xml = xml.replace("</c:plotArea>", f"{props}</c:plotArea>")
    if space:
        xml = xml.replace("</c:chart>", f"</c:chart><c:spPr>{space}</c:spPr>")
    return xml


def _parse(xml: str, worksheet: bool = True) -> ChartData:
    return parse_chart_xml(xml, worksheet_defaults=worksheet, theme_accents=ACCENTS)


def _paint(chart: ChartData) -> QImage:
    image = QImage(500 + 2 * EDGE, 300 + 2 * EDGE, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(EDGE, EDGE, 500, 300))
    painter.end()
    return image


def _count(image: QImage, color: str) -> int:
    return sum(
        image.pixelColor(x, y).name() == color
        for x in range(image.width())
        for y in range(image.height())
    )


@pytest.mark.parametrize("worksheet", [True, False])
def test_both_lines_are_read(qapp, worksheet: bool) -> None:
    chart = _parse(_xml(SPACE_LINE, PLOT_LINE), worksheet)
    for border, color, width, dash in (
        (chart.border, BLUE, 4.5, "sysDash"),
        (chart.plot_border, PEACH, 3.0, "lgDashDot"),
    ):
        assert border is not None
        assert (border["c"].lower(), border["w"], border["dash"]) == (color, width, dash)


def test_both_lines_are_painted_with_gaps(qapp) -> None:
    image = _paint(_parse(_xml(SPACE_LINE, PLOT_LINE)))
    top = [image.pixelColor(x, EDGE).name() for x in range(EDGE + 20, EDGE + 480)]
    # Three parts of line to one of gap.
    assert top.count(BLUE) / len(top) == pytest.approx(0.75, abs=0.06)
    left = [image.pixelColor(EDGE + d, 100).name() for d in range(-4, 5)]
    assert left.count(BLUE) in range(4, 7) or BLUE not in left
    assert _count(image, PEACH) > 1000


@pytest.mark.parametrize("kind", ["col", "bar", "area", "scatter"])
def test_the_line_goes_round_the_axes_of_other_charts(qapp, kind: str) -> None:
    chart = _parse(_xml(plot=PLOT_LINE, kind=kind))
    assert _count(_paint(chart), PEACH) > 1000
    chart.plot_border = None
    assert _count(_paint(chart), PEACH) == 0


def test_the_lines_survive_a_round_trip(qapp) -> None:
    chart = _parse(_xml(SPACE_LINE, PLOT_LINE))
    for again in (_parse(chart_to_xml(chart)), ChartData.from_dict(chart.to_dict())):
        assert again.border == chart.border
        assert again.plot_border == chart.plot_border


def test_charts_that_state_no_line_stay_as_they_were(qapp) -> None:
    chart = _parse(_xml())
    assert chart.plot_border is None
    assert chart.border is not None and set(chart.border) == {"c"}
    assert "plotBorder" not in chart.to_dict()
    assert _parse(_xml("<a:ln><a:noFill/></a:ln>")).border == {"t": "none"}
    # Without a width it is the thin line Excel draws by itself.
    thin = _parse(_xml('<a:ln><a:solidFill><a:srgbClr val="FF0000"/></a:solidFill></a:ln>'))
    assert thin.border == {"c": "#FF0000"}


def test_a_hairline_is_as_dark_as_a_line_of_a_pixel(qapp) -> None:
    line = (
        '<a:ln w="3175"><a:solidFill><a:srgbClr val="000000"/></a:solidFill>'
        '<a:prstDash val="solid"/></a:ln>'
    )
    chart = _parse(_xml(line, line))
    assert chart.border is not None and chart.border["w"] == 0.25
    hairline = _paint(chart)
    chart.border = {"c": "#000000"}
    chart.plot_border = {"c": "#000000"}
    assert _paint(chart) == hairline
