# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""On-canvas selection, moving and resizing of floating pictures and shapes (Quire).

Page float boxes are in page points; the canvas maps a viewport point to
``(page_index, point_on_page)`` with ``viewport_to_doc_coords``. A drag edits the
object's ``float_pr`` offsets (move) or ``width``/``height`` (resize) and relays out.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen

from atboffice.modules.writer.layout.horizontal_rule import rule_of
from atboffice.modules.writer.models.drawing import AnchorHandle, WrapDist, drag_handle_resize
from atboffice.modules.writer.models.groups import leave_simple_pos
from atboffice.modules.writer.models.groups import move_object as apply_move
from atboffice.platform.cursors import get_safe_cursor

HANDLE_PT = 3.5  # half size of a sizing handle, in points
ROTATE_HANDLE_PT = 16.0  # distance of the green rotate handle above the top edge
OBJECT_MIME = "application/x-atboffice-quire-objects"  # copied floating objects (#568)
_HANDLES = (
    AnchorHandle.NW,
    AnchorHandle.N,
    AnchorHandle.NE,
    AnchorHandle.E,
    AnchorHandle.SE,
    AnchorHandle.S,
    AnchorHandle.SW,
    AnchorHandle.W,
)
_CURSORS = {
    "nw": Qt.CursorShape.SizeFDiagCursor,
    "se": Qt.CursorShape.SizeFDiagCursor,
    "ne": Qt.CursorShape.SizeBDiagCursor,
    "sw": Qt.CursorShape.SizeBDiagCursor,
    "n": Qt.CursorShape.SizeVerCursor,
    "s": Qt.CursorShape.SizeVerCursor,
    "e": Qt.CursorShape.SizeHorCursor,
    "w": Qt.CursorShape.SizeHorCursor,
    "rot": Qt.CursorShape.CrossCursor,
}


@dataclass
class FloatDrag:
    page_index: int
    item: Any
    handle: str | None  # None = move
    start: QPointF  # page points
    box: tuple[float, float, float, float]  # x, y, w, h at press
    current: QPointF | None = None
    crop: bool = False  # crop mode: side/corner handles crop the picture
    lock_aspect: bool = False  # Shift held: corner handles keep the aspect ratio (#568)


def handle_points(x: float, y: float, w: float, h: float) -> dict[str, QPointF]:
    return {
        "nw": QPointF(x, y),
        "n": QPointF(x + w / 2, y),
        "ne": QPointF(x + w, y),
        "e": QPointF(x + w, y + h / 2),
        "se": QPointF(x + w, y + h),
        "s": QPointF(x + w / 2, y + h),
        "sw": QPointF(x, y + h),
        "w": QPointF(x, y + h / 2),
    }


def _story_area(page: Any, hf_kind: str | None) -> Any | None:
    """The header or footer being edited (``"hdr"`` / ``"ftr"``), else None."""
    if hf_kind == "hdr":
        return getattr(page, "header", None)
    if hf_kind == "ftr":
        return getattr(page, "footer", None)
    return None


def floating_boxes(page: Any, hf_kind: str | None = None) -> list[Any]:
    """Floating object boxes of the body, or of the header/footer being edited (#564)."""
    if hf_kind is not None:
        hf = _story_area(page, hf_kind)
        return [fb for fb in getattr(hf, "float_boxes", ()) if fb.item is not None]
    return [fb for fb in getattr(page, "float_boxes", []) if fb.item is not None]


def _inline_line_boxes(lines: Any, left: float, top: float, geom: Any, out: list[Any]) -> None:
    from atboffice.modules.writer.layout.portions import PortionType
    from atboffice.modules.writer.layout.wrap import FloatBox
    from atboffice.modules.writer.models.drawing import PictureItem, WrapDist, WrapMode, WrapSide

    for line in lines:
        for po in line.portions:
            item = po.data
            if (
                po.type is not PortionType.GRAPHIC
                or po.width <= 0
                or not isinstance(item, PictureItem)
                or getattr(item, "float_pr", None) is not None
            ):
                continue
            x = left + line.indent_left + geom(line).offset_to_pt(po.char_offset)
            y = top + line.baseline - po.ascent
            out.append(
                FloatBox(
                    x,
                    y,
                    po.width,
                    po.ascent,
                    WrapMode.INLINE,
                    WrapSide.BOTH,
                    WrapDist(),
                    item=item,
                )
            )


def _fragment_inline_boxes(
    fragments: Any, left: float, top: float, geom: Any, out: list[Any]
) -> None:
    from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs, turned_frames

    for frag in fragments:
        if frag.table_layout is not None:
            tl = frag.table_layout
            # Inline pictures in table cells are objects too (#564).
            turned = turned_frames(tl, left + tl.x, top + frag.top)
            for para, playout, p_top, inner_x in iter_table_paragraphs(
                tl, left + tl.x, top + frag.top
            ):
                n = len(out)
                _inline_line_boxes(playout.lines, inner_x, p_top, geom, out)
                frame = turned.get(para.id)
                for box in out[n:] if frame is not None else ():
                    # The picture is drawn turned with its line (#1108).
                    x1, y1 = frame.to_page(box.x, box.y)
                    x2, y2 = frame.to_page(box.x + box.w, box.y + box.h)
                    box.x, box.y = min(x1, x2), min(y1, y2)
                    box.w, box.h = abs(x2 - x1), abs(y2 - y1)
            continue
        if frag.paragraph is None:
            continue
        _inline_line_boxes(frag.lines, left, top + frag.top, geom, out)


def inline_boxes(page: Any, geometry: Any = None, hf_kind: str | None = None) -> list[Any]:
    """Page boxes of inline pictures, WordArt and shapes laid out in body text lines.

    They are ``FloatBox`` objects with ``WrapMode.INLINE`` so selection, sizing handles
    and object commands treat inline and floating objects alike (#514). Pictures in
    table cells count, and with ``hf_kind`` those of the header or footer being
    edited instead of the body (#564).
    """
    from atboffice.modules.writer.views.line_geometry import layout_metrics_geometry

    geom = geometry or layout_metrics_geometry
    out: list[Any] = []
    if hf_kind is not None:
        hf = _story_area(page, hf_kind)
        if hf is not None:
            _fragment_inline_boxes(hf.fragments, page.body_left, hf.y, geom, out)
        return out
    for reg in getattr(page, "regions", ()):
        for col in reg.columns:
            _fragment_inline_boxes(
                col.fragments,
                page.body_left + col.left,
                page.body_top + col.top,
                geom,
                out,
            )
    return out


def _lines_contain(lines: Any, left: float, top: float, pt: QPointF) -> bool:
    for line in lines:
        width = float(getattr(line, "width", 0.0) or 0.0)
        if width <= 0.0:
            continue
        x0 = left + line.indent_left
        y0 = top + line.top
        if x0 <= pt.x() <= x0 + width and y0 <= pt.y() <= y0 + max(1.0, line.height):
            return True
    return False


def text_at(page: Any, pt: QPointF, hf_kind: str | None = None) -> bool:
    """True when ``pt`` lies on a laid-out line of text of the body (or edited header/footer)."""
    from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs, turned_frames

    def scan(fragments: Any, left: float, top: float) -> bool:
        for frag in fragments:
            if frag.table_layout is not None:
                tl = frag.table_layout
                turned = turned_frames(tl, left + tl.x, top + frag.top)
                for para, playout, p_top, inner_x in iter_table_paragraphs(
                    tl, left + tl.x, top + frag.top
                ):
                    frame = turned.get(para.id)
                    at = pt if frame is None else QPointF(*frame.from_page(pt.x(), pt.y()))
                    if _lines_contain(playout.lines, inner_x, p_top, at):
                        return True
                continue
            if frag.paragraph is not None and _lines_contain(frag.lines, left, top + frag.top, pt):
                return True
        return False

    if hf_kind is not None:
        hf = _story_area(page, hf_kind)
        return hf is not None and scan(hf.fragments, page.body_left, hf.y)
    for reg in getattr(page, "regions", ()):
        for col in reg.columns:
            if scan(col.fragments, page.body_left + col.left, page.body_top + col.top):
                return True
    return False


def float_at(
    page: Any,
    pt: QPointF,
    geometry: Any = None,
    hf_kind: str | None = None,
    click_through_text: bool = False,
) -> Any | None:
    """The top-most float box (else inline object box) on ``page`` containing ``pt``.

    With ``hf_kind`` only the objects of the header or footer being edited are hit,
    as in Word; otherwise only those of the body. With ``click_through_text`` a
    behind-text object (a watermark or background) is not hit where text covers it,
    so a click there places the caret (#565).
    """
    boxes = [fb for fb in floating_boxes(page, hf_kind) if not getattr(fb.item, "hidden", False)]
    over_text: bool | None = None
    # Foreground boxes paint last, so they are hit first; behind-text boxes come after.
    for fb in sorted(boxes, key=lambda b: (not b.behind, b.z_index), reverse=True):
        if QRectF(fb.x, fb.y, fb.w, fb.h).contains(pt):
            if fb.behind and click_through_text:
                if over_text is None:
                    over_text = text_at(page, pt, hf_kind)
                if over_text:
                    continue
            return fb
    for fb in inline_boxes(page, geometry, hf_kind):
        if QRectF(fb.x, fb.y, fb.w, fb.h).contains(pt):
            return fb
    return None


def anchor_paragraph(page: Any, y: float) -> Any | None:
    """The body paragraph starting on ``page`` nearest above ``y`` (else the first one).

    A float dropped on another page is anchored there, so it stays on that page (#565).
    """
    best: Any = None
    first: Any = None
    for reg in getattr(page, "regions", ()):
        for col in reg.columns:
            for frag in col.fragments:
                if frag.paragraph is None or frag.line_start_idx != 0:
                    continue
                top = page.body_top + col.top + frag.top
                if first is None:
                    first = frag.paragraph
                if top <= y:
                    best = frag.paragraph
    return best if best is not None else first


def can_edit_text(item: Any) -> bool:
    """True for a text box or a closed, ungrouped shape that can hold typed text."""
    kind = getattr(item, "t", "")
    if kind == "textbox":
        return True
    if kind != "shape" or getattr(item, "children", None) or getattr(item, "image_part", None):
        return False
    from atboffice.modules.writer.views.shape_painter import OPEN_GEOMETRIES

    return getattr(item, "geometry", "rect") not in OPEN_GEOMETRIES


def box_for_item(
    page: Any, item: Any, geometry: Any = None, hf_kind: str | None = None
) -> Any | None:
    for fb in floating_boxes(page, hf_kind):
        if fb.item is item:
            return fb
    if getattr(item, "float_pr", None) is None:
        for fb in inline_boxes(page, geometry, hf_kind):
            if fb.item is item:
                return fb
    return None


def object_boxes(page: Any, geometry: Any = None, hf_kind: str | None = None) -> list[Any]:
    """Every selectable object box on ``page``: floating first, then inline."""
    return [*floating_boxes(page, hf_kind), *inline_boxes(page, geometry, hf_kind)]


def rotate_point(x: float, y: float, w: float, h: float) -> QPointF:
    return QPointF(x + w / 2, y - ROTATE_HANDLE_PT)


def selection_frame(fb: Any) -> tuple[tuple[float, float, float, float], float]:
    """The object's unrotated frame (page points) and its clockwise rotation in degrees.

    A floating box is the unrotated frame already; an inline rotated picture takes the
    room of its rotated bounds, so its frame is centred in that box (#568).
    """
    item = getattr(fb, "item", None)
    angle = float(getattr(item, "rotation", 0.0) or 0.0) % 360.0
    box = (fb.x, fb.y, fb.w, fb.h)
    if angle and getattr(item, "float_pr", None) is None:
        w = float(getattr(item, "width", fb.w) or fb.w)
        h = float(getattr(item, "height", fb.h) or fb.h)
        box = (fb.x + (fb.w - w) / 2, fb.y + (fb.h - h) / 2, w, h)
    return box, angle


def _unrotate(pt: QPointF, box: tuple[float, float, float, float], angle: float) -> QPointF:
    """``pt`` mapped into the frame of ``box`` before its clockwise rotation by ``angle``."""
    if not angle:
        return QPointF(pt)
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    rad = math.radians(-angle)
    dx, dy = pt.x() - cx, pt.y() - cy
    return QPointF(
        cx + dx * math.cos(rad) - dy * math.sin(rad), cy + dx * math.sin(rad) + dy * math.cos(rad)
    )


def handle_at(fb: Any, pt: QPointF, tolerance: float) -> str | None:
    """The sizing or rotate handle of ``fb`` under ``pt``; handles follow the rotation.

    Inline objects have no rotate handle, as in Word (#568).
    """
    box, angle = selection_frame(fb)
    pt = _unrotate(pt, box, angle)
    x, y, w, h = box
    if getattr(getattr(fb, "item", None), "float_pr", None) is not None:
        rp = rotate_point(x, y, w, h)
        if abs(rp.x() - pt.x()) <= tolerance and abs(rp.y() - pt.y()) <= tolerance:
            return "rot"
    for name, hp in handle_points(x, y, w, h).items():
        if abs(hp.x() - pt.x()) <= tolerance and abs(hp.y() - pt.y()) <= tolerance:
            return name
    return None


def cursor_for(handle: str | None) -> Qt.CursorShape:
    shape = _CURSORS.get(handle or "", Qt.CursorShape.SizeAllCursor)
    safe = get_safe_cursor(shape)
    return safe if isinstance(safe, Qt.CursorShape) else safe.shape()


def preview_box(drag: FloatDrag) -> tuple[float, float, float, float]:
    """Rubber-band rectangle (page points) for the drag in progress."""
    x, y, w, h = drag.box
    if drag.current is None:
        return drag.box
    dx = drag.current.x() - drag.start.x()
    dy = drag.current.y() - drag.start.y()
    if drag.handle is None:
        return x + dx, y + dy, w, h
    if drag.handle == "rot":
        return drag.box
    if "e" in drag.handle:
        w += dx
    if "w" in drag.handle:
        x, w = x + dx, w - dx
    if "s" in drag.handle:
        h += dy
    if "n" in drag.handle:
        y, h = y + dy, h - dy
    w, h = max(2.0, w), max(2.0, h)
    x0, y0, w0, h0 = drag.box
    if drag.lock_aspect and len(drag.handle) == 2 and w0 > 0 and h0 > 0:
        # Shift keeps the proportions, as the committed resize does (#568).
        ratio = max(w / w0, h / h0)
        w, h = w0 * ratio, h0 * ratio
        x = x0 + w0 - w if "w" in drag.handle else x0
        y = y0 + h0 - h if "n" in drag.handle else y0
    return x, y, w, h


def apply_drag(drag: FloatDrag, end: QPointF, lock_aspect: bool = False) -> bool:
    """Commit ``drag`` ending at ``end`` (page points). True when the object changed."""
    dx = end.x() - drag.start.x()
    dy = end.y() - drag.start.y()
    if abs(dx) < 0.5 and abs(dy) < 0.5:
        return False
    item = drag.item
    rule = drag.handle is not None and rule_of(item) is not None
    if rule:  # a horizontal line as wide as the text starts from the width it has there (#1300)
        item.width = float(drag.box[2])
    if drag.handle is None:
        if getattr(item, "float_pr", None) is None:
            return False  # inline objects move in the text, not by offsets (#565)
        apply_move(item, drag.box[0], drag.box[1], dx, dy)
    elif drag.handle == "rot":
        x, y, w, h = drag.box
        angle = math.degrees(math.atan2(end.x() - (x + w / 2), (y + h / 2) - end.y()))
        if lock_aspect:  # Shift snaps to 15 degrees, as in Word
            angle = round(angle / 15.0) * 15.0
        item.rotation = round(angle % 360.0, 1)
        fp = getattr(item, "float_pr", None)
        if fp is not None:  # the stored effect extent was for the old angle (#567)
            fp.effect_extent = WrapDist(0.0, 0.0, 0.0, 0.0)
    elif drag.crop and hasattr(item, "crop"):
        apply_crop(item, drag.handle, dx, dy)
    else:
        # Aligned / percentage positions become absolute first, so the edge opposite
        # the dragged handle stays put (#515).
        apply_move(item, drag.box[0], drag.box[1], 0.0, 0.0)
        drag_handle_resize(item, AnchorHandle(drag.handle), dx, dy, lock_aspect=lock_aspect)
        if rule and drag.handle in ("n", "s"):
            item.width = 0.0  # still as wide as the text
    return True


def apply_crop(item: Any, handle: str, dx: float, dy: float) -> None:
    """Crop a picture by dragging ``handle`` (dx, dy points): the box shrinks with it."""
    from atboffice.modules.writer.models.drawing import crop_object

    crop = item.crop
    vis_w = max(0.01, 1.0 - crop.left - crop.right)
    vis_h = max(0.01, 1.0 - crop.top - crop.bottom)
    w, h = max(1.0, float(item.width)), max(1.0, float(item.height))
    left, top, right, bottom = crop.left, crop.top, crop.right, crop.bottom
    if "w" in handle:
        left += dx / w * vis_w
    if "e" in handle:
        right -= dx / w * vis_w
    if "n" in handle:
        top += dy / h * vis_h
    if "s" in handle:
        bottom -= dy / h * vis_h
    crop_object(item, max(0.0, left), max(0.0, top), max(0.0, right), max(0.0, bottom))
    new_vis_w = max(0.01, 1.0 - item.crop.left - item.crop.right)
    new_vis_h = max(0.01, 1.0 - item.crop.top - item.crop.bottom)
    item.width = round(w * new_vis_w / vis_w, 2)
    item.height = round(h * new_vis_h / vis_h, 2)
    fp = getattr(item, "float_pr", None)
    if fp is not None:  # cropping from the left/top keeps the other edges in place
        leave_simple_pos(fp)
        if "w" in handle:
            fp.pos_h.offset = round(fp.pos_h.offset + (w - item.width), 2)
        if "n" in handle:
            fp.pos_v.offset = round(fp.pos_v.offset + (h - item.height), 2)


def paint_marquee(painter: QPainter, page_rect_vp: QRectF, to_px: Any, rect: QRectF) -> None:
    """Dotted rubber band of a Select Objects drag (#568)."""
    r = rect.normalized()
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(0, 0, 0), 1.0, Qt.PenStyle.DotLine))
    painter.drawRect(
        QRectF(
            page_rect_vp.left() + to_px(r.x()),
            page_rect_vp.top() + to_px(r.y()),
            to_px(r.width()),
            to_px(r.height()),
        )
    )
    painter.restore()


def paint_selection(
    painter: QPainter,
    page_rect_vp: QRectF,
    to_px: Any,
    box: tuple[float, float, float, float],
    dashed: bool = False,
    rotate: bool = False,
    crop: bool = False,
    angle: float = 0.0,
) -> None:
    """Selection frame with eight sizing handles (Word 2003 style), turned by ``angle``."""
    x, y, w, h = box
    rect = QRectF(page_rect_vp.left() + to_px(x), page_rect_vp.top() + to_px(y), to_px(w), to_px(h))
    painter.save()
    if angle:
        centre = rect.center()
        painter.translate(centre)
        painter.rotate(angle)
        painter.translate(-centre)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(
        QPen(QColor(0, 0, 0), 1.0, Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine)
    )
    painter.drawRect(rect)
    if not dashed:
        s = 3.5
        painter.setBrush(QBrush(QColor(0, 0, 0) if crop else QColor(255, 255, 255)))
        for hp in handle_points(rect.x(), rect.y(), rect.width(), rect.height()).values():
            painter.drawRect(QRectF(hp.x() - s, hp.y() - s, 2 * s, 2 * s))
        if rotate:
            top = QPointF(rect.center().x(), rect.top())
            knob = QPointF(top.x(), top.y() - to_px(ROTATE_HANDLE_PT))
            painter.drawLine(top, knob)
            painter.setBrush(QBrush(QColor(0, 200, 0)))
            painter.drawEllipse(knob, s + 0.5, s + 0.5)
    painter.restore()
