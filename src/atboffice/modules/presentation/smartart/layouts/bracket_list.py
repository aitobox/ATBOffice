# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``BracketList+Icon``, the Vertical Bracket List: items beside a brace and a card (#1363).

The proportions are those of the layout definition. Rows are only as high as their text, which
is as large as the frame allows, so the layout settles the size of the text itself.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts.base import tb
from atboffice.modules.presentation.smartart.layouts.office_lists import bullet_lines, text_lines
from atboffice.modules.presentation.smartart.text_fitting import measure_with, wrap_text

#: Widths of the item, the brace, the space and the card, as shares of the frame.
_ITEM, _BRACE, _SPACE, _CARD = 0.25, 0.05, 0.02, 0.68
_LARGEST, _SMALLEST = 65.0, 5.0
# In font sizes: a line, what follows a bullet, and the space between rows; then the margins
# of the item at its sides and above and below it, and those of the card.
_LINE, _AFTER, _ROW_GAP = 1.08, 0.15, 0.1
_ITEM_SIDE, _ITEM_MARGIN, _CARD_MARGIN = 0.56, 0.2, 0.3
#: How far the brace curves, in 100000ths of its width.
_CURVE = [35000, 50000]

_Lines = list[dict[str, Any]]


def _rows(
    heads: list[_Lines], cards: list[_Lines], width: float, size: float
) -> list[float] | None:
    """The height of each row for text of ``size``; None where a word is too wide."""
    measure = measure_with()
    heights = []
    for head, card in zip(heads, cards, strict=True):
        item = wrap_text(head, width * _ITEM - 2.0 * _ITEM_SIDE * size, size, measure)
        bullets = wrap_text(card, width * _CARD - 2.0 * _CARD_MARGIN * size, size, measure)
        if item is None or bullets is None:
            return None
        height = size * (_LINE * len(item) + 2.0 * _ITEM_MARGIN)
        if card:
            text = _LINE * len(bullets) + _AFTER * (len(card) - 1)
            height = max(height, size * (text + 2.0 * _CARD_MARGIN))
        heights.append(height)
    return heights


def _settle(
    heads: list[_Lines], cards: list[_Lines], width: float, height: float
) -> tuple[float, list[float]]:
    """The largest size of text whose rows fit, in half points, and their heights."""
    for step in range(round(_LARGEST * 2), round(_SMALLEST * 2) - 1, -1):
        size = step / 2.0
        rows = _rows(heads, cards, width, size)
        if rows and sum(rows) + _ROW_GAP * size * (len(rows) - 1) <= height + 0.01:
            return size, rows
    return _SMALLEST, [height / max(1, len(heads))] * len(heads)


def make_vertical_bracket_list(
    items: list[SmartArtItem], box: dict[str, float]
) -> list[dict[str, Any]]:
    """Each item, a brace, and a card with its sub-items as bullets."""
    if not items:
        return []
    heads = [text_lines(item, 0) for item in items]
    cards = [bullet_lines(item) for item in items]
    left, width = box["x"], box["w"]
    size, rows = _settle(heads, cards, width, box["h"])
    gap = _ROW_GAP * size
    y = box["y"] + (box["h"] - sum(rows) - gap * (len(rows) - 1)) / 2.0
    out: list[dict[str, Any]] = []
    for index, (item, head, card, height) in enumerate(zip(items, heads, cards, rows)):

        def part(role: str, geom: str, x: float, w: float, style: str) -> dict[str, Any]:
            place = {"x": x, "y": y, "w": w, "h": height, "rot": 0.0, "level": 0}
            look = {"styleLbl": style, "colorIdx": index, "colorCnt": len(items)}
            return {"role": role, "geom": geom, "itemId": item.id, **place, **look}

        def text(shape: dict[str, Any], lines: _Lines, **how: Any) -> dict[str, Any]:
            words = {"lines": lines, "box": tb(shape["x"], y, shape["w"], height), "anchor": "ctr"}
            return shape | {"fontSize": size, "text": words | how}

        label = part("node", "rect", left, width * _ITEM, "revTx")
        label |= {"noFill": True, "ink": "dk1"}
        out.append(text(label, head, align="r", margins=(_ITEM_SIDE, _ITEM_MARGIN)))
        brace = part("brace", "leftBrace", left + width * _ITEM, width * _BRACE, "parChTrans1D1")
        out.append(brace | {"adj": _CURVE})
        if card:
            x = left + width * (_ITEM + _BRACE + _SPACE)
            shape = part("card", "rect", x, width * _CARD, "node1")
            margins = (_CARD_MARGIN, _CARD_MARGIN)
            out.append(text(shape, card, align="l", margins=margins))
        y += height + gap
    return out


__all__ = ["make_vertical_bracket_list"]
