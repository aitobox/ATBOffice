# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Legacy VML (``w:pict``) style and wrap handling shared by the DOCX reader and writer.

A VML shape keeps its geometry in a CSS-like ``style`` attribute (``width:72pt;
margin-left:1cm;mso-position-horizontal:center``) and its text wrapping in a
``w10:wrap`` child. The reader turns them into :class:`FloatProperties`; the writer
patches them back from the model so a moved or rewrapped picture keeps its markup.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    WrapDist,
    WrapMode,
    WrapSide,
)

NS_W10 = "urn:schemas-microsoft-com:office:word"

# VML CSS properties that hold lengths and must reach layout as points.
VML_LENGTH_KEYS = frozenset(
    {
        "width",
        "height",
        "left",
        "top",
        "margin-left",
        "margin-top",
        "margin-right",
        "margin-bottom",
        "mso-wrap-distance-left",
        "mso-wrap-distance-top",
        "mso-wrap-distance-right",
        "mso-wrap-distance-bottom",
    }
)
_UNIT_PT = (
    ("emu", 1.0 / 12700.0),
    ("pt", 1.0),
    ("pc", 12.0),
    ("in", 72.0),
    ("px", 0.75),
    ("cm", 72.0 / 2.54),
    ("mm", 72.0 / 25.4),
)
# DrawingML arrowhead -> v:stroke startarrow / endarrow, and back.
DML_ARROW_TO_VML = {
    "triangle": "block",
    "stealth": "classic",
    "arrow": "open",
    "oval": "oval",
    "diamond": "diamond",
}
VML_ARROW_TO_DML = {vml: dml for dml, vml in DML_ARROW_TO_VML.items()}
_VML_ARROW_SIZES = {
    "w": ("width", {"narrow": "sm", "wide": "lg"}),
    "len": ("length", {"short": "sm", "long": "lg"}),
}
# v:stroke dashstyle -> DrawingML dash; Word writes the dots as patterns.
VML_DASH_TO_DML = {
    "shortdot": "sysDot",
    "1 1": "sysDot",
    "shortdash": "sysDash",
    "3 1": "sysDash",
    "dash": "dash",
    "dashdot": "dashDot",
    "longdash": "lgDash",
    "longdashdot": "lgDashDot",
    "longdashdotdot": "lgDashDotDot",
}
# w10:wrap type -> wrap mode ("none" and a missing element mean no wrapping).
VML_WRAP_TYPES = {
    "square": WrapMode.SQUARE,
    "tight": WrapMode.TIGHT,
    "through": WrapMode.THROUGH,
    "topandbottom": WrapMode.TOP_BOTTOM,
}
WRAP_MODE_TO_VML = {
    WrapMode.SQUARE: "square",
    WrapMode.TIGHT: "tight",
    WrapMode.THROUGH: "through",
    WrapMode.TOP_BOTTOM: "topAndBottom",
}
VML_WRAP_SIDES = {
    "both": WrapSide.BOTH,
    "left": WrapSide.LEFT,
    "right": WrapSide.RIGHT,
    "largest": WrapSide.LARGEST,
}
VML_POS_H_REL = {
    "text": "column",
    "char": "character",
    "margin": "margin",
    "page": "page",
    "left-margin-area": "leftMargin",
    "right-margin-area": "rightMargin",
    "inner-margin-area": "insideMargin",
    "outer-margin-area": "outsideMargin",
}
VML_POS_V_REL = {
    "text": "paragraph",
    "line": "line",
    "margin": "margin",
    "page": "page",
    "top-margin-area": "topMargin",
    "bottom-margin-area": "bottomMargin",
    "inner-margin-area": "insideMargin",
    "outer-margin-area": "outsideMargin",
}
VML_POS_H_ALIGN = frozenset({"left", "center", "right", "inside", "outside"})
VML_POS_V_ALIGN = frozenset({"top", "center", "bottom", "inside", "outside"})


def vml_css_length_pt(raw: str) -> float | None:
    """Convert a VML CSS length to points; a unitless number is a CSS pixel."""
    value = raw.strip().lower()
    scale = 0.75
    for unit, unit_scale in _UNIT_PT:
        if value.endswith(unit):
            value, scale = value[: -len(unit)], unit_scale
            break
    try:
        return float(value) * scale
    except ValueError:
        return None


def vml_coordinate_pt(raw: str) -> float:
    """One number of ``from``, ``to`` or ``points`` in points; a bare number is taken as it is."""
    value = raw.strip().lower()
    scale = 1.0
    for unit, unit_scale in _UNIT_PT:
        if value.endswith(unit):
            value, scale = value[: -len(unit)], unit_scale
            break
    try:
        number = float(value) * scale
    except ValueError:
        return 0.0
    return number if math.isfinite(number) else 0.0


def vml_polyline_points(raw: str | None) -> list[tuple[float, float]]:
    """The corners in ``v:polyline/@points``; empty when there are fewer than two."""
    numbers = [vml_coordinate_pt(p) for p in re.split(r"[\s,]+", (raw or "").strip()) if p]
    points = list(zip(numbers[::2], numbers[1::2], strict=False))
    return points if len(points) > 1 else []


def vml_own_points(shape: Any) -> list[tuple[float, float]]:
    """The corners a ``v:line`` or ``v:polyline`` places itself by, or none.

    They are measured from the point its style puts it at, so they say where the shape is
    as well as how large it is (#1156).
    """
    tag = str(shape.tag).rsplit("}", 1)[-1]
    if tag == "polyline":
        return vml_polyline_points(shape.get("points"))
    if tag != "line" or not shape.get("to"):
        return []
    ends = []
    for name in ("from", "to"):
        x, _, y = (shape.get(name) or "0,0").strip().partition(",")
        if not y:  # separated by a space
            x, _, y = x.partition(" ")
        ends.append((vml_coordinate_pt(x), vml_coordinate_pt(y)))
    return ends


def vml_points_origin(shape: Any) -> tuple[float, float]:
    """The upper left corner of :func:`vml_own_points`, (0, 0) for any other shape."""
    points = vml_own_points(shape)
    if not points:
        return 0.0, 0.0
    return min(x for x, _ in points), min(y for _, y in points)


def vml_rotation_deg(raw: str | None) -> float:
    """A VML ``rotation`` value in degrees (``fd`` suffix: 1/65536 degree)."""
    text = (raw or "").strip().lower()
    scale = 1.0
    if text.endswith("fd"):
        text, scale = text[:-2], 1.0 / 65536.0
    elif text.endswith("deg"):
        text = text[:-3]
    try:
        return float(text) * scale
    except ValueError:
        return 0.0


def vml_arrowhead(
    stroke: Any, side: str, attr: Callable[[Any, str], str | None]
) -> dict[str, str] | None:
    """The arrowhead a ``v:stroke`` puts at its ``side`` ("start" or "end"), if any."""
    kind = VML_ARROW_TO_DML.get((attr(stroke, f"{side}arrow") or "").strip().lower())
    if kind is None:
        return None
    end = {"type": kind}
    for key, (part, sizes) in _VML_ARROW_SIZES.items():
        end[key] = sizes.get((attr(stroke, f"{side}arrow{part}") or "").strip().lower(), "med")
    return end


def split_vml_style(style: str) -> list[tuple[str, str]]:
    """``style`` as ordered (lower-case key, value) pairs."""
    pairs: list[tuple[str, str]] = []
    for part in style.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        pairs.append((k.strip().lower(), v.strip()))
    return pairs


def join_vml_style(pairs: list[tuple[str, str]]) -> str:
    return ";".join(f"{k}:{v}" for k, v in pairs)


def find_w10_wrap(shape: Any) -> Any | None:
    for child in shape:
        if isinstance(child.tag, str) and child.tag == f"{{{NS_W10}}}wrap":
            return child
    return None


def vml_float_properties(props: dict[str, Any], shape: Any) -> FloatProperties:
    """Build floating layout from a VML shape's parsed style and its w10:wrap child."""
    z_index = int(props.get("z-index", 0) or 0)
    behind = z_index < 0
    wrap_el = find_w10_wrap(shape)
    wrap_type = str(wrap_el.get("type", "")).lower() if wrap_el is not None else ""
    wrap = VML_WRAP_TYPES.get(wrap_type)
    if wrap is None:
        wrap = WrapMode.BEHIND if behind else WrapMode.IN_FRONT
    side_raw = str(wrap_el.get("side", "")).lower() if wrap_el is not None else ""
    side = VML_WRAP_SIDES.get(side_raw, WrapSide.BOTH)

    h_rel = VML_POS_H_REL.get(str(props.get("mso-position-horizontal-relative", "text")), "column")
    v_rel = VML_POS_V_REL.get(str(props.get("mso-position-vertical-relative", "text")), "paragraph")
    h_align = str(props.get("mso-position-horizontal", ""))
    v_align = str(props.get("mso-position-vertical", ""))
    pos_h = PositionH(
        rel=h_rel,
        align=h_align if h_align in VML_POS_H_ALIGN else None,
        offset=float(props.get("margin-left", props.get("left", 0.0))),
    )
    pos_v = PositionV(
        rel=v_rel,
        align=v_align if v_align in VML_POS_V_ALIGN else None,
        offset=float(props.get("margin-top", props.get("top", 0.0))),
    )
    own_x, own_y = vml_points_origin(shape)
    pos_h.offset += own_x
    pos_v.offset += own_y
    default_dist = WrapDist()
    dist = WrapDist(
        top=float(props.get("mso-wrap-distance-top", default_dist.top)),
        bottom=float(props.get("mso-wrap-distance-bottom", default_dist.bottom)),
        left=float(props.get("mso-wrap-distance-left", default_dist.left)),
        right=float(props.get("mso-wrap-distance-right", default_dist.right)),
    )
    return FloatProperties(
        wrap=wrap,
        side=side,
        dist=dist,
        pos_h=pos_h,
        pos_v=pos_v,
        z_index=z_index,
        behind=behind,
    )
