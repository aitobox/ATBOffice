# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1368: labels of columns and bars go where a person moved them, and else clear the bar."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.renderers import bar_column
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import add_textbox, fixture, load, names, save

DECK = "tdf114821"
PLOT = QRectF(50, 50, 400, 200)
BOUNDS = QRectF(0, 0, 500, 300)


@pytest.fixture
def drawn(monkeypatch) -> dict[str, tuple[float, float]]:
    """The middle of every label that is drawn, by its text."""
    found: dict[str, tuple[float, float]] = {}

    def note(_painter, _fmt, center: QPointF, text: str, *_color) -> None:
        found[text] = (center.x(), center.y())

    monkeypatch.setattr(bar_column, "draw_label", note)
    return found


def _paint(kind: str, pts: dict, bounds: QRectF | None = BOUNDS, vals=(40.0, 80.0)) -> None:
    labels = {"show": True, "pts": {k: {"show": True, **v} for k, v in pts.items()}}
    series = SeriesData(name="S", vals=list(vals), lbl=labels)
    chart = ChartData(kind=kind, cats=["A", "B"], series=[series])
    image = QImage(500, 300, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    draw = bar_column.draw_bars if kind.startswith("bar") else bar_column.draw_columns
    draw(painter, chart, PLOT, (0.0, 0.0), bounds)
    painter.end()


@pytest.mark.parametrize("kind", ["col", "bar", "colStacked", "barStacked"])
def test_an_offset_is_a_share_of_the_chart(qapp, drawn, kind: str) -> None:
    _paint(kind, {})
    (x, y), other = drawn["40"], drawn["80"]
    _paint(kind, {"0": {"dx": 0.1, "dy": -0.05}})
    assert drawn["40"] == (pytest.approx(x + 50), pytest.approx(y - 15))
    assert drawn["80"] == other


def test_a_moved_label_stays_in_the_chart(qapp, drawn) -> None:
    _paint("col", {"0": {"dx": -1.0}, "1": {"dy": 1.0}})
    assert 0 < drawn["40"][0] < 50
    assert 250 < drawn["80"][1] < 300


def test_without_the_size_of_the_chart_nothing_moves(qapp, drawn) -> None:
    _paint("col", {})
    before = dict(drawn)
    _paint("col", {"0": {"dx": 0.1}}, bounds=None)
    assert drawn == before


def test_a_label_clears_the_end_of_its_column_in_any_size(qapp, drawn) -> None:
    def gap(size: float) -> float:
        _paint("col", {"1": {"sz": size}})
        return PLOT.bottom() - drawn["80"][1]

    assert gap(24.0) > gap(10.0) + 5
    _paint("col", {}, vals=(-40.0, -80.0))
    assert drawn["-80"][1] > drawn["-40"][1]


def test_the_slide_looks_as_in_powerpoint(qapp, drawn) -> None:
    pres = load(DECK)
    render_slide_high_fidelity(pres.slides[0], pres, 1560, 1170)
    (shape,) = [s for s in pres.slides[0].shapes if s.is_chart]
    height = shape.h * 96 / 72

    # How far below the top of its column PowerPoint has each label, in shares of the chart.
    plot_h = drawn["[WARTOŚĆ]B"][1] - drawn["90.0"][1]
    assert plot_h > 0.3 * height
    assert drawn["10"][1] > drawn["[WARTOŚĆ]B"][1]
    assert drawn["[WARTOŚĆ]B"][1] == pytest.approx(drawn["[WARTOŚĆ]"][1], abs=12)


def test_saving_keeps_the_chart(qapp) -> None:
    pres = load(DECK)
    add_textbox(pres)
    assert names(fixture(DECK)) <= names(save(pres))
