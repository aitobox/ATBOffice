# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Charts of Strict OOXML workbooks show their own data (#1112)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.modules.presentation.chart.io import parse_chart_xml
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.tools.chart_builder import source_from_chart_xml
from atboffice.vfs.strict_ooxml import part_to_transitional, to_transitional

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/excel/craft/openxml-sdk__c70d208d6cbe__3D_Bar-O12-XL-Charts.xlsx"
)
CHARTS = [f"xl/charts/chart{i}.xml" for i in (1, 2, 3)]


def _part(path: Path, name: str) -> bytes:
    with zipfile.ZipFile(path) as package:
        return package.read(name)


def test_charts_of_the_workbook_hold_its_numbers() -> None:
    charts = [d.chart_data for d in read_xlsx(FIXTURE).sheets[0].drawings if d.kind == "chart"]
    assert len(charts) == 3
    for chart in charts:
        assert [s["vals"] for s in chart["series"]] == [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
        assert chart["kind"].startswith("bar")
        assert chart["view3D"]
        assert "East" not in str(chart)
        # The chart follows its cells, as one in a Transitional workbook does.
        refs = [s["values"].replace("$", "") for s in chart["source"]["custom_series"]]
        assert [ref.split("!")[1][0] for ref in refs] == ["A", "B"]


@pytest.mark.parametrize("part", CHARTS)
@pytest.mark.parametrize("as_text", [False, True])
def test_strict_and_transitional_xml_read_the_same(part: str, as_text: bool) -> None:
    strict = _part(FIXTURE, part)
    plain = to_transitional(strict)
    assert plain != strict
    if as_text:
        read = [parse_chart_xml(x.decode("utf-8-sig")) for x in (strict, plain)]
    else:
        read = [parse_chart_xml(x) for x in (strict, plain)]
    assert read[0].to_dict() == read[1].to_dict()
    kind = read[0].kind
    assert source_from_chart_xml(strict, kind) == source_from_chart_xml(plain, kind) is not None


def test_the_number_format_of_an_axis_is_no_percentage() -> None:
    strict = _part(FIXTURE, "xl/charts/chart3.xml")
    assert b'formatCode="0%"' in strict
    assert parse_chart_xml(strict).ax["v"]["fmt"] == "0%"


def test_strict_percentages_become_numbers() -> None:
    strict = _part(FIXTURE, CHARTS[0]).replace(b'gapWidth val="150"', b'gapWidth val="75%"')
    number = _part(FIXTURE, CHARTS[0]).replace(b'gapWidth val="150"', b'gapWidth val="75"')
    assert parse_chart_xml(strict).to_dict() == parse_chart_xml(number).to_dict()
    assert parse_chart_xml(strict).to_dict() != parse_chart_xml(_part(FIXTURE, CHARTS[0])).to_dict()


def test_transitional_parts_are_left_as_they_are() -> None:
    data = b'<a xmlns="http://schemas.openxmlformats.org/drawingml/2006/chart" v="5%"/>'
    assert part_to_transitional(data) is data


@pytest.mark.parametrize("cell", [(9, 9), (0, 0)])
def test_editing_a_cell_keeps_the_strict_charts(tmp_path: Path, cell: tuple[int, int]) -> None:
    wb = read_xlsx(FIXTURE)
    wb.sheets[0].set_cell_value(*cell, 42)
    out = tmp_path / "out.xlsx"
    write_xlsx(wb, out)
    with zipfile.ZipFile(FIXTURE) as before, zipfile.ZipFile(out) as after:
        assert set(before.namelist()) <= set(after.namelist())
    if cell == (9, 9):
        for part in CHARTS:
            assert _part(out, part) == _part(FIXTURE, part)
    for part in CHARTS:
        assert b"schemas.openxmlformats.org/drawingml" not in _part(out, part)
    again = read_xlsx(out)
    assert again.sheets[0].get_cell(*cell).value == 42
    assert [len(d.chart_data["series"]) for d in again.sheets[0].drawings] == [2, 2, 2]
