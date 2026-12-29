# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1219: crowded category labels read upwards, are thinned, and stay in the chart.

The pivot chart of ``openxml-sdk__272015ed6db3__RelationalPivotA2.xlsx`` has 92 categories
under 6 levels of 52 groups.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

from atboffice.modules.presentation.chart import upright_labels
from atboffice.modules.presentation.chart.category_groups import plan_rows
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers.common import chart_font

NAMES = ["Andrew Fuller", "Laura Callahan", "Michael Suyama", "Margaret Peacock"]
MARGIN = 60


def _chart(n: int, labels: list[str], groups: list | None = None, kind: str = "col") -> ChartData:
    return ChartData(
        kind=kind,
        cats=[labels[i % len(labels)] for i in range(n)],
        series=[SeriesData(vals=[float(i % 7 + 1) for i in range(n)], color="#0000FF")],
        cat_groups=groups or [],
        legend="none",
        ax={"c": {"color": "#FF0000"}},
    )


def _pivot(kind: str = "col") -> ChartData:
    level = [(i * 92 // 52, f"{NAMES[i % 4]} {i}") for i in range(52)]
    return _chart(92, NAMES, [level] * 6, kind)


def _paint(chart: ChartData, w: int = 420, h: int = 330) -> QImage:
    """The chart with an empty margin around its frame."""
    image = QImage(w + 2 * MARGIN, h + 2 * MARGIN, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(MARGIN, MARGIN, w, h))
    painter.end()
    return image


def _ink(image: QImage) -> tuple[int, int, int, int]:
    spots = [
        (x, y)
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).lightness() < 250
    ]
    xs, ys = [x for x, _ in spots], [y for _, y in spots]
    return min(xs), min(ys), max(xs), max(ys)


def _metrics() -> QFontMetricsF:
    font = QFont(chart_font())
    font.setPointSizeF(10.0)
    return QFontMetricsF(font)


@pytest.fixture
def upright(monkeypatch) -> list[str]:
    """The labels that were given to be drawn upwards."""
    seen: list[str] = []
    real = upright_labels.draw_upright

    def spy(painter, labels, *args, **kwargs):
        seen.extend(labels)
        real(painter, labels, *args, **kwargs)

    for module in ("painter", "category_groups"):
        monkeypatch.setattr(f"atboffice.modules.presentation.chart.{module}.draw_upright", spy)
    return seen


@pytest.mark.parametrize("kind", ["col", "line", "area", "combo"])
@pytest.mark.parametrize("size", [(420, 330), (300, 160), (120, 80)])
def test_labels_and_dividers_stay_in_the_frame(qapp, kind: str, size: tuple[int, int]) -> None:
    left, top, right, bottom = _ink(_paint(_pivot(kind), *size))
    assert left >= MARGIN and top >= MARGIN
    assert right <= MARGIN + size[0] and bottom <= MARGIN + size[1]


def test_the_plot_keeps_its_room(qapp) -> None:
    image = _paint(_pivot())
    blue = [
        y
        for y in range(image.height())
        if any(image.pixelColor(x, y).name() == "#0000ff" for x in range(image.width()))
    ]
    assert max(blue) - min(blue) > 330 * 0.25


def test_drawn_labels_do_not_touch(qapp, monkeypatch) -> None:
    spots: list[float] = []

    class Spy:
        def __getattr__(self, name):
            return lambda *args: None

        def translate(self, point):
            spots.append(point.x())

    fm = _metrics()
    centers = [i * 5.0 for i in range(92)]
    upright_labels.draw_upright(Spy(), NAMES * 23, centers, 0.0, 80.0, fm)
    assert len(spots) > 10
    assert min(b - a for a, b in zip(spots, spots[1:], strict=False)) >= fm.height() - 1e-6


def test_crowded_single_labels_read_upwards(qapp, upright) -> None:
    _paint(_chart(40, NAMES))
    assert len(upright) == 40


@pytest.mark.parametrize(
    ("n", "labels"), [(4, ["Q1", "Q2"]), (4, NAMES), (20, ["a", "b"]), (100, ["12", "34"])]
)
def test_other_single_labels_stay_level(qapp, upright, n: int, labels: list[str]) -> None:
    _paint(_chart(n, labels))
    assert upright == []


def test_groups_that_fit_stay_level(qapp, upright) -> None:
    _paint(_chart(6, ["Jan", "Feb"], [[(0, "2019"), (3, "2020")]]))
    assert upright == []


def test_the_innermost_levels_are_kept(qapp) -> None:
    chart = _pivot()
    fm = _metrics()
    rows = plan_rows(chart, fm, 400.0, 330.0, 100.0)
    assert 1 <= len(rows) < 6
    assert all(row.upright for row in rows)
    assert 100.0 + sum(row.height for row in rows) <= 330.0 * 0.65
    assert plan_rows(chart, fm, 400.0, 100.0, 60.0) == []


def test_groups_outside_the_axis_are_ignored(qapp) -> None:
    chart = _chart(4, ["a"], [[(-1, "x"), (0, "y"), (9, "z")]])
    (row,) = plan_rows(chart, _metrics(), 400.0, 330.0, 20.0)
    assert row.groups == [(0, 4, "y")]
    _paint(chart)


@pytest.mark.parametrize(("rot", "level"), [(0, True), (-90, False)])
def test_the_turn_the_file_states_is_kept(qapp, upright, rot: int, level: bool) -> None:
    chart = _chart(40 if level else 4, NAMES)
    chart.ax["c"]["rot"] = rot
    again = parse_chart_xml(chart_to_xml(chart))
    assert again.ax["c"]["rot"] == rot
    _paint(again)
    assert bool(upright) is not level
