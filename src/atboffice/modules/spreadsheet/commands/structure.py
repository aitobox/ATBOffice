# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.row.*``, ``ledger.col.*`` and ``ledger.sheet.*``: workbook structure (#690).

Inserting and deleting rows or columns moves everything that refers to them,
on every sheet: formulas, defined names, merges, comments, links, charts and
filters (see :mod:`models.structure`). Rows are numbered from 1 and columns
named by letter, as a person reads them.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import MAXC, MAXR, col_index, col_name
from atboffice.modules.spreadsheet.commands._common import (
    a1,
    cell_sheet_of,
    ledger,
    parse_point,
    parse_rect,
    scope_of,
    sheet_of,
)
from atboffice.modules.spreadsheet.commands.protection import (
    check_sheet,
    check_workbook_structure,
)
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models import structure
from atboffice.modules.spreadsheet.models.excel_units import DEFAULT_MDW, chars_to_px


@dataclass
class RowsParams:
    """Rows to insert, delete, resize or hide.

    Attributes:
        row: First row, numbered from 1.
        count: How many rows.
        sheet: Sheet name; the active sheet when omitted.
    """

    row: int
    count: int = 1
    sheet: str | None = None


@dataclass
class ColsParams:
    """Columns to insert, delete, resize or hide.

    Attributes:
        column: First column, by letter (``"C"``).
        count: How many columns.
        sheet: Sheet name; the active sheet when omitted.
    """

    column: str
    count: int = 1
    sheet: str | None = None


@dataclass
class InsertCopiedParams:
    """Insert a copy of some cells and move the cells already there out of the way.

    Attributes:
        source: The cells to copy (``"A1:B3"``), whole rows (``"2:3"``) or whole columns.
        cell: Top-left cell of the copy.
        shift: Where the cells in the way go: ``down`` or ``right``. Copied rows and
            columns always move whole rows and columns.
        sheet: Sheet to insert into; the active sheet when omitted.
        source_sheet: Sheet the cells come from; ``sheet`` when omitted.
    """

    source: str
    cell: str
    shift: Literal["down", "right"] = "down"
    sheet: str | None = None
    source_sheet: str | None = None


@dataclass
class RowHeightParams:
    """Set the height of rows.

    Attributes:
        row: First row, numbered from 1.
        height: Height in points (0 to 409).
        count: How many rows.
        sheet: Sheet name; the active sheet when omitted.
    """

    row: int
    height: float
    count: int = 1
    sheet: str | None = None


@dataclass
class ColWidthParams:
    """Set the width of columns.

    Attributes:
        column: First column, by letter.
        width: Width in characters, as Excel's Column Width dialog shows it (0 to 255).
        count: How many columns.
        sheet: Sheet name; the active sheet when omitted.
    """

    column: str
    width: float
    count: int = 1
    sheet: str | None = None


@dataclass
class HideRowsParams:
    """Hide or unhide rows.

    Attributes:
        row: First row, numbered from 1.
        count: How many rows.
        hidden: Hide (True) or unhide (False).
        sheet: Sheet name; the active sheet when omitted.
    """

    row: int
    count: int = 1
    hidden: bool = True
    sheet: str | None = None


@dataclass
class HideColsParams:
    """Hide or unhide columns.

    Attributes:
        column: First column, by letter.
        count: How many columns.
        hidden: Hide (True) or unhide (False).
        sheet: Sheet name; the active sheet when omitted.
    """

    column: str
    count: int = 1
    hidden: bool = True
    sheet: str | None = None


@dataclass
class AddSheetParams:
    """Add a worksheet.

    Attributes:
        name: The new sheet's name; the next free ``SheetN`` when empty.
        index: Position, 0 being the first tab; after the last one when omitted.
    """

    name: str = ""
    index: int | None = None


@dataclass
class SheetParams:
    """Name a worksheet.

    Attributes:
        sheet: Sheet name.
    """

    sheet: str


@dataclass
class RenameSheetParams:
    """Rename a worksheet.

    Attributes:
        sheet: Current name.
        new_name: New name. Formulas and defined names that refer to the
            sheet follow it.
    """

    sheet: str
    new_name: str


@dataclass
class MoveSheetParams:
    """Move a worksheet to another position.

    Attributes:
        sheet: Sheet name.
        index: New position, 0 being the first tab.
    """

    sheet: str
    index: int


@dataclass
class TabColorParams:
    """Colour a worksheet's tab.

    Attributes:
        sheet: Sheet name.
        color: ``#RRGGBB``; an empty string removes the colour.
    """

    sheet: str
    color: str = ""


@dataclass
class BackgroundParams:
    """Tile a picture behind a worksheet's cells (Page Layout > Background).

    Attributes:
        image_path: A PNG, JPEG, GIF or BMP file; an empty string removes the background.
        sheet: Sheet name; the active sheet when omitted.
    """

    image_path: str = ""
    sheet: str | None = None


def _span(start: int, count: int, limit: int, what: str) -> tuple[int, int]:
    """0-based first line and count, checked against the sheet's size."""
    if count < 1:
        raise CommandError(ERROR_INVALID_PARAMS, "count must be 1 or more")
    if start < 0 or start + count > limit:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{what} out of range",
            detail={"first": start, "count": count, "limit": limit},
        )
    return start, count


def _rows(params: Any) -> tuple[int, int]:
    return _span(int(params.row) - 1, int(params.count), MAXR, "rows")


def _cols(params: Any) -> tuple[int, int]:
    text = str(params.column or "").strip().upper().replace("$", "")
    if not text.isalpha():
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"column must be a column letter such as 'C', not {params.column!r}",
        )
    return _span(col_index(text), int(params.count), MAXC, "columns")


def _structural(session: DocumentSession, action: str, label: str, mutate: Any) -> None:
    led = ledger(session)
    try:
        with led.structure_edit(action, label=safe_tr(label)) as workbook:
            mutate(workbook)
    except structure.StructureError as exc:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("无法对合并单元格或表格的一部分进行此操作。"),
            detail={"reason": str(exc)},
        ) from None


def _shift(session: DocumentSession, params: Any, *, rows: bool, insert: bool) -> dict[str, Any]:
    sheet = cell_sheet_of(session, params.sheet)
    first, count = _rows(params) if rows else _cols(params)
    key = ("insert" if insert else "delete") + ("Rows" if rows else "Columns")
    check_sheet(sheet, key)
    fn = structure.shift_rows if rows else structure.shift_cols
    action = ("insert_" if insert else "delete_") + ("rows" if rows else "cols")
    label = ("插入" if insert else "删除") + ("行" if rows else "列")
    _structural(
        session, action, label, lambda wb: fn(wb, sheet, first, count if insert else -count)
    )
    names = (
        f"{first + 1}:{first + count}"
        if rows
        else f"{col_name(first)}:{col_name(first + count - 1)}"
    )
    return {"sheet": sheet.name, ("rows" if rows else "columns"): names}


def insert_rows(session: DocumentSession, params: RowsParams) -> dict[str, Any]:
    """Body of ``ledger.row.insert``: insert rows above ``row``."""
    return _shift(session, params, rows=True, insert=True)


def delete_rows(session: DocumentSession, params: RowsParams) -> dict[str, Any]:
    """Body of ``ledger.row.delete``."""
    return _shift(session, params, rows=True, insert=False)


def insert_cols(session: DocumentSession, params: ColsParams) -> dict[str, Any]:
    """Body of ``ledger.col.insert``: insert columns to the left of ``column``."""
    return _shift(session, params, rows=False, insert=True)


def delete_cols(session: DocumentSession, params: ColsParams) -> dict[str, Any]:
    """Body of ``ledger.col.delete``."""
    return _shift(session, params, rows=False, insert=False)


def insert_copied(session: DocumentSession, params: InsertCopiedParams) -> dict[str, Any]:
    """Body of ``ledger.cell.insert_copied``."""
    source = cell_sheet_of(session, params.source_sheet or params.sheet)
    sheet = cell_sheet_of(session, params.sheet)
    src = parse_rect(params.source, field="source")
    r, c = parse_point(params.cell)
    max_r, max_c = MAXR - 1, MAXC - 1
    whole_rows = src[1] == 0 and src[3] >= max_c
    whole_cols = src[0] == 0 and src[2] >= max_r
    if whole_rows and whole_cols:
        raise CommandError(ERROR_INVALID_PARAMS, "source cannot be the whole sheet")
    mode: str = params.shift
    if whole_rows or whole_cols:
        mode, r, c = ("row", r, 0) if whole_rows else ("col", 0, c)
    if r + src[2] - src[0] > max_r or c + src[3] - src[1] > max_c:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            safe_tr("复制的单元格放不进工作表的剩余空间。"),
            detail={"cell": params.cell, "source": params.source},
        )
    check_sheet(sheet, "insertColumns" if mode in ("right", "col") else "insertRows")
    dest: list[tuple[int, int, int, int]] = []
    _structural(
        session,
        "insert_copied",
        "插入复制的单元格",
        lambda wb: dest.append(structure.insert_copied(wb, sheet, (r, c), source, src, mode)),
    )
    return {"sheet": sheet.name, "range": a1(dest[0])}


def _geometry_edit(
    session: DocumentSession, sheet_name: str | None, permission: str, action: str, apply: Any
) -> Any:
    led = ledger(session)
    sheet = cell_sheet_of(session, sheet_name)
    check_sheet(sheet, permission)
    with led.undoable_edit(action, sheet=sheet, scope=scope_of((0, 0, 0, 0))) as target:
        apply(target)
        target.dirty = True
    return sheet


def resize_rows(session: DocumentSession, params: RowHeightParams) -> dict[str, Any]:
    """Body of ``ledger.row.resize``."""
    first, count = _rows(params)
    if not 0 <= params.height <= 409:
        raise CommandError(ERROR_INVALID_PARAMS, "height must be between 0 and 409 points")
    px = int(round(params.height / 0.75))

    def apply(sheet: Any) -> None:
        auto = sheet.extra.get("auto_height_rows")
        for r in range(first, first + count):
            sheet.geometry.set_row_height(r, px)
            if isinstance(auto, set):
                auto.discard(r)

    sheet = _geometry_edit(session, params.sheet, "formatRows", "row_resize", apply)
    return {"sheet": sheet.name, "rows": f"{first + 1}:{first + count}", "height": params.height}


def resize_cols(session: DocumentSession, params: ColWidthParams) -> dict[str, Any]:
    """Body of ``ledger.col.resize``."""
    first, count = _cols(params)
    if not 0 <= params.width <= 255:
        raise CommandError(ERROR_INVALID_PARAMS, "width must be between 0 and 255 characters")

    def apply(sheet: Any) -> None:
        px = chars_to_px(params.width, float(sheet.extra.get("excel_mdw") or DEFAULT_MDW))
        for c in range(first, first + count):
            sheet.geometry.set_col_width(c, px)

    sheet = _geometry_edit(session, params.sheet, "formatColumns", "col_resize", apply)
    return {
        "sheet": sheet.name,
        "columns": f"{col_name(first)}:{col_name(first + count - 1)}",
        "width": params.width,
    }


def hide_rows(session: DocumentSession, params: HideRowsParams) -> dict[str, Any]:
    """Body of ``ledger.row.hide``."""
    first, count = _rows(params)

    def apply(sheet: Any) -> None:
        lines = set(range(first, first + count))
        hidden = sheet.geometry.hidden_rows
        sheet.geometry.hidden_rows = (hidden | lines) if params.hidden else (hidden - lines)

    sheet = _geometry_edit(session, params.sheet, "formatRows", "hide_rows", apply)
    return {"sheet": sheet.name, "rows": f"{first + 1}:{first + count}", "hidden": params.hidden}


def hide_cols(session: DocumentSession, params: HideColsParams) -> dict[str, Any]:
    """Body of ``ledger.col.hide``."""
    first, count = _cols(params)

    def apply(sheet: Any) -> None:
        lines = set(range(first, first + count))
        hidden = sheet.geometry.hidden_cols
        sheet.geometry.hidden_cols = (hidden | lines) if params.hidden else (hidden - lines)

    sheet = _geometry_edit(session, params.sheet, "formatColumns", "hide_cols", apply)
    return {
        "sheet": sheet.name,
        "columns": f"{col_name(first)}:{col_name(first + count - 1)}",
        "hidden": params.hidden,
    }


def _check_name(workbook: Any, name: str, current: int | None = None) -> None:
    try:
        workbook.validate_new_name(name, current_index=current)
    except (ValueError, TypeError) as exc:
        raise CommandError(
            ERROR_INVALID_PARAMS, str(exc) or f"Invalid sheet name {name!r}", detail={"name": name}
        ) from None


def add_sheet(session: DocumentSession, params: AddSheetParams) -> dict[str, Any]:
    """Body of ``ledger.sheet.add``."""
    led = ledger(session)
    workbook = led.workbook
    check_workbook_structure(workbook)
    name = params.name.strip() or workbook.next_sheet_name()
    _check_name(workbook, name)
    index = params.index
    if index is not None and not 0 <= index <= len(workbook.sheets):
        raise CommandError(ERROR_INVALID_PARAMS, "index out of range", detail={"index": index})
    _structural(session, "add_sheet", "插入工作表", lambda wb: wb.add_sheet(name, index))
    added = workbook.get_sheet_by_name(name)
    return {"sheet": name, "index": workbook.sheet_index(added) if added is not None else None}


def delete_sheet(session: DocumentSession, params: SheetParams) -> dict[str, Any]:
    """Body of ``ledger.sheet.delete``. Formulas that read the sheet become ``#REF!``."""
    led = ledger(session)
    workbook = led.workbook
    check_workbook_structure(workbook)
    sheet = sheet_of(session, params.sheet)
    if len(workbook.sheets) <= 1:
        raise CommandError(ERROR_INVALID_PARAMS, "A workbook must keep at least one sheet")

    def mutate(wb: Any) -> None:
        structure.rename_sheet_refs(wb, sheet.name, None)
        wb.remove_sheet(wb.sheet_index(sheet))

    _structural(session, "delete_sheet", "删除工作表", mutate)
    return {"deleted": sheet.name, "sheets": [sh.name for sh in workbook.sheets]}


def rename_sheet(session: DocumentSession, params: RenameSheetParams) -> dict[str, Any]:
    """Body of ``ledger.sheet.rename``."""
    led = ledger(session)
    workbook = led.workbook
    check_workbook_structure(workbook)
    sheet = sheet_of(session, params.sheet)
    new_name = params.new_name.strip()
    index = workbook.sheet_index(sheet)
    _check_name(workbook, new_name, index)
    old_name = sheet.name

    def mutate(wb: Any) -> None:
        structure.rename_sheet_refs(wb, old_name, new_name)
        wb.rename_sheet(index, new_name)

    _structural(session, "rename_sheet", "重命名工作表", mutate)
    return {"old_name": old_name, "sheet": new_name}


def move_sheet(session: DocumentSession, params: MoveSheetParams) -> dict[str, Any]:
    """Body of ``ledger.sheet.move``."""
    led = ledger(session)
    workbook = led.workbook
    check_workbook_structure(workbook)
    sheet = sheet_of(session, params.sheet)
    if not 0 <= params.index < len(workbook.sheets):
        raise CommandError(
            ERROR_INVALID_PARAMS, "index out of range", detail={"index": params.index}
        )
    _structural(
        session,
        "move_sheet",
        "移动工作表",
        lambda wb: wb.move_sheet(wb.sheet_index(sheet), params.index),
    )
    return {"sheet": sheet.name, "sheets": [sh.name for sh in workbook.sheets]}


def tab_color(session: DocumentSession, params: TabColorParams) -> dict[str, Any]:
    """Body of ``ledger.sheet.tab_color``."""
    from atboffice.modules.spreadsheet.commands.formatting import _color

    led = ledger(session)
    check_workbook_structure(led.workbook)
    sheet = sheet_of(session, params.sheet)
    color = _color(params.color, "color")
    before = copy.deepcopy(sheet.extra.get("tab_color"))

    def put(value: Any) -> None:
        if value:
            sheet.extra["tab_color"] = value
        else:
            sheet.extra.pop("tab_color", None)
        sheet.dirty = True

    put(color)
    led.record_change(
        "tab_color", lambda: put(before), lambda: put(color), label=safe_tr("工作表标签颜色")
    )
    return {"sheet": sheet.name, "color": color}


def sheet_background(session: DocumentSession, params: BackgroundParams) -> dict[str, Any]:
    """Body of ``ledger.sheet.background``."""
    from pathlib import Path

    from atboffice.modules.spreadsheet.models.sheet_background import (
        background_of,
        image_mime,
        set_background,
    )

    led = ledger(session)
    sheet = sheet_of(session, params.sheet)
    # Excel greys Background out on a protected sheet.
    check_sheet(sheet)
    new: dict[str, Any] | None = None
    if params.image_path:
        path = Path(params.image_path)
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise CommandError(
                ERROR_INVALID_PARAMS,
                safe_tr("无法读取图片文件：{0}").format(str(exc)),
                detail={"image_path": params.image_path, "error": str(exc)},
            ) from exc
        mime = image_mime(data)
        if mime is None:
            raise CommandError(
                ERROR_INVALID_PARAMS,
                safe_tr("所选文件不是可识别的图片格式。"),
                detail={"image_path": params.image_path},
            )
        new = {"data": data, "mime": mime}
    before = background_of(sheet)
    if before is None and new is None:
        return {"sheet": sheet.name, "background": False}

    set_background(sheet, new)
    led.record_change(
        "sheet_background",
        lambda: set_background(sheet, before),
        lambda: set_background(sheet, new),
        label=safe_tr("工作表背景"),
    )
    return {"sheet": sheet.name, "background": new is not None}


def commands() -> list[CommandSpec]:
    """The row, column and sheet commands."""

    def spec(name: str, label: str, run: Any, params: type, summary: str) -> CommandSpec:
        return CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=params,
            kind=SPREADSHEET,
            summary=summary,
        )

    return [
        spec(
            "ledger.cell.insert_copied",
            "插入复制的单元格",
            insert_copied,
            InsertCopiedParams,
            "插入单元格的副本，原有单元格下移或右移",
        ),
        spec("ledger.row.insert", "插入行", insert_rows, RowsParams, "在指定行上方插入行"),
        spec("ledger.row.delete", "删除行", delete_rows, RowsParams, "删除行"),
        spec("ledger.row.resize", "行高", resize_rows, RowHeightParams, "设置行高（磅）"),
        spec("ledger.row.hide", "隐藏行", hide_rows, HideRowsParams, "隐藏或取消隐藏行"),
        spec("ledger.col.insert", "插入列", insert_cols, ColsParams, "在指定列左侧插入列"),
        spec("ledger.col.delete", "删除列", delete_cols, ColsParams, "删除列"),
        spec("ledger.col.resize", "列宽", resize_cols, ColWidthParams, "设置列宽（字符）"),
        spec("ledger.col.hide", "隐藏列", hide_cols, HideColsParams, "隐藏或取消隐藏列"),
        spec("ledger.sheet.add", "插入工作表", add_sheet, AddSheetParams, "添加工作表"),
        spec("ledger.sheet.delete", "删除工作表", delete_sheet, SheetParams, "删除工作表"),
        spec(
            "ledger.sheet.rename", "重命名工作表", rename_sheet, RenameSheetParams, "重命名工作表"
        ),
        spec("ledger.sheet.move", "移动工作表", move_sheet, MoveSheetParams, "移动工作表的位置"),
        spec(
            "ledger.sheet.tab_color",
            "工作表标签颜色",
            tab_color,
            TabColorParams,
            "设置或清除工作表标签颜色",
        ),
        spec(
            "ledger.sheet.background",
            "工作表背景",
            sheet_background,
            BackgroundParams,
            "将图片平铺为工作表背景，或删除背景",
        ),
    ]
