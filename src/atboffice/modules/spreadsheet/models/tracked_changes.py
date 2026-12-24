# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Track Changes: what changed in the cells since tracking began (#905).

Each sheet keeps the contents its cells had (``change_base``) while changes are tracked.
A change is a cell whose contents differ from that; accepting it takes the new contents
as the base and rejecting it puts the old ones back. Nothing of this is written to the
file: Excel keeps its own change history only in shared workbooks.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

#: Value, formula and rich text runs of a cell
Content = tuple[Any, str | None, Any]
Change = tuple[int, int, Content, Content]
_EMPTY: Content = (None, None, None)


def content(cell: Any) -> Content:
    """What was entered in a cell: its formula, or else its value."""
    if cell is None:
        return _EMPTY
    if cell.formula:
        return (cell.value, cell.formula, None)
    runs = [run.clone() for run in cell.rich_runs] if cell.rich_runs else None
    return (None if cell.value == "" else cell.value, None, runs)


def same(a: Content, b: Content) -> bool:
    """Whether two contents were entered alike; a formula's result does not count."""
    if a[1] or b[1]:
        return a[1] == b[1]
    return type(a[0]) is type(b[0]) and bool(a[0] == b[0])


def snapshot(sheet: Any) -> dict[tuple[int, int], Content]:
    """The contents of every cell that has some."""
    return {
        key: found
        for key, cell in sheet.cells.items()
        if getattr(cell, "spill_origin", None) is None and (found := content(cell)) != _EMPTY
    }


def is_tracking(workbook: Any) -> bool:
    return any(sheet.change_base is not None for sheet in workbook.sheets)


def change_at(sheet: Any, r: int, c: int) -> Change | None:
    """The change of cell (r, c), or None."""
    base = sheet.change_base
    if base is None:
        return None
    cell = sheet.cells.get((r, c))
    if cell is not None and getattr(cell, "spill_origin", None) is not None:
        return None
    old, new = base.get((r, c), _EMPTY), content(cell)
    return None if same(old, new) else (r, c, old, new)


def changes(
    sheet: Any, inside: Callable[[int, int], bool] = lambda _r, _c: True
) -> Iterator[Change]:
    """The changes of a sheet, by row and column."""
    if sheet.change_base is None:
        return
    keys = {key for cells in (sheet.change_base, sheet.cells) for key in cells if inside(*key)}
    for r, c in sorted(keys):
        if (change := change_at(sheet, r, c)) is not None:
            yield change
