# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.table.*``: insert tables, fill cells, add and remove rows and columns (#699).

A table is named by its position among the tables of the main story, counted
from 0 in reading order (``quire.read.outline`` lists them). Rows and columns
are counted from 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    fresh,
    paragraph_at,
    quire,
    resolve_range,
)
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    info,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import (
    blocks_holding,
    cell_at,
    create_simple_table,
    delete_cols,
    delete_rows,
    insert_cols,
    insert_rows,
    merge_cells,
    split_table_at,
)
from atboffice.modules.writer.models.table_look import DEFAULT_TBL_LOOK

#: Largest table one command creates.
MAX_ROWS = 1000
MAX_COLS = 63  # Word's column limit


def main_tables(doc: Document) -> list[Table]:
    """The tables of the main story, in reading order (top level only)."""
    return [b for b in doc.main.blocks if isinstance(b, Table)]


def table_of(doc: Document, index: int) -> Table:
    tables = main_tables(doc)
    if not 0 <= index < len(tables):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"table {index} does not exist; the document has {len(tables)} table(s)",
            detail={"table": index, "tables": len(tables)},
        )
    return tables[index]


def set_cell_text(table: Table, row: int, col: int, text: str) -> bool:
    """Replace the text of cell (row, col), keeping its first paragraph's formatting."""
    cell = cell_at(table, row, col)
    if cell is None:
        return False
    first = next((b for b in cell.blocks if isinstance(b, Paragraph)), None)
    para = Paragraph() if first is None else first
    r_pr = None
    for it in para.runs:
        if getattr(it, "t", "") == "text":
            r_pr = it.r_pr
            break
    lines = str(text).split("\n")
    paras = []
    for k, line in enumerate(lines):
        p = para if k == 0 else Paragraph(p_pr=para.p_pr, r_pr=para.r_pr)
        p.runs = [TextItem(line, r_pr) if r_pr is not None else TextItem(line)]
        paras.append(p)
    cell.blocks = paras + [b for b in cell.blocks if isinstance(b, Table)]
    return True


@dataclass
class InsertTableParams:
    """A ``rows`` x ``cols`` table after the paragraph the range ends in, filled from ``data``."""

    rows: int = 2
    cols: int = 2
    data: list[list[str]] = field(default_factory=list)
    range: TextRange | None = None


def insert_table(session: DocumentSession, params: InsertTableParams) -> dict[str, Any]:
    q = quire(session)
    rows = max(params.rows, len(params.data))
    cols = max([params.cols, *(len(r) for r in params.data)])
    if not (1 <= rows <= MAX_ROWS and 1 <= cols <= MAX_COLS):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"a table has 1..{MAX_ROWS} rows and 1..{MAX_COLS} columns, not {rows} x {cols}",
            detail={"rows": rows, "cols": cols},
        )
    _start, end = resolve_range(q, params.range)
    doc = fresh(q.document)
    para = paragraph_at(doc, end)
    inf = info(doc, para.id) or {}
    if inf.get("story") is not doc.main or inf.get("parents"):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            "a table can be inserted only after a paragraph of the main text, not in a cell "
            "or another story",
        )

    def mutate() -> int:
        sect = doc.sect
        width = max(72.0, sect.pg_w - sect.ml - sect.mr)
        table = create_simple_table(rows, cols, width=width)
        for r, values in enumerate(params.data):
            for c, value in enumerate(values):
                set_cell_text(table, r, c, value)
        blocks = doc.main.blocks
        idx = next(i for i, b in enumerate(blocks) if b is para) + 1
        blocks.insert(idx, table)
        if idx + 1 >= len(blocks) or isinstance(blocks[idx + 1], Table):
            blocks.insert(idx + 1, Paragraph())  # Word keeps a paragraph after a table
        reindex(doc)
        first = table.rows[0].cells[0].blocks[0]
        q.set_selection(DocPos(first.id, 0))
        return main_tables(doc).index(table)

    index = q.edit(mutate, "插入表格")
    return {"table": index, "rows": rows, "cols": cols}


@dataclass
class SetCellsParams:
    """Write ``values`` into table ``table`` from (``row``, ``col``) on."""

    table: int
    values: list[list[str]]
    row: int = 0
    col: int = 0


def set_cells(session: DocumentSession, params: SetCellsParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    table = table_of(doc, params.table)
    n_rows = len(table.rows)
    n_cols = len(table.grid) or max((len(r.cells) for r in table.rows), default=0)
    last_row = params.row + len(params.values) - 1
    last_col = params.col + max((len(v) for v in params.values), default=1) - 1
    if params.row < 0 or params.col < 0 or last_row >= n_rows or last_col >= n_cols:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"the values do not fit in table {params.table} ({n_rows} x {n_cols})",
            detail={"rows": n_rows, "cols": n_cols},
        )

    def mutate() -> int:
        written = 0
        for r, values in enumerate(params.values):
            for c, value in enumerate(values):
                written += set_cell_text(table, params.row + r, params.col + c, value)
        reindex(doc)
        return written

    written = q.edit(mutate, "编辑表格")
    return {"table": params.table, "cells": written or 0}


LineKind = Literal["rows", "cols"]


@dataclass
class TableLinesParams:
    """Insert or delete ``count`` rows or columns of table ``table`` at ``index``.

    Inserting puts the new lines before ``index`` (``index`` equal to the
    number of lines appends them).
    """

    table: int
    what: LineKind
    index: int
    count: int = 1


def _lines(table: Table, what: str) -> int:
    return len(table.rows) if what == "rows" else len(table.grid)


def insert_lines(session: DocumentSession, params: TableLinesParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    table = table_of(doc, params.table)
    n = _lines(table, params.what)
    limit = MAX_ROWS if params.what == "rows" else MAX_COLS
    if not 0 <= params.index <= n or params.count < 1 or n + params.count > limit:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"cannot insert {params.count} {params.what} at {params.index} (table has {n})",
            detail={"index": params.index, "count": params.count, params.what: n},
        )

    def mutate() -> None:
        before = params.index < n
        at = params.index if before else n - 1
        if params.what == "rows":
            insert_rows(table, at, params.count, above=before)
        else:
            insert_cols(table, at, params.count, left=before)
        reindex(doc)

    q.edit(mutate, "插入行" if params.what == "rows" else "插入列")
    return {"table": params.table, params.what: _lines(table, params.what)}


def delete_lines(session: DocumentSession, params: TableLinesParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    table = table_of(doc, params.table)
    n = _lines(table, params.what)
    last = params.index + params.count - 1
    if params.count < 1 or params.index < 0 or last >= n:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"cannot delete {params.what} {params.index}..{last} (table has {n})",
            detail={"index": params.index, "count": params.count, params.what: n},
        )
    if params.count == n:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"deleting every one of the {params.what} would delete the table",
        )

    def mutate() -> None:
        if params.what == "rows":
            delete_rows(table, params.index, last)
        else:
            delete_cols(table, params.index, last)
        reindex(doc)
        q.clamp_selection()

    q.edit(mutate, "删除行" if params.what == "rows" else "删除列")
    return {"table": params.table, params.what: _lines(table, params.what)}


@dataclass
class MergeCellsParams:
    """Merge the block of cells from (``row1``, ``col1``) to (``row2``, ``col2``)."""

    table: int
    row1: int
    col1: int
    row2: int
    col2: int


def merge(session: DocumentSession, params: MergeCellsParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    table = table_of(doc, params.table)
    r0, r1 = sorted((params.row1, params.row2))
    c0, c1 = sorted((params.col1, params.col2))
    if r0 < 0 or c0 < 0 or r1 >= len(table.rows) or c1 >= len(table.grid):
        raise CommandError(ERROR_INVALID_PARAMS, "the cells are outside the table")

    def mutate() -> None:
        merge_cells(table, r0, r1, c0, c1)
        reindex(doc)
        q.clamp_selection()

    q.edit(mutate, "合并单元格")
    return {"table": params.table, "range": [r0, c0, r1, c1]}


@dataclass
class TableStyleOptionsParams:
    """Table Style Options: which parts of its style a table shows.

    An option left as None keeps its setting. ``table`` left out means the table the
    caret is in, which may be a nested one.
    """

    table: int | None = None
    header_row: bool | None = None
    total_row: bool | None = None
    banded_rows: bool | None = None
    first_column: bool | None = None
    last_column: bool | None = None
    banded_columns: bool | None = None


# parameter, w:tblLook flag, whether the flag turns the option off
STYLE_OPTIONS: tuple[tuple[str, str, bool], ...] = (
    ("header_row", "firstRow", False),
    ("total_row", "lastRow", False),
    ("banded_rows", "noHBand", True),
    ("first_column", "firstCol", False),
    ("last_column", "lastCol", False),
    ("banded_columns", "noVBand", True),
)


def style_options_of(table: Table) -> dict[str, bool]:
    """The Table Style Options ``table`` has on."""
    look = table.tbl_pr.look or DEFAULT_TBL_LOOK
    return {param: bool(look.get(flag)) != negated for param, flag, negated in STYLE_OPTIONS}


def _caret_table(q: QuireSession) -> Table:
    inf = info(q.document, q.pos.para_id) or {}
    for parent in reversed(inf.get("parents") or ()):  # innermost table first
        if isinstance(parent, dict) and "tbl" in parent:
            return parent["tbl"]  # type: ignore[no-any-return]
    raise CommandError(ERROR_INVALID_PARAMS, "the caret is not in a table; say which with table")


def style_options(session: DocumentSession, params: TableStyleOptionsParams) -> dict[str, Any]:
    q = quire(session)
    table = _caret_table(q) if params.table is None else table_of(q.document, params.table)
    look = {**DEFAULT_TBL_LOOK, **table.tbl_pr.look}
    for param, flag, negated in STYLE_OPTIONS:
        value = getattr(params, param)
        if value is not None:
            look[flag] = value != negated

    def mutate() -> bool:
        if style_options_of(table) == {
            param: look[flag] != negated for param, flag, negated in STYLE_OPTIONS
        }:
            return False
        table.tbl_pr.look = look
        return True

    q.edit(mutate, "表格样式选项")
    return style_options_of(table)


@dataclass
class SplitTableParams:
    """Split a table in two above row ``row``.

    ``table`` left out means the table the caret is in, and ``row`` left out the caret's
    row. Splitting above the first row puts an empty paragraph before the table, as Word
    does to make room above a table that starts the document.
    """

    table: int | None = None
    row: int | None = None


def _caret_row(q: QuireSession, table: Table) -> int:
    inf = info(q.document, q.pos.para_id) or {}
    for parent in inf.get("parents") or ():
        if isinstance(parent, dict) and parent.get("tbl") is table:
            return next((i for i, r in enumerate(table.rows) if r is parent.get("row")), 0)
    raise CommandError(ERROR_INVALID_PARAMS, "the caret is not in the table; say which row")


def split_table(session: DocumentSession, params: SplitTableParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    table = _caret_table(q) if params.table is None else table_of(doc, params.table)
    row = _caret_row(q, table) if params.row is None else params.row
    if not 0 <= row < len(table.rows):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"row {row} does not exist; the table has {len(table.rows)} row(s)",
            detail={"row": row, "rows": len(table.rows)},
        )
    blocks = blocks_holding(doc, table)
    if blocks is None:
        raise CommandError(ERROR_INVALID_PARAMS, "the table is not in the document")

    def mutate() -> None:
        at = next(i for i, b in enumerate(blocks) if b is table)
        between = Paragraph()
        if row == 0:
            blocks.insert(at, between)
        else:
            blocks[at + 1 : at + 1] = [between, split_table_at(table, row)]
        reindex(doc)
        q.set_selection(DocPos(between.id, 0))

    q.edit(mutate, "拆分表格")
    return {"split": row > 0, "rows": len(table.rows), "tables": len(main_tables(doc))}


@dataclass
class DeleteTableParams:
    """Delete a whole table; ``table`` left out means the table the caret is in."""

    table: int | None = None


def delete_table(session: DocumentSession, params: DeleteTableParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    table = _caret_table(q) if params.table is None else table_of(doc, params.table)
    blocks = blocks_holding(doc, table)
    if blocks is None:
        raise CommandError(ERROR_INVALID_PARAMS, "the table is not in the document")

    def mutate() -> None:
        at = next(i for i, b in enumerate(blocks) if b is table)
        del blocks[at]
        after = blocks[at] if at < len(blocks) else None
        if not isinstance(after, Paragraph):  # a cell or a page keeps a paragraph to type in
            after = Paragraph()
            blocks.insert(at, after)
        reindex(doc)
        q.set_selection(DocPos(after.id, 0))

    q.edit(mutate, "删除表格")
    return {"tables": len(main_tables(doc))}


@dataclass
class HeaderRowsParams:
    """Repeat the first ``rows`` rows of a table at the top of each page (0 = none).

    ``table`` left out means the table the caret is in.
    """

    rows: int = 1
    table: int | None = None


def header_rows(session: DocumentSession, params: HeaderRowsParams) -> dict[str, Any]:
    q = quire(session)
    table = _caret_table(q) if params.table is None else table_of(q.document, params.table)
    if not 0 <= params.rows <= len(table.rows):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"cannot repeat {params.rows} rows; the table has {len(table.rows)}",
            detail={"rows": len(table.rows)},
        )

    def mutate() -> bool:
        wanted = [i < params.rows for i in range(len(table.rows))]
        if wanted == [bool(r.tr_pr.tbl_header) for r in table.rows]:
            return False
        for r, on in zip(table.rows, wanted, strict=True):
            r.tr_pr.tbl_header = on
        return True

    q.edit(mutate, "重复标题行")
    return {"rows": params.rows}


def commands() -> list[CommandSpec]:
    def spec(name: str, label: str, run: Any, model: type, summary: str) -> CommandSpec:
        return CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope="blocks",
        )

    return [
        spec(
            "quire.table.insert",
            "插入表格",
            insert_table,
            InsertTableParams,
            "Insert a table, optionally filled with text, after a paragraph.",
        ),
        spec(
            "quire.table.set_cells",
            "编辑表格",
            set_cells,
            SetCellsParams,
            "Replace the text of a block of cells in a table.",
        ),
        spec(
            "quire.table.insert_lines",
            "插入行列",
            insert_lines,
            TableLinesParams,
            "Insert rows or columns into a table.",
        ),
        spec(
            "quire.table.delete_lines",
            "删除行列",
            delete_lines,
            TableLinesParams,
            "Delete rows or columns of a table.",
        ),
        spec(
            "quire.table.merge",
            "合并单元格",
            merge,
            MergeCellsParams,
            "Merge a rectangular block of table cells.",
        ),
        spec(
            "quire.table.style_options",
            "表格样式选项",
            style_options,
            TableStyleOptionsParams,
            "Show or hide a table style's header row, total row, bands and end columns.",
        ),
        spec(
            "quire.table.split",
            "拆分表格",
            split_table,
            SplitTableParams,
            "Split a table in two above a row.",
        ),
        spec(
            "quire.table.delete",
            "删除表格",
            delete_table,
            DeleteTableParams,
            "Delete a whole table.",
        ),
        spec(
            "quire.table.header_rows",
            "重复标题行",
            header_rows,
            HeaderRowsParams,
            "Repeat a table's first rows at the top of each page.",
        ),
    ]
