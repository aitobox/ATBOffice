# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""AutoFit: column widths from what the cells hold (#870, #939)."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from atboffice.modules.writer.layout.cell_direction import is_turned
from atboffice.modules.writer.layout.horizontal_rule import rule_of
from atboffice.modules.writer.layout.portions import PortionType, layout_paragraph
from atboffice.modules.writer.models.document import Cell, Document, Table
from atboffice.modules.writer.models.drawing import WrapMode
from atboffice.modules.writer.models.styles import resolve_p_props_readonly
from atboffice.modules.writer.models.table import CellMapEntry, table_map

#: Narrowest column, in points.
MIN_COL_WIDTH = 6.0
MAX_SIZE = 1584.0  # Word's limit, 22 inches
#: What a horizontal line without a width asks of a column, in points.
_RULE_WIDTH = 72.0

#: How much wider than its cell a nested table may be, in points: files round their widths.
_NESTED_SLACK = 1.0

#: The style context a cell's paragraphs are laid out in.
CellContext = Callable[[CellMapEntry], "dict[str, Any] | None"]


def columns_follow_text(table: Table) -> bool:
    """Whether the columns of ``table`` are as wide as their contents ask for.

    That is an automatic layout and width, with no cell stating a width of its own: Word
    takes a stated width (w:tcW) before the contents.
    """
    pr = table.tbl_pr
    if pr.layout != "autofit" or pr.w_type != "auto" or not table.grid:
        return False
    return not any(
        cell.tc_pr.w > 0 and cell.tc_pr.w_type not in ("auto", "nil")
        for row in table.rows
        for cell in row.cells
    )


def _paragraph_widths(
    doc: Document, block: Any, context: dict[str, Any] | None
) -> tuple[float, float]:
    p_pr = resolve_p_props_readonly(doc, block, context=context)
    ind = p_pr.ind
    if p_pr.jc == "distribute":  # spread letters would be as wide as any column (#1159)
        p_pr = copy.copy(p_pr)
        p_pr.jc = "left"
    extra = max(0.0, ind.left + ind.right)
    layout = layout_paragraph(
        p=block,
        container_width=MAX_SIZE,
        section_props=doc.sect,
        doc=doc,
        table_context=context,
        _p_pr=p_pr,
    )
    narrow = wide = 0.0
    for line in layout.lines:
        for po in line.portions:
            if rule_of(po.data) is not None:  # as wide as its column, whatever that is (#1300)
                po.width = min(po.width, _RULE_WIDTH)
        words = [po.width for po in line.portions if po.text.strip() or po.data is not None]
        wide = max(wide, sum(po.width for po in line.portions) + extra)
        narrow = max(narrow, max(words, default=0.0) + extra)
        run = 0.0
        for po in line.portions:  # a word may change format in the middle
            joins = po.type is PortionType.TEXT and po.text.strip() and po.text.isascii()
            run = run + po.width if joins else 0.0
            narrow = max(narrow, run + extra if joins else 0.0)
    for item in block.runs:  # objects beside the text need their own room
        fp = getattr(item, "float_pr", None)
        if (
            fp is not None
            and fp.layout_in_cell
            and fp.wrap
            not in (
                WrapMode.INLINE,
                WrapMode.BEHIND,
                WrapMode.IN_FRONT,
            )
        ):
            narrow = max(narrow, float(item.width))
    return narrow, max(narrow, wide)


def content_widths(
    doc: Document, cell: Cell, context: dict[str, Any] | None
) -> tuple[float, float]:
    """(narrowest, widest) text width ``cell`` can use: its longest word and longest line."""
    narrow = wide = 0.0
    for block in cell.blocks:
        if isinstance(block, Table):
            if columns_follow_text(block):
                least, best = _column_needs(doc, block, None)
                low, high = sum(least), sum(best)
            else:
                low = high = sum(block.grid)
        else:
            low, high = _paragraph_widths(doc, block, context)
        narrow, wide = max(narrow, low), max(wide, high)
    return narrow, wide


def _lines_height(doc: Document, cell: Cell, context: dict[str, Any] | None) -> float:
    """The width text that runs up or down takes, with every paragraph on one line (#1108)."""
    return sum(
        layout_paragraph(
            p=block,
            container_width=MAX_SIZE,
            section_props=doc.sect,
            doc=doc,
            table_context=context,
        ).height
        for block in cell.blocks
        if not isinstance(block, Table)
    )


def _column_needs(
    doc: Document, table: Table, context_of: CellContext | None
) -> tuple[list[float], list[float]]:
    """The least width of each column, and the width at which nothing in it wraps."""
    n = len(table.grid)
    least, best = [MIN_COL_WIDTH] * n, [MIN_COL_WIDTH] * n
    entries = [e for row in table_map(table) for e in row if not e.is_hidden]
    # Cells of one column first, so a merged cell only adds what its columns lack.
    for entry in sorted(entries, key=lambda e: e.span):
        mar = {**table.tbl_pr.cell_mar, **entry.cell.tc_pr.tc_mar}
        pad = mar.get("l", 0.0) + mar.get("r", 0.0) + 1.0
        cols = range(entry.col_idx, min(n, entry.col_idx + entry.span))
        if not len(cols):
            continue
        context = context_of(entry) if context_of is not None else None
        if is_turned(entry.cell.tc_pr.text_direction):
            needs = (_lines_height(doc, entry.cell, context),) * 2
        else:
            needs = content_widths(doc, entry.cell, context)
        for widths, need in zip((least, best), needs, strict=True):
            lack = need + pad - sum(widths[c] for c in cols)
            if lack > 0:
                for c in cols:
                    widths[c] += lack / len(cols)
    return least, best


def fit_to_contents(
    doc: Document, table: Table, room: float, context_of: CellContext | None = None
) -> list[float]:
    """Column widths that hold the text of every cell, within ``room`` points."""
    least, best = _column_needs(doc, table, context_of)
    if sum(best) <= room:
        return best
    if sum(least) >= room:
        return [w * room / sum(least) for w in least]
    # Share what is left beyond the longest words by how much more each column wants.
    share = (room - sum(least)) / (sum(best) - sum(least))
    return [lo + (hi - lo) * share for lo, hi in zip(least, best, strict=True)]


def _nested_width(table: Table) -> float:
    """The width a table in a cell states; 0 for one that follows its cell or its text."""
    pr = table.tbl_pr
    if pr.w_type == "pct" or columns_follow_text(table):
        return 0.0
    return float(pr.w) if pr.w_type == "dxa" and pr.w > 0 else sum(table.grid)


def grid_for_nested(table: Table, cell_mar: dict[str, float]) -> list[float] | None:
    """The grid of ``table`` with columns wide enough for the tables in its cells (#1324).

    None when they fit as it is, and for a fixed layout, which contents never change.
    ``cell_mar`` has the margins of cells that state none.
    """
    if table.tbl_pr.layout == "fixed" or not table.grid:
        return None
    if not any(isinstance(b, Table) for row in table.rows for c in row.cells for b in c.blocks):
        return None
    grid = list(table.grid)
    entries = [e for row in table_map(table) for e in row if not e.is_hidden]
    for entry in sorted(entries, key=lambda e: e.span):
        nested = [_nested_width(b) for b in entry.cell.blocks if isinstance(b, Table)]
        cols = range(entry.col_idx, min(len(grid), entry.col_idx + entry.span))
        if not any(nested) or not len(cols) or is_turned(entry.cell.tc_pr.text_direction):
            continue
        mar = {"l": 5.4, "r": 5.4, **cell_mar, **(entry.cell.tc_pr.tc_mar or {})}
        lack = max(nested) + mar["l"] + mar["r"] - sum(grid[c] for c in cols)
        if lack > _NESTED_SLACK:
            for c in cols:
                grid[c] += lack / len(cols)
    return grid if grid != table.grid else None


def hold_nested(
    doc: Document,
    table: Table,
    widths: list[float],
    needs: list[float],
    room: float,
    context_of: CellContext | None = None,
) -> list[float]:
    """``widths`` with the columns of nested tables as wide as in ``needs``, where that goes.

    ``needs`` comes from :func:`grid_for_nested`. What such a column lacks is taken from the
    others, as far as their longest words allow, and then the table grows up to ``room``.
    """
    held = [need if need > was else 0.0 for need, was in zip(needs, table.grid, strict=True)]
    lacks = [max(0.0, need - w) for need, w in zip(held, widths, strict=True)]
    lack = sum(lacks)
    if lack <= 0.0:
        return widths
    least, _best = _column_needs(doc, table, context_of)
    spare = [
        0.0 if need else max(0.0, w - low) for need, w, low in zip(held, widths, least, strict=True)
    ]
    taken = min(lack, sum(spare))
    grown = min(lack - taken, max(0.0, room - sum(widths)))
    give = taken / sum(spare) if taken else 0.0
    share = (taken + grown) / lack
    return [w + a * share - b * give for w, a, b in zip(widths, lacks, spare, strict=True)]
