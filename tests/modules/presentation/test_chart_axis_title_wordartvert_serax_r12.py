# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Axis titles of stacked letters, and titles of the depth axis of 3-D charts (#1129)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.axis_titles import _stacked_columns, draw_axis_titles
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.spreadsheet.commands.chart_templates import with_look
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__c67cf6f6055c__Axis_Title-O12-XL-ChartProperties.xlsx"
)
AREA = QRectF(0, 0, 400, 260)


@pytest.fixture(scope="module")
def charts() -> list[ChartData]:
    drawings = read_xlsx(FIXTURE).sheets[0].drawings
    return [ChartData.from_dict(d.chart_data) for d in drawings if d.kind == "chart"]


def _drawn(chart: ChartData, area: QRectF = AREA) -> tuple[QRectF, QImage]:
    image = QImage(400, 260, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    rest = draw_axis_titles(painter, chart, area, "#000000")
    painter.end()
    return rest, image


def _ink(image: QImage, box: QRectF) -> tuple[int, int, int, int] | None:
    """Bounds (left, top, right, bottom) of what is drawn inside ``box``."""
    rect = box.toAlignedRect().intersected(image.rect())
    dark = [
        (x, y)
        for x in range(rect.left(), rect.right() + 1)
        for y in range(rect.top(), rect.bottom() + 1)
        if QColor(image.pixel(x, y)).lightness() < 128
    ]
    if not dark:
        return None
    xs, ys = [x for x, _ in dark], [y for _, y in dark]
    return min(xs), min(ys), max(xs), max(ys)


def test_titles_are_read(charts: list[ChartData]) -> None:
    rotated, stacked, flat = charts[:3]
    assert rotated.ax["s"]["title"] == "Rotated Title"
    assert not {"flat", "vert"} & set(rotated.ax["s"]["titleTx"])
    assert stacked.ax["v"]["title"] == "Vertical Title"
    assert stacked.ax["v"]["titleTx"]["vert"] == "wordArtVert"
    assert stacked.ax["s"]["titleTx"]["vert"] == "wordArtVert"
    assert flat.ax["s"]["titleTx"]["flat"] is True


def test_the_letters_stand_below_each_other(qapp, charts: list[ChartData]) -> None:
    rest, image = _drawn(charts[1])
    ink = _ink(image, QRectF(0, 0, rest.left(), rest.bottom()))
    assert ink is not None
    left, top, right, bottom = ink
    assert bottom - top > 3 * (right - left)
    assert rest.left() < 60  # "Vertical Title" in a row is wider


def test_the_depth_title_stands_at_the_right_of_the_plot(qapp, charts: list[ChartData]) -> None:
    for chart in charts[:3]:
        rest, image = _drawn(chart)
        assert rest.right() < AREA.right() - 5
        ink = _ink(image, QRectF(rest.right() + 1, 0, AREA.right() - rest.right(), 260))
        assert ink is not None
        assert ink[2] < AREA.right()
        assert (ink[1] + ink[3]) / 2 > rest.center().y()  # next to the floor


def test_a_deleted_depth_axis_has_no_title(qapp, charts: list[ChartData]) -> None:
    chart = ChartData.from_dict(charts[0].to_dict())
    chart.ax["s"]["delete"] = True
    rest, _ = _drawn(chart)
    assert rest.right() == AREA.right()


def test_the_plot_comes_before_the_depth_title(qapp, charts: list[ChartData]) -> None:
    narrow = QRectF(0, 0, 90, 120)
    rest, _ = _drawn(charts[2], narrow)
    assert rest.right() == narrow.right()


@pytest.mark.parametrize("index", range(3))
def test_titles_survive_a_rewrite_of_the_chart(charts: list[ChartData], index: int) -> None:
    chart = charts[index]
    again = parse_chart_xml(chart_to_xml(chart))
    for key in ("c", "v", "s"):
        before, after = chart.ax[key], again.ax[key]
        assert after["title"] == before["title"]
        for name in ("flat", "vert"):
            assert after["titleTx"].get(name) == before["titleTx"].get(name)


def test_stacked_columns_break_between_words() -> None:
    assert _stacked_columns("Vertical Title", 14) == ["Vertical Title"]
    assert _stacked_columns("Vertical Title", 13) == ["Vertical", "Title"]
    assert _stacked_columns("Vertical", 3) == ["Ver", "tic", "al"]
    assert _stacked_columns("a\nb", 9) == ["a", "b"]


def test_a_template_does_not_bring_its_depth_title(charts: list[ChartData]) -> None:
    template, other = charts[0].to_dict(), charts[1].to_dict()
    assert with_look(other, template)["ax"]["s"]["title"] == other["ax"]["s"]["title"]
    del other["ax"]["s"]
    assert "title" not in with_look(other, template)["ax"]["s"]
