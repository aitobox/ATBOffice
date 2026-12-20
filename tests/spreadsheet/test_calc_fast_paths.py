# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The calculation engine's fast paths give exactly what the plain paths give."""

from __future__ import annotations

import random

import pytest

from atboffice.modules.spreadsheet.calc import functions
from atboffice.modules.spreadsheet.calc.context import EvalContext, Ref
from atboffice.modules.spreadsheet.calc.dag import CellRange, DependencyGraph
from atboffice.modules.spreadsheet.calc.parser import ParseError, parse, parse_cached, to_text
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

# Whole-column and large-range formulas over a sheet with gaps, blanks, text,
# booleans and an error far down the column.
_RANGE_FORMULAS = [
    "=SUM(A:A)",
    "=SUM(A:B)",
    "=AVERAGE(A:A)",
    "=MIN(A:A)",
    "=MAX(A1:A9000)",
    "=COUNT(A:C)",
    "=COUNTA(A:C)",
    "=COUNTBLANK(B:B)",
    "=COUNTBLANK(A1:A8000)",
    '=COUNTIF(B:B,"x")',
    '=COUNTIF(B:B,"")',
    '=COUNTIF(B:B,"<>x")',
    "=COUNTIF(A:A,1)",
    '=COUNTIF(A:A,">2")',
    '=COUNTIF(C:C,"#N/A")',
    '=SUMIF(B:B,"x",A:A)',
    '=SUMIF(B:B,"",A:A)',
    '=SUMIF(B:B,"<>x",A:A)',
    '=SUMIF(A:A,">1")',
    '=SUMIF(B1:B9000,"",A2:A9001)',
    '=AVERAGEIF(B:B,"x",A:A)',
    '=AVERAGEIF(B:B,"",A:A)',
    '=SUMIFS(A:A,B:B,"x")',
    '=SUMIFS(A:A,B:B,"",D:D,"")',
    '=SUMIFS(A:A,B:B,"<>x",A:A,">0")',
    '=AVERAGEIFS(A:A,B:B,"x",A:A,"<4")',
    '=AVERAGEIFS(A:A,B:B,"")',
    '=COUNTIFS(A:A,"<>2",B:B,"")',
    '=COUNTIFS(B:B,"",D:D,"")',
    '=COUNTIFS(A:A,">0",B:B,"x")',
    "=SUM(C:C)",
    '=SUMIF(C:C,"#N/A",A:A)',
    "=SUMPRODUCT(A1:A6000,A1:A6000)",
]


def _workbook() -> WorkbookModel:
    rng = random.Random(7)
    wb = WorkbookModel()
    sh = wb.sheets[0]
    for r in range(0, 300, 3):
        sh.cells[(r, 0)] = CellData(value=float(rng.randint(0, 5)))
        sh.cells[(r + 1, 1)] = CellData(value=rng.choice(["x", "", "y", True]))
    sh.cells[(5000, 0)] = CellData(value=2.5)
    sh.cells[(7000, 1)] = CellData(value="x")
    sh.cells[(7000, 0)] = CellData(formula="=1+1")  # computed while the range is read
    sh.cells[(8000, 2)] = CellData(value="#N/A")
    sh.cells[(10, 3)] = CellData(value="")
    for i, f in enumerate(_RANGE_FORMULAS):
        sh.cells[(i, 6)] = CellData(formula=f)
    return wb


def _results(wb: WorkbookModel) -> list[object]:
    wb.recalculate(force=True)
    sh = wb.sheets[0]
    return [sh.cells[(i, 6)].value for i in range(len(_RANGE_FORMULAS))]


def test_large_ranges_read_only_held_cells_with_the_same_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fast = _results(_workbook())

    # Turn the sparse reads off: every cell of every range is read one by one.
    monkeypatch.setattr(functions, "_SPARSE_MIN_AREA", 1 << 62)
    monkeypatch.setattr(Ref, "_make_reader", lambda self: False)
    plain = _results(_workbook())

    assert fast == plain
    assert all(v is not None for v in fast)


def test_whole_column_criteria_do_not_read_a_million_cells() -> None:
    wb = WorkbookModel()
    sh = wb.sheets[0]
    sh.cells[(0, 0)] = CellData(value="a")
    sh.cells[(0, 1)] = CellData(value=3.0)
    sh.cells[(0, 2)] = CellData(formula='=SUMIF(A:A,"a",B:B)')

    calls = 0
    real = EvalContext.get_cell_value

    def counting(self: EvalContext, sheet: str, r: int, c: int) -> object:
        nonlocal calls
        calls += 1
        return real(self, sheet, r, c)

    import atboffice.modules.spreadsheet.calc.context as context

    original = context.EvalContext.get_cell_value
    try:
        context.EvalContext.get_cell_value = counting  # type: ignore[method-assign]
        wb.recalculate(force=True)
    finally:
        context.EvalContext.get_cell_value = original  # type: ignore[method-assign]
    assert sh.cells[(0, 2)].value == 3.0
    assert calls < 100


def test_a_long_running_total_recalculates_without_overflowing_the_stack() -> None:
    wb = WorkbookModel()
    sh = wb.sheets[0]
    n = 5000
    for r in range(n):
        sh.cells[(r, 0)] = CellData(value=1.0)
        sh.cells[(r, 1)] = CellData(formula="=A1" if r == 0 else f"=B{r}+A{r + 1}")
    report = wb.recalculate(force=True)
    assert not report.has_cycle
    assert sh.cells[(n - 1, 1)].value == float(n)

    sh.cells[(0, 0)].value = 2.0
    wb.recalculate_cells(sh.name, [(0, 0)])
    assert sh.cells[(n - 1, 1)].value == float(n + 1)


def test_a_long_cycle_is_found_without_overflowing_the_stack() -> None:
    graph = DependencyGraph()
    n = 3000
    for r in range(n):
        graph.set_cell_formula("S", r, 0, f"=A{r + 2}" if r < n - 1 else "=A1")
    report = graph.detect_cycles()
    assert report.has_cycle
    assert len(report.circular_cells) == n
    assert len(report.cycles) == 1
    assert len(report.cycles[0]) == n + 1


def test_cycle_report_matches_a_small_known_graph() -> None:
    graph = DependencyGraph()
    graph.set_cell_formula("S", 0, 0, "=B1")  # A1 -> B1
    graph.set_cell_formula("S", 0, 1, "=A1")  # B1 -> A1: a cycle
    graph.set_cell_formula("S", 0, 2, "=C1")  # self reference
    graph.set_cell_formula("S", 0, 3, "=A1+1")  # downstream of the cycle, not in it
    report = graph.detect_cycles()
    cells = {(a.r, a.c) for a in report.circular_cells}
    assert cells == {(0, 0), (0, 1), (0, 2)}
    assert sorted(len(c) for c in report.cycles) == [2, 3]


def test_range_dependents_match_cell_by_cell_lookup() -> None:
    rng = random.Random(3)
    graph = DependencyGraph()
    for i in range(200):
        r1, c1 = rng.randint(0, 60), rng.randint(0, 40)
        r2, c2 = r1 + rng.randint(0, 20), c1 + rng.randint(0, 30)
        ref = f"{_col(c1)}{r1 + 1}:{_col(c2)}{r2 + 1}" if i % 3 else f"{_col(c1)}{r1 + 1}"
        graph.set_cell_formula("S", 500 + i, 0, f"=SUM({ref})")
    graph.remove_cell("S", 510, 0)
    for _ in range(50):
        r1, c1 = rng.randint(0, 80), rng.randint(0, 60)
        rng_ = CellRange("S", r1, c1, r1 + rng.randint(0, 30), c1 + rng.randint(0, 30))
        expect = set()
        for r in range(rng_.r1, rng_.r2 + 1):
            for c in range(rng_.c1, rng_.c2 + 1):
                expect |= graph.get_dependents("S", r, c)
        assert graph.get_range_dependents(rng_) == expect
    assert graph.get_range_dependents(CellRange("Other", 0, 0, 100, 100)) == set()


def _col(c: int) -> str:
    out = ""
    c += 1
    while c:
        c, rem = divmod(c - 1, 26)
        out = chr(65 + rem) + out
    return out


@pytest.mark.parametrize("text", ["=A1*B1+1", "A1*B1+1", " = SUM(A1:A3) ", "==1", "=IF(A1,1,2)"])
def test_cached_parse_matches_parse(text: str) -> None:
    try:
        expect: object = to_text(parse(text))
    except ParseError as e:
        expect = type(e)
    try:
        got: object = to_text(parse_cached(text))
        assert parse_cached(text) is parse_cached(text)
    except ParseError as e:
        got = type(e)
    assert got == expect


def test_cached_parse_shares_one_tree_with_or_without_equals() -> None:
    assert parse_cached("=A1+2") is parse_cached("A1+2")


def test_cached_parse_raises_every_time() -> None:
    for _ in range(2):
        with pytest.raises(ParseError):
            parse_cached("=SUM(")
