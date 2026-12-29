# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1218: blank chart points stay blank, and a date axis puts points where their dates are.

The chart is that of ``libreoffice__13b05a7f3503__tdf165503.xlsx``.
"""

from __future__ import annotations

import json
import math
import re

import pytest
from PySide6.QtCore import QLocale, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.blanks import with_gaps
from atboffice.modules.presentation.chart.date_axis import on_date_axis
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import _chart_look
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.tools.chart_builder import build_chart_data, refresh_chart_data

NS = (
    'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)
DATES = {0: 44199, 1: 44246, 2: 44291, 3: 44541, 4: 44844}
VALUES = {0: 3, 2: 4, 3: 0, 4: 9, 6: 15}
RED = "#FF0000"


@pytest.fixture(autouse=True)
def _american(monkeypatch) -> None:
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_US")))


def _cache(points: dict, code: str = "General", count: int = 7) -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in points.items())
    return (
        f"<c:numRef><c:f>S!$A$1</c:f><c:numCache><c:formatCode>{code}</c:formatCode>"
        f'<c:ptCount val="{count}"/>{pts}</c:numCache></c:numRef>'
    )


def _xml(
    group: str = "lineChart",
    *,
    blanks: str = '<c:dispBlanksAs val="gap"/>',
    axis: str = '<c:dateAx><c:txPr><a:bodyPr rot="-60000000"/></c:txPr>'
    '<c:baseTimeUnit val="months"/></c:dateAx>',
    dates: dict = DATES,
    code: str = "m/d/yyyy",
    values: dict = VALUES,
) -> str:
    return (
        f"<c:chartSpace {NS}><c:chart><c:plotArea><c:{group}><c:ser>"
        f'<c:spPr><a:ln><a:solidFill><a:srgbClr val="FF0000"/></a:solidFill></a:ln></c:spPr>'
        f'<c:marker><c:symbol val="none"/></c:marker><c:cat>{_cache(dates, code)}</c:cat>'
        f"<c:val>{_cache(values)}</c:val></c:ser></c:{group}>{axis}<c:valAx/></c:plotArea>"
        f"{blanks}</c:chart></c:chartSpace>"
    )


def _paint(chart: ChartData, w: int = 480, h: int = 288) -> QImage:
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, w, h))
    painter.end()
    return image


def _red_columns(image: QImage) -> list[int]:
    def red(x: int, y: int) -> bool:
        c = image.pixelColor(x, y)
        return c.red() > 200 and c.green() < 120 and c.blue() < 120

    return [x for x in range(image.width()) if any(red(x, y) for y in range(image.height()))]


def _none(values: list[float]) -> list[float | None]:
    return [None if math.isnan(v) else v for v in values]


def test_points_keep_their_index() -> None:
    chart = parse_chart_xml(_xml())
    assert chart.cats == ["1/3/2021", "2/19/2021", "4/5/2021", "12/11/2021", "10/10/2022"]
    assert _none(chart.series[0].vals) == [3, None, 4, 0, 9, None, 15]
    assert chart.ax["c"]["date"] == "months"
    assert chart.blanks == "gap"


def test_blank_categories_stay_beside_their_values() -> None:
    chart = parse_chart_xml(_xml(dates={0: 1, 2: 3}, values={0: 10, 2: 30}, code="0"))
    assert chart.cats == ["1", "", "3"]
    assert _none(chart.series[0].vals) == [10, None, 30]
    assert "date" not in chart.ax.get("c", {})


@pytest.mark.parametrize("idx", ["-1", "x", "99999999999"])
def test_a_damaged_index_is_ignored(idx: str) -> None:
    xml = _xml().replace('<c:pt idx="6"><c:v>15', f'<c:pt idx="{idx}"><c:v>15')
    assert _none(parse_chart_xml(xml).series[0].vals) == [3, None, 4, 0, 9]


def test_blanks_are_none_in_the_dictionary_and_survive_it() -> None:
    chart = parse_chart_xml(_xml())
    data = chart.to_dict()
    assert data["series"][0]["vals"] == [3, None, 4, 0, 9, None, 15]
    json.dumps(data["series"], allow_nan=False)
    assert ChartData.from_dict(data).to_dict() == data


def test_a_chart_written_anew_keeps_blanks_dates_and_axis() -> None:
    chart = parse_chart_xml(_xml(blanks='<c:dispBlanksAs val="span"/>'))
    xml = chart_to_xml(chart)
    assert "nan" not in xml
    assert re.search(r'<c:dateAx>.*<c:baseTimeUnit val="months"/></c:dateAx>', xml)
    assert '<c:dispBlanksAs val="span"/>' in xml
    again = parse_chart_xml(xml)
    assert again.to_dict()["series"][0]["vals"] == [3, None, 4, 0, 9, None, 15]
    assert (again.cats, again.ax["c"]["date"], again.blanks) == (chart.cats, "months", "span")


def test_the_axis_has_a_place_for_every_month() -> None:
    shown = with_gaps(on_date_axis(parse_chart_xml(_xml())))
    assert len(shown.cats) == 22
    assert (shown.cats[0], shown.cats[1], shown.cats[-1]) == ("1/1/2021", "2/1/2021", "10/1/2022")
    series = shown.series[0]
    drawn = {i: v for i, v in enumerate(series.vals[:22]) if i not in series.gaps}
    assert drawn == {0: 3, 3: 4, 11: 0, 21: 9}
    assert 1 in series.gaps and 1 not in series.bridged  # February: blank
    assert 5 in series.bridged  # June: no point at all
    assert max(series.shown_vals()) == 15  # B8 has no date but counts for the value axis


@pytest.mark.parametrize(
    ("days", "unit", "places"),
    [([44197, 44562, 44927], "", 3), ([44197, 44228], "", 2), ([44197, 44200], "", 4)],
)
def test_without_a_base_unit_the_dates_decide(days: list[int], unit: str, places: int) -> None:
    dates = dict(enumerate(days))
    xml = _xml(axis=f"<c:dateAx>{unit}</c:dateAx>", dates=dates, values={i: 1 for i in dates})
    assert len(on_date_axis(parse_chart_xml(xml)).cats) == places


@pytest.mark.parametrize(
    "dates",
    [{0: 44197, 1: 44198}, {0: 1, 1: 2900000}],
    ids=["two points in one month", "too many months"],
)
def test_dates_that_cannot_be_placed_are_shown_one_by_one(dates: dict) -> None:
    chart = parse_chart_xml(_xml(dates=dates, values={0: 1, 1: 2}))
    assert on_date_axis(chart) is chart


def test_an_area_runs_straight_between_its_dates() -> None:
    xml = _xml("areaChart", dates={0: 44197, 1: 44256}, values={0: 2, 1: 6})
    assert on_date_axis(parse_chart_xml(xml)).series[0].vals == [2, 4, 6]


def test_the_format_of_a_point_moves_with_it() -> None:
    chart = parse_chart_xml(_xml())
    chart.series[0].point_colors = {2: "#00FF00"}
    chart.series[0].lbl = {"pts": {"4": {"show": True}}}
    series = on_date_axis(chart).series[0]
    assert (series.point_colors, series.lbl) == ({3: "#00FF00"}, {"pts": {"21": {"show": True}}})


def test_the_line_starts_after_the_gap(qapp) -> None:
    """January stands alone, so as in Excel the line starts in April, the 4th of 22 months."""
    columns = _red_columns(_paint(parse_chart_xml(_xml())))
    assert columns == list(range(columns[0], columns[-1] + 1))
    assert columns[0] > 480 * 0.2
    assert columns[-1] > 480 * 0.93


@pytest.mark.parametrize(("mode", "pieces"), [("gap", 2), ("span", 1), ("zero", 1)])
def test_blanks_are_drawn_as_the_chart_asks(qapp, mode: str, pieces: int) -> None:
    vals = [5.0, 6.0, math.nan, 6.0, 5.0]
    chart = ChartData(
        kind="line",
        cats=list("abcde"),
        series=[SeriesData(vals=vals, color=RED)],
        legend="none",
        blanks=mode,
    )
    columns = _red_columns(_paint(chart))
    breaks = sum(b - a > 1 for a, b in zip(columns, columns[1:], strict=False))
    assert breaks + 1 == pieces


@pytest.mark.parametrize(
    "kind",
    "col colStacked colPct bar barStacked barPct line lineMarkers lineStacked area areaStacked "
    "areaPct pie doughnut radar radarFilled stock surface combo".split(),
)
@pytest.mark.parametrize("view3d", [None, {"rotX": 15, "rotY": 20, "depth": 100, "deep": True}])
def test_every_kind_draws_a_chart_with_blanks(qapp, kind: str, view3d: dict | None) -> None:
    series = [
        SeriesData(name="a", vals=[1.0, math.nan, 3.0], trend="linear", err={"type": "stdErr"}),
        SeriesData(name="b", vals=[math.nan] * 3, secondary=True),
    ]
    chart = ChartData(kind=kind, cats=list("xyz"), series=series, labels=True, view3d=view3d)
    chart.drop_lines = chart.high_low_lines = chart.up_down_bars = True
    _paint(chart)
    assert math.isnan(chart.series[0].vals[1])  # painting changes nothing


def test_level_dates_are_thinned_not_cut(qapp, monkeypatch) -> None:
    from atboffice.modules.presentation.chart import painter

    steps: list[int] = []
    real = painter._label_step
    monkeypatch.setattr(painter, "_label_step", lambda *a: steps.append(real(*a)) or steps[-1])
    dates = {i: 44197 + i for i in range(10)}
    axis = '<c:dateAx><c:txPr><a:bodyPr rot="0"/></c:txPr></c:dateAx>'
    chart = parse_chart_xml(_xml(axis=axis, dates=dates, values=dates))
    assert chart.ax["c"]["rot"] == 0
    _paint(chart, 300, 200)
    assert steps and steps[-1] > 1


def test_a_short_series_among_stacked_lines_has_labels(qapp) -> None:
    series = [SeriesData(vals=[1.0, 2.0, 3.0]), SeriesData(vals=[1.0])]
    _paint(ChartData(kind="lineStacked", cats=list("abc"), series=series, labels=True))


def _book() -> WorkbookModel:
    book = WorkbookModel()
    sheet = book.sheets[0]
    for row, (day, value) in enumerate(
        [(44199, 3), (44246, None), (44291, 4), (44541, 0), (44844, 9), (None, None), (None, 15)]
    ):
        if day is not None:
            sheet.set_cell_value(row, 0, day)
            sheet.get_cell(row, 0).format_code = "m/d/yyyy"
        if value is not None:
            sheet.set_cell_value(row, 1, value)
    return book


SOURCE = {
    "type": "line",
    "custom_series": [{"name": "Val", "values": "=Sheet1!$B$1:$B$7", "x_values": "=$A$1:$A$7"}],
}


def test_an_edit_keeps_gaps_and_the_date_axis() -> None:
    book = _book()
    sheet = book.sheets[0]
    name = sheet.name
    source = json.loads(json.dumps(SOURCE).replace("Sheet1", name))
    data = parse_chart_xml(_xml()).to_dict() | {"source": source}
    look = _chart_look(data)
    sheet.set_cell_value(3, 1, 7)
    sheet.set_cell_value(4, 0, 44875)  # a month later
    assert refresh_chart_data(data, book, sheet)
    assert data["series"][0]["vals"] == [3, None, 4, 7, 9, None, 15]
    assert not refresh_chart_data(data, book, sheet)
    assert _chart_look(data) == look  # the file's own chart part is still kept
    assert len(on_date_axis(ChartData.from_dict(data)).cats) == 23


def test_a_new_chart_leaves_blank_cells_out() -> None:
    book = _book()
    sheet = book.sheets[0]
    sheet.set_cell_value(3, 1, "text")
    source = json.loads(json.dumps(SOURCE).replace("Sheet1", sheet.name))
    data = build_chart_data(source, book, sheet)
    assert data["series"][0]["vals"] == [3, None, 4, 0, 9, None, 15]
