# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Making tables: Insert > Table and Format as Table (#852)."""

from __future__ import annotations

import copy
import re
from typing import Any

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.models.sheet_model import Table, TableColumn, TableStyleInfo
from atboffice.modules.spreadsheet.models.table_style import (
    BUILTIN_TABLE_STYLE_NAMES,
    builtin_table_style,
)

Rect = tuple[int, int, int, int]
DEFAULT_STYLE = "TableStyleMedium2"
#: The name Excel files give a column without a heading.
_DEFAULT_HEADING = re.compile(r"Column(\d+)")


class TableStyleError(ValueError):
    """No built-in table style has that name."""


class TableOverlapError(ValueError):
    """The range touches another table or merged cells."""


def unique_name(name: str, taken: set[str], joiner: str = "") -> str:
    """``name``, or ``name2``, ``name3``... when it is in ``taken`` (lower case); adds it."""
    out, n = name, 2
    while out.lower() in taken:
        out, n = f"{name}{joiner}{n}", n + 1
    taken.add(out.lower())
    return out


def blank_heading(sheet: Any, r: int, c: int) -> str:
    """What to show in (r, c) when it is a heading of a table and its cell is empty.

    That is the name of the table column, as Excel shows it (#1339): "Column1" and the like
    in the language of the program. "" for any other cell. Nothing is written to the cell.
    """
    tables = getattr(sheet, "tables", None)
    table = sheet.table_at(r, c) if tables else None
    if table is None or not table.has_header or r != table.r1:
        return ""
    i = c - table.c1
    if i >= len(table.columns) or not sheet.is_empty(r, c):
        return ""
    cell = sheet.get_cell(r, c)
    if cell is not None and cell.formula:
        return ""
    name = table.columns[i].name
    default = _DEFAULT_HEADING.fullmatch(name)
    return f"{safe_tr('列')}{default[1]}" if default else name


def _overlaps(a: Rect, b: Rect) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _new_table(workbook: Any, sheet: Any, rect: Rect) -> Table:
    """A table over ``rect``. Its headings become unique text, as a table file needs."""
    r1, c1, r2, c2 = rect
    headings: set[str] = set()
    columns = []
    for i, c in enumerate(range(c1, c2 + 1), start=1):
        shown = sheet.get_formatted_text(r1, c).strip()
        heading = unique_name(shown or f"{safe_tr('列')}{i}", headings)
        cell = sheet.ensure_cell(r1, c)
        if cell.value != heading or cell.formula:
            cell.value, cell.formula, cell.cached_value = heading, None, None
            cell.rich_runs = None
        columns.append(TableColumn(id=i, name=heading))
    sheets = list(getattr(workbook, "sheets", None) or [sheet])
    tables = [t for sh in sheets for t in sh.tables]
    used = {n.lower() for t in tables for n in (t.name, t.display_name) if n}
    extra = getattr(workbook, "extra", None) or {}
    used |= {str(n).lower() for n in extra.get("defined_names") or {}}
    number = 1
    while f"table{number}" in used:
        number += 1
    name = f"Table{number}"
    return Table(
        id=max((t.id for t in tables), default=0) + 1,
        name=name,
        display_name=name,
        r1=r1,
        c1=c1,
        r2=r2,
        c2=c2,
        columns=columns,
        has_auto_filter=True,
        style_info=TableStyleInfo(show_row_stripes=True),
    )


def format_range(workbook: Any, sheet: Any, rect: Rect, style: str = DEFAULT_STYLE) -> Table:
    """Give the table at ``rect`` the built-in ``style``, making the table when there is none.

    One cell stands for the data round it. Raises :class:`TableStyleError` or
    :class:`TableOverlapError` before anything is changed.
    """
    if style not in BUILTIN_TABLE_STYLE_NAMES:
        raise TableStyleError(style)
    table = sheet.table_at(rect[0], rect[1])
    if table is None:
        if rect[:2] == rect[2:]:
            rect = sheet.current_region(rect[0], rect[1])
        if rect[0] == rect[2]:  # a table has at least one row under its headings
            rect = (rect[0], rect[1], rect[2] + 1, rect[3])
        others = [(t.r1, t.c1, t.r2, t.c2) for t in sheet.tables] + list(sheet.merges)
        if any(_overlaps(rect, other) for other in others):
            raise TableOverlapError(rect)
        table = _new_table(workbook, sheet, rect)
        sheet.tables.append(table)
        _drop_sheet_filter(sheet, rect)
    info = copy.deepcopy(table.style_info) or TableStyleInfo(show_row_stripes=True)
    info.name = style
    table.style_info = info
    table.style_dirty = True
    table.spec = builtin_table_style(style, getattr(workbook, "theme_colors", None))
    sheet.dirty = True
    return table


def _drop_sheet_filter(sheet: Any, rect: Rect) -> None:
    """A table has its own AutoFilter, so the sheet's cannot cover the same cells."""
    from atboffice.modules.spreadsheet.models.filter_model import clear_auto_filter

    af = getattr(sheet, "auto_filter", None)
    if hasattr(af, "r1") and _overlaps(rect, (af.r1, af.c1, af.r2, af.c2)):
        clear_auto_filter(sheet, af)
        sheet.auto_filter = None
