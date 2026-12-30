# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Labels of a line chart stand where the file puts them (#1194)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import line_area
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/libreoffice__0e6f0405af00__tdf134553.xlsx"
BOUNDS = QRectF(0, 0, 480, 288)


@pytest.fixture
def placed(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, QPointF, QPointF, tuple]]:
    """(text, point, label centre, label size) of each label painted."""
    out: list = []
    where = line_area._label_center
    draw = line_area.draw_label

    def center(fmt, pt, size, bounds):
        at = where(fmt, pt, size, bounds)
        out.append([QPointF(pt), at, size])
        return at

    def label(painter, fmt, at, text, *rest):
        out[-1].insert(0, text)
        draw(painter, fmt, at, text, *rest)

    monkeypatch.setattr(line_area, "_label_center", center)
    monkeypatch.setattr(line_area, "draw_label", label)
    return out


def _paint(chart: ChartData) -> None:
    image = QImage(480, 288, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, BOUNDS)
    painter.end()


def _chart(lbl: dict, kind: str = "line") -> ChartData:
    vals = [2.0, 3.0, 8.0]
    series = [SeriesData(name="S", vals=vals, lbl={"show": True, "kind": "value", **lbl})]
    if kind == "combo":
        series[0].plot = "line"
        series.append(SeriesData(name="T", vals=vals, plot="col"))
    return ChartData(kind=kind, cats=["a", "b", "c"], series=series, legend="none")


def test_the_labels_of_the_sample_are_below_the_line(qapp, placed) -> None:
    (drawing,) = read_xlsx(FIXTURE).sheets[0].drawings
    chart = ChartData.from_dict(drawing.chart_data)
    _paint(chart)
    # In a chart this narrow the longer ones are broken (#1292).
    assert [text.replace("\n", " ") for text, *_ in placed] == [
        "First data point, 2",
        "Second data point, 3",
        "Third data point, 8",
    ]
    points = [pt for _t, pt, _at, _s in placed]

    def line_y(x: float) -> float:
        a, b = (points[0], points[1]) if x <= points[1].x() else (points[1], points[2])
        return a.y() + (x - a.x()) / (b.x() - a.x()) * (b.y() - a.y())

    for _text, pt, at, (w, h) in placed:
        # As far down as in Excel: a share of the chart's height, not the plot's.
        assert at.y() - pt.y() >= 0.11 * BOUNDS.height()
        assert BOUNDS.contains(QRectF(at.x() - w / 2, at.y() - h / 2, w, h))
        for x in (at.x() - w / 2, at.x(), at.x() + w / 2):
            if points[0].x() <= x <= points[2].x():
                assert at.y() - h / 2 > line_y(x)


@pytest.mark.parametrize("kind", ["line", "lineMarkers", "lineStacked", "combo"])
def test_an_offset_is_a_share_of_the_chart(qapp, placed, kind: str) -> None:
    lbl = {"pos": "ctr", "pts": {"1": {"show": True, "kind": "value", "dx": 0.1, "dy": -0.05}}}
    _paint(_chart(lbl, kind))
    (_t, pt, at, _s) = placed[1]
    assert (at.x() - pt.x(), at.y() - pt.y()) == pytest.approx((48.0, -14.4))
    assert placed[0][1] == placed[0][2]


@pytest.mark.parametrize(
    ("pos", "dx", "dy"),
    [("t", 0, -1), ("b", 0, 1), ("l", -1, 0), ("r", 1, 0), ("ctr", 0, 0), (None, 0, -1)],
)
def test_label_positions(qapp, placed, pos: str | None, dx: int, dy: int) -> None:
    _paint(_chart({"pos": pos} if pos else {}))
    for _text, pt, at, (w, h) in placed:
        off = at - pt
        assert ((off.x() > 0) - (off.x() < 0), (off.y() > 0) - (off.y() < 0)) == (dx, dy)
        if dx:
            assert abs(off.x()) > w / 2
        if pos in ("t", "b"):
            assert abs(off.y()) > h / 2


def test_an_edge_layout_counts_from_the_corner(qapp, placed) -> None:
    moved = {"show": True, "kind": "value", "dx": 0.25, "dy": 0.5, "edge": True}
    _paint(_chart({"pts": {"0": moved}}))
    _text, _pt, at, (w, h) = placed[0]
    assert (at.x() - w / 2, at.y() - h / 2) == pytest.approx((120.0, 144.0))
