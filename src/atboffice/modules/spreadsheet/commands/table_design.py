# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Commands behind Table Tools > Design, Formulas > Defined Names and Data > Outline (#881).

- ``ledger.table.rename``, ``ledger.table.resize``, ``ledger.table.header_row``
- ``ledger.name.create_from_selection``
- ``ledger.data.refresh_all``
- ``ledger.outline.settings``
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import (
    Rect,
    a1,
    cell_sheet_of,
    ledger,
    parse_rect,
    require_cells,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.commands.sheet_tools import find_table
from atboffice.modules.spreadsheet.models import defined_names, outline
from atboffice.modules.spreadsheet.tools import table_design, tables


@dataclass
class RenameTableParams:
    """Rename a table; formulas that use it follow.

    Attributes:
        table: Table name (any case).
        name: The new name: letters, digits, ``_`` and ``.``, unlike a cell reference.
        sheet: Sheet holding the table; empty searches every sheet.
    """

    table: str
    name: str
    sheet: str = ""


@dataclass
class ResizeTableParams:
    """Give a table another range.

    Attributes:
        table: Table name (any case).
        range: The new range, header row included. The header row stays where it is.
        sheet: Sheet holding the table; empty searches every sheet.
    """

    table: str
    range: str
    sheet: str = ""


@dataclass
class HeaderRowParams:
    """Table Style Options > Header Row.

    Attributes:
        table: Table name (any case).
        show: Show the header row.
        sheet: Sheet holding the table; empty searches every sheet.
    """

    table: str
    show: bool = True
    sheet: str = ""


@dataclass
class CreateNamesParams:
    """Create from Selection: name each row or column after the label at its edge.

    Attributes:
        range: The cells, labels included.
        top_row: Labels are in the top row.
        left_column: Labels are in the left column.
        bottom_row: Labels are in the bottom row.
        right_column: Labels are in the right column.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    top_row: bool = False
    left_column: bool = False
    bottom_row: bool = False
    right_column: bool = False
    sheet: str | None = None


@dataclass
class RefreshAllParams:
    """Refresh every PivotTable of the workbook and calculate it again."""


@dataclass
class OutlineSettingsParams:
    """Where the summary rows and columns of an outline are. None keeps a setting.

    Attributes:
        summary_below: Summary rows are below the detail (else above it).
        summary_right: Summary columns are to the right of the detail (else to its left).
        sheet: Sheet name; the active sheet when omitted.
    """

    summary_below: bool | None = None
    summary_right: bool | None = None
    sheet: str | None = None


def _refused(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, safe_tr(message), detail=detail)


def rename_table(session: DocumentSession, params: RenameTableParams) -> dict[str, Any]:
    """Body of ``ledger.table.rename``."""
    sheet, table = find_table(session, params.table, params.sheet)
    name = params.name.strip()
    if name == table.display_name == table.name:
        return {"sheet": sheet.name, "table": name}
    try:
        with ledger(session).structure_edit("rename_table", label=safe_tr("重命名表")) as workbook:
            table_design.rename_table(workbook, table, name)
    except table_design.TableNameError as exc:
        taken = exc.reason == "taken"
        raise _refused(
            "已有同名的表或名称，请使用其他名称。" if taken else "输入的表名称无效。", name=name
        ) from None
    return {"sheet": sheet.name, "table": name}


def resize_table(session: DocumentSession, params: ResizeTableParams) -> dict[str, Any]:
    """Body of ``ledger.table.resize``."""
    sheet, table = find_table(session, params.table, params.sheet)
    check_sheet(sheet, "formatCells")
    rect = parse_rect(params.range)
    require_cells(rect)
    try:
        with ledger(session).structure_edit("resize_table", label=safe_tr("调整表格大小")) as book:
            table_design.resize_table(book, sheet, table, rect)
    except table_design.TableResizeError:
        raise _refused(
            "新区域必须与原表格重叠，标题行必须保持在同一行，并且至少包含一行数据。", range=a1(rect)
        ) from None
    except tables.TableOverlapError:
        raise _refused("表格不能与其他表格或合并单元格重叠。", range=a1(rect)) from None
    return {
        "sheet": sheet.name,
        "table": table.name,
        "range": a1((table.r1, table.c1, table.r2, table.c2)),
    }


def header_row(session: DocumentSession, params: HeaderRowParams) -> dict[str, Any]:
    """Body of ``ledger.table.header_row``."""
    sheet, table = find_table(session, params.table, params.sheet)
    check_sheet(sheet, "formatCells")
    try:
        with ledger(session).structure_edit("table_header_row", label=safe_tr("标题行")):
            table_design.show_header_row(sheet, table, params.show)
    except table_design.HeaderRowError:
        raise _refused("表格上方没有空行，无法显示标题行。", table=table.name) from None
    return {
        "sheet": sheet.name,
        "table": table.name,
        "header_row": table.has_header,
        "range": a1((table.r1, table.c1, table.r2, table.c2)),
    }


def _name_from(label: Any) -> str:
    """A label as a name: characters a name cannot have become ``_``, as in Excel."""
    text = re.sub(r"[^\w.\\]", "_", str(label if label is not None else "").strip())
    if text and not re.match(r"[^\W\d]|[\\_]", text):
        text = f"_{text}"
    if text and not defined_names.is_valid_name(text):
        text = f"{text}_"
    return text if defined_names.is_valid_name(text) else ""


def _labelled(sheet: Any, rect: Rect, params: CreateNamesParams) -> list[tuple[str, Rect]]:
    """(name, range) for each label at the chosen edges of ``rect``."""
    r1, c1, r2, c2 = rect
    top, bottom = r1 + params.top_row, r2 - params.bottom_row
    left, right = c1 + params.left_column, c2 - params.right_column
    found: list[tuple[str, Rect]] = []
    if top <= bottom:
        for on, row in ((params.top_row, r1), (params.bottom_row, r2)):
            for c in range(left, right + 1) if on else ():
                found.append((_name_from(sheet.get_formatted_text(row, c)), (top, c, bottom, c)))
    if left <= right:
        for on, col in ((params.left_column, c1), (params.right_column, c2)):
            for r in range(top, bottom + 1) if on else ():
                found.append((_name_from(sheet.get_formatted_text(r, col)), (r, left, r, right)))
    return [(name, box) for name, box in found if name]


def create_names(session: DocumentSession, params: CreateNamesParams) -> dict[str, Any]:
    """Body of ``ledger.name.create_from_selection``."""
    from atboffice.modules.spreadsheet.calc.references import abs_range_name, quote_sheet

    if not (params.top_row or params.left_column or params.bottom_row or params.right_column):
        raise _refused("请至少选择一个包含名称的位置。")
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    require_cells(rect)
    found = _labelled(sheet, rect, params)
    if not found:
        raise _refused("所选区域的边缘没有可用作名称的文字。", range=a1(rect))
    created: dict[str, str] = {}
    with ledger(session).structure_edit("create_names", label=safe_tr("根据所选内容创建")) as book:
        for name, (r1, c1, r2, c2) in found:
            box = {"r1": r1, "c1": c1, "r2": r2, "c2": c2}
            created[name] = f"{quote_sheet(sheet.name)}!{abs_range_name(box)}"
            defined_names.set_name(book, name, created[name])
    return {"sheet": sheet.name, "names": created}


def refresh_all(session: DocumentSession, params: RefreshAllParams) -> dict[str, Any]:
    """Body of ``ledger.data.refresh_all``."""
    from atboffice.modules.spreadsheet.calc.pivots import refresh_pivot_report
    from atboffice.modules.spreadsheet.tools.chart_builder import sync_pivot_charts

    led = ledger(session)
    refreshed = 0
    failed: list[str] = []
    with led.structure_edit("refresh_all", label=safe_tr("全部刷新")) as workbook:
        for sheet in workbook.sheets:
            for report in list(getattr(sheet, "pivot_reports", None) or []):
                if refresh_pivot_report(workbook, report):
                    sync_pivot_charts(workbook, report)
                    refreshed += 1
                else:
                    failed.append(str(getattr(report, "name", "") or sheet.name))
        workbook.recalculate(force=True)
    return {"pivot_tables": refreshed, "failed": failed}


def outline_settings(session: DocumentSession, params: OutlineSettingsParams) -> dict[str, Any]:
    """Body of ``ledger.outline.settings``."""
    sheet = cell_sheet_of(session, params.sheet)
    check_sheet(sheet, "formatRows")
    before = dict(sheet.extra.get("outline_pr") or {})
    after = dict(before)
    for value, key in (
        (params.summary_below, "summaryBelow"),
        (params.summary_right, "summaryRight"),
    ):
        if value is not None:
            after[key] = "1" if value else "0"

    def put(values: dict[str, str]) -> None:
        sheet.extra["outline_pr"] = dict(values)
        sheet.dirty = True

    if after != before:
        put(after)
        ledger(session).record_change(
            "outline_settings",
            lambda: put(before),
            lambda: put(after),
            label=safe_tr("分级显示设置"),
        )
    return {
        "sheet": sheet.name,
        "summary_below": not outline.summary_first(sheet, "row"),
        "summary_right": not outline.summary_first(sheet, "col"),
    }


def commands() -> list[CommandSpec]:
    """The table design, name, refresh and outline commands."""

    def spec(name: str, label: str, run: Any, model: Any, summary: str) -> CommandSpec:
        return CommandSpec(
            name=name, label=label, run=run, params_model=model, kind=SPREADSHEET, summary=summary
        )

    return [
        spec(
            "ledger.table.rename",
            "重命名表",
            rename_table,
            RenameTableParams,
            "更改表格名称，引用该表格的公式随之更新",
        ),
        spec(
            "ledger.table.resize",
            "调整表格大小",
            resize_table,
            ResizeTableParams,
            "更改表格覆盖的区域，标题行保持不动",
        ),
        spec(
            "ledger.table.header_row",
            "标题行",
            header_row,
            HeaderRowParams,
            "显示或隐藏表格的标题行",
        ),
        spec(
            "ledger.name.create_from_selection",
            "根据所选内容创建",
            create_names,
            CreateNamesParams,
            "用所选区域边缘的文字为各行或各列定义名称",
        ),
        spec(
            "ledger.data.refresh_all",
            "全部刷新",
            refresh_all,
            RefreshAllParams,
            "刷新工作簿中的所有数据透视表并重新计算",
        ),
        spec(
            "ledger.outline.settings",
            "分级显示设置",
            outline_settings,
            OutlineSettingsParams,
            "设置汇总行和汇总列相对于明细数据的位置",
        ),
    ]
