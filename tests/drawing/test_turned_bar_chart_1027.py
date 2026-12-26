# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A 3-D bar chart turned in perspective is laid out as Excel 2010 lays it out (#1027).

The expected positions are measured in Excel's own rendering of NoExtDataB1.xlsx.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

BOOK = Path(__file__).parents[1] / "docs" / "excel" / "xlsx" / "openxml-sdk__NoExtDataB1.xlsx"
SIZE = (663, 396)


def _chart_data() -> dict:
    sheet = read_xlsx(BOOK).sheets[0]
    return next(o.chart_data for o in sheet.drawings if o.kind == "chart")


def _render(data: dict) -> QImage:
    image = QImage(*SIZE, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    ChartPainter.paint_chart(painter, ChartData.from_dict(data), QRectF(0, 0, *SIZE))
    painter.end()
    return image


def _dark_rows(image: QImage, x0: int, x1: int, y0: int, y1: int, below: int = 60) -> list[int]:
    return [
        y
        for y in range(y0, y1)
        if any(image.pixelColor(x, y).value() < below for x in range(x0, x1))
    ]


@pytest.fixture
def image(qapp) -> QImage:
    return _render(_chart_data())


def test_the_automatic_title_is_bold_black_and_near_the_top(image) -> None:
    rows = _dark_rows(image, 300, 360, 2, 45)
    assert rows, "the title is not black"
    assert (rows[0] + rows[-1]) / 2 == pytest.approx(23, abs=5)  # Excel: 23
    darkest = min(image.pixelColor(x, y).value() for x in range(300, 360) for y in rows)
    assert darkest == 0


def test_the_plot_box_fills_the_height_excel_gives_it(image) -> None:
    def greyish(x: int, y: int) -> bool:
        c = image.pixelColor(x, y)
        return c.value() < 215 and c.saturation() < 20

    # The gridline of value 30 stands clear of every bar at the right of the box.
    rows = [y for y in range(50, 350) if any(greyish(x, y) for x in range(560, 592))]
    assert rows[0] == pytest.approx(84, abs=5)
    bottom = max(y for y in rows if y < 335)  # the label "30" is below the line
    assert bottom == pytest.approx(328, abs=6)


def test_the_category_axis_is_drawn_with_a_line_between_categories(image) -> None:
    grey = [
        y
        for y in range(62, 262)
        if any(
            image.pixelColor(x, y).value() < 150 and image.pixelColor(x, y).saturation() < 20
            for x in range(80, 112)
        )
    ]
    assert len(grey) > 190  # an unbroken axis


def test_charts_with_right_angle_axes_keep_their_layout(qapp) -> None:
    data = _chart_data()
    data["view3D"] = {**data["view3D"], "rAngAx": True}
    rows = _dark_rows(_render(data), 300, 360, 2, 60)
    assert (rows[0] + rows[-1]) / 2 > 27  # the usual padding above the title


def test_a_title_with_a_colour_of_its_own_or_on_a_dark_chart_keeps_it(qapp) -> None:
    data = _chart_data()
    dark = {**data, "bg": {"c": "#202020"}}
    image = _render(dark)
    brightest = max(image.pixelColor(x, y).value() for x in range(300, 360) for y in range(8, 40))
    assert brightest > 200
