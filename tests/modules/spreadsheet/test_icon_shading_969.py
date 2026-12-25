# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Icon sets shaded as in Excel 2010 and the label interval of 3-D bars (#969)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.chart.painter import _row_label_step
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.views.cf_icons import draw_icon

CHART_BOOK = Path(__file__).parents[2] / "docs/excel/xlsx/openxml-sdk__NoExtDataB1.xlsx"


def _icon(set_name: str, index: int) -> QImage:
    image = QImage(16, 16, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    draw_icon(painter, set_name, index, 0, 0, 16)
    painter.end()
    return image


def test_red_light_has_the_shades_of_excel(qapp) -> None:
    image = _icon("3TrafficLights1", 0)
    # Read off the Excel 2010 capture of NoExtDataB1.xlsx
    for (x, y), expected in {
        (5, 5): (0xF7, 0xA0, 0xA0),
        (8, 8): (0xF5, 0x85, 0x88),
        (11, 11): (0xF3, 0x63, 0x66),
    }.items():
        color = image.pixelColor(x, y)
        got = (color.red(), color.green(), color.blue())
        assert all(abs(a - b) <= 16 for a, b in zip(got, expected, strict=True)), (x, y, got)


@pytest.mark.parametrize(
    ("set_name", "bands"), [("3TrafficLights1", 3), ("4TrafficLights", 4), ("4RedToBlack", 4)]
)
def test_every_band_has_its_own_colour_and_is_shaded(qapp, set_name: str, bands: int) -> None:
    centres = set()
    for index in range(bands):
        image = _icon(set_name, index)
        centres.add(image.pixelColor(8, 8).name())
        assert image.pixelColor(5, 5).lightness() > image.pixelColor(11, 11).lightness()
    assert len(centres) == bands


def test_icon_thresholds_are_percentiles_of_the_column() -> None:
    sheet = read_xlsx(CHART_BOOK.read_bytes()).sheets[0]
    formats = [cf for cf in sheet.conditional_formats if cf.ranges == [(0, 3, 186, 3)]]
    assert len(formats) == 1
    rule = formats[0].rules[0]
    assert [(v.type, float(v.val)) for v in rule.icon_set.cfvos] == [
        ("percentile", 0.0),
        ("percentile", 33.0),
        ("percentile", 67.0),
    ]


def test_labels_of_3d_bars_keep_their_distance() -> None:
    assert _row_label_step(16.0, 8.1) == 3  # NoExtDataB1.xlsx: 1, 4, 7 ... 22
    assert _row_label_step(12.0, 14.0) == 1
    assert _row_label_step(16.0, 12.0) == 2
