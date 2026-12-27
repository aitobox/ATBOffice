# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table cells whose text runs up or down (w:tcPr/w:textDirection, #1108).

The text of such a cell is laid out as if the cell lay on its side: lines as long as the
cell is tall, stacked across its width. That lying cell keeps the top left corner of the
real one, and a :class:`TurnedFrame` turns its points into points of the page and back.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

from atboffice.modules.writer.layout.portions import ParagraphLayout

if TYPE_CHECKING:
    from atboffice.modules.writer.layout.table_layout import CellLayout

#: w:textDirection values (transitional and strict) of text turned a quarter to the left...
_UPWARD = frozenset({"btLr", "lr"})
#: ...and to the right. Of these, East Asian letters stay upright in the first two.
_DOWNWARD_UPRIGHT = frozenset({"tbRl", "rl"})
_DOWNWARD = _DOWNWARD_UPRIGHT | {"tbRlV", "rlV"}


def is_turned(text_direction: str | None) -> bool:
    """Whether text of this w:textDirection runs up or down the page."""
    return text_direction in _UPWARD or text_direction in _DOWNWARD


def keeps_letters_upright(text_direction: str | None) -> bool:
    """Whether East Asian letters stand upright in text that runs down the page."""
    return text_direction in _DOWNWARD_UPRIGHT


def turned_margins(
    text_direction: str | None, left: float, top: float, right: float, bottom: float
) -> tuple[float, float, float, float]:
    """The margins (left, top, right, bottom) of the lying cell from those of the real one."""
    if text_direction in _UPWARD:
        return bottom, left, top, right
    return top, right, bottom, left


class TurnedFrame(NamedTuple):
    """The place of a turned cell on the page, in points."""

    x: float
    y: float
    width: float
    height: float
    up: bool

    def to_page(self, x: float, y: float) -> tuple[float, float]:
        """The point of the page where (``x``, ``y``) of the lying cell is drawn."""
        along, across = x - self.x, y - self.y
        if self.up:
            return self.x + across, self.y + self.height - along
        return self.x + self.width - across, self.y + along

    def holds(self, x: float, y: float) -> bool:
        """Whether (``x``, ``y``) of the page is in the cell."""
        return self.x <= x <= self.x + self.width and self.y <= y <= self.y + self.height

    def from_page(self, x: float, y: float) -> tuple[float, float]:
        """The point of the lying cell that is drawn at (``x``, ``y``) of the page."""
        if self.up:
            return self.x + self.y + self.height - y, self.y + x - self.x
        return self.x + y - self.y, self.y + self.x + self.width - x


def turned_frame(cl: CellLayout, table_x: float, table_y: float) -> TurnedFrame | None:
    """The frame of ``cl`` in a table at (``table_x``, ``table_y``); None if not turned."""
    if not is_turned(cl.text_direction):
        return None
    return TurnedFrame(
        table_x + cl.x, table_y + cl.y, cl.width, cl.height, cl.text_direction in _UPWARD
    )


def shorten_turned(cl: CellLayout, height: float) -> None:
    """Give ``cl`` a new ``height``; centred and right-aligned turned lines move along.

    The lines were laid out for the whole cell, and only a part of it is on this page.
    """
    lost = cl.height - height
    cl.height = height
    if lost <= 0.0 or not is_turned(cl.text_direction):
        return
    share = {"center": 0.5, "right": 1.0}
    moved: list[ParagraphLayout] = []
    for k, item in enumerate(cl.block_layouts):
        if not isinstance(item, ParagraphLayout):
            continue
        # Layouts are shared with the other pages and with caches, so these are copies.
        lines = [
            replace(ln, indent_left=max(0.0, ln.indent_left - lost * share.get(ln.jc, 0.0)))
            for ln in item.lines
        ]
        new = replace(item, lines=lines)
        if k == 0 or not moved:
            cl.block_layouts = list(cl.block_layouts)
        cl.block_layouts[k] = new
        moved.append(new)
    cl.paragraphs_layout = moved
