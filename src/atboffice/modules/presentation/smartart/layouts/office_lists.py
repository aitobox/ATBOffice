# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Office lists that show every level of their outline (#1143).

``bulletList`` is Office's Basic Block List (``default``) with sub-items: each block holds
its item and, below it, the bullets. ``ruleList`` is the Vertical Box List (``list1``): bars
one below the other, each on the upper edge of a frame for its sub-items. The proportions
are those of the layout definitions and of PowerPoint 2010's pictures of them.

``pList2`` is Picture Caption List (#1280): each item and its bullets on a card, below a band
with a place for a picture (:func:`~atboffice.drawing.diagram_layouts.picture_caption_parts`).

``bList2`` is Picture Accent Blocks (#1328): the bullets of an item on a card, above a bar with
the item. ``hList3`` is Table List (#1329): the first item above its sub-items, side by side.
``PictureStrips`` is Picture Strips (#1362): boxes with a picture over their left end.
"""

from __future__ import annotations

from typing import Any

from atboffice.drawing.diagram_layouts import (
    picture_accent_parts,
    picture_caption_parts,
    picture_strip_parts,
    table_list_parts,
)
from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts.base import node_shape, tb
from atboffice.modules.presentation.smartart.layouts.list_layouts import make_block_list

#: Sub-items are smaller than their item, and stand this far apart (in their font sizes).
_CHILD_SCALE = 0.78
_BULLET_STEP = 0.44
#: Room for a bullet; one that is wider would push its text to the next tab stop.
_BULLET = 0.52
#: The same beside text of its own size, as PowerPoint sets it for about 16 pt.
_WIDE_BULLET = 0.84
#: Left of the text of a strip, as a share of its box: 0.6 points for each of its millimetres.
_STRIP_MARGIN = 0.6 * 25.4 / 72.0
#: The corners of a card of Picture Accent Blocks, as a share of its shorter side.
_CARD_CORNER = 0.08
_LINE_SPACING = {"pct": 90.0}
_AFTER_ITEM = {"pct": 35.0}
_AFTER_CHILD = {"pct": 15.0}
#: Room round the text of a card, in font sizes, as in a drawing PowerPoint saved.
_CARD_MARGIN = 0.56

# Shares of a bar's height: how much of it lies on its frame, and how far a frame without
# text reaches down. A line of text in the frame adds _FRAME_LINE.
_BAR_ON_FRAME = 0.5
_FRAME = 0.88
_FRAME_LINE = 0.52
#: The bar of the largest text (65 pt) the layout allows.
_TALLEST_BAR = 151.0
_BAR_FONT_SHARE = 2.324


def text_lines(item: SmartArtItem, level: int) -> list[dict[str, Any]]:
    look = {key: item.fmt[key] for key in ("sz", "b", "i") if key in item.fmt}
    return [{"t": text, "lvl": level, **look} for text in (item.text or "").split("\n")]


def bullet_lines(item: SmartArtItem, level: int = 1) -> list[dict[str, Any]]:
    """The bullets below ``item``, each level indented further than the one above."""
    out: list[dict[str, Any]] = []
    for kid in item.kids:
        for line in text_lines(kid, level):
            line["em"] = {"marL": _BULLET_STEP * (level - 1) + _BULLET, "indent": -_BULLET}
            line["pp"] = {"lnSpc": _LINE_SPACING, "spcAft": _AFTER_CHILD}
            out.append(line)
        out += bullet_lines(kid, level + 1)
    return out


def card_text(item: SmartArtItem) -> dict[str, Any]:
    """The lines of a block or card: its item and, smaller and below it, the bullets."""
    if not item.kids:
        return {"lines": text_lines(item, 0)}
    head = text_lines(item, 0)
    for line in head:
        line["pp"] = {"lnSpc": _LINE_SPACING, "spcAft": _AFTER_ITEM}
    below = bullet_lines(item)
    for line in below:
        line["scale"] = _CHILD_SCALE
    return {"lines": head + below, "anchor": "t", "align": "l"}


def make_bullet_blocks(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Basic Block List whose blocks show their sub-items as bullets."""
    shapes = make_block_list(items, box)
    for item, shape in zip(items, shapes):
        shape["text"]["margins"] = (0.3, 0.3)
        shape["text"].update(card_text(item))
    return shapes


def make_picture_captions(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Picture Caption List: cards that hang from a band of places for pictures."""
    out: list[dict[str, Any]] = []
    for part in picture_caption_parts(len(items), box["w"], box["h"]):
        item = items[part.item]
        x, y = box["x"] + part.x, box["y"] + part.y
        look = {"styleLbl": part.style, "colorIdx": part.index, "colorCnt": part.count, "edge": 1.0}
        if part.kind == "node":
            # The definition turns the card half round; its lower corners are the round ones.
            text = {"box": tb(x, y, part.w, part.h), "anchor": "t", "align": "ctr"}
            text |= {"margins": (_CARD_MARGIN, _CARD_MARGIN), **card_text(item)}
            extra = {**look, "adj": [0, 10500], "lookId": item.id, "text": text}
            place = (x, y, part.w, part.h)
            out.append(node_shape(item, part.index, part.count, part.geometry, *place, extra))
            continue
        shape = {"role": part.kind, "geom": part.geometry, "adj": [10000], "itemId": item.id}
        shape |= {"x": x, "y": y, "w": part.w, "h": part.h, "rot": 0.0, "level": 0, **look}
        shape["lookId"] = "band" if part.kind == "band" else f"picture:{item.id}"
        out.append(shape)
    return out


def _own_size(shape: dict[str, Any]) -> None:
    """Margins follow the size of the text; lines that all say theirs are not fitted."""
    sizes = [line.get("sz") for line in shape["text"]["lines"]]
    if sizes and all(sizes):
        shape["fontSize"] = max(sizes)


def make_picture_accents(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Picture Accent Blocks: a card of bullets on a bar with the item and a place for a picture."""
    out: list[dict[str, Any]] = []
    for part in picture_accent_parts(len(items), box["w"], box["h"]):
        item = items[part.item]
        x, y = box["x"] + part.x, box["y"] + part.y
        look = {"styleLbl": part.style, "colorIdx": part.index, "colorCnt": part.count}
        shape: dict[str, Any] = {"role": part.kind, "geom": part.geometry, "itemId": item.id}
        shape |= {"x": x, "y": y, "w": part.w, "h": part.h, "rot": 0.0, "level": 0, **look}
        if part.kind == "picture":
            shape["lookId"] = f"picture:{item.id}"
        elif part.kind == "node":
            # The rest of the bar is under the picture.
            text = {"box": tb(x, y, part.w * 0.65 / 0.923, part.h), "anchor": "ctr", "align": "l"}
            text |= {"margins": (0.3, 0.0), "lines": text_lines(item, 0)}
            shape |= {"lookId": item.id, "text": text}
        else:
            lines = bullet_lines(item)
            for line in lines:
                level = line["lvl"] - 1
                line["em"] = {"marL": _BULLET_STEP * level + _WIDE_BULLET, "indent": -_WIDE_BULLET}
            # Round corners keep the text of a shape away from its edges.
            inset = 0.29 * _CARD_CORNER * min(part.w, part.h)
            inner = tb(x + inset, y + inset, part.w - 2.0 * inset, part.h - inset)
            text = {"box": inner, "anchor": "t", "align": "l"}
            text |= {"margins": (0.1, 0.3), "lines": lines}
            shape |= {"role": "child", "frame": True, "edge": 1.0}
            shape["adj"] = [_CARD_CORNER * 100000, 0]
            shape |= {"lookId": f"card:{item.id}", "fontGroup": "card", "text": text}
        if "text" in shape:
            _own_size(shape)
        out.append(shape)
    return out


def make_picture_strips(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Picture Strips: an outlined box for each item, with its picture over the left end."""
    out: list[dict[str, Any]] = []
    for part in picture_strip_parts(len(items), box["w"], box["h"]):
        item = items[part.item]
        x, y = box["x"] + part.x, box["y"] + part.y
        look = {"styleLbl": part.style, "colorIdx": part.index, "colorCnt": part.count}
        place = (x, y, part.w, part.h)
        if part.kind == "picture":
            shape: dict[str, Any] = {"role": "picture", "geom": part.geometry, "itemId": item.id}
            shape |= {"x": x, "y": y, "w": part.w, "h": part.h, "rot": 0.0, "level": 0, **look}
            out.append(shape | {"lookId": f"picture:{item.id}"})
            continue
        left = _STRIP_MARGIN * part.w
        text = {"box": tb(x + left, y, part.w - left, part.h), "anchor": "ctr", "align": "l"}
        text |= {"margins": (0.0, 0.3), **card_text(item)}
        extra = {**look, "frame": True, "alpha": 0.4, "edge": 0.75, "text": text}
        out.append(node_shape(item, part.index, part.count, part.geometry, *place, extra))
    return out


def make_table_list(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Table List: a bar with the first item above its sub-items side by side.

    The layout shows one item (``chMax``); the others stay in the outline.
    """
    if not items:
        return []
    head = items[0]
    # Without sub-items there is one empty column.
    kids: list[SmartArtItem | None] = [*head.kids] or [None]
    out: list[dict[str, Any]] = []
    for part in table_list_parts(len(kids), box["w"], box["h"]):
        x, y = box["x"] + part.x, box["y"] + part.y
        kid = kids[part.item] if part.kind == "list" else head
        shape: dict[str, Any] = {"role": "node", "geom": part.geometry, "rot": 0.0, "level": 0}
        shape |= {"x": x, "y": y, "w": part.w, "h": part.h, "itemId": (kid or head).id}
        shape |= {"styleLbl": part.style, "colorIdx": part.index, "colorCnt": part.count}
        if part.kind == "list":
            shape["edge"] = 2.0
        if part.kind == "band" or kid is None:
            shape["role"] = "band"
        else:
            text = {"box": tb(x, y, part.w, part.h), "anchor": "ctr", "align": "ctr"}
            lines = card_text(kid) if part.kind == "list" else {"lines": text_lines(head, 0)}
            shape["text"] = text | {"margins": (0.3, 0.3), **lines}
            shape["fontGroup"] = "column" if part.kind == "list" else "node"
        out.append(shape)
    return out


def make_rule_list(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Vertical Box List: bars on the upper edges of frames."""
    if not items:
        return []
    below = [bullet_lines(item) for item in items]
    frames = [_FRAME + _FRAME_LINE * len(lines) for lines in below]
    bar = min(_TALLEST_BAR, box["h"] / sum(_BAR_ON_FRAME + share for share in frames))
    y = box["y"] + (box["h"] - bar * sum(_BAR_ON_FRAME + share for share in frames)) / 2.0
    count = len(items)
    width, left = box["w"] * 0.7, box["x"] + box["w"] * 0.05
    out: list[dict[str, Any]] = []
    for index, (item, lines, share) in enumerate(zip(items, below, frames)):
        top, height = y + bar * _BAR_ON_FRAME, bar * share
        frame: dict[str, Any] = {
            "role": "child",
            "geom": "rect",
            "frame": True,
            "x": box["x"],
            "y": top,
            "w": box["w"],
            "h": height,
            "rot": 0.0,
            "itemId": item.id,
            "level": 1,
            "styleLbl": "conFgAcc1",
            "colorIdx": index,
            "colorCnt": count,
        }
        if lines:
            inset, down = box["w"] * 0.078, bar * 0.6
            frame["text"] = {
                "lines": lines,
                "box": tb(box["x"] + inset, top + down, box["w"] - 2.0 * inset, height - down),
                "anchor": "t",
                "align": "l",
                "margins": (0.0, 0.0),
            }
        out.append(frame)
        inset = box["w"] * 0.0265
        text = {
            "lines": text_lines(item, 0),
            "box": tb(left + inset, y, width - 2.0 * inset, bar),
            "anchor": "ctr",
            "align": "l",
            "margins": (0.0, (_BAR_FONT_SHARE - 1.2) / 2.0),
        }
        out.append(
            node_shape(
                item, index, count, "roundRect", left, y, width, bar, {"adj": [16667], "text": text}
            )
        )
        y = top + height
    return out


__all__ = [
    "bullet_lines",
    "card_text",
    "make_bullet_blocks",
    "make_picture_accents",
    "make_picture_captions",
    "make_picture_strips",
    "make_rule_list",
    "make_table_list",
    "text_lines",
]
