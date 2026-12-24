# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Colours, line styles, effects and quick styles offered for drawing objects.

One list for Quire, Ledger and Lectern, so that Picture Tools and Drawing Tools offer
the same choices everywhere. Labels are Chinese source text; sizes are in points.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

COLORS: tuple[tuple[str, str], ...] = (
    ("白色", "#FFFFFF"),
    ("黑色", "#000000"),
    ("红色", "#C00000"),
    ("橙色", "#F79646"),
    ("黄色", "#FFC000"),
    ("绿色", "#00B050"),
    ("蓝色", "#0070C0"),
    ("紫色", "#7030A0"),
)

LINE_WEIGHTS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.25, 3.0, 4.5, 6.0)

#: DrawingML ``prstDash`` value -> label.
DASHES: dict[str, str] = {
    "solid": "实线",
    "sysDot": "圆点",
    "sysDash": "方点",
    "dash": "短划线",
    "dashDot": "划线-点",
    "lgDash": "长划线",
    "lgDashDot": "长划线-点",
    "lgDashDotDot": "长划线-点-点",
}

#: Arrowheads of a line -> label, the head where it starts, the head where it ends.
ARROWS: dict[str, tuple[str, str | None, str | None]] = {
    "none": ("无箭头", None, None),
    "end": ("终点箭头", None, "triangle"),
    "start": ("起点箭头", "triangle", None),
    "both": ("双向箭头", "triangle", "triangle"),
    "stealth": ("燕尾箭头", None, "stealth"),
    "oval": ("圆形箭头", None, "oval"),
}

_SHADOW = {"blur": 4.0, "dist": 3.0, "angle": 45.0, "color": "#000000", "alpha": 0.4}

#: Effect -> label, shadow, glow.
EFFECTS: dict[str, tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = {
    "none": ("无效果", None, None),
    "shadow_bottom_right": ("右下斜偏移投影", _SHADOW, None),
    "shadow_center": ("居中投影", {**_SHADOW, "dist": 0.0, "blur": 8.0}, None),
    "shadow_bottom": ("向下偏移投影", {**_SHADOW, "angle": 90.0}, None),
    "glow_blue": ("蓝色发光", None, {"rad": 8.0, "color": "#4F81BD", "alpha": 0.6}),
    "glow_orange": ("橙色发光", None, {"rad": 8.0, "color": "#F79646", "alpha": 0.6}),
}

#: An effect besides those of :data:`EFFECTS`: no shadow, while a glow stays.
NO_SHADOW = "no_shadow"


@dataclass(frozen=True)
class ShapeStyle:
    """A ready-made fill, outline and text colour for shapes (Office 2010 theme)."""

    key: str
    label: str
    fill: str
    line: str
    text: str


SHAPE_STYLES: tuple[ShapeStyle, ...] = (
    ShapeStyle("shapeStyleOutlineBlue", "彩色轮廓 - 蓝色", "#FFFFFF", "#4F81BD", "#000000"),
    ShapeStyle("shapeStyleFillBlue", "彩色填充 - 蓝色", "#4F81BD", "#385D8A", "#FFFFFF"),
    ShapeStyle("shapeStyleFillRed", "彩色填充 - 红色", "#C0504D", "#8C3836", "#FFFFFF"),
    ShapeStyle("shapeStyleFillGreen", "彩色填充 - 绿色", "#9BBB59", "#71893F", "#FFFFFF"),
    ShapeStyle("shapeStyleFillPurple", "彩色填充 - 紫色", "#8064A2", "#5C4776", "#FFFFFF"),
    ShapeStyle("shapeStyleFillOrange", "彩色填充 - 橙色", "#F79646", "#B66D31", "#FFFFFF"),
    ShapeStyle("shapeStyleLight", "浅色 1 轮廓", "#F2F2F2", "#7F7F7F", "#000000"),
)


@dataclass(frozen=True)
class PictureStyle:
    """A ready-made frame for pictures.

    ``line`` is the outline colour or "none", ``effect`` a key of :data:`EFFECTS` and
    ``geom`` the shape the picture is cut to; "rect" leaves it whole.
    """

    label: str
    line: str = "none"
    width: float = 1.0
    effect: str = "none"
    geom: str = "rect"


PICTURE_STYLES: tuple[PictureStyle, ...] = (
    PictureStyle("无样式"),
    PictureStyle("简单框架，白色", "#FFFFFF", 7.0, "shadow_bottom_right"),
    PictureStyle("简单框架，黑色", "#000000", 6.0),
    PictureStyle("细边框，灰色", "#7F7F7F", 1.0),
    PictureStyle("矩形投影", effect="shadow_bottom_right"),
    PictureStyle("圆角矩形", effect="shadow_bottom_right", geom="roundRect"),
    PictureStyle("柔化椭圆", geom="ellipse"),
    PictureStyle("椭圆，黑色边框", "#000000", 4.0, geom="ellipse"),
)

#: Picture corrections: brightness and contrast, -1..1.
CORRECTIONS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (0.2, 0.0),
    (0.4, 0.0),
    (-0.2, 0.0),
    (-0.4, 0.0),
    (0.0, 0.2),
    (0.0, 0.4),
    (0.0, -0.2),
    (0.2, 0.2),
    (-0.2, 0.2),
)


def dash_of(name: str | None) -> str:
    """The key of :data:`DASHES` for a stored dash name ("dot" is the round dot)."""
    return {"dot": "sysDot", "": "solid"}.get(name or "", name or "")


def arrow_ends(key: str) -> tuple[dict[str, str] | None, dict[str, str] | None]:
    """The DrawingML ``headEnd`` and ``tailEnd`` of an entry of :data:`ARROWS`."""
    _label, start, end = ARROWS[key]

    def spec(kind: str | None) -> dict[str, str] | None:
        return {"type": kind, "w": "med", "len": "med"} if kind else None

    return spec(start), spec(end)


def arrows_of(head: Any, tail: Any) -> str | None:
    """The entry of :data:`ARROWS` a line has, whatever the size of its arrowheads."""

    def kind(end: Any) -> str | None:
        name = end.get("type") if isinstance(end, dict) else end
        return None if name in (None, "", "none") else str(name)

    now = (kind(head), kind(tail))
    return next((key for key, (_label, *ends) in ARROWS.items() if tuple(ends) == now), None)


def effect_parts(key: str, glow: Any = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The shadow and the glow that an effect gives an object, which has ``glow`` now."""
    if key == NO_SHADOW:
        return None, dict(glow) if glow else None
    _label, shadow, new_glow = EFFECTS[key]
    return dict(shadow) if shadow else None, dict(new_glow) if new_glow else None


def effect_of(shadow: Any, glow: Any) -> str | None:
    """The entry of :data:`EFFECTS` that ``shadow`` and ``glow`` make up, if one does."""

    def same(now: Any, want: dict[str, Any] | None) -> bool:
        if not now or want is None:
            return not now and want is None
        get = now.get if isinstance(now, dict) else lambda k: getattr(now, k, None)
        return all(_equal(get(k), v) for k, v in want.items())

    for key, (_label, want_shadow, want_glow) in EFFECTS.items():
        if same(shadow, want_shadow) and same(glow, want_glow):
            return key
    return None


def _equal(now: Any, want: Any) -> bool:
    if isinstance(want, str):
        return str(now).upper() == want.upper()
    return isinstance(now, (int, float)) and abs(float(now) - float(want)) < 0.01
