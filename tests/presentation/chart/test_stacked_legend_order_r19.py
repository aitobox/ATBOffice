# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1309: the legend beside stacked columns runs from the top, and titles keep their lines."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart import painter as chart_painter
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from tests.presentation.pptx_r9_helpers import load

DECK = "tdf149985"
TITLE = [
    "Market Opportunity for Software Defined Storage Revenue $M",
    "2016-2019 (with YoY Growth)",
]


def _legend(monkeypatch, chart: ChartData) -> list[str]:
    seen: list[str] = []
    real = chart_painter.draw_legend

    def spy(painter, items, *args, **kwargs):
        seen.extend(item[0] for item in items)
        return real(painter, items, *args, **kwargs)

    monkeypatch.setattr(chart_painter, "draw_legend", spy)
    image = QImage(500, 300, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    chart_painter.ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 500, 300))
    painter.end()
    return seen


def _chart(kind: str, legend: str) -> ChartData:
    series = [SeriesData(name=name, vals=[1.0, 2.0]) for name in ("One", "Two", "Three")]
    return ChartData(kind=kind, legend=legend, cats=["a", "b"], series=series)


def _deck_chart() -> ChartData:
    (shape,) = [s for s in load(DECK).slides[0].shapes if s.is_chart]
    chart = shape.chart
    return chart if isinstance(chart, ChartData) else ChartData.from_dict(chart)


def test_the_deck_has_the_legend_and_title_of_powerpoint(qapp, monkeypatch) -> None:
    chart = _deck_chart()
    assert _legend(monkeypatch, chart) == [
        "Hyperconverged",
        "File Storage",
        "Block Storage",
        "Object Storage",
    ]
    assert [line.strip() for line in chart.title.split("\n")] == TITLE


@pytest.mark.parametrize("kind", ["colStacked", "colPct"])
@pytest.mark.parametrize("place", ["r", "l", "tr"])
def test_beside_stacked_columns_the_last_series_is_on_top(qapp, monkeypatch, kind, place) -> None:
    assert _legend(monkeypatch, _chart(kind, place)) == ["Three", "Two", "One"]


@pytest.mark.parametrize(
    ("kind", "place"),
    [("colStacked", "b"), ("colPct", "t"), ("col", "r"), ("barStacked", "r"), ("barPct", "r")]
    + [("line", "r"), ("areaStacked", "b"), ("area", "r")],  # beside stacked areas: #1323,
)
def test_other_legends_keep_the_order_of_the_series(qapp, monkeypatch, kind, place) -> None:
    assert _legend(monkeypatch, _chart(kind, place)) == ["One", "Two", "Three"]


def test_the_lines_of_a_title_survive_saving() -> None:
    chart = _chart("col", "r")
    chart.title = "First\nSecond & third"
    assert parse_chart_xml(chart_to_xml(chart)).title == chart.title
    chart.title = "Only one"
    assert parse_chart_xml(chart_to_xml(chart)).title == "Only one"
