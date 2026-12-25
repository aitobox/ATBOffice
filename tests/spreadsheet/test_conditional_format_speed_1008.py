# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Rules for whole columns look at the cells there are, once for each paint (#1008)."""

from __future__ import annotations

import pytest

from atboffice.modules.spreadsheet.models import conditional_format as cf
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView

_COLUMN = (0, 0, 1_048_575, 0)
_VALUES = [5, 1, 9, 9, "text", 3, -2, 7]


def _rules() -> list[cf.CFRule]:
    kinds = cf.CFRuleType
    marks = [cf.CFVO("percent", 0), cf.CFVO("percent", 33), cf.CFVO("percentile", 67)]
    scale = cf.ColorScaleRule([cf.CFVO("min"), cf.CFVO("max")], ["#000000", "#FFFFFF"])
    bar = cf.DataBarRule([cf.CFVO("min"), cf.CFVO("max")])
    return [
        cf.CFRule(type=kinds.COLOR_SCALE.value, color_scale=scale),
        cf.CFRule(type=kinds.DATA_BAR.value, data_bar=bar),
        cf.CFRule(type=kinds.ICON_SET.value, icon_set=cf.IconSetRule(cfvos=marks)),
        cf.CFRule(type=kinds.DUPLICATE_VALUES.value, bold=True),
        cf.CFRule(type=kinds.UNIQUE_VALUES.value, bold=True),
        cf.CFRule(type=kinds.TOP10.value, rank=2, bold=True),
        cf.CFRule(type=kinds.TOP10.value, rank=2, bottom=True, bold=True),
        cf.CFRule(type=kinds.TOP10.value, rank=50, percent=True, bold=True),
        cf.CFRule(type=kinds.ABOVE_AVERAGE.value, bold=True),
        cf.CFRule(type=kinds.ABOVE_AVERAGE.value, above_average=False, std_dev=1, bold=True),
        cf.CFRule(type=kinds.CELL_IS.value, operator="greaterThan", formula=["4"], bold=True),
    ]


def _sheet(area: tuple[int, int, int, int], rule: cf.CFRule) -> SheetDataModel:
    sheet = SheetDataModel()
    for row, value in enumerate(_VALUES):
        sheet.set_cell_value(row, 0, value)
    sheet.set_cell_value(0, 1, 1000)  # beside the range
    sheet.add_conditional_format(cf.ConditionalFormat(ranges=[area], rules=[rule]))
    return sheet


@pytest.mark.parametrize("rule", _rules(), ids=lambda r: f"{r.type}-{r.rank}-{r.bottom}")
def test_a_whole_column_gives_the_same_as_its_used_part(rule: cf.CFRule) -> None:
    whole, used = _sheet(_COLUMN, rule), _sheet((0, 0, len(_VALUES) - 1, 0), rule)
    shared = cf.RangeStats(whole)
    results = [cf.evaluate_cf_for_cell(used, r, 0) for r in range(len(_VALUES))]
    assert any(results)
    assert [cf.evaluate_cf_for_cell(whole, r, 0) for r in range(len(_VALUES))] == results
    assert [cf.evaluate_cf_for_cell(whole, r, 0, shared) for r in range(len(_VALUES))] == results


def test_top_and_bottom_ranks() -> None:
    top, bottom = (_sheet(_COLUMN, rule) for rule in _rules()[5:7])
    found = [
        [_VALUES[r] for r in range(len(_VALUES)) if cf.evaluate_cf_for_cell(sheet, r, 0)]
        for sheet in (top, bottom)
    ]
    assert found == [[9, 9], [1, -2]]


def test_painting_reads_the_range_once(qtbot, monkeypatch) -> None:
    calls: list[int] = []
    original = cf._get_range_values

    def counted(sheet, ranges, nums_only=False):
        values = original(sheet, ranges, nums_only)
        calls.append(len(values))
        return values

    monkeypatch.setattr(cf, "_get_range_values", counted)
    workbook = WorkbookModel([_sheet(_COLUMN, _rules()[0])])
    view = SpreadsheetView()
    qtbot.addWidget(view)
    view.workbook = workbook
    view.resize(800, 600)
    calls.clear()
    view.grid.grab()
    panes = len(calls)
    assert 1 <= panes <= 4  # one for each pane, not for each cell
    assert view.grid._cf_stats is None

    # An edit shows in the next paint: nothing is kept between two.
    calls.clear()
    workbook.sheets[0].set_cell_value(20, 0, 50)
    view.grid.grab()
    assert max(calls) == len(_VALUES)
