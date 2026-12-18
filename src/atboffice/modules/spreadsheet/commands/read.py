# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Read-only ``ledger.read.*`` commands and ``ledger.calc.recalculate`` (#691, Epic #687 L4).

The read commands never record undo or bump the revision, so a script or an
agent can look at a workbook as often as it likes. Values are the ones the
last recalculation left; every editing command recalculates what it touched
before it returns, so a read straight after an edit sees the new results
without a window or a paint.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.spreadsheet.calc.references import cell_name
from atboffice.modules.spreadsheet.commands._common import (
    Rect,
    a1,
    cell_count,
    is_whole_lines,
    ledger,
    parse_rect,
    plain,
    sheet_of,
)
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel
from atboffice.modules.spreadsheet.models.special_cells import used_range

SPREADSHEET = "spreadsheet"

#: Most cells one ``ledger.read.range`` returns; read a large sheet in blocks.
MAX_READ_CELLS = 10_000

ReadPart = Literal["values", "formulas", "text", "formats", "styles"]
DEFAULT_PARTS: tuple[ReadPart, ...] = ("values", "formulas", "text", "formats")

LookIn = Literal["values", "formulas"]

_DEFAULT = CellData()


def _hidden_state(sheet: SheetDataModel) -> str:
    state = sheet.extra.get("sheet_state")
    return state if state in ("hidden", "veryHidden") else "visible"


def _used(sheet: SheetDataModel) -> Rect | None:
    return used_range(sheet)


# -- ledger.read.sheets ------------------------------------------------------------


def read_sheets(session: DocumentSession, _params: Any) -> dict[str, Any]:
    """Every sheet, in tab order, with its used range."""
    workbook = ledger(session).workbook
    active = workbook.active_sheet_index
    sheets = []
    for index, sheet in enumerate(workbook.sheets):
        rect = _used(sheet)
        protection = sheet.protection or {}
        sheets.append(
            {
                "name": sheet.name,
                "index": index,
                "active": index == active,
                "state": _hidden_state(sheet),
                "used_range": a1(rect) if rect else None,
                "protected": bool(protection.get("enabled"))
                or bool(getattr(sheet, "protected", False)),
            }
        )
    return {"sheets": sheets, "active": workbook.active_sheet.name}


# -- ledger.read.used_range --------------------------------------------------------


@dataclass
class UsedRangeParams:
    """Find the part of a sheet that holds values or formulas.

    Attributes:
        sheet: Sheet name; the active sheet when omitted.
    """

    sheet: str | None = None


def read_used_range(session: DocumentSession, params: UsedRangeParams) -> dict[str, Any]:
    """The smallest rectangle holding every value and formula of the sheet."""
    sheet = sheet_of(session, params.sheet)
    rect = _used(sheet)
    if rect is None:
        return {"sheet": sheet.name, "range": None, "rows": 0, "columns": 0}
    return {
        "sheet": sheet.name,
        "range": a1(rect),
        "rows": rect[2] - rect[0] + 1,
        "columns": rect[3] - rect[1] + 1,
    }


# -- ledger.read.range -------------------------------------------------------------


@dataclass
class ReadRangeParams:
    """Read the cells of a range.

    Attributes:
        range: A1 range (``A1:C10``, ``B:B``, ``3:3``). Whole rows or columns
            are cut to the sheet's used range.
        sheet: Sheet name; the active sheet when omitted.
        include: What to return for each cell: ``values`` (the calculated
            value), ``formulas`` (``=SUM(A1:A3)``, or None for a constant),
            ``text`` (the value as the grid shows it, number format applied),
            ``formats`` (number format codes) and ``styles`` (font, fill,
            alignment and borders that differ from the default, or None).
    """

    range: str
    sheet: str | None = None
    include: list[ReadPart] = field(default_factory=lambda: list(DEFAULT_PARTS))


def _clip(sheet: SheetDataModel, rect: Rect) -> Rect | None:
    if not is_whole_lines(sheet, rect):
        return rect
    used = _used(sheet)
    if used is None:
        return None
    r1, c1 = max(rect[0], used[0]), max(rect[1], used[1])
    r2, c2 = min(rect[2], used[2]), min(rect[3], used[3])
    if r1 > r2 or c1 > c2:
        return None
    return (r1, c1, r2, c2)


def _border(style: Any) -> str | None:
    if style is None:
        return None
    name = getattr(style, "style", None)
    return str(name) if name and name != "none" else None


def style_summary(cell: CellData | None) -> dict[str, Any] | None:
    """The cell's font, fill, alignment and borders where they differ from the default."""
    if cell is None:
        return None
    out: dict[str, Any] = {}
    for attr in (
        "bold",
        "italic",
        "underline",
        "strike",
        "font_size",
        "font_family",
        "fg_color",
        "bg_color",
        "align_h",
        "align_v",
        "indent",
        "wrap_text",
    ):
        value = getattr(cell, attr)
        if value != getattr(_DEFAULT, attr):
            out[attr] = plain(value)
    borders = {
        edge: name
        for edge in ("top", "bottom", "left", "right")
        if (name := _border(getattr(cell, f"border_{edge}")))
    }
    if borders:
        out["borders"] = borders
    if not cell.locked:
        out["locked"] = False
    return out or None


def _formula_of(cell: CellData | None) -> str | None:
    if cell is None or not cell.formula:
        return None
    return "=" + cell.formula


def read_range(session: DocumentSession, params: ReadRangeParams) -> dict[str, Any]:
    """Values, formulas, shown text, number formats and styles of a range, row by row."""
    sheet = sheet_of(session, params.sheet)
    parts = list(dict.fromkeys(params.include or DEFAULT_PARTS))
    rect = _clip(sheet, parse_rect(params.range))
    if rect is None:
        out: dict[str, Any] = {"sheet": sheet.name, "range": None, "rows": 0, "columns": 0}
        out.update({part: [] for part in parts})
        return out
    if cell_count(rect) > MAX_READ_CELLS:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"range {a1(rect)} covers more than {MAX_READ_CELLS} cells; read it in parts",
            detail={"range": a1(rect), "max_cells": MAX_READ_CELLS},
        )
    r1, c1, r2, c2 = rect
    grids: dict[str, list[list[Any]]] = {part: [] for part in parts}
    for r in range(r1, r2 + 1):
        rows: dict[str, list[Any]] = {part: [] for part in parts}
        for c in range(c1, c2 + 1):
            cell = sheet.cells.get((r, c))
            for part in parts:
                if part == "values":
                    rows[part].append(plain(cell.get_display_value()) if cell else None)
                elif part == "formulas":
                    rows[part].append(_formula_of(cell))
                elif part == "text":
                    rows[part].append(sheet.get_formatted_text(r, c))
                elif part == "formats":
                    rows[part].append(cell.format_code if cell else "General")
                elif part == "styles":
                    rows[part].append(style_summary(cell))
        for part in parts:
            grids[part].append(rows[part])
    result: dict[str, Any] = {
        "sheet": sheet.name,
        "range": a1(rect),
        "rows": r2 - r1 + 1,
        "columns": c2 - c1 + 1,
    }
    result.update(grids)
    return result


# -- ledger.read.find --------------------------------------------------------------


@dataclass
class FindParams:
    """Find cells whose value or formula contains some text.

    Attributes:
        query: Text to look for.
        sheet: Sheet to search; every sheet when omitted.
        look_in: ``values`` matches the shown text of each cell; ``formulas``
            matches the formula of a formula cell and the value of the others.
        match_case: Whether upper and lower case must match.
        whole_cell: Whether the whole cell must equal ``query``.
        limit: Most matches to return (1 to 1000).
    """

    query: str
    sheet: str | None = None
    look_in: LookIn = "values"
    match_case: bool = False
    whole_cell: bool = False
    limit: int = 100


def _searched_text(sheet: SheetDataModel, r: int, c: int, look_in: str) -> str:
    cell = sheet.cells[(r, c)]
    if look_in == "formulas" and cell.formula:
        return "=" + cell.formula
    if look_in == "formulas":
        value = cell.value
        return "" if value is None else str(value)
    return sheet.get_formatted_text(r, c)


def read_find(session: DocumentSession, params: FindParams) -> dict[str, Any]:
    """Cells whose value or formula matches ``query``, row by row on each sheet."""
    if not params.query:
        raise CommandError(ERROR_INVALID_PARAMS, "query is empty", detail={"query": ""})
    if not 1 <= params.limit <= 1000:
        raise CommandError(
            ERROR_INVALID_PARAMS, "limit must be between 1 and 1000", detail={"limit": params.limit}
        )
    workbook = ledger(session).workbook
    sheets = [sheet_of(session, params.sheet)] if params.sheet else list(workbook.sheets)
    needle = params.query if params.match_case else params.query.casefold()
    matches: list[dict[str, Any]] = []
    truncated = False
    for sheet in sheets:
        for r, c in sorted(sheet.cells):
            text = _searched_text(sheet, r, c, params.look_in)
            if not text:
                continue
            hay = text if params.match_case else text.casefold()
            if not (hay == needle if params.whole_cell else needle in hay):
                continue
            if len(matches) >= params.limit:
                truncated = True
                break
            cell = sheet.cells[(r, c)]
            matches.append(
                {
                    "sheet": sheet.name,
                    "cell": cell_name(r, c),
                    "value": plain(cell.get_display_value()),
                    "text": sheet.get_formatted_text(r, c),
                    "formula": _formula_of(cell),
                }
            )
        if truncated:
            break
    return {"matches": matches, "count": len(matches), "truncated": truncated}


# -- ledger.calc.recalculate -------------------------------------------------------


@dataclass
class RecalculateParams:
    """Recalculate every formula of the workbook.

    Attributes:
        force: Recalculate even when the workbook calculates manually (F9).
    """

    force: bool = True


def recalculate(session: DocumentSession, params: RecalculateParams) -> dict[str, Any]:
    """Recalculate the whole workbook, after edits made with ``recalculate: false``."""
    workbook = ledger(session).workbook
    workbook.recalculate(force=params.force)
    workbook.dirty = True
    return {"recalculated": True}


def commands() -> list[CommandSpec]:
    """The read commands and the explicit recalculation."""
    return [
        CommandSpec(
            name="ledger.read.sheets",
            label="读取工作表列表",
            run=read_sheets,
            kind=SPREADSHEET,
            summary="列出工作表及其已用区域",
            read_only=True,
        ),
        CommandSpec(
            name="ledger.read.used_range",
            label="读取已用区域",
            run=read_used_range,
            params_model=UsedRangeParams,
            kind=SPREADSHEET,
            summary="工作表中有值或公式的最小区域",
            read_only=True,
        ),
        CommandSpec(
            name="ledger.read.range",
            label="读取区域",
            run=read_range,
            params_model=ReadRangeParams,
            kind=SPREADSHEET,
            summary="读取区域的值、公式、显示文本、数字格式和样式",
            read_only=True,
        ),
        CommandSpec(
            name="ledger.read.find",
            label="查找",
            run=read_find,
            params_model=FindParams,
            kind=SPREADSHEET,
            summary="查找值或公式包含某段文字的单元格",
            read_only=True,
        ),
        CommandSpec(
            name="ledger.calc.recalculate",
            label="重新计算",
            run=recalculate,
            params_model=RecalculateParams,
            kind=SPREADSHEET,
            summary="重新计算整个工作簿的所有公式",
            undoable=False,
        ),
    ]
