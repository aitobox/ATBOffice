# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text wrapping, floating positioning, and linked text box layout engine for Quire.

Implements Word 2003 wrapping modes (inline, square, tight, behind, inFront, topBottom),
line obstacle avoidance, and story chaining across linked text boxes.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.document import (
    Paragraph,
    Story,
)
from atboffice.modules.writer.models.drawing import (
    DrawingObject,
    FloatProperties,
    TextBoxItem,
    WrapDist,
    WrapMode,
    WrapSide,
)


@dataclass
class FloatBox:
    """Bounding box of an anchored floating drawing on the physical page."""

    x: float
    y: float
    w: float
    h: float
    wrap_mode: WrapMode
    side: WrapSide
    dist: WrapDist
    z_index: int = 0
    behind: bool = False
    item: Any = None
    lines: list[Any] = field(default_factory=list)
    # The box cuts off what of ``lines`` reaches out above and below it (#1048).
    clip_lines: bool = False
    # Tight / through wrap outline in page points (None: the bounding rectangle).
    polygon: list[tuple[float, float]] | None = None
    # How far the wrap area reaches beyond the box (left, top, right, bottom): the
    # effect extent and the bounds of a rotated object (#567).
    pad: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    # The floating table (w:tblpPr) the box is for; such a box has no item.
    table: Any = None

    @property
    def owner(self) -> Any:
        """What the box is for: its drawing object or its floating table."""
        return self.item if self.item is not None else self.table

    def wrap_rect(self) -> tuple[float, float, float, float]:
        """(left, top, right, bottom) of the area text keeps clear of, before distances."""
        pl, pt, pr, pb = self.pad
        return self.x - pl, self.y - pt, self.x + self.w + pr, self.y + self.h + pb


def rotation_pad(width: float, height: float, rotation: float) -> tuple[float, float]:
    """Half the change (horizontal, vertical) of a box's bounds when rotated.

    Negative where the rotated bounds are narrower or shorter than the box, as for
    a wide picture turned upright.
    """
    rot = float(rotation or 0.0) % 360.0
    if rot == 0.0 or width <= 0 or height <= 0:
        return 0.0, 0.0
    rad = math.radians(rot)
    c, s = abs(math.cos(rad)), abs(math.sin(rad))
    bw = width * c + height * s
    bh = width * s + height * c
    return (bw - width) / 2.0, (bh - height) / 2.0


def rotated_size(width: float, height: float, rotation: float) -> tuple[float, float]:
    """Width and height of the bounds of a ``width`` x ``height`` box rotated by ``rotation``."""
    px, py = rotation_pad(width, height, rotation)
    return width + 2 * px, height + 2 * py


def wrap_pad(item: Any) -> tuple[float, float, float, float]:
    """(left, top, right, bottom) reach of the wrap area beyond the object's extent.

    A document from Word carries it as ``wp:effectExtent``, which already covers the
    rotation, shadows and glow; otherwise it is the change of a rotated object's
    bounds (negative on the sides where the bounds get narrower).
    """
    fp = getattr(item, "float_pr", None)
    eff = getattr(fp, "effect_extent", None)
    if eff is not None and any((eff.left, eff.top, eff.right, eff.bottom)):
        return float(eff.left), float(eff.top), float(eff.right), float(eff.bottom)
    rx, ry = rotation_pad(
        float(getattr(item, "width", 0.0) or 0.0),
        float(getattr(item, "height", 0.0) or 0.0),
        float(getattr(item, "rotation", 0.0) or 0.0),
    )
    return rx, ry, rx, ry


def is_drop_cap(fp: dict[str, str]) -> bool:
    """Whether a paragraph frame (framePr) is a drop cap, in the text or in the margin."""
    return fp.get("dropCap") in ("drop", "margin")


def resolve_frame_box(
    p: Any,
    fp: dict[str, str],
    page_dims: tuple[float, float],
    margin_dims: tuple[float, float, float, float],
    col_dims: tuple[float, float],
    para_top: float,
    *,
    content_w: float | None = None,
    rtl: bool = False,
) -> FloatBox:
    """Calculate absolute page coordinates for a paragraph frame (framePr).

    ``content_w`` is the width of the text of a drop cap. Word gives a drop cap no width of
    its own: the frame is as wide as its letters (#1048).
    """
    pw, ph = page_dims
    ml, mr, mt, mb = margin_dims
    cl, cw = col_dims

    # Width: twips to pt
    w_val = fp.get("w") or fp.get("w:w")
    if w_val:
        w = float(w_val) / 20.0
    elif content_w is not None:
        w = content_w
    else:
        w = cw if cw > 0 else pw - ml - mr

    # Height: twips to pt
    h_val = fp.get("h") or fp.get("w:h")
    h = float(h_val) / 20.0 if h_val else 0.0

    # Padding / distance
    h_sp = float(fp.get("hSpace", "0") or "0") / 20.0
    v_sp = float(fp.get("vSpace", "0") or "0") / 20.0
    dist = WrapDist(top=v_sp, bottom=v_sp, left=h_sp, right=h_sp)

    # Horizontal anchor: page, margin, column, text
    h_anchor = fp.get("hAnchor") or "column"
    if h_anchor == "page":
        ref_x = 0.0
        ref_w = pw
    elif h_anchor == "margin":
        ref_x = ml
        ref_w = pw - ml - mr
    else:  # "column", "text"
        ref_x = cl + ml
        ref_w = cw

    # Horizontal position
    x_val = fp.get("x") or fp.get("w:x")
    x_align = fp.get("xAlign") or fp.get("w:xAlign")
    if x_val is not None:
        x = ref_x + float(x_val) / 20.0
    elif x_align == "center":
        x = ref_x + max(0.0, (ref_w - w) / 2.0)
    elif x_align == "right":
        x = ref_x + max(0.0, ref_w - w)
    elif is_drop_cap(fp) and (w_val or content_w is not None):
        # At the start of the column's lines, or beside them in the margin. The file names
        # the page as the anchor of a letter in the margin, but gives it no position there.
        start, end = cl + ml, cl + ml + cw
        if fp.get("dropCap") == "margin":
            x = end + h_sp if rtl else start - h_sp - w
        else:
            x = end - w if rtl else start
    else:
        x = ref_x

    # Vertical anchor: page, margin, text
    v_anchor = fp.get("vAnchor") or "text"
    if v_anchor == "page":
        ref_y = 0.0
        ref_h = ph
    elif v_anchor == "margin":
        ref_y = mt
        ref_h = ph - mt - mb
    else:  # "text"
        ref_y = para_top
        ref_h = ph - para_top - mb

    # Vertical position
    y_val = fp.get("y") or fp.get("w:y")
    y_align = fp.get("yAlign") or fp.get("w:yAlign")
    if y_val is not None:
        y = ref_y + float(y_val) / 20.0
    elif y_align == "center":
        y = ref_y + max(0.0, (ref_h - h) / 2.0)
    elif y_align == "bottom":
        y = ref_y + max(0.0, ref_h - h)
    else:
        y = ref_y

    wrap_str = fp.get("wrap", "around")
    if wrap_str == "none":
        wrap_mode = WrapMode.IN_FRONT
    elif wrap_str == "notBeside":
        wrap_mode = WrapMode.TOP_BOTTOM
    else:
        wrap_mode = WrapMode.SQUARE

    return FloatBox(
        x=x,
        y=y,
        w=w,
        h=h,
        wrap_mode=wrap_mode,
        side=WrapSide.BOTH,
        dist=dist,
        item=p,
        lines=[],
    )


def _twips(attrs: dict[str, str], key: str) -> float:
    """A ``w:tblpPr`` twips attribute in points (0 when absent or malformed)."""
    try:
        return float(attrs.get(key) or 0) / 20.0
    except ValueError:
        return 0.0


def resolve_table_float_box(
    tblp: dict[str, str],
    size: tuple[float, float],
    page_dims: tuple[float, float],
    body_rect: tuple[float, float, float, float],
    col_dims: tuple[float, float],
    para_top: float,
) -> FloatBox:
    """Page position of a floating table (``w:tblpPr``) and the area text wraps around.

    ``body_rect`` is the page's text area (left, top, width, height) and ``col_dims`` the
    column's page left and width. A table anchored to text sits relative to the column
    and to the top of the paragraph that follows it, as in Word.
    """
    w, h = size
    pw, ph = page_dims
    bl, bt, bw, bh = body_rect
    cl, cw = col_dims

    h_anchor = tblp.get("horzAnchor") or "text"
    if h_anchor == "page":
        ref_x, ref_w = 0.0, pw
    elif h_anchor == "margin":
        ref_x, ref_w = bl, bw
    else:
        ref_x, ref_w = cl, cw
    x_spec = tblp.get("tblpXSpec") or ""
    if x_spec == "center":
        x = ref_x + (ref_w - w) / 2.0
    elif x_spec in ("right", "outside"):
        x = ref_x + ref_w - w
    elif x_spec in ("left", "inside"):
        x = ref_x
    else:
        x = ref_x + _twips(tblp, "tblpX")

    v_anchor = tblp.get("vertAnchor") or "margin"
    if v_anchor == "page":
        ref_y, ref_h = 0.0, ph
    elif v_anchor == "text":
        ref_y, ref_h = para_top, bt + bh - para_top
    else:
        ref_y, ref_h = bt, bh
    y_spec = tblp.get("tblpYSpec") or ""
    if y_spec == "center":
        y = ref_y + (ref_h - h) / 2.0
    elif y_spec in ("bottom", "outside"):
        y = ref_y + ref_h - h
    elif y_spec in ("top", "inside", "inline"):
        y = ref_y
    else:
        y = ref_y + _twips(tblp, "tblpY")

    dist = WrapDist(
        top=_twips(tblp, "topFromText"),
        bottom=_twips(tblp, "bottomFromText"),
        left=_twips(tblp, "leftFromText"),
        right=_twips(tblp, "rightFromText"),
    )
    return FloatBox(x=x, y=y, w=w, h=h, wrap_mode=WrapMode.SQUARE, side=WrapSide.BOTH, dist=dist)


def resolve_float_box(
    item: DrawingObject,
    page_dims: tuple[float, float],
    margin_dims: tuple[float, float, float, float],
    col_dims: tuple[float, float],
    para_top: float,
    anchor_x: float = 0.0,
    anchor_y: float = 0.0,
    odd_page: bool = True,
    in_cell: bool = False,
) -> FloatBox:
    """Calculate absolute page coordinates for a floating drawing object.

    Args:
        item: The floating DrawingObject.
        page_dims: (page_width, page_height)
        margin_dims: (margin_left, margin_right, margin_top, margin_bottom)
        col_dims: (col_left, col_width)
        para_top: Top y-coordinate of anchor paragraph.
        anchor_x: X-coordinate of inline anchor.
        anchor_y: Y-coordinate of inline anchor.
        odd_page: The page is odd-numbered, so "inside" is its left side (#567).
        in_cell: The anchor is in a table cell, whose text area ``col_dims`` is. For an
            object laid out in the cell that is also its horizontal margin (#946).

    Returns:
        FloatBox with resolved x, y, width, height.
    """
    pw, ph = page_dims
    ml, mr, mt, mb = margin_dims
    cl, cw = col_dims

    f_pr = item.float_pr or FloatProperties()
    ow, oh = item.width, item.height
    areas = {
        "page": (pw, ph),
        "margin": (pw - ml - mr, ph - mt - mb),
        "leftMargin": (ml, mt),
        "rightMargin": (mr, mb),
        "insideMargin": (ml, mt) if odd_page else (mr, mb),
        "outsideMargin": (mr, mb) if odd_page else (ml, mt),
        "topMargin": (pw, mt),
        "bottomMargin": (pw, mb),
    }
    # wp14:sizeRelH / sizeRelV: a size given as a share of a page area wins over the
    # extent, as for a divider line set to 105% of the margin height (#762).
    if f_pr.size_rel_h is not None and f_pr.size_rel_h[1] > 0:
        rel, frac = f_pr.size_rel_h
        ow = areas.get(rel, areas["margin"])[0] * frac
    if f_pr.size_rel_v is not None and f_pr.size_rel_v[1] > 0:
        rel, frac = f_pr.size_rel_v
        oh = areas.get(rel, areas["margin"])[1] * frac

    # Horizontal placement
    pos_h = f_pr.pos_h
    if pos_h.rel == "page":
        x0 = 0.0
        aw = pw
    elif pos_h.rel == "margin" and not (in_cell and f_pr.layout_in_cell):
        x0 = ml
        aw = pw - ml - mr
    elif pos_h.rel == "leftMargin":
        x0 = 0.0
        aw = ml
    elif pos_h.rel == "rightMargin":
        x0 = pw - mr
        aw = mr
    elif pos_h.rel in ("insideMargin", "outsideMargin"):
        left_side = (pos_h.rel == "insideMargin") == odd_page
        x0, aw = (0.0, ml) if left_side else (pw - mr, mr)
    elif pos_h.rel == "character":
        x0 = anchor_x
        aw = 0.0
    else:  # "column", or the margin of a cell
        x0 = cl
        aw = cw

    h_align = pos_h.align
    if h_align in ("inside", "outside"):
        # Inside is the binding side: left on odd pages, right on even pages.
        h_align = "left" if (h_align == "inside") == odd_page else "right"
    if h_align == "center":
        x = x0 + (aw - ow) / 2.0
    elif h_align == "right":
        x = x0 + aw - ow
    elif h_align == "left":
        x = x0
    elif pos_h.percent is not None:
        x = x0 + aw * (pos_h.percent / 100.0)
    else:
        x = x0 + pos_h.offset

    # Vertical placement
    pos_v = f_pr.pos_v
    if pos_v.rel == "page":
        y0 = 0.0
        ah = ph
    elif pos_v.rel == "margin":
        y0 = mt
        ah = ph - mt - mb
    elif pos_v.rel == "topMargin":
        y0 = 0.0
        ah = mt
    elif pos_v.rel == "bottomMargin":
        y0 = ph - mb
        ah = mb
    elif pos_v.rel in ("insideMargin", "outsideMargin"):
        # Like the binding side of a page: inside is the top of an odd page.
        at_top = (pos_v.rel == "insideMargin") == odd_page
        y0, ah = (0.0, mt) if at_top else (ph - mb, mb)
    elif pos_v.rel == "line":
        y0 = anchor_y
        ah = 0.0
    else:  # "paragraph"
        y0 = para_top
        ah = 0.0

    if pos_v.align == "center":
        y = y0 + (ah - oh) / 2.0
    elif pos_v.align in ("bottom", "outside"):
        y = y0 + ah - oh
    elif pos_v.align in ("top", "inside"):
        y = y0
    elif pos_v.percent is not None:
        y = y0 + ah * (pos_v.percent / 100.0)
    else:
        y = y0 + pos_v.offset

    if f_pr.use_simple_pos:  # wp:simplePos counts from the page's corner
        x, y = f_pr.simple_pos

    polygon = None
    if f_pr.wrap in (WrapMode.TIGHT, WrapMode.THROUGH) and f_pr.wrap_polygon:
        polygon = [(x + px * ow, y + py * oh) for px, py in f_pr.wrap_polygon]
        rot = float(getattr(item, "rotation", 0.0) or 0.0) % 360.0
        if rot:
            polygon = _rotate_points(polygon, x + ow / 2.0, y + oh / 2.0, rot)
    return FloatBox(
        x=round(x, 2),
        y=round(y, 2),
        w=round(ow, 2),
        h=round(oh, 2),
        wrap_mode=f_pr.wrap,
        side=f_pr.side,
        dist=f_pr.dist,
        z_index=f_pr.z_index,
        behind=f_pr.behind or (f_pr.wrap == WrapMode.BEHIND),
        item=item,
        polygon=polygon,
        pad=wrap_pad(item),
    )


def _rotate_points(
    points: list[tuple[float, float]], cx: float, cy: float, degrees: float
) -> list[tuple[float, float]]:
    """Rotate ``points`` clockwise (y grows down) about ``(cx, cy)``, as QPainter.rotate."""
    rad = math.radians(degrees)
    c, s = math.cos(rad), math.sin(rad)
    return [
        (cx + (px - cx) * c - (py - cy) * s, cy + (px - cx) * s + (py - cy) * c)
        for px, py in points
    ]


def _scanline_intervals(pts: list[tuple[float, float]], y: float) -> list[tuple[float, float]]:
    xs: list[float] = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:], strict=False):
        if (y1 <= y < y2) or (y2 <= y < y1):
            xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
    xs.sort()
    return [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]


def polygon_intervals(
    polygon: list[tuple[float, float]], top: float, bottom: float
) -> list[tuple[float, float]]:
    """Horizontal runs covered by ``polygon`` within ``top..bottom``, merged and sorted.

    Unlike :func:`polygon_span` this keeps gaps, so text wrapped *through* an object
    can enter its open, concave areas.
    """
    pts = list(polygon)
    if len(pts) < 3:
        return []
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    eps = 1e-6
    ys = {top + eps, bottom - eps, (top + bottom) / 2.0}
    for _x, py in pts:
        if top < py < bottom:
            ys.update((py - eps, py + eps))
    runs: list[tuple[float, float]] = []
    for y in ys:
        # Sampling just inside the band leaves sub-micro-point noise; round it away.
        runs.extend((round(a, 4), round(b, 4)) for a, b in _scanline_intervals(pts, y))
    runs.sort()
    merged: list[tuple[float, float]] = []
    for a, b in runs:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    # A line drawn there and back, as to a hole, has no width and stops no text (#937).
    return [(a, b) for a, b in merged if b - a > 1e-3]


def polygon_span(
    polygon: list[tuple[float, float]], top: float, bottom: float
) -> tuple[float, float] | None:
    """Horizontal extent of ``polygon`` within the band ``top..bottom`` (None if outside)."""
    xs: list[float] = []
    pts = list(polygon)
    if pts and pts[0] != pts[-1]:
        pts.append(pts[0])
    for (x1, y1), (x2, y2) in zip(pts, pts[1:], strict=False):
        for px, py in ((x1, y1), (x2, y2)):
            if top <= py <= bottom:
                xs.append(px)
        if y1 == y2:
            continue
        for edge_y in (top, bottom):
            t = (edge_y - y1) / (y2 - y1)
            if 0.0 <= t <= 1.0:
                xs.append(x1 + t * (x2 - x1))
    if not xs:
        return None
    return min(xs), max(xs)


def _cut_segments(
    segments: list[tuple[float, float]], obs_l: float, obs_r: float, min_width: float
) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for s_start, s_end in segments:
        if obs_r <= s_start or obs_l >= s_end:
            out.append((s_start, s_end))
            continue
        if s_start < obs_l and obs_l - s_start >= min_width:
            out.append((s_start, obs_l))
        if obs_r < s_end and s_end - obs_r >= min_width:
            out.append((obs_r, s_end))
    return out


def calculate_line_segments(
    col_left: float,
    col_right: float,
    y: float,
    line_height: float,
    float_boxes: list[FloatBox],
    min_segment_width: float = 18.0,
    text_inset: float = 0.0,
) -> list[tuple[float, float]]:
    """Calculate available horizontal text spans on a line given floating obstacles.

    Args:
        col_left: Left boundary of the column/margin.
        col_right: Right boundary of the column/margin.
        y: Baseline/top y-coordinate of the candidate text line.
        line_height: Height of the line.
        float_boxes: List of active FloatBoxes on the page.
        min_segment_width: Minimum width to consider a span valid for text.
        text_inset: Leading above and below the text within ``line_height``. A tight or
            through outline is tested against the text itself, so a corner that only
            reaches into the leading does not split the line (#835).

    Returns:
        List of (start_x, end_x) tuples where text can be placed.
        Empty list indicates line cannot be placed at this vertical position (e.g. topBottom wrap).
    """
    segments: list[tuple[float, float]] = [(col_left, col_right)]
    ink_top, ink_bottom = y + text_inset, y + line_height - text_inset

    # Filter obstacles that overlap line vertically
    for fb in float_boxes:
        if fb.wrap_mode in (WrapMode.BEHIND, WrapMode.IN_FRONT, WrapMode.INLINE):
            continue

        box_l, box_t, box_r, box_b = fb.wrap_rect()
        obs_t = box_t - fb.dist.top
        obs_b = box_b + fb.dist.bottom
        if fb.polygon and fb.wrap_mode in (WrapMode.TIGHT, WrapMode.THROUGH):
            # Its points may have been moved outside the object (#937).
            obs_t = min(obs_t, min(p[1] for p in fb.polygon) - fb.dist.top)
            obs_b = max(obs_b, max(p[1] for p in fb.polygon) + fb.dist.bottom)

        # Check vertical overlap with line interval [y, y + line_height]
        if not (y + line_height > obs_t and y < obs_b):
            continue

        # TopBottom wrap rejects any text on the obstacle's vertical range
        if fb.wrap_mode == WrapMode.TOP_BOTTOM:
            return []

        # Square wrap excludes the box; tight follows the wrap polygon's outer edges and
        # through also lets text into the polygon's open (concave) areas.
        obstacles = [(box_l - fb.dist.left, box_r + fb.dist.right)]
        if fb.polygon and fb.wrap_mode == WrapMode.THROUGH:
            runs = polygon_intervals(fb.polygon, ink_top - fb.dist.bottom, ink_bottom + fb.dist.top)
            if not runs:
                continue  # the outline does not reach this line
            obstacles = [(a - fb.dist.left, b + fb.dist.right) for a, b in runs]
        elif fb.polygon and fb.wrap_mode == WrapMode.TIGHT:
            span = polygon_span(fb.polygon, ink_top - fb.dist.bottom, ink_bottom + fb.dist.top)
            if span is None:
                continue  # the outline does not reach this line
            obstacles = [(span[0] - fb.dist.left, span[1] + fb.dist.right)]

        # Apply side constraint
        if fb.side == WrapSide.LEFT:
            obstacles = [(obstacles[0][0], max(obstacles[-1][1], col_right))]
        elif fb.side == WrapSide.RIGHT:
            obstacles = [(min(obstacles[0][0], col_left), obstacles[-1][1])]

        new_segs = segments
        for obs_l, obs_r in obstacles:
            new_segs = _cut_segments(new_segs, obs_l, obs_r, min_segment_width)

        if fb.side == WrapSide.LARGEST and len(new_segs) > 1:
            widest = max(new_segs, key=lambda s: s[1] - s[0])
            new_segs = [widest]

        segments = new_segs
        if not segments:
            break

    return segments


@dataclass
class TextBoxFlowResult:
    """Result of flowing a story across linked text boxes."""

    placed_blocks: dict[int, list[Paragraph]] = field(default_factory=dict)
    overflow_story: Story | None = None
    is_complete: bool = True
    placed: list[list[Paragraph]] = field(default_factory=list)  # one entry per box, in order


def flow_linked_text_boxes(
    boxes: list[TextBoxItem],
    story: Story,
    line_layout_fn: Callable[[Paragraph, float], Any] | None = None,
) -> TextBoxFlowResult:
    """Flow a story through a sequence of linked text boxes.

    The boxes and the story are left as they are: the first box still holds the whole
    text, and the others may hold no story at all, as when read from a file (#897).

    Args:
        boxes: List of TextBoxItem instances belonging to the chain.
        story: The source Story containing paragraphs to place.
        line_layout_fn: Optional layout function (default: layout_paragraph).

    Returns:
        TextBoxFlowResult with placed paragraphs per box ID and any overflow story.
    """
    if line_layout_fn is None:
        from atboffice.modules.writer.layout.portions import layout_paragraph

        line_layout_fn = layout_paragraph

    # Sort boxes by chain sequence: seq 0, 1, 2, ...
    sorted_boxes = sorted(boxes, key=lambda b: b.chain.seq if b.chain else 0)

    placed_blocks: dict[int, list[Paragraph]] = {b.id: [] for b in sorted_boxes}
    src_paras = (
        story.paras
        if story.paras
        else [blk for blk in getattr(story, "blocks", ()) if isinstance(blk, Paragraph)]
    )
    remaining_paras: list[Paragraph] = [copy.deepcopy(p) for p in src_paras]

    placed: list[list[Paragraph]] = []
    for box in sorted_boxes:
        if not remaining_paras:
            break

        ins_l, ins_t, ins_r, ins_b = getattr(
            box, "internal_margins", getattr(box, "insets", (7.2, 3.6, 7.2, 3.6))
        )
        usable_w = max(10.0, box.width - ins_l - ins_r)
        usable_h = max(0.0, box.height - ins_t - ins_b)
        used_h = 0.0

        box_paras: list[Paragraph] = []

        while remaining_paras:
            cur_p = remaining_paras[0]
            layout = line_layout_fn(cur_p, usable_w)
            lines = layout.lines

            if not lines:
                # Empty paragraph, minimal height
                p_h = 14.0
                if used_h + p_h <= usable_h or not box_paras:
                    box_paras.append(remaining_paras.pop(0))
                    used_h += p_h
                else:
                    break
                continue

            # Check how many lines fit in remaining height
            accum_h = 0.0
            fitted_line_count = 0
            for line in lines:
                l_h = max(10.0, line.height)
                if used_h + accum_h + l_h <= usable_h:
                    accum_h += l_h
                    fitted_line_count += 1
                else:
                    break

            if fitted_line_count == len(lines):
                # Entire paragraph fits
                box_paras.append(remaining_paras.pop(0))
                used_h += accum_h
            elif fitted_line_count > 0:
                # Partial paragraph fits: split at the end of fitted lines
                last_line = lines[fitted_line_count - 1]
                split_char_offset = 0
                for portion in last_line.portions:
                    split_char_offset = max(split_char_offset, portion.char_offset + portion.length)

                from atboffice.modules.writer.models.document import _next_nid, split_at

                cur_p = remaining_paras.pop(0)
                split_idx = split_at(cur_p, split_char_offset)

                p1_runs = cur_p.runs[:split_idx]
                p2_runs = cur_p.runs[split_idx:]

                p1 = Paragraph(id=cur_p.id, p_pr=copy.deepcopy(cur_p.p_pr), runs=p1_runs)
                p2 = Paragraph(id=_next_nid(), p_pr=copy.deepcopy(cur_p.p_pr), runs=p2_runs)

                box_paras.append(p1)
                used_h += accum_h
                if p2.runs:
                    remaining_paras.insert(0, p2)
                break  # Current box is full
            else:
                # 0 lines fit in this box
                if not box_paras:
                    # If box was completely empty, at least place 1 line to avoid infinite loop
                    last_line = lines[0]
                    split_char_offset = 0
                    for portion in last_line.portions:
                        split_char_offset = max(
                            split_char_offset, portion.char_offset + portion.length
                        )

                    from atboffice.modules.writer.models.document import _next_nid, split_at

                    cur_p = remaining_paras.pop(0)
                    split_idx = split_at(cur_p, split_char_offset)
                    p1 = Paragraph(
                        id=cur_p.id,
                        p_pr=copy.deepcopy(cur_p.p_pr),
                        runs=cur_p.runs[:split_idx],
                    )
                    p2 = Paragraph(
                        id=_next_nid(),
                        p_pr=copy.deepcopy(cur_p.p_pr),
                        runs=cur_p.runs[split_idx:],
                    )
                    box_paras.append(p1)
                    if p2.runs:
                        remaining_paras.insert(0, p2)
                break

        placed_blocks[box.id] = box_paras
        placed.append(box_paras)

    is_complete = len(remaining_paras) == 0
    overflow_story = Story(paras=remaining_paras) if remaining_paras else None

    return TextBoxFlowResult(
        placed_blocks=placed_blocks,
        overflow_story=overflow_story,
        is_complete=is_complete,
        placed=placed + [[] for _ in sorted_boxes[len(placed) :]],
    )
