# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Data labels of area charts (#1296)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.renderers import combo, line_area

BLUE, ORANGE = [32.0, 11.0, 23.0, 44.0, 35.0], [56.0, 12.0, 11.0, 55.0, 12.0]
PLOT = QRectF(50, 20, 400, 200)
Label = tuple[str, float, float]


def _chart(kind: str, labels: bool = True, **more: Any) -> ChartData:
    return ChartData(
        kind=kind,
        cats=["a", "b", "c", "d", "e"],
        series=[SeriesData(name="one", vals=BLUE), SeriesData(name="two", vals=ORANGE)],
        labels=labels,
        **more,
    )


@pytest.fixture
def labels_of(qapp: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    def run(chart: ChartData, **kw: Any) -> list[Label]:
        found: list[Label] = []

        def note(_painter: Any, _fmt: Any, at: QPointF, text: str, *_rest: Any) -> None:
            found.append((text, at.x(), at.y()))

        monkeypatch.setattr(line_area, "draw_label", note)
        image = QImage(500, 260, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        line_area.draw_areas(painter, chart, PLOT, **kw)
        painter.end()
        return found

    return run


def test_labels_are_in_the_middle_of_their_bands(labels_of: Any) -> None:
    found = labels_of(_chart("areaPct"))
    assert [text for text, _x, _y in found] == ["32", "11", "23", "44", "35"] + [
        "56",
        "12",
        "11",
        "55",
        "12",
    ]
    xs = [50.0, 150.0, 250.0, 350.0, 450.0]  # the first and last on the edges, as in Word
    assert [x for _t, x, _y in found] == xs * 2
    for i, (low, high) in enumerate(zip(BLUE, ORANGE, strict=True)):
        share = low / (low + high)
        assert found[i][2] == pytest.approx(220 - 200 * share / 2)
        assert found[i + 5][2] == pytest.approx(220 - 200 * (share + 1) / 2)


def test_stacked_labels_add_up(labels_of: Any) -> None:
    chart = _chart("areaStacked")
    chart.ax["v"] = {"min": 0, "max": 100}
    found = labels_of(chart)
    assert found[0] == ("32", 50.0, pytest.approx(220 - 32))
    assert found[5] == ("56", 50.0, pytest.approx(220 - 64 - 56))


def test_plain_areas_have_them_at_their_points(labels_of: Any) -> None:
    chart = _chart("area")
    chart.ax["v"] = {"min": 0, "max": 40}
    found = labels_of(chart)
    assert found[0] == ("32", 50.0, pytest.approx(220 - 160))
    assert found[5] == ("56", 50.0, 20.0)  # above the axis: kept in the plot


def test_labels_follow_the_points_of_a_mixed_chart(labels_of: Any) -> None:
    assert [x for _t, x, _y in labels_of(_chart("areaPct"), inset=True)][:2] == [90.0, 170.0]


def test_blanks_and_missing_values_have_none(labels_of: Any) -> None:
    chart = _chart("areaStacked")
    chart.series[0].vals = BLUE[:3]
    chart.series[1].gaps = frozenset({1})
    assert [text for text, _x, _y in labels_of(chart)] == ["32", "11", "23", "56", "11", "55", "12"]


@pytest.mark.parametrize("kind", ["area", "areaStacked", "areaPct"])
def test_none_without_the_setting(labels_of: Any, kind: str) -> None:
    assert labels_of(_chart(kind, labels=False)) == []


def test_one_series_can_have_them_alone(labels_of: Any) -> None:
    chart = _chart("areaPct", labels=False)
    chart.series[1].lbl = {"show": True, "kind": "value"}
    again = parse_chart_xml(chart_to_xml(chart))
    assert [text for text, _x, _y in labels_of(again)] == ["56", "12", "11", "55", "12"]


def test_columns_do_not_cover_them_in_a_mixed_chart(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    columns = combo.draw_columns

    def draw_columns(*args: Any) -> None:
        order.append("columns")
        columns(*args)

    monkeypatch.setattr(combo, "draw_columns", draw_columns)
    monkeypatch.setattr(line_area, "draw_label", lambda *args: order.append(args[3]))
    chart = ChartData(
        kind="combo",
        cats=["a", "b"],
        series=[
            SeriesData(
                name="one", vals=[3.0, 4.0], plot="area", lbl={"show": True, "kind": "value"}
            ),
            SeriesData(name="two", vals=[5.0, 6.0], plot="col"),
        ],
    )
    image = QImage(500, 260, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    combo.draw_combo(painter, *combo.combo_axes(chart, 200.0), PLOT)
    painter.end()
    assert order == ["columns", "3", "4"]
