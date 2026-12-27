# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.data.*`` and ``ledger.name.*``: sorting, filtering and defined names (#690)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import abs_range_name, col_index, quote_sheet
from atboffice.modules.spreadsheet.commands._common import (
    a1,
    cell_sheet_of,
    ledger,
    parse_rect,
    recalc,
    require_cells,
    scope_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models import defined_names
from atboffice.modules.spreadsheet.models.filter_model import (
    AutoFilter,
    SortMergeError,
    clear_auto_filter,
    sort_sheet_range,
)


@dataclass
class SortKey:
    """One sort key.

    Attributes:
        column: Column letter inside the range (``"B"``).
        descending: Largest first.
    """

    column: str
    descending: bool = False


@dataclass
class SortParams:
    """Sort the rows of a range.

    Attributes:
        range: The rows to sort, header included when ``has_header``.
        keys: Up to three keys, most important first.
        has_header: The first row is a header and stays in place.
        case_sensitive: Sort upper and lower case apart.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    keys: list[SortKey] = field(default_factory=list)
    has_header: bool = False
    case_sensitive: bool = False
    sheet: str | None = None


@dataclass
class AutoFilterParams:
    """Turn AutoFilter on or off.

    Attributes:
        range: The table to filter, header row first; when one cell, the
            region of filled cells around it. Ignored when turning it off.
        enabled: On (True) or off (False).
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str = "A1"
    enabled: bool = True
    sheet: str | None = None


@dataclass
class DefineNameParams:
    """Define a name.

    Attributes:
        name: The name (letters, digits, ``_`` and ``.``; not a cell reference).
        range: The cells it refers to.
        sheet: The sheet of ``range``; the active sheet when omitted.
    """

    name: str
    range: str
    sheet: str | None = None


@dataclass
class DeleteNameParams:
    """Delete a workbook-level name.

    Attributes:
        name: The name to delete.
    """

    name: str


def sort(session: DocumentSession, params: SortParams) -> dict[str, Any]:
    """Body of ``ledger.data.sort``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    require_cells(rect)
    if not params.keys:
        raise CommandError(ERROR_INVALID_PARAMS, "Give at least one sort key")
    if len(params.keys) > 3:
        raise CommandError(ERROR_INVALID_PARAMS, "Sort takes at most three keys")
    r1, c1, r2, c2 = rect
    keys: list[tuple[int, bool]] = []
    for key in params.keys:
        letter = str(key.column).strip().upper()
        col = col_index(letter) if letter.isalpha() else -1
        if not c1 <= col <= c2:
            raise CommandError(
                ERROR_INVALID_PARAMS,
                f"Sort column {key.column!r} is outside {a1(rect)}",
                detail={"column": key.column},
            )
        keys.append((col, bool(key.descending)))
    check_sheet(sheet, "sort")
    try:
        with led.undoable_edit("sort", sheet=sheet, scope=scope_of(rect)) as target:
            sort_sheet_range(target, r1, c1, r2, c2, keys, params.has_header, params.case_sensitive)
            recalc(led, target, [(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)])
    except SortMergeError:
        raise CommandError(
            ERROR_INVALID_PARAMS, safe_tr("此操作要求合并单元格都具有相同大小。")
        ) from None
    return {"sheet": sheet.name, "range": a1(rect)}


def autofilter(session: DocumentSession, params: AutoFilterParams) -> dict[str, Any]:
    """Body of ``ledger.data.autofilter``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    check_sheet(sheet, "autoFilter")
    if not params.enabled:
        if sheet.auto_filter is None:
            return {"sheet": sheet.name, "enabled": False}
        with led.structure_edit("autofilter", label=safe_tr("自动筛选")):
            af = sheet.auto_filter
            if hasattr(af, "r1"):
                clear_auto_filter(sheet, af)
            sheet.auto_filter = None
            sheet.dirty = True
        return {"sheet": sheet.name, "enabled": False}
    rect = parse_rect(params.range)
    if rect[0] == rect[2] and rect[1] == rect[3]:
        rect = tuple(sheet.current_region(rect[0], rect[1]))  # type: ignore[assignment]
    with led.structure_edit("autofilter", label=safe_tr("自动筛选")):
        old = sheet.auto_filter
        if old is not None and hasattr(old, "r1"):
            clear_auto_filter(sheet, old)
        sheet.auto_filter = AutoFilter(r1=rect[0], c1=rect[1], r2=rect[2], c2=rect[3])
        sheet.dirty = True
    return {"sheet": sheet.name, "enabled": True, "range": a1(rect)}


def define_name(session: DocumentSession, params: DefineNameParams) -> dict[str, Any]:
    """Body of ``ledger.name.define``: a workbook-level name for a range."""
    led = ledger(session)
    name = params.name.strip()
    if not defined_names.is_valid_name(name):
        raise CommandError(
            ERROR_INVALID_PARAMS, safe_tr("输入的名称无效：{0}").format(name), detail={"name": name}
        )
    sheet = cell_sheet_of(session, params.sheet)
    r1, c1, r2, c2 = parse_rect(params.range)
    target = f"{quote_sheet(sheet.name)}!" + abs_range_name(
        {"r1": r1, "c1": c1, "r2": r2, "c2": c2}
    )
    with led.structure_edit("define_name", label=safe_tr("定义名称")) as workbook:
        defined_names.set_name(workbook, name, target)
    return {"name": name, "refers_to": target}


def delete_name(session: DocumentSession, params: DeleteNameParams) -> dict[str, Any]:
    """Body of ``ledger.name.delete``."""
    led = ledger(session)
    name = params.name.strip()
    if defined_names.lookup(led.workbook, name) is None:
        raise CommandError(
            ERROR_INVALID_PARAMS, f"No workbook-level name {name!r}", detail={"name": name}
        )
    with led.structure_edit("delete_name", label=safe_tr("删除名称")) as workbook:
        defined_names.delete_name(workbook, name)
    return {"deleted": name}


def commands() -> list[CommandSpec]:
    """The ``ledger.data.*`` and ``ledger.name.*`` commands."""
    return [
        CommandSpec(
            name="ledger.data.sort",
            label="排序",
            run=sort,
            params_model=SortParams,
            kind=SPREADSHEET,
            summary="按最多三个关键字对区域中的行排序",
        ),
        CommandSpec(
            name="ledger.data.autofilter",
            label="自动筛选",
            run=autofilter,
            params_model=AutoFilterParams,
            kind=SPREADSHEET,
            summary="打开或关闭自动筛选",
        ),
        CommandSpec(
            name="ledger.name.define",
            label="定义名称",
            run=define_name,
            params_model=DefineNameParams,
            kind=SPREADSHEET,
            summary="为区域定义工作簿级名称",
        ),
        CommandSpec(
            name="ledger.name.delete",
            label="删除名称",
            run=delete_name,
            params_model=DeleteNameParams,
            kind=SPREADSHEET,
            summary="删除工作簿级名称",
        ),
    ]
