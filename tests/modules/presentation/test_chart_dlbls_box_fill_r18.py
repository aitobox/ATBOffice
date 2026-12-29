# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1272: the filled and shadowed boxes behind data labels."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.point_format import label_for

DARK = (
    '<a:sysClr val="windowText" lastClr="000000"><a:lumMod val="{}"/>'
    '<a:lumOff val="{}"/></a:sysClr>'
)
PATTERN = (
    f'<a:pattFill prst="pct75"><a:fgClr>{DARK.format(75000, 25000)}</a:fgClr>'
    f"<a:bgClr>{DARK.format(65000, 35000)}</a:bgClr></a:pattFill>"
)
NO_LINE = "<a:ln><a:noFill/></a:ln>"
SHADOW = (
    '<a:effectLst><a:outerShdw blurRad="50800" dist="38100" dir="2700000"><a:prstClr val="black">'
    '<a:alpha val="40000"/></a:prstClr></a:outerShdw></a:effectLst>'
)
SOLID = '<a:solidFill><a:srgbClr val="FFFF00"/></a:solidFill>'
LINE = (
    '<a:ln w="25400"><a:solidFill><a:srgbClr val="00FFFF"/></a:solidFill>'
    '<a:prstDash val="dash"/></a:ln>'
)
SHOW = '<c:showVal val="1"/>'


def _chart(props: str | None, point: str = "", kind: str = "pie") -> ChartData:
    chart = ChartData.create_sample(kind)
    chart.title, chart.legend, chart.labels = "", "none", False
    box = "" if props is None else f"<c:spPr>{props}</c:spPr>"
    labels = f"<c:dLbls>{point}{box}{SHOW}</c:dLbls>"
    xml = chart_to_xml(chart)
    values = "<c:cat>" if "<c:cat>" in xml else "<c:val>"
    return parse_chart_xml(xml.replace(values, labels + values))


def _paint(chart: ChartData) -> QImage:
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 400, 300))
    painter.end()
    return image


def _count(image: QImage, color: str) -> int:
    return sum(image.pixelColor(x, y).name() == color for x in range(400) for y in range(300))


def test_the_box_is_read_and_painted(qapp) -> None:
    chart = _chart(PATTERN + NO_LINE + SHADOW)
    box = chart.series[0].lbl["box"]
    assert box["fill"] == {"c": "#404040", "patt": "pct75", "bg": "#595959"}
    assert "border" not in box
    assert box["shadow"]["alpha"] == pytest.approx(0.4)
    points = len(chart.series[0].vals)
    dark = _count(_paint(chart), "#404040")
    # At least a box of 12 x 14 pixels, a good half of it in the first colour, to a label.
    assert dark > points * 12 * 14 / 2
    assert _count(_paint(_chart(None)), "#404040") == 0


@pytest.mark.parametrize("kind", ["pie", "doughnut", "col", "bar", "line"])
def test_every_kind_of_chart_paints_it(qapp, kind: str) -> None:
    image = _paint(_chart(SOLID + LINE, kind=kind))
    assert _count(image, "#ffff00") > 100
    assert _count(image, "#00ffff") > 50


@pytest.mark.parametrize("props", [None, "<a:noFill/>" + NO_LINE])
def test_labels_without_a_box_stay_plain(qapp, props: str | None) -> None:
    chart = _chart(props)
    assert "box" not in chart.series[0].lbl
    image = _paint(chart)
    plain = _paint(_chart(None))
    assert image == plain


def test_a_point_can_have_its_own_or_none(qapp) -> None:
    own = f'<c:dLbl><c:idx val="0"/><c:spPr>{SOLID}</c:spPr>{SHOW}</c:dLbl>'
    none = f'<c:dLbl><c:idx val="1"/><c:spPr><a:noFill/>{NO_LINE}</c:spPr>{SHOW}</c:dLbl>'
    same = f'<c:dLbl><c:idx val="2"/>{SHOW}</c:dLbl>'
    chart = _chart(PATTERN, own + none + same)
    for again in (
        chart,
        parse_chart_xml(chart_to_xml(chart)),
        ChartData.from_dict(chart.to_dict()),
    ):
        series = again.series[0]
        boxes = [(label_for(again, series, i) or {}).get("box") for i in range(3)]
        assert boxes[0] == {"fill": {"c": "#FFFF00"}}
        assert boxes[1] == {}
        assert boxes[2]["fill"]["patt"] == "pct75"


def test_the_box_survives_a_round_trip(qapp) -> None:
    gradient = (
        '<a:gradFill><a:gsLst><a:gs pos="0"><a:srgbClr val="FF0000"/></a:gs><a:gs pos="100000">'
        '<a:srgbClr val="0000FF"><a:alpha val="50000"/></a:srgbClr></a:gs></a:gsLst>'
        '<a:lin ang="2700000" scaled="0"/></a:gradFill>'
    )
    for props in (PATTERN + SHADOW, SOLID + LINE, gradient + LINE):
        chart = _chart(props)
        box = chart.series[0].lbl["box"]
        assert box
        assert parse_chart_xml(chart_to_xml(chart)).series[0].lbl["box"] == box
