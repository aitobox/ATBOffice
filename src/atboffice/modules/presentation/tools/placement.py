# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where a newly inserted table or picture goes, so that it does not land on the text.

Text is measured by estimate: an insert only needs to know roughly which part of a
placeholder its lines fill, and the estimate works without a view or a font database.
"""

from __future__ import annotations

import math
from typing import Any

from atboffice.modules.presentation.models.placeholder_resolver import (
    resolve_unoverridden_placeholders,
)
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody

#: x, y, width, height in points.
Box = tuple[float, float, float, float]

BODY_TYPES = ("body", "obj", "subTitle", "tbl", "pic")
TITLE_TYPES = ("title", "ctrTitle")
FOOTER_TYPES = ("dt", "ftr", "sldNum")

#: Space left between an inserted object and what is already on the slide.
GAP = 12.0
#: An object is shrunk to fit a free area, but not below this share of its size.
MIN_SCALE = 0.4
#: A picture covering this much of the slide is a backdrop, not content to avoid.
_BACKDROP_SHARE = 0.8
_DEFAULT_SIZE = 18.0
_PLACEHOLDER_SIZES = {"title": 44.0, "ctrTitle": 44.0, "subTitle": 32.0, "body": 32.0, "obj": 32.0}
_LINE_HEIGHT = 1.2
#: PowerPoint's row height for a new table (370840 EMU).
TABLE_ROW_H = 29.2


def _overlap(a: Box, b: Box) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def shape_box(shape: Shape) -> Box:
    """The upright box around ``shape``, its rotation included."""
    angle = math.radians(float(shape.rot or 0.0))
    cos_a, sin_a = abs(math.cos(angle)), abs(math.sin(angle))
    w = shape.w * cos_a + shape.h * sin_a
    h = shape.w * sin_a + shape.h * cos_a
    return shape.x + (shape.w - w) / 2.0, shape.y + (shape.h - h) / 2.0, w, h


def text_box(shape: Shape, body: TextBody | None = None) -> Box | None:
    """The part of ``shape`` its text (or ``body``, drawn in it) fills; None without text."""
    body = body if body is not None else shape.text
    if body is None or body.is_empty():
        return None
    if body.vert not in (None, "horz") or shape.rot:
        return shape_box(shape)  # turned text: take the whole shape
    kind = shape.placeholder.type if shape.placeholder is not None else ""
    default = _PLACEHOLDER_SIZES.get(kind, _DEFAULT_SIZE)
    left, top, right, bottom = body.insets
    avail_w = max(1.0, shape.w - left - right)
    scale = float(body.font_scale or 1.0)
    text_w = text_h = 0.0
    align = "l"
    for para in body.paragraphs:
        size = max((float(r.size or default) for r in para.runs), default=default)
        size *= scale
        width = sum(size * (1.0 if ord(ch) > 0x2E7F else 0.55) for ch in para.plain_text)
        indent = size * 1.5 * (para.level + 1) if width else 0.0
        lines = max(1, math.ceil((width + indent) / avail_w)) if body.wrap else 1
        text_w = max(text_w, min(avail_w, width + indent))
        text_h += lines * size * _LINE_HEIGHT
        align = str((para.props or {}).get("algn") or align)
    slack_w, slack_h = avail_w - text_w, max(0.0, shape.h - top - bottom - text_h)
    x = shape.x + left + {"ctr": slack_w / 2.0, "r": slack_w}.get(align, 0.0)
    y = shape.y + top + {"ctr": slack_h / 2.0, "b": slack_h}.get(body.anchor, 0.0)
    return x, y, text_w, text_h


def occupied_boxes(slide: Any, slide_w: float, slide_h: float) -> list[Box]:
    """Boxes of what the slide shows: text lines, and every object that is not a backdrop."""
    out: list[Box] = []
    for shape in getattr(slide, "shapes", None) or []:
        if shape.hidden or shape.is_connector:
            continue
        fill_type = getattr(shape.fill, "type", "none")
        line_type = getattr(shape.line, "type", "none")
        bare = fill_type == "none" and line_type == "none"
        is_text = shape.type in ("text", "shape") and not (
            shape.is_chart or shape.media or shape.media_item or shape.kids or shape.tbl
        )
        if is_text and (bare or shape.placeholder is not None):
            box = text_box(shape)
            if box is not None:
                out.append(box)
            continue
        box = shape_box(shape)
        if box[2] * box[3] < _BACKDROP_SHARE * slide_w * slide_h:
            out.append(box)
    return out


def _placeholders(presentation: Any, slide: Any) -> list[Shape]:
    own = [s for s in getattr(slide, "shapes", None) or [] if s.placeholder is not None]
    if not hasattr(presentation, "get_design_for_slide"):
        return own
    return own + resolve_unoverridden_placeholders(slide, presentation)


def content_zone(presentation: Any, slide: Any) -> Box | None:
    """The largest content placeholder's box; None on a slide without one."""
    boxes = [
        shape_box(s)
        for s in _placeholders(presentation, slide)
        if s.placeholder is not None and s.placeholder.type in BODY_TYPES
    ]
    return max(boxes, key=lambda b: b[2] * b[3], default=None)


def _open_area(presentation: Any, slide: Any, slide_w: float, slide_h: float) -> Box:
    """The slide inside its margins, below the title and above the footers."""
    margin_x, margin_y = slide_w * 0.05, slide_h * 0.05
    top, bottom = margin_y, slide_h - margin_y
    for shape in _placeholders(presentation, slide):
        kind = shape.placeholder.type if shape.placeholder else ""
        _x, y, _w, h = shape_box(shape)
        if kind in TITLE_TYPES and y + h < slide_h * 0.6:
            top = max(top, y + h)
        elif kind in FOOTER_TYPES and y > slide_h * 0.6:
            bottom = min(bottom, y)
    return margin_x, top, slide_w - 2 * margin_x, max(1.0, bottom - top)


def free_boxes(area: Box, taken: list[Box]) -> list[Box]:
    """The largest boxes inside ``area`` that keep clear of every box in ``taken``."""
    free = [area]
    for tx, ty, tw, th in taken:
        hit = (tx - GAP, ty - GAP, tw + 2 * GAP, th + 2 * GAP)
        parts: list[Box] = []
        for box in free:
            if not _overlap(box, hit):
                parts.append(box)
                continue
            x, y, w, h = box
            right, bottom = x + w, y + h
            parts += [
                (x, y, hit[0] - x, h),
                (hit[0] + hit[2], y, right - hit[0] - hit[2], h),
                (x, y, w, hit[1] - y),
                (x, hit[1] + hit[3], w, bottom - hit[1] - hit[3]),
            ]
        # Keep the maximal ones only, or their number grows with every object.
        parts = sorted(
            {p for p in parts if p[2] > 1.0 and p[3] > 1.0},
            key=lambda b: (-b[2] * b[3], b),
        )
        free = []
        for p in parts:
            if not any(_overlap(p, q) >= p[2] * p[3] - 0.01 for q in free):
                free.append(p)
    return free


def _slide_size(presentation: Any) -> tuple[float, float]:
    return (
        float(getattr(presentation, "w", 960.0) or 960.0),
        float(getattr(presentation, "h", 540.0) or 540.0),
    )


def picture_box(presentation: Any, slide: Any, w: float, h: float) -> Box:
    """Where a new ``w`` x ``h`` picture goes.

    The middle of the slide, as in PowerPoint, unless that covers something. Then the free
    area that keeps the picture largest, shrinking it if needed. A slide with no room left
    gets the picture in the middle, stepped down and right from one already there.
    """
    slide_w, slide_h = _slide_size(presentation)
    centred = ((slide_w - w) / 2.0, (slide_h - h) / 2.0, w, h)
    taken = occupied_boxes(slide, slide_w, slide_h)
    if not any(_overlap(centred, box) for box in taken):
        return centred

    def scale(box: Box) -> float:
        return min(1.0, box[2] / w, box[3] / h)

    free = free_boxes(_open_area(presentation, slide, slide_w, slide_h), taken)
    best = max(free, key=lambda b: (round(scale(b), 3), b[2] * b[3]), default=None)
    if best is not None and scale(best) >= MIN_SCALE:
        k = scale(best)
        nw, nh = w * k, h * k
        return best[0] + (best[2] - nw) / 2.0, best[1] + (best[3] - nh) / 2.0, nw, nh
    x, y = centred[0], centred[1]
    corners = {(round(s.x), round(s.y)) for s in getattr(slide, "shapes", None) or []}
    while (round(x), round(y)) in corners and x + w + GAP <= slide_w and y + h + GAP <= slide_h:
        x, y = x + GAP, y + GAP
    return x, y, w, h


def table_box(
    presentation: Any, slide: Any, rows: int, w: float | None = None, h: float | None = None
) -> Box:
    """Where a new table of ``rows`` rows goes: across the top of the content placeholder.

    Text already there moves the table to a free area that holds it at its full height;
    without one, or without a content placeholder, it goes to the middle of the slide.
    ``w`` and ``h`` fix its size.
    """
    slide_w, slide_h = _slide_size(presentation)
    zone = content_zone(presentation, slide)
    if zone is not None:
        tw = w if w is not None else zone[2]
        th = h if h is not None else min(zone[3], TABLE_ROW_H * rows)
        x = zone[0] + (zone[2] - tw) / 2.0
        if x >= 0 and x + tw <= slide_w and zone[1] + th <= slide_h:
            taken = occupied_boxes(slide, slide_w, slide_h)
            if not any(_overlap((x, zone[1], tw, th), box) for box in taken):
                return x, zone[1], tw, th
            need_w = w if w is not None else min(zone[2], slide_w * 0.3)
            fits = [
                b
                for b in free_boxes(_open_area(presentation, slide, slide_w, slide_h), taken)
                if b[2] >= need_w and b[3] >= th
            ]
            if fits:
                bx, by, bw, _bh = max(fits, key=lambda b: (b[2], b[3]))
                tw = w if w is not None else min(bw, zone[2])
                return bx + (bw - tw) / 2.0, by, tw, th
    tw = w if w is not None else slide_w * 0.8
    th = h if h is not None else min(slide_h * 0.7, TABLE_ROW_H * rows)
    return (slide_w - tw) / 2.0, (slide_h - th) / 2.0, tw, th
