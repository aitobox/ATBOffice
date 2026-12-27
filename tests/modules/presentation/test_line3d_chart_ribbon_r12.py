# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The series of a 3-D line chart show although their ribbons have no outline (#1128)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import NS_A, NS_C, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

FIXTURE = (
    Path(__file__).parents[2] / "docs/excel/craft/poi__880073bc86bc__LIBRE_OFFICE-128382-0.xlsx"
)
SOLID = '<a:solidFill><a:srgbClr val="FF0000"/></a:solidFill>'
NO_LINE = "<a:ln><a:noFill/></a:ln>"


def _chart(tag: str, look: str) -> ChartData:
    points = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate((1, 3, 2)))
    return parse_chart_xml(
        f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart><c:plotArea>'
        f'<c:{tag}><c:grouping val="standard"/><c:ser><c:idx val="0"/><c:order val="0"/>'
        f'<c:spPr>{look}</c:spPr><c:marker><c:symbol val="none"/></c:marker>'
        f"<c:val><c:numLit>{points}</c:numLit></c:val></c:ser></c:{tag}>"
        "</c:plotArea></c:chart></c:chartSpace>"
    )


def _shows(chart: ChartData, colors: list[str]) -> list[bool]:
    """Whether each of ``colors`` is somewhere in the painted chart."""
    image = QImage(480, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 480, 300))
    painter.end()
    seen = {image.pixel(x, y) & 0xFFFFFF for x in range(480) for y in range(300)}
    return [int(color.lstrip("#"), 16) in seen for color in colors]


def test_every_series_of_the_workbook_is_drawn(qapp) -> None:
    drawings = read_xlsx(FIXTURE).sheets[0].drawings
    data = next(
        d.chart_data
        for d in drawings
        if d.kind == "chart" and d.chart_data["title"] == "Example of 3D Line chart"
    )
    chart = ChartData.from_dict(data)
    colors = [s.color for s in chart.series]
    assert len(set(colors)) == 4
    assert all((s.line or {}).get("type") != "none" for s in chart.series)
    assert _shows(chart, colors) == [True] * 4


@pytest.mark.parametrize("look", [SOLID + NO_LINE, NO_LINE])
def test_a_ribbon_without_an_outline_is_drawn(qapp, look: str) -> None:
    chart = _chart("line3DChart", look)
    assert chart.series[0].line is None


@pytest.mark.parametrize(
    ("tag", "look"),
    [
        ("lineChart", SOLID + NO_LINE),
        ("lineChart", NO_LINE),
        ("line3DChart", "<a:noFill/>" + NO_LINE),
    ],
)
def test_lines_switched_off_stay_hidden(qapp, tag: str, look: str) -> None:
    chart = _chart(tag, look)
    assert chart.series[0].line == {"type": "none"}
    chart.series[0].color = "#FF0000"
    assert _shows(chart, ["#FF0000"]) == [False]
