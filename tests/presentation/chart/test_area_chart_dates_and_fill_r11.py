# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1102: categories in their number format, and solid areas."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QLocale, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.tools.chart_builder import build_chart_data
from tests.presentation.pptx_r9_helpers import load

DECK = "2D_Area-O12-PPT-Charts"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


@pytest.fixture(autouse=True)
def _american(monkeypatch) -> None:
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_US")))


def _charts() -> list[dict]:
    return [s.chart for slide in load(DECK).slides for s in slide.shapes if s.type == "chart"]


def _xml(cat: str, *, axis: str = "", epoch: str = "0", fill: str = "") -> str:
    return (
        f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:date1904 val="{epoch}"/><c:chart>'
        f"<c:plotArea><c:areaChart><c:ser>{fill}<c:cat>{cat}</c:cat>"
        "<c:val><c:numLit><c:pt idx='0'><c:v>3</c:v></c:pt></c:numLit></c:val></c:ser>"
        f"</c:areaChart><c:dateAx>{axis}</c:dateAx><c:valAx/></c:plotArea></c:chart></c:chartSpace>"
    )


def _num(value: str, code: str) -> str:
    return (
        f"<c:numRef><c:numCache><c:formatCode>{code}</c:formatCode>"
        f'<c:pt idx="0"><c:v>{value}</c:v></c:pt></c:numCache></c:numRef>'
    )


def test_dates_are_shown_as_dates() -> None:
    for chart in _charts():
        assert chart["cats"] == ["1/5/2002", "1/6/2002", "1/7/2002", "1/8/2002", "1/9/2002"]


def test_the_short_date_follows_the_system_as_in_the_screenshot(monkeypatch) -> None:
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_AU")))
    assert _charts()[0]["cats"] == ["5/1/2002", "6/1/2002", "7/1/2002", "8/1/2002", "9/1/2002"]


@pytest.mark.parametrize(
    ("xml", "label"),
    [
        (_xml(_num("37261", "General")), "37261"),
        (_xml(_num("0.25", "0%")), "25%"),
        (_xml(_num("35799", "yyyy-mm-dd"), epoch="1"), "2002-01-05"),
        (_xml(_num("n/a", "0.00")), "n/a"),
        (
            _xml(
                _num("37261", "m/d/yyyy"),
                axis='<c:numFmt formatCode="yyyy" sourceLinked="0"/>',
            ),
            "2002",
        ),
        (
            _xml(_num("37261", "yyyy-mm"), axis='<c:numFmt formatCode="yyyy" sourceLinked="1"/>'),
            "2002-01",
        ),
        (
            _xml("<c:strRef><c:strCache><c:pt idx='0'><c:v>7</c:v></c:pt></c:strCache></c:strRef>"),
            "7",
        ),
    ],
)
def test_category_formats(xml: str, label: str) -> None:
    assert parse_chart_xml(xml).cats == [label]


def _paint(chart: ChartData, w: int = 400, h: int = 300) -> QImage:
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, w, h))
    painter.end()
    return image


def _colors(image: QImage) -> set[str]:
    return {
        image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
    }


@pytest.mark.parametrize("kind", ["area", "areaStacked", "areaPct"])
def test_areas_are_solid_unless_the_fill_has_an_alpha(qapp, kind: str) -> None:
    def chart(fill: dict | None) -> ChartData:
        series = SeriesData(name="S", vals=[3.0, 2.0, 3.0], color="#FF0000", fill=fill)
        return ChartData(kind=kind, cats=["a", "b", "c"], series=[series], legend="none")

    assert "#ff0000" in _colors(_paint(chart(None)))
    see_through = _colors(_paint(chart({"a": 0.5})))
    assert "#ff0000" not in see_through
    assert see_through & {"#ff7f7f", "#ff8080", "#ff7e7e"}


def test_the_alpha_of_an_area_survives_a_restyle() -> None:
    fill = (
        '<c:spPr><a:solidFill><a:srgbClr val="FF0000"><a:alpha val="40000"/></a:srgbClr>'
        "</a:solidFill></c:spPr>"
    )
    chart = parse_chart_xml(_xml(_num("1", "General"), fill=fill))
    assert chart.series[0].fill_alpha() == pytest.approx(0.4)
    again = parse_chart_xml(chart_to_xml(ChartData.from_dict(chart.to_dict())))
    assert again.series[0].fill_alpha() == pytest.approx(0.4)
    assert again.series[0].color == "#FF0000"


def test_dates_that_do_not_fit_are_turned(qapp) -> None:
    def ink_below_axis(dates: bool) -> int:
        cats = [f"12/{d}/2002" for d in range(10, 18)]
        chart = ChartData(
            kind="col", cats=cats, series=[SeriesData(vals=[1.0] * 8, color="#FF0000")]
        )
        chart.legend = "none"
        chart.ax = {"c": {"dates": True}} if dates else {}
        image = _paint(chart)
        bars = [
            y
            for y in range(image.height())
            if any(image.pixelColor(x, y).name() == "#ff0000" for x in range(image.width()))
        ]
        return image.height() - max(bars)

    assert ink_below_axis(True) > ink_below_axis(False) + 20


def test_ledger_labels_a_chart_with_the_dates_of_its_cells() -> None:
    workbook = WorkbookModel()
    sheet = workbook.sheets[0]
    for row, serial in enumerate((37261, 37262)):
        sheet.set_cell_value(row, 0, serial)
        sheet.set_cell_value(row, 1, row + 1)
        sheet.cells[(row, 0)].format_code = "yyyy-mm-dd"
    name = sheet.name
    spec = {
        "type": "column",
        "custom_series": [{"values": f"={name}!$B$1:$B$2", "x_values": f"={name}!$A$1:$A$2"}],
    }
    assert build_chart_data(spec, workbook, sheet)["cats"] == ["2002-01-05", "2002-01-06"]
