# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Bars in the colours of the document's theme, with the outline their series states (#1241)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.writer.io.docx_graphics import read_chart

THEME = {
    "accent1": "#4472C4",
    "accent2": "#ED7D31",
    "accent3": "#A5A5A5",
    "accent4": "#FFC000",
    "accent5": "#5B9BD5",
    "accent6": "#70AD47",
}
LINES = [
    '<a:ln w="76200"><a:solidFill><a:schemeClr val="accent6"/></a:solidFill>'
    '<a:prstDash val="sysDot"/></a:ln>',
    '<a:ln w="76200"><a:solidFill><a:srgbClr val="FFFF00"/></a:solidFill>'
    '<a:prstDash val="sysDash"/></a:ln>',
    '<a:ln w="76200"><a:solidFill><a:srgbClr val="C00000"/></a:solidFill>'
    '<a:prstDash val="dash"/></a:ln>',
]


def _chart_xml(lines: list[str], tag: str = "barChart", extra: str = "") -> str:
    series = "".join(
        f'<c:ser><c:idx val="{i}"/><c:order val="{i}"/><c:spPr><a:solidFill>'
        f'<a:schemeClr val="accent{i + 1}"/></a:solidFill>{line}</c:spPr><c:cat><c:strLit>'
        '<c:ptCount val="1"/><c:pt idx="0"><c:v>A</c:v></c:pt></c:strLit></c:cat><c:val>'
        '<c:numLit><c:ptCount val="1"/><c:pt idx="0"><c:v>4</c:v></c:pt></c:numLit></c:val>'
        "</c:ser>"
        for i, line in enumerate(lines)
    )
    return (
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><c:chart>'
        '<c:autoTitleDeleted val="1"/><c:plotArea>'
        f'<c:{tag}>{extra}{series}<c:axId val="1"/><c:axId val="2"/></c:{tag}>'
        '<c:catAx><c:axId val="1"/><c:crossAx val="2"/></c:catAx>'
        '<c:valAx><c:axId val="2"/><c:crossAx val="1"/></c:valAx></c:plotArea>'
        '<c:legend><c:legendPos val="b"/></c:legend></c:chart></c:chartSpace>'
    )


def _paint(chart: ChartData) -> QImage:
    image = QImage(600, 360, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 600, 360))
    painter.end()
    return image


def _count(image: QImage, color: str, top: int = 0, bottom: int = 360) -> int:
    want = QColor(color).rgb()
    return sum(image.pixel(x, y) == want for y in range(top, bottom) for x in range(image.width()))


def test_word_chart_takes_fills_from_the_theme_and_borders_from_the_line(qapp: Any) -> None:
    chart = read_chart(_chart_xml(LINES), None, THEME)
    assert [s.color for s in chart.series] == ["#4472C4", "#ED7D31", "#A5A5A5"]
    assert [s.border for s in chart.series] == [
        {"c": "#70AD47", "w": 6.0, "dash": "sysDot"},
        {"c": "#FFFF00", "w": 6.0, "dash": "sysDash"},
        {"c": "#C00000", "w": 6.0, "dash": "dash"},
    ]
    assert all(s.line is None for s in chart.series)


def test_borders_are_painted_on_bars_and_legend_keys(qapp: Any) -> None:
    image = _paint(read_chart(_chart_xml(LINES), None, THEME))
    for color in ("#4472C4", "#ED7D31", "#A5A5A5", "#70AD47", "#FFFF00", "#C00000"):
        assert _count(image, color, 0, 310) > 100, color
    for color in ("#70AD47", "#FFFF00", "#C00000"):
        assert _count(image, color, 320) > 10, color


@pytest.mark.parametrize("bar_dir", ["col", "bar"])
def test_a_line_without_fill_leaves_the_bar_without_an_outline(qapp: Any, bar_dir: str) -> None:
    extra = f'<c:barDir val="{bar_dir}"/>'
    bare = "<a:ln><a:noFill/></a:ln>"
    chart = read_chart(_chart_xml([bare], extra=extra), None, THEME)
    assert chart.series[0].border == {"t": "none"}
    edge = QColor("#4472C4").darker(110).name()
    plain = read_chart(_chart_xml([""], extra=extra), None, THEME)
    assert plain.series[0].border is None
    assert _count(_paint(chart), "#4472C4") > 1000
    assert _count(_paint(chart), edge) == 0


def test_the_outline_survives_saving_and_the_dictionary(qapp: Any) -> None:
    chart = parse_chart_xml(_chart_xml(LINES), theme_accents=list(THEME.values()))
    again = parse_chart_xml(chart_to_xml(ChartData.from_dict(chart.to_dict())))
    assert [s.border for s in again.series] == [s.border for s in chart.series]
    assert [s.color for s in again.series] == [s.color for s in chart.series]


def test_only_bars_have_the_outline(qapp: Any) -> None:
    line = parse_chart_xml(_chart_xml(LINES, tag="lineChart"))
    assert all(s.border is None for s in line.series)
    # Made a line chart, it keeps its line although the bars had no outline.
    made = ChartData(kind="line", cats=["A", "B"], series=[SeriesData("S", [1, 2], "#4472C4")])
    made.series[0].border = {"t": "none"}
    assert "<a:ln" not in chart_to_xml(made)
    assert _count(_paint(made), "#4472C4") > 20


def test_a_chart_without_a_document_theme_keeps_the_built_in_colours(qapp: Any) -> None:
    assert read_chart(_chart_xml([""])).series[0].color == ""


@pytest.mark.parametrize(
    ("color", "want"),
    [
        ('<a:prstClr val="black"/>', {"c": "#000000", "w": 1.0}),
        ('<a:srgbClr val="FF0000"><a:alpha val="50000"/></a:srgbClr>',
         {"c": "#FF0000", "a": 0.5, "w": 1.0}),
        ('<a:schemeClr val="phClr"/>', None),
    ],
)  # fmt: skip
def test_any_kind_of_colour(qapp: Any, color: str, want: dict[str, Any] | None) -> None:
    line = f'<a:ln w="12700"><a:solidFill>{color}</a:solidFill></a:ln>'
    chart = parse_chart_xml(_chart_xml([line]))
    assert chart.series[0].border == want
    assert parse_chart_xml(chart_to_xml(chart)).series[0].border == want
