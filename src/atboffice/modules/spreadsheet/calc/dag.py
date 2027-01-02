# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DAG dependency tracking, three-color cycle detection, and topological sorting."""

from __future__ import annotations

import logging
import re
from collections import deque
from collections.abc import Generator, Iterator
from dataclasses import dataclass, field, replace
from enum import IntEnum
from functools import lru_cache
from typing import Any

from atboffice.modules.spreadsheet.calc.parser import (
    ParseError,
    _formula_body,
    _parse_body_cached,
)
from atboffice.modules.spreadsheet.calc.references import cell_name, col_index, walk
from atboffice.modules.spreadsheet.calc.symbol_refs import SymbolResolver, symbol_signature
from atboffice.modules.spreadsheet.calc.tokens import (
    AreaRefNode,
    ASTNode,
    BinaryOpNode,
    CellRefNode,
    FunctionCallNode,
    LiteralNode,
    NameNode,
    SheetReference,
    StructuredRefNode,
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


@dataclass(slots=True, eq=False)
class RangeEntry:
    """One rectangular range and every formula cell that reads it.

    Formulas that read the same range share its entry, so looking for the readers of a
    cell takes time by the number of different ranges, not by the number of formulas.
    """

    sheet: str
    r1: int
    c1: int
    r2: int
    c2: int
    hard: set[CellAddress] = field(default_factory=set)
    # These are dirtied by and evaluated after the range, but never close a cycle.
    soft: set[CellAddress] = field(default_factory=set)

    @property
    def key(self) -> tuple[int, int, int, int]:
        return self.r1, self.c1, self.r2, self.c2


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
    # Cells read beyond those written in the formula (SUMIF sizes its sum range).
    soft_refs: list[CellAddress | CellRange] = field(default_factory=list)
    # Defined names and table references: what they cover is up to the workbook.
    symbols: list[ASTNode] = field(default_factory=list)
    # Reads cells only evaluation can tell, as ``A1:INDEX(B:B,3)`` does.
    opaque: bool = False
    # Its value also depends on which rows are hidden.
    reads_hidden: bool = False
    # Which of ``refs`` are areas INDEX picks a cell from that only evaluation can tell.
    picked: frozenset[int] = frozenset()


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


# Functions whose third argument is read in the shape of the first.
_SIZED_SUM_FUNCTIONS: frozenset[str] = frozenset({"SUMIF", "AVERAGEIF"})


def _node_box(node: ASTNode) -> tuple[int, int, int, int] | None:
    if isinstance(node, CellRefNode):
        return node.r, node.c, node.r, node.c
    if isinstance(node, AreaRefNode):
        return (
            min(node.r1, node.r2),
            min(node.c1, node.c2),
            max(node.r1, node.r2),
            max(node.c1, node.c2),
        )
    return None


def _sized_sum_range(node: FunctionCallNode, default_sheet: str) -> CellRange | None:
    """The cells SUMIF really sums when its sum range is smaller than its criteria range."""
    tested, summed = _node_box(node.args[0]), _node_box(node.args[2])
    if tested is None or summed is None:
        return None
    r2 = summed[0] + tested[2] - tested[0]
    c2 = summed[1] + tested[3] - tested[1]
    if r2 <= summed[2] and c2 <= summed[3]:
        return None
    sheet = getattr(node.args[2], "sheet", None) or default_sheet
    return CellRange(sheet, summed[0], summed[1], max(r2, summed[2]), max(c2, summed[3]))


def extract_precedents(ast: ASTNode, default_sheet: str = "Sheet1") -> PrecedentsResult:
    """Extract precedent cell/area references and volatility from an AST."""
    out = PrecedentsResult()

    def visitor(node: ASTNode) -> None:
        if isinstance(node, FunctionCallNode):
            name = node.name.upper()
            if name in VOLATILE_FUNCTIONS:
                out.volatile = True
            elif name in _SIZED_SUM_FUNCTIONS and len(node.args) >= 3:
                tested, summed = node.args[0], node.args[2]
                if isinstance(tested, StructuredRefNode) and isinstance(summed, StructuredRefNode):
                    # Columns of one table are equally long.
                    out.opaque = out.opaque or tested.table != summed.table
                elif _node_box(tested) is None or _node_box(summed) is None:
                    out.opaque = True  # a name, a table or a formula gives the shape
                else:
                    sized = _sized_sum_range(node, default_sheet)
                    if sized is not None:
                        out.soft_refs.append(sized)
            elif name == "SUBTOTAL":
                out.reads_hidden = True
            elif name == "INDEX" and isinstance(node.args[0] if node.args else None, AreaRefNode):
                if not all(isinstance(arg, LiteralNode) for arg in node.args[1:]):
                    out.picked |= {len(out.refs)}  # the area is the next node visited
            elif name == "GETPIVOTDATA":
                out.opaque = True  # names one cell of the report, reads the others
        elif isinstance(node, BinaryOpNode):
            if node.op == ":":
                out.opaque = True
        elif isinstance(node, NameNode):
            if not node.param:
                out.symbols.append(node)
        elif isinstance(node, StructuredRefNode):
            out.symbols.append(node)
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


@lru_cache(maxsize=1 << 16)
def _body_precedents(body: str, default_sheet: str) -> PrecedentsResult:
    """Precedents of a formula body, kept per text. The result is shared: do not change it."""
    return extract_precedents(_parse_body_cached(body), default_sheet=default_sheet)


# A cell reference of a formula, or quoted text (kept as it is). Names, functions and
# sheet names that merely look like a reference (LOG10(, Q1!) are not matched.
_REF_IN_TEXT = re.compile(
    r"""'(?:[^']|'')*'|"(?:[^"]|"")*\""""
    r"""|(?<![\w.$\\?])(\$?)([A-Za-z]{1,3})(\$?)([1-9]\d{0,6})(?![\w.(!\[\\?])"""
)

_COLUMN_INDEX = lru_cache(maxsize=1 << 15)(col_index)

# One reference of a formula as its text gives it, before copies move it:
# (sheet, is a cell, moves, row 1, column 1, row 2, column 2, which of those are absolute).
_TemplateRef = tuple[str, bool, bool, int, int, int, int, bool, bool, bool, bool]


@dataclass(slots=True)
class _Template:
    """What copies of one formula share: its precedents as seen from the cell ``r, c``."""

    r: int
    c: int
    refs: list[_TemplateRef]
    precedents: PrecedentsResult


def _copy_key(body: str, r: int, c: int) -> tuple[str, int]:
    """``body`` with relative references written as offsets, and how many there are.

    Copies of a formula filled down or across all have the same key.
    """
    found = 0

    def as_offset(m: re.Match[str]) -> str:
        nonlocal found
        ca, letters, ra, digits = m.groups()
        if letters is None:
            return m.group(0)
        found += 1
        row, col = int(digits) - 1, _COLUMN_INDEX(letters)
        return f"\x01{'$' if ra else ''}{row if ra else row - r},{'$' if ca else ''}" + str(
            col if ca else col - c
        )

    return _REF_IN_TEXT.sub(as_offset, body), found


def _same_size(node: ASTNode) -> bool:
    """Whether every copy of a formula gives this range the same number of cells."""
    if isinstance(node, AreaRefNode):
        return node.kind is not None or (node.ra1 == node.ra2 and node.ca1 == node.ca2)
    return isinstance(node, CellRefNode)


def _make_template(body: str, sheet: str, r: int, c: int, found: int) -> _Template | None:
    """The template of ``body``, or None when its copies cannot safely share it."""
    precs = extract_precedents(_parse_body_cached(body), default_sheet=sheet)
    if precs.soft_refs:
        return None
    refs: list[_TemplateRef] = []
    ends = 0
    odd = False

    def visitor(node: ASTNode) -> None:
        nonlocal ends, odd
        if isinstance(node, CellRefNode):
            ends += 1
            at, fixed = (node.r, node.c), (node.ra, node.ca)
            refs.append((node.sheet or sheet, True, True, *at, *at, *fixed, *fixed))
        elif isinstance(node, AreaRefNode):
            moves = node.kind is None  # A:A and 1:5 stay as they are written in the key
            ends += 2 if moves else 0
            refs.append(
                (
                    node.sheet or sheet,
                    False,
                    moves,
                    *(node.r1, node.c1, node.r2, node.c2),
                    *(node.ra1, node.ca1, node.ra2, node.ca2),
                )
            )
        elif isinstance(node, SheetReference):
            odd = True
        elif isinstance(node, FunctionCallNode):
            # The cells SUMIF sums beyond its sum range differ when a copy's ranges do.
            if node.name.upper() in _SIZED_SUM_FUNCTIONS and len(node.args) >= 3:
                odd = odd or not (_same_size(node.args[0]) and _same_size(node.args[2]))

    walk(_parse_body_cached(body), visitor)
    # Every reference that moves with a copy must be one the key wrote as an offset.
    if odd or ends != found:
        return None
    return _Template(r, c, refs, precs)


class _TemplateCache:
    """Precedents of formulas, parsed once for all the copies filled from one another."""

    def __init__(self) -> None:
        self._templates: dict[tuple[str, str], _Template | None] = {}

    def precedents(self, formula: str, sheet: str, r: int, c: int) -> PrecedentsResult:
        """Precedents of the formula of the cell at ``sheet!(r, c)``; shared, do not change.

        Raises :class:`ParseError` for text that does not parse.
        """
        body = _formula_body(formula)
        text, found = _copy_key(body, r, c)
        key = (text, sheet)
        try:
            template = self._templates[key]
        except KeyError:
            template = self._templates[key] = _make_template(body, sheet, r, c, found)
        if template is None:
            return _body_precedents(body, sheet)
        dr, dc = r - template.r, c - template.c
        if not dr and not dc:
            return template.precedents
        refs: list[CellAddress | CellRange] = []
        for name, is_cell, moves, r1, c1, r2, c2, ra1, ca1, ra2, ca2 in template.refs:
            if moves:
                r1, c1 = r1 if ra1 else r1 + dr, c1 if ca1 else c1 + dc
                r2, c2 = r2 if ra2 else r2 + dr, c2 if ca2 else c2 + dc
            if is_cell:
                refs.append(CellAddress(name, r1, c1))
            else:
                refs.append(CellRange(name, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)))
        shared = template.precedents
        return PrecedentsResult(
            refs,
            shared.volatile,
            symbols=shared.symbols,
            opaque=shared.opaque,
            reads_hidden=shared.reads_hidden,
            picked=shared.picked,
        )


def _keeps_cached(cell: Any, result: Any) -> bool:
    """Whether an error ``result`` should keep showing the value cached from the file.

    Only for what Ledger cannot evaluate itself: external workbook links and
    functions it does not know (#NAME?). Any other error is real and shown.
    """
    from atboffice.modules.spreadsheet.calc.errors import NAME, to_error

    if getattr(cell, "cached_value", None) is None:
        return False
    return "[" in (cell.formula or "") or to_error(result) == NAME


def _reads_other_workbook(cell: Any) -> bool:
    """Whether a cell has a result from the file that only another workbook can renew.

    ``[1]Sheet1!A1`` would otherwise be read from, or found circular through, a sheet of
    this workbook that happens to have the same name (#1126).
    """
    if "[" not in cell.formula or getattr(cell, "cached_value", None) is None:
        return False
    from atboffice.modules.spreadsheet.models.workbook_links import indexes

    return bool(indexes(cell.formula))


def _components(
    nodes: list[CellAddress], after: dict[CellAddress, list[CellAddress]]
) -> list[list[CellAddress]]:
    """Strongly connected components of ``nodes``, each before those that depend on it.

    Tarjan's algorithm with an explicit stack, so a long chain cannot overflow Python's.
    """
    members = set(nodes)
    index: dict[CellAddress, int] = {}
    low: dict[CellAddress, int] = {}
    path: list[CellAddress] = []
    on_path: set[CellAddress] = set()
    out: list[list[CellAddress]] = []
    for root in nodes:
        if root in index:
            continue
        index[root] = low[root] = len(index)
        path.append(root)
        on_path.add(root)
        work = [(root, iter(after[root]))]
        while work:
            node, deps = work[-1]
            for dep in deps:
                if dep not in members:
                    continue
                if dep not in index:
                    index[dep] = low[dep] = len(index)
                    path.append(dep)
                    on_path.add(dep)
                    work.append((dep, iter(after[dep])))
                    break
                if dep in on_path:
                    low[node] = min(low[node], index[dep])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    group = []
                    while True:
                        member = path.pop()
                        on_path.discard(member)
                        group.append(member)
                        if member == node:
                            break
                    out.append(group)
    out.reverse()  # found last to first
    return out


# A range on some sheet: first row, first column, last row, last column.
_Box = tuple[int, int, int, int]

# Up to this many changed cells are looked up one by one; more are joined into columns.
_FEW_CHANGES = 64


def _as_ranges(
    changes: list[tuple[str, int, int]],
) -> list[Change | CellAddress | tuple[str, int, int]]:
    """``changes`` for :meth:`DependencyGraph.invalidate`, runs of cells joined when many.

    Looking up one cell scans every range over its column, so a large paste would
    scan them once per cell; a run of cells needs one scan.
    """
    if len(changes) <= _FEW_CHANGES:
        return list(changes)
    out: list[Change | CellAddress | tuple[str, int, int]] = []
    run: list[int] | None = None
    last: tuple[str, int] | None = None
    for sheet, c, r in sorted({(sheet, c, r) for sheet, r, c in changes}):
        if run is not None and last == (sheet, c) and r == run[1] + 1:
            run[1] = r
            continue
        if run is not None and last is not None:
            out.append(Change(last[0], range=CellRange(last[0], run[0], last[1], run[1], last[1])))
        run, last = [r, r], (sheet, c)
    if run is not None and last is not None:
        out.append(Change(last[0], range=CellRange(last[0], run[0], last[1], run[1], last[1])))
    return out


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

        # Column buckets per sheet: sheet -> col -> range -> its entry. A range over
        # several columns has the same entry in the bucket of each.
        self._col_buckets: dict[str, dict[int, dict[_Box, RangeEntry]]] = {}

        # Wide range buckets per sheet (width > 24 cols): sheet -> range -> its entry
        self._wide_buckets: dict[str, dict[_Box, RangeEntry]] = {}

        # Volatile cells set
        self._volatile_cells: set[CellAddress] = set()

        # Range entries registered per formula cell for cleanup
        self._node_range_entries: dict[CellAddress, list[RangeEntry]] = {}

        # Formula cells that read a defined name or a table reference
        self._symbolic_cells: set[CellAddress] = set()

        # Formula cells whose value depends on which rows are hidden (SUBTOTAL)
        self._hidden_readers: set[CellAddress] = set()
        # Cells INDEX looks around in itself; should it pick the cell, it finds 0, as a
        # circular reference gives, and not the result of the last calculation.
        self._own_pickers: set[CellAddress] = set()

        # Dynamic arrays seen by evaluation: anchors that spill or show #SPILL!
        self._array_cells: set[CellAddress] = set()

        # Cells whose formula text did not parse when the workbook was registered
        self._unparseable: list[Any] = []

        # Set by bind_workbook: how names, tables and sheet names resolve
        self._resolver: SymbolResolver | None = None
        self._sheet_names: dict[str, str] = {}
        self._symbol_signature: tuple[Any, ...] | None = None

        # Kept when the graph is cleared: what a formula's text says does not change.
        self._templates = _TemplateCache()

    def bind_workbook(self, workbook: Any) -> None:
        """Resolve names, table references and sheet names against ``workbook`` as it is now."""
        self._resolver = SymbolResolver(workbook)
        self._symbol_signature = symbol_signature(workbook)
        self._sheet_names = {
            str(getattr(sh, "name", "")).lower(): getattr(sh, "name", "")
            for sh in getattr(workbook, "sheets", None) or []
        }

    def symbols_changed(self, workbook: Any) -> bool:
        """Whether a name or table was added, removed or redefined since the graph was built."""
        return self._symbol_signature != symbol_signature(workbook)

    def symbols_changed_since(self, signature: tuple[Any, ...]) -> bool:
        """Whether the graph was built with other names or tables than ``signature`` holds."""
        return self._symbol_signature != signature

    def symbolic_cells(self) -> list[CellAddress]:
        """Formula cells whose precedents depend on defined names or tables."""
        return list(self._symbolic_cells)

    def hidden_row_readers(self) -> list[CellAddress]:
        """Formula cells to recalculate when rows are hidden or shown."""
        return list(self._hidden_readers)

    def _on_known_sheet(self, ref: CellAddress | CellRange) -> CellAddress | CellRange:
        """``ref`` with its sheet spelled as the workbook spells it (names ignore case)."""
        name = self._sheet_names.get(ref.sheet.lower())
        if name is None or name == ref.sheet:
            return ref
        return replace(ref, sheet=name)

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
            precs = self._templates.precedents(formula, sheet, r, c)
        else:
            if formula is None:
                return
            precs = extract_precedents(formula, default_sheet=sheet)
        refs = [self._on_known_sheet(ref) for ref in precs.refs]
        soft_refs = [self._on_known_sheet(ref) for ref in precs.soft_refs]
        if precs.picked:
            # INDEX reads the one cell it picks: standing in its range is no circle (#1410).
            around = {
                i
                for i in precs.picked
                if isinstance(ref := refs[i], CellRange) and ref.contains(sheet, r, c)
            }
            soft_refs += [refs[i] for i in sorted(around)]
            refs = [ref for i, ref in enumerate(refs) if i not in around]
            if around:
                self._own_pickers.add(addr)
        volatile = precs.volatile or precs.opaque
        if precs.reads_hidden:
            self._hidden_readers.add(addr)
        if precs.symbols:
            self._symbolic_cells.add(addr)
            if self._resolver is not None:
                for symbol in precs.symbols:
                    boxes, complete = self._resolver.resolve(symbol, sheet, r, c)
                    soft_refs.extend(self._on_known_sheet(CellRange(*box)) for box in boxes)
                    volatile = volatile or not complete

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
                self._add_range(addr, ref)
        for ref in soft_refs:
            if isinstance(ref, CellAddress):
                ref = CellRange(ref.sheet, ref.r, ref.c, ref.r, ref.c)
            self._add_range(addr, ref, soft=True)

    def _add_range(self, addr: CellAddress, ref: CellRange, soft: bool = False) -> None:
        """Index ``addr`` as a reader of every cell in ``ref``."""
        key = (ref.r1, ref.c1, ref.r2, ref.c2)
        buckets = self._buckets_of(ref)
        entry = buckets[0].get(key) if buckets else None
        if entry is None:
            entry = RangeEntry(ref.sheet, *key)
            for bucket in buckets:
                bucket[key] = entry
        (entry.soft if soft else entry.hard).add(addr)
        self._node_range_entries[addr].append(entry)

    def _buckets_of(self, ref: CellRange | RangeEntry) -> list[dict[_Box, RangeEntry]]:
        """The buckets a range is listed in; they are made when missing."""
        if ref.c2 - ref.c1 > 24:
            return [self._wide_buckets.setdefault(ref.sheet, {})]
        columns = self._col_buckets.setdefault(ref.sheet, {})
        return [columns.setdefault(col, {}) for col in range(ref.c1, ref.c2 + 1)]

    def remove_cell(self, sheet: str, r: int, c: int) -> None:
        """Remove a formula cell and unregister all its dependencies."""
        addr = CellAddress(sheet, r, c)
        if addr not in self._formula_cells:
            return

        self._formula_cells.remove(addr)
        self._volatile_cells.discard(addr)
        self._symbolic_cells.discard(addr)
        self._hidden_readers.discard(addr)
        self._own_pickers.discard(addr)
        self._array_cells.discard(addr)

        # Remove from precedents
        old_precs = self._precedents.pop(addr, set())
        for ref in old_precs:
            if isinstance(ref, CellAddress) and ref in self._cell_dependents:
                self._cell_dependents[ref].discard(addr)
                if not self._cell_dependents[ref]:
                    del self._cell_dependents[ref]

        self._direct_precedents.pop(addr, None)

        # Leave the ranges, and drop those that nothing reads any more
        for entry in self._node_range_entries.pop(addr, []):
            entry.hard.discard(addr)
            entry.soft.discard(addr)
            if not entry.hard and not entry.soft:
                for bucket in self._buckets_of(entry):
                    bucket.pop(entry.key, None)

    def clear(self) -> None:
        """Clear the entire dependency graph."""
        self._formula_cells.clear()
        self._cell_dependents.clear()
        self._precedents.clear()
        self._direct_precedents.clear()
        self._col_buckets.clear()
        self._wide_buckets.clear()
        self._volatile_cells.clear()
        self._symbolic_cells.clear()
        self._hidden_readers.clear()
        self._own_pickers.clear()
        self._array_cells.clear()
        self._unparseable.clear()
        self._node_range_entries.clear()

    def _entries_at(self, sheet: str, r: int, c: int) -> Iterator[RangeEntry]:
        """The ranges, read by some formula, that contain the given coordinate."""
        columns = self._col_buckets.get(sheet)
        if columns:
            for entry in columns.get(c, {}).values():
                if entry.r1 <= r <= entry.r2:
                    yield entry
        for entry in self._wide_buckets.get(sheet, {}).values():
            if entry.r1 <= r <= entry.r2 and entry.c1 <= c <= entry.c2:
                yield entry

    def get_dependents(self, sheet: str, r: int, c: int, *, soft: bool = True) -> set[CellAddress]:
        """Query all formula cells that depend on the given coordinate.

        ``soft`` includes those that read it through a name, a table reference or
        an implied range rather than through a reference written in the formula.
        """
        addr = CellAddress(sheet, r, c)
        dependents: set[CellAddress] = set()

        # Direct cell dependents
        if addr in self._cell_dependents:
            dependents.update(self._cell_dependents[addr])

        # Range dependents
        for entry in self._entries_at(sheet, r, c):
            dependents |= entry.hard
            if soft:
                dependents |= entry.soft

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

        # Ranges that overlap the range in at least one cell.
        overlapping: set[RangeEntry] = set()
        for col, entries in self._col_buckets.get(sheet, {}).items():
            if c1 <= col <= c2:
                overlapping.update(e for e in entries.values() if e.r1 <= r2 and r1 <= e.r2)
        overlapping.update(
            e
            for e in self._wide_buckets.get(sheet, {}).values()
            if e.r1 <= r2 and r1 <= e.r2 and e.c1 <= c2 and c1 <= e.c2
        )
        for entry in overlapping:
            dependents |= entry.hard
            dependents |= entry.soft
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
                    if (rng.r2 - rng.r1 + 1) * (rng.c2 - rng.c1 + 1) <= len(self._formula_cells):
                        for r in range(rng.r1, rng.r2 + 1):
                            for c in range(rng.c1, rng.c2 + 1):
                                addr = CellAddress(rng.sheet, r, c)
                                if addr in self._formula_cells:
                                    push(addr)
                    else:
                        for addr in self._formula_cells:
                            if rng.contains(addr.sheet, addr.r, addr.c):
                                push(addr)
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

        # BFS propagate downstream. The readers of a range are the same whichever of its
        # cells changed, so each range is followed once.
        followed: set[RangeEntry] = set()
        while queue:
            node = queue.popleft()
            for dep in self._cell_dependents.get(node, ()):
                push(dep)
            for entry in self._entries_at(node.sheet, node.r, node.c):
                if entry not in followed:
                    followed.add(entry)
                    for dep in entry.hard:
                        push(dep)
                    for dep in entry.soft:
                        push(dep)

        return sorted(dirty, key=lambda a: (a.sheet, a.r, a.c))

    def detect_cycles(self, nodes: list[CellAddress] | None = None) -> CycleReport:
        """Perform three-color DFS cycle detection over given nodes or entire graph."""
        steps = self.cycle_steps(nodes)
        while True:
            try:
                next(steps)
            except StopIteration as done:
                return done.value

    def cycle_steps(
        self, nodes: list[CellAddress] | None = None
    ) -> Generator[None, None, CycleReport]:
        """:meth:`detect_cycles`, yielding after each formula so a caller can pause it."""
        target_nodes = set(nodes) if nodes is not None else set(self._formula_cells)
        colors: dict[CellAddress, Color] = {node: Color.WHITE for node in target_nodes}
        cycles: list[list[CellAddress]] = []
        circular_cells: set[CellAddress] = set()
        stack: list[CellAddress] = []
        on_stack: dict[CellAddress, int] = {}  # node -> its index in ``stack``
        # Ranges whose readers are all BLACK: going through them again finds nothing.
        explored: set[RangeEntry] = set()

        def dependents_of(node: CellAddress) -> Iterator[CellAddress]:
            """The dependents of ``node``, each once, without those of explored ranges."""
            direct = tuple(self._cell_dependents.get(node, ()))
            entries = [e for e in self._entries_at(node.sheet, node.r, node.c) if e.hard]
            yield from direct
            seen = set(direct)
            for entry in entries:
                if entry in explored:
                    continue
                open_path = False
                for dep in tuple(entry.hard):
                    # A reader on the path of the search is not BLACK when this ends.
                    open_path = open_path or colors.get(dep) == Color.GRAY
                    if dep not in seen:
                        seen.add(dep)
                        yield dep
                if not open_path:
                    explored.add(entry)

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
            frames = [(root, dependents_of(root))]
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
                        frames.append((v, dependents_of(v)))
                        descended = True
                        break
                if not descended:
                    frames.pop()
                    stack.pop()
                    del on_stack[u]
                    colors[u] = Color.BLACK
                    yield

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

        # What each node waits for: dirty cells it reads by themselves, and ranges with
        # dirty cells. A range stands between its cells and its readers as a node of its
        # own, as thousands of each would otherwise be millions of pairs.
        in_degree: dict[CellAddress | RangeEntry, int] = {node: 0 for node in dirty_nodes}
        dependents_map: dict[
            CellAddress | RangeEntry, list[CellAddress] | list[CellAddress | RangeEntry]
        ] = {}
        readers_of: dict[RangeEntry, list[CellAddress]] = {}
        for node in dirty_nodes:
            after: set[CellAddress | RangeEntry] = {
                dep for dep in self._cell_dependents.get(node, ()) if dep in dirty_set
            }
            for entry in self._entries_at(node.sheet, node.r, node.c):
                readers = readers_of.get(entry)
                if readers is None:
                    readers = [dep for dep in entry.hard | entry.soft if dep in dirty_set]
                    readers_of[entry] = readers
                    if not self._reads_itself(entry, readers):
                        in_degree[entry] = 0
                        dependents_map[entry] = readers
                        for dep in readers:
                            in_degree[dep] += 1
                if entry in in_degree:
                    after.add(entry)
                else:
                    after.update(readers)
            after.discard(node)  # a cell inside a range it reads does not wait for itself
            dependents_map[node] = list(after)
            for dep in after:
                in_degree[dep] += 1

        # Queue nodes with in_degree == 0
        # Deterministic initial sort
        queue: deque[CellAddress | RangeEntry] = deque(
            sorted(
                (node for node in dirty_nodes if in_degree[node] == 0),
                key=lambda a: (a.sheet, a.r, a.c),
            )
        )

        order: list[CellAddress] = []
        while queue:
            u = queue.popleft()
            if isinstance(u, CellAddress):
                order.append(u)
            for v in dependents_map[u]:
                in_degree[v] -= 1
                if in_degree[v] == 0:
                    queue.append(v)

        # Nodes on a cycle and those after one remain with in_degree > 0. Formulas inside a
        # name or table they all read form a cycle of soft edges, which is no circular
        # reference: what comes after it must still be evaluated after it.
        if len(order) < len(dirty_nodes):
            ordered = set(order)
            remaining = sorted(
                (node for node in dirty_nodes if node not in ordered),
                key=lambda a: (a.sheet, a.r, a.c),
            )
            waiting = set(remaining)
            edges = {
                node: [
                    dep
                    for dep in self.get_dependents(node.sheet, node.r, node.c)
                    if dep in waiting and dep != node
                ]
                for node in remaining
            }
            for group in _components(remaining, edges):
                order.extend(group if len(group) == 1 else self._hard_order(group))

        return order

    @staticmethod
    def _reads_itself(entry: RangeEntry, readers: list[CellAddress]) -> bool:
        """Whether a cell of the range is itself among ``readers``."""
        return any(
            entry.r1 <= a.r <= entry.r2 and entry.c1 <= a.c <= entry.c2 and a.sheet == entry.sheet
            for a in readers
        )

    def _hard_order(self, group: list[CellAddress]) -> list[CellAddress]:
        """The nodes of a cycle, by the references written in their formulas alone."""
        group = sorted(group, key=lambda a: (a.sheet, a.r, a.c))
        members = set(group)
        after = {
            node: [
                dep
                for dep in self.get_dependents(node.sheet, node.r, node.c, soft=False)
                if dep in members and dep != node
            ]
            for node in group
        }
        waiting = dict.fromkeys(group, 0)
        for deps in after.values():
            for dep in deps:
                waiting[dep] += 1
        queue = deque(node for node in group if waiting[node] == 0)
        order: list[CellAddress] = []
        while queue:
            node = queue.popleft()
            order.append(node)
            for dep in after[node]:
                waiting[dep] -= 1
                if waiting[dep] == 0:
                    queue.append(dep)
        done = set(order)
        return order + [node for node in group if node not in done]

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

    def register_workbook(self, workbook: Any) -> Iterator[int]:
        """Replace the graph with the formulas of ``workbook``, without evaluating any.

        Yields the number of formulas registered so far after each one, so that a
        caller can spread a large workbook over several turns of its event loop.
        """
        arrays = set(self._array_cells)
        self.clear()
        self.bind_workbook(workbook)
        done = 0
        for sh in getattr(workbook, "sheets", []):
            sh_name = getattr(sh, "name", "Sheet1")
            for (r, c), cell in list(getattr(sh, "cells", {}).items()):
                formula = getattr(cell, "formula", None)
                if not formula:
                    continue
                if _reads_other_workbook(cell):
                    if cell.value is None:
                        cell.value = cell.cached_value
                    continue
                try:
                    self.set_cell_formula(sh_name, r, c, formula)
                    addr = CellAddress(sh_name, r, c)
                    if addr in arrays:
                        self._array_cells.add(addr)  # still spills; nothing was evaluated
                except ParseError:
                    logger.warning(
                        "Skipping unparseable formula at %s!(%d,%d): %r", sh_name, r, c, formula
                    )
                    self._unparseable.append(cell)
                done += 1
                yield done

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
        for _ in self.register_workbook(workbook):
            pass
        for cell in self._unparseable:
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
        from atboffice.modules.spreadsheet.calc.lookup_columns import LookupColumns

        ctx.lookup_columns = LookupColumns()
        try:
            return self._evaluate_cells(eval_order, workbook, ctx, apply_spill)
        finally:
            ctx.lookup_columns = None  # nothing tells it of changes from here on

    def _evaluate_cells(
        self, eval_order: list[CellAddress], workbook: Any, ctx: Any, apply_spill: Any
    ) -> bool:
        from atboffice.modules.spreadsheet.calc.errors import SPILL, VALUE, is_error
        from atboffice.modules.spreadsheet.calc.evaluator import evaluate
        from atboffice.modules.spreadsheet.calc.grid_spill import spills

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
                    if addr in self._own_pickers:
                        cell.value = CIRCULAR_VALUE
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
                        if cell.value == SPILL or (addr.r, addr.c) in spills(sh):
                            self._array_cells.add(addr)
                        if cell.value is None or cell.value == "":
                            cell.cached_value = None  # must not stand in for an empty result
                        spill_moved = spill_moved or moved
                        if moved:
                            ctx.lookup_columns.clear()
                    ctx.lookup_columns.forget(getattr(sh, "cells", None), addr.c)

        return spill_moved

    def _arrays_touched(
        self, changes: list[tuple[str, int, int]], workbook: Any
    ) -> list[CellAddress]:
        """Dynamic arrays to spill again: typed over by ``changes``, or blocked until now."""
        from atboffice.modules.spreadsheet.calc.errors import SPILL
        from atboffice.modules.spreadsheet.calc.grid_spill import spills

        out: list[CellAddress] = []
        if not self._array_cells:
            return out
        touched = {sheet for sheet, _, _ in changes}
        for addr in self._array_cells:
            if addr.sheet not in touched:
                continue
            sh = workbook.get_sheet_by_name(addr.sheet)
            cell = sh.get_cell(addr.r, addr.c) if sh is not None else None
            if cell is None:
                continue
            rect = spills(sh).get((addr.r, addr.c))
            if cell.value == SPILL or (
                rect is not None
                and any(
                    sheet == addr.sheet and addr.r <= r <= rect[0] and addr.c <= c <= rect[1]
                    for sheet, r, c in changes
                )
            ):
                out.append(addr)
        return out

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
            if not formula or _reads_other_workbook(cell):
                self.remove_cell(sheet, r, c)
                continue
            try:
                self.set_cell_formula(sheet, r, c, formula)
            except ParseError:
                logger.warning("Unparseable formula at %s!(%d,%d): %r", sheet, r, c, formula)
                self.remove_cell(sheet, r, c)
                cell.value = "#VALUE!"

        plan = self.get_recalc_plan(
            [*_as_ranges(changes), *self._arrays_touched(changes, workbook)]
        )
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
