# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text inside shapes and text boxes, laid out without painting (#704).

A text box is viewed as a rectangle ``ShapeItem`` sharing its story
(:func:`shape_view`), and the story is laid out inside the shape's insets
(:func:`layout_shape_text`). Painting, caret mapping, the DOCX reader (shapes
that fit their text) and the DOCX writer all share these; they moved here from
``views.shape_painter`` so the IO layer does not import the views.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Any

from atboffice.drawing.preset_geometries.text_rect import inscribed_text_rect
from atboffice.modules.writer.models.document import Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.properties import DocGridProperties, SectionProperties

logger = logging.getLogger(__name__)

# Shape text boxes never snap to the page's East Asian docGrid line pitch.
_TEXTBOX_SECTION = SectionProperties(doc_grid=DocGridProperties(type="default", line_pitch=0.0))


@dataclass
class TextBlock:
    """One laid-out text box block positioned in the shape's text area (points)."""

    kind: str  # "line" or "table"
    layout: Any
    x: float
    y: float
    para: Any = None  # the story paragraph a "line" block belongs to


_V_ANCHORS = {"top": "t", "center": "ctr", "middle": "ctr", "bottom": "b"}


def shape_view(item: Any) -> ShapeItem:
    """``item`` as a ``ShapeItem``: a ``TextBoxItem`` gets a rectangle sharing its story.

    The view is cached on the text box and rebuilt when its size, margins or story change,
    so text layout caching, painting, caret mapping and DOCX export share one shape model.
    """
    if isinstance(item, ShapeItem):
        return item
    from atboffice.drawing.dml import DmlFill
    from atboffice.drawing.shape_style import DmlLine

    key = (
        item.width,
        item.height,
        tuple(item.internal_margins),
        item.vertical_align,
        id(item.story),
        id(item.float_pr),
    )
    cached = getattr(item, "_shape_view", None)
    if cached is not None and cached[0] == key:
        cached[1].hidden = item.hidden
        return cached[1]
    view = ShapeItem(
        id=item.id,
        name=item.name or f"TextBox {item.id}",
        width=item.width,
        height=item.height,
        rotation=item.rotation,
        float_pr=item.float_pr,
        geometry="rect",
        fill=DmlFill(kind="solid", color="#FFFFFF"),
        line=DmlLine(visible=True, color="#000000", width=0.75),
        story=item.story,
        insets=tuple(item.internal_margins),
        v_anchor=_V_ANCHORS.get(item.vertical_align, "t"),
    )
    view.hidden = item.hidden
    item._shape_view = (key, view)
    return view


# How much of its last line may stick out before the text counts as too high for its box.
_FIT_TOLERANCE = 0.25

# Text directions whose lines run from top to bottom or back.
VERTICAL_DIRECTIONS = frozenset({"vert", "eaVert", "vert270", "mongolianVert"})

# ``raw_data`` mark of a shape whose insets already say where in it the text goes.
OWN_TEXT_FRAME_KEY = "own_text_frame"
#: ``ShapeItem.raw_data``: a DrawingML text box the file gives no text at all (#1322).
NO_TEXT_KEY = "no_text"

# Container width used to measure text that must not wrap (bodyPr wrap="none").
_NO_WRAP_WIDTH = 100000.0


def _left_aligned(p: Paragraph) -> Paragraph:
    """Copy of ``p`` forced left-aligned, so a justified line is measured unstretched."""
    p_pr = copy.copy(p.p_pr)
    p_pr.jc = "left"
    p_pr.jc_explicit = True
    probe = copy.copy(p)
    probe.p_pr = p_pr
    return probe


def invalidate_shape_text(item: Any) -> None:
    """Drop the cached text layout of a shape or text box after its story changed."""
    for obj in (item, (getattr(item, "_shape_view", None) or (None, None))[1]):
        if obj is not None and hasattr(obj, "_text_layout_cache"):
            delattr(obj, "_text_layout_cache")


_WHOLE_BOX = (0.0, 0.0, 1.0, 1.0)


def _text_frame(shape: ShapeItem) -> tuple[float, float, float, float]:
    """The :func:`_inscribed_frame` of the shape, or its whole box if its text needs that.

    :func:`layout_shape_text` finds out which: the number in a small circle has no room between
    the insets of the inscribed frame.
    """
    return _WHOLE_BOX if getattr(shape, "_text_needs_box", False) else _inscribed_frame(shape)


def _inscribed_frame(shape: ShapeItem) -> tuple[float, float, float, float]:
    """The part of the shape's box its text goes in: left, top, right and bottom, from 0 to 1.

    The shapes of a diagram have theirs in their insets, and linked text boxes share out their
    text by the whole box.
    """
    if shape.chain is not None or (shape.raw_data or {}).get(OWN_TEXT_FRAME_KEY):
        return _WHOLE_BOX
    return inscribed_text_rect(shape.geometry, shape.adjustments, shape.flip_v)


def _text_insets(shape: ShapeItem) -> tuple[float, float, float, float]:
    """The insets as the text sees them: before, above, after and below its lines.

    They hold what the outline of a triangle, an ellipse and the like leaves free too (#1267).

    Mongolian text (#1266) starts at the top of the shape and its lines follow each other from
    the left.
    """
    left, top, right, bottom = shape.insets
    x0, y0, x1, y1 = _text_frame(shape)
    more_l, more_r = x0 * shape.width, (1.0 - x1) * shape.width
    more_t, more_b = y0 * shape.height, (1.0 - y1) * shape.height
    text_dir = getattr(shape, "text_dir", "horz")
    if text_dir == "mongolianVert":
        return top + more_t, left + more_l, bottom + more_b, right + more_r
    if text_dir == "vert270":
        return left + more_b, top + more_l, right + more_t, bottom + more_r
    if text_dir in VERTICAL_DIRECTIONS:
        return left + more_t, top + more_r, right + more_b, bottom + more_l
    return left + more_l, top + more_t, right + more_r, bottom + more_b


def layout_shape_text(shape: ShapeItem, doc: Any = None) -> list[TextBlock]:
    """Lay out the text box story inside the shape insets, honoring the vertical anchor
    and vertical text direction (``vert`` / ``eaVert`` / ``vert270`` / ``mongolianVert``).

    The blocks of vertical text lie in a frame turned with the lines, whose ``y`` runs to the
    left. Mongolian lines follow each other to the right, so their ``y`` falls.

    The result is cached on the shape and recomputed when its size changes.
    """
    active_story = getattr(shape, "_linked_flow_story", None) or shape.story
    if active_story is None or not active_story.blocks:
        return []
    text_dir = getattr(shape, "text_dir", "horz") or "horz"
    key = (
        round(shape.width, 2),
        round(shape.height, 2),
        tuple(shape.insets),
        shape.v_anchor,
        shape.text_wrap,
        text_dir,
        _inscribed_frame(shape),
        id(active_story),
    )
    cached = getattr(shape, "_text_layout_cache", None)
    if cached is not None and cached[0] == key:
        return cached[1]

    shape._text_needs_box = False  # type: ignore[attr-defined]
    blocks = _lay_out_story(shape, active_story, doc)
    if _inscribed_frame(shape) != _WHOLE_BOX and not _fits_frame(shape, blocks):
        shape._text_needs_box = True  # type: ignore[attr-defined]
        blocks = _lay_out_story(shape, active_story, doc)
    shape._text_layout_cache = (key, blocks)  # type: ignore[attr-defined]
    return blocks


def _fits_frame(shape: ShapeItem, blocks: list[TextBlock]) -> bool:
    """True when the lines laid out in the frame of the shape's text stay inside it.

    A shape that grows with its text is only too narrow, never too low.
    """
    left, top, right, bottom = _text_insets(shape)
    box_w, box_h = shape.width, shape.height
    if is_vertical(shape):
        box_w, box_h = box_h, box_w
    lines = [tb.layout for tb in blocks if tb.kind == "line"]
    if max((line.width for line in lines), default=0.0) > max(0.0, box_w - left - right) + 0.5:
        return False
    if fits_text(shape) or not blocks:
        return True
    last = float(getattr(blocks[-1].layout, "height", 0.0)) if blocks[-1].kind == "line" else 0.0
    text = float(getattr(shape, "_text_content_height", 0.0))
    return text <= box_h - top - bottom + last * _FIT_TOLERANCE


def _lay_out_story(shape: ShapeItem, active_story: Any, doc: Any) -> list[TextBlock]:
    """Lay out ``active_story`` in the frame :func:`_text_frame` gives."""
    text_dir = getattr(shape, "text_dir", "horz") or "horz"
    is_vert = text_dir in VERTICAL_DIRECTIONS
    from atboffice.modules.writer.layout.portions import layout_paragraph
    from atboffice.modules.writer.layout.table_layout import layout_table

    left, top, right, bottom = _text_insets(shape)
    box_w = shape.height if is_vert else shape.width
    box_h = shape.width if is_vert else shape.height
    avail_w = max(1.0, box_w - left - right)
    blocks: list[TextBlock] = []
    y = 0.0
    pending_after = 0.0
    prev: Paragraph | None = None
    for i, block in enumerate(active_story.blocks):
        try:
            if isinstance(block, Paragraph):
                para_w = avail_w
                if shape.text_wrap == "none":
                    # bodyPr wrap="none": lines never break; measure their natural width first.
                    probe = layout_paragraph(
                        p=_left_aligned(block),
                        container_width=_NO_WRAP_WIDTH,
                        section_props=_TEXTBOX_SECTION,
                        doc=doc,
                    )
                    natural = max((ln.width for ln in probe.lines), default=0.0)
                    para_w = max(avail_w, natural + 0.01)
                pl = layout_paragraph(
                    p=block,
                    container_width=para_w,
                    section_props=_TEXTBOX_SECTION,
                    doc=doc,
                    prev_paragraph=prev,
                    is_page_top=i == 0,
                )
                if prev is not None:
                    # effective_space_before already collapses max(prev.space_after, space_before)
                    y += pl.effective_space_before
                elif i > 0:
                    y += pending_after + pl.space_before
                overflow = para_w - avail_w
                for line in pl.lines:
                    # Overflowing unwrapped text grows from the alignment point, as in Word.
                    shift = {"center": overflow / 2.0, "right": overflow}.get(line.jc, 0.0)
                    x = left + line.indent_left - shift
                    blocks.append(TextBlock("line", line, x, y + line.top, block))
                y += pl.height
                pending_after = pl.space_after
                prev = block
            elif getattr(block, "rows", None) is not None:
                y += pending_after
                pending_after = 0.0
                tl = layout_table(block, container_width=avail_w, doc=doc)
                blocks.append(TextBlock("table", tl, left + getattr(tl, "x", 0.0), y))
                y += getattr(tl, "height", 0.0)
                prev = None
        except Exception:
            logger.debug("Skipping unlayoutable block inside shape %s", shape.name, exc_info=True)
            continue

    avail_h = box_h - top - bottom
    if shape.v_anchor == "ctr":
        dy = top + max(0.0, (avail_h - y) / 2.0)
    elif shape.v_anchor == "b":
        dy = top + max(0.0, avail_h - y)
    else:
        dy = top
    for tb in blocks:
        tb.y += dy
        if text_dir == "mongolianVert":
            tb.y = box_h - tb.y - float(getattr(tb.layout, "height", 0.0))
        if tb.kind == "line" and shape.text_color:
            # automatic text color follows the shape style's fontRef (e.g. lt1 on accent fills)
            for po in tb.layout.portions:
                if getattr(po, "color", None) in (None, "", "auto"):
                    po.color = shape.text_color
    shape._text_content_height = y  # type: ignore[attr-defined]
    return blocks


def text_clip(shape: ShapeItem, blocks: list[TextBlock]) -> tuple[float, float, float, float]:
    """``(x, y, width, height)`` in points of the part of the text area that shows (#895).

    Word cuts text that does not fit at the insets, in the middle of a line if need be.
    Text that is too high by a sliver only because a stand-in font is taller is not cut
    there. Lines that never wrap and tables reach past the insets, up to the frame.
    """
    vertical = (getattr(shape, "text_dir", "horz") or "horz") != "horz"
    box_w, box_h = (shape.height, shape.width) if vertical else (shape.width, shape.height)
    left, top, right, bottom = _text_insets(shape)
    if shape.text_dir == "mongolianVert":
        top, bottom = bottom, top  # its first line lies at the far end of the turned frame
    height = float(getattr(shape, "_text_content_height", 0.0))
    last = blocks[-1].layout.height if blocks and blocks[-1].kind == "line" else 0.0
    room = box_h - top - bottom
    # Without room for half a line the insets would hide the text altogether.
    if height <= room + last * _FIT_TOLERANCE or room < last / 2:
        top = bottom = 0.0
    hanging = any(tb.kind == "table" or tb.x < left for tb in blocks)
    if hanging or shape.text_wrap == "none":
        left = right = 0.0
    return left, top, max(0.0, box_w - left - right), max(0.0, box_h - top - bottom)


def is_vertical(shape: ShapeItem) -> bool:
    """True when the lines of the shape's text run from top to bottom or back."""
    return getattr(shape, "text_dir", "horz") in VERTICAL_DIRECTIONS


def fits_text(shape: ShapeItem) -> bool:
    """True when the shape is resized to fit its text (``a:spAutoFit`` /
    ``mso-fit-shape-to-text``) and has text to measure."""
    return (
        getattr(shape, "autofit", "none") == "shape"
        and not shape.children
        and shape.story is not None
        and bool(shape.story.blocks)
    )


def is_collapsed(shape: ShapeItem) -> bool:
    """True for a text box that fits its text and has none, not even an empty paragraph.

    Word gives it no height, so it hides nothing that lies behind the size in the file (#1322).
    """
    return (
        getattr(shape, "autofit", "none") == "shape"
        and shape.story is None
        and bool((shape.raw_data or {}).get(NO_TEXT_KEY))
    )


def fitted_height(shape: ShapeItem, doc: Any = None) -> float:
    """Height in points of a shape that fits its text: the text plus the top and
    bottom insets. Shapes that do not fit their text keep their own height, and so do those
    with vertical text (see :func:`fitted_width`)."""
    if not fits_text(shape) or is_vertical(shape):
        return shape.height
    blocks = layout_shape_text(shape, doc)
    if not blocks:
        return shape.height
    _left, top, _right, bottom = shape.insets
    _x0, y0, _x1, y1 = _text_frame(shape)
    text = float(getattr(shape, "_text_content_height", 0.0))
    return max(1.0, (text + top + bottom) / (y1 - y0))


def fitted_width(shape: ShapeItem, doc: Any = None) -> float:
    """Width in points of a shape that fits its vertical text, whose lines stand side by side
    (#1244). Word grows such a box to the right of its place on the page, whichever way the
    lines follow each other.

    The stored width stays unless a line would be cut off, as a stand-in font may be a little
    wider or narrower than the one the file was fitted with.
    """
    if not fits_text(shape) or not is_vertical(shape) or shape.chain is not None:
        return shape.width
    blocks = layout_shape_text(shape, doc)
    if not blocks:
        return shape.width
    left, top, right, bottom = _text_insets(shape)
    text = float(getattr(shape, "_text_content_height", 0.0))
    if text <= shape.width - top - bottom + blocks[-1].layout.height * _FIT_TOLERANCE:
        return shape.width
    if shape.text_dir == "mongolianVert":
        return text + top + bottom
    return text + max(left + right, top + bottom)
