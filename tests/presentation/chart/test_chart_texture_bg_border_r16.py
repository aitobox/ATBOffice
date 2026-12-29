# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1214: the texture behind a chart and the outline around it."""

from __future__ import annotations

import io
import re

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import (
    add_textbox,
    fixture,
    load,
    names,
    part,
    save,
    with_parts,
)

DECK = "chart-texture-bg"
CHART = "ppt/charts/chart1.xml"
BORDER = "#2f5597"


def _read(data: bytes) -> Presentation:
    return read_pptx(io.BytesIO(data))


def _chart(pres: Presentation) -> ChartData:
    shape = next(s for s in pres.slides[0].shapes if s.is_chart)
    return ChartData.from_dict(shape.chart)


def _painted(chart: ChartData, width: int = 600, height: int = 400) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(5, 5, width - 10, height - 10))
    painter.end()
    return image


def _near(color: QColor, name: str) -> bool:
    other = QColor(name)
    return all(
        abs(a - b) <= 12
        for a, b in zip(color.getRgb()[:3], other.getRgb()[:3], strict=True)  # type: ignore[index]
    )


def test_texture_and_border_are_read_and_painted(qapp) -> None:
    chart = _chart(load(DECK))
    assert chart.bg is not None and chart.bg["t"] == "img"
    assert chart.bg["tile"]["algn"] == "tl"
    assert chart.border is not None and chart.border["w"] == pytest.approx(2.25)
    assert _near(QColor(chart.border["c"]), BORDER)

    image = _painted(chart)
    assert _near(image.pixelColor(5, 200), BORDER)
    inside = {image.pixelColor(x, y).name() for x in range(10, 40) for y in range(10, 40)}
    assert len(inside) > 20  # a woven texture, not one colour
    middle = image.pixelColor(25, 25)
    assert middle.red() > middle.blue() + 30  # yellowish


def test_an_edited_chart_keeps_its_texture_and_border(qapp) -> None:
    pres = load(DECK)
    shape = next(s for s in pres.slides[0].shapes if s.is_chart)
    chart = _chart(pres)
    chart.title = "Edited"
    shape.chart = chart.to_dict()
    again = _chart(_read(save(pres)))
    assert again.title == "Edited"
    assert again.bg == chart.bg
    assert again.border is not None and again.border["w"] == pytest.approx(2.25)


def test_an_untouched_chart_is_saved_as_it_was() -> None:
    pres = load(DECK)
    add_textbox(pres)
    data = save(pres)
    assert names(fixture(DECK)) <= names(data)
    assert ET.tostring(part(data, CHART)) == ET.tostring(part(fixture(DECK), CHART))


def test_a_stretched_picture_fills_the_chart(qapp) -> None:
    def stretched(xml: bytes) -> bytes:
        return re.sub(rb"<a:tile [^>]*/>", b"<a:stretch><a:fillRect/></a:stretch>", xml)

    chart = _chart(_read(with_parts(fixture(DECK), {CHART: stretched})))
    assert chart.bg is not None and "tile" not in chart.bg
    image = _painted(chart)
    for x, y in ((12, 12), (587, 12), (12, 387), (587, 387)):
        assert image.pixelColor(x, y).name() != "#ffffff"


def test_a_missing_picture_leaves_the_chart_plain(qapp) -> None:
    rels = "ppt/charts/_rels/chart1.xml.rels"
    broken = with_parts(fixture(DECK), {rels: lambda x: x.replace(b"image1.jpeg", b"gone.jpeg")})
    chart = _chart(_read(broken))
    assert chart.bg is None and chart.series
    assert chart.border is not None


def test_a_chart_without_an_outline_has_no_border() -> None:
    plain = chart_to_xml(ChartData.create_sample())
    assert parse_chart_xml(plain).border is None
    no_line = plain.replace("</c:chart>", "</c:chart><c:spPr><a:ln><a:noFill/></a:ln></c:spPr>")
    assert parse_chart_xml(no_line).border is None
    thin = plain.replace(
        "</c:chart>",
        '</c:chart><c:spPr><a:ln><a:solidFill><a:srgbClr val="FF0000"/></a:solidFill></a:ln>'
        "</c:spPr>",
    )
    assert parse_chart_xml(thin).border == {"c": "#FF0000", "w": 0.75}
    assert parse_chart_xml(thin, worksheet_defaults=True).border == {"c": "#FF0000"}
