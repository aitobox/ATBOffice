# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Matrix category layouts for SmartArt (matrix, cycleMatrix).

``cycleMatrix`` is Office's Cycle Matrix (``cycle4``, #1251): the first four items as the
quarters of a disc, clockwise from the top left, each with its sub-items as bullets on a card
in the corner behind it. The proportions are those of the layout definition.
"""

from __future__ import annotations

import math
from typing import Any

from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts.base import node_shape, poly_box, tb
from atboffice.modules.presentation.smartart.layouts.office_lists import bullet_lines, text_lines

_CYCLE_ASPECT = 1.3
_CARD_W, _CARD_H = 0.38, 0.32
#: The part of a card, from its outer side and edge, that holds its text.
_CARD_TEXT_W, _CARD_TEXT_H = 0.7, 0.75
#: Radius of the quarters and the gap from each to the middle, as shares of the height.
_QUARTER, _GAP = 0.433, 0.01
#: The text of a quarter lies in the largest square that fits into it.
_QUARTER_TEXT = math.sqrt(0.5)
_ARC_STEPS = 32
#: Office's space around the text of a quarter and of a card, in font sizes.
_QUARTER_MARGINS, _CARD_MARGINS = (0.56, 0.56), (0.6, 0.6)
#: The sides (-1 or 1) of the quarters: top left, top right, bottom right, bottom left.
_CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))


def make_matrix(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Basic Matrix."""
    n = max(1, len(items))
    c = math.ceil(math.sqrt(n))
    r = math.ceil(n / c)
    g = 0.05
    s = min(box["w"] / (c + (c - 1) * g), box["h"] / (r + (r - 1) * g))
    w = min(box["w"] / (c + (c - 1) * g), s * 1.6)
    x0 = box["x"] + (box["w"] - (c * w + (c - 1) * g * s)) / 2.0
    y0 = box["y"] + (box["h"] - (r * s + (r - 1) * g * s)) / 2.0

    return [
        node_shape(
            it,
            i,
            n,
            "roundRect",
            x0 + (i % c) * (w + g * s),
            y0 + (i // c) * s * (1.0 + g),
            w,
            s,
            {"adj": [8000]},
        )
        for i, it in enumerate(items)
    ]


def _quarter(cx: float, cy: float, sx: int, sy: int, radius: float) -> list[list[float]]:
    """A quarter of a disc: its corner at (cx, cy), its arc towards the side (sx, sy)."""
    angles = [math.pi / 2.0 * step / _ARC_STEPS for step in range(_ARC_STEPS + 1)]
    arc = [[cx + sx * radius * math.cos(a), cy + sy * radius * math.sin(a)] for a in angles]
    return [[cx, cy], *arc]


def _round_arrow(cx: float, cy: float, w: float, h: float, turn: int) -> list[list[float]]:
    """The upper ``circularArrow`` with its default guides, or the lower one (``turn`` -1)."""
    thick = min(w, h) * 0.125
    end = math.radians(340.96)
    outer = (w / 2.0 - thick / 2.0, h / 2.0 - thick / 2.0)
    middle = (outer[0] - thick / 2.0, outer[1] - thick / 2.0)
    inner = (outer[0] - thick, outer[1] - thick)

    def at(radii: tuple[float, float], angle: float, out: float = 0.0) -> list[float]:
        across, down = (radii[0] + out) * math.cos(angle), (radii[1] + out) * math.sin(angle)
        return [cx + turn * across, cy + turn * down]

    angles = [math.pi + (end - math.pi) * step / _ARC_STEPS for step in range(_ARC_STEPS + 1)]
    head = [at(middle, end, thick), at(middle, 2.0 * math.pi), at(middle, end, -thick)]
    return [
        *(at(outer, angle) for angle in angles),
        *head,
        *(at(inner, angle) for angle in reversed(angles)),
    ]


def make_cycle_matrix(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Cycle Matrix. Like PowerPoint it always has four quarters and shows no fifth item."""
    if not items:
        return []
    w = min(box["w"], box["h"] * _CYCLE_ASPECT)
    h = w / _CYCLE_ASPECT
    cx, cy = box["x"] + box["w"] / 2.0, box["y"] + box["h"] / 2.0
    shown = items[: len(_CORNERS)]
    cards: list[dict[str, Any]] = []
    quarters: list[dict[str, Any]] = []
    for index, (sx, sy) in enumerate(_CORNERS):
        item = shown[index] if index < len(shown) else SmartArtItem(id=f"empty{index}")
        radius, gap = h * _QUARTER, h * _GAP
        corner_x, corner_y = cx + sx * gap, cy + sy * gap
        side = radius * _QUARTER_TEXT
        quarter = node_shape(item, index, len(_CORNERS), "poly", 0.0, 0.0, 0.0, 0.0)
        quarter.update(poly_box(_quarter(corner_x, corner_y, sx, sy, radius)))
        quarter["lookId"] = item.id
        quarter["text"] = {
            "lines": text_lines(item, 0),
            "box": tb(
                min(corner_x, corner_x + sx * side), min(corner_y, corner_y + sy * side), side, side
            ),
            "anchor": "ctr",
            "align": "ctr",
            "margins": _QUARTER_MARGINS,
        }
        quarters.append(quarter)
        if not item.kids:
            continue
        card_w, card_h = w * _CARD_W, h * _CARD_H
        left = cx - w / 2.0 if sx < 0 else cx + w / 2.0 - card_w
        top = cy - h / 2.0 if sy < 0 else cy + h / 2.0 - card_h
        text_w, text_h = card_w * _CARD_TEXT_W, card_h * _CARD_TEXT_H
        cards.append(
            {
                "role": "child",
                "geom": "roundRect",
                "adj": [10000],
                "frame": True,
                "x": left,
                "y": top,
                "w": card_w,
                "h": card_h,
                "rot": 0.0,
                "itemId": item.id,
                "lookId": item.kids[0].id,
                "level": 1,
                "styleLbl": "bgAcc1",
                "colorIdx": index,
                "colorCnt": len(_CORNERS),
                "fontGroup": "card",
                "text": {
                    "lines": bullet_lines(item),
                    "box": tb(
                        left if sx < 0 else left + card_w - text_w,
                        top if sy < 0 else top + card_h - text_h,
                        text_w,
                        text_h,
                    ),
                    "anchor": "t",
                    "align": "l",
                    "margins": _CARD_MARGINS,
                },
            }
        )
    arrows = [
        {
            "role": "arrow",
            "rot": 0.0,
            "itemId": "",
            "level": 0,
            "styleLbl": "fgShp",
            "colorIdx": 0,
            "colorCnt": 1,
            **poly_box(_round_arrow(cx, cy - turn * h * 0.025, w * 0.115, w * 0.1, turn)),
        }
        for turn in (1, -1)
    ]
    return cards + quarters + arrows
