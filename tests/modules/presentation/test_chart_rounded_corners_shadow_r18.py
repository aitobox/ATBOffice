# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1262: round corners of a chart, and the shadows of its title and legend."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart import painter as painter_module
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter

DONUT = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__c8a4a8300efd__DonutChart_TP10214150.xltx"
)
SHADOW = {"blur": 12.0, "dist": 8.0, "angle": 45.0, "color": "#000000", "alpha": 0.5}
FILL = {"c": "#4F81BD"}
BORDER = 10  # pixels of white round the chart


def _donut() -> ChartData:
    with zipfile.ZipFile(DONUT) as z:
        return parse_chart_xml(z.read("xl/charts/chart1.xml"), worksheet_defaults=True)


def _chart(**fields) -> ChartData:
    chart = ChartData.create_sample("pie")
    chart.title, chart.bg = "Hours", {"c": "#DDDDDD"}
    for name, value in fields.items():
        setattr(chart, name, value)
    return chart


def _paint(chart: ChartData, size: tuple[int, int] = (500, 320)) -> QImage:
    w, h = size
    image = QImage(w + 2 * BORDER, h + 2 * BORDER, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(BORDER, BORDER, w, h))
    painter.end()
    return image


def _corners(image: QImage) -> set[str]:
    left, top = BORDER + 1, BORDER + 1
    right, bottom = image.width() - BORDER - 2, image.height() - BORDER - 2
    return {image.pixelColor(x, y).name() for x in (left, right) for y in (top, bottom)}


def test_the_template_states_all_of_them() -> None:
    chart = _donut()
    assert chart.rounded_corners is True
    assert chart.title_shadow == chart.legend_shadow
    assert chart.title_shadow == {
        "blur": 42.0,
        "dist": 21.0,
        "angle": 43.0,
        "color": "#000000",
        "alpha": 0.5,
    }
    assert chart.shadow is not None and chart.shadow["alpha"] == pytest.approx(0.27)


def test_they_survive_a_round_trip() -> None:
    chart = _donut()
    for again in (parse_chart_xml(chart_to_xml(chart)), ChartData.from_dict(chart.to_dict())):
        assert again.rounded_corners is True
        for name in ("title_shadow", "legend_shadow", "shadow"):
            assert getattr(again, name) == pytest.approx(getattr(chart, name))


def test_a_plain_chart_is_written_as_before() -> None:
    xml = chart_to_xml(ChartData.create_sample())
    assert '<c:roundedCorners val="0"/>' in xml and "effectLst" not in xml
    keys = {"titleShadow", "legendShadow", "shadow", "roundedCorners"}
    assert not keys & set(ChartData.create_sample().to_dict())


@pytest.mark.parametrize(
    ("element", "rounded"),
    [
        ("", False),
        ('<c:roundedCorners val="0"/>', False),
        ("<c:roundedCorners/>", True),
        ('<c:roundedCorners val="true"/>', True),
    ],
)
def test_the_element_is_read_as_the_schema_says(element, rounded) -> None:
    xml = chart_to_xml(_chart()).replace('<c:roundedCorners val="0"/>', element)
    assert parse_chart_xml(xml).rounded_corners is rounded


@pytest.mark.parametrize("size", [(500, 320), (40, 30)])
def test_round_corners_leave_the_page_free(size) -> None:
    assert _corners(_paint(_chart(), size)) == {"#dddddd"}
    assert _corners(_paint(_chart(rounded_corners=True), size)) == {"#ffffff"}


def test_the_middle_of_an_edge_stays() -> None:
    image = _paint(_chart(rounded_corners=True))
    assert image.pixelColor(image.width() // 2, BORDER + 1).name() == "#dddddd"


def _changed(one: QImage, other: QImage) -> list[tuple[int, int]]:
    return [
        (x, y)
        for y in range(one.height())
        for x in range(one.width())
        if one.pixel(x, y) != other.pixel(x, y)
    ]


@pytest.mark.parametrize("part", ["title", "legend"])
def test_a_filled_box_has_its_shadow_below_it(part, monkeypatch) -> None:
    fields = {f"{part}_bg": FILL}
    plain = _paint(_chart(**fields))
    shaded = _paint(_chart(**fields, **{f"{part}_shadow": SHADOW}))
    changed = _changed(plain, shaded)
    assert changed
    assert all(shaded.pixelColor(*p).value() <= plain.pixelColor(*p).value() for p in changed)
    # The shadow reaches further down than the box.
    xs, ys = [p[0] for p in changed], [p[1] for p in changed]
    boxes: list[QRectF] = []
    with monkeypatch.context() as patch:
        patch.setattr(painter_module, "_paint_box", lambda *args: boxes.append(args[-1]))
        _paint(_chart(**fields))
    (box,) = boxes
    assert max(ys) > box.bottom() + 6
    if part == "title":  # the legend is at the edge of the chart
        assert max(xs) - box.right() > box.left() - min(xs)
    # Nothing outside the chart
    inside = QRectF(BORDER, BORDER, 500, 320)
    assert all(inside.contains(x, y) for x, y in changed)


def test_a_box_without_a_fill_paints_no_shadow() -> None:
    line = {"c": "#000000", "w": 1.0}
    plain, shaded = _chart(title_border=line), _chart(title_border=line, title_shadow=SHADOW)
    assert _paint(plain) == _paint(shaded)


def test_a_shadow_at_the_edge_ends_with_the_chart() -> None:
    place = {"xMode": "edge", "yMode": "edge", "x": 0.7, "y": 0.8, "w": 0.3, "h": 0.2}
    fields = {"legend_bg": FILL, "legend_layout": place}
    changed = _changed(
        _paint(_chart(**fields)), _paint(_chart(**fields, legend_shadow={**SHADOW, "angle": 225.0}))
    )
    assert changed
    spilled = _changed(
        _paint(_chart(**fields)), _paint(_chart(**fields, legend_shadow={**SHADOW, "dist": 30.0}))
    )
    assert all(x < BORDER + 500 and y < BORDER + 320 for x, y in spilled)
