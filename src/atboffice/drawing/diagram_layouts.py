# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Places of the shapes in Office diagrams, for every editor (no Qt, #1273).

The measures are those of the layout definitions ``equation1``, ``radial3``, ``radial5``,
``vList5``, ``pList2``, ``bList2``, ``hList3``, ``PictureStrips`` and ``hProcess11``. The parts of
a diagram fill a frame of ``width`` x ``height`` and are centred in it.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

#: The largest text of a node, in points, and the smallest it is shrunk to.
_LARGEST, _SMALLEST = 65.0, 5.0
#: Height of a line, and margin on each side of the text, in font sizes.
_LINE, _MARGIN = 1.08, 0.1
#: The part of an ellipse's box that its text goes in.
_INSCRIBED = 2**-0.5


@dataclass(frozen=True)
class DiagramPart:
    """A shape of a diagram: which item it shows, and where."""

    # "node", "arrow" (between two nodes, without text), "list" (the sub-items),
    # "picture" (the place for a node's picture), "band" (behind all others)
    kind: str
    item: int  # the item it belongs to
    x: float
    y: float
    w: float
    h: float
    geometry: str
    style: str  # ``styleLbl`` of the colours and the quick style
    index: int  # the how manieth of ``count`` shapes with this style it is
    count: int
    rotation: float = 0.0  # degrees clockwise


def equation_parts(count: int, width: float, height: float) -> list[DiagramPart]:
    """``equation1``: circles in a row with plus signs, and an equals sign before the last."""
    sign, space = 0.58, 0.58 * 0.14
    step = 1.0 + sign + 2.0 * space
    size = min(height, width / (1.0 + (count - 1) * step))
    left = (width - size * (1.0 + (count - 1) * step)) / 2.0
    middle = height / 2.0
    parts = []
    for i in range(count):
        x = left + i * step * size
        node = (x, middle - size / 2.0, size, size)
        parts.append(DiagramPart("node", i, *node, "ellipse", "node1", i, count))
        if i == count - 1:
            break
        geometry = "mathEqual" if i == count - 2 else "mathPlus"
        side = sign * size
        place = (x + (1.0 + space) * size, middle - side / 2.0, side, side)
        parts.append(DiagramPart("arrow", i, *place, geometry, "sibTrans2D1", i, count - 1))
    return parts


def radial_parts(around: int, width: float, height: float) -> list[DiagramPart]:
    """``radial5``: item 0 in the middle, and arrows from it to the ``around`` others.

    The sizes are counted in widths of the middle circle. The others are a quarter larger
    where there is room for them, else as large as the middle one, or smaller from the
    seventh on.
    """
    if around <= 0:
        side = min(width, height)
        place = ((width - side) / 2.0, (height - side) / 2.0, side, side)
        return [DiagramPart("node", 0, *place, "ellipse", "node0", 0, 1)]
    gap, apart = 0.4, 1.3
    smallest = max(0.5, 1.0 - 0.1 * max(0, math.ceil((around - 6) / 2.0)))
    chord = 2.0 * math.sin(math.pi / around) if around > 1 else math.inf
    # Next to each other the circles keep 0.3 of their width free.
    fitting = (0.5 + gap) * chord / max(1e-9, apart - chord / 2.0) if chord < 2 * apart else 1.25
    node = max(smallest, min(1.25, fitting))
    radius = max(0.5 + gap + node / 2.0, node * apart / chord)
    angles = [2.0 * math.pi * i / around - math.pi / 2.0 for i in range(around)]
    centres = [(0.0, 0.0), *((radius * math.cos(a), radius * math.sin(a)) for a in angles)]
    sizes = [1.0] + [node] * around
    edges = [
        (x - s / 2.0, y - s / 2.0, x + s / 2.0, y + s / 2.0)
        for (x, y), s in zip(centres, sizes, strict=True)
    ]
    x0, y0 = min(e[0] for e in edges), min(e[1] for e in edges)
    x1, y1 = max(e[2] for e in edges), max(e[3] for e in edges)
    unit = min(width / (x1 - x0), height / (y1 - y0))
    left = (width - unit * (x1 + x0)) / 2.0
    top = (height - unit * (y1 + y0)) / 2.0

    def part(kind: str, i: int, x: float, y: float, w: float, h: float, *rest: str) -> DiagramPart:
        place = (left + (x - w / 2.0) * unit, top + (y - h / 2.0) * unit, w * unit, h * unit)
        turn = math.degrees(angles[i - 1]) if kind == "arrow" else 0.0
        order, count = (max(0, i - 1), around) if i else (0, 1)
        return DiagramPart(kind, i, *place, rest[0], rest[1], order, count, turn)

    parts = [part("node", 0, 0.0, 0.0, 1.0, 1.0, "ellipse", "node0")]
    for i, angle in enumerate(angles, 1):
        # An arrow takes up about half of the way between two circles and is 0.34 wide.
        way = radius - 0.5 - node / 2.0
        reach = 0.5 + way / 2.0
        x, y = reach * math.cos(angle), reach * math.sin(angle)
        parts.append(part("arrow", i, x, y, way * 0.53, 0.34, "rightArrow", "sibTrans2D1"))
        parts.append(part("node", i, *centres[i], node, node, "ellipse", "node1"))
    return parts


def overlapping_radial_parts(around: int, width: float, height: float) -> list[DiagramPart]:
    """``radial3``: item 0 in the middle, and circles half as wide that overlap its edge."""
    node, overlap = 0.5, 0.2 * 0.5
    # From the middle one, and from each other, they are a fifth of their width too near.
    radius = 0.5 + node / 2.0 - overlap
    if around > 1:
        radius = max(radius, (node - overlap) / (2.0 * math.sin(math.pi / around)))
    # A single one stands on the right.
    first = -math.pi / 2.0 if around > 1 else 0.0
    angles = [first + 2.0 * math.pi * i / around for i in range(around)]
    circles = [(0.0, 0.0, 1.0)]
    circles += [(radius * math.cos(a), radius * math.sin(a), node) for a in angles]
    x0, y0 = min(x - s / 2.0 for x, _y, s in circles), min(y - s / 2.0 for _x, y, s in circles)
    x1, y1 = max(x + s / 2.0 for x, _y, s in circles), max(y + s / 2.0 for _x, y, s in circles)
    unit = min(width, height) / max(x1 - x0, y1 - y0)
    left, top = (width - unit * (x0 + x1)) / 2.0, (height - unit * (y0 + y1)) / 2.0
    parts = []
    for i, (x, y, size) in enumerate(circles):
        side = size * unit
        place = (left + x * unit - side / 2.0, top + y * unit - side / 2.0, side, side)
        parts.append(DiagramPart("node", i, *place, "ellipse", "vennNode1", i, around + 1))
    return parts


def picture_caption_parts(count: int, width: float, height: float) -> list[DiagramPart]:
    """``pList2``: a band with a place for a picture above the card of each item."""
    if count <= 0:
        return []
    band = (0.0, 0.0, width, height * 0.45)
    parts = [DiagramPart("band", 0, *band, "roundRect", "alignAccFollowNode1", 0, 1)]
    column = width * 0.94 / (count + 0.1 * (count - 1))
    for i in range(count):
        x = width * 0.03 + i * column * 1.1
        picture = (x, height * 0.06, column, height * 0.33)
        parts.append(DiagramPart("picture", i, *picture, "roundRect", "fgImgPlace1", i, count))
        card = (x, height * 0.45, column, height * 0.55)
        parts.append(DiagramPart("node", i, *card, "round2SameRect", "node1", i, count))
    return parts


def picture_accent_parts(count: int, width: float, height: float) -> list[DiagramPart]:
    """``bList2``: cards in rows, each on a bar with a round place for a picture (#1328)."""
    if count <= 0:
        return []
    tall, gap, row_gap = 1.06, 0.08, 0.16  # in widths of a block
    sizes = {}
    for columns in range(1, count + 1):
        rows = math.ceil(count / columns)
        across = width / (columns + gap * (columns - 1))
        sizes[columns] = min(across, height / (tall * rows + row_gap * (rows - 1)))
    columns = max(sizes, key=lambda number: (sizes[number], -number))
    size, rows = sizes[columns], math.ceil(count / columns)
    top = (height - size * (tall * rows + row_gap * (rows - 1))) / 2.0
    card_h, card_w = 0.65 * tall * size, 0.923 * size
    bar_h, disc = 0.43 * card_h, 0.35 * card_w
    parts = []
    for i in range(count):
        row, column = divmod(i, columns)
        held = min(columns, count - row * columns)  # the last row is centred
        x = (width - size * (held + gap * (held - 1))) / 2.0 + column * size * (1.0 + gap)
        y = top + row * size * (tall + row_gap)
        card = (x, y, card_w, card_h)
        parts.append(DiagramPart("list", i, *card, "round2SameRect", "bgAcc1", i, count))
        bar = (x, y + card_h, card_w, bar_h)
        parts.append(DiagramPart("node", i, *bar, "rect", "alignNode1", i, count))
        place = (x + size - disc, y + tall * size - disc, disc, disc)
        parts.append(DiagramPart("picture", i, *place, "ellipse", "fgAccFollowNode1", i, count))
    return parts


def table_list_parts(columns: int, width: float, height: float) -> list[DiagramPart]:
    """``hList3``: a bar over ``columns`` of sub-items, and a thin one below them (#1329)."""
    roof, base = height * 0.3, height * 0.07
    parts = [DiagramPart("node", 0, 0.0, 0.0, width, roof, "rect", "dkBgShp", 0, 1)]
    column = width / max(1, columns)
    for i in range(columns):
        place = (i * column, roof, column, height - roof - base)
        parts.append(DiagramPart("list", i, *place, "rect", "node1", i, columns))
    foot = (0.0, height - base, width, base)
    parts.append(DiagramPart("band", 0, *foot, "rect", "dkBgShp", 0, 1))
    return parts


def picture_strip_parts(count: int, width: float, height: float) -> list[DiagramPart]:
    """``PictureStrips``: wide boxes for text, each with a picture over its left end (#1362).

    They are three times as wide as high, and stand in as many columns as make them largest.
    """
    if count <= 0:
        return []
    wide, deep, gap = 3.0, 1.03, 0.1  # in heights of a strip; its box reaches below it
    filled = 0.908  # of the height, where that sets the size: measured in PowerPoint 2010
    sizes = {}
    for columns in range(1, count + 1):
        rows = math.ceil(count / columns)
        across = width / (wide * columns + gap * (columns - 1))
        sizes[columns] = min(across, filled * height / (deep * rows + gap * (rows - 1)))
    columns = max(sizes, key=lambda number: (sizes[number], -number))
    size, rows = sizes[columns], math.ceil(count / columns)
    top = (height - size * (deep * rows + gap * (rows - 1))) / 2.0
    parts = []
    for i in range(count):
        row, column = divmod(i, columns)
        held = min(columns, count - row * columns)  # the last row is centred
        left = (width - size * (wide * held + gap * (held - 1))) / 2.0
        x, y = left + column * size * (wide + gap), top + row * size * (deep + gap)
        across = wide * size
        box = (x + 0.04 * across, y + 0.13 * size, 0.96 * across, 0.9 * size)
        parts.append(DiagramPart("node", i, *box, "rect", "trAlignAcc1", i, count))
        place = (x, y, 0.21 * across, 0.315 * across)
        parts.append(DiagramPart("picture", i, *place, "rect", "fgImgPlace1", i, count))
    return parts


def block_list_parts(has_items: Sequence[bool], width: float, height: float) -> list[DiagramPart]:
    """``vList5``: a block for each item and beside it, where it has any, its sub-items."""
    count = len(has_items)
    row = height / (count + 0.05 * (count - 1))
    held = sum(has_items)
    parts, lists = [], 0
    for i, has in enumerate(has_items):
        y = i * row * 1.05
        if has:
            # A box with two round corners, turned so that they are on the right.
            w, h = width * 0.64, row * 0.8
            x_mid, y_mid = width * 0.68, y + row / 2.0
            place = (x_mid - h / 2.0, y_mid - w / 2.0, h, w)
            look = ("round2SameRect", "alignAccFollowNode1", lists, held, 90.0)
            parts.append(DiagramPart("list", i, *place, *look))
            lists += 1
        # Above the list, whose edge it covers.
        block = (0.0, y, width * 0.36, row)
        parts.append(DiagramPart("node", i, *block, "roundRect", "node1", i, count))
    return parts


def timeline_parts(
    shares: Sequence[float], width: float, height: float, reverse: bool = False
) -> list[DiagramPart]:
    """``hProcess11``: dots along a broad arrow, with labels above and below it in turn (#1381).

    ``shares`` holds the width of each label, where 1 is that of a label nobody has resized.
    """
    if not shares:
        return []
    band = (0.0, height * 0.3, width, height * 0.4)
    turn = 180.0 if reverse else 0.0
    parts = [DiagramPart("band", 0, *band, "notchedRightArrow", "bgShp", 0, 1, turn)]
    count, gap = len(shares), 0.05
    # The head of the arrow is left free.
    unit = width * 0.9 / (sum(shares) + gap * (count - 1))
    x = 0.0
    for i, share in enumerate(shares):
        column = share * unit
        left = width - x - column if reverse else x
        label = (left, height * 0.6 if i % 2 else 0.0, column, height * 0.4)
        parts.append(DiagramPart("node", i, *label, "rect", "revTx", i, count))
        side = min(height * 0.1, column)
        dot = (left + (column - side) / 2.0, (height - side) / 2.0, side, side)
        parts.append(DiagramPart("dot", i, *dot, "ellipse", "node1", i, count))
        x += column + gap * unit
    return parts


def _em(text: str) -> float:
    """About how wide ``text`` is, in font sizes."""
    return sum(1.0 if unicodedata.east_asian_width(ch) in "WF" else 0.53 for ch in text)


def _line_count(text: str, room: float) -> int:
    """Lines ``text`` breaks into at spaces, for lines of ``room`` font sizes."""
    lines, used = 1, 0.0
    for word in text.split(" "):
        wide = _em(word)
        if used and used + 0.25 + wide > room:
            lines, used = lines + 1, wide
        else:
            used += wide + (0.25 if used else 0.0)
    return lines


def common_font_size(
    texts: Sequence[tuple[Sequence[str], float, float]], margin: float = _MARGIN
) -> float:
    """The size in points at which every one of ``texts`` fits: its lines, a width and a height.

    ``margin`` is what stays free on each side, in font sizes.
    """
    size = _LARGEST
    while size > _SMALLEST:
        fits = True
        for lines, width, height in texts:
            room = width / size - 2.0 * margin
            words = [word for line in lines for word in line.split(" ")]
            count = sum(_line_count(line, room) for line in lines)
            if max(map(_em, words), default=0.0) > room or (
                count * _LINE + 2.0 * margin > height / size
            ):
                fits = False
                break
        if fits:
            return size
        size -= 0.5
    return _SMALLEST


def text_room(part: DiagramPart) -> tuple[float, float]:
    """Width and height of the text rectangle of ``part``, before its margins."""
    share = _INSCRIBED if part.geometry == "ellipse" else 1.0
    return part.w * share, part.h * share


__all__ = [
    "DiagramPart",
    "block_list_parts",
    "common_font_size",
    "equation_parts",
    "overlapping_radial_parts",
    "picture_accent_parts",
    "picture_caption_parts",
    "picture_strip_parts",
    "radial_parts",
    "table_list_parts",
    "text_room",
    "timeline_parts",
]
