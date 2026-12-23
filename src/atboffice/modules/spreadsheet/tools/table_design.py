# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Tools > Design: rename a table, resize it, show or hide its header row (#881)."""

from __future__ import annotations

import re
from typing import Any

from atboffice.modules.spreadsheet.models import defined_names
from atboffice.modules.spreadsheet.models.sheet_model import Table, TableColumn
from atboffice.modules.spreadsheet.tools.tables import (
    Rect,
    TableOverlapError,
    _drop_sheet_filter,
    _overlaps,
    unique_name,
)


class TableNameError(ValueError):
    """The name is not one a table can have; ``reason`` is ``invalid`` or ``taken``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class TableResizeError(ValueError):
    """The new range does not keep the table's header row, or has no data row."""


class HeaderRowError(ValueError):
    """There is no empty row above the table for its header row."""


def _all_tables(workbook: Any) -> list[Table]:
    return [t for sheet in workbook.sheets for t in getattr(sheet, "tables", None) or []]


# Text, quoted sheet names and [column] parts of a formula: a table's name there is not
# a reference to the table.
_OPAQUE = re.compile(r"\"(?:[^\"]|\"\")*\"|'(?:[^']|'')*'|\[(?:[^\[\]]|\[[^\[\]]*\])*\]")


def _renamed(formula: str, old: str, new: str) -> str:
    """``formula`` with references to table ``old`` naming ``new``."""
    if old.lower() not in formula.lower():
        return formula
    name = re.compile(rf"(?<![\w.\\!]){re.escape(old)}(?![\w.\\(!])", re.IGNORECASE)
    out, pos = [], 0
    for m in _OPAQUE.finditer(formula):
        out += [name.sub(lambda _m: new, formula[pos : m.start()]), m.group(0)]
        pos = m.end()
    out.append(name.sub(lambda _m: new, formula[pos:]))
    return "".join(out)


def rename_table(workbook: Any, table: Table, name: str) -> None:
    """Name ``table`` ``name`` and point formulas and defined names that use it there."""
    if not defined_names.is_valid_name(name) or len(name) > 255:
        raise TableNameError("invalid")
    key = name.lower()
    names = {
        n.lower() for t in _all_tables(workbook) if t is not table for n in (t.name, t.display_name)
    }
    names |= {dn.name.lower() for dn in defined_names.read(workbook)}
    if key in names:
        raise TableNameError("taken")
    old = table.display_name or table.name
    table.name = table.display_name = name
    for sheet in workbook.sheets:
        for cell in sheet.cells.values():
            if cell.formula:
                changed = _renamed(cell.formula, old, name)
                if changed != cell.formula:
                    cell.formula = changed
                    sheet.dirty = True
    entries = defined_names.read(workbook)
    changed_names = False
    for dn in entries:
        ref = _renamed(dn.ref, old, name)
        changed_names |= ref != dn.ref
        dn.ref = ref
    if changed_names:
        defined_names.write(workbook, entries)


def _heading(sheet: Any, r: int, c: int, fallback: str, taken: set[str]) -> str:
    """Column name for the header cell (r, c), written there when it is empty or repeated."""
    shown = sheet.get_formatted_text(r, c).strip()
    heading = unique_name(shown or fallback, taken)
    cell = sheet.ensure_cell(r, c)
    if cell.formula or str(cell.value) != heading:
        cell.value, cell.formula, cell.cached_value, cell.rich_runs = heading, None, None, None
    return heading


def _set_box(sheet: Any, table: Table, rect: Rect) -> None:
    from atboffice.modules.spreadsheet.calc.references import range_name
    from atboffice.modules.spreadsheet.models.filter_model import clear_auto_filter

    if hasattr(table.auto_filter, "r1"):
        clear_auto_filter(sheet, table.auto_filter)  # rows it hid would stay hidden
        table.auto_filter = None  # made again for the new range on first use
    if (rect[1], rect[3]) != (table.c1, table.c2) or not table.header_row_count:
        table.filtered_columns.clear()
        table.sorted_columns.clear()
    table.r1, table.c1, table.r2, table.c2 = rect
    table.ref = range_name({"r1": rect[0], "c1": rect[1], "r2": rect[2], "c2": rect[3]})
    sheet.dirty = True


def resize_table(workbook: Any, sheet: Any, table: Table, rect: Rect) -> None:
    """Make ``table`` cover ``rect``. As in Excel the header stays in its row, and the new
    range overlaps the old one."""
    r1, c1, r2, c2 = rect
    old = (table.r1, table.c1, table.r2, table.c2)
    rows = r2 - r1 + 1 - table.header_row_count - table.totals_row_count
    if r1 != table.r1 or rows < 1 or not _overlaps(rect, old):
        raise TableResizeError(rect)
    if table.totals_row_count and r2 != table.r2:
        raise TableResizeError(rect)  # the total row would be left inside the data
    others = [(t.r1, t.c1, t.r2, t.c2) for t in sheet.tables if t is not table]
    if any(_overlaps(rect, box) for box in [*others, *sheet.merges]):
        raise TableOverlapError(rect)
    kept = {old[1] + i: col for i, col in enumerate(table.columns)}
    next_id = max((col.id for col in table.columns), default=0) + 1
    taken: set[str] = set()
    columns: list[TableColumn] = []
    for i, c in enumerate(range(c1, c2 + 1), start=1):
        col = kept.get(c)
        if col is None:
            col = TableColumn(id=next_id)
            next_id += 1
        fallback = col.name or f"Column{i}"
        if table.header_row_count:
            col.name = _heading(sheet, r1, c, fallback, taken)
        else:
            col.name = unique_name(fallback, taken)
        columns.append(col)
    table.columns = columns
    table.hidden_buttons.clear()
    _set_box(sheet, table, rect)
    if table.has_auto_filter:
        _drop_sheet_filter(sheet, rect)


def show_header_row(sheet: Any, table: Table, show: bool) -> None:
    """Table Style Options > Header Row.

    Hiding it empties the header cells and the table starts at its data; the column names
    stay with the table and return to the row above when it is shown again.
    """
    if show == table.has_header:
        return
    _r1, c1, r2, c2 = table.r1, table.c1, table.r2, table.c2
    if show:
        row = table.r1 - 1
        above = [sheet.get_cell(row, c) for c in range(c1, c2 + 1)] if row >= 0 else []
        used = any(
            cell is not None and (cell.formula or cell.value not in (None, "")) for cell in above
        )
        blocked = any(_overlaps((row, c1, row, c2), m) for m in sheet.merges) or any(
            t is not table and _overlaps((row, c1, row, c2), (t.r1, t.c1, t.r2, t.c2))
            for t in sheet.tables
        )
        if row < 0 or used or blocked:
            raise HeaderRowError(row)
        for i, c in enumerate(range(c1, c2 + 1)):
            name = table.columns[i].name if i < len(table.columns) else f"Column{i + 1}"
            sheet.ensure_cell(row, c).value = name
        table.header_row_count = 1
        _set_box(sheet, table, (row, c1, r2, c2))
        table.has_auto_filter = True
        return
    for c in range(c1, c2 + 1):
        cell = sheet.get_cell(table.r1, c)
        if cell is not None:
            cell.value = cell.formula = cell.cached_value = cell.rich_runs = None
    table.header_row_count = 0
    table.has_auto_filter = False
    _set_box(sheet, table, (table.r1 + 1, c1, r2, c2))
