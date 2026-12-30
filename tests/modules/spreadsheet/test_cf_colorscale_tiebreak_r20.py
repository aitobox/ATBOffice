# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Three-colour scales whose thresholds coincide, as Excel 2010 paints them (#1313)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.conditional_format import (
    CFVO,
    CFRule,
    ColorScaleRule,
    ConditionalFormat,
    evaluate_cf_for_cell,
    mix_colors,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel

FIXTURE = Path(__file__).parents[2] / "docs/excel/craft/libreoffice__3c278ca8fc52__tdf155321.xlsx"
SCALE = "//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}colorScale"
RED, YELLOW, GREEN = "#F8696B", "#FFEB84", "#63BE7B"
PERCENTILE = (("min", None), ("percentile", "50"), ("max", None))


def _fills(values: list[float], cfvos=PERCENTILE) -> list[str | None]:
    sheet = SheetDataModel("S")
    for c, value in enumerate(values):
        sheet.set_cell(0, c, CellData(value=value))
    scale = ColorScaleRule(
        cfvos=[CFVO(type=t, val=v) for t, v in cfvos], colors=[RED, YELLOW, GREEN]
    )
    rule = CFRule(type="colorScale", priority=1, color_scale=scale)
    sheet.conditional_formats = [
        ConditionalFormat(ranges=[(0, 0, 0, len(values) - 1)], rules=[rule])
    ]
    results = [evaluate_cf_for_cell(sheet, 0, c) for c in range(len(values))]
    return [r.bg_color if r else None for r in results]


def test_the_sample_is_red_green_green() -> None:
    sheet = read_xlsx(FIXTURE).sheets[0]
    assert [evaluate_cf_for_cell(sheet, 0, c).bg_color for c in range(3)] == [RED, GREEN, GREEN]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([1, 2, 2], [RED, GREEN, GREEN]),
        ([1, 1, 2], [RED, RED, GREEN]),
        ([1, 1, 1], [GREEN, GREEN, GREEN]),
        ([1, 2, 3], [RED, YELLOW, GREEN]),
    ],
)
def test_ends_win_over_the_midpoint(values: list[float], expected: list[str]) -> None:
    assert _fills(values) == expected


def test_values_between_and_beyond_the_thresholds() -> None:
    cfvos = (("num", "0"), ("num", "10"), ("num", "20"))
    assert _fills([-5, 5, 10, 15, 25], cfvos) == [
        RED,
        mix_colors(RED, YELLOW, 0.5),
        YELLOW,
        mix_colors(YELLOW, GREEN, 0.5),
        GREEN,
    ]


def test_thresholds_out_of_order_are_read_as_before() -> None:
    cfvos = (("num", "10"), ("num", "5"), ("num", "0"))
    assert _fills([3, 7], cfvos) == [YELLOW, YELLOW]


def test_the_rule_survives_a_round_trip(tmp_path) -> None:
    out = tmp_path / "out.xlsx"
    write_xlsx(read_xlsx(FIXTURE), out)

    def scales(data: bytes) -> list[bytes]:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            root = etree.fromstring(z.read("xl/worksheets/sheet1.xml"))
        return [
            etree.tostring(child, method="c14n", exclusive=True)
            for scale in root.iterfind("." + SCALE)
            for child in scale
        ]

    assert scales(out.read_bytes()) == scales(FIXTURE.read_bytes()) != []
