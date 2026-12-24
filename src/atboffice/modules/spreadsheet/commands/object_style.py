# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.object.style`` and ``ledger.object.turn``: format drawing objects.

The same settings as ``quire.object.style`` and ``quire.object.turn``, for any number of
objects on one sheet in one undo step.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.drawing.object_styles import EFFECTS
from atboffice.modules.spreadsheet.commands._common import sheet_of
from atboffice.modules.spreadsheet.commands.drawings import _drawing, record_all
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET

_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
MAX_LINE_WIDTH = 1584.0  # points, Office's limit


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail)


def _targets(sheet: Any, object_ids: list[int]) -> list[Any]:
    """The objects to change; charts have their own commands."""
    if not object_ids:
        raise _invalid("say which objects")
    check_sheet(sheet, "objects")
    objs = [_drawing(sheet, object_id) for object_id in dict.fromkeys(object_ids)]
    if charts := [o.id for o in objs if o.kind == "chart"]:
        raise _invalid("a chart is formatted with ledger.chart.format", charts=charts)
    return objs


@dataclass
class StyleObjectsParams:
    """Fill, outline, effects and text colour; what is left out stays as it is.

    A picture has an outline (its border) and effects, but no fill or text.

    Attributes:
        object_ids: The objects' ids on their sheet.
        fill: "#RRGGBB" or "none".
        line: Outline colour, "#RRGGBB" or "none".
        line_width: Outline width in points.
        line_dash: Outline dash style.
        effect: A shadow or a glow, or "none" for neither.
        text: Text colour, "#RRGGBB".
        sheet: Sheet name; the active sheet when omitted.
    """

    object_ids: list[int]
    fill: str | None = None
    line: str | None = None
    line_width: float | None = None
    line_dash: (
        Literal[
            "solid",
            "sysDot",
            "sysDash",
            "dash",
            "dashDot",
            "lgDash",
            "lgDashDot",
            "lgDashDotDot",
        ]
        | None
    ) = None
    effect: (
        Literal[
            "none",
            "shadow_bottom_right",
            "shadow_center",
            "shadow_bottom",
            "glow_blue",
            "glow_orange",
        ]
        | None
    ) = None
    text: str | None = None
    sheet: str | None = None


def _check_color(value: str | None, what: str, none: bool = True) -> None:
    if value is None or (none and value == "none") or _HEX.fullmatch(value):
        return
    raise _invalid(f'{what} must be "#RRGGBB"{" or none" if none else ""}, not {value!r}')


def _outline(params: StyleObjectsParams) -> dict[str, Any]:
    if params.line == "none":
        return {"line_visible": False}
    values: dict[str, Any] = {}
    if params.line is not None:
        values["line_color"] = params.line.upper()
    if params.line_width is not None:
        values["line_width"] = params.line_width
    if params.line_dash is not None:
        values |= {"line_dash": params.line_dash, "line_custom_dash": None}
    if values:
        values["line_visible"] = True  # a change to a hidden outline shows it
    return values


def style_objects(session: DocumentSession, params: StyleObjectsParams) -> dict[str, Any]:
    """Body of ``ledger.object.style``."""
    sheet = sheet_of(session, params.sheet)
    objs = _targets(sheet, params.object_ids)
    _check_color(params.fill, "fill")
    _check_color(params.line, "line")
    _check_color(params.text, "text", none=False)
    if params.line_width is not None and not 0 < params.line_width <= MAX_LINE_WIDTH:
        raise _invalid("line_width must be more than 0 points", line_width=params.line_width)
    common = _outline(params)
    if params.effect is not None:
        _label, shadow, glow = EFFECTS[params.effect]
        common |= {"shadow": dict(shadow) if shadow else None, "glow": dict(glow) if glow else None}
    shape_only: dict[str, Any] = {}
    if params.fill == "none":
        shape_only["fill_type"] = "none"
    elif params.fill is not None:
        shape_only = {"fill_type": "solid", "fill_color": params.fill.upper(), "fill_alpha": 1.0}
    if params.text is not None:
        shape_only["text_color"] = params.text.upper()
    if not common and not shape_only:
        raise _invalid("say what to change: fill, line, line_width, line_dash, effect or text")
    values = {o.id: {**common, **({} if o.kind == "image" else shape_only)} for o in objs}
    if not any(values.values()):
        raise _invalid("only shapes and text boxes have a fill and text")
    record_all(session, sheet, "设置对象格式", values)
    return {"sheet": sheet.name, "object_ids": [o.id for o in objs]}


@dataclass
class TurnObjectsParams:
    """Turn objects ``by`` degrees clockwise, or ``flip`` them as in a mirror.

    Attributes:
        object_ids: The objects' ids on their sheet.
        by: Degrees clockwise.
        flip: The way to flip.
        sheet: Sheet name; the active sheet when omitted.
    """

    object_ids: list[int]
    by: float = 0.0
    flip: Literal["horizontal", "vertical"] | None = None
    sheet: str | None = None


def turn_objects(session: DocumentSession, params: TurnObjectsParams) -> dict[str, Any]:
    """Body of ``ledger.object.turn``."""
    sheet = sheet_of(session, params.sheet)
    objs = _targets(sheet, params.object_ids)
    if not params.by % 360.0 and params.flip is None:
        raise _invalid("say how far to turn the objects, or which way to flip them")
    values: dict[int, dict[str, Any]] = {}
    for obj in objs:
        angle = float(obj.rotation or 0.0)
        attrs: dict[str, Any] = {}
        if params.flip is not None:
            name = "flip_h" if params.flip == "horizontal" else "flip_v"
            attrs[name] = not getattr(obj, name)
            angle = -angle  # a mirror turns the other way
        attrs["rotation"] = (angle + params.by) % 360.0
        values[obj.id] = attrs
    record_all(session, sheet, "旋转" if params.flip is None else "翻转", values)
    return {"sheet": sheet.name, "rotation": [o.rotation for o in objs]}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="ledger.object.style",
            label="设置对象格式",
            run=style_objects,
            params_model=StyleObjectsParams,
            kind=SPREADSHEET,
            summary="设置形状和图片的填充、轮廓、效果和文字颜色",
        ),
        CommandSpec(
            name="ledger.object.turn",
            label="旋转",
            run=turn_objects,
            params_model=TurnObjectsParams,
            kind=SPREADSHEET,
            summary="按角度旋转或翻转形状和图片",
        ),
    ]
