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
from atboffice.drawing.object_styles import arrow_ends, effect_parts
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.drawing.text_effects_xml import HALF_REFLECTION
from atboffice.modules.spreadsheet.commands._common import sheet_of
from atboffice.modules.spreadsheet.commands.drawings import _drawing, record_all
from atboffice.modules.spreadsheet.commands.protection import check_sheet
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.floating_object import rotate_object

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
        arrows: Arrowheads of the lines and connectors among the objects.
        effect: A shadow or a glow, "none" for neither, or "no_shadow" to keep a glow.
        text: Text colour, "#RRGGBB".
        text_line: Outline of the letters, "#RRGGBB" or "none".
        text_line_width: Width of the letters' outline in points.
        text_effect: Shadow or glow of the letters, with the names of ``effect``.
        text_reflection: Show a reflection of the letters below them.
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
    arrows: Literal["none", "end", "start", "both", "stealth", "oval"] | None = None
    effect: (
        Literal[
            "none",
            "no_shadow",
            "shadow_bottom_right",
            "shadow_center",
            "shadow_bottom",
            "glow_blue",
            "glow_orange",
        ]
        | None
    ) = None
    text: str | None = None
    text_line: str | None = None
    text_line_width: float | None = None
    text_effect: (
        Literal[
            "none",
            "no_shadow",
            "shadow_bottom_right",
            "shadow_center",
            "shadow_bottom",
            "glow_blue",
            "glow_orange",
        ]
        | None
    ) = None
    text_reflection: bool | None = None
    sheet: str | None = None


#: Outline of letters that had none, in pixels: Office's 0.75 pt.
TEXT_LINE_WIDTH = 1.0


_PX_PER_PT = 96.0 / 72.0


def styled_letters(
    now: dict[str, Any],
    line: str | None,
    line_width: float | None,
    effect: str | None,
    reflection: bool | None,
) -> dict[str, Any]:
    """``now``, the effects of some letters, with the settings given. ``line_width`` is in the
    unit of ``now``. A width for letters without an outline gives them a black one."""
    new = dict(now)
    if line == "none":
        new.pop("line", None)
    elif line is not None or line_width is not None:
        old = now.get("line") or {"width": TEXT_LINE_WIDTH, "color": "#000000", "alpha": 1.0}
        new["line"] = dict(old)
        if line is not None:
            new["line"] |= {"color": line.upper(), "alpha": 1.0}
        if line_width is not None:
            new["line"]["width"] = line_width
    if effect is not None:
        shadow, glow = effect_parts(effect, now.get("glow"))
        new |= {"shadow": shadow, "glow": glow}
    if reflection is not None:
        kept = now.get("reflection") or dict(HALF_REFLECTION)
        new["reflection"] = kept if reflection else None
    return {key: value for key, value in new.items() if value}


def _text_effects(obj: Any, params: StyleObjectsParams) -> dict[str, Any]:
    """The change to the letters of ``obj``: their own fill, outline and effects."""
    now = dict(obj.text_effects or {})
    width = params.text_line_width
    new = styled_letters(
        now,
        params.text_line,
        None if width is None else width * _PX_PER_PT,
        params.text_effect,
        params.text_reflection,
    )
    if params.text is not None:
        new.pop("fill", None)  # a plain colour takes the place of a gradient or picture
    return {} if new == now else {"text_effects": new or None}


def _with_text(member: Any, params: StyleObjectsParams) -> Any:
    """A copy of a group's ``member``, and of the members of that, with the text settings."""
    out = member.clone()
    if member.kind != "image":
        for name, value in _text_effects(member, params).items():
            setattr(out, name, value)
        if params.text is not None:
            out.text_color = params.text.upper()
    out.children = [_with_text(o, params) for o in member.children]
    return out


def _check_color(value: str | None, what: str, none: bool = True) -> None:
    if value is None or (none and value == "none") or _HEX.fullmatch(value):
        return
    raise _invalid(f'{what} must be "#RRGGBB"{" or none" if none else ""}, not {value!r}')


def _check_line_width(what: str, value: float | None) -> None:
    if value is not None and not 0 < value <= MAX_LINE_WIDTH:
        raise _invalid(f"{what} must be more than 0 points", **{what: value})


def is_line(obj: Any) -> bool:
    """Whether ``obj`` is a line or connector, which can have arrowheads."""
    return obj.kind == "line" or obj.geometry in OPEN_GEOMETRIES


def _arrowheads(obj: Any, key: str) -> dict[str, Any]:
    head, tail = arrow_ends(key)
    return {
        "head_end": head["type"] if head else "",
        "tail_end": tail["type"] if tail else "",
        "head_end_spec": head,
        "tail_end_spec": tail,
        "geometry": obj.geometry or "line",  # a line drawn without one has no line ends
        "line_visible": True,
    }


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
    _check_color(params.text_line, "text_line")
    _check_line_width("line_width", params.line_width)
    _check_line_width("text_line_width", params.text_line_width)
    if params.arrows is not None and not any(is_line(o) for o in objs):
        raise _invalid("only lines and connectors have arrowheads")
    common = _outline(params)
    shape_only: dict[str, Any] = {}
    if params.fill == "none":
        shape_only["fill_type"] = "none"
    elif params.fill is not None:
        shape_only = {"fill_type": "solid", "fill_color": params.fill.upper(), "fill_alpha": 1.0}
    if params.text is not None:
        shape_only["text_color"] = params.text.upper()
    letters = any(
        v is not None
        for v in (
            params.text,
            params.text_line,
            params.text_line_width,
            params.text_effect,
            params.text_reflection,
        )
    )
    others = params.arrows is not None or params.effect is not None
    if not (common or shape_only or letters or others):
        raise _invalid(
            "say what to change: fill, line, line_width, line_dash, arrows, effect, text, "
            "text_line, text_line_width, text_effect or text_reflection"
        )
    if letters and all(o.kind == "image" for o in objs):
        raise _invalid("only shapes and text boxes have a fill and text")
    values: dict[int, dict[str, Any]] = {}
    for obj in objs:
        values[obj.id] = {**common, **({} if obj.kind == "image" else shape_only)}
        if letters and obj.kind != "image":
            values[obj.id] |= _text_effects(obj, params)
            if obj.children:
                values[obj.id]["children"] = [_with_text(o, params) for o in obj.children]
        if params.arrows is not None and is_line(obj):
            values[obj.id] |= _arrowheads(obj, params.arrows)
        if params.effect is not None:
            shadow, glow = effect_parts(params.effect, obj.glow)
            values[obj.id] |= {"shadow": shadow, "glow": glow}
    if not letters and not any(values.values()):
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
        turned = obj.clone()
        rotate_object(turned, sheet.geometry, angle + params.by)
        names = ("rotation", "from_point", "to_point", "abs_rect", "anchor_resolved", "xfrm_size")
        attrs |= {name: getattr(turned, name) for name in names}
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
            summary="设置形状和图片的填充、轮廓、效果，以及文字的颜色、轮廓和效果",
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
