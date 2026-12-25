# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text above an anchor wraps around an object placed higher on the page (#936).

The object may be anchored in a table cell, and may be a floating table (#946).

Pages are filled from top to bottom, so an object is known only when its anchor is
reached. When it reaches over text that is already set, the document is laid out again
with the object on its page from the start.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from atboffice.modules.writer.layout.float_anchor import TEXT_WRAPS
from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs
from atboffice.modules.writer.layout.wrap import FloatBox, calculate_line_segments

if TYPE_CHECKING:
    from atboffice.modules.writer.layout.pagination import (
        Page,
        PageFragment,
        PaginationResult,
    )

#: How often the layout is repeated until the objects and the text agree.
MAX_REFLOWS = 3
_TOLERANCE = 0.5


@dataclasses.dataclass
class EarlyFloats:
    """Objects to put on their page before its text, and where their anchors want them.

    Floating tables count as objects.
    """

    boxes: dict[int, list[FloatBox]] = dataclasses.field(default_factory=dict)  # by page index
    wanted: dict[int, FloatBox] = dataclasses.field(default_factory=dict)  # by id(owner)

    def holds(self, owner: Any) -> bool:
        """Whether ``owner`` is one of the objects put on their page early."""
        return any(fb.owner is owner for found in self.boxes.values() for fb in found)

    def on_page(self, index: int) -> list[FloatBox]:
        """The drawing objects to put on page ``index``."""
        found = self.boxes.get(index, ())
        return [dataclasses.replace(fb) for fb in found if fb.table is None]

    def tables_on_page(self, index: int) -> list[FloatBox]:
        """The floating tables to put on page ``index``."""
        found = self.boxes.get(index, ())
        return [dataclasses.replace(fb) for fb in found if fb.table is not None]


def _covers_line(fb: FloatBox, line: Any, left: float, top: float, width: float) -> bool:
    """Whether ``line`` of a column at ``left`` (``width`` wide) runs into ``fb``."""
    if not any(po.width > 0 for po in line.portions):
        return False
    inset = max(0.0, (line.height - line.ascent - line.descent) / 2.0)
    x0 = left + line.indent_left
    x1 = x0 + line.width
    free = calculate_line_segments(
        left, left + width, top, max(1.0, line.height - _TOLERANCE), [fb], text_inset=inset
    )
    return not any(a <= x0 + _TOLERANCE and x1 <= b + _TOLERANCE for a, b in free)


def _is_anchored_in(fb: FloatBox, frag: PageFragment) -> bool:
    """Whether ``frag`` is what ``fb`` moves with: its paragraph, or the table it is in."""
    tl = frag.table_layout
    if fb.table is not None:
        return tl is not None and tl.table is fb.table
    if frag.paragraph is not None:
        return any(run is fb.item for run in frag.paragraph.runs)
    return tl is not None and any(
        run is fb.item for para, *_ in iter_table_paragraphs(tl, 0.0, 0.0) for run in para.runs
    )


def floats_over_earlier_text(page: Page) -> list[FloatBox]:
    """The objects of ``page`` that lie on text set before the paragraph anchoring them."""
    candidates = [fb for fb in page.float_boxes if fb.item is not None]
    candidates += [fb for fb in page.table_wrap_boxes if fb.table is not None]
    candidates = [fb for fb in candidates if fb.wrap_mode in TEXT_WRAPS]
    if not candidates:
        return []
    placed = [
        (col, frag) for region in page.regions for col in region.columns for frag in col.fragments
    ]
    out = []
    for fb in candidates:
        anchor = next((i for i, (_, frag) in enumerate(placed) if _is_anchored_in(fb, frag)), 0)
        if any(
            _covers_line(
                fb,
                line,
                page.body_left + col.left,
                page.body_top + col.top + frag.top + line.top,
                col.width,
            )
            for col, frag in placed[:anchor]
            for line in frag.lines
        ):
            out.append(fb)
    return out


def _homes(pages: list[Page]) -> dict[int, list[int]]:
    """The indexes of the pages each object is on, by id(owner)."""
    homes: dict[int, list[int]] = {}
    for i, page in enumerate(pages):
        for fb in (*page.float_boxes, *page.table_wrap_boxes):
            if fb.owner is not None:
                homes.setdefault(id(fb.owner), []).append(i)
    return homes


def _moved(a: FloatBox, b: FloatBox) -> bool:
    return abs(a.x - b.x) > _TOLERANCE or abs(a.y - b.y) > _TOLERANCE


def settle_floats(
    first: PaginationResult, lay_out: Callable[[EarlyFloats], PaginationResult]
) -> PaginationResult:
    """``first``, or the layout in which text also avoids the objects anchored below it.

    ``lay_out`` repeats the layout with objects placed early. An object whose anchor then
    leaves the page would chase its own text for ever: it stays as it was.
    """
    best = first
    given_up: set[int] = set()
    boxes = {i: floats_over_earlier_text(page) for i, page in enumerate(first.pages)}
    for _ in range(MAX_REFLOWS):
        boxes = {i: found for i, found in boxes.items() if found}
        if not boxes:
            break
        early = EarlyFloats(boxes)
        result = lay_out(early)
        homes = _homes(result.pages)
        strays = {
            id(fb.owner)
            for i, found in boxes.items()
            for fb in found
            if homes.get(id(fb.owner)) != [i]
            # A table that no longer fits its column flows with the text instead.
            or (fb.table is not None and id(fb.table) not in early.wanted)
        }
        given_up |= strays
        settled = not strays
        # A table is drawn where it was put. Away from its place it could cover another
        # one, so such a layout is only a step on the way.
        adrift = any(
            fb.table is not None and _moved(early.wanted.get(id(fb.table), fb), fb)
            for found in boxes.values()
            for fb in found
        )
        if not strays and not adrift:
            best = result
        following: dict[int, list[FloatBox]] = {}
        known: set[int] = set()
        for i, found in boxes.items():
            for fb in found:
                known.add(id(fb.owner))
                if id(fb.owner) in given_up:
                    continue
                wanted = early.wanted.get(id(fb.owner), fb)
                if _moved(wanted, fb):
                    settled = False
                following.setdefault(i, []).append(wanted)
        for i, page in enumerate(result.pages):
            for fb in floats_over_earlier_text(page):
                if id(fb.owner) not in known | given_up:
                    settled = False
                    following.setdefault(i, []).append(fb)
        if settled:
            break
        boxes = following
    return best
