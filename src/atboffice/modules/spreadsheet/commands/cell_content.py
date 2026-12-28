# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.sparkline.*`` and ``ledger.text.convert_chinese`` (#970)."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import quote_sheet
from atboffice.modules.spreadsheet.commands._common import (
    Rect,
    a1,
    cell_sheet_of,
    cells_in,
    ledger,
    parse_rect,
    require_cells,
    scope_of,
    sheet_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet, pivot_table_error
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models import sparklines
from atboffice.utils.chinese_convert import convert_pieces

#: Most sparklines one command makes.
MAX_SPARKLINES = 10_000


@dataclass
class InsertSparklinesParams:
    """Insert > Sparklines: a small chart of a row or column of numbers inside a cell.

    Attributes:
        data: The numbers, such as ``B2:M9``; another sheet's as ``Sheet2!B2:M9``.
        location: The cells to put the sparklines in, one per row or column of ``data``.
        kind: ``line``, ``column``, or ``win_loss`` (only whether a number is above or
            below zero).
        sheet: Sheet of ``location``; the active sheet when omitted.
    """

    data: str
    location: str
    kind: Literal["line", "column", "win_loss"] = "line"
    sheet: str | None = None


@dataclass
class ClearSparklinesParams:
    """Remove the sparklines in a range.

    Attributes:
        range: The cells, in A1 notation.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    sheet: str | None = None


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, safe_tr(message), detail=detail)


def _sources(data: Rect, spots: list[tuple[int, int]], location: Rect) -> list[Rect]:
    """The part of ``data`` for each cell of the location."""
    r1, c1, r2, c2 = data
    rows, cols, count = r2 - r1 + 1, c2 - c1 + 1, len(spots)
    if location[0] != location[2] and location[1] != location[3]:
        raise _invalid("位置范围必须是一行或一列单元格。", location=a1(location))
    if count == 1 and (rows == 1 or cols == 1):
        return [data]
    by_row = [(r, c1, r, c2) for r in range(r1, r2 + 1)]
    by_col = [(r1, c, r2, c) for c in range(c1, c2 + 1)]
    upright = location[1] == location[3]  # a column of cells takes the rows first
    for parts in (by_row, by_col) if upright else (by_col, by_row):
        if len(parts) == count and count > 1:
            return parts
    raise _invalid(
        "数据范围的行数或列数必须与位置范围的单元格数相同。", data=a1(data), location=a1(location)
    )


def _put(session: DocumentSession, sheet: Any, groups: list[Any], action: str, label: str) -> None:
    before = sheet.sparklines

    def put(state: list[Any]) -> None:
        sheet.sparklines = copy.deepcopy(state)
        sheet.dirty = True

    put(groups)
    ledger(session).record_change(
        action, lambda: put(before), lambda: put(groups), label=safe_tr(label)
    )


def insert_sparklines(session: DocumentSession, params: InsertSparklinesParams) -> dict[str, Any]:
    """Body of ``ledger.sparkline.insert``."""
    from atboffice.modules.spreadsheet.tools.chart_builder import split_sheet_ref

    sheet = cell_sheet_of(session, params.sheet)
    if params.kind not in sparklines.KINDS:
        raise _invalid(f"kind must be one of {', '.join(sparklines.KINDS)}", kind=params.kind)
    name, local = split_sheet_ref(params.data)
    source = sheet_of(session, name) if name else sheet
    data = parse_rect(local.replace("$", ""), field="data")
    _name, spot = split_sheet_ref(params.location)
    if _name and _name.lower() != sheet.name.lower():
        raise _invalid("迷你图必须放在当前工作表中。", location=params.location)
    location = parse_rect(spot.replace("$", ""), field="location")
    require_cells(data, field="data")
    if (location[2] - location[0] + 1) * (location[3] - location[1] + 1) > MAX_SPARKLINES:
        raise _invalid("位置范围包含的单元格太多。", location=a1(location))
    check_sheet(sheet, "objects", rects=[location])
    spots = [
        (r, c)
        for r in range(location[0], location[2] + 1)
        for c in range(location[1], location[3] + 1)
    ]
    group = sparklines.new_group(params.kind)
    for (r, c), part in zip(spots, _sources(data, spots, location), strict=True):
        reference = f"{quote_sheet(source.name)}!{a1(part)}"
        group.items.append(sparklines.Sparkline(reference, a1((r, c, r, c))))
    taken = set(spots)
    kept, _count = sparklines.remove(sheet.sparklines, lambda r, c: (r, c) in taken)
    _put(session, sheet, [*kept, group], "insert_sparklines", "插入迷你图")
    return {"sheet": sheet.name, "location": a1(location), "count": len(spots)}


def clear_sparklines(session: DocumentSession, params: ClearSparklinesParams) -> dict[str, Any]:
    """Body of ``ledger.sparkline.clear``."""
    sheet = cell_sheet_of(session, params.sheet)
    r1, c1, r2, c2 = rect = parse_rect(params.range)
    kept, count = sparklines.remove(sheet.sparklines, lambda r, c: r1 <= r <= r2 and c1 <= c <= c2)
    if count:
        check_sheet(sheet, "objects", rects=[rect])
        _put(session, sheet, kept, "clear_sparklines", "清除迷你图")
    return {"sheet": sheet.name, "count": count}


# -- Review > Chinese Conversion --------------------------------------------------------


@dataclass
class ConvertChineseParams:
    """Convert the text in cells ``to`` "traditional" or "simplified" Chinese.

    Formulas and numbers stay as they are. Characters are converted one for one, so the
    formatting of parts of a cell stays.

    Attributes:
        to: ``traditional`` or ``simplified``.
        range: The cells, in A1 notation; the whole sheet when omitted.
        sheet: Sheet name; the active sheet when omitted.
    """

    to: Literal["traditional", "simplified"]
    range: str | None = None
    sheet: str | None = None


def convert_chinese(session: DocumentSession, params: ConvertChineseParams) -> dict[str, Any]:
    """Body of ``ledger.text.convert_chinese``."""
    if params.to not in ("traditional", "simplified"):
        raise _invalid('to must be "traditional" or "simplified"', to=params.to)
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    if params.range:
        rect = parse_rect(params.range)
        cells = [rc for rc in cells_in(sheet, rect) if rc in sheet.cells]
    else:
        cells = list(sheet.cells)
    changes: list[tuple[int, int, str, list[str]]] = []
    for r, c in cells:
        cell = sheet.cells[r, c]
        if cell.formula or not isinstance(cell.value, str) or not cell.value:
            continue
        value = convert_pieces([cell.value], params.to)[0]
        runs = convert_pieces([run.text for run in cell.rich_runs or ()], params.to)
        if value != cell.value or runs != [run.text for run in cell.rich_runs or ()]:
            changes.append((r, c, value, runs))
    if not changes:
        return {"sheet": sheet.name, "changed": 0}
    # The cells of a PivotTable stay: they are refused only when there is nothing else.
    own = [ch for ch in changes if pivot_table_error(sheet, [(ch[0], ch[1], ch[0], ch[1])]) is None]
    changes = own or changes
    spots = [(r, c) for r, c, _value, _runs in changes]
    check_sheet(sheet, rects=[(r, c, r, c) for r, c in spots], contents=True)
    rows, cols = [r for r, _c in spots], [c for _r, c in spots]
    scope = scope_of((min(rows), min(cols), max(rows), max(cols)))
    with led.undoable_edit("convert_chinese", sheet=sheet, scope=scope, label=safe_tr("简繁转换")):
        for r, c, value, runs in changes:
            cell = sheet.cells[r, c]
            cell.value = value
            if cell.rich_runs:
                new_runs = [run.clone() for run in cell.rich_runs]
                for run, text in zip(new_runs, runs, strict=True):
                    run.text = text
                cell.rich_runs = new_runs
        sheet.dirty = True
        led.recalculate(sheet, spots)
    return {"sheet": sheet.name, "changed": len(changes)}


def commands() -> list[CommandSpec]:
    """The sparkline and Chinese conversion commands."""
    rows: tuple[tuple[str, str, Any, type, str], ...] = (
        (
            "ledger.sparkline.insert",
            "插入迷你图",
            insert_sparklines,
            InsertSparklinesParams,
            "在单元格中插入折线、柱形或盈亏迷你图",
        ),
        (
            "ledger.sparkline.clear",
            "清除迷你图",
            clear_sparklines,
            ClearSparklinesParams,
            "清除区域中的迷你图",
        ),
        (
            "ledger.text.convert_chinese",
            "简繁转换",
            convert_chinese,
            ConvertChineseParams,
            "将单元格中的文字在简体中文和繁体中文之间转换",
        ),
    )
    return [
        CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=SPREADSHEET,
            summary=summary,
        )
        for name, label, run, model, summary in rows
    ]
