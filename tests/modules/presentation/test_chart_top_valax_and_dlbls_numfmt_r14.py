# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A value axis above the bars, and the number format of data labels (#1185)."""

from __future__ import annotations

import re
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.point_format import label_for
from atboffice.modules.presentation.chart.renderers.common import label_text
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.tools.chart_builder import with_cell_formats

MONEY = '"$"#,##0'
_SHOWN = (
    '<c:showLegendKey val="0"/><c:showVal val="{v}"/><c:showCatName val="0"/>'
    '<c:showSerName val="0"/><c:showPercent val="{p}"/><c:showBubbleSize val="0"/>'
)


def _num_fmt(code: str, linked: int) -> str:
    return f'<c:numFmt formatCode="{code.replace(chr(34), "&quot;")}" sourceLinked="{linked}"/>'


def _xml(
    *,
    bar_dir: str = "bar",
    pos: str = "b",
    labels: str = "",
    code: str = "General",
    title: str = "",
) -> bytes:
    points = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate((3750, 2336.4)))
    d_lbls = f"<c:dLbls>{labels}</c:dLbls>" if labels else ""
    return (
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><c:chart><c:plotArea>'
        f'<c:barChart><c:barDir val="{bar_dir}"/><c:grouping val="clustered"/>'
        f'<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>S</c:v></c:tx>{d_lbls}'
        f"<c:val><c:numRef><c:f>Sheet1!$A$1:$A$2</c:f><c:numCache><c:formatCode>{code}"
        f'</c:formatCode><c:ptCount val="2"/>{points}</c:numCache></c:numRef></c:val></c:ser>'
        '<c:axId val="1"/><c:axId val="2"/></c:barChart>'
        '<c:catAx><c:axId val="1"/><c:scaling><c:orientation val="maxMin"/></c:scaling>'
        '<c:axPos val="l"/><c:crossAx val="2"/></c:catAx>'
        f'<c:valAx><c:axId val="2"/><c:axPos val="{pos}"/>{title}<c:crossAx val="1"/></c:valAx>'
        "</c:plotArea></c:chart></c:chartSpace>"
    ).encode()


class _Recorder(QPainter):
    """Keeps where each text was drawn."""

    def __init__(self, image: QImage) -> None:
        super().__init__(image)
        self.texts: dict[str, QRectF] = {}

    def drawText(self, *args: Any) -> Any:  # noqa: N802
        if isinstance(args[0], QRectF):
            self.texts[str(args[-1])] = QRectF(args[0])
        return super().drawText(*args)


def _painted(chart: ChartData) -> dict[str, QRectF]:
    image = QImage(500, 400, QImage.Format.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    painter = _Recorder(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 500, 400))
    painter.end()
    return painter.texts


def test_the_value_axis_is_drawn_above_the_bars(qapp):
    below, above = (_painted(parse_chart_xml(_xml(pos=pos))) for pos in "bt")
    assert below["1000"].top() > below["1"].bottom()
    assert above["1000"].bottom() <= above["1"].top()
    # Its room moves from below the plot to above it; the bars keep their height.
    assert above["1"].height() == pytest.approx(below["1"].height())
    assert above["1000"].x() == pytest.approx(below["1000"].x())


def test_the_title_of_the_axis_is_above_it(qapp):
    title = (
        "<c:title><c:tx><c:rich><a:bodyPr/><a:p><a:r><a:t>Days</a:t></a:r></a:p></c:rich>"
        "</c:tx></c:title>"
    )
    texts = _painted(parse_chart_xml(_xml(pos="t", title=title)))
    assert texts["Days"].bottom() <= texts["1000"].top() + 1
    texts = _painted(parse_chart_xml(_xml(pos="b", title=title)))
    assert texts["Days"].top() >= texts["1000"].top()


def test_the_axis_position_survives_a_save():
    chart = parse_chart_xml(_xml(pos="t"))
    assert chart.ax["v"]["pos"] == "t"
    again = parse_chart_xml(chart_to_xml(ChartData.from_dict(chart.to_dict())).encode())
    assert again.ax["v"]["pos"] == "t"
    # Only bars have a horizontal value axis.
    chart.kind = "col"
    assert '<c:axPos val="t"/>' not in chart_to_xml(chart)
    assert "pos" not in parse_chart_xml(_xml(pos="b")).ax.get("v", {})


def test_an_axis_crossing_at_the_last_category_stays_below():
    crossing = b'<c:crossAx val="1"/><c:crosses val="max"/></c:valAx>'
    xml = _xml(pos="t").replace(b'<c:crossAx val="1"/></c:valAx>', crossing)
    assert crossing in xml
    assert "pos" not in parse_chart_xml(xml).ax.get("v", {})


def _labels(chart: ChartData) -> list[str]:
    series = chart.series[0]
    kinds = [(label_for(chart, series, i) or {}).get("kind") for i in range(2)]
    return [label_text(chart, series, i, series.vals[i], 60.04, kinds[i]) for i in range(2)]


VALUE, PERCENT = _SHOWN.format(v=1, p=0), _SHOWN.format(v=0, p=1)


@pytest.mark.parametrize(
    ("labels", "code", "expected"),
    [
        (VALUE, MONEY, ["$3,750", "$2,336"]),  # as the cells
        (_num_fmt("0.0", 1) + VALUE, MONEY, ["$3,750", "$2,336"]),  # linked to them
        (_num_fmt("0.0", 1) + VALUE, "General", ["3750.0", "2336.4"]),
        (_num_fmt("0.0", 0) + VALUE, MONEY, ["3750.0", "2336.4"]),  # its own
        (_num_fmt("General", 0) + VALUE, MONEY, ["3750", "2336.4"]),
        (VALUE, "General", ["3750", "2336.4"]),
        (PERCENT, MONEY, ["60%", "60%"]),  # the cells' format is not one for percentages
        (_num_fmt("0.0%", 0) + PERCENT, MONEY, ["60.0%", "60.0%"]),
        (
            f'<c:dLbl><c:idx val="1"/>{_num_fmt("0.00", 0)}{VALUE}</c:dLbl>{VALUE}',
            MONEY,
            ["$3,750", "2336.40"],
        ),
    ],
)
def test_data_labels_have_their_number_format(labels, code, expected):
    chart = parse_chart_xml(_xml(labels=labels, code=code))
    assert _labels(chart) == expected
    saved = chart_to_xml(ChartData.from_dict(chart.to_dict()))
    assert _labels(parse_chart_xml(saved.encode())) == expected


def test_the_format_is_written_where_the_schema_has_it():
    labels = _num_fmt("0.0", 0) + "<c:txPr><a:p><a:pPr><a:defRPr sz='900'/></a:pPr></a:p></c:txPr>"
    saved = chart_to_xml(parse_chart_xml(_xml(labels=labels + VALUE)))
    block = re.search(r"<c:dLbls>.*</c:dLbls>", saved).group()
    assert re.findall(r"<c:(numFmt|txPr|showVal)\b", block) == ["numFmt", "txPr", "showVal"]


def test_ledger_shows_the_format_the_cells_have_now():
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.set_cell_value(0, 0, 3750)
    sheet.get_cell(0, 0).format_code = MONEY
    ref = {"custom_series": [{"values": f"={sheet.name}!$A$1:$A$2"}]}

    def shown(labels: str, source: Any = ref) -> str:
        chart = parse_chart_xml(_xml(labels=labels, code='"$"#\\ ##0'))
        return _labels(with_cell_formats(chart, source, wb, sheet))[0]

    assert shown(VALUE) == "$3,750"
    assert shown(_num_fmt("0.0", 0) + VALUE) == "3750.0"
    assert shown(VALUE, None) == "$3 750"
    assert shown(VALUE, {"custom_series": [{"values": "=[0]!names"}]}) == "$3 750"
    sheet.get_cell(0, 0).format_code = "General"
    assert shown(VALUE) == "3750"
