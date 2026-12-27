# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.format.*``: cell formatting commands (#690).

Each command changes only the attributes it is given; an omitted attribute is
left as it is. A range spanning whole rows or columns is formatted the way the
grid formats it, as row or column styles plus the stored cells inside it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.spreadsheet.commands._common import (
    Rect,
    a1,
    cell_sheet_of,
    is_whole_lines,
    ledger,
    parse_rect,
    require_cells,
    scope_of,
)
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.sheet_model import (
    BorderStyle,
    CellData,
    FormatDelta,
    SheetDataModel,
)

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
    sheet = cell_sheet_of(session, sheet_name)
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


# -- ledger.format.cells: everything the Format Cells dialog sets ---------------------

#: Where a border line goes: the range's outer edges, the lines between its
#: cells (``inside_h``, ``inside_v``) and the two diagonals.
BORDER_POSITIONS = (
    "top",
    "bottom",
    "left",
    "right",
    "inside_h",
    "inside_v",
    "diag_up",
    "diag_down",
)

_DELTA_SKIP = {
    "border_top",
    "border_bottom",
    "border_left",
    "border_right",
    "border_diag_up",
    "border_diag_down",
    "clear_borders",
}
_DELTA_BOOL = {
    "bold",
    "italic",
    "underline",
    "strike",
    "wrap_text",
    "shrink_to_fit",
    "just_last",
    "clear_fill",
    "locked",
    "hidden",
    "quote_prefix",
}
_DELTA_NUMBER = {"font_size", "indent", "text_rotation"}
_DELTA_DICT = {"fg_color_spec", "bg_color_spec", "pattern_color_spec", "gradient"}
DELTA_FIELDS = tuple(f.name for f in dataclasses.fields(FormatDelta) if f.name not in _DELTA_SKIP)


@dataclass
class FormatCellsParams:
    """Apply what the Format Cells dialog sets, to one or more ranges.

    Attributes:
        range: A1 range, or several separated by commas (``A1:B2,D4``).
        delta: Cell attributes to set, by name (``format_code``, ``bold``,
            ``font_size``, ``fg_color``, ``bg_color``, ``pattern``, ``align_h``,
            ``wrap_text``, ``locked``, ``clear_fill``...); omitted ones stay
            as each cell has them.
        borders: Border lines by position (``top``, ``bottom``, ``left``,
            ``right``, ``inside_h``, ``inside_v``, ``diag_up``,
            ``diag_down``), each ``{"style": "thin", "color": "#000000"}`` or
            None to remove that line.
        clear_borders: Remove every border first.
        merge: True merges each range, False unmerges what it overlaps, None
            leaves merges alone.
        sheet: Sheet name; the active sheet when omitted.
    """

    range: str
    delta: dict[str, Any] = field(default_factory=dict)
    borders: dict[str, Any] = field(default_factory=dict)
    clear_borders: bool = False
    merge: bool | None = None
    sheet: str | None = None


def _bad(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail)


def delta_from_params(values: dict[str, Any]) -> FormatDelta:
    """The :class:`FormatDelta` that ``ledger.format.cells``'s ``delta`` names.

    Raises:
        CommandError: ``invalid_params`` for an unknown attribute or a value of
            the wrong kind.
    """
    unknown = sorted(set(values) - set(DELTA_FIELDS))
    if unknown:
        raise _bad(f"Unknown cell attributes: {', '.join(unknown)}", known=list(DELTA_FIELDS))
    delta = FormatDelta()
    for name, value in values.items():
        if value is None:
            continue
        if name in _DELTA_BOOL:
            ok = isinstance(value, bool)
        elif name in _DELTA_NUMBER:
            ok = isinstance(value, int | float) and not isinstance(value, bool)
        elif name in _DELTA_DICT:
            ok = isinstance(value, dict)
        else:
            ok = isinstance(value, str)
        if not ok:
            raise _bad(f"delta.{name}: unexpected value {value!r}", attribute=name)
        setattr(delta, name, value)
    return delta


def delta_to_params(delta: FormatDelta) -> dict[str, Any]:
    """The ``delta`` parameter that stands for ``delta``'s set attributes."""
    out: dict[str, Any] = {}
    for name in DELTA_FIELDS:
        value = getattr(delta, name)
        if name == "clear_fill":
            if value:
                out[name] = True
        elif value is not None:
            out[name] = value
    return out


def borders_from_params(values: dict[str, Any]) -> dict[str, BorderStyle | None]:
    """Border lines by position, from ``ledger.format.cells``'s ``borders``.

    Raises:
        CommandError: ``invalid_params`` for an unknown position or line.
    """
    out: dict[str, BorderStyle | None] = {}
    for position, line in values.items():
        if position not in BORDER_POSITIONS:
            raise _bad(f"Unknown border position: {position}", known=list(BORDER_POSITIONS))
        if line is None:
            out[position] = None
            continue
        if not isinstance(line, dict):
            raise _bad(f"borders.{position}: expected an object or null", position=position)
        style = line.get("style") or "thin"
        color = line.get("color") or None
        spec = line.get("color_spec")
        if not isinstance(style, str) or (color is not None and not isinstance(color, str)):
            raise _bad(f"borders.{position}: unexpected line {line!r}", position=position)
        out[position] = BorderStyle(style, color, dict(spec) if isinstance(spec, dict) else None)
    return out


def borders_to_params(borders: dict[str, BorderStyle | None]) -> dict[str, Any]:
    """The ``borders`` parameter that stands for ``borders``."""
    out: dict[str, Any] = {}
    for position, line in borders.items():
        if line is None:
            out[position] = None
            continue
        item: dict[str, Any] = {"style": line.style, "color": line.color or ""}
        if line.color_spec:
            item["color_spec"] = dict(line.color_spec)
        out[position] = item
    return out


def apply_format_cells(
    sheet: SheetDataModel,
    rects: list[Rect],
    delta: FormatDelta,
    borders: dict[str, BorderStyle | None],
    *,
    clear_borders: bool = False,
    merge: bool | None = None,
) -> None:
    """Format ``rects`` of ``sheet`` the way the Format Cells dialog does."""
    sides = ("border_top", "border_bottom", "border_left", "border_right")
    for rect in rects:
        r1, c1, r2, c2 = rect

        def apply(cell: CellData, r: int, c: int, r1=r1, c1=c1, r2=r2, c2=c2) -> None:
            sheet.apply_delta_to(cell, delta)
            if clear_borders:
                for side in (*sides, "border_diag_up", "border_diag_down"):
                    setattr(cell, side, None)
            # Outer edges on the range boundary, inside lines between its cells.
            edges = {
                "border_top": "top" if r == r1 else "inside_h",
                "border_bottom": "bottom" if r == r2 else "inside_h",
                "border_left": "left" if c == c1 else "inside_v",
                "border_right": "right" if c == c2 else "inside_v",
                "border_diag_up": "diag_up",
                "border_diag_down": "diag_down",
            }
            for side, key in edges.items():
                if key in borders:
                    line = borders[key]
                    setattr(cell, side, line.clone() if line is not None else None)

        sheet.format_range(r1, c1, r2, c2, apply)
        if merge is True and (r1 != r2 or c1 != c2):
            sheet.add_merge(r1, c1, r2, c2)
        elif merge is False:
            sheet.merges = [
                m for m in sheet.merges if m[2] < r1 or m[0] > r2 or m[3] < c1 or m[1] > c2
            ]
    sheet.dirty = True


def parse_rects(text: str) -> list[Rect]:
    """The rectangles of a comma-separated list of A1 ranges."""
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if not parts:
        raise _bad("range is empty", range=text)
    return [parse_rect(part) for part in parts]


def format_cells(session: DocumentSession, params: FormatCellsParams) -> dict[str, Any]:
    """Body of ``ledger.format.cells``."""
    led = ledger(session)
    sheet = cell_sheet_of(session, params.sheet)
    rects = parse_rects(params.range)
    for rect in rects:
        if not is_whole_lines(sheet, rect):
            require_cells(rect)
    delta = delta_from_params(params.delta)
    borders = borders_from_params(params.borders)
    check_sheet(sheet, "formatCells", rects=rects)
    scope = [part for rect in rects for part in scope_of(rect, 1 if borders else 0)]
    with led.undoable_edit("format", sheet=sheet, scope=scope) as target:
        apply_format_cells(
            target,
            rects,
            delta,
            borders,
            clear_borders=params.clear_borders,
            merge=params.merge,
        )
    return {"sheet": sheet.name, "range": ",".join(a1(rect) for rect in rects)}


def commands() -> list[CommandSpec]:
    """The ``ledger.format.*`` commands."""
    return [
        CommandSpec(
            name="ledger.format.cells",
            label="设置单元格格式",
            run=format_cells,
            params_model=FormatCellsParams,
            kind=SPREADSHEET,
            summary="设置单元格格式对话框的全部设置：数字、对齐、字体、边框、图案、保护和合并",
        ),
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
