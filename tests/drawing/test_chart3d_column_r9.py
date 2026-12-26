# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1044: a 3-D column chart with a depth axis looks as PowerPoint 2010 draws it."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart import painter as chart_painter
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import deep_columns
from atboffice.modules.presentation.chart.renderers.deep_columns import draws_deep_columns
from atboffice.modules.presentation.io.pptx_reader import read_pptx

DECK = (
    Path(__file__).parents[1]
    / "docs"
    / "powerpoint"
    / "pptx"
    / "openxml-sdk__Chart_3D (Column).pptx"
)
SIZE = (820, 480)
SERIES = ("#4F81BD", "#C0504D", "#9BBB59")


@pytest.fixture
def chart() -> ChartData:
    shape = next(s for s in read_pptx(DECK).slides[0].shapes if s.is_chart)
    return ChartData.from_dict(copy.deepcopy(shape.chart))


def _render(chart: ChartData, size: tuple[int, int] = SIZE) -> QImage:
    image = QImage(*size, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, *size))
    painter.end()
    return image


@pytest.fixture
def labels(monkeypatch) -> list[tuple[str, float, float]]:
    """Every value and series label with its place."""
    seen: list[tuple[str, float, float]] = []
    real = deep_columns._Side.draw

    def draw(self, painter, p, dy, text) -> None:
        seen.append((text, p.x(), p.y()))
        real(self, painter, p, dy, text)

    monkeypatch.setattr(deep_columns._Side, "draw", draw)
    return seen


def _columns(image: QImage, color: str, right: int = 640) -> set[int]:
    want = QColor(color)
    return {
        x
        for x in range(right)
        for y in range(0, image.height(), 2)
        if all(
            abs(a - b) < 12
            for a, b in zip(image.pixelColor(x, y).getRgb()[:3], want.getRgb()[:3], strict=True)
        )
    }


def _groups(xs: set[int]) -> int:
    return sum(1 for x in xs if x - 1 not in xs)


def test_the_value_axis_has_whole_steps(qapp, chart, labels) -> None:
    _render(chart)
    assert [t for t, _x, _y in labels[:6]] == ["0", "1", "2", "3", "4", "5"]


def test_the_depth_axis_names_the_series_from_front_to_back(qapp, chart, labels) -> None:
    _render(chart)
    names = labels[6:]
    assert [t for t, _x, _y in names] == ["Series 1", "Series 2", "Series 3"]
    xs, ys = [x for _t, x, _y in names], [y for _t, _x, y in names]
    assert xs == sorted(xs)  # to the right and up, along the floor's right edge
    assert ys == sorted(ys, reverse=True)
    assert min(xs) > max(x for _t, x, _y in labels[:6])


def test_the_rear_series_show_between_the_front_columns(qapp, chart) -> None:
    chart.legend = "none"
    image = _render(chart)
    front, middle, back = (_columns(image, c, SIZE[0]) for c in SERIES)
    assert _groups(front) == 4
    assert len(middle - front) > 60 and len(back - front) > 60


def test_a_wider_gap_makes_thinner_columns(qapp, chart) -> None:
    chart.legend = "none"
    wide = len(_columns(_render(chart), SERIES[0], SIZE[0]))
    chart.view3d["gap"] = 400.0
    assert len(_columns(_render(chart), SERIES[0], SIZE[0])) < 0.7 * wide


@pytest.mark.parametrize("rot_y", [20.0, 340.0, 0.0, 70.0])
@pytest.mark.parametrize("size", [SIZE, (120, 90), (30, 20)])
def test_every_view_stays_inside_the_chart(qapp, chart, labels, rot_y, size) -> None:
    chart.view3d["rotY"] = rot_y
    chart.series[0].vals[0] = -2.0
    _render(chart, size)
    if size == SIZE:
        assert all(0 <= x <= size[0] and 0 <= y <= size[1] for _t, x, y in labels)
        values_right = labels[0][1] > labels[-1][1]
        assert values_right == (rot_y == 340.0)


def test_hidden_axes_have_no_labels(qapp, chart, labels) -> None:
    chart.ax["s"] = {"delete": True}
    _render(chart)
    assert not any(t.startswith("Series") for t, _x, _y in labels)
    del labels[:]
    chart.ax.pop("s")
    chart.ax["v"] = {"delete": True}
    _render(chart)
    assert labels == []


def test_other_charts_keep_their_renderer(qapp, chart, monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise AssertionError("drawn as a deep column chart")

    monkeypatch.setattr(chart_painter, "draw_deep_columns", fail)
    for change in (
        {"view3d": {**chart.view3d, "rAngAx": True}},
        {"view3d": {**chart.view3d, "deep": False}},
        {"view3d": {**chart.view3d, "rotY": 180.0}},
        {"view3d": None},
        {"kind": "colStacked"},
        {"bar_shape": "cone"},
        {"data_table": True},
        {"series": []},
    ):
        other = ChartData.from_dict(chart.to_dict())
        for name, value in change.items():
            setattr(other, name, value)
        assert not draws_deep_columns(other), change
        _render(other)


def test_gaps_and_the_depth_axis_survive_a_rewrite(chart) -> None:
    chart.view3d.update(gap=80.0, gapDepth=40.0)
    again = parse_chart_xml(chart_to_xml(chart).encode())
    assert (again.view3d["gap"], again.view3d["gapDepth"]) == (80.0, 40.0)
    assert again.ax["s"] == {}
    chart.ax["s"] = {"delete": True}
    assert parse_chart_xml(chart_to_xml(chart).encode()).ax["s"] == {"delete": True}
