# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lines over columns: their markers, their value axis, and how the sheet opens (#1083)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.presentation.chart.renderers import combo, line_area
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel, SheetViewState
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/poi__cbc221851f0e__57362.xlsx"


@pytest.fixture
def chart(qapp) -> ChartData:
    return ChartData.from_dict(read_xlsx(FIXTURE).sheets[0].drawings[0].chart_data)


def _render(chart: ChartData) -> QImage:
    image = QImage(480, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, chart, QRectF(0, 0, 480, 300))
    painter.end()
    return image


@pytest.mark.parametrize(
    ("marker", "expected"),
    [({"sym": "none"}, []), ({"sym": "diamond"}, ["diamond"] * 2), (None, ["circle"] * 2)],
)
def test_marker_of_the_line(chart, monkeypatch, marker, expected) -> None:
    drawn: list[str] = []
    monkeypatch.setattr(line_area, "draw_marker", lambda _p, sym, *_a, **_k: drawn.append(sym))
    assert chart.series[1].marker == {"sym": "none"}
    chart.series[1].marker = marker
    _render(chart)
    assert drawn == expected


def test_secondary_axis_labels_every_major_unit(chart, monkeypatch) -> None:
    labels: list[str] = []
    real = combo.value_text

    def spy(value: float, axis, **kwargs) -> str:
        labels.append(real(value, axis, **kwargs))
        return labels[-1]

    monkeypatch.setattr(combo, "value_text", spy)
    _render(chart)
    assert labels == ["0", "2", "4", "6", "8", "10", "12", "14"]


def test_hidden_secondary_axis_has_no_labels(chart, monkeypatch) -> None:
    chart.ax["v2"] = {"delete": True}
    monkeypatch.setattr(combo, "value_text", lambda *_a, **_k: pytest.fail("labelled"))
    _render(chart)
    assert combo.secondary_axis_width(chart) == 0.0
    assert parse_chart_xml(chart_to_xml(chart)).ax["v2"] == {"delete": True}


def test_line_keeps_marker_colour_and_width_when_written(chart) -> None:
    line = parse_chart_xml(chart_to_xml(chart)).series[1]
    assert line.secondary and line.plot_kind() == "line"
    assert line.marker == {"sym": "none"}
    assert line.color == chart.series[1].color
    assert line.line == {"type": "solid", "w": 3.0}


def _open(qtbot, sheet, width: int, height: int) -> GridViewport:
    grid = GridViewport(model=sheet)
    qtbot.addWidget(grid)
    grid.resize(width, height)
    grid.show()
    qtbot.waitExposed(grid)
    grid.grab()
    return grid


def test_sheet_without_saved_origin_opens_at_column_a(qtbot) -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    grid = _open(qtbot, sheet, 900, 700)  # Q24 is right of the window
    assert grid.horizontalScrollBar().value() == 0
    assert grid.verticalScrollBar().value() == 0
    assert sheet.view_state.active_cell == "Q24"


def test_saved_origin_is_kept(qtbot) -> None:
    sheet = SheetDataModel()
    sheet.view_state = SheetViewState(active_cell="Q24", sqref="Q24", top_left_cell="C5")
    grid = _open(qtbot, sheet, 900, 700)
    assert grid.horizontalScrollBar().value() == sheet.geometry.col_pos(2)
    assert grid.verticalScrollBar().value() == sheet.geometry.row_pos(4)
