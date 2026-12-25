# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where an object is anchored in its text, and room for objects that may not overlap (#938)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from atboffice.modules.writer.layout.portions import (
    AnchorPlace,
    ParagraphLayout,
    measure_text_width,
)
from atboffice.modules.writer.layout.wrap import FloatBox
from atboffice.modules.writer.models.document import Paragraph, ilen
from atboffice.modules.writer.models.drawing import WrapMode

if TYPE_CHECKING:
    from atboffice.modules.writer.layout.pagination import Page

_TOUCH = 0.01  # points two objects side by side may share through rounding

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


def _may_overlap(fb: FloatBox) -> bool:
    fp = getattr(fb.item, "float_pr", None)
    return fp is None or bool(fp.allow_overlap)


def keep_apart(fb: FloatBox, others: list[FloatBox], page: Page) -> None:
    """Move ``fb`` below the objects it may not overlap (wp:anchor allowOverlap="0").

    One of the two objects is enough to forbid it, whether text wraps around them or not.
    What counts is what they cover once turned, with their effects (#948). An object of the
    header or footer does not forbid it to those of the body. ``fb`` stays on the page, like
    a floating table that may not overlap.
    """
    if getattr(fb.item, "float_pr", None) is None:
        return
    free = _may_overlap(fb)
    left, top, right, bottom = fb.wrap_rect()
    limit = max(top, page.height - (bottom - top))
    start = top
    for other in sorted(others, key=lambda o: o.wrap_rect()[1]):
        if other.item is fb.item:
            continue
        if free and (_may_overlap(other) or any(other is hf for hf in page.hf_wrap_boxes)):
            continue
        o_left, o_top, o_right, o_bottom = other.wrap_rect()
        if (
            o_left < right - _TOUCH
            and left < o_right - _TOUCH
            and o_top < bottom - _TOUCH
            and top < o_bottom - _TOUCH
        ):
            gap = other.dist.bottom if other.wrap_mode in TEXT_WRAPS else 0.0
            shift = min(o_bottom + gap, limit) - top
            top, bottom = top + shift, bottom + shift
    if top == start:
        return
    fb.y = round(fb.y + top - start, 2)
    if fb.polygon:
        fb.polygon = [(px, py + top - start) for px, py in fb.polygon]
