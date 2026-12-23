# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Blank cells, empty text and date criteria behave as in Excel (#843, #844, #849)."""

from __future__ import annotations

import datetime
from typing import Any

import pytest

from atboffice.modules.spreadsheet.calc import coercion
from atboffice.modules.spreadsheet.calc.context import EvalContext
from atboffice.modules.spreadsheet.calc.errors import DIV0, VALUE
from atboffice.modules.spreadsheet.calc.evaluator import evaluate
from atboffice.modules.spreadsheet.models import typed_input
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.templates import build_ledger_template


def _workbook() -> WorkbookModel:
    """A1 is empty, C1 holds ="" , D1 is 0 and E1 is 42 (r2_formula_matrix.xlsx)."""
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.ensure_cell(0, 2).formula = '""'
    sheet.set_cell_value(0, 3, 0)
    sheet.set_cell_value(0, 4, 42)
    wb.recalculate()
    return wb


def _eval(formula: str, wb: WorkbookModel) -> Any:
    return evaluate(formula, EvalContext(workbook=wb, current_sheet=wb.sheets[0].name))


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ('A1=""', True),
        ('A1<>""', False),
        ("A1=0", True),
        ("A1<>0", False),
        ("A1>-1", True),
        ("A1<1", True),
        ("A1=FALSE", True),
        ("A1=TRUE", False),
        ("A1<TRUE", True),
        ('A1<"a"', True),
        ("A1=B1", True),
        ('IF(A1="","BLANK","NOT_BLANK")', "BLANK"),
        ('IF(OR(A1="",B1=""),"BLANK",B1-TODAY())', "BLANK"),
        ("A1+0", 0),
        ('A1&""', ""),
        ("ISBLANK(A1)", True),
        ("LEN(A1)", 0),
        ('C1=""', True),
        ("C1=0", False),
        ("C1>-1", True),
        ("ISBLANK(C1)", False),
        ('ISBLANK("")', False),
        ("C1+1", VALUE),
        ('1*""', VALUE),
        ("-C1", VALUE),
        ("+C1", ""),
        ("+A1", 0),
        ("-A1", 0),
        ('IF(C1="","EMPTY_STR","OTHER")', "EMPTY_STR"),
        ('IF(A1=C1,"EQ","NE")', "EQ"),
        ('D1=""', False),
        ('IF(D1=0,"ZERO","NZ")', "ZERO"),
        ("SUM(A10:A15)", 0),
        ("SUM(C1,E1)", 42),
        ("SUM(C1:E1)", 42),
        ("AVERAGE(A10:A15)", DIV0),
        ('SUMPRODUCT((A1:E1="")*1)', 3),
    ],
)
def test_blank_and_empty_text(formula: str, expected: Any) -> None:
    result = _eval(formula, _workbook())
    assert result == expected
    assert isinstance(result, bool) == isinstance(expected, bool)


def test_lookup_does_not_match_an_empty_cell_with_zero_or_false() -> None:
    wb = _workbook()
    assert _eval("XLOOKUP(0,A1:E1,A1:E1,-1)", wb) == 0
    assert _eval("XLOOKUP(FALSE,A1:E1,A1:E1,-1)", wb) == -1


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("50%", 0.5),
        ("E1*10%", 4.2),
        ("(1+1)%", 0.02),
        ("SUMPRODUCT(--(C1:E1=42))", 1),
        ("SUM(-D1:E1)", -42),
        ('""%', VALUE),
        ("SUM(-E:E)", -42),
    ],
)
def test_percent_and_sign_operators(formula: str, expected: Any) -> None:
    assert _eval(formula, _workbook()) == expected


# Formula cells that show nothing because their row has no data yet (issue #843).
@pytest.mark.parametrize(
    ("template", "blank"), [("tasks", 97), ("shopping", 32), ("expense", 24), ("invoice", 9)]
)
def test_template_rows_without_data_stay_blank(template: str, blank: int) -> None:
    cells = [c for s in build_ledger_template(template).sheets for c in s.cells.values()]
    assert sum(1 for c in cells if c.formula and c.value == "") == blank


def _dated_workbook() -> WorkbookModel:
    """Two amounts dated 2018-01-02 and 2018-02-03, one with a text date."""
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    for r, (day, amount) in enumerate(
        [(datetime.date(2018, 1, 2), 5), (datetime.date(2018, 2, 3), 8)]
    ):
        sheet.set_cell_value(r, 0, coercion.date_to_serial(day.year, day.month, day.day))
        sheet.set_cell_value(r, 1, amount)
    sheet.set_cell_value(2, 0, "2018/1/2")
    sheet.set_cell_value(2, 1, 100)
    return wb


def _pretend_today(monkeypatch: pytest.MonkeyPatch, year: int) -> None:
    class Date(datetime.date):
        @classmethod
        def today(cls) -> datetime.date:
            return datetime.date(year, 6, 1)

    fake = type("fake_datetime", (), {"date": Date})
    monkeypatch.setattr(typed_input, "datetime", fake)


def test_sumifs_date_criterion_without_a_year_is_in_the_current_year(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5ba20cb53b837.xlsx: its 2018 rows were summed in 2018 and give 0 in later years."""
    wb = _dated_workbook()
    january = 'SUMIFS(B1:B3,A1:A3,">=01-01",A1:A3,"<=01-31")'
    _pretend_today(monkeypatch, 2018)
    assert _eval(january, wb) == 5
    _pretend_today(monkeypatch, 2026)
    assert _eval(january, wb) == 0


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ('SUMIFS(B1:B3,A1:A3,">=2018-01-01",A1:A3,"<=2018-01-31")', 5),
        ('SUMIF(A1:A3,">2018/1/2",B1:B3)', 8),
        ('COUNTIF(A1:A3,"2018-01-02")', 2),  # the text date counts for "=" (Excel)
        ('COUNTIF(A1:A3,"<>2018-01-02")', 1),
        ('MAXIFS(B1:B3,A1:A3,"<2018-02-01")', 5),
        ('COUNTIF(A1:A3,">=abc")', 0),
    ],
)
def test_criteria_read_dates(formula: str, expected: Any) -> None:
    assert _eval(formula, _dated_workbook()) == expected


def test_criteria_dates_follow_the_1904_system() -> None:
    match = coercion.build_criteria_matcher("=2018-01-02", EvalContext(date1904=True))
    assert match(coercion.date_to_serial(2018, 1, 2, date1904=True))


# ------------------------------------------------- empty criterion cells (#876)


def _criteria_book() -> WorkbookModel:
    """A1:A5 hold 0, 7, nothing, ="" and "x"; B1:B5 hold 1..5; C1 is empty."""
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.set_cell_value(0, 0, 0)
    sheet.set_cell_value(1, 0, 7)
    sheet.ensure_cell(3, 0).formula = '""'
    sheet.set_cell_value(4, 0, "x")
    for r in range(5):
        sheet.set_cell_value(r, 1, r + 1)
    wb.recalculate()
    return wb


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("COUNTIF(A1:A5,C1)", 1),  # finds the 0, not the blanks
        ("COUNTIF($A:$A,C1)", 1),
        ("COUNTIFS(A1:A5,C1)", 1),
        ("COUNTIFS($A:$A,C1,$B:$B,1)", 1),
        ("SUMIF(A1:A5,C1,B1:B5)", 1),
        ("SUMIFS($B:$B,$A:$A,C1)", 1),
        ("AVERAGEIF(A1:A5,C1,B1:B5)", 1),
        ("AVERAGEIFS(B1:B5,A1:A5,C1)", 1),
        ("COUNTIF(D:D,C1)", 0),
        ('COUNTIF(A1:A5,"")', 2),  # text criteria still find blanks
        ('COUNTIF(A1:A5,"=")', 2),
        ('COUNTIF($A:$A,"")', 1048576 - 3),
        ("COUNTIF(A1:A5,A4)", 2),  # a cell holding ="" is empty text, not a blank
    ],
)
def test_empty_criterion_cell_means_zero(formula: str, expected: Any) -> None:
    assert _eval(formula, _criteria_book()) == expected


def test_whole_column_rule_with_an_empty_criterion_does_not_fire() -> None:
    """The rule of 5ba20cb53b837.xlsx: ``COUNTIF($C:$C,$C6)>1`` with C6 empty."""
    wb = _criteria_book()
    assert _eval("COUNTIF($C:$C,$C6)>1", wb) is False
