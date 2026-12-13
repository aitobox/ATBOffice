# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Edit > Go To Special and Edit > Fill > Series (issue 606, L19)."""

from __future__ import annotations

from typing import Any

Rect = tuple[int, int, int, int]

GOTO_SPECIAL_KINDS = (
    "comments",
    "constants",
    "formulas",
    "blanks",
    "current_region",
    "last_cell",
    "data_validation",
    "conditional_formats",
)


def _has_content(cell: Any) -> bool:
    return cell is not None and (cell.formula or cell.value not in (None, ""))


def used_range(sheet: Any) -> Rect | None:
    keys = [k for k, cell in sheet.cells.items() if _has_content(cell)]
    if not keys:
        return None
    return (
        min(r for r, _ in keys),
        min(c for _, c in keys),
        max(r for r, _ in keys),
        max(c for _, c in keys),
    )


def special_cells(sheet: Any, kind: str, active: tuple[int, int], scope: Rect | None) -> list[Rect]:
    """Ranges Go To Special selects; ``scope`` limits the search like a multi-cell selection."""

    def inside(r: int, c: int) -> bool:
        return scope is None or (scope[0] <= r <= scope[2] and scope[1] <= c <= scope[3])

    cells: list[tuple[int, int]] = []
    if kind == "comments":
        cells = [k for k in sheet.comments if inside(*k)]
    elif kind == "constants":
        cells = [
            k
            for k, cell in sheet.cells.items()
            if inside(*k) and not cell.formula and cell.value not in (None, "")
        ]
    elif kind == "formulas":
        cells = [k for k, cell in sheet.cells.items() if inside(*k) and cell.formula]
    elif kind == "blanks":
        area = scope or used_range(sheet)
        if area is None:
            return []
        cells = [
            (r, c)
            for r in range(area[0], area[2] + 1)
            for c in range(area[1], area[3] + 1)
            if not _has_content(sheet.get_cell(r, c))
        ]
    elif kind == "current_region":
        return [tuple(sheet.current_region(*active))]  # type: ignore[list-item]
    elif kind == "last_cell":
        keys = list(sheet.cells)
        if not keys:
            return [(0, 0, 0, 0)]
        r, c = max(k[0] for k in keys), max(k[1] for k in keys)
        return [(r, c, r, c)]
    elif kind == "data_validation":
        return [tuple(rg) for dv in sheet.data_validations for rg in dv.ranges]  # type: ignore[misc]
    elif kind == "conditional_formats":
        return [tuple(rg) for cf in sheet.conditional_formats for rg in cf.ranges]  # type: ignore[misc]
    return _runs(sorted(cells))


def _runs(cells: list[tuple[int, int]]) -> list[Rect]:
    """Join cells into horizontal runs (row by row) to keep the selection small."""
    out: list[Rect] = []
    for r, c in cells:
        if out and out[-1][0] == r and out[-1][3] == c - 1:
            r1, c1, _r2, _c2 = out[-1]
            out[-1] = (r1, c1, r, c)
        else:
            out.append((r, c, r, c))
    return out


def fill_series(
    sheet: Any,
    rect: Rect,
    *,
    in_rows: bool,
    kind: str = "linear",
    step: float = 1.0,
    stop: float | None = None,
) -> int:
    """Fill ``rect`` from the first cell of each row/column (Excel's Series dialog).

    ``kind`` is "linear" (add ``step``) or "growth" (multiply by ``step``); filling stops
    at ``stop``. Returns the number of cells written.
    """
    r1, c1, r2, c2 = rect
    lines = range(r1, r2 + 1) if in_rows else range(c1, c2 + 1)
    written = 0
    for line in lines:
        start = sheet.get_cell_value(line, c1) if in_rows else sheet.get_cell_value(r1, line)
        if not isinstance(start, (int, float)) or isinstance(start, bool):
            continue
        value: float = float(start)
        positions = range(c1 + 1, c2 + 1) if in_rows else range(r1 + 1, r2 + 1)
        for pos in positions:
            value = value * step if kind == "growth" else value + step
            if stop is not None and ((step >= 0 and value > stop) or (step < 0 and value < stop)):
                break
            r, c = (line, pos) if in_rows else (pos, line)
            cell = sheet.ensure_cell(r, c)
            cell.value = int(value) if float(value).is_integer() else value
            cell.formula = None
            written += 1
    return written
