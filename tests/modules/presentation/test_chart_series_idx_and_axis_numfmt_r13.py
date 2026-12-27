# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Series colours by ``c:idx`` and number formats of value axes (#1152)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart import painter as chart_painter
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import combo
from atboffice.modules.presentation.chart.value_format import value_text
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

CRAFT = Path(__file__).parents[2] / "docs/excel/craft"
TWO_CHARTS = CRAFT / "poi__69032b5ee86e__WithTwoCharts.xlsx"
CITIES = CRAFT / "poi__99608a61cbe0__DataTableCities.xlsx"
ACCENTS = ["#4F81BD", "#C0504D", "#9BBB59", "#8064A2", "#4BACC6", "#F79646"]

_XML = """<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">{epoch}<c:style val="{style}"/>
<c:chart><c:plotArea>{groups}<c:catAx><c:axId val="1"/><c:axPos val="b"/><c:crossAx val="2"/>
</c:catAx><c:valAx><c:axId val="2"/><c:axPos val="l"/>{fmt}<c:crossAx val="1"/></c:valAx>{more}
</c:plotArea></c:chart></c:chartSpace>"""


def _series(idx: int, code: str = "General", values: tuple[float, ...] = (0.1, 0.4)) -> str:
    points = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(values))
    return (
        f'<c:ser><c:idx val="{idx}"/><c:order val="{idx}"/><c:val><c:numRef><c:f>S!A1:A2</c:f>'
        f'<c:numCache><c:formatCode>{code}</c:formatCode><c:ptCount val="{len(values)}"/>{points}'
        "</c:numCache></c:numRef></c:val></c:ser>"
    )


def _chart(
    series: str,
    fmt: str = "",
    *,
    tag: str = "barChart",
    head: str = '<c:barDir val="col"/><c:grouping val="clustered"/>',
    style: int = 2,
    epoch: str = "",
    groups: str = "",
    more: str = "",
) -> ChartData:
    own = f'<c:{tag}>{head}{series}<c:axId val="1"/><c:axId val="2"/></c:{tag}>{groups}'
    xml = _XML.format(epoch=epoch, style=style, groups=own, fmt=fmt, more=more)
    return parse_chart_xml(xml.encode(), theme_accents=ACCENTS)


def _drawn(chart: ChartData, monkeypatch, *modules) -> list[str]:
    """The axis labels a chart is painted with."""
    texts: list[str] = []

    def spy(value, axis, *, percent=False):
        texts.append(value_text(value, axis, percent=percent))
        return texts[-1]

    for module in modules or (chart_painter,):
        monkeypatch.setattr(module, "value_text", spy)
    image = QImage(600, 400, QImage.Format.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 600, 400))
    painter.end()
    return texts


# -- colours -------------------------------------------------------------------------------


def test_the_series_of_the_workbook_have_the_colours_of_excel() -> None:
    charts = [d.chart_data for s in read_xlsx(TWO_CHARTS).sheets for d in s.drawings]
    area = next(c for c in charts if [s["name"] for s in c["series"]][:1] == ["Squares"])
    colours = {s["name"]: s["color"].upper() for s in area["series"]}
    assert colours == {"Squares": "#C0504D", "Base Numbers": "#4F81BD"}


@pytest.mark.parametrize(
    ("tag", "head"),
    [
        ("barChart", '<c:barDir val="bar"/><c:grouping val="stacked"/>'),
        ("lineChart", '<c:grouping val="standard"/>'),
        ("areaChart", '<c:grouping val="standard"/>'),
        ("radarChart", '<c:radarStyle val="marker"/>'),
    ],
)
def test_every_kind_of_chart_is_coloured_by_series_number(tag: str, head: str) -> None:
    chart = _chart(_series(3) + _series(0), tag=tag, head=head)
    assert [s.color for s in chart.series] == [ACCENTS[3], ACCENTS[0]]


def test_the_shades_of_a_style_reach_the_highest_series_number() -> None:
    in_order = _chart(_series(0) + _series(1) + _series(2), style=3)
    gap = _chart(_series(2) + _series(0), style=3)
    assert [s.color for s in gap.series] == [in_order.series[2].color, in_order.series[0].color]
    # A damaged number does not size anything.
    assert _chart(_series(2_000_000_000) + _series(1), style=3).series[0].color


# -- number formats ------------------------------------------------------------------------

OWN = '<c:numFmt formatCode="{}" sourceLinked="0"/>'


def test_the_axes_of_the_scatter_chart_show_degrees(monkeypatch, qapp) -> None:
    drawings = [d for s in read_xlsx(CITIES).sheets for d in s.drawings if d.kind == "chart"]
    chart = ChartData.from_dict(drawings[0].chart_data)
    assert chart.ax["c"]["fmt"] == chart.ax["v"]["fmt"] == '0"°"'
    texts = _drawn(chart, monkeypatch)
    assert {"-180°", "0°", "180°", "-90°", "90°"} <= set(texts)
    assert all(text.endswith("°") for text in texts)


def test_an_axis_that_follows_the_cells_has_their_format(monkeypatch, qapp) -> None:
    chart = _chart(_series(0, "0.0%"))
    assert chart.ax["v"] == {"fmt": "0.0%"}
    assert "40.0%" in _drawn(chart, monkeypatch)
    # Its own format and one it repeats come first; General is none.
    assert _chart(_series(0, "0.0%"), OWN.format("0.00")).ax["v"] == {
        "fmt": "0.00",
        "fmtOwn": True,
    }
    linked = '<c:numFmt formatCode="#,##0" sourceLinked="1"/>'
    assert _chart(_series(0, "0.0%"), linked).ax["v"] == {"fmt": "#,##0"}
    assert "fmt" not in _chart(_series(0, "0.0%"), OWN.format("General")).ax.get("v", {})
    assert "fmt" not in _chart(_series(0)).ax.get("v", {})


def test_labels_of_a_100_percent_chart(monkeypatch, qapp) -> None:
    head = '<c:barDir val="col"/><c:grouping val="percentStacked"/>'
    plain = _drawn(_chart(_series(0) + _series(1), head=head), monkeypatch)
    assert {"0%", "100%"} <= set(plain)
    own = _drawn(_chart(_series(0) + _series(1), OWN.format("0.0%"), head=head), monkeypatch)
    assert {"0.0%", "100.0%"} <= set(own)


def test_dates_and_formats_that_do_not_fit() -> None:
    assert value_text(1.5, None) == "1.5"
    assert value_text(1, {"fmt": "yyyy"}) == "1900"
    assert value_text(1, {"fmt": "yyyy", "date1904": True}) == "1904"
    assert value_text(-5, {"fmt": "yyyy"}) == "-5"
    chart = _chart(_series(0, "yyyy"), epoch='<c:date1904 val="1"/>')
    assert chart.ax["v"]["date1904"]
    assert '<c:date1904 val="1"/>' in chart_to_xml(chart)


def _with_secondary(code: str) -> ChartData:
    line = (
        f'<c:lineChart><c:grouping val="standard"/>{_series(1, code, (1000.0, 2000.0))}'
        '<c:axId val="3"/><c:axId val="4"/></c:lineChart>'
    )
    axes = (
        '<c:valAx><c:axId val="4"/><c:axPos val="r"/><c:crossAx val="3"/></c:valAx>'
        '<c:catAx><c:axId val="3"/><c:delete val="1"/><c:crossAx val="4"/></c:catAx>'
    )
    return _chart(_series(0, "0.0%"), groups=line, more=axes)


def test_the_secondary_axis_has_a_format_of_its_own(monkeypatch, qapp) -> None:
    chart = _with_secondary("&quot;$&quot;#,##0.00")
    assert chart.ax["v"]["fmt"] == "0.0%"
    assert chart.ax["v2"]["fmt"] == '"$"#,##0.00'
    texts = _drawn(chart, monkeypatch, combo)
    assert "$2,000.00" in texts and not any("%" in text for text in texts)
    monkeypatch.undo()
    assert combo.secondary_axis_width(chart) > combo.SECONDARY_AXIS_WIDTH
    assert combo.secondary_axis_width(_with_secondary("General")) == combo.SECONDARY_AXIS_WIDTH


@pytest.mark.parametrize(
    "chart",
    [
        lambda: _chart(_series(0, "0.0%")),
        lambda: _chart(_series(0), OWN.format("&quot;$&quot;#,##0.00")),
        lambda: _with_secondary("#,##0"),
        lambda: ChartData.from_dict(
            next(d for s in read_xlsx(CITIES).sheets for d in s.drawings).chart_data
        ),
    ],
)
def test_the_formats_survive_writing_the_chart_anew(chart) -> None:
    before = chart()
    again = parse_chart_xml(chart_to_xml(before).encode())

    def formats(c: ChartData) -> dict:
        return {
            (key, name): (c.ax.get(key) or {}).get(name)
            for key in ("c", "v", "v2")
            for name in ("fmt", "fmtOwn")
        }

    assert formats(again) == formats(before)
    assert any(formats(before).values())


def test_long_labels_along_the_bottom_do_not_run_into_each_other(qapp) -> None:
    from PySide6.QtGui import QFontMetricsF

    fm = QFontMetricsF(chart_painter.chart_font())
    texts = ["$1,000,000,000.00"] * 11
    step = chart_painter._tick_label_step({"fmt": "x"}, texts, fm, 400.0)
    assert step > 1 and 400.0 / 10 * step >= fm.horizontalAdvance(texts[0])
    assert chart_painter._tick_label_step({}, texts, fm, 400.0) == 1


def test_the_fixture_states_what_the_tests_rely_on() -> None:
    with zipfile.ZipFile(TWO_CHARTS) as package:
        parts = [package.read(n).decode() for n in package.namelist() if "/charts/chart" in n]
    assert ["1", "0"] in [re.findall(r'<c:idx val="(\d+)"', xml) for xml in parts]
