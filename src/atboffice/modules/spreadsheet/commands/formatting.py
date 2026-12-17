# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.format.*``: cell formatting commands (#690).

Each command changes only the attributes it is given; an omitted attribute is
left as it is. A range spanning whole rows or columns is formatted the way the
grid formats it, as row or column styles plus the stored cells inside it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.spreadsheet.commands._common import (
    Rect,
    a1,
    is_whole_lines,
    ledger,
    parse_rect,
    require_cells,
    scope_of,
    sheet_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle, CellData

HorizontalAlign = Literal[
    "general", "left", "center", "right", "fill", "justify", "centerContinuous", "distributed"
]
VerticalAlign = Literal["top", "center", "bottom", "justify", "distributed"]
BorderEdges = Literal["all", "outline", "inside", "top", "bottom", "left", "right", "none"]


@dataclass
class FontParams:
    """Change the font of cells.

    Attributes:
        range: The cells to format.
        bold, italic, underline, strike: Turn the style on or off.
        size: Font size in points.
        family: Font name.
        color: Text colour as ``#RRGGBB``; an empty string resets it.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strike: bool | None = None
    size: float | None = None
    family: str | None = None
    color: str | None = None
    sheet: str | None = None


@dataclass
class FillParams:
    """Fill cells with a colour.

    Attributes:
        range: The cells to fill.
        color: Fill colour as ``#RRGGBB``; an empty string removes the fill.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    color: str = ""
    sheet: str | None = None


@dataclass
class AlignmentParams:
    """Align cell content.

    Attributes:
        range: The cells to align.
        horizontal: Horizontal alignment.
        vertical: Vertical alignment.
        wrap: Wrap text in the cell.
        indent: Indent level (0 or more).
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    horizontal: HorizontalAlign | None = None
    vertical: VerticalAlign | None = None
    wrap: bool | None = None
    indent: int | None = None
    sheet: str | None = None


@dataclass
class NumberFormatParams:
    """Set the number format of cells.

    Attributes:
        range: The cells to format.
        format_code: An Excel number format such as ``"0.00"``, ``"0%"``,
            ``"yyyy/m/d"`` or ``"General"``.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    format_code: str = "General"
    sheet: str | None = None


@dataclass
class BorderParams:
    """Draw or remove cell borders.

    Attributes:
        range: The cells to border.
        edges: Which lines: every line, the outline, the inside lines, one
            side, or ``none`` to remove all of them.
        style: Line style, e.g. ``thin``, ``medium``, ``thick``, ``double``,
            ``dashed``, ``dotted``.
        color: Line colour as ``#RRGGBB``; automatic when empty.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    edges: BorderEdges = "all"
    style: str = "thin"
    color: str = ""
    sheet: str | None = None


def _color(value: str | None, field_name: str) -> str | None:
    """``value`` checked as ``#RRGGBB``; None for an empty string."""
    if value is None or value == "":
        return None
    text = value.strip()
    if not text.startswith("#"):
        text = "#" + text
    digits = text[1:]
    if len(digits) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in digits):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{field_name} must be a colour such as '#FF0000', not {value!r}",
            detail={field_name: value},
        )
    return text.upper()


def apply_format(
    session: DocumentSession,
    sheet_name: str | None,
    range_text: str,
    apply: Callable[[CellData, int, int], None],
    *,
    action: str = "format",
    margin: int = 0,
) -> dict[str, Any]:
    """Run ``apply(cell, r, c)`` over a range as one undoable, protection-checked edit."""
    led = ledger(session)
    sheet = sheet_of(session, sheet_name)
    rect = parse_rect(range_text)
    if not is_whole_lines(sheet, rect):
        require_cells(rect)
    check_sheet(sheet, "formatCells", rects=[rect])
    with led.undoable_edit(action, sheet=sheet, scope=scope_of(rect, margin)) as target:
        target.format_range(*rect, apply)
        target.dirty = True
    return {"sheet": sheet.name, "range": a1(rect)}


def font(session: DocumentSession, params: FontParams) -> dict[str, Any]:
    """Body of ``ledger.format.font``."""
    changes: dict[str, Any] = {}
    for attr, key in (("bold", "bold"), ("italic", "italic"), ("strike", "strike")):
        value = getattr(params, attr)
        if value is not None:
            changes[key] = bool(value)
    if params.underline is not None:
        changes["underline"] = bool(params.underline)
        changes["underline_style"] = "single" if params.underline else "none"
    if params.size is not None:
        if not 1 <= params.size <= 409:
            raise CommandError(ERROR_INVALID_PARAMS, "size must be between 1 and 409 points")
        changes["font_size"] = float(params.size)
    if params.family:
        changes["font_family"] = params.family
    if params.color is not None:
        changes["fg_color"] = _color(params.color, "color")
        changes["fg_color_spec"] = None
    if not changes:
        raise CommandError(ERROR_INVALID_PARAMS, "Give at least one font attribute to change")

    def apply(cell: CellData, _r: int, _c: int) -> None:
        for key, value in changes.items():
            setattr(cell, key, value)

    result = apply_format(session, params.sheet, params.range, apply)
    result["changed"] = sorted(changes)
    return result


def fill(session: DocumentSession, params: FillParams) -> dict[str, Any]:
    """Body of ``ledger.format.fill``."""
    color = _color(params.color, "color")

    def apply(cell: CellData, _r: int, _c: int) -> None:
        cell.bg_color = color
        cell.bg_color_spec = None
        cell.pattern = "solid" if color else None

    return apply_format(session, params.sheet, params.range, apply)


def alignment(session: DocumentSession, params: AlignmentParams) -> dict[str, Any]:
    """Body of ``ledger.format.alignment``."""
    changes: dict[str, Any] = {}
    if params.horizontal is not None:
        changes["align_h"] = params.horizontal
    if params.vertical is not None:
        changes["align_v"] = params.vertical
    if params.wrap is not None:
        changes["wrap_text"] = bool(params.wrap)
    if params.indent is not None:
        if params.indent < 0 or params.indent > 250:
            raise CommandError(ERROR_INVALID_PARAMS, "indent must be between 0 and 250")
        changes["indent"] = int(params.indent)
    if not changes:
        raise CommandError(ERROR_INVALID_PARAMS, "Give at least one alignment to change")

    def apply(cell: CellData, _r: int, _c: int) -> None:
        for key, value in changes.items():
            setattr(cell, key, value)

    return apply_format(session, params.sheet, params.range, apply)


def number_format(session: DocumentSession, params: NumberFormatParams) -> dict[str, Any]:
    """Body of ``ledger.format.number_format``."""
    code = params.format_code or "General"

    def apply(cell: CellData, _r: int, _c: int) -> None:
        cell.format_code = code

    result = apply_format(session, params.sheet, params.range, apply)
    result["format_code"] = code
    return result


def border(session: DocumentSession, params: BorderParams) -> dict[str, Any]:
    """Body of ``ledger.format.border``."""
    color = _color(params.color, "color")
    edges = params.edges
    rect_holder: list[Rect] = []

    def line() -> BorderStyle:
        return BorderStyle(params.style or "thin", color)

    def apply(cell: CellData, r: int, c: int) -> None:
        r1, c1, r2, c2 = rect_holder[0]
        if edges == "none":
            cell.border_top = cell.border_bottom = cell.border_left = cell.border_right = None
            return
        first_r, last_r, first_c, last_c = r == r1, r == r2, c == c1, c == c2
        if edges == "all":
            sides = {"top": True, "bottom": True, "left": True, "right": True}
        elif edges == "outline":
            sides = {"top": first_r, "bottom": last_r, "left": first_c, "right": last_c}
        elif edges == "inside":
            sides = {
                "top": not first_r,
                "bottom": not last_r,
                "left": not first_c,
                "right": not last_c,
            }
        else:
            on_edge = {"top": first_r, "bottom": last_r, "left": first_c, "right": last_c}
            sides = {edges: on_edge[edges]}
        for side, on in sides.items():
            if on:
                setattr(cell, f"border_{side}", line())

    rect_holder.append(parse_rect(params.range))
    return apply_format(session, params.sheet, params.range, apply, action="border")


def commands() -> list[CommandSpec]:
    """The ``ledger.format.*`` commands."""
    return [
        CommandSpec(
            name="ledger.format.font",
            label="字体",
            run=font,
            params_model=FontParams,
            kind=SPREADSHEET,
            summary="设置字体：加粗、倾斜、下划线、删除线、字号、字体和颜色",
        ),
        CommandSpec(
            name="ledger.format.fill",
            label="填充颜色",
            run=fill,
            params_model=FillParams,
            kind=SPREADSHEET,
            summary="设置或清除单元格填充颜色",
        ),
        CommandSpec(
            name="ledger.format.alignment",
            label="对齐",
            run=alignment,
            params_model=AlignmentParams,
            kind=SPREADSHEET,
            summary="设置水平、垂直对齐、自动换行和缩进",
        ),
        CommandSpec(
            name="ledger.format.number_format",
            label="数字格式",
            run=number_format,
            params_model=NumberFormatParams,
            kind=SPREADSHEET,
            summary="设置数字格式代码",
        ),
        CommandSpec(
            name="ledger.format.border",
            label="边框",
            run=border,
            params_model=BorderParams,
            kind=SPREADSHEET,
            summary="绘制或清除单元格边框",
        ),
    ]
