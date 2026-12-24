# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where an object is anchored in its text, and room for objects that may not overlap (#938)."""

from __future__ import annotations

from typing import Any

from atboffice.modules.writer.layout.portions import (
    AnchorPlace,
    ParagraphLayout,
    measure_text_width,
)
from atboffice.modules.writer.layout.wrap import FloatBox
from atboffice.modules.writer.models.document import Paragraph, ilen
from atboffice.modules.writer.models.drawing import WrapMode

TEXT_WRAPS = (WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.THROUGH, WrapMode.TOP_BOTTOM)


def follows_text(item: Any) -> bool:
    """Whether ``item`` is placed from the character or the line it is anchored to."""
    fp = item.float_pr
    if fp is None or fp.use_simple_pos:
        return False
    return fp.pos_h.rel == "character" or fp.pos_v.rel == "line"


def _is_floating(run: Any) -> bool:
    fp = getattr(run, "float_pr", None)
    return fp is not None and fp.wrap not in (WrapMode.INLINE, "inline", None)


def anchor_place(layout: ParagraphLayout, para: Paragraph, item: Any) -> tuple[float, float] | None:
    """Where ``item`` is anchored in ``layout``, from the left and top of the text of ``para``.

    None if that place is before the first line of ``layout``, the rest of a paragraph that
    began on an earlier page.
    """
    offset = 0
    runs = iter(para.runs)
    for run in runs:
        if run is item:
            break
        offset += ilen(run)
    else:
        return None
    offset += 1
    for run in runs:  # objects anchored side by side take no room in the line
        if not _is_floating(run):
            break
        offset += 1
    lines = [ln for ln in layout.lines if ln.portions]
    if not lines:
        return (layout.lines[0].indent_left, layout.lines[0].top) if layout.lines else (0.0, 0.0)
    if offset < lines[0].portions[0].char_offset:
        return None
    for line in lines:
        last = line.portions[-1]
        if offset < last.char_offset + last.length or line is lines[-1]:
            break
    x = line.indent_left
    for po in line.portions:
        if offset >= po.char_offset + po.length:
            x += po.width
            continue
        if offset > po.char_offset and po.text:
            head = po.text[: offset - po.char_offset]
            x += measure_text_width(
                head, po.font_size, po.font_family, bold=po.bold, italic=po.italic
            )
        break
    return x, line.top


def anchor_places(
    flat: ParagraphLayout, wrapped: ParagraphLayout, para: Paragraph
) -> dict[int, AnchorPlace]:
    """Where the objects of a cell's paragraph are anchored, by id(item).

    ``flat`` is the paragraph before its text wraps around them, which gives the place, and
    ``wrapped`` the one shown, which says what line the anchor is in.
    """
    out: dict[int, AnchorPlace] = {}
    for run in para.runs:
        if not _is_floating(run):
            continue
        x, y = anchor_place(flat, para, run) or (0.0, 0.0)
        if run.float_pr.pos_v.rel != "line":
            # Counted from the paragraph's top, it is on the page where that is, and so is
            # the room its text leaves for it.
            out[id(run)] = AnchorPlace(x, y, 0)
            continue
        shown_y = (anchor_place(wrapped, para, run) or (0.0, 0.0))[1]
        line = next((i for i, ln in enumerate(wrapped.lines) if ln.top >= shown_y - 0.01), 0)
        out[id(run)] = AnchorPlace(x, y, line)
    return out


def keep_apart(fb: FloatBox, others: list[FloatBox], page_height: float) -> None:
    """Move ``fb`` below the objects it may not overlap (wp:anchor allowOverlap="0").

    It stays on the page, like a floating table that may not overlap.
    """
    fp = getattr(fb.item, "float_pr", None)
    if fp is None or fp.allow_overlap or fb.wrap_mode not in TEXT_WRAPS:
        return
    limit = max(fb.y, page_height - fb.h)
    for other in sorted(others, key=lambda o: o.y):
        if other.item is fb.item or other.wrap_mode not in TEXT_WRAPS:
            continue
        if (
            other.x < fb.x + fb.w
            and fb.x < other.x + other.w
            and other.y < fb.y + fb.h
            and fb.y < other.y + other.h
        ):
            shift = min(other.y + other.h + other.dist.bottom, limit) - fb.y
            fb.y = round(fb.y + shift, 2)
            if fb.polygon:
                fb.polygon = [(px, py + shift) for px, py in fb.polygon]
