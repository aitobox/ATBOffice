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
from atboffice.modules.writer.layout.table_autofit import (
    MAX_SIZE,
    MIN_COL_WIDTH,
    columns_follow_text,
    fit_to_contents,
)
from atboffice.modules.writer.models.document import Cell, Document, Paragraph, Table, info
from atboffice.modules.writer.models.table import (
    CellMapEntry,
    cell_coords,
    set_column_widths,
    table_map,
)

MIN_ROW_HEIGHT = 1.0  # shortest row a command sets, in points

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
            set_column_widths(table, fit_to_contents(doc, table, _container_width(doc, table)))
            pr.layout, pr.w, pr.w_type = "autofit", 0.0, "auto"
        elif params.mode == "window":
            factor = _container_width(doc, table) / sum(table.grid)
            set_column_widths(table, [w * factor for w in table.grid])
            pr.layout, pr.w, pr.w_type = "autofit", 5000.0, "pct"
        else:
            set_column_widths(table, list(table.grid))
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
            now_wide = table.grid
            if columns_follow_text(table):  # the other columns stay as they are seen
                now_wide = fit_to_contents(q.document, table, _container_width(q.document, table))
            widths = [
                float(params.width or 0.0) if c in cols else w for c, w in enumerate(now_wide)
            ]
            set_column_widths(table, widths)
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
