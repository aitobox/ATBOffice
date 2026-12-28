# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.cell.*``: cell content commands (#690).

Values are entered the way typing them into a cell enters them: ``"=SUM(A1:A3)"``
is a formula, ``"12%"`` a percentage, ``"2026/12/17"`` a date, and a leading
apostrophe keeps text as text. Numbers, booleans and None are stored as they
are. Formulas that read a changed cell are recalculated before the command
returns, so the next read sees current values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.spreadsheet.calc.parser import ParseError, parse
from atboffice.modules.spreadsheet.commands._common import (
    Rect,
    a1,
    cell_count,
    cell_sheet_of,
    cells_in,
    ledger,
    parse_rect,
    recalc,
    require_cells,
    scope_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.models.typed_input import parse_entry


def write_entry(sheet: SheetDataModel, r: int, c: int, value: Any) -> None:
    """Put ``value`` into cell (r, c) as if it had been typed there.

    Raises:
        CommandError: ``invalid_params`` for a formula that does not parse.
    """
    if isinstance(value, str) and value.startswith("="):
        write_formula(sheet, r, c, value)
        return
    entry_format: str | None = None
    quote = False
    if isinstance(value, str):
        parsed, entry_format = parse_entry(value)
        quote = value.startswith("'")
        if isinstance(parsed, str) and not quote:
            parsed = value  # keep intentional whitespace on text
    else:
        parsed = value
    cell = sheet.get_cell(r, c)
    if cell is None:
        if parsed is None:
            return
        cell = sheet.new_cell(r, c)
        sheet.set_cell(r, c, cell)
    if entry_format and cell.format_code == "General":
        cell.format_code = entry_format
    cell.value = parsed
    cell.quote_prefix = quote
    cell.formula = None
    cell.cached_value = None
    cell.spill_origin = None
    cell.rich_runs = None
    sheet.dirty = True


def write_formula(sheet: SheetDataModel, r: int, c: int, text: str) -> None:
    """Put the formula ``text`` (with or without its ``=``) into cell (r, c).

    Raises:
        CommandError: ``invalid_params`` when it does not parse.
    """
    body = text[1:].strip() if text.startswith("=") else text.strip()
    try:
        parse(body)
    except ParseError as exc:
        from atboffice.modules.spreadsheet.calc.references import cell_name

        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"Formula in {cell_name(r, c)} does not parse: {exc}",
            detail={"cell": cell_name(r, c), "formula": text},
        ) from None
    cell = sheet.get_cell(r, c)
    if cell is None:
        cell = sheet.new_cell(r, c)
        sheet.set_cell(r, c, cell)
    cell.formula = body
    cell.value = None
    cell.cached_value = None
    cell.spill_origin = None
    cell.rich_runs = None
    cell.quote_prefix = False
    sheet.dirty = True


def _target(rect: Rect, values: list[list[Any]], field_name: str) -> tuple[Rect, list[list[Any]]]:
    """Where ``values`` go: from the range's first cell, or repeated over a larger range."""
    if not values or not all(isinstance(row, list) for row in values):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{field_name} must be a list of rows, e.g. [[1, 2], [3, 4]]",
            detail={field_name: values},
        )
    width = max(len(row) for row in values)
    if width == 0:
        raise CommandError(ERROR_INVALID_PARAMS, f"{field_name} has no values")
    r1, c1, r2, c2 = rect
    single = (r1, c1) == (r2, c2)
    if single:
        return (r1, c1, r1 + len(values) - 1, c1 + width - 1), values
    if len(values) == 1 and width == 1:
        require_cells(rect)
        return rect, [[values[0][0]] * (c2 - c1 + 1) for _ in range(r2 - r1 + 1)]
    if (len(values), width) != (r2 - r1 + 1, c2 - c1 + 1):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{field_name} has {len(values)}x{width} values but the range {a1(rect)} "
            f"is {r2 - r1 + 1}x{c2 - c1 + 1}",
            detail={"range": a1(rect)},
        )
    return rect, values


@dataclass
class SetValuesParams:
    """Enter values into cells.

    Attributes:
        range: Where the values go: their top-left cell (``"B2"``), or a range
            of the same shape. A single value fills a larger range.
        values: Rows of values. Text is read as if typed (``"=A1*2"``,
            ``"12%"``, ``"2026/12/17"``); numbers, booleans and None are stored
            as they are.
        sheet: Sheet name; the active sheet when omitted.
        recalculate: Recalculate formulas that read the changed cells.
    """

    range: str
    values: list[list[Any]] = field(default_factory=list)
    sheet: str | None = None
    recalculate: bool = True


@dataclass
class SetFormulasParams:
    """Enter formulas into cells.

    Attributes:
        range: Top-left cell, or a range of the same shape as ``formulas``. A
            single formula fills a larger range unchanged.
        formulas: Rows of formulas, with or without a leading ``=``.
        sheet: Sheet name; the active sheet when omitted.
        recalculate: Recalculate the new formulas and what reads them.
    """

    range: str
    formulas: list[list[str]] = field(default_factory=list)
    sheet: str | None = None
    recalculate: bool = True


@dataclass
class ClearParams:
    """Clear cells.

    Attributes:
        range: The cells to clear.
        what: ``contents`` (values and formulas), ``formats``, ``comments``,
            ``hyperlinks`` or ``all``.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    what: Literal["contents", "formats", "comments", "hyperlinks", "all"] = "contents"
    sheet: str | None = None


@dataclass
class FillSeriesParams:
    """Fill a range from its first row or column.

    Attributes:
        range: The range to fill, first cell(s) included.
        direction: ``down`` fills each column from its top cell, ``right`` each
            row from its left cell.
        step: Increment for numbers; when omitted it is the difference of the
            first two cells if both are numbers, otherwise 1. Text is copied.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    direction: Literal["down", "right"] = "down"
    step: float | None = None
    sheet: str | None = None


@dataclass
class MergeParams:
    """Merge or unmerge cells.

    Attributes:
        range: The cells to merge, or whose merges to remove.
        center: Centre the merged cell's content (Merge and Center).
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    center: bool = True
    sheet: str | None = None


def set_values(session: DocumentSession, params: SetValuesParams) -> dict[str, Any]:
    """Body of ``ledger.cell.set_values``."""
    rect, values = _target(parse_rect(params.range), params.values, "values")
    return _write(session, params.sheet, rect, values, write_entry, "edit", params.recalculate)


def set_formulas(session: DocumentSession, params: SetFormulasParams) -> dict[str, Any]:
    """Body of ``ledger.cell.set_formulas``."""
    rect, formulas = _target(parse_rect(params.range), params.formulas, "formulas")
    for row in formulas:
        for text in row:
            if not isinstance(text, str) or not text.strip():
                raise CommandError(
                    ERROR_INVALID_PARAMS,
                    "formulas must be non-empty text",
                    detail={"formula": text},
                )
    return _write(session, params.sheet, rect, formulas, write_formula, "edit", params.recalculate)


def _write(
    session: DocumentSession,
    sheet_name: str | None,
    rect: Rect,
    rows: list[list[Any]],
    put: Any,
    action: str,
    recalculate: bool,
) -> dict[str, Any]:
    led = ledger(session)
    sheet = cell_sheet_of(session, sheet_name)
    check_sheet(sheet, rects=[rect], contents=True)
    r1, c1 = rect[0], rect[1]
    changed: list[tuple[int, int]] = []
    with led.undoable_edit(action, sheet=sheet, scope=scope_of(rect)) as target:
        for dr, row in enumerate(rows):
            for dc, value in enumerate(row):
                put(target, r1 + dr, c1 + dc, value)
                changed.append((r1 + dr, c1 + dc))
        if recalculate:
            recalc(led, target, changed)
    return {"sheet": sheet.name, "range": a1(rect), "cells": len(changed)}


def clear(session: DocumentSession, params: ClearParams) -> dict[str, Any]:
    """Body of ``ledger.cell.clear``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    what = params.what
    check_sheet(
        sheet,
        "formatCells" if what == "formats" else None,
        rects=[rect],
        contents=what in ("contents", "all"),
    )
    r1, c1, r2, c2 = rect
    keys = [key for key in cells_in(sheet, rect) if key in sheet.cells]
    with led.undoable_edit("clear", sheet=sheet, scope=scope_of(rect)) as target:
        blank = CellData()
        for key in keys:
            cell = target.cells[key]
            if what in ("contents", "all"):
                cell.value = None
                cell.formula = None
                cell.cached_value = None
                cell.spill_origin = None
                cell.rich_runs = None
                cell.quote_prefix = False
            if what in ("formats", "all"):
                content = (cell.value, cell.formula, cell.cached_value, cell.rich_runs)
                fresh = blank.clone()
                fresh.value, fresh.formula, fresh.cached_value, fresh.rich_runs = content
                target.cells[key] = fresh
        if what in ("comments", "all"):
            for key in [k for k in target.comments if r1 <= k[0] <= r2 and c1 <= k[1] <= c2]:
                target.delete_comment(*key)
        if what in ("hyperlinks", "all"):
            target.links = [
                lk
                for lk in target.links
                if not (
                    isinstance(lk, dict)
                    and r1 <= int(lk.get("r", -1)) <= r2
                    and c1 <= int(lk.get("c", -1)) <= c2
                )
            ]
        if what == "all":
            for key in keys:
                target.cells.pop(key, None)
        target.dirty = True
        if what in ("contents", "all"):
            recalc(led, target, keys)
    return {"sheet": sheet.name, "range": a1(rect), "cleared": what}


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def fill_series(session: DocumentSession, params: FillSeriesParams) -> dict[str, Any]:
    """Body of ``ledger.cell.fill_series``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    require_cells(rect)
    check_sheet(sheet, rects=[rect], contents=True)
    r1, c1, r2, c2 = rect
    down = params.direction == "down"
    lines = range(c1, c2 + 1) if down else range(r1, r2 + 1)
    length = r2 - r1 + 1 if down else c2 - c1 + 1
    changed: list[tuple[int, int]] = []

    def at(line: int, i: int) -> tuple[int, int]:
        return (r1 + i, line) if down else (line, c1 + i)

    with led.undoable_edit("fill", sheet=sheet, scope=scope_of(rect)) as target:
        for line in lines:
            first = target.get_cell(*at(line, 0))
            second = target.get_cell(*at(line, 1)) if length > 1 else None
            start = first.value if first is not None else None
            if start is None:
                continue
            step = params.step
            if step is None:
                nxt = second.value if second is not None else None
                step = nxt - start if _is_number(start) and _is_number(nxt) else 1
            for i in range(1, length):
                r, c = at(line, i)
                value = start + step * i if _is_number(start) else start
                if _is_number(value) and float(value).is_integer() and isinstance(start, int):
                    value = int(value)
                write_entry(target, r, c, value)
                if first is not None:
                    target.cells[(r, c)].format_code = first.format_code
                changed.append((r, c))
        recalc(led, target, changed)
    return {"sheet": sheet.name, "range": a1(rect), "cells": len(changed)}


def merge(session: DocumentSession, params: MergeParams) -> dict[str, Any]:
    """Body of ``ledger.cell.merge``: keep the top-left value, as Excel does."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    require_cells(rect)
    check_sheet(sheet, "formatCells", rects=[rect], contents=True)
    r1, c1, r2, c2 = rect
    if cell_count(rect) < 2:
        raise CommandError(ERROR_INVALID_PARAMS, "Merging needs at least two cells")
    dropped: list[str] = []
    with led.undoable_edit("merge", sheet=sheet, scope=scope_of(rect)) as target:
        for (r, c), cell in list(target.cells.items()):
            if r1 <= r <= r2 and c1 <= c <= c2 and (r, c) != (r1, c1):
                if cell.formula or cell.value not in (None, ""):
                    from atboffice.modules.spreadsheet.calc.references import cell_name

                    dropped.append(cell_name(r, c))
                    cell.value = cell.formula = cell.cached_value = cell.rich_runs = None
        target.add_merge(r1, c1, r2, c2)
        if params.center:
            target.format_range(
                r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "align_h", "center")
            )
        recalc(led, target, [(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)])
    result: dict[str, Any] = {"sheet": sheet.name, "range": a1(rect)}
    if dropped:
        result["dropped_values"] = dropped
    return result


def unmerge(session: DocumentSession, params: MergeParams) -> dict[str, Any]:
    """Body of ``ledger.cell.unmerge``: remove every merge overlapping the range."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    check_sheet(sheet, "formatCells", rects=[rect])
    r1, c1, r2, c2 = rect

    def overlaps(m: tuple[int, int, int, int]) -> bool:
        return not (m[2] < r1 or m[0] > r2 or m[3] < c1 or m[1] > c2)

    removed = [m for m in sheet.merges if overlaps(m)]
    with led.undoable_edit("unmerge", sheet=sheet, scope=scope_of(rect)) as target:
        target.merges = [m for m in target.merges if not overlaps(m)]
        target.dirty = True
    return {"sheet": sheet.name, "unmerged": [a1(m) for m in removed]}


def commands() -> list[CommandSpec]:
    """The ``ledger.cell.*`` commands."""
    return [
        CommandSpec(
            name="ledger.cell.set_values",
            label="输入",
            run=set_values,
            params_model=SetValuesParams,
            kind=SPREADSHEET,
            summary="向单元格输入值（与键入相同：以 = 开头为公式）",
        ),
        CommandSpec(
            name="ledger.cell.set_formulas",
            label="输入公式",
            run=set_formulas,
            params_model=SetFormulasParams,
            kind=SPREADSHEET,
            summary="向单元格输入公式",
        ),
        CommandSpec(
            name="ledger.cell.clear",
            label="清除",
            run=clear,
            params_model=ClearParams,
            kind=SPREADSHEET,
            summary="清除单元格的内容、格式、批注或超链接",
        ),
        CommandSpec(
            name="ledger.cell.fill_series",
            label="填充序列",
            run=fill_series,
            params_model=FillSeriesParams,
            kind=SPREADSHEET,
            summary="从首行或首列向下或向右填充序列",
        ),
        CommandSpec(
            name="ledger.cell.merge",
            label="合并单元格",
            run=merge,
            params_model=MergeParams,
            kind=SPREADSHEET,
            summary="合并单元格（只保留左上角的值），可居中",
        ),
        CommandSpec(
            name="ledger.cell.unmerge",
            label="取消单元格合并",
            run=unmerge,
            params_model=MergeParams,
            kind=SPREADSHEET,
            summary="取消与区域重叠的合并单元格",
        ),
    ]
