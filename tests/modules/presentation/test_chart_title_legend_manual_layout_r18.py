# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1260: the title and the legend of a chart stand where the file places them by hand."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart import painter as painter_module
from atboffice.modules.presentation.chart.box_layout import layout_xml, place_box
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, clean_layout
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.commands.charts import _apply

DONUT = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__c8a4a8300efd__DonutChart_TP10214150.xltx"
)
SIZE = (760, 480)
EDGE = {"xMode": "edge", "yMode": "edge"}


def _donut() -> ChartData:
    with zipfile.ZipFile(DONUT) as z:
        return parse_chart_xml(z.read("xl/charts/chart1.xml"), worksheet_defaults=True)


def _paint(chart: ChartData) -> QImage:
    image = QImage(*SIZE, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, *SIZE))
    painter.end()
    return image


def _boxes(chart: ChartData, monkeypatch: pytest.MonkeyPatch) -> list[QRectF]:
    """The boxes painted: the title's, then the legend's."""
    seen: list[QRectF] = []
    with monkeypatch.context() as patch:
        patch.setattr(painter_module, "_paint_box", lambda *args: seen.append(args[-1]))
        _paint(chart)
    return seen


def _plot(chart: ChartData, monkeypatch: pytest.MonkeyPatch) -> QRectF:
    seen: list[QRectF] = []
    with monkeypatch.context() as patch:
        patch.setattr(
            painter_module, "draw_pie_doughnut", lambda _p, _c, rect, _b: seen.append(rect)
        )
        _paint(chart)
    return seen[0]


def _pie(**fields) -> ChartData:
    chart = ChartData.create_sample("pie")
    chart.title = "Hours"
    for name, value in fields.items():
        setattr(chart, name, value)
    return chart


def test_the_template_has_both_places(monkeypatch) -> None:
    chart = _donut()
    assert chart.title_layout == {**EDGE, "x": pytest.approx(0.0453, abs=1e-4)} | {
        "y": pytest.approx(0.0789, abs=1e-4)
    }
    assert chart.legend_layout is not None and chart.legend_layout["overlay"] is True
    title, legend = _boxes(chart, monkeypatch)
    assert (title.left(), title.top()) == pytest.approx((34.4, 37.9), abs=0.2)
    assert legend.getRect() == pytest.approx((33.3, 143.4, 82.4, 280.7), abs=0.2)


def test_places_survive_a_round_trip() -> None:
    chart = _donut()
    for again in (parse_chart_xml(chart_to_xml(chart)), ChartData.from_dict(chart.to_dict())):
        assert again.title_layout == chart.title_layout
        assert again.legend_layout == chart.legend_layout


def test_a_chart_without_places_is_written_as_before() -> None:
    chart = _pie()
    xml = chart_to_xml(chart)
    head, _, tail = xml.partition("<c:plotArea>")
    assert "c:layout" not in head and "c:layout" not in tail.partition("<c:legend>")[2]
    assert '</c:tx><c:overlay val="0"/></c:title>' in head
    assert '<c:legendPos val="r"/><c:overlay val="0"/>' in tail
    assert not {"titleLayout", "legendLayout"} & set(chart.to_dict())


def test_the_elements_are_in_the_order_of_the_schema() -> None:
    xml = layout_xml({"h": 0.4, "w": 0.3, "y": 0.2, "x": 0.1, "wMode": "edge", "xMode": "edge"})
    names = [part.split(" ")[0] for part in xml.split("<c:")[3:]]
    assert names == ["xMode", "wMode", "x", "y", "w", "h"]


@pytest.mark.parametrize(
    "value",
    [None, [], "x", {}, {"xMode": "edge"}, {"x": "a"}, {"x": float("nan")}, {"overlay": True}],
)
def test_unusable_places_are_none(value) -> None:
    assert clean_layout(value) is None


def test_numbers_are_measured_as_their_mode_says() -> None:
    bounds, box = QRectF(10, 20, 200, 100), QRectF(100, 60, 40, 20)
    assert place_box({"x": 0.1, "xMode": "edge"}, box, bounds) == QRectF(30, 60, 40, 20)
    assert place_box({"x": 0.1, "y": -0.1}, box, bounds) == QRectF(120, 50, 40, 20)
    sized = {"x": 0.1, "xMode": "edge", "w": 0.5, "h": 0.5}
    assert place_box(sized, box, bounds) == QRectF(30, 60, 100, 50)
    assert place_box({**sized, "wMode": "edge"}, box, bounds) == QRectF(30, 60, 80, 50)
    assert place_box(sized, box, bounds, sized=False) == QRectF(30, 60, 40, 20)
    # Never outside the chart
    assert place_box({"x": 5.0, "y": -5.0, "w": 9.0}, box, bounds) == QRectF(10, 20, 200, 20)


@pytest.mark.parametrize("field", ["title_layout", "legend_layout"])
def test_only_an_overlay_gives_its_room_to_the_plot(field, monkeypatch) -> None:
    place = {**EDGE, "x": 0.02, "y": 0.02}
    plain = _plot(_pie(), monkeypatch)
    assert _plot(_pie(**{field: place}), monkeypatch) == plain
    larger = _plot(_pie(**{field: {**place, "overlay": True}}), monkeypatch)
    assert larger.contains(plain) and larger != plain


@pytest.mark.parametrize(
    ("legend", "place"),
    [
        ("r", {"x": 0.58, "y": 0.39, "w": 0.35, "h": 0.21}),
        ("l", {"x": 0.02, "y": 0.39, "w": 0.35, "h": 0.21}),
        ("t", {"x": 0.3, "y": 0.15, "w": 0.4, "h": 0.25}),
        ("b", {"x": 0.3, "y": 0.6, "w": 0.4, "h": 0.3}),
    ],
)
def test_the_plot_keeps_clear_of_a_large_legend(legend, place, monkeypatch) -> None:
    chart = _pie(legend=legend, legend_bg={"c": "#EEEEEE"}, legend_layout={**EDGE, **place})
    (box,) = _boxes(chart, monkeypatch)
    assert not _plot(chart, monkeypatch).intersects(box)


def _dark_columns(image: QImage, rows: range) -> list[int]:
    return [
        x for x in range(image.width()) if any(image.pixelColor(x, y).value() < 90 for y in rows)
    ]


def test_a_title_without_a_box_moves_too() -> None:
    kept = _dark_columns(_paint(_pie(legend="none")), range(8, 40))
    moved = _pie(legend="none", title_layout={**EDGE, "x": 0.0, "y": 0.02})
    assert min(kept) > 300
    assert max(_dark_columns(_paint(moved), range(8, 40))) < 100


@pytest.mark.parametrize("legend", ["r", "l", "t", "b", "tr"])
def test_every_legend_keeps_its_items_in_its_box(legend) -> None:
    place = {**EDGE, "x": 0.02, "y": 0.6, "w": 0.2, "h": 0.35}
    chart = _pie(title="", legend=legend, legend_layout=place)
    chart.series = chart.series[:1]
    image = _paint(chart)
    colors = {QColor(c).name() for c in ("#4F81BD", "#C0504D", "#9BBB59", "#8064A2")}
    found = {
        image.pixelColor(x, y).name()
        for x in range(15, 167)
        for y in range(288, 456)
        if image.pixelColor(x, y).name() in colors
    }
    assert found == colors


def test_a_low_legend_uses_more_columns_and_a_tiny_one_does_not_fail() -> None:
    low = {**EDGE, "x": 0.02, "y": 0.8, "w": 0.4, "h": 0.05}
    chart = _pie(title="", legend="r", legend_layout=low)
    image = _paint(chart)
    row = round(480 * 0.825)
    keys = {image.pixelColor(x, row).name() for x in range(15, 320)}
    assert {"#4f81bd", "#c0504d", "#9bbb59", "#8064a2"} <= keys
    _paint(_pie(legend_layout={**EDGE, "x": 0.5, "y": 0.5, "w": 0.001, "h": 0.001}))


def test_moving_the_legend_elsewhere_drops_its_place() -> None:
    data = _donut().to_dict()
    _apply(data, {"legend": "l"})
    assert "legendLayout" in data  # it already is at the left
    _apply(data, {"legend": "b"})
    assert "legendLayout" not in data and "titleLayout" in data
