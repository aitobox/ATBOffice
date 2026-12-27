# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 Ribbon settings that had no Ledger command (#779).

- ``ledger.calc.set_mode`` and ``ledger.calc.run``: Formulas > Calculation (Calculation
  Options, Calculate Now, Calculate Sheet).
- ``ledger.view.show_formulas``: Formulas > Formula Auditing > Show Formulas.
- ``ledger.page.fit``: Page Layout > Scale to Fit (Width, Height, Scale).
- ``ledger.table.style_options``: Table Tools > Design > Table Style Options.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import (
    a1,
    cell_sheet_of,
    ledger,
    parse_rect,
    require_cells,
    sheet_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.sheet_model import TableStyleInfo
from atboffice.modules.spreadsheet.printing.setup import get_print_setup, set_print_setup

CALC_MODES = ("auto", "manual")


# -- Formulas > Calculation -----------------------------------------------------------


@dataclass
class CalcModeParams:
    """Calculation Options.

    Attributes:
        mode: ``"auto"`` recalculates after every edit; ``"manual"`` only on
            Calculate Now or Calculate Sheet.
    """

    mode: str


@dataclass
class CalcRunParams:
    """Calculate Now (the workbook) or Calculate Sheet (one sheet).

    Attributes:
        sheet: Sheet to calculate; empty calculates the whole workbook.
    """

    sheet: str = ""


def set_calc_mode(session: DocumentSession, params: CalcModeParams) -> dict[str, Any]:
    """Body of ``ledger.calc.set_mode``."""
    mode = (params.mode or "").strip().lower()
    if mode not in CALC_MODES:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"mode must be one of {', '.join(CALC_MODES)}, not {params.mode!r}",
            detail={"mode": params.mode, "modes": list(CALC_MODES)},
        )
    led = ledger(session)
    workbook = led.workbook
    before = bool(workbook.manual_calc)
    after = mode == "manual"
    if before != after:

        def put(manual: bool) -> None:
            workbook.manual_calc = manual
            if not manual:
                workbook.recalculate()

        put(after)
        led.record_change(
            "calc_mode",
            lambda: put(before),
            lambda: put(after),
            label=safe_tr("计算选项"),
            scope="calc",
        )
    return {"mode": mode}


def run_calc(session: DocumentSession, params: CalcRunParams) -> dict[str, Any]:
    """Body of ``ledger.calc.run``: recalculate even in manual mode (F9 / Shift+F9)."""
    led = ledger(session)
    workbook = led.workbook
    if params.sheet:
        sheet = sheet_of(session, params.sheet)
        cells = [rc for rc, cell in sheet.cells.items() if getattr(cell, "formula", None)]
        manual = workbook.manual_calc
        workbook.manual_calc = False
        try:
            led.recalculate(sheet, cells)
        finally:
            workbook.manual_calc = manual
        return {"sheet": sheet.name, "formulas": len(cells)}
    workbook.recalculate(force=True)
    return {"sheet": ""}


# -- Formulas > Show Formulas -----------------------------------------------------------


@dataclass
class ShowFormulasParams:
    """Show Formulas.

    Attributes:
        show: True shows each formula in its cell instead of its result.
        sheet: Sheet name; empty for the active sheet.
    """

    show: bool
    sheet: str = ""


def show_formulas(session: DocumentSession, params: ShowFormulasParams) -> dict[str, Any]:
    """Body of ``ledger.view.show_formulas`` (Ctrl+`), saved as ``showFormulas``."""
    sheet = sheet_of(session, params.sheet)
    sheet.view_state.show_formulas = bool(params.show)
    sheet.dirty = True
    return {"sheet": sheet.name, "show": bool(params.show)}


# -- Page Layout > Scale to Fit -----------------------------------------------------------


@dataclass
class PageFitParams:
    """Scale to Fit.

    Attributes:
        width_pages: Pages wide; 0 is Automatic.
        height_pages: Pages tall; 0 is Automatic.
        scale: Percent of normal size (10 to 400), used when both page counts are
            Automatic.
        sheet: Sheet name; empty for the active sheet.
    """

    width_pages: int = 0
    height_pages: int = 0
    scale: int = 100
    sheet: str = ""


def page_fit(session: DocumentSession, params: PageFitParams) -> dict[str, Any]:
    """Body of ``ledger.page.fit``."""
    width, height, scale = int(params.width_pages), int(params.height_pages), int(params.scale)
    if not (0 <= width <= 32767 and 0 <= height <= 32767):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            "width_pages and height_pages must be between 0 (Automatic) and 32767",
            detail={"width_pages": width, "height_pages": height},
        )
    if not 10 <= scale <= 400:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            "scale must be between 10 and 400 percent",
            detail={"scale": scale},
        )
    led = ledger(session)
    sheet = sheet_of(session, params.sheet)
    before = copy.deepcopy(get_print_setup(sheet))
    after = copy.deepcopy(before)
    after.fit_to = bool(width or height)
    after.fit_width, after.fit_height = width, height
    if not after.fit_to:
        after.scale = scale
    set_print_setup(sheet, after)
    led.record_change(
        "page_fit",
        lambda: set_print_setup(sheet, copy.deepcopy(before)),
        lambda: set_print_setup(sheet, copy.deepcopy(after)),
        label=safe_tr("调整为合适大小"),
    )
    return {
        "sheet": sheet.name,
        "fit_to": after.fit_to,
        "width_pages": width,
        "height_pages": height,
        "scale": after.scale,
    }


# -- Table Tools > Design > Table Style Options --------------------------------------------


@dataclass
class TableStyleOptionsParams:
    """Table Style Options of one table. An option left as None keeps its setting.

    Attributes:
        table: Table name (any case).
        banded_rows: Banded Rows.
        first_column: First Column.
        last_column: Last Column.
        banded_columns: Banded Columns.
        sheet: Sheet holding the table; empty searches every sheet.
    """

    table: str
    banded_rows: bool | None = None
    first_column: bool | None = None
    last_column: bool | None = None
    banded_columns: bool | None = None
    sheet: str = ""


_STYLE_OPTIONS = (
    ("banded_rows", "show_row_stripes"),
    ("first_column", "show_first_column"),
    ("last_column", "show_last_column"),
    ("banded_columns", "show_column_stripes"),
)


def find_table(session: DocumentSession, name: str, sheet_name: str = "") -> tuple[Any, Any]:
    """The (sheet, table) whose name or display name is ``name``.

    Raises:
        CommandError: ``invalid_params`` when no table has that name.
    """
    led = ledger(session)
    sheets = [sheet_of(session, sheet_name)] if sheet_name else list(led.workbook.sheets)
    wanted = (name or "").strip().lower()
    names: list[str] = []
    for sheet in sheets:
        for table in getattr(sheet, "tables", []) or []:
            names.append(table.name)
            if wanted in (table.name.lower(), (table.display_name or "").lower()):
                return sheet, table
    raise CommandError(
        ERROR_INVALID_PARAMS,
        f"No table named {name!r}",
        detail={"table": name, "tables": names},
    )


def _put_style_info(table: Any, info: TableStyleInfo | None) -> None:
    table.style_info = copy.deepcopy(info)
    table.style_dirty = True


def table_style_options(
    session: DocumentSession, params: TableStyleOptionsParams
) -> dict[str, Any]:
    """Body of ``ledger.table.style_options``."""
    led = ledger(session)
    sheet, table = find_table(session, params.table, params.sheet)
    before = copy.deepcopy(table.style_info)
    after = copy.deepcopy(before) if before is not None else TableStyleInfo()
    for field_name, attr in _STYLE_OPTIONS:
        value = getattr(params, field_name)
        if value is not None:
            setattr(after, attr, bool(value))
    _put_style_info(table, after)
    sheet.dirty = True
    led.record_change(
        "table_style_options",
        lambda: _put_style_info(table, before),
        lambda: _put_style_info(table, after),
        label=safe_tr("表格样式选项"),
    )
    return {
        "table": table.name,
        **{name: bool(getattr(after, attr)) for name, attr in _STYLE_OPTIONS},
    }


@dataclass
class FormatTableParams:
    """Format as Table: style a table, making one of the range first when there is none.

    Attributes:
        range: The cells, headings in the first row; a cell stands for the data round it.
        style: Built-in style name such as ``TableStyleMedium2``.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    style: str = "TableStyleMedium2"
    sheet: str | None = None


def format_table(session: DocumentSession, params: FormatTableParams) -> dict[str, Any]:
    """Body of ``ledger.table.format``."""
    from atboffice.modules.spreadsheet.tools import tables

    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rect = parse_rect(params.range)
    check_sheet(sheet)
    require_cells(rect)
    try:
        with led.structure_edit("format_table", label=safe_tr("套用表格格式")) as workbook:
            table = tables.format_range(workbook, sheet, rect, params.style)
    except tables.TableStyleError:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No built-in table style named {params.style!r}",
            detail={"style": params.style},
        ) from None
    except tables.TableOverlapError:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("表格不能与其他表格或合并单元格重叠。"),
            detail={"range": params.range},
        ) from None
    return {
        "sheet": sheet.name,
        "table": table.name,
        "range": a1((table.r1, table.c1, table.r2, table.c2)),
        "style": params.style,
    }


def commands() -> list[CommandSpec]:
    """The calculation, Show Formulas, Scale to Fit and table style option commands."""
    return [
        CommandSpec(
            name="ledger.calc.set_mode",
            label="计算选项",
            run=set_calc_mode,
            params_model=CalcModeParams,
            kind=SPREADSHEET,
            summary="设置自动或手动计算",
        ),
        CommandSpec(
            name="ledger.calc.run",
            label="开始计算",
            run=run_calc,
            params_model=CalcRunParams,
            kind=SPREADSHEET,
            summary="立即计算工作簿或一张工作表",
            undoable=False,
        ),
        CommandSpec(
            name="ledger.view.show_formulas",
            label="显示公式",
            run=show_formulas,
            params_model=ShowFormulasParams,
            kind=SPREADSHEET,
            summary="在单元格中显示公式而不是计算结果",
            # As in Excel, Show Formulas changes only how the sheet looks.
            undoable=False,
        ),
        CommandSpec(
            name="ledger.page.fit",
            label="调整为合适大小",
            run=page_fit,
            params_model=PageFitParams,
            kind=SPREADSHEET,
            summary="按页宽、页高或缩放比例打印工作表",
        ),
        CommandSpec(
            name="ledger.table.format",
            label="套用表格格式",
            run=format_table,
            params_model=FormatTableParams,
            kind=SPREADSHEET,
            summary="将区域设为表格并套用内置表格样式",
        ),
        CommandSpec(
            name="ledger.table.style_options",
            label="表格样式选项",
            run=table_style_options,
            params_model=TableStyleOptionsParams,
            kind=SPREADSHEET,
            summary="设置表格的镶边行、第一列、最后一列和镶边列",
        ),
    ]
