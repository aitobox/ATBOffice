# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.table.autofit`` and the cell size, alignment and margin commands (#870).

``table`` left out means the table the caret is in. ``rows`` and ``cols`` are
``[first, last]`` pairs on the table's grid; left out they mean the cells the
selection touches.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import quire
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.commands.tables import _caret_table, table_of
from atboffice.modules.writer.models.document import Cell, Document, Paragraph, Table, info
from atboffice.modules.writer.models.table import (
    CellMapEntry,
    cell_coords,
    fit_skipped_widths,
    table_map,
)

#: Narrowest column and shortest row a command sets, in points.
MIN_COL_WIDTH = 6.0
MIN_ROW_HEIGHT = 1.0
MAX_SIZE = 1584.0  # Word's limit, 22 inches

_SIDES = (("left", "l"), ("top", "t"), ("right", "r"), ("bottom", "b"))


def _table(q: QuireSession, index: int | None) -> Table:
    return _caret_table(q) if index is None else table_of(q.document, index)


def _cell_holding(doc: Document, table: Table, para_id: int) -> Cell | None:
    for parent in (info(doc, para_id) or {}).get("parents") or ():
        if isinstance(parent, dict) and parent.get("tbl") is table:
            return parent.get("cell")
    return None


def selected_block(q: QuireSession, table: Table) -> tuple[int, int, int, int] | None:
    """(first row, last row, first column, last column) the selection covers in ``table``."""
    sel = q.selection
    coords: list[CellMapEntry] = []
    for pos in (sel.anchor, sel.focus, q.pos):
        cell = _cell_holding(q.document, table, pos.para_id)
        entry = cell_coords(table, cell) if cell is not None else None
        if entry is not None:
            coords.append(entry)
    if not coords:
        return None
    return (
        min(e.row_idx for e in coords),
        max(e.row_idx + e.rowspan - 1 for e in coords),
        min(e.col_idx for e in coords),
        max(e.col_idx + e.span - 1 for e in coords),
    )


def _span(pair: list[int] | None, now: tuple[int, int] | None, count: int, what: str) -> range:
    if pair is None:
        if now is None:
            raise CommandError(
                ERROR_INVALID_PARAMS, f"the caret is not in the table; say which {what}"
            )
        first, last = now
    elif len(pair) == 2:
        first, last = pair
    else:
        raise CommandError(ERROR_INVALID_PARAMS, f"{what} is a [first, last] pair")
    if not 0 <= first <= last < count:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{what} {first}..{last} are outside the table (it has {count})",
            detail={what: count},
        )
    return range(first, last + 1)


def _block(
    q: QuireSession, table: Table, rows: list[int] | None, cols: list[int] | None
) -> tuple[range, range]:
    now = selected_block(q, table)
    return (
        _span(rows, now[:2] if now else None, len(table.rows), "rows"),
        _span(cols, now[2:] if now else None, len(table.grid), "cols"),
    )


def _cells(table: Table, rows: range, cols: range) -> Iterator[Cell]:
    """The cells that cover any part of the block, each one once."""
    seen: set[int] = set()
    grid = table_map(table)
    for r in rows:
        for entry in grid[r]:
            if entry.col_idx + entry.span <= cols.start or entry.col_idx >= cols.stop:
                continue
            if id(entry.cell) not in seen:
                seen.add(id(entry.cell))
                yield entry.cell


# -- column widths -------------------------------------------------------------------


def _set_grid(table: Table, widths: list[float]) -> None:
    """Give the columns ``widths`` points and every cell the width of its columns."""
    table.grid = [round(w, 2) for w in widths]
    for row in table_map(table):
        for entry in row:
            width = sum(table.grid[entry.col_idx : entry.col_idx + entry.span])
            entry.cell.tc_pr.w = round(width, 2)
            entry.cell.tc_pr.w_type = "dxa"
    fit_skipped_widths(table)


def _container_width(doc: Document, table: Table) -> float:
    """Width of the text column, or of the cell, that holds ``table``."""
    first = next(
        (p for r in table.rows for c in r.cells for p in c.blocks if isinstance(p, Paragraph)),
        None,
    )
    parents = (info(doc, first.id) or {}).get("parents") or () if first is not None else ()
    outer: dict[str, Any] | None = None
    for parent in parents:
        if not isinstance(parent, dict) or "tbl" not in parent:
            continue
        if parent["tbl"] is table:
            break
        outer = parent
    if outer is not None:
        entry = cell_coords(outer["tbl"], outer["cell"])
        if entry is not None:
            mar = {**outer["tbl"].tbl_pr.cell_mar, **outer["cell"].tc_pr.tc_mar}
            width = sum(outer["tbl"].grid[entry.col_idx : entry.col_idx + entry.span])
            return max(MIN_COL_WIDTH, width - mar.get("l", 0.0) - mar.get("r", 0.0))
    sect = doc.sect
    return max(72.0, sect.pg_w - sect.ml - sect.mr - sect.gutter)


def _content_widths(doc: Document, cell: Cell) -> tuple[float, float]:
    """(narrowest, widest) text width ``cell`` can use: its longest word and longest line."""
    from atboffice.modules.writer.layout.portions import layout_paragraph
    from atboffice.modules.writer.models.styles import resolve_p_props_readonly

    narrow = wide = 0.0
    for block in cell.blocks:
        if isinstance(block, Table):
            total = sum(block.grid)
            narrow, wide = max(narrow, total), max(wide, total)
            continue
        ind = resolve_p_props_readonly(doc, block).ind
        extra = max(0.0, ind.left + ind.right)
        layout = layout_paragraph(
            p=block, container_width=MAX_SIZE, section_props=doc.sect, doc=doc
        )
        for line in layout.lines:
            words = [po.width for po in line.portions if po.text.strip() or po.data is not None]
            wide = max(wide, sum(po.width for po in line.portions) + extra)
            narrow = max(narrow, max(words, default=0.0) + extra)
    return narrow, wide


def _fit_to_contents(doc: Document, table: Table) -> list[float]:
    """Column widths that hold the text of every cell, within the width available."""
    n = len(table.grid)
    least, best = [MIN_COL_WIDTH] * n, [MIN_COL_WIDTH] * n
    entries = [e for row in table_map(table) for e in row if not e.is_hidden]
    # Cells of one column first, so a merged cell only adds what its columns lack.
    for entry in sorted(entries, key=lambda e: e.span):
        mar = {**table.tbl_pr.cell_mar, **entry.cell.tc_pr.tc_mar}
        pad = mar.get("l", 0.0) + mar.get("r", 0.0) + 1.0
        cols = range(entry.col_idx, min(n, entry.col_idx + entry.span))
        for widths, need in zip((least, best), _content_widths(doc, entry.cell), strict=True):
            lack = need + pad - sum(widths[c] for c in cols)
            if lack > 0:
                for c in cols:
                    widths[c] += lack / len(cols)
    room = _container_width(doc, table)
    if sum(best) <= room:
        return best
    if sum(least) >= room:
        return [w * room / sum(least) for w in least]
    # Share what is left beyond the longest words by how much more each column wants.
    share = (room - sum(least)) / (sum(best) - sum(least))
    return [lo + (hi - lo) * share for lo, hi in zip(least, best, strict=True)]


@dataclass
class AutofitParams:
    """AutoFit a table to its ``contents`` or the ``window``, or keep ``fixed`` widths."""

    mode: Literal["contents", "window", "fixed"]
    table: int | None = None


def autofit(session: DocumentSession, params: AutofitParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    table = _table(q, params.table)
    if not table.grid or sum(table.grid) <= 0:
        raise CommandError(ERROR_INVALID_PARAMS, "the table has no column widths")

    def mutate() -> None:
        pr = table.tbl_pr
        if params.mode == "contents":
            _set_grid(table, _fit_to_contents(doc, table))
            pr.layout, pr.w, pr.w_type = "autofit", 0.0, "auto"
        elif params.mode == "window":
            factor = _container_width(doc, table) / sum(table.grid)
            _set_grid(table, [w * factor for w in table.grid])
            pr.layout, pr.w, pr.w_type = "autofit", 5000.0, "pct"
        else:
            _set_grid(table, list(table.grid))
            pr.layout, pr.w, pr.w_type = "fixed", round(sum(table.grid), 2), "dxa"

    q.edit(mutate, "自动调整")
    return {"mode": params.mode, "widths": list(table.grid)}


@dataclass
class CellSizeParams:
    """Set the least ``height`` of rows and the ``width`` of columns, in points."""

    height: float | None = None
    width: float | None = None
    rows: list[int] | None = None
    cols: list[int] | None = None
    table: int | None = None


def set_size(session: DocumentSession, params: CellSizeParams) -> dict[str, Any]:
    q = quire(session)
    table = _table(q, params.table)
    if params.height is None and params.width is None:
        raise CommandError(ERROR_INVALID_PARAMS, "give a height, a width or both")
    for name, value, least in (
        ("height", params.height, MIN_ROW_HEIGHT),
        ("width", params.width, MIN_COL_WIDTH),
    ):
        if value is not None and not least <= value <= MAX_SIZE:
            raise CommandError(
                ERROR_INVALID_PARAMS, f"{name} must be {least:g}..{MAX_SIZE:g} points, not {value}"
            )
    now = selected_block(q, table)
    rows = cols = range(0)
    if params.height is not None:
        rows = _span(params.rows, now[:2] if now else None, len(table.rows), "rows")
    if params.width is not None:
        cols = _span(params.cols, now[2:] if now else None, len(table.grid), "cols")

    def mutate() -> None:
        for r in rows:
            tr_pr = table.rows[r].tr_pr
            tr_pr.h = round(float(params.height or 0.0), 2)
            if tr_pr.h_rule != "exact":
                tr_pr.h_rule = "atLeast"
        if len(cols):
            widths = [
                float(params.width or 0.0) if c in cols else w for c, w in enumerate(table.grid)
            ]
            _set_grid(table, widths)
            table.tbl_pr.w, table.tbl_pr.w_type = round(sum(table.grid), 2), "dxa"

    q.edit(mutate, "单元格大小")
    return {"rows": list(rows), "cols": list(cols)}


@dataclass
class AlignCellsParams:
    """Align the text of cells: ``horizontal`` in the line, ``vertical`` in the cell."""

    horizontal: Literal["left", "center", "right", "both"]
    vertical: Literal["top", "center", "bottom"]
    rows: list[int] | None = None
    cols: list[int] | None = None
    table: int | None = None


def align_cells(session: DocumentSession, params: AlignCellsParams) -> dict[str, Any]:
    q = quire(session)
    table = _table(q, params.table)
    cells = list(_cells(table, *_block(q, table, params.rows, params.cols)))

    def mutate() -> None:
        for cell in cells:
            cell.tc_pr.v_align = params.vertical
            cell.tc_pr.v_align_explicit = True
            for block in cell.blocks:
                if isinstance(block, Paragraph):
                    block.p_pr.jc = params.horizontal
                    block.p_pr.jc_explicit = True

    q.edit(mutate, "对齐方式")
    return {"cells": len(cells)}


@dataclass
class CellMarginsParams:
    """Set a table's default cell margins in points; a side left out keeps its margin.

    ``spacing`` is the gap between cells, 0 for none.
    """

    left: float | None = None
    top: float | None = None
    right: float | None = None
    bottom: float | None = None
    spacing: float | None = None
    table: int | None = None


def set_margins(session: DocumentSession, params: CellMarginsParams) -> dict[str, Any]:
    q = quire(session)
    table = _table(q, params.table)
    given = {key: getattr(params, side) for side, key in _SIDES}
    values = [v for v in (*given.values(), params.spacing) if v is not None]
    if not values:
        raise CommandError(ERROR_INVALID_PARAMS, "give at least one margin or the spacing")
    if any(not 0 <= v <= MAX_SIZE for v in values):
        raise CommandError(ERROR_INVALID_PARAMS, f"margins must be 0..{MAX_SIZE:g} points")

    def mutate() -> None:
        pr = table.tbl_pr
        pr.cell_mar = {
            **pr.cell_mar,
            **{key: round(float(v), 2) for key, v in given.items() if v is not None},
        }
        pr.cell_mar_explicit = True
        if params.spacing is not None:
            pr.cell_spacing = round(float(params.spacing), 2)

    q.edit(mutate, "单元格边距")
    return {"margins": dict(table.tbl_pr.cell_mar), "spacing": table.tbl_pr.cell_spacing}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str], ...] = (
        (
            "autofit",
            "自动调整",
            autofit,
            AutofitParams,
            "Fit a table's columns to its text or the page, or fix their widths.",
        ),
        (
            "set_size",
            "单元格大小",
            set_size,
            CellSizeParams,
            "Set the height of table rows and the width of columns.",
        ),
        (
            "align_cells",
            "对齐方式",
            align_cells,
            AlignCellsParams,
            "Align the text of table cells horizontally and vertically.",
        ),
        (
            "set_margins",
            "单元格边距",
            set_margins,
            CellMarginsParams,
            "Set a table's default cell margins and the spacing between cells.",
        ),
    )
    return [
        CommandSpec(
            name=f"quire.table.{name}",
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope="blocks",
        )
        for name, label, run, model, summary in rows
    ]
