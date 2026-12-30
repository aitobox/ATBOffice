# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The value axis of a 100% stacked chart ends at 100% (#1297)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart import painter as chart_painter
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers.three_d import value_scale_opts
from atboffice.modules.presentation.chart.scale import scale

KINDS = ["areaPct", "colPct", "barPct"]


def _chart(kind: str) -> ChartData:
    return ChartData(
        kind=kind,
        cats=["a", "b"],
        series=[
            SeriesData(name="one", vals=[30.0, 60.0], color="#FF0000"),
            SeriesData(name="two", vals=[70.0, 40.0], color="#0000FF"),
        ],
        legend="none",
    )


def _ticks(chart: ChartData, length: float = 250.0) -> list[float]:
    opts = value_scale_opts(chart)
    return list(
        scale(0.0, 100.0, chart.ax.get("v"), length=length, label_sz=9.0, opts=opts)["ticks"]
    )


@pytest.mark.parametrize("kind", KINDS)
def test_the_axis_ends_at_100(kind: str) -> None:
    assert _ticks(_chart(kind)) == [10.0 * i for i in range(11)]
    assert _ticks(_chart(kind), 60.0)[-1] == 100.0  # a low chart, with fewer steps


@pytest.mark.parametrize("kind", KINDS)
def test_stated_bounds_win(kind: str) -> None:
    chart = _chart(kind)
    chart.ax["v"] = {"max": 120.0, "major": 40.0}
    assert _ticks(chart) == [0.0, 40.0, 80.0, 120.0]
    chart.ax["v"] = {"max": 50.0}
    assert _ticks(chart)[-1] == 50.0


@pytest.mark.parametrize("kind", ["area", "areaStacked", "col", "colStacked", "bar", "line"])
def test_other_charts_keep_their_headroom(kind: str) -> None:
    assert value_scale_opts(_chart(kind)) == {}
    assert _ticks(_chart(kind))[-1] == 120.0


@pytest.mark.parametrize("kind", KINDS)
def test_the_stacks_fill_the_plot(qapp: Any, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    texts: list[str] = []
    real = chart_painter.value_text

    def note(*args: Any, **kw: Any) -> str:
        texts.append(real(*args, **kw))
        return texts[-1]

    monkeypatch.setattr(chart_painter, "value_text", note)
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    plot, _dep = ChartPainter._draw_cartesian_axes_and_grid(
        painter, _chart(kind), QRectF(10, 10, 380, 280), is_bar=kind == "barPct"
    )
    image.fill(QColor("white"))
    draw = {
        "areaPct": chart_painter.draw_areas,
        "colPct": chart_painter.draw_columns,
        "barPct": chart_painter.draw_bars,
    }[kind]
    draw(painter, _chart(kind), plot)
    painter.end()
    assert "100%" in texts and "120%" not in texts
    # The second series, on top of the first, reaches the far end of the plot.
    blue = [
        (x, y)
        for x in range(400)
        for y in range(300)
        if image.pixelColor(x, y).blue() > 200 and image.pixelColor(x, y).red() < 60
    ]
    if kind == "barPct":
        assert max(x for x, _y in blue) == pytest.approx(plot.right(), abs=2)
    else:
        assert min(y for _x, y in blue) == pytest.approx(plot.top(), abs=2)
