# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DAG dependency tracking, three-color cycle detection, and topological sorting."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from enum import IntEnum
from functools import lru_cache
from typing import Any

from atboffice.modules.spreadsheet.calc.parser import (
    ParseError,
    _formula_body,
    _parse_body_cached,
)
from atboffice.modules.spreadsheet.calc.references import cell_name, walk
from atboffice.modules.spreadsheet.calc.tokens import (
    AreaRefNode,
    ASTNode,
    CellRefNode,
    FunctionCallNode,
    SheetReference,
)

logger = logging.getLogger(__name__)

VOLATILE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "NOW",
        "TODAY",
        "RAND",
        "RANDBETWEEN",
        "RANDARRAY",
        "OFFSET",
        "INDIRECT",
        "CELL",
        "INFO",
    }
)


# Excel shows 0 in a circular reference it cannot iterate, and warns (issue 604, L39).
CIRCULAR_VALUE = 0


class Color(IntEnum):
    """Three-color marking states for DFS cycle detection."""

    WHITE = 0  # Unvisited
    GRAY = 1  # Currently in recursion stack
    BLACK = 2  # Fully explored


@dataclass(frozen=True, slots=True)
class CellAddress:
    """Immutable coordinate identifying a single cell in a workbook."""

    sheet: str
    r: int
    c: int

    @property
    def sheet_id(self) -> str:
        return self.sheet

    def __str__(self) -> str:
        return f"{self.sheet}!{cell_name(self.r, self.c)}"

    def __repr__(self) -> str:
        return f"CellAddress(sheet={self.sheet!r}, r={self.r}, c={self.c})"


@dataclass(frozen=True, slots=True)
class CellRange:
    """Rectangular range of cells on a specific sheet."""

    sheet: str
    r1: int
    c1: int
    r2: int
    c2: int

    def contains(self, sheet: str, r: int, c: int) -> bool:
        """Check if coordinates fall inside this range on the same sheet."""
        if self.sheet != sheet:
            return False
        return self.r1 <= r <= self.r2 and self.c1 <= c <= self.c2

    def intersects(self, other: CellRange) -> bool:
        """Check if this range intersects with another range."""
        if self.sheet != other.sheet:
            return False
        return not (
            self.r2 < other.r1 or self.r1 > other.r2 or self.c2 < other.c1 or self.c1 > other.c2
        )


@dataclass(slots=True)
class RangeEntry:
    """Bucket entry recording a dependent cell for a rectangular range."""

    sheet: str
    r1: int
    c1: int
    r2: int
    c2: int
    dependent: CellAddress
    dead: bool = False


@dataclass(slots=True)
class Change:
    """Cell modification notification payload."""

    sheet: str
    r: int | None = None
    c: int | None = None
    range: CellRange | None = None


@dataclass(slots=True)
class PrecedentsResult:
    """Result of extracting static precedents and volatility from an AST."""

    refs: list[CellAddress | CellRange] = field(default_factory=list)
    volatile: bool = False


@dataclass(slots=True)
class CycleReport:
    """Report detailing detected circular references."""

    has_cycle: bool
    cycles: list[list[CellAddress]] = field(default_factory=list)
    circular_cells: set[CellAddress] = field(default_factory=set)


@dataclass(slots=True)
class RecalcPlan:
    """Structured calculation plan ready for execution engine."""

    dirty_nodes: list[CellAddress]
    eval_order: list[CellAddress]
    cycle_report: CycleReport
    is_iterative: bool = False
    max_iterations: int = 100
    tolerance: float = 0.001


def extract_precedents(ast: ASTNode, default_sheet: str = "Sheet1") -> PrecedentsResult:
    """Extract precedent cell/area references and volatility from an AST."""
    out = PrecedentsResult()

    def visitor(node: ASTNode) -> None:
        if isinstance(node, FunctionCallNode):
            if node.name.upper() in VOLATILE_FUNCTIONS:
                out.volatile = True
        elif isinstance(node, CellRefNode):
            target_sheet = node.sheet or default_sheet
            out.refs.append(CellAddress(target_sheet, node.r, node.c))
        elif isinstance(node, AreaRefNode):
            target_sheet = node.sheet or default_sheet
            r1 = min(node.r1, node.r2)
            r2 = max(node.r1, node.r2)
            c1 = min(node.c1, node.c2)
            c2 = max(node.c1, node.c2)
            out.refs.append(CellRange(target_sheet, r1, c1, r2, c2))
        elif isinstance(node, SheetReference):
            target_sheet = node.sheet_name or default_sheet
            if node.is_range:
                r1 = min(node.r1, node.r2)
                r2 = max(node.r1, node.r2)
                c1 = min(node.c1, node.c2)
                c2 = max(node.c1, node.c2)
                out.refs.append(CellRange(target_sheet, r1, c1, r2, c2))
            else:
                out.refs.append(CellAddress(target_sheet, node.r, node.c))

    walk(ast, visitor)
    return out


def _formula_precedents(
    formula: str, default_sheet: str
) -> tuple[tuple[CellAddress | CellRange, ...], bool]:
    """Precedents and volatility of formula text on ``default_sheet``, kept per text.

    Raises :class:`ParseError` like :func:`parse` for text that does not parse.
    """
    return _body_precedents(_formula_body(formula), default_sheet)


@lru_cache(maxsize=1 << 16)
def _body_precedents(
    body: str, default_sheet: str
) -> tuple[tuple[CellAddress | CellRange, ...], bool]:
    precs = extract_precedents(_parse_body_cached(body), default_sheet=default_sheet)
    return tuple(precs.refs), precs.volatile


def _keeps_cached(cell: Any, result: Any) -> bool:
    """Whether an error ``result`` should keep showing the value cached from the file.

    Only for what Ledger cannot evaluate itself: external workbook links and
    functions it does not know (#NAME?). Any other error is real and shown.
    """
    from atboffice.modules.spreadsheet.calc.errors import NAME, to_error

    if getattr(cell, "cached_value", None) is None:
        return False
    return "[" in (cell.formula or "") or to_error(result) == NAME


class DependencyGraph:
    """Directed Acyclic Graph (DAG) maintaining formula cell dependencies.

    Uses dual indexing (direct cell dependents + column bucketing for ranges)
    to achieve sub-millisecond incremental invalidation across millions of cells.
    """

    def __init__(
        self,
        iterative_enabled: bool = False,
        max_iterations: int = 100,
        tolerance: float = 0.001,
    ) -> None:
        self.iterative_enabled = iterative_enabled
        self.max_iterations = max_iterations
        self.tolerance = tolerance

        # Registered formula cells
        self._formula_cells: set[CellAddress] = set()

        # Direct cell -> set of dependent formula cells
        self._cell_dependents: dict[CellAddress, set[CellAddress]] = {}

        # Formula cell -> set of precedent refs (CellAddress or CellRange)
        self._precedents: dict[CellAddress, set[CellAddress | CellRange]] = {}

        # Formula cell -> direct cell precedents (for fast topological sort)
        self._direct_precedents: dict[CellAddress, set[CellAddress]] = {}

        # Column buckets per sheet: sheet -> col -> list[RangeEntry]
        self._col_buckets: dict[str, dict[int, list[RangeEntry]]] = {}

        # Wide range buckets per sheet (width > 24 cols): sheet -> list[RangeEntry]
        self._wide_buckets: dict[str, list[RangeEntry]] = {}

        # Volatile cells set
        self._volatile_cells: set[CellAddress] = set()

        # Range entries registered per formula cell for cleanup
        self._node_range_entries: dict[CellAddress, list[RangeEntry]] = {}

        self._garbage_count = 0

    def set_cell_formula(
        self,
        sheet: str,
        r: int,
        c: int,
        formula: str | ASTNode,
    ) -> None:
        """Register or update a formula for the specified cell."""
        addr = CellAddress(sheet, r, c)
        self.remove_cell(sheet, r, c)

        if isinstance(formula, str):
            refs, volatile = _formula_precedents(formula, sheet)
        else:
            if formula is None:
                return
            precs = extract_precedents(formula, default_sheet=sheet)
            refs, volatile = tuple(precs.refs), precs.volatile

        self._formula_cells.add(addr)
        self._precedents[addr] = set(refs)
        self._direct_precedents[addr] = set()
        self._node_range_entries[addr] = []

        if volatile:
            self._volatile_cells.add(addr)

        for ref in refs:
            if isinstance(ref, CellAddress):
                if ref not in self._cell_dependents:
                    self._cell_dependents[ref] = set()
                self._cell_dependents[ref].add(addr)
                self._direct_precedents[addr].add(ref)
            elif isinstance(ref, CellRange):
                entry = RangeEntry(
                    sheet=ref.sheet,
                    r1=ref.r1,
                    c1=ref.c1,
                    r2=ref.r2,
                    c2=ref.c2,
                    dependent=addr,
                )
                self._node_range_entries[addr].append(entry)
                width = ref.c2 - ref.c1
                if width > 24:
                    if ref.sheet not in self._wide_buckets:
                        self._wide_buckets[ref.sheet] = []
                    self._wide_buckets[ref.sheet].append(entry)
                else:
                    if ref.sheet not in self._col_buckets:
                        self._col_buckets[ref.sheet] = {}
                    for col in range(ref.c1, ref.c2 + 1):
                        if col not in self._col_buckets[ref.sheet]:
                            self._col_buckets[ref.sheet][col] = []
                        self._col_buckets[ref.sheet][col].append(entry)

    def remove_cell(self, sheet: str, r: int, c: int) -> None:
        """Remove a formula cell and unregister all its dependencies."""
        addr = CellAddress(sheet, r, c)
        if addr not in self._formula_cells:
            return

        self._formula_cells.remove(addr)
        self._volatile_cells.discard(addr)

        # Remove from precedents
        old_precs = self._precedents.pop(addr, set())
        for ref in old_precs:
            if isinstance(ref, CellAddress) and ref in self._cell_dependents:
                self._cell_dependents[ref].discard(addr)
                if not self._cell_dependents[ref]:
                    del self._cell_dependents[ref]

        self._direct_precedents.pop(addr, None)

        # Mark range entries as dead
        entries = self._node_range_entries.pop(addr, [])
        for entry in entries:
            entry.dead = True
        self._garbage_count += len(entries)
        if self._garbage_count > 50000:
            self._compact()

    def clear(self) -> None:
        """Clear the entire dependency graph."""
        self._formula_cells.clear()
        self._cell_dependents.clear()
        self._precedents.clear()
        self._direct_precedents.clear()
        self._col_buckets.clear()
        self._wide_buckets.clear()
        self._volatile_cells.clear()
        self._node_range_entries.clear()
        self._garbage_count = 0

    def _compact(self) -> None:
        """Prune dead range entries from column and wide buckets."""
        for sheet, col_map in self._col_buckets.items():
            for col, entries in list(col_map.items()):
                alive = [e for e in entries if not e.dead]
                if alive:
                    col_map[col] = alive
                else:
                    del col_map[col]
        for sheet, entries in list(self._wide_buckets.items()):
            self._wide_buckets[sheet] = [e for e in entries if not e.dead]
        self._garbage_count = 0

    def get_dependents(self, sheet: str, r: int, c: int) -> set[CellAddress]:
        """Query all formula cells that depend on the given coordinate."""
        addr = CellAddress(sheet, r, c)
        dependents: set[CellAddress] = set()

        # Direct cell dependents
        if addr in self._cell_dependents:
            dependents.update(self._cell_dependents[addr])

        # Column bucket range dependents
        if sheet in self._col_buckets:
            col_list = self._col_buckets[sheet].get(c)
            if col_list:
                for entry in col_list:
                    if not entry.dead and entry.r1 <= r <= entry.r2:
                        dependents.add(entry.dependent)

        # Wide bucket range dependents
        if sheet in self._wide_buckets:
            for entry in self._wide_buckets[sheet]:
                if not entry.dead and entry.r1 <= r <= entry.r2 and entry.c1 <= c <= entry.c2:
                    dependents.add(entry.dependent)

        return dependents

    def get_range_dependents(self, rng: CellRange) -> set[CellAddress]:
        """Query all formula cells that depend on any cell in a given range."""
        dependents: set[CellAddress] = set()
        sheet = rng.sheet
        r1, c1, r2, c2 = rng.r1, rng.c1, rng.r2, rng.c2
        if r1 > r2 or c1 > c2:
            return dependents

        # Direct cell dependents: walk whichever is smaller, the range or the index.
        area = (r2 - r1 + 1) * (c2 - c1 + 1)
        if area <= len(self._cell_dependents):
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    deps = self._cell_dependents.get(CellAddress(sheet, r, c))
                    if deps:
                        dependents.update(deps)
        else:
            for addr, deps in self._cell_dependents.items():
                if addr.sheet == sheet and r1 <= addr.r <= r2 and c1 <= addr.c <= c2:
                    dependents.update(deps)

        # Range entries that overlap the range in at least one cell.
        col_map = self._col_buckets.get(sheet)
        if col_map:
            for col, entries in col_map.items():
                if c1 <= col <= c2:
                    for entry in entries:
                        if not entry.dead and entry.r1 <= r2 and r1 <= entry.r2:
                            dependents.add(entry.dependent)
        for entry in self._wide_buckets.get(sheet, ()):
            if (
                not entry.dead
                and entry.r1 <= r2
                and r1 <= entry.r2
                and entry.c1 <= c2
                and c1 <= entry.c2
            ):
                dependents.add(entry.dependent)
        return dependents

    def get_precedents(self, sheet: str, r: int, c: int) -> set[CellAddress | CellRange]:
        """Query all precedents registered for the given cell."""
        addr = CellAddress(sheet, r, c)
        return self._precedents.get(addr, set())

    def get_direct_cell_precedents(self, sheet: str, r: int, c: int) -> set[CellAddress]:
        """Query direct cell precedents for topological ordering."""
        addr = CellAddress(sheet, r, c)
        return self._direct_precedents.get(addr, set())

    def invalidate(
        self,
        changes: list[Change | CellAddress | tuple[str, int, int]],
    ) -> list[CellAddress]:
        """Mark changed cells and downstream dependencies dirty via BFS."""
        dirty: set[CellAddress] = set()
        queue: deque[CellAddress] = deque()

        def push(n: CellAddress) -> None:
            if n not in dirty:
                dirty.add(n)
                queue.append(n)

        for item in changes:
            if isinstance(item, CellAddress):
                if item in self._formula_cells:
                    push(item)
                for dep in self.get_dependents(item.sheet, item.r, item.c):
                    push(dep)
            elif isinstance(item, tuple):
                sh, r, c = item
                addr = CellAddress(sh, r, c)
                if addr in self._formula_cells:
                    push(addr)
                for dep in self.get_dependents(sh, r, c):
                    push(dep)
            elif isinstance(item, Change):
                if item.range is not None:
                    rng = item.range
                    for dep in self.get_range_dependents(rng):
                        push(dep)
                elif item.r is not None and item.c is not None:
                    addr = CellAddress(item.sheet, item.r, item.c)
                    if addr in self._formula_cells:
                        push(addr)
                    for dep in self.get_dependents(item.sheet, item.r, item.c):
                        push(dep)

        # Include volatile cells and their downstream dependents
        for v in self._volatile_cells:
            push(v)

        # BFS propagate downstream
        while queue:
            node = queue.popleft()
            for dep in self.get_dependents(node.sheet, node.r, node.c):
                push(dep)

        return sorted(dirty, key=lambda a: (a.sheet, a.r, a.c))

    def detect_cycles(self, nodes: list[CellAddress] | None = None) -> CycleReport:
        """Perform three-color DFS cycle detection over given nodes or entire graph."""
        target_nodes = set(nodes) if nodes is not None else set(self._formula_cells)
        colors: dict[CellAddress, Color] = {node: Color.WHITE for node in target_nodes}
        cycles: list[list[CellAddress]] = []
        circular_cells: set[CellAddress] = set()
        stack: list[CellAddress] = []
        on_stack: dict[CellAddress, int] = {}  # node -> its index in ``stack``

        # Depth-first search along downstream dependents within the target set
        # (A depends on B means the edge B -> A; a back edge closes a cycle). It is
        # iterative, with an explicit stack of dependent iterators, so a chain of
        # thousands of formulas (a running total) cannot overflow Python's stack.
        for root in target_nodes:
            if colors[root] != Color.WHITE:
                continue
            colors[root] = Color.GRAY
            on_stack[root] = 0
            stack.append(root)
            frames = [(root, iter(self.get_dependents(root.sheet, root.r, root.c)))]
            while frames:
                u, deps = frames[-1]
                descended = False
                for v in deps:
                    if v not in target_nodes:
                        continue
                    v_color = colors.get(v, Color.WHITE)
                    if v_color == Color.GRAY:
                        # Back-edge detected!
                        idx = on_stack.get(v)
                        if idx is not None:
                            cycle_path = stack[idx:] + [v]
                            cycles.append(cycle_path)
                            circular_cells.update(cycle_path)
                        else:
                            circular_cells.add(u)
                            circular_cells.add(v)
                    elif v_color == Color.WHITE:
                        colors[v] = Color.GRAY
                        on_stack[v] = len(stack)
                        stack.append(v)
                        frames.append((v, iter(self.get_dependents(v.sheet, v.r, v.c))))
                        descended = True
                        break
                if not descended:
                    frames.pop()
                    stack.pop()
                    del on_stack[u]
                    colors[u] = Color.BLACK

        return CycleReport(
            has_cycle=len(circular_cells) > 0,
            cycles=cycles,
            circular_cells=circular_cells,
        )

    def topological_sort(self, dirty_nodes: list[CellAddress]) -> list[CellAddress]:
        """Kahn's algorithm topological sort for dirty subgraph.

        Ensures precedents are evaluated before dependents.
        """
        if len(dirty_nodes) <= 1:
            return list(dirty_nodes)

        dirty_set = set(dirty_nodes)

        # Precedents map within dirty set: node -> set of dirty precedents
        in_degree: dict[CellAddress, int] = {node: 0 for node in dirty_nodes}
        dependents_map: dict[CellAddress, list[CellAddress]] = {node: [] for node in dirty_nodes}

        for node in dirty_nodes:
            deps = self.get_dependents(node.sheet, node.r, node.c)
            for dep in deps:
                if dep in dirty_set and dep != node:
                    dependents_map[node].append(dep)
                    in_degree[dep] += 1

        # Queue nodes with in_degree == 0
        queue: deque[CellAddress] = deque([node for node in dirty_nodes if in_degree[node] == 0])
        # Deterministic initial sort
        queue = deque(sorted(queue, key=lambda a: (a.sheet, a.r, a.c)))

        order: list[CellAddress] = []
        while queue:
            u = queue.popleft()
            order.append(u)
            for v in dependents_map[u]:
                in_degree[v] -= 1
                if in_degree[v] == 0:
                    queue.append(v)

        # If circular references exist, some nodes remain with in_degree > 0
        if len(order) < len(dirty_nodes):
            ordered = set(order)
            remaining = [node for node in dirty_nodes if node not in ordered]
            remaining.sort(key=lambda a: (a.sheet, a.r, a.c))
            order.extend(remaining)

        return order

    def get_recalc_plan(
        self,
        changes: list[Change | CellAddress | tuple[str, int, int]],
    ) -> RecalcPlan:
        """Generate a complete calculation plan for given changes."""
        dirty = self.invalidate(changes)
        cycle_report = self.detect_cycles(dirty)
        order = self.topological_sort(dirty)

        is_iter = cycle_report.has_cycle and self.iterative_enabled

        return RecalcPlan(
            dirty_nodes=dirty,
            eval_order=order,
            cycle_report=cycle_report,
            is_iterative=is_iter,
            max_iterations=self.max_iterations,
            tolerance=self.tolerance,
        )

    def recalculate(
        self,
        workbook: Any,
        ctx: Any | None = None,
    ) -> CycleReport:
        """Scan all formula cells across all sheets in workbook, detect cycles, and recompute."""
        from atboffice.modules.spreadsheet.calc.context import EvalContext

        if ctx is None:
            ctx = EvalContext(workbook=workbook)
        elif ctx.workbook is None:
            ctx.workbook = workbook

        # 1. Clear existing formula registrations and rebuild from workbook
        self.clear()
        sheets = getattr(workbook, "sheets", [])
        for sh in sheets:
            sh_name = getattr(sh, "name", "Sheet1")
            cells_dict = getattr(sh, "cells", {})
            for (r, c), cell in cells_dict.items():
                formula = getattr(cell, "formula", None)
                if formula:
                    try:
                        self.set_cell_formula(sh_name, r, c, formula)
                    except ParseError:
                        logger.warning(
                            "Skipping unparseable formula at %s!(%d,%d): %r",
                            sh_name,
                            r,
                            c,
                            formula,
                        )
                        if getattr(cell, "value", None) is None:
                            cell.value = "#VALUE!"

        # 2. Cycle detection across all registered formula cells
        cycle_report = self.detect_cycles()

        iterate = self.iterative_enabled and bool(cycle_report.circular_cells)
        # 3. Circular cells show 0, as in Excel (the window warns about them)
        #    (with iteration on they are solved by repeated evaluation below).
        for addr in [] if iterate else cycle_report.circular_cells:
            sh = (
                workbook.get_sheet_by_name(addr.sheet)
                if hasattr(workbook, "get_sheet_by_name")
                else None
            )
            if sh is not None:
                cell = sh.get_cell(addr.r, addr.c) if hasattr(sh, "get_cell") else None
                if cell is not None:
                    cell.value = CIRCULAR_VALUE

        # 4. Filter non-circular formula cells and topologically sort them
        non_circular_dirty = [
            addr for addr in self._formula_cells if addr not in cycle_report.circular_cells
        ]
        eval_order = self.topological_sort(non_circular_dirty)

        # 5. Evaluate in topological order. Spilled values are not graph nodes, so when a
        # spill moves, formulas reading the spill area are evaluated once more.
        from atboffice.modules.spreadsheet.calc.grid_spill import apply_spill

        if iterate:
            self._iterate_cycles(cycle_report, eval_order, workbook, ctx, apply_spill)
            return cycle_report
        if self._evaluate_order(eval_order, workbook, ctx, apply_spill):
            self._evaluate_order(eval_order, workbook, ctx, apply_spill)
        return cycle_report

    def _iterate_cycles(
        self,
        cycle_report: CycleReport,
        eval_order: list[CellAddress],
        workbook: Any,
        ctx: Any,
        apply_spill: Any,
    ) -> None:
        """Iterative calculation: repeat until values change less than the tolerance."""
        circ = sorted(cycle_report.circular_cells, key=lambda a: (a.sheet, a.r, a.c))

        def cell_of(addr: CellAddress) -> Any:
            sh = workbook.get_sheet_by_name(addr.sheet)
            return sh.get_cell(addr.r, addr.c) if sh is not None else None

        for addr in circ:
            cell = cell_of(addr)
            if cell is not None and not isinstance(cell.value, (int, float)):
                cell.value = 0  # circular cells start from zero, like Excel
        for _ in range(max(1, self.max_iterations)):
            before = {a: getattr(cell_of(a), "value", None) for a in circ}
            self._evaluate_order(circ, workbook, ctx, apply_spill)
            self._evaluate_order(eval_order, workbook, ctx, apply_spill)
            change = 0.0
            for a, old in before.items():
                new = getattr(cell_of(a), "value", None)
                if isinstance(old, (int, float)) and isinstance(new, (int, float)):
                    change = max(change, abs(float(new) - float(old)))
                elif old != new:
                    change = float("inf")
            if change < self.tolerance:
                break

    def _evaluate_order(
        self, eval_order: list[CellAddress], workbook: Any, ctx: Any, apply_spill: Any
    ) -> bool:
        """Evaluate cells in order; returns True when any dynamic-array spill changed."""
        from atboffice.modules.spreadsheet.calc.errors import VALUE, is_error
        from atboffice.modules.spreadsheet.calc.evaluator import evaluate

        spill_moved = False
        for addr in eval_order:
            sh = (
                workbook.get_sheet_by_name(addr.sheet)
                if hasattr(workbook, "get_sheet_by_name")
                else None
            )
            if sh is not None:
                cell = sh.get_cell(addr.r, addr.c) if hasattr(sh, "get_cell") else None
                if cell is not None and getattr(cell, "formula", None):
                    ctx.current_sheet = addr.sheet
                    ctx.current_row = addr.r
                    ctx.current_col = addr.c
                    try:
                        res = evaluate(cell.formula, ctx)
                    except Exception:
                        logger.exception(
                            "Formula at %s!(%d,%d) raised; showing #VALUE!",
                            addr.sheet,
                            addr.r,
                            addr.c,
                        )
                        res = VALUE
                    if is_error(res) and _keeps_cached(cell, res):
                        cell.value = cell.cached_value
                    else:
                        cell.value, moved = apply_spill(sh, addr.r, addr.c, res)
                        if cell.value is None or cell.value == "":
                            cell.cached_value = None  # must not stand in for an empty result
                        spill_moved = spill_moved or moved

        return spill_moved

    def recalculate_cell(
        self,
        sheet: str,
        r: int,
        c: int,
        workbook: Any,
        ctx: Any | None = None,
    ) -> RecalcPlan:
        """Invalidate and recalculate downstream dependents when cell (sheet, r, c) changes."""
        return self.recalculate_cells([(sheet, r, c)], workbook, ctx)

    def recalculate_cells(
        self,
        changes: list[tuple[str, int, int]],
        workbook: Any,
        ctx: Any | None = None,
    ) -> RecalcPlan:
        """Re-register the changed cells' formulas and recalculate only their dependents."""
        from atboffice.modules.spreadsheet.calc.context import EvalContext
        from atboffice.modules.spreadsheet.calc.grid_spill import apply_spill

        if ctx is None:
            ctx = EvalContext(workbook=workbook)
        elif ctx.workbook is None:
            ctx.workbook = workbook

        for sheet, r, c in changes:
            sh = workbook.get_sheet_by_name(sheet)
            cell = sh.get_cell(r, c) if sh is not None else None
            formula = getattr(cell, "formula", None)
            if not formula:
                self.remove_cell(sheet, r, c)
                continue
            try:
                self.set_cell_formula(sheet, r, c, formula)
            except ParseError:
                logger.warning("Unparseable formula at %s!(%d,%d): %r", sheet, r, c, formula)
                self.remove_cell(sheet, r, c)
                cell.value = "#VALUE!"

        plan = self.get_recalc_plan(list(changes))
        if plan.cycle_report.circular_cells and self.iterative_enabled:
            plan.cycle_report = self.recalculate(workbook, ctx)  # iterate the cycle
            return plan
        for addr in plan.cycle_report.circular_cells:
            sh = workbook.get_sheet_by_name(addr.sheet)
            cell = sh.get_cell(addr.r, addr.c) if sh is not None else None
            if cell is not None:
                cell.value = CIRCULAR_VALUE

        order = [a for a in plan.eval_order if a not in plan.cycle_report.circular_cells]
        if self._evaluate_order(order, workbook, ctx, apply_spill):
            # Cells reading a spill area are not dependents of the anchor in the graph
            self.recalculate(workbook, ctx)
        return plan
