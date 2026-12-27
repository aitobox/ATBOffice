# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1103: radar charts: value labels, category labels beside the web, rings and legend key."""

from __future__ import annotations

from itertools import pairwise

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QImage, QPainter

from atboffice.modules.presentation.chart import painter as painter_module
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import radar
from atboffice.modules.presentation.chart.renderers.common import LINE_KEY, chart_font
from tests.presentation.pptx_r9_helpers import load


def _fixture_chart() -> ChartData:
    shapes = load("radar-chart").slides[0].shapes
    return ChartData.from_dict(next(s for s in shapes if s.type == "chart").chart)


class Recorder(QPainter):
    """A painter that notes the texts and the pens of paths drawn with it."""

    def __init__(self, device: QImage) -> None:
        super().__init__(device)
        self.texts: list[tuple[str, QRectF]] = []
        self.path_pens: list[Qt.PenStyle] = []

    def drawText(self, rect, flags, text):  # noqa: N802
        self.texts.append((text, QRectF(rect)))
        super().drawText(rect, flags, text)

    def drawPath(self, path):  # noqa: N802
        self.path_pens.append(self.pen().style())
        super().drawPath(path)


def _draw(chart: ChartData, w: float = 500, h: float = 400) -> Recorder:
    image = QImage(int(w), int(h), QImage.Format.Format_RGB32)
    image.fill(0xFFFFFF)
    recorder = Recorder(image)
    radar.draw_radar(recorder, chart, QRectF(0, 0, w, h))
    recorder.end()
    return recorder


def test_the_value_axis_has_its_labels(qapp) -> None:
    drawn = _draw(_fixture_chart(), 455, 370)
    values = [(t, r) for t, r in drawn.texts if t.isdigit()]
    assert [t for t, _r in values] == ["0", "2", "4", "6", "8", "10"]
    assert len({round(r.right(), 3) for _t, r in values}) == 1  # right-aligned
    assert all(r.right() < 455 / 2 for _t, r in values)
    assert all(a.top() > b.top() for (_, a), (_, b) in pairwise(values))


def test_a_hidden_value_axis_has_none(qapp) -> None:
    chart = _fixture_chart()
    chart.ax.setdefault("v", {})["delete"] = True
    assert not [t for t, _r in _draw(chart).texts if t.isdigit()]


def test_labels_are_light_on_a_dark_chart(qapp) -> None:
    chart = _fixture_chart()
    chart.bg = {"c": "#000000"}
    chart.title, chart.legend = "", "none"
    image = QImage(500, 400, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 500, 400))
    painter.end()
    top = {image.pixelColor(x, y).name() for x in range(200, 300) for y in range(16, 45)}
    assert "#d9d9d9" in top


def test_rings_are_solid(qapp) -> None:
    assert set(_draw(_fixture_chart()).path_pens) == {Qt.PenStyle.SolidLine}


@pytest.mark.parametrize("n_cats", [3, 4, 5, 8, 12])
def test_category_labels_stay_outside_the_web(qapp, n_cats: int) -> None:
    cats = [f"Category {i}" for i in range(n_cats)]
    chart = ChartData(kind="radar", cats=cats, series=[SeriesData(vals=[5.0] * n_cats)])
    area = QRectF(0, 0, 500, 400)
    spokes = radar._directions(n_cats)
    font = chart_font()
    font.setPointSizeF(chart.fsz)
    fm = QFontMetricsF(font)
    radius = radar._web_radius(area, cats, spokes, fm)
    texts = dict(_draw(chart).texts)
    web = radar._polygon([QPointF(250 + radius * dx, 200 + radius * dy) for dx, dy in spokes])
    for cat, (dx, _dy) in zip(cats, spokes, strict=True):
        rect = texts[cat]
        assert area.contains(rect)
        assert not web.intersects(rect)
        if dx > 0:
            assert rect.left() > 250
        elif dx < 0:
            assert rect.right() < 250
        else:
            assert rect.center().x() == pytest.approx(250)


def test_long_labels_are_shortened_and_the_web_stays(qapp) -> None:
    cats = ["Top", "A very long category name " * 4, "Bottom", "Left"]
    chart = ChartData(kind="radar", cats=cats, series=[SeriesData(vals=[5.0] * 4)])
    texts = [t for t, _r in _draw(chart, 300, 200).texts]
    assert any(t.endswith("…") for t in texts)


@pytest.mark.parametrize(
    ("kind", "marker", "key"),
    [
        ("radar", None, LINE_KEY + "none"),
        ("radar", {"sym": "none"}, LINE_KEY + "none"),
        ("radarMarkers", None, LINE_KEY + "circle"),
        ("radarFilled", None, None),
    ],
)
def test_the_legend_shows_a_line(qapp, monkeypatch, kind, marker, key) -> None:
    seen: list = []

    def legend(_painter, items, _pos, rect, **_kw):
        seen.extend(items)
        return rect

    monkeypatch.setattr(painter_module, "draw_legend", legend)
    series = SeriesData(name="Sales", vals=[1.0, 2.0, 3.0], marker=marker)
    chart = ChartData(kind=kind, cats=["a", "b", "c"], series=[series])
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 300, 200))
    painter.end()
    ((name, _color, *symbol),) = seen
    assert name == "Sales"
    assert symbol == ([key] if key else [])
