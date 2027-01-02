# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1376: the whole percents on the slices of a pie add up to 100%."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import pie_doughnut
from atboffice.modules.presentation.chart.renderers.pie_doughnut import whole_percents

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
THIRDS = [1.0, 1.0, 1.0]


@pytest.fixture
def drawn(qapp, monkeypatch):
    """Paints a chart and returns the texts of its labels."""

    def run(chart: ChartData) -> list[str]:
        texts: list[str] = []
        monkeypatch.setattr(
            pie_doughnut, "draw_label", lambda _p, _fmt, _at, text, *_color: texts.append(text)
        )
        image = QImage(640, 380, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 640, 380))
        painter.end()
        return texts

    return run


def _read(name: str) -> ChartData:
    with zipfile.ZipFile(CRAFT / name) as z:
        return parse_chart_xml(z.read("xl/charts/chart1.xml"), worksheet_defaults=True)


def _chart(*rings: list[float], kind: str = "pie", **lbl) -> ChartData:
    look = {"show": True, "kind": "percent"} | lbl
    return ChartData(
        kind=kind,
        cats=["A", "B", "C"],
        series=[SeriesData(name="S", vals=vals, lbl=look) for vals in rings],
    )


@pytest.mark.parametrize(
    ("vals", "percents"),
    [
        ([36.0, 2.0, 17.0, 45.0, 3.0, 226.0], [11, 0, 5, 14, 1, 69]),
        (THIRDS, [34, 33, 33]),
        ([29.0, 57.0, 14.0], [29, 57, 14]),
        ([0.29, 0.57, 0.14], [29, 57, 14]),
        ([1.0, -5.0, 0.0, 1.0], [50, 0, 0, 50]),
        ([7.0], [100]),
        ([0.0, 0.0], [0, 0]),
        ([], []),
        ([float("nan"), 1.0], [0, 100]),
        ([float("inf"), 1.0], [0, 0]),
    ],
)
def test_whole_percents(vals: list[float], percents: list[int]) -> None:
    assert whole_percents(vals) == percents


def test_many_equal_slices_add_up() -> None:
    for count in range(1, 250):
        percents = whole_percents([0.1] * count)
        assert sum(percents) == 100
        assert max(percents) - min(percents) <= 1


def test_the_pie_reads_as_in_excel(drawn) -> None:
    texts = drawn(_read("libreoffice__51b801344bc6__cool14390_chart_external_ref.xlsx"))
    assert [t.split()[-1] for t in texts] == ["11%", "0%", "5%", "14%", "1%", "69%"]
    assert "其他类; 2; 0%" in [" ".join(t.split()) for t in texts]


def test_decimals_are_shown_as_they_are(drawn) -> None:
    texts = drawn(_read("poi__b18d5fdda56b__45540_classic_Header.xlsx"))
    shown = [t.split()[-1] for t in texts]
    assert shown == ["21.7%", "16.4%", "11.8%", "10.1%", "9.0%", "9.0%", "21.9%"]
    assert drawn(_chart(THIRDS, fmt="0.0%", fmtOwn=True)) == ["33.3%"] * 3


def test_a_stated_percent_format_is_not_adjusted(drawn) -> None:
    assert drawn(_chart(THIRDS, fmt="0%", fmtOwn=True)) == ["33%"] * 3


def test_a_format_of_the_cells_does_not_count(drawn) -> None:
    assert drawn(_chart(THIRDS, fmt="0.0%")) == ["34%", "33%", "33%"]


def test_one_label_may_have_a_format_of_its_own(drawn) -> None:
    own = {"show": True, "kind": "percent", "fmt": "0.00%", "fmtOwn": True}
    assert drawn(_chart(THIRDS, pts={"1": own})) == ["34%", "33.33%", "33%"]


def test_each_ring_of_a_doughnut_adds_up(drawn) -> None:
    texts = drawn(_chart(THIRDS, [1.0, 1.0, 4.0], kind="doughnut"))
    assert texts == ["34%", "33%", "33%", "17%", "17%", "66%"]
