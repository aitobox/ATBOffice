# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""3-D bars and columns on a date axis stand where their dates are (#1314)."""

from __future__ import annotations

import dataclasses
import math
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.date_axis import on_date_axis
from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import bar_column, deep_columns
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__ac062f139aba__00a5888d-6d63-4643-acbb-35c6f317cd75.xlsx"
)
PART = "xl/charts/chart1.xml"
#: January, March, June, September and November 2009, January 2010
PLACES = [0, 2, 5, 8, 10, 12]
OBLIQUE = {"rotX": 15, "rotY": 20, "rAngAx": True}
PERSPECTIVE = {"rotX": 15, "rotY": 20, "rAngAx": False, "perspective": 30}
DEEP = PERSPECTIVE | {"deep": True}


def _sample() -> ChartData:
    with zipfile.ZipFile(FIXTURE) as z:
        return parse_chart_xml(z.read(PART))


def _paint(chart: ChartData) -> QImage:
    image = QImage(690, 580, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 690, 580))
    painter.end()
    return image


@pytest.fixture
def boxes(monkeypatch) -> list[tuple]:
    """What every painted bar was given, whichever way it is seen."""
    seen: list[tuple] = []

    def spy(module, name: str) -> None:
        real = getattr(module, name)

        def record(painter, *args, **kwargs):
            seen.append(args)
            return real(painter, *args, **kwargs)

        monkeypatch.setattr(module, name, record)

    spy(bar_column, "_paint_bar")
    spy(bar_column, "draw_box_3d")
    spy(deep_columns, "draw_box_3d")
    return seen


def test_the_sample_has_a_place_for_every_month() -> None:
    chart = _sample()
    dated = on_date_axis(chart)
    assert len(chart.cats) == 6
    assert len(dated.cats) == 13
    assert (dated.cats[0], dated.cats[1], dated.cats[-1]) == ("1/1/09", "2/1/09", "1/1/10")
    for before, after in zip(chart.series, dated.series, strict=True):
        assert [i for i, v in enumerate(after.vals) if not math.isnan(v)] == PLACES
        assert [after.vals[i] for i in PLACES] == before.vals


def test_the_bars_of_the_sample_stand_at_their_months(boxes) -> None:
    _paint(_sample())
    assert len(boxes) == 12  # two series of six dates, and nothing for the other months
    assert all(math.isfinite(n) for _proj, lo, hi, *_rest in boxes for n in (*lo, *hi))
    proj = boxes[0][0]
    slot = proj.h / 13
    rows = sorted({12 - int((lo[1] + hi[1]) / 2 / slot) for _proj, lo, hi, *_rest in boxes})
    assert rows == PLACES


@pytest.mark.parametrize("mode", ["gap", "zero", "span"])
@pytest.mark.parametrize(
    ("kind", "view3d"),
    [
        ("col", OBLIQUE),
        ("col", PERSPECTIVE),
        ("col", DEEP),
        ("colStacked", OBLIQUE),
        ("colPct", PERSPECTIVE),
        ("bar", OBLIQUE),
        ("bar", PERSPECTIVE),
        ("bar", DEEP),
        ("barStacked", OBLIQUE),
        ("barStacked", PERSPECTIVE),
        ("barPct", PERSPECTIVE),
    ],
)
def test_months_without_a_date_have_no_bar(boxes, kind: str, view3d: dict, mode: str) -> None:
    _paint(dataclasses.replace(_sample(), kind=kind, view3d=view3d, blanks=mode))
    assert len(boxes) == 12


@pytest.mark.parametrize("view3d", [OBLIQUE, DEEP])
def test_a_blank_point_has_no_box(boxes, view3d: dict) -> None:
    series = [SeriesData(name="A", vals=[1.0, math.nan, 3.0])]
    chart = ChartData(kind="col", cats=["a", "b", "c"], series=series, view3d=view3d)
    _paint(chart)
    assert len(boxes) == 2
    boxes.clear()
    _paint(dataclasses.replace(chart, blanks="zero"))
    assert len(boxes) == 3


def test_other_charts_keep_their_categories() -> None:
    chart = _sample()
    for kind in ("line", "area"):
        other = dataclasses.replace(chart, kind=kind)
        assert on_date_axis(other) is other
    table = dataclasses.replace(chart, data_table=True)
    assert on_date_axis(table) is table
    plain = dataclasses.replace(chart, ax={**chart.ax, "c": {**chart.ax["c"], "date": ""}})
    assert on_date_axis(plain) is plain


def test_the_chart_part_is_saved_as_it_was(tmp_path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(FIXTURE), out)
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(out) as b:
        assert b.read(PART) == a.read(PART)
