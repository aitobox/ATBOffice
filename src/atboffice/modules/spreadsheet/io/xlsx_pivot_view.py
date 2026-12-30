# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Read the on-screen layout of a sheet's PivotTables (#638).

From each ``pivotTableDefinition`` this takes the location, the ``PivotStyle`` and
its show flags, the row item kinds (item, subtotal, grand total) and the row field
layout (compact, outline or tabular columns), which together say where Excel draws
the style's shading, the [-] outline buttons and the field filter arrows. The pivot
parts themselves are preserved untouched by ``pivot_model``.
"""

from __future__ import annotations

import logging
import zipfile
from collections.abc import Sequence

from atboffice.modules.spreadsheet.calc.references import parse_range
from atboffice.modules.spreadsheet.models.pivot_view import (
    FilterMark,
    PivotView,
    builtin_pivot_style,
)
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_DATA_FIELD = -2  # the "Values" pseudo field in rowFields / colFields


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _child(el: ET.Element | None, name: str) -> ET.Element | None:
    if el is None:
        return None
    for ch in el:
        if _local(ch.tag) == name:
            return ch
    return None


def _children(el: ET.Element | None, name: str) -> list[ET.Element]:
    if el is None:
        return []
    return [ch for ch in el if _local(ch.tag) == name]


def _flag(el: ET.Element | None, name: str, default: bool) -> bool:
    if el is None:
        return default
    raw = el.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true")


def _int(el: ET.Element | None, name: str, default: int = 0) -> int:
    try:
        return int((el.get(name) if el is not None else None) or default)
    except ValueError:
        return default


def parse_pivot_view(xml: bytes, theme_colors: Sequence[str] | None = None) -> PivotView | None:
    """The ``PivotView`` of one ``pivotTableDefinition`` part (None without a location)."""
    root = ET.fromstring(xml)
    loc = _child(root, "location")
    ref = parse_range(loc.get("ref") or "") if loc is not None else None
    if loc is None or ref is None:
        return None
    r1, c1, r2, c2 = ref["r1"], ref["c1"], ref["r2"], ref["c2"]
    first_data_row = r1 + _int(loc, "firstDataRow")
    first_data_col = c1 + _int(loc, "firstDataCol")

    fields = _children(_child(root, "pivotFields"), "pivotField")
    row_fields = [_int(f, "x") for f in _children(_child(root, "rowFields"), "field")]
    col_fields = [_int(f, "x") for f in _children(_child(root, "colFields"), "field")]

    def field_el(idx: int) -> ET.Element | None:
        return fields[idx] if 0 <= idx < len(fields) else None

    def is_compact(idx: int) -> bool:
        el = field_el(idx)
        return _flag(el, "compact", True) and _flag(el, "outline", True)

    style_el = _child(root, "pivotTableStyleInfo")
    view = PivotView(
        name=root.get("name") or "",
        r1=r1,
        c1=c1,
        r2=r2,
        c2=c2,
        first_data_row=first_data_row,
        style=builtin_pivot_style(
            style_el.get("name") if style_el is not None else None,
            theme_colors,
            compact=row_fields[:1] not in ([], [_DATA_FIELD]) and is_compact(row_fields[0]),
        ),
        first_data_col=first_data_col,
        show_row_headers=_flag(style_el, "showRowHeaders", True),
        show_col_headers=_flag(style_el, "showColHeaders", True),
        show_row_stripes=_flag(style_el, "showRowStripes", False),
        show_col_stripes=_flag(style_el, "showColStripes", False),
    )

    show_drill = _flag(root, "showDrill", True)
    show_headers = _flag(root, "showHeaders", True)

    # Column of each row field: a compact field shares its column with the next one.
    cols: list[int] = []
    for level, fidx in enumerate(row_fields):
        if level == 0:
            cols.append(c1)
            continue
        cols.append(cols[-1] if is_compact(row_fields[level - 1]) else cols[-1] + 1)
    tabular = [not _flag(field_el(f), "outline", True) for f in row_fields]
    last_level = len(row_fields) - 1

    for i, item in enumerate(_children(_child(root, "rowItems"), "i")):
        r = first_data_row + i
        if r > r2:
            break
        kind = item.get("t") or "data"
        repeat = _int(item, "r")
        xs = _children(item, "x")
        if kind == "grand":
            view.row_roles[r] = ("grand", 0)
            continue
        if kind == "blank":
            continue
        if kind != "data":
            view.row_roles[r] = ("subtotal", repeat)
            continue
        deepest = repeat + len(xs) - 1
        for level in range(repeat, deepest + 1):
            if level >= last_level or level >= len(cols):
                break
            fidx = row_fields[level]
            if fidx == _DATA_FIELD:
                continue
            if show_drill:
                view.buttons.append((r, cols[level]))
            if tabular[level]:
                view.heading_cells[(r, cols[level])] = level
            elif level == deepest:
                # outline / compact: the row is this item's heading (subtotal at top)
                view.row_roles[r] = ("heading", level)

    col_items = _children(_child(root, "colItems"), "i")
    if any(ci.get("t") == "grand" for ci in col_items) and col_fields != [_DATA_FIELD]:
        view.grand_col = c2

    filtered = {_int(f, "fld", -1) for f in _children(_child(root, "filters"), "filter")}
    if show_headers:
        label_row = first_data_row - 1
        if label_row >= r1:
            for level, fidx in enumerate(row_fields):
                if fidx == _DATA_FIELD or level >= len(cols):
                    continue
                cell = (label_row, cols[level])
                if cell not in view.filter_cells:
                    view.filter_cells.append(cell)
                _mark_filter(view, cell, field_el(fidx), fidx in filtered)
        header_row = r1 + _int(loc, "firstHeaderRow") - 1
        if header_row >= r1:
            shared = first_data_col  # compact fields share the button of the first one
            for j, fidx in enumerate(col_fields):
                if j and (col_fields[j - 1] == _DATA_FIELD or not is_compact(col_fields[j - 1])):
                    shared = first_data_col + j
                if fidx != _DATA_FIELD:
                    view.filter_cells.append((header_row, first_data_col + j))
                    _mark_filter(view, (header_row, shared), field_el(fidx), fidx in filtered)
    _place_page_fields(root, loc, view)
    return view


def _mark_filter(
    view: PivotView, cell: tuple[int, int], field_el: ET.Element | None, filtered: bool
) -> None:
    """Note at a header cell whether its field is filtered, and how it is sorted.

    Of the fields that share a button any filter counts, and the order of the first.
    """
    hidden = any(_flag(item, "h", False) for item in _children(_child(field_el, "items"), "item"))
    order = field_el.get("sortType") if field_el is not None else None
    before = view.filter_marks.get(cell)
    mark = FilterMark(
        filtered=filtered or hidden or bool(before and before.filtered),
        descending=before.descending
        if before
        else {"ascending": False, "descending": True}.get(order or ""),
    )
    view.filter_marks[cell] = mark


def _place_page_fields(root: ET.Element, loc: ET.Element, view: PivotView) -> None:
    """Find the report filters: label and value pairs above the table, a blank row between.

    They fill ``rowPageCount`` rows and ``colPageCount`` columns of pairs (a blank column
    between two pairs), downwards first unless ``pageOverThenDown`` is set.
    """
    page_fields = _children(_child(root, "pageFields"), "pageField")
    fields = _children(_child(root, "pivotFields"), "pivotField")
    count = len(page_fields)
    if not count:
        return
    cols = max(1, _int(loc, "colPageCount", 1))
    rows = max(1, _int(loc, "rowPageCount", -(-count // cols)))
    across = _flag(root, "pageOverThenDown", False)
    top = view.r1 - 1 - rows
    for i in range(count):
        row, col = divmod(i, cols) if across else divmod(i, rows)[::-1]
        cell = (top + row, view.c1 + 3 * col + 1)
        if top >= 0 and row < rows:
            view.page_cells.append(cell)
            view.filter_cells.append(cell)
            index = _int(page_fields[i], "fld", -1)
            items = _child(fields[index], "items") if 0 <= index < len(fields) else None
            if any(_flag(item, "h", False) for item in _children(items, "item")):
                view.filter_marks[cell] = FilterMark(filtered=True)


def parse_pivot_views(
    zip_file: zipfile.ZipFile,
    pivot_parts: Sequence[str],
    theme_colors: Sequence[str] | None = None,
) -> list[PivotView]:
    """``PivotView``s of a sheet's ``pivotTable`` parts (unreadable parts are skipped)."""
    views: list[PivotView] = []
    for part in pivot_parts:
        try:
            view = parse_pivot_view(zip_file.read(part), theme_colors)
        except (KeyError, ET.ParseError, ValueError):
            logger.warning("Could not read the PivotTable layout %s", part, exc_info=True)
            continue
        if view is not None:
            views.append(view)
    return views
