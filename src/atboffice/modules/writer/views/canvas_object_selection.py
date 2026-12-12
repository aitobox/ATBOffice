# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Selecting several drawing objects and acting on them together (Quire, #568).

The primary selection is ``_float_sel`` (its sizing handles, the object toolbars);
``_float_more`` holds the other selected objects. Shift+click toggles an object,
and in Select Objects mode a drag over empty space draws a rubber band. Arrow keys
nudge the selection (one undo step per burst of key presses), Align/Distribute work
across it, and Copy/Cut/Paste act on the objects rather than the text.
"""

from __future__ import annotations

import copy
import itertools
import logging
import time
from typing import Any

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QKeyEvent, QKeySequence

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.document import Paragraph, reindex, split_at
from atboffice.modules.writer.views import float_edit

_log = logging.getLogger(__name__)

NUDGE_STEP_PT = 7.2  # one arrow key press (0.1 inch)
NUDGE_FINE_PT = 1.0  # Ctrl+arrow
NUDGE_BURST_GAP_S = 1.0  # key presses closer than this share one undo step
PASTE_OFFSET_PT = 10.0  # each paste of a copy lands this much further down-right
_NUDGE_MERGE_ID = 0x4E5547  # "NUG": merges consecutive nudges of one burst

_ARROWS = {
    Qt.Key.Key_Left: (-1.0, 0.0),
    Qt.Key.Key_Right: (1.0, 0.0),
    Qt.Key.Key_Up: (0.0, -1.0),
    Qt.Key.Key_Down: (0.0, 1.0),
}
_MODIFIER_KEYS = {Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta}

# Copied objects stay in the application; the system clipboard carries a token
# (and a picture's image for other programs).
_CLIPBOARD: dict[str, dict[str, Any]] = {}
_TOKENS = itertools.count(1)


def _merge_nudge(cmd: Any, other: Any) -> bool:
    mine = cmd.data if isinstance(cmd.data, dict) else {}
    theirs = other.data if isinstance(other.data, dict) else {}
    if mine.get("nudge_burst") is None or mine.get("nudge_burst") != theirs.get("nudge_burst"):
        return False
    cmd.redo_fn = other.redo_fn  # undo still restores the state before the burst
    return True


def _fresh_story_ids(item: Any) -> None:
    """Give the paragraphs of a copied shape / text box new ids (they must be unique)."""
    from atboffice.modules.writer.models.document import _collect_drawing_stories, _next_nid, walk

    stories: list[tuple[Any, Any]] = []
    _collect_drawing_stories([Paragraph(runs=[item])], stories)

    def renumber(block: Any, *_args: Any) -> None:
        if isinstance(block, Paragraph):
            block.id = _next_nid()

    for _owner, story in stories:
        walk(story, renumber)


class CanvasObjectSelectionMixin:
    """Multi-object selection, rubber band, nudge, align/distribute and object clipboard."""

    # ------------------------------------------------------------ selection
    def _object_box(self, item: Any, page_hint: int = 0) -> tuple[int, Any] | None:
        pages = self.pagination.pages
        order = [page_hint] + [i for i in range(len(pages)) if i != page_hint]
        for idx in order:
            if 0 <= idx < len(pages):
                fb = float_edit.box_for_item(
                    pages[idx], item, self._line_geometry, self.hf_edit_kind
                )
                if fb is not None:
                    return idx, fb
        return None

    def _selected_boxes(self) -> list[tuple[int, Any]]:
        """``(page index, box)`` of every selected object, the primary one first."""
        primary = self._selected_float_box()
        if primary is None:
            self._float_more = []
            return []
        out = [primary]
        kept: list[tuple[int, Any]] = []
        for page_idx, item in self._float_more:
            if item is primary[1].item:
                continue
            found = self._object_box(item, page_idx)
            if found is not None:
                kept.append((found[0], item))
                out.append(found)
        self._float_more = kept
        return out

    def selected_floats(self) -> list[Any]:
        """Every selected drawing object, the primary (handles, toolbars) one first."""
        return [fb.item for _idx, fb in self._selected_boxes()]

    def add_float_to_selection(self, page_idx: int, item: Any) -> None:
        """Add ``item`` to the object selection (Shift+click, rubber band)."""
        if self._float_sel is None or self.selected_float() is None:
            self.select_float(page_idx, item)
            return
        if item is self._float_sel[1] or any(it is item for _p, it in self._float_more):
            return
        self._float_more.append((page_idx, item))
        self.viewport().update()

    def _toggle_float_selection(self, page_idx: int, item: Any) -> None:
        if self._float_sel is None or self.selected_float() is None:
            self.select_float(page_idx, item)
            return
        if item is self._float_sel[1]:
            rest = list(self._float_more)
            if not rest:
                self.select_float(None, None)
                return
            new_page, new_primary = rest[0]
            self.select_float(new_page, new_primary)
            self._float_more = rest[1:]
            return
        before = len(self._float_more)
        self._float_more = [(p, it) for p, it in self._float_more if it is not item]
        if len(self._float_more) == before:
            self._float_more.append((page_idx, item))
        self.viewport().update()

    def _select_many(self, entries: list[tuple[int, Any]]) -> None:
        if not entries:
            self.select_float(None, None)
            return
        self.select_float(*entries[0])
        self._float_more = list(entries[1:])
        self.viewport().update()

    # ------------------------------------------------------------ rubber band
    def set_object_select_mode(self, on: bool) -> None:
        """Select Objects mode: a drag over empty space selects the objects inside it."""
        self._object_select_mode = bool(on)
        self._marquee = None
        if not on:
            self.viewport().unsetCursor()
        self.viewport().update()

    def object_select_mode(self) -> bool:
        return bool(getattr(self, "_object_select_mode", False))

    def _marquee_press(self, page_idx: int, pt: QPointF) -> bool:
        if not self.object_select_mode() or not self.pagination.pages:
            return False
        self.select_float(None, None)
        self._marquee = (page_idx, QPointF(pt), QPointF(pt))
        self.setFocus()
        return True

    def _page_point(self, src_page: int, page_idx: int, pt: QPointF) -> QPointF:
        """``pt`` on ``page_idx`` in the coordinates of page ``src_page``."""
        if page_idx == src_page:
            return QPointF(pt)
        src = self.page_rect_canvas(src_page)
        dst = self.page_rect_canvas(page_idx)
        return QPointF(
            pt.x() + self.px_to_pt(dst.left() - src.left()),
            pt.y() + self.px_to_pt(dst.top() - src.top()),
        )

    def _marquee_move(self, page_idx: int, pt: QPointF) -> bool:
        if self._marquee is None:
            return False
        src_page, start, _cur = self._marquee
        self._marquee = (src_page, start, self._page_point(src_page, page_idx, pt))
        self.viewport().update()
        return True

    def _marquee_release(self, page_idx: int, pt: QPointF) -> bool:
        if self._marquee is None:
            return False
        self._marquee_move(page_idx, pt)
        src_page, start, cur = self._marquee
        self._marquee = None
        band = QRectF(start, cur).normalized()
        pages = self.pagination.pages
        hits: list[tuple[int, Any]] = []
        if 0 <= src_page < len(pages) and band.width() > 1.0 and band.height() > 1.0:
            for fb in float_edit.floating_boxes(pages[src_page], self.hf_edit_kind):
                if band.contains(QRectF(fb.x, fb.y, fb.w, fb.h)):
                    hits.append((src_page, fb.item))
        self._select_many(hits)
        return True

    # ------------------------------------------------------------ AutoShape drawing
    def start_shape_tool(self, kind: str | None) -> None:
        """Draw the next AutoShape by click-drag (``None`` cancels), as in Word (#569)."""
        self.shape_tool = kind or None
        self._shape_draw = None
        if self.shape_tool is not None:
            if getattr(self, "_table_tool", None) is not None:
                self.set_table_tool(None)
            self.set_object_select_mode(False)
            self.select_float(None, None)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.viewport().unsetCursor()
        self.viewport().update()

    def _shape_tool_press(self, page_idx: int, pt: QPointF) -> bool:
        if self.shape_tool is None:
            return False
        self._shape_draw = (page_idx, QPointF(pt), QPointF(pt))
        self.setFocus()
        return True

    def _shape_tool_move(self, page_idx: int, pt: QPointF) -> bool:
        if self._shape_draw is None:
            return False
        src_page, start, _cur = self._shape_draw
        self._shape_draw = (src_page, start, self._page_point(src_page, page_idx, pt))
        self.viewport().update()
        return True

    def _shape_tool_release(self, page_idx: int, pt: QPointF) -> bool:
        if self._shape_draw is None:
            return False
        self._shape_tool_move(page_idx, pt)
        src_page, start, cur = self._shape_draw
        kind = self.shape_tool or "rect"
        self._shape_draw = None
        self.start_shape_tool(None)
        band = QRectF(start, cur).normalized()
        if band.width() < 3.0 and band.height() < 3.0:
            # A click without a drag places a default-size shape at that point.
            is_line = kind in ("line", "connector")
            width, height = (144.0, 2.0) if is_line else (72.0, 72.0)
            band = QRectF(start.x(), start.y(), width, height)
        upwards = kind in ("line", "connector") and (cur.x() < start.x()) != (cur.y() < start.y())
        self.insert_shape(
            kind,
            page_idx=src_page,
            rect=(band.x(), band.y(), band.width(), band.height()),
            flip_v=upwards,
        )
        return True

    def shape_draw_rect(self) -> tuple[int, QRectF] | None:
        """The page and rubber band of the AutoShape being drawn, for painting."""
        if self._shape_draw is None:
            return None
        return self._shape_draw[0], QRectF(self._shape_draw[1], self._shape_draw[2]).normalized()

    # ------------------------------------------------------------ keyboard
    def _object_selection_key(self, event: QKeyEvent) -> bool | None:
        """Keys that act on the object selection; None when the key is not one of them."""
        key = event.key()
        if key in _MODIFIER_KEYS:
            return True  # pressing Shift / Ctrl alone keeps the selection (Shift+click)
        if key in _ARROWS:
            fine = bool(
                event.modifiers()
                & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
            )
            step = NUDGE_FINE_PT if fine else NUDGE_STEP_PT
            ux, uy = _ARROWS[Qt.Key(key)]
            return bool(self.nudge_objects(ux * step, uy * step))
        self._nudge_last = 0.0  # any other key ends a nudge burst
        if event.matches(QKeySequence.StandardKey.Copy):
            return self.copy_objects()
        if event.matches(QKeySequence.StandardKey.Cut):
            return self.cut_objects()
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste()
            return True
        return None

    def nudge_objects(self, dx: float, dy: float) -> bool:
        """Move the selected floating objects; key presses in a burst are one undo step."""
        boxes = [
            (idx, fb) for idx, fb in self._selected_boxes() if getattr(fb.item, "float_pr", None)
        ]
        if not boxes:
            return False

        def move() -> None:
            for _idx, fb in boxes:
                float_edit.apply_move(fb.item, fb.x, fb.y, float(dx), float(dy))

        history = self.history
        if not history.is_recording:
            move()
            self.refresh_layout()
            return True
        before = self._snapshot_doc()
        with history.paused():
            move()
        after = self._snapshot_doc()
        now = time.monotonic()
        if now - float(getattr(self, "_nudge_last", 0.0)) > NUDGE_BURST_GAP_S:
            self._nudge_burst = int(getattr(self, "_nudge_burst", 0)) + 1
        self._nudge_last = now
        restore = self._restore_doc_snapshot
        history.record(
            safe_tr("微移对象"),
            lambda: restore(before),
            lambda: restore(after),
            merge_id=_NUDGE_MERGE_ID,
            merge=_merge_nudge,
            data={"nudge_burst": self._nudge_burst},
        )
        self.refresh_layout()
        return True

    # ------------------------------------------------------------ align / distribute
    def _float_boxes_selected(self) -> list[Any]:
        return [fb for _idx, fb in self._selected_boxes() if getattr(fb.item, "float_pr", None)]

    def align_selected_objects(self, alignment: str) -> bool:
        """Align one object on the margin, or several to the edges of their bounds."""
        boxes = self._float_boxes_selected()
        if not boxes:
            return False
        if len(boxes) == 1:
            return bool(self.run_undoable(lambda: self._align_to_margin(boxes[0].item, alignment)))
        left = min(fb.x for fb in boxes)
        top = min(fb.y for fb in boxes)
        right = max(fb.x + fb.w for fb in boxes)
        bottom = max(fb.y + fb.h for fb in boxes)

        def target(fb: Any) -> tuple[float, float]:
            if alignment == "left":
                return left - fb.x, 0.0
            if alignment == "center":
                return (left + right) / 2 - (fb.x + fb.w / 2), 0.0
            if alignment == "right":
                return right - (fb.x + fb.w), 0.0
            if alignment == "top":
                return 0.0, top - fb.y
            if alignment == "middle":
                return 0.0, (top + bottom) / 2 - (fb.y + fb.h / 2)
            if alignment == "bottom":
                return 0.0, bottom - (fb.y + fb.h)
            return 0.0, 0.0

        def mutate() -> bool:
            for fb in boxes:
                dx, dy = target(fb)
                float_edit.apply_move(fb.item, fb.x, fb.y, dx, dy)
            return True

        return bool(self.run_undoable(mutate, safe_tr("对齐对象")))

    def _align_to_margin(self, item: Any, alignment: str) -> bool:
        fp = item.float_pr
        if alignment in ("left", "center", "right"):
            fp.pos_h.rel = "margin"
            fp.pos_h.align = alignment
            fp.pos_h.percent = None
        elif alignment in ("top", "middle", "bottom"):
            fp.pos_v.rel = "margin"
            fp.pos_v.align = "center" if alignment == "middle" else alignment
            fp.pos_v.percent = None
        else:
            return False
        return True

    def distribute_selected_objects(self, axis: str) -> bool:
        """Space three or more selected objects evenly ("horizontal" / "vertical")."""
        boxes = self._float_boxes_selected()
        if len(boxes) < 3:
            return False
        horizontal = axis == "horizontal"
        boxes.sort(key=lambda fb: fb.x if horizontal else fb.y)
        if horizontal:
            start, end = boxes[0].x, boxes[-1].x + boxes[-1].w
            sizes = [fb.w for fb in boxes]
        else:
            start, end = boxes[0].y, boxes[-1].y + boxes[-1].h
            sizes = [fb.h for fb in boxes]
        gap = (end - start - sum(sizes)) / (len(boxes) - 1)

        def mutate() -> bool:
            pos = start
            for fb, size in zip(boxes, sizes, strict=True):
                if horizontal:
                    float_edit.apply_move(fb.item, fb.x, fb.y, pos - fb.x, 0.0)
                else:
                    float_edit.apply_move(fb.item, fb.x, fb.y, 0.0, pos - fb.y)
                pos += size + gap
            return True

        return bool(self.run_undoable(mutate, safe_tr("分布对象")))

    # ------------------------------------------------------------ clipboard
    def copy_objects(self, cut: bool = False) -> bool:
        """Put the selected objects on the clipboard (Ctrl+C with objects selected)."""
        boxes = self._selected_boxes()
        if not boxes:
            return False
        entries = [{"item": copy.deepcopy(fb.item), "x": fb.x, "y": fb.y} for _idx, fb in boxes]
        token = f"{id(self)}-{next(_TOKENS)}"
        _CLIPBOARD.clear()  # only the latest copy can be pasted
        _CLIPBOARD[token] = {"entries": entries, "cut": cut, "pastes": 0}
        mime = QMimeData()
        mime.setData(float_edit.OBJECT_MIME, token.encode("ascii"))
        first = entries[0]["item"]
        data = (getattr(first, "raw_data", None) or {}).get("bytes") if len(entries) == 1 else None
        if data:
            image = QImage.fromData(data)
            if not image.isNull():
                mime.setImageData(image)
        cb = QGuiApplication.clipboard()
        if cb is None:
            return False
        cb.setMimeData(mime)
        return True

    def cut_objects(self) -> bool:
        """Copy the selected objects to the clipboard and remove them (one undo step)."""
        if not self.copy_objects(cut=True):
            return False
        return self.delete_selected_float()

    def _clipboard_objects(self) -> dict[str, Any] | None:
        cb = QGuiApplication.clipboard()
        mime = cb.mimeData() if cb is not None else None
        if mime is None or not mime.hasFormat(float_edit.OBJECT_MIME):
            return None
        token = bytes(mime.data(float_edit.OBJECT_MIME).data()).decode("ascii", "ignore")
        return _CLIPBOARD.get(token)

    def paste_objects(self) -> bool:
        """Paste copied objects: floats keep their page spot, inline ones go to the caret."""
        from atboffice.modules.writer.models.drawing import PositionH, PositionV

        clip = self._clipboard_objects()
        if clip is None:
            return False
        para = self.controller._paragraph_by_id(self.controller.pos.para_id)
        if para is None:
            return False
        shift = PASTE_OFFSET_PT * (clip["pastes"] + (0 if clip["cut"] else 1))
        offset = self.controller.pos.offset
        pasted: list[Any] = []

        def mutate() -> bool:
            inline_at = split_at(para, offset)
            for entry in clip["entries"]:
                item = copy.deepcopy(entry["item"])
                item.id = 0
                _fresh_story_ids(item)
                fp = getattr(item, "float_pr", None)
                if fp is not None:
                    fp.pos_h = PositionH(rel="page", offset=round(entry["x"] + shift, 2))
                    fp.pos_v = PositionV(rel="page", offset=round(entry["y"] + shift, 2))
                    para.runs.insert(0, item)
                    inline_at += 1
                else:
                    para.runs.insert(inline_at, item)
                    inline_at += 1
                pasted.append(item)
            reindex(self.doc)
            return True

        if not self.run_undoable(mutate, safe_tr("粘贴")):
            return False
        clip["pastes"] += 1
        found = [self._object_box(item) for item in pasted]
        self._select_many([(f[0], f[1].item) for f in found if f is not None])
        return True
