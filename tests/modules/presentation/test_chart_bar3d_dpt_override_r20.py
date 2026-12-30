# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Bars turned in perspective take the fill of their own point, and its opacity (#1315)."""

from __future__ import annotations

import dataclasses
import re
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.point_format import point_colors_xml
from atboffice.modules.presentation.chart.renderers import bar_column
from atboffice.modules.presentation.chart.renderers.common import point_color, slice_color

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__ac062f139aba__00a5888d-6d63-4643-acbb-35c6f317cd75.xlsx"
)
LIME = "#8099CC00"  # 99CC00 at 50%


def _xml() -> str:
    with zipfile.ZipFile(FIXTURE) as z:
        return z.read("xl/charts/chart1.xml").decode()


def _painted(monkeypatch, chart: ChartData) -> list[QColor]:
    seen: list[QColor] = []
    real = bar_column.draw_box_3d

    def record(painter, proj, lo, hi, color):
        seen.append(color)
        real(painter, proj, lo, hi, color)

    monkeypatch.setattr(bar_column, "draw_box_3d", record)
    image = QImage(690, 580, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 690, 580))
    painter.end()
    return list(seen)


def test_only_the_first_quantity_is_lime(monkeypatch) -> None:
    chart = parse_chart_xml(_xml())
    assert chart.series[0].point_colors == {0: LIME}
    assert not chart.series[1].point_colors
    colors = _painted(monkeypatch, chart)
    lime = [c for c in colors if c.name() == "#99cc00"]
    assert len(colors) == 12
    assert [c.alpha() for c in lime] == [128]
    plain = dataclasses.replace(
        chart, series=[dataclasses.replace(s, point_colors={}) for s in chart.series]
    )
    before = _painted(monkeypatch, plain)
    changed = [(a, b) for a, b in zip(before, colors, strict=True) if a != b]
    assert len(changed) == 1
    assert all(c.alpha() == 255 for c in before)


@pytest.mark.parametrize(
    ("alpha", "expected"),
    [
        ('<a:alpha val="50000"/>', LIME),
        ('<a:alpha val="0"/>', "#0099CC00"),
        ('<a:alpha val="100000"/>', "#99CC00"),
        ('<a:alpha val="x"/>', "#99CC00"),
        ("", "#99CC00"),
    ],
)
def test_opacity_is_read_where_the_fill_states_it(alpha: str, expected: str) -> None:
    xml = _xml().replace('<a:alpha val="50000"/>', alpha)
    assert parse_chart_xml(xml).series[0].point_colors == {0: expected}


def test_a_chart_written_anew_keeps_the_opacity() -> None:
    chart = parse_chart_xml(_xml())
    chart = ChartData.from_dict(chart.to_dict())
    xml = chart_to_xml(chart)
    xml = xml.decode() if isinstance(xml, bytes) else xml
    assert re.search(r'<a:srgbClr val="99CC00">\s*<a:alpha val="50000"/>', xml)
    assert parse_chart_xml(xml).series[0].point_colors == {0: LIME}


@pytest.mark.parametrize("percent", range(101))
def test_every_whole_percent_is_written_as_it_was_read(percent: int) -> None:
    alpha = f'<a:alpha val="{percent * 1000}"/>'
    colors = parse_chart_xml(_xml().replace('<a:alpha val="50000"/>', alpha)).series[0].point_colors
    assert (alpha in point_colors_xml(colors)) is (percent < 100)


def test_plain_and_damaged_colours() -> None:
    assert point_colors_xml({1: "#FF0000"}) == (
        '<c:dPt><c:idx val="1"/><c:bubble3D val="0"/><c:spPr><a:solidFill>'
        '<a:srgbClr val="FF0000"/></a:solidFill></c:spPr></c:dPt>'
    )
    assert point_colors_xml({1: "#ZZFF0000", 2: "", 3: "#12"}) == ""


def test_slices_stay_solid() -> None:
    series = SeriesData(vals=[1.0], point_colors={0: LIME})
    assert point_color(series, 0, 0).alpha() == 128
    assert slice_color(ChartData(kind="pie", series=[series]), 0) == QColor("#99CC00")
