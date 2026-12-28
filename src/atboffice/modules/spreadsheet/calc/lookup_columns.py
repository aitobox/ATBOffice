# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Key columns of large lookup tables, read once per calculation pass.

``VLOOKUP(x, A:N, 2, FALSE)`` names a million rows of which the sheet holds a few
thousand. Only those are searched, and formulas that search the same column share it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from atboffice.modules.spreadsheet.calc.context import EvalContext, Ref

# A key and the row it is in, counted from the first row of the table.
Key = tuple[int, Any]


class KeyColumn:
    """The keys a sheet holds in one column of a table, from top to bottom."""

    __slots__ = ("held", "first_empty", "_distinct")

    def __init__(self, held: list[Key], first_empty: int | None) -> None:
        self.held = held
        self.first_empty = first_empty
        self._distinct: list[Key] | None = None

    def first_match(self, accepts: Callable[[Any], bool]) -> int:
        """The first row whose key ``accepts`` takes, or -1."""
        if self._distinct is None:
            first: dict[tuple[type, Any], Key] = {}
            try:
                for row, value in self.held:
                    first.setdefault((type(value), value), (row, value))
                self._distinct = list(first.values())
            except TypeError:  # a value without a hash
                self._distinct = self.held
        found = next((row for row, value in self._distinct if accepts(value)), -1)
        empty = self.first_empty
        if empty is not None and (found < 0 or empty < found) and accepts(None):
            return empty
        return found


class LookupColumns:
    """The key columns read so far, valid until a cell in them changes."""

    def __init__(self) -> None:
        # (sheet's cells, column) -> (first row, rows) -> the column. The cells stand by
        # their id; the sheets live longer than a calculation pass.
        self._columns: dict[tuple[int, int], dict[tuple[int, int], KeyColumn]] = {}

    def forget(self, cells: Any, col: int) -> None:
        """A cell in column ``col`` of the sheet with these ``cells`` changed."""
        self._columns.pop((id(cells), col), None)

    def clear(self) -> None:
        self._columns.clear()

    def of(self, table: Ref, cells: dict[tuple[int, int], Any]) -> KeyColumn | None:
        """The first column of ``table``; None while it has a formula without a result."""
        by_rows = self._columns.setdefault((id(cells), table.c1), {})
        column = by_rows.get((table.r1, table.rows))
        if column is None:
            column = _read(table, cells)
            if column is not None:
                by_rows[(table.r1, table.rows)] = column
        return column


def _read(table: Ref, cells: dict[tuple[int, int], Any]) -> KeyColumn | None:
    held: list[Key] = []
    first_empty = 0
    for row, _ in table.present_offsets(table.rows, 1) or ():
        cell = cells[(table.r1 + row, table.c1)]
        value = cell.value
        if value is None:
            if cell.formula:
                return None  # reading it calculates it, which a search may not get to
            continue
        if row == first_empty:
            first_empty = row + 1
        held.append((row, value))
    return KeyColumn(held, first_empty if first_empty < table.rows else None)


def _is_large(table: Any) -> bool:
    from atboffice.modules.spreadsheet.calc.functions import _SPARSE_MIN_AREA

    return isinstance(table, Ref) and table.rows >= _SPARSE_MIN_AREA


def key_column(table: Any, ctx: EvalContext | None) -> KeyColumn | None:
    """The first column of a large table during a calculation pass, else None."""
    if ctx is None or ctx.lookup_columns is None or not _is_large(table):
        return None
    cells = table._sheet_cells()
    return ctx.lookup_columns.of(table, cells) if cells is not None else None


def rows_to_search(table: Any) -> Iterable[int]:
    """The rows of ``table`` in order; of a large one those held, and one empty row.

    The first row the sheet does not hold stands for all of them, as they read alike.
    """
    offsets = table.present_offsets(table.rows, 1) if _is_large(table) else None
    if offsets is None:
        return range(table.rows)
    rows = [row for row, _ in offsets]
    gap = next((i for i, row in enumerate(rows) if i != row), len(rows))
    if gap < table.rows:
        rows.insert(gap, gap)
    return rows
