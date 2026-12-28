# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Many formulas that read the same ranges recalculate quickly and as before (#1181)."""

from __future__ import annotations

import random
import time
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.calc.context import EvalContext
from atboffice.modules.spreadsheet.calc.dag import CellAddress, CellRange, DependencyGraph
from atboffice.modules.spreadsheet.calc.evaluator import evaluate
from atboffice.modules.spreadsheet.calc.lookup_columns import LookupColumns
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

S = "S"
SAMPLE = (
    Path(__file__).parents[3]
    / "docs/excel/craft/poi__08f75ac60a35__StructuredRefs-lots-with-lookups.xlsx"
)


def _random_graph(rng: random.Random) -> tuple[DependencyGraph, dict]:
    """A graph and, for each formula cell, the (hard, soft) boxes it reads."""
    graph = DependencyGraph()
    reads: dict[CellAddress, tuple[list, list]] = {}
    boxes = []
    for _ in range(6):
        r1, c1 = rng.randrange(10), rng.randrange(6)
        wide = 30 if rng.random() < 0.2 else rng.randrange(4)
        boxes.append((r1, c1, r1 + rng.randrange(6), c1 + wide))
    for _ in range(45):
        addr = CellAddress(S, rng.randrange(14), rng.randrange(8))
        if rng.random() < 0.2:
            graph.remove_cell(S, addr.r, addr.c)
            reads.pop(addr, None)
            continue
        hard = [rng.choice(boxes) for _ in range(rng.randrange(3))]
        soft = [rng.choice(boxes) for _ in range(rng.randrange(2))]
        cells = [(rng.randrange(14), rng.randrange(8)) for _ in range(rng.randrange(2))]
        text = "=1" + "".join(f"+SUM({_a1(r1, c1)}:{_a1(r2, c2)})" for r1, c1, r2, c2 in hard)
        text += "".join(f"+{_a1(r, c)}" for r, c in cells)
        graph.set_cell_formula(S, addr.r, addr.c, text)
        for box in soft:
            graph._add_range(addr, CellRange(S, *box), soft=True)
        reads[addr] = (hard + [(r, c, r, c) for r, c in cells], soft)
    return graph, reads


def _a1(r: int, c: int) -> str:
    name = ""
    c += 1
    while c:
        c, rest = divmod(c - 1, 26)
        name = chr(65 + rest) + name
    return f"{name}{r + 1}"


def _readers(reads: dict, r: int, c: int, soft: bool) -> set[CellAddress]:
    return {
        addr
        for addr, (hard, loose) in reads.items()
        if any(r1 <= r <= r2 and c1 <= c <= c2 for r1, c1, r2, c2 in hard + (loose if soft else []))
    }


def _reach(start: set[CellAddress], after: dict) -> set[CellAddress]:
    seen, todo = set(start), list(start)
    while todo:
        for dep in after[todo.pop()]:
            if dep not in seen:
                seen.add(dep)
                todo.append(dep)
    return seen


@pytest.mark.parametrize("seed", range(120))
def test_shared_ranges_give_the_dependents_of_every_formula(seed):
    rng = random.Random(seed)
    graph, reads = _random_graph(rng)
    for r in range(18):
        for c in range(0, 38, 3):
            assert graph.get_dependents(S, r, c) == _readers(reads, r, c, True)
            assert graph.get_dependents(S, r, c, soft=False) == _readers(reads, r, c, False)
    box = CellRange(S, 3, 1, 6, 4)
    assert graph.get_range_dependents(box) == {
        a for r in range(3, 7) for c in range(1, 5) for a in _readers(reads, r, c, True)
    }

    after = {a: _readers(reads, a.r, a.c, True) for a in reads}
    changed = CellAddress(S, rng.randrange(14), rng.randrange(8))
    start = _readers(reads, changed.r, changed.c, True) | ({changed} & set(reads))
    dirty = graph.invalidate([changed])
    assert set(dirty) == _reach(start, after)
    assert len(dirty) == len(set(dirty))

    # A cell comes after all it reads, unless the two are on a cycle.
    every = list(reads)
    order = graph.topological_sort(every)
    assert sorted(order, key=str) == sorted(every, key=str)
    place = {a: i for i, a in enumerate(order)}
    reach = {a: _reach(after[a], after) for a in every}
    for a in every:
        for dep in after[a]:
            assert place[a] < place[dep] or a in reach[dep]

    # Only references written in a formula close a cycle.
    hard_after = {a: _readers(reads, a.r, a.c, False) for a in every}
    on_cycle = {a for a in every if a in _reach(hard_after[a], hard_after)}
    report = graph.detect_cycles()
    assert report.has_cycle == bool(on_cycle)
    assert report.circular_cells <= on_cycle
    for path in report.cycles:
        assert path[0] == path[-1]
        assert all(b in hard_after[a] for a, b in zip(path, path[1:], strict=False))


def test_ranges_nobody_reads_any_more_are_dropped():
    graph = DependencyGraph()
    graph.set_cell_formula(S, 0, 5, "=SUM(A1:B9)")
    graph.set_cell_formula(S, 1, 5, "=SUM(A1:B9)+SUM(A1:AZ9)")
    graph.remove_cell(S, 1, 5)
    assert graph.get_dependents(S, 0, 0) == {CellAddress(S, 0, 5)}
    graph.remove_cell(S, 0, 5)
    assert not any(graph._col_buckets[S].values())
    assert not graph._wide_buckets[S]


def _formula(sheet, r: int, c: int, text: str) -> None:
    sheet.ensure_cell(r, c).formula = text


def _lookup_workbook(rows: int, readers: int) -> WorkbookModel:
    """A volatile column that every one of ``readers`` whole-column lookups reads."""
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    for r in range(rows):
        _formula(sheet, r, 0, f'=INDIRECT("C{r + 1}")*1')
        sheet.set_cell_value(r, 1, f"name {r}")
        sheet.set_cell_value(r, 2, r)
    for r in range(readers):
        _formula(sheet, r, 5, f"=VLOOKUP({r * 2},$A:$B,2,FALSE)")
    return wb


def test_whole_column_lookups_of_volatile_cells_do_not_freeze():
    wb = _lookup_workbook(1500, 1500)
    sheet = wb.sheets[0]
    wb.recalculate()
    sheet.set_cell_value(0, 25, 1)
    started = time.process_time()
    wb.recalculate_cells(sheet.name, [(0, 25)])
    # Minutes before; the limit is wide for slow machines.
    assert time.process_time() - started < 10
    assert sheet.get_cell(10, 5).value == "name 20"
    assert str(sheet.get_cell(1499, 5).value) == "#N/A"


def test_an_edit_of_the_sample_is_quick_and_changes_no_result():
    """The workbook of the issue took some 40 minutes; Excel's results are stored in it."""
    wb = read_xlsx(SAMPLE)
    results = {
        (sheet.name, at): cell.value
        for sheet in wb.sheets
        for at, cell in sheet.cells.items()
        if cell.formula
    }
    sheet = wb.sheets[0]
    sheet.set_cell_value(0, 25, 5)
    started = time.process_time()
    wb.recalculate_cells(sheet.name, [(0, 25)])
    assert time.process_time() - started < 20  # below 1 s, but machines differ
    assert len(results) == 7274
    for (name, at), value in results.items():
        assert wb.get_sheet_by_name(name).get_cell(*at).value == pytest.approx(value)


def test_a_changed_key_is_found_by_the_next_lookup():
    wb = _lookup_workbook(20, 12)
    sheet = wb.sheets[0]
    wb.recalculate()
    assert sheet.get_cell(3, 5).value == "name 6"
    sheet.set_cell_value(0, 2, 6)
    wb.recalculate_cells(sheet.name, [(0, 2)])
    assert sheet.get_cell(3, 5).value == "name 0"
    assert str(sheet.get_cell(0, 5).value) == "#N/A"


def test_a_lookup_column_is_read_again_after_a_change_within_a_pass():
    # Each key depends on the lookup before it, so the column changes between lookups.
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    for r in range(8):
        sheet.set_cell_value(r, 1, r + 1)
        _formula(sheet, r, 0, f'=INDIRECT("D{r}")+1' if r else "=1")
        _formula(sheet, r, 3, f'=VLOOKUP({r + 1},INDIRECT("A:B"),2,FALSE)')
    ctx = EvalContext(workbook=wb)
    graph = DependencyGraph()
    order = [CellAddress(sheet.name, r, c) for r in range(8) for c in (0, 3)]
    from atboffice.modules.spreadsheet.calc.grid_spill import apply_spill

    graph._evaluate_order(order, wb, ctx, apply_spill)
    assert [sheet.get_cell(r, 3).value for r in range(8)] == list(range(1, 9))
    assert ctx.lookup_columns is None


VALUES = [None, None, "", 0, 1, 1.0, 2, 2.5, 7, "a", "A", "b*", "bc", "2", True, False, "#N/A"]


@pytest.mark.parametrize("seed", range(60))
def test_large_tables_are_searched_like_small_ones(seed):
    """Row by row in a small table; by the cells the sheet holds in whole columns."""
    rng = random.Random(seed)
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    top = rng.randrange(3)
    for r in range(40):
        if rng.random() < 0.8:
            sheet.set_cell_value(top + r, 0, rng.choice(VALUES))
        sheet.set_cell_value(top + r, 1, r)
    for key in ("0", "1", "2", "3", '"a"', '"b*"', '"bc"', '"2"', "TRUE", '""', "Z99", '"<>"'):
        for mode in ("FALSE", "TRUE"):
            small = f"=VLOOKUP({key},A{top + 1}:B{top + 41},2,{mode})"
            large = f"=VLOOKUP({key},A{top + 1}:B1048576,2,{mode})"
            expect = evaluate(small, EvalContext(workbook=wb, current_sheet=sheet.name))
            ctx = EvalContext(workbook=wb, current_sheet=sheet.name)
            assert evaluate(large, ctx) == expect, large
            ctx.lookup_columns = LookupColumns()
            assert evaluate(large, ctx) == expect, large
            assert evaluate(large, ctx) == expect, large
