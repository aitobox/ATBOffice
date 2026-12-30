# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.table.*``: insert tables, fill cells, add and remove rows and columns (#709).

A table is a shape (``lectern.read.get_slide`` lists it with its id). Rows
and columns are counted from 0.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    new_shape_id,
    shape_of,
    shape_summary,
    slide_of,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_SHAPES
from atboffice.modules.presentation.io.pptx_table_styles import (
    DEFAULT_CELL_MARGINS,
    TABLE_FLAGS,
    restyle,
)
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.tools import placement, table_ops

MAX_ROWS = 75  # PowerPoint's Insert Table limits
MAX_COLS = 75
MAX_MARGIN = 144.0
MIN_COL_WIDTH = 9.0  # what the Insert Table dialog offers as a fixed column width
MAX_COL_WIDTH = 1500.0
Fit = Literal["fixed", "contents", "window"]
_GUID = re.compile(r"^\{[0-9A-Fa-f-]{36}\}$")


def table_of(slide: Any, shape_id: str) -> Shape:
    shape = shape_of(slide, shape_id)
    if shape.type != "table" or not isinstance(shape.tbl, dict):
        raise invalid(f"shape {shape_id!r} is not a table", shape_id=shape_id, type=shape.type)
    table_ops.normalize(shape.tbl)
    return shape


def set_cell_text(tbl: dict[str, Any], row: int, col: int, text: str) -> None:
    """Replace the text of a cell, keeping its first run's formatting."""
    cell = table_ops.cell(tbl, row, col)
    body = table_ops.ensure_tx(cell)
    first = next((r for p in body.paragraphs for r in p.runs), None)
    new = TextBody.from_plain_text(str(text), anchor=body.anchor)
    new.insets = body.insets
    if first is not None:
        for para in new.paragraphs:
            for run in para.runs:
                for key in ("font", "size", "color", "alpha", "bold", "italic", "underline"):
                    setattr(run, key, getattr(first, key))
    cell["tx"] = new
    cell["text"] = new.plain_text


@dataclass
class InsertTableParams:
    """A ``rows`` x ``cols`` table on slide ``slide``, filled from ``data`` (rows of text).

    Without a position it goes to the content area, clear of the slide's text.

    ``fit`` is the AutoFit behaviour of the Insert Table dialog: ``window`` spreads the
    columns over the content area, ``fixed`` makes each ``col_width`` points wide and
    ``contents`` as wide as its text. A table never gets wider than the slide.
    """

    slide: int
    rows: int = 2
    cols: int = 2
    data: list[list[str]] = field(default_factory=list)
    x: float | None = None
    y: float | None = None
    w: float | None = None
    h: float | None = None
    fit: Fit = "window"
    col_width: float | None = None


def _check_col_width(width: float | None) -> None:
    if width is not None and not MIN_COL_WIDTH <= width <= MAX_COL_WIDTH:
        raise invalid(f"col_width is {MIN_COL_WIDTH:g}..{MAX_COL_WIDTH:g} points", width=width)


def insert_table(session: DocumentSession, params: InsertTableParams) -> dict[str, Any]:
    s = lectern(session)
    rows = max(params.rows, len(params.data))
    cols = max([params.cols, *(len(r) for r in params.data)])
    if not (1 <= rows <= MAX_ROWS and 1 <= cols <= MAX_COLS):
        raise invalid(
            f"a table has 1..{MAX_ROWS} rows and 1..{MAX_COLS} columns, not {rows} x {cols}",
            rows=rows,
            cols=cols,
        )
    pres = s.presentation
    _check_col_width(params.col_width)
    slide = slide_of(pres, params.slide)
    want_w = params.w
    if params.fit == "fixed" and params.col_width is not None:
        want_w = min(params.col_width * cols, float(pres.w))
    x, y, w, h = placement.table_box(pres, slide, rows, want_w, params.h)
    with s.edit(kind="canvas"):
        tbl = table_ops.new_table(rows, cols, w, h, pres.get_design_for_slide(slide))
        for r, values in enumerate(params.data):
            for c, value in enumerate(values):
                set_cell_text(tbl, r, c, value)
        if params.fit == "contents":
            area_w = w
            w = table_ops.fit_to_contents(tbl, area_w)
            x += (area_w - w) / 2.0
            h = table_ops.table_height(tbl)
        shape = Shape(
            id=new_shape_id(slide, "tbl"),
            type="table",
            name=f"Table {len(slide.shapes) + 1}",
            x=params.x if params.x is not None else x,
            y=params.y if params.y is not None else y,
            w=w,
            h=h,
            tbl=tbl,
        )
        slide.shapes.append(shape)
    s.selection.slide_index = params.slide
    s.selection.shape_ids = [shape.id]
    return {**shape_summary(shape), "rows": rows, "cols": cols}


@dataclass
class SetCellsParams:
    """Write ``values`` (rows of text) into a table from (``row``, ``col``) on."""

    slide: int
    shape_id: str
    values: list[list[str]]
    row: int = 0
    col: int = 0


def set_cells(session: DocumentSession, params: SetCellsParams) -> dict[str, Any]:
    s = lectern(session)
    shape = table_of(slide_of(s.presentation, params.slide), params.shape_id)
    tbl = shape.tbl
    assert tbl is not None
    n_rows, n_cols = table_ops.dims(tbl)
    last_row = params.row + len(params.values) - 1
    last_col = params.col + max((len(v) for v in params.values), default=1) - 1
    if params.row < 0 or params.col < 0 or last_row >= n_rows or last_col >= n_cols:
        raise invalid(
            f"the values do not fit in the table ({n_rows} x {n_cols})", rows=n_rows, cols=n_cols
        )
    written = 0
    with s.edit(kind="canvas"):
        for r, values in enumerate(params.values):
            for c, value in enumerate(values):
                set_cell_text(tbl, params.row + r, params.col + c, value)
                written += 1
    return {"shape_id": shape.id, "cells": written}


@dataclass
class TableLinesParams:
    """Insert ``count`` rows or columns before ``index``, or delete ``count`` from ``index``.

    For an insert, ``index`` equal to the number of rows (or columns) appends.
    """

    slide: int
    shape_id: str
    index: int
    count: int = 1


def _grow_height(shape: Shape) -> None:
    assert shape.tbl is not None
    shape.h = max(shape.h, table_ops.table_height(shape.tbl))


def _lines(kind: str, insert: bool):  # type: ignore[no-untyped-def]
    def run(session: DocumentSession, params: TableLinesParams) -> dict[str, Any]:
        s = lectern(session)
        shape = table_of(slide_of(s.presentation, params.slide), params.shape_id)
        tbl = shape.tbl
        assert tbl is not None
        n_rows, n_cols = table_ops.dims(tbl)
        total = n_rows if kind == "rows" else n_cols
        last = total if insert else total - 1
        if params.count < 1 or not 0 <= params.index <= last:
            raise invalid(
                f"the table has {total} {kind}; index {params.index} is out of range",
                **{kind: total},
            )
        if not insert and params.index + params.count > total:
            raise invalid(f"cannot delete {params.count} {kind} from {params.index}")
        if not insert and params.count >= total:
            raise invalid(f"a table keeps at least one of its {kind}")
        with s.edit(kind="canvas"):
            if insert:
                for _ in range(params.count):
                    if kind == "rows":
                        table_ops.insert_row(tbl, params.index)
                    else:
                        table_ops.insert_col(tbl, params.index)
                if kind == "rows":
                    _grow_height(shape)
                else:
                    shape.w = sum(float(c) for c in tbl["cols"])
            else:
                end = params.index + params.count - 1
                if kind == "rows":
                    table_ops.delete_rows(tbl, params.index, end)
                    shape.h = table_ops.table_height(tbl)
                else:
                    table_ops.delete_cols(tbl, params.index, end)
                    shape.w = sum(float(c) for c in tbl["cols"])
        rows, cols = table_ops.dims(tbl)
        return {"shape_id": shape.id, "rows": rows, "cols": cols}

    return run


@dataclass
class SetTableStyleParams:
    """Apply table style ``style_id`` (a ``{GUID}``; empty clears it) and style options.

    ``options`` sets any of firstRow, lastRow, firstCol, lastCol, bandRow, bandCol.
    """

    slide: int
    shape_id: str
    style_id: str | None = None
    options: dict[str, bool] = field(default_factory=dict)


def set_style(session: DocumentSession, params: SetTableStyleParams) -> dict[str, Any]:
    s = lectern(session)
    if params.style_id and not _GUID.match(params.style_id):
        raise invalid(
            "style_id is a table style GUID such as {5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
        )
    unknown = sorted(set(params.options) - set(TABLE_FLAGS))
    if unknown:
        raise invalid(f"unknown table option(s) {', '.join(unknown)}", allowed=list(TABLE_FLAGS))
    shape = table_of(slide_of(s.presentation, params.slide), params.shape_id)
    tbl = shape.tbl
    assert tbl is not None
    with s.edit(kind="canvas"):
        if params.style_id is not None:
            if params.style_id:
                tbl["style_id"] = params.style_id
            else:
                tbl.pop("style_id", None)
        if params.options:
            current = {f: bool(tbl.get(f)) for f in TABLE_FLAGS}
            if not any(f in tbl for f in TABLE_FLAGS):
                current.update(firstRow=True, bandRow=True)  # what a new table shows
            current.update({k: bool(v) for k, v in params.options.items()})
            tbl.update(current)
        restyle(tbl)
    return {
        "shape_id": shape.id,
        "style_id": tbl.get("style_id", ""),
        "options": {f: bool(tbl.get(f)) for f in TABLE_FLAGS if f in tbl},
    }


@dataclass
class TableSizeParams:
    """Set the ``height`` of rows and the ``width`` of columns, in points.

    ``rows`` and ``cols`` are ``[first, last]``; all of them when left out. A row stays
    as high as its text needs.
    """

    slide: int
    shape_id: str
    height: float | None = None
    width: float | None = None
    rows: list[int] = field(default_factory=list)
    cols: list[int] = field(default_factory=list)


def _span(picked: list[int], total: int, what: str) -> tuple[int, int]:
    if not picked:
        return 0, total - 1
    first, last = picked[0], picked[-1]
    if len(picked) > 2 or not 0 <= first <= last < total:
        raise invalid(f"{what} is [first, last] within 0..{total - 1}", **{what: total})
    return first, last


def set_size(session: DocumentSession, params: TableSizeParams) -> dict[str, Any]:
    s = lectern(session)
    shape = table_of(slide_of(s.presentation, params.slide), params.shape_id)
    tbl = shape.tbl
    assert tbl is not None
    for name, value in (("height", params.height), ("width", params.width)):
        if value is not None and value <= 0:
            raise invalid(f"{name} must be above 0", **{name: value})
    if params.height is None and params.width is None:
        raise invalid("give a height, a width or both")
    n_rows, n_cols = table_ops.dims(tbl)
    r1, r2 = _span(params.rows, n_rows, "rows")
    c1, c2 = _span(params.cols, n_cols, "cols")
    with s.edit(kind="canvas"):
        if params.width is not None:
            shape.w = table_ops.set_col_width(tbl, shape.w, c1, c2, params.width)
        if params.height is not None:
            table_ops.set_row_height(tbl, shape.w, r1, r2, params.height)
            shape.h = table_ops.table_height(tbl)
    return shape_summary(shape)


@dataclass
class CellMarginsParams:
    """Set the space around the text of cells, in points (``None`` keeps a side).

    ``rows`` and ``cols`` are ``[first, last]``; the whole table when left out.
    """

    slide: int
    shape_id: str
    left: float | None = None
    top: float | None = None
    right: float | None = None
    bottom: float | None = None
    rows: list[int] = field(default_factory=list)
    cols: list[int] = field(default_factory=list)


def set_margins(session: DocumentSession, params: CellMarginsParams) -> dict[str, Any]:
    s = lectern(session)
    shape = table_of(slide_of(s.presentation, params.slide), params.shape_id)
    tbl = shape.tbl
    assert tbl is not None
    sides = (params.left, params.top, params.right, params.bottom)
    if any(v is not None and not 0 <= v <= MAX_MARGIN for v in sides):
        raise invalid(f"a cell margin is 0..{MAX_MARGIN:g} points")
    n_rows, n_cols = table_ops.dims(tbl)
    r1, r2 = _span(params.rows, n_rows, "rows")
    c1, c2 = _span(params.cols, n_cols, "cols")
    changed = 0
    with s.edit(kind="canvas"):
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if table_ops.origin_of(tbl, r, c) != (r, c):
                    continue
                now = table_ops.cell(tbl, r, c).get("mar") or DEFAULT_CELL_MARGINS
                left, top, right, bottom = (n if v is None else v for v, n in zip(sides, now))
                table_ops.set_margins(tbl, (r, c, r, c), (left, top, right, bottom))
                changed += 1
        for r in range(r1, r2 + 1):  # a row grows where its text no longer fits
            table_ops.set_row_height(tbl, shape.w, r, r, float(tbl["rows"][r]["h"]))
        shape.h = table_ops.table_height(tbl)
    return {"shape_id": shape.id, "cells": changed}


@dataclass
class AutofitTableParams:
    """Set how wide the columns of a table are.

    ``contents`` makes them as wide as their text, and they follow it while the deck is
    open; ``window`` spreads the table over the content area of the slide; ``fixed``
    keeps the present widths.
    """

    slide: int
    shape_id: str
    mode: Fit


def autofit_table(session: DocumentSession, params: AutofitTableParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    shape = table_of(slide, params.shape_id)
    tbl = shape.tbl
    assert tbl is not None
    zone = placement.content_zone(s.presentation, slide)
    slide_w = float(s.presentation.w)
    left, area_w = (zone[0], zone[2]) if zone is not None else (slide_w * 0.1, slide_w * 0.8)
    with s.edit(kind="canvas"):
        if params.mode == "contents":
            shape.w = table_ops.fit_to_contents(tbl, max(area_w, shape.w))
        elif params.mode == "window":
            shape.w = table_ops.fit_to_width(tbl, shape.w, area_w)
            shape.x = left
        else:
            tbl["cols"] = [round(c, 2) for c in table_ops.scaled_cols(tbl, shape.w)]
            tbl.pop("fit", None)
        shape.h = table_ops.table_height(tbl)
    return {**shape_summary(shape), "mode": params.mode}


@dataclass
class AlignCellsParams:
    """Align the text of cells: ``horizontal``, ``vertical`` or both.

    ``rows`` and ``cols`` are ``[first, last]``; the whole table when left out.
    """

    slide: int
    shape_id: str
    horizontal: Literal["left", "center", "right", "justify"] | None = None
    vertical: Literal["top", "middle", "bottom"] | None = None
    rows: list[int] = field(default_factory=list)
    cols: list[int] = field(default_factory=list)


HALIGN_CODES = {"left": "l", "center": "ctr", "right": "r", "justify": "just"}


def align_cells(session: DocumentSession, params: AlignCellsParams) -> dict[str, Any]:
    s = lectern(session)
    shape = table_of(slide_of(s.presentation, params.slide), params.shape_id)
    tbl = shape.tbl
    assert tbl is not None
    if params.horizontal is None and params.vertical is None:
        raise invalid("give a horizontal alignment, a vertical one or both")
    n_rows, n_cols = table_ops.dims(tbl)
    r1, r2 = _span(params.rows, n_rows, "rows")
    c1, c2 = _span(params.cols, n_cols, "cols")
    with s.edit(kind="canvas"):
        if params.vertical is not None:
            table_ops.apply_valign(tbl, (r1, c1, r2, c2), params.vertical)
        if params.horizontal is not None:
            table_ops.apply_halign(tbl, (r1, c1, r2, c2), HALIGN_CODES[params.horizontal])
    return {"shape_id": shape.id, "horizontal": params.horizontal, "vertical": params.vertical}


@dataclass
class SplitCellsParams:
    """Split cells into ``into_rows`` x ``into_cols`` parts each.

    ``rows`` and ``cols`` pick the cells as ``[first, last]``. With ``merge_first`` they
    become one cell that is then split. The table keeps its width, and the text stays in
    the first part.
    """

    slide: int
    shape_id: str
    rows: list[int]
    cols: list[int]
    into_rows: int = 1
    into_cols: int = 2
    merge_first: bool = False


def split_cells(session: DocumentSession, params: SplitCellsParams) -> dict[str, Any]:
    s = lectern(session)
    shape = table_of(slide_of(s.presentation, params.slide), params.shape_id)
    now = shape.tbl
    assert now is not None
    if params.into_rows < 1 or params.into_cols < 1:
        raise invalid("a cell is split into at least one row and one column")
    n_rows, n_cols = table_ops.dims(now)
    r1, r2 = _span(params.rows, n_rows, "rows")
    c1, c2 = _span(params.cols, n_cols, "cols")
    tbl = copy.deepcopy(now)
    tbl["cols"] = table_ops.scaled_cols(tbl, shape.w)
    rect = table_ops.expand_to_merges(tbl, (r1, c1, r2, c2))
    if params.merge_first:
        rect = table_ops.merge(tbl, rect)
    origins = {
        table_ops.origin_of(tbl, r, c)
        for r in range(rect[0], rect[2] + 1)
        for c in range(rect[1], rect[3] + 1)
    }
    # From the last cell on: the grid lines a split adds do not move the cells before it.
    for r, c in sorted(origins, reverse=True):
        table_ops.split_into(tbl, r, c, params.into_rows, params.into_cols)
        rows, cols = table_ops.dims(tbl)
        if rows > MAX_ROWS or cols > MAX_COLS:
            raise invalid(
                f"a table has at most {MAX_ROWS} rows and {MAX_COLS} columns", rows=rows, cols=cols
            )
    table_ops.fit_rows(tbl, shape.w)
    with s.edit(kind="canvas"):
        now.clear()
        now.update(tbl)
        shape.h = table_ops.table_height(now)
    return {"shape_id": shape.id, "rows": rows, "cols": cols}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SHAPES)
    return [
        spec(
            "lectern.table.insert",
            "插入表格",
            insert_table,
            InsertTableParams,
            "Insert a table, optionally filled with text.",
        ),
        spec(
            "lectern.table.set_cell",
            "编辑表格",
            set_cells,
            SetCellsParams,
            "Replace the text of a block of cells.",
        ),
        spec(
            "lectern.table.add_row",
            "插入行",
            _lines("rows", True),
            TableLinesParams,
            "Insert rows before a row (or at the end).",
        ),
        spec(
            "lectern.table.add_col",
            "插入列",
            _lines("cols", True),
            TableLinesParams,
            "Insert columns before a column (or at the end).",
        ),
        spec(
            "lectern.table.delete_row",
            "删除行",
            _lines("rows", False),
            TableLinesParams,
            "Delete rows.",
        ),
        spec(
            "lectern.table.delete_col",
            "删除列",
            _lines("cols", False),
            TableLinesParams,
            "Delete columns.",
        ),
        spec(
            "lectern.table.set_style",
            "表格样式",
            set_style,
            SetTableStyleParams,
            "Apply a table style and its options (header row, banded rows, ...).",
        ),
        spec(
            "lectern.table.set_size",
            "单元格大小",
            set_size,
            TableSizeParams,
            "Set the height of rows and the width of columns.",
        ),
        spec(
            "lectern.table.set_margins",
            "单元格边距",
            set_margins,
            CellMarginsParams,
            "Set the margins around the text of cells.",
        ),
        spec(
            "lectern.table.autofit",
            "自动调整",
            autofit_table,
            AutofitTableParams,
            "Fit the columns to their contents or to the slide, or fix their widths.",
        ),
        spec(
            "lectern.table.align_cells",
            "对齐方式",
            align_cells,
            AlignCellsParams,
            "Align the text of cells horizontally and vertically.",
        ),
        spec(
            "lectern.table.split",
            "拆分单元格",
            split_cells,
            SplitCellsParams,
            "Split cells into rows and columns.",
        ),
    ]
