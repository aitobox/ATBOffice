# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1374: pie labels of best fit leave slices that are too small for their text."""

from __future__ import annotations

import zipfile
from itertools import combinations
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import pie_doughnut
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/libreoffice__51b801344bc6__cool14390_chart_external_ref.xlsx"
)
CHART = "xl/charts/chart1.xml"


@pytest.fixture
def paint(qapp, monkeypatch):
    """Paints a chart and returns its labels as they were placed."""
    real = pie_doughnut._draw_labels

    def run(chart: ChartData, width: int = 640, height: int = 380) -> list:
        placed: list = []

        def spy(painter, labels, *args) -> None:
            real(painter, labels, *args)
            placed.extend(labels)

        monkeypatch.setattr(pie_doughnut, "_draw_labels", spy)
        image = QImage(width, height, QImage.Format.Format_ARGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        ChartPainter.paint_chart(painter, chart, QRectF(0, 0, width, height))
        painter.end()
        return placed

    return run


def _pie(vals: list[float], *, kind: str = "pie", names=None, pos: str = "", **more) -> ChartData:
    lbl = {"show": True, "kind": "category+percent"} | ({"pos": pos} if pos else {})
    cats = names or [f"Cat {i}" for i in range(len(vals))]
    return ChartData(
        kind=kind, cats=cats, series=[SeriesData(name="S", vals=vals, lbl=lbl)], **more
    )


def test_labels_stand_as_in_excel(paint) -> None:
    with zipfile.ZipFile(FIXTURE) as z:
        chart = parse_chart_xml(z.read(CHART), worksheet_defaults=True)
    labels = paint(chart)
    outside = {" ".join(lb.lines)[:3]: lb.outside for lb in labels}
    assert outside == {
        "配置类": True,
        "其他类": True,
        "缺陷类": True,
        "数据类": True,
        "业务类": True,
        "咨询类": False,
    }
    for one, other in combinations(labels, 2):
        assert not one.rect.intersects(other.rect), (one.lines, other.lines)
    for label in labels:
        hit = label.slice.path.contains(label.rect.center())
        assert hit is not label.outside


@pytest.mark.parametrize("pos", ["", "bestFit"])
def test_only_labels_without_room_leave(paint, pos: str) -> None:
    labels = paint(
        _pie([40.0, 30.0, 20.0, 10.0], names=["A", "B", "C", "Others"], pos=pos), 400, 300
    )
    assert [lb.outside for lb in labels] == [False, False, False, True]
    assert labels[3].color != labels[0].color


@pytest.mark.parametrize("pos", ["ctr", "inEnd"])
def test_a_label_told_to_stay_inside_does(paint, pos: str) -> None:
    names = ["A", "B", "C", "Others"]
    labels = paint(_pie([40.0, 30.0, 20.0, 10.0], names=names, pos=pos), 400, 300)
    assert not any(lb.outside for lb in labels)


def test_a_best_fit_label_makes_way_for_a_fixed_one(paint) -> None:
    chart = _pie([50.0, 11.0, 39.0], names=["A", "A rather wide name", "C"])
    chart.series[0].lbl["pts"] = {"1": {"show": True, "kind": "category", "pos": "ctr"}}
    first, fixed, last = paint(chart, 300, 240)
    assert not fixed.outside
    for label in (first, last):
        assert not label.rect.intersects(fixed.rect)


def test_labels_do_not_leave_for_the_legend(paint) -> None:
    """Without room beside the pie a label stays on its slice."""
    names = ["Financial Services", "Consulting and Research", "Technology", "Others"]
    for view in (None, {"rotX": 30, "rotY": 0}):
        labels = paint(_pie([40.0, 30.0, 20.0, 10.0], names=names, view3d=view), 240, 180)
        pie = [lb.slice.path for lb in labels]
        for label in (lb for lb in labels if lb.outside):
            air = label.rect.height() / len(label.lines) / 4.0
            text = label.rect.adjusted(air, air, -air, -air)
            assert not any(path.intersects(text) for path in pie)
            assert label.rect.right() < 240 * 0.66  # where the legend begins
        assert not labels[0].outside


def test_doughnut_labels_stay_on_the_ring(paint) -> None:
    labels = paint(_pie([40.0, 30.0, 20.0, 10.0], kind="doughnut"), 320, 240)
    assert not any(lb.outside for lb in labels)


def test_the_chart_part_is_saved_as_it_was(qapp, tmp_path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(FIXTURE), out)
    with zipfile.ZipFile(FIXTURE) as before, zipfile.ZipFile(out) as after:
        parts = {name for name in before.namelist() if not name.endswith("/")}
        assert parts - set(after.namelist()) <= {"xl/calcChain.xml"}
        assert after.read(CHART) == before.read(CHART)
