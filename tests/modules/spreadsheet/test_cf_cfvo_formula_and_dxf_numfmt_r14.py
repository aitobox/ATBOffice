# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Limits of a rule given by a formula, and number formats a rule sets (#1184)."""

from __future__ import annotations

import re
import zipfile
from io import BytesIO

import pytest

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import conditional_format as cfm
from atboffice.modules.spreadsheet.models.conditional_format import (
    CFVO,
    CFRule,
    ColorScaleRule,
    ConditionalFormat,
    DataBarRule,
    IconSetRule,
    RangeStats,
    evaluate_cf_for_cell,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView


def _workbook(rule: CFRule, ranges=((0, 0, 3, 0),)) -> WorkbookModel:
    """A1:A4 hold 10, 20, 30 and 40 under ``rule``; the name Limit is C1*2, which is 80."""
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    for r in range(4):
        sheet.set_cell_value(r, 0, 10 * (r + 1))
    sheet.set_cell_value(0, 2, 40)
    wb.extra["defined_names"] = (
        f'<definedNames><definedName name="Limit">{sheet.name}!$C$1*2</definedName></definedNames>'
    )
    sheet.add_conditional_format(
        ConditionalFormat(sqref="A1:A4", ranges=list(ranges), rules=[rule])
    )
    return wb


def _bar(high: str) -> CFRule:
    bar = DataBarRule(cfvos=[CFVO("num", "0"), CFVO("num", high)], min_len=0.0, max_len=1.0)
    return CFRule(type="dataBar", data_bar=bar)


@pytest.mark.parametrize(
    ("high", "width"), [("Limit", 0.25), ("$C$1", 0.5), ("$C$1+10", 0.4), ("50", 0.4)]
)
def test_data_bar_limits_are_evaluated(high, width):
    wb = _workbook(_bar(high))
    sheet = wb.sheets[0]
    result = evaluate_cf_for_cell(sheet, 1, 0, RangeStats(sheet, wb))
    assert result.data_bar["frac"] == pytest.approx(width)


def test_colour_scales_and_icons_take_names_too():
    scale = ColorScaleRule([CFVO("num", "0"), CFVO("num", "Limit")], ["#000000", "#FFFFFF"])
    wb = _workbook(CFRule(type="colorScale", color_scale=scale))
    sheet = wb.sheets[0]
    assert evaluate_cf_for_cell(sheet, 3, 0, RangeStats(sheet, wb)).bg_color == "#808080"

    icons = IconSetRule(cfvos=[CFVO("percent", 0), CFVO("num", "$C$1/2"), CFVO("num", "Limit")])
    wb = _workbook(CFRule(type="iconSet", icon_set=icons))
    sheet = wb.sheets[0]
    stats = RangeStats(sheet, wb)
    found = [evaluate_cf_for_cell(sheet, r, 0, stats).icon["i"] for r in range(4)]
    assert found == [0, 1, 1, 1]


def test_a_limit_is_evaluated_once_per_pass(monkeypatch):
    calls = []
    monkeypatch.setattr(
        cfm, "eval_at", lambda *a, real=cfm.eval_at, **k: calls.append(a) or real(*a, **k)
    )
    wb = _workbook(_bar("Limit"))
    sheet = wb.sheets[0]
    stats = RangeStats(sheet, wb)
    for r in range(4):
        evaluate_cf_for_cell(sheet, r, 0, stats)
    assert len(calls) == 1


def _painted_formats(view: SpreadsheetView, monkeypatch) -> dict[object, str]:
    """The text the grid shows for each cell value."""
    shown = {}
    real = view.grid._format_cell_for_paint

    def record(cell, value, *rest):
        result = real(cell, value, *rest)
        shown[value] = result.text
        return result

    monkeypatch.setattr(view.grid, "_format_cell_for_paint", record)
    view.grid.viewport().grab()
    return shown


def test_the_number_format_of_a_rule_is_shown(qtbot, monkeypatch):
    rule = CFRule(type="expression", formula=["$C$1=40"], number_format="0.0")
    later = CFRule(type="expression", formula=["A1>0"], number_format="0%", priority=2)
    wb = _workbook(rule)
    sheet = wb.sheets[0]
    sheet.conditional_formats[0].rules.append(later)
    sheet.set_cell_value(0, 0, 70.52)
    sheet.get_cell(0, 0).format_code = "0"
    view = SpreadsheetView(workbook=wb)
    qtbot.addWidget(view)
    view.resize(600, 400)
    view.show()
    assert _painted_formats(view, monkeypatch)[70.52] == "70.5"
    sheet.set_cell_value(0, 2, 41)
    assert _painted_formats(view, monkeypatch)[70.52] == "7052%"
    sheet.conditional_formats.clear()
    assert _painted_formats(view, monkeypatch)[70.52] == "71"


def test_number_formats_and_formula_limits_survive_a_save():
    rule = CFRule(
        type="expression", formula=["A1>0"], bold=True, bg_color="#FF0000", number_format='0.0"<x>"'
    )
    wb = _workbook(rule)
    bar = _bar('IF($C$1<5,"a",Limit)')
    wb.sheets[0].conditional_formats[0].rules.append(bar)
    data = write_xlsx(wb)
    with zipfile.ZipFile(BytesIO(data)) as package:
        dxf = re.search(r"<dxf>.*?</dxf>", package.read("xl/styles.xml").decode()).group()
    # CT_Dxf is a sequence: font, numFmt, fill.
    assert [m for m in re.findall(r"<(font|numFmt|fill)\b", dxf)] == ["font", "numFmt", "fill"]

    again = read_xlsx(data)
    first, second = again.sheets[0].conditional_formats[0].rules
    assert first.number_format == '0.0"<x>"'
    assert second.data_bar.cfvos[1].val == 'IF($C$1<5,"a",Limit)'

    # Another edit and save keeps it as well.
    again.sheets[0].set_cell_value(9, 9, 1)
    third = read_xlsx(write_xlsx(again, None, data))
    assert third.sheets[0].conditional_formats[0].rules[0].number_format == '0.0"<x>"'
