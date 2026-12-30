# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office's process diagrams that show every level of their outline.

``process3`` is Accent Process (#1307): each step has a card for its sub-items that overlaps it.
``hProcess9`` is Continuous Block Process (#1308): the steps lie on one large arrow. The shares
are those of the constraints in the two layout definitions.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts.base import node_shape, tb
from atboffice.modules.presentation.smartart.layouts.office_lists import (
    bullet_lines,
    card_text,
    text_lines,
)
from atboffice.modules.presentation.smartart.text_fitting import wrap_text

#: The largest and the smallest text of both layouts, in points.
_LARGEST, _SMALLEST = 65.0, 5.0

# Accent Process. Widths are shares of a step with its card, or of the space between steps.
_STEP_SPACE = 0.3333
_BOX = 0.83
_ARROW_BEFORE, _ARROW_AFTER = 0.25, 0.22
_ARROW_HEIGHT = 0.62
#: The room for the text of a step, above its card: at most this share of its width high.
_HEADING = 0.4
#: The heights the definition gives in millimetres for a point of text, in points.
_MM = 72.0 / 25.4
_HEADING_HEIGHT, _BOX_HEIGHT, _CARD_HEIGHT = 0.8 * _MM, 1.2 * _MM, 1.6 * _MM
#: Space round the text and below that of a step, in font sizes.
_MARGIN, _BELOW_HEADING = 0.56, 0.3
#: Round corners, as a share of the shorter side, and how far they push the text in.
_CORNER = 0.1
_CORNER_INSET = _CORNER * (1.0 - 0.5**0.5)
_LINE = 1.1  # at the 90 % spacing of diagrams
_CARD_LINE = _LINE + 0.15  # a bullet's line and the space after it


#: Room for the bullets of a card, in font sizes: PowerPoint 2010 gives 34 pt text 22.5 pt.
_BULLET = 0.66


def _card_lines(item: SmartArtItem) -> list[dict[str, Any]]:
    lines = bullet_lines(item)
    for line in lines:
        line["em"] = {"marL": line["em"]["marL"] + line["em"]["indent"] + _BULLET}
        line["em"]["indent"] = -_BULLET
    return lines


def _accent_heights(
    items: list[SmartArtItem], bullets: list[list[dict[str, Any]]], width: float, size: float
) -> tuple[float, float] | None:
    """How high steps and cards ``width`` wide are with text of ``size``; None: it is too large."""
    room = width - 2.0 * _MARGIN * size
    heading = 0.0
    for item in items:
        lines = wrap_text(text_lines(item, 0), room, size) if room > 0.0 else None
        if lines is None:
            return None
        heading = max(heading, (len(lines) * _LINE + _MARGIN + _BELOW_HEADING) * size)
    if heading > _HEADING * width:
        return None
    heading = max(heading, min(_HEADING_HEIGHT * size, _HEADING * width))
    card = _CARD_HEIGHT * size
    inside = room - 2.0 * _CORNER_INSET * width
    for lines_below in bullets:
        lines = wrap_text(lines_below, inside, size) if inside > 0.0 else None
        if lines is None:
            return None
        text = (len(lines) * _CARD_LINE + 2.0 * _MARGIN) * size
        card = max(card, text / (1.0 - 2.0 * _CORNER_INSET))
    return heading, card


def make_accent_process(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Accent Process: steps joined by arrows, each overlapped by the card of its sub-items."""
    if not items:
        return []
    count = len(items)
    unit = box["w"] / (count + (count - 1) * _STEP_SPACE)
    width = _BOX * unit
    bullets = [_card_lines(item) for item in items]
    size, heights = _LARGEST, None
    while size >= _SMALLEST:
        heights = _accent_heights(items, bullets, width, size)
        if heights is not None and sum(heights) <= box["h"]:
            break
        size -= 1.0  # Office gives diagrams whole sizes
    else:  # no size fits: keep the diagram in its frame all the same
        size = _SMALLEST
        heading = min(_HEADING * width, box["h"] / 2.0)
        heights = heading, min(heights[1], box["h"] - heading) if heights else box["h"] - heading
    assert heights is not None
    heading, card = heights
    # Half as high again as its heading at least, so that the card always lies on the step.
    step = min(max(_BOX_HEIGHT * size, 1.5 * heading), heading + card)
    top = box["y"] + (box["h"] - heading - card) / 2.0
    corner = _CORNER_INSET * min(width, card)

    out: list[dict[str, Any]] = []
    for index, (item, lines) in enumerate(zip(items, bullets, strict=True)):
        left = box["x"] + index * unit * (1.0 + _STEP_SPACE)
        look = {"adj": [_CORNER * 100000.0], "colorIdx": index, "colorCnt": count}
        text = {"lines": text_lines(item, 0), "anchor": "t", "align": "l"}
        text |= {"box": tb(left, top, width, step), "margins": (_MARGIN, _MARGIN)}
        place = (left, top, width, step)
        extra = {**look, "edge": 2.0, "text": text, "fontSize": size}
        out.append(node_shape(item, index, count, "roundRect", *place, extra))

        x, y = left + unit - width, top + heading
        below: dict[str, Any] = {"role": "child", "geom": "roundRect", "frame": True, **look}
        below |= {"x": x, "y": y, "w": width, "h": card, "rot": 0.0, "itemId": item.id, "level": 1}
        if lines:
            area = tb(x + corner, y + corner, width - 2.0 * corner, card - 2.0 * corner)
            below["text"] = {"lines": lines, "box": area, "anchor": "t", "align": "l"}
            below["text"]["margins"] = (_MARGIN, _MARGIN)
            below["fontSize"] = size
        out.append(below)

        if index < count - 1:
            gap = unit * (1.0 + _STEP_SPACE) - width
            high = min(heading, _ARROW_HEIGHT * _STEP_SPACE * unit)
            arrow = {"role": "arrow", "geom": "rightArrow", "tintShare": 0.6, "rot": 0.0}
            arrow |= {"x": left + width + _ARROW_BEFORE * gap, "y": top + (heading - high) / 2.0}
            arrow |= {"w": (1.0 - _ARROW_BEFORE - _ARROW_AFTER) * gap, "h": high, "level": 0}
            arrow |= {"itemId": item.id, "colorIdx": index, "colorCnt": count - 1}
            out.append(arrow)
    return out


# Continuous Block Process, as shares of the frame.
_ARROW_WIDTH = 0.85
_BLOCK_WIDTH, _BLOCK_SPACE, _BLOCK_HEIGHT = 0.3, 0.05, 0.4


def make_continuous_block(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Continuous Block Process: blocks in a row on an arrow as high as the diagram."""
    if not items:
        return []
    count = len(items)
    # Blocks that are too many for the row become narrower, with the space between them.
    scale = min(1.0, 1.0 / (count * _BLOCK_WIDTH + (count - 1) * _BLOCK_SPACE))
    width, space = _BLOCK_WIDTH * scale * box["w"], _BLOCK_SPACE * scale * box["w"]
    height = _BLOCK_HEIGHT * box["h"]
    left = box["x"] + (box["w"] - count * width - (count - 1) * space) / 2.0
    top = box["y"] + (box["h"] - height) / 2.0
    arrow = {"role": "arrow", "geom": "rightArrow", "tintShare": 0.4, "rot": 0.0, "level": 0}
    arrow |= {"x": box["x"] + (1.0 - _ARROW_WIDTH) / 2.0 * box["w"], "y": box["y"]}
    arrow |= {"w": _ARROW_WIDTH * box["w"], "h": box["h"]}
    arrow |= {"itemId": items[0].id, "colorIdx": 0, "colorCnt": 1}
    out: list[dict[str, Any]] = [arrow]
    for index, item in enumerate(items):
        x = left + index * (width + space)
        text = {"box": tb(x, top, width, height), "anchor": "ctr", "align": "ctr"}
        text |= {"margins": (0.3, 0.3), **card_text(item)}
        extra = {"edge": 2.0, "adj": [16667], "text": text}
        out.append(node_shape(item, index, count, "roundRect", x, top, width, height, extra))
    return out


__all__ = ["make_accent_process", "make_continuous_block"]
