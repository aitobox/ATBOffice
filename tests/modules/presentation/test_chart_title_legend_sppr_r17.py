# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1234: the fill and outline a file gives the title and the legend of a chart are painted."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

SAMPLE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__c8a4a8300efd__DonutChart_TP10214150.xltx"
)
FILL = {"c": "#123456"}
BOX = QRectF(0, 0, 600, 400)


def _chart(**more) -> ChartData:
    series = [SeriesData(name=n, vals=[1.0, 2.0], color="#cccccc") for n in ("One", "Two")]
    return ChartData(cats=["a", "b"], series=series, **{"title": "Title", **more})


def _paint(chart: ChartData) -> QImage:
    image = QImage(600, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("#ffffff"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, BOX)
    painter.end()
    return image


def _extent(image: QImage, color: str) -> tuple[int, int, int, int]:
    """Left, top, right and bottom of what has exactly ``color``."""
    rgb = QColor(color).rgb()
    at = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixel(x, y) == rgb
    ]
    assert at, f"nothing is painted in {color}"
    xs, ys = [x for x, _ in at], [y for _, y in at]
    return min(xs), min(ys), max(xs), max(ys)


def test_the_title_box_fits_its_text(qapp) -> None:
    left, top, right, bottom = _extent(_paint(_chart(title_bg=FILL)), "#123456")
    assert abs((left + right) / 2 - 300) <= 2
    assert 40 < right - left < 200
    assert top > 0 and bottom < 80


@pytest.mark.parametrize("side", ["l", "r", "tr", "t", "b"])
def test_the_legend_box_fits_its_entries(qapp, side) -> None:
    image = _paint(_chart(legend=side, legend_bg=FILL, title=""))
    left, top, right, bottom = _extent(image, "#123456")
    assert right - left < 200 and bottom - top < 120
    assert left >= 0 and top >= 0 and right < 600 and bottom < 400
    assert (left < 60) == (side == "l")
    assert (bottom > 330) == (side == "b")


def test_a_box_may_have_an_outline_only(qapp) -> None:
    line = {"c": "#ff00ff", "w": 3.0}
    left, top, right, bottom = _extent(_paint(_chart(title_border=line)), "#ff00ff")
    image = _paint(_chart(title_border=line))
    assert image.pixelColor((left + 6), (top + 6)).name() == "#ffffff"
    assert right - left > 40 and bottom - top > 20


def test_a_long_legend_box_stays_in_the_chart(qapp) -> None:
    series = [SeriesData(name=f"S{i}", vals=[1.0], color="#cccccc") for i in range(80)]
    image = _paint(ChartData(cats=["a"], series=series, legend="r", legend_bg=FILL))
    _left, top, right, bottom = _extent(image, "#123456")
    assert top >= 0 and right < 600 and bottom < 400


SP_PR = (
    '<c:spPr><a:solidFill><a:schemeClr val="accent2"/></a:solidFill>'
    '<a:ln w="25400"><a:solidFill><a:srgbClr val="00FF00"/></a:solidFill></a:ln></c:spPr>'
)


def test_boxes_are_read_and_written() -> None:
    xml = chart_to_xml(_chart())
    xml = xml.replace("</c:title>", f"{SP_PR}</c:title>").replace(
        "</c:legend>", f"{SP_PR}</c:legend>"
    )
    accents = [f"#{i}{i}{i}{i}{i}{i}" for i in range(1, 7)]
    chart = parse_chart_xml(xml, theme_accents=accents)
    assert chart.title_bg == chart.legend_bg == {"c": "#222222"}
    assert chart.title_border == chart.legend_border == {"c": "#00FF00", "w": 2.0}
    chart.ax["legendColor"], chart.ax["legendSize"] = "#FFFFFF", 14.0
    again = parse_chart_xml(chart_to_xml(ChartData.from_dict(chart.to_dict())))
    for name in ("title_bg", "title_border", "legend_bg", "legend_border"):
        assert getattr(again, name) == getattr(chart, name), name
    assert (again.ax["legendColor"], again.ax["legendSize"]) == ("#FFFFFF", 14.0)


def test_legend_text_in_a_theme_colour_keeps_it() -> None:
    chart = parse_chart_xml(chart_to_xml(_chart(ax={"legendColor": "tx1"})))
    assert chart.ax["legendColor"] == "tx1" and "legendSize" not in chart.ax


def test_charts_without_boxes_say_nothing_about_them() -> None:
    chart = parse_chart_xml(chart_to_xml(_chart()))
    assert not {"titleBg", "titleBorder", "legendBg", "legendBorder"} & set(chart.to_dict())
    no_fill = "<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr></c:legend>"
    chart = parse_chart_xml(chart_to_xml(_chart()).replace("</c:legend>", no_fill))
    assert chart.legend_bg is None and chart.legend_border is None


def test_the_white_text_of_the_sample_is_on_dark_boxes(qapp) -> None:
    sheet = read_xlsx(SAMPLE).sheets[0]
    chart = ChartData.from_dict(next(d for d in sheet.drawings if d.kind == "chart").chart_data)
    for box in (chart.title_bg, chart.legend_bg):
        assert box["t"] == "grad"
        assert all(QColor(stop[1]).lightness() < 190 for stop in box["stops"])
    image = _paint(chart)
    # Beside the title's text and the entries of the legend, just inside the places the file
    # gives the two boxes (#1260)
    for layout in (chart.title_layout, chart.legend_layout):
        x, y = layout["x"] * BOX.width() + 3, layout["y"] * BOX.height() + 3
        assert image.pixelColor(int(x), int(y)).lightness() < 190
