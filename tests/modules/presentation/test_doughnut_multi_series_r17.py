# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1233: a doughnut chart shows a ring for each of its series."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.renderers.pie_doughnut import draw_pie_doughnut
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

SAMPLE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__c8a4a8300efd__DonutChart_TP10214150.xltx"
)
AREA = QRectF(0, 0, 400, 400)
RADIUS = 170.0  # of a chart in AREA
RED, GREEN, BLUE = "#ff0000", "#00ff00", "#0000ff"


class TextLog(QPainter):
    def __init__(self, image: QImage) -> None:
        super().__init__(image)
        self.texts: list[str] = []

    def drawText(self, *args) -> None:  # noqa: N802 - Qt's name
        self.texts.append(args[2])
        super().drawText(*args)


def _paint(chart: ChartData) -> tuple[QImage, list[str]]:
    image = QImage(400, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("#ffffff"))
    painter = TextLog(image)
    draw_pie_doughnut(painter, chart, AREA, AREA)
    painter.end()
    return image, painter.texts


def _ring(color: str, vals: list[float] | None = None, **more) -> SeriesData:
    vals = vals or [1.0, 1.0]
    return SeriesData(vals=vals, point_colors=dict.fromkeys(range(len(vals)), color), **more)


def _chart(*rings: SeriesData, **more) -> ChartData:
    return ChartData(kind="doughnut", series=list(rings), **more)


def _color(image: QImage, share: float) -> str:
    """The colour at ``share`` of the radius, to the right of the centre."""
    return image.pixelColor(round(200 + RADIUS * share), 200).name()


def test_the_first_series_is_the_inner_ring(qapp) -> None:
    image, _ = _paint(_chart(_ring(RED), _ring(GREEN), _ring(BLUE)))
    assert _color(image, 0.4) == "#ffffff"
    assert [_color(image, s) for s in (0.58, 0.75, 0.92)] == [RED, GREEN, BLUE]


@pytest.mark.parametrize("size", [10.0, 75.0])
def test_the_hole_has_the_size_of_the_file(qapp, size) -> None:
    image, _ = _paint(_chart(_ring(RED), hole_size=size))
    assert _color(image, size / 100 - 0.04) == "#ffffff"
    assert _color(image, size / 100 + 0.04) == RED


def test_only_the_outer_ring_is_pulled_apart(qapp) -> None:
    whole, _ = _paint(_chart(_ring(RED), _ring(BLUE)))
    inner, _ = _paint(_chart(_ring(RED, expl=25), _ring(BLUE)))
    outer, _ = _paint(_chart(_ring(RED), _ring(BLUE, expl=25)))
    assert inner == whole
    assert outer != whole


def test_every_ring_is_labelled(qapp) -> None:
    inner, outer = [7.0, 5.0, 3.0], [10.0, 1.0, 19.0]
    chart = _chart(_ring(RED, inner), _ring(BLUE, outer), labels=True, lbl_kind="value")
    assert _paint(chart)[1] == ["7", "5", "3", "10", "1", "19"]


def test_slices_with_no_room_have_no_label(qapp) -> None:
    thin = [1.0, 999.0]
    chart = _chart(_ring(RED, thin), _ring(BLUE, thin), labels=True, lbl_kind="value")
    assert _paint(chart)[1] == ["999", "999"]


def test_a_pie_shows_its_first_series_only(qapp) -> None:
    one, both = (
        ChartData(kind="pie", series=rings)
        for rings in ([_ring(RED)], [_ring(RED), _ring(BLUE, expl=30)])
    )
    assert _paint(one)[0] == _paint(both)[0]


@pytest.mark.parametrize(
    ("xml", "size"),
    [
        ('<c:holeSize val="75"/>', 75.0),
        ('<c:holeSize val="60%"/>', 60.0),
        ("", 50.0),
        ('<c:holeSize val="x"/>', 50.0),
        ('<c:holeSize val="0"/>', 1.0),
    ],
)
def test_hole_size_is_read_and_written(xml, size) -> None:
    text = chart_to_xml(_chart(_ring(RED))).replace('<c:holeSize val="50"/>', xml)
    chart = parse_chart_xml(text)
    assert chart.hole_size == size
    again = ChartData.from_dict(chart.to_dict())
    assert parse_chart_xml(chart_to_xml(again)).hole_size == size


def test_the_sample_shows_both_workers(qapp) -> None:
    sheet = read_xlsx(SAMPLE).sheets[0]
    chart = ChartData.from_dict(next(d for d in sheet.drawings if d.kind == "chart").chart_data)
    texts = _paint(chart)[1]
    inner, outer = [7, 5, 3, 10, 4, 5, 8, 2, 6], [10, 1, 6, 5, 4, 8, 7, 5, 4]
    assert [int(t) for t in texts] == inner + outer
    assert math.isclose(sum(chart.series[1].vals), 50)


def test_the_sample_keeps_its_chart_when_saved(tmp_path) -> None:
    out = tmp_path / "out.xltx"
    write_xlsx(read_xlsx(SAMPLE), out)
    with zipfile.ZipFile(SAMPLE) as old, zipfile.ZipFile(out) as new:
        assert set(old.namelist()) <= set(new.namelist())
        assert old.read("xl/charts/chart1.xml") == new.read("xl/charts/chart1.xml")
