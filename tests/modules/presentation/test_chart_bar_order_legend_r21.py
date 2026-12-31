# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1336: side by side bars, and the legend beside them, run upwards as in Excel."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart import analysis
from atboffice.modules.presentation.chart.renderers import bar_column
from tests.modules.presentation.bar_chart_r21_helpers import (
    OUTDOOR,
    bar_chart,
    outdoor_bars,
    paint,
)

OBLIQUE = {"rotX": 15, "rotY": 20, "rAngAx": True}
PERSPECTIVE = {"rotX": 15, "rotY": 20, "rAngAx": False, "perspective": 30}
COLORS = ["#ff0000", "#00ff00", "#0000ff"]


def _downwards(places: list[tuple[str, QRectF]]) -> list[str]:
    return [name for name, _rect in sorted(places, key=lambda p: p[1].top())]


def _first_category(bars: list[tuple[str, QRectF]]) -> list[tuple[str, QRectF]]:
    return bars[: len(COLORS)]


def test_the_gallery_chart_runs_upwards(qapp, monkeypatch) -> None:
    chart = outdoor_bars()
    assert [s.name for s in chart.series] == OUTDOOR
    out = paint(monkeypatch, chart)
    tops = [rect.top() for _color, rect in out.bars]
    assert len(tops) == 10
    assert tops == sorted(tops, reverse=True)  # North, painted first, is the lowest
    legend = _downwards(out.places(OUTDOOR))
    assert legend == OUTDOOR[::-1][: len(legend)]


def test_the_order_turns_with_the_category_axis(qapp, monkeypatch) -> None:
    up = paint(monkeypatch, bar_chart())
    assert _downwards(_first_category(up.bars)) == COLORS[::-1]
    assert _downwards(up.places(["S0", "S1", "S2"])) == ["S2", "S1", "S0"]
    monkeypatch.undo()
    down = paint(monkeypatch, bar_chart(ax={"c": {"rev": True}}))
    assert _downwards(down.bars[-3:]) == COLORS
    assert _downwards(down.places(["S0", "S1", "S2"])) == ["S0", "S1", "S2"]


def test_solid_bars_side_by_side_run_upwards_too(qapp, monkeypatch) -> None:
    out = paint(monkeypatch, bar_chart(view3d=OBLIQUE))
    assert _downwards(_first_category(out.bars)) == COLORS[::-1]

    boxes: list[tuple[str, QRectF]] = []
    monkeypatch.setattr(
        bar_column,
        "draw_box_3d",
        lambda _p, _proj, lo, hi, col: boxes.append((col.name(), QRectF(0, lo[1], 1, hi[1]))),
    )
    paint(monkeypatch, bar_chart(view3d=PERSPECTIVE))
    category = [b for b in boxes if b[1].top() >= max(x[1].top() for x in boxes) / 2]
    assert _downwards(category) == COLORS[::-1]


@pytest.mark.parametrize(
    ("kind", "more"),
    [
        ("bar", {"legend": "b"}),
        ("bar", {"view3d": PERSPECTIVE | {"deep": True}}),
        ("barStacked", {}),
        ("col", {}),
    ],
)
def test_other_legends_keep_the_order_of_the_file(qapp, monkeypatch, kind, more) -> None:
    out = paint(monkeypatch, bar_chart(kind, **more))
    names = [text for text, _rect in out.texts if text in ("S0", "S1", "S2")]
    assert names == ["S0", "S1", "S2"]


@pytest.mark.parametrize("rev", [False, True])
def test_error_bars_stay_on_their_bars(qapp, monkeypatch, rev) -> None:
    chart = bar_chart(ax={"c": {"rev": rev}})
    chart.series[0].err = {"type": "fixedVal", "val": 0.5}
    plot = QRectF(0, 0, 300, 200)
    lines: list[QPointF] = []

    class Log(QPainter):
        def drawLine(self, a, b) -> None:  # noqa: N802 - Qt's name
            lines.append((a + b) / 2.0)

    bars: list[QRectF] = []
    monkeypatch.setattr(
        bar_column,
        "_paint_bar",
        lambda _p, rect, col, *_a, **_k: bars.append(QRectF(rect)) if col.red() == 255 else None,
    )
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    painter = Log(image)
    bar_column.draw_bars(painter, chart, plot)
    analysis.draw_analysis(painter, chart, plot)
    painter.end()
    middles = sorted({round(p.y(), 3) for p in lines})
    assert middles == sorted(round(rect.center().y(), 3) for rect in bars)


def test_a_chart_without_axis_options_has_an_order() -> None:
    chart = bar_chart()
    chart.ax = None  # type: ignore[assignment]
    assert [bar_column.series_place(chart, si, 3) for si in range(3)] == [2, 1, 0]
