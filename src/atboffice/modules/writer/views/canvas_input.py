# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Writer canvas input: mouse, keyboard, floating objects, context menu, clipboard."""

from __future__ import annotations

import copy
import itertools
import time
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QContextMenuEvent,
    QCursor,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QInputMethodEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMenu,
)

from atboffice.core.editor_window import editor_window
from atboffice.core.fault_guard import guard_qt_event
from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable
from atboffice.modules.writer.layout.table_autofit import columns_follow_text
from atboffice.modules.writer.models.document import (
    Paragraph,
    Story,
    plen,
    ptext,
)
from atboffice.modules.writer.models.properties import (
    RunProperties,
)
from atboffice.modules.writer.models.table import fit_skipped_widths, set_column_widths
from atboffice.modules.writer.models.text_links import hand_over_text, relink_copies, story_owner
from atboffice.modules.writer.views import layout_options, table_handles, wrap_points
from atboffice.modules.writer.views.caret_controller import (
    _CARET_MOVE_KEYS,
    DocPos,
    Selection,
    delete_range_in_paragraph,
    insert_text_in_paragraph,
)
from atboffice.modules.writer.views.float_edit import can_edit_text
from atboffice.modules.writer.views.view_modes import ViewMode

# Clipboard format of a copied Quire fragment: a token for an entry of _FRAGMENTS.
FRAGMENT_MIME = "application/x-atboffice-quire-fragment"
_FRAGMENTS: dict[str, dict[str, Any]] = {}
_FRAGMENT_TOKENS = itertools.count(1)


class CanvasInputMixin:
    """Mouse and keyboard, floating objects, spelling menu, clipboard and format painter."""

    def start_format_painter(self, sticky: bool = False) -> bool:
        """Copy the caret's character formatting for the next selection (Format Painter)."""
        p = self.controller._paragraph_by_id(self.controller.pos.para_id)
        if p is None:
            return False
        import copy as _copy

        offset = self.controller.pos.offset
        props = None
        cur = 0
        for it in p.runs:
            n = len(getattr(it, "text", "")) if getattr(it, "t", "") == "text" else 1
            if cur <= offset <= cur + n and getattr(it, "t", "") == "text":
                props = it.r_pr
                break
            cur += n
        self.format_painter_props = _copy.deepcopy(props or p.r_pr)
        self.format_painter_sticky = sticky
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        return True

    def stop_format_painter(self) -> None:
        self.format_painter_props = None
        self.format_painter_sticky = False
        self.viewport().unsetCursor()

    def _apply_format_painter(self) -> bool:
        props = self.format_painter_props
        if props is None or self.controller.selection.is_collapsed:
            return False
        import copy as _copy

        fields = (
            "font",
            "font_ea",
            "font_cs",
            "sz",
            "b",
            "i",
            "u",
            "u_color",
            "u_color_src",
            "color",
            "vert",
            "highlight",
            "strike",
            "dstrike",
            "caps",
            "small_caps",
            "spacing",
        )

        def apply(r_pr: RunProperties) -> None:
            for name in fields:
                setattr(r_pr, name, _copy.deepcopy(getattr(props, name)))

        self.run_undoable(lambda: self.format_range(apply))
        if not self.format_painter_sticky:
            self.stop_format_painter()
        return True

    def _hit_test_table_divider(self, vp_pt: QPoint) -> dict[str, Any] | None:
        """Hit test viewport position against table column or row dividers in O(log N)."""
        if not self.pagination or not self.pagination.pages:
            return None

        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        threshold = 4.0
        pad = threshold + 2.0

        canvas_y = float(vp_pt.y() + scroll_y)
        candidate_pages = self.visible_page_indices(canvas_y - pad, canvas_y + pad)
        if not candidate_pages:
            return None

        pages = self.pagination.pages
        slots = self._page_slots_cache
        vx = float(vp_pt.x())
        vy = float(vp_pt.y())

        for p_idx in candidate_pages:
            page = pages[p_idx]
            page_rect = slots[p_idx][0]
            page_vp_left = page_rect.left() - scroll_x
            page_vp_top = page_rect.top() - scroll_y
            page_vp_right = page_vp_left + page_rect.width()
            if vx < page_vp_left - pad or vx > page_vp_right + pad:
                continue

            for reg in page.regions:
                for col in reg.columns:
                    for frag in col.fragments:
                        if frag.table_layout is None:
                            continue
                        tl = frag.table_layout
                        frag_x = page.body_left + col.left + tl.x
                        frag_y = page.body_top + col.top + frag.top

                        frag_vp_top = page_vp_top + self.pt_to_px(frag_y)
                        frag_vp_bottom = frag_vp_top + self.pt_to_px(tl.height)
                        if vy < frag_vp_top - pad or vy > frag_vp_bottom + pad:
                            continue
                        frag_vp_left = page_vp_left + self.pt_to_px(frag_x)
                        frag_vp_right = frag_vp_left + self.pt_to_px(tl.width)
                        if vx < frag_vp_left - pad or vx > frag_vp_right + pad:
                            continue

                        # Test vertical column dividers
                        cur_x = frag_x
                        columns = list(enumerate(tl.grid))
                        if tl.table.tbl_pr.bidi_visual:
                            columns.reverse()
                        for c_idx, col_w in columns:
                            cur_x += col_w
                            div_vp_x = page_vp_left + self.pt_to_px(cur_x)
                            if (
                                abs(vx - div_vp_x) <= threshold
                                and frag_vp_top - 2 <= vy <= frag_vp_bottom + 2
                            ):
                                return {
                                    "table": tl.table,
                                    "kind": "col",
                                    "index": c_idx,
                                    "start_pt": vp_pt,
                                    "initial_size": col_w,
                                    "grid": list(tl.grid),
                                }

                        # Test horizontal row dividers
                        for rl in tl.rows:
                            div_y = frag_y + rl.y + rl.height
                            div_vp_y = page_vp_top + self.pt_to_px(div_y)
                            if (
                                abs(vy - div_vp_y) <= threshold
                                and frag_vp_left - 2 <= vx <= frag_vp_right + 2
                            ):
                                return {
                                    "table": tl.table,
                                    "kind": "row",
                                    "index": rl.row_idx,
                                    "start_pt": vp_pt,
                                    "initial_size": rl.height,
                                }

        return None

    @guard_qt_event("writer_canvas", "wheel")
    def wheelEvent(self, event: QWheelEvent) -> None:
        """Handle mouse wheel, trackpad pixelDelta, Shift horizontal scroll, and Ctrl zoom."""
        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta == 0:
                delta = event.pixelDelta().y()
            if delta > 0:
                self.zoom_in()
            elif delta < 0:
                self.zoom_out()
            event.accept()
            return

        v_bar = self.verticalScrollBar()
        h_bar = self.horizontalScrollBar()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        pixel_delta = event.pixelDelta()
        if not pixel_delta.isNull():
            dx = pixel_delta.x()
            dy = pixel_delta.y()
            if shift and dx == 0 and dy != 0:
                dx, dy = dy, 0
            if dy != 0 and v_bar.maximum() > v_bar.minimum():
                v_bar.setValue(max(v_bar.minimum(), min(v_bar.maximum(), v_bar.value() - dy)))
            if dx != 0 and h_bar.maximum() > h_bar.minimum():
                h_bar.setValue(max(h_bar.minimum(), min(h_bar.maximum(), h_bar.value() - dx)))
            event.accept()
            return

        angle_delta = event.angleDelta()
        if not angle_delta.isNull():
            ax = angle_delta.x()
            ay = angle_delta.y()
            if shift and ax == 0 and ay != 0:
                ax, ay = ay, 0
            if ay != 0:
                steps_y = ay / 120.0
                delta_y = int(round(steps_y * v_bar.singleStep() * 3))
                if delta_y == 0:
                    delta_y = 1 if ay > 0 else -1
                if v_bar.maximum() > v_bar.minimum():
                    v_bar.setValue(
                        max(v_bar.minimum(), min(v_bar.maximum(), v_bar.value() - delta_y))
                    )
            if ax != 0:
                steps_x = ax / 120.0
                delta_x = int(round(steps_x * h_bar.singleStep() * 3))
                if delta_x == 0:
                    delta_x = 1 if ax > 0 else -1
                if h_bar.maximum() > h_bar.minimum():
                    h_bar.setValue(
                        max(h_bar.minimum(), min(h_bar.maximum(), h_bar.value() - delta_x))
                    )
            event.accept()
            return

        super().wheelEvent(event)

    def _event_pos(self, event: QMouseEvent) -> QPoint:
        """Extract integer pixel QPoint from QMouseEvent safely across Qt versions."""
        if hasattr(event, "position"):
            return event.position().toPoint()
        return event.pos()

    def open_external_link(self, link: dict[str, Any]) -> bool:
        """Ctrl+click on an http(s) / mailto hyperlink opens it (#521)."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        url = str(link.get("url") or "").strip()
        if not url:
            return False
        qurl = QUrl(url)
        if qurl.scheme().lower() not in ("http", "https", "mailto"):
            return False
        return bool(QDesktopServices.openUrl(qurl))

    def jump_to_bookmark(self, name: str) -> bool:
        """Jump to bookmark target by scrolling canvas and setting caret position."""
        from atboffice.modules.writer.models.field import find_bookmarks
        from atboffice.modules.writer.views.caret_controller import DocPos

        bms = find_bookmarks(self.doc)
        b = bms.get(name)
        if not b:
            return False
        target_pos = DocPos(b.p.id, b.offset)
        self.controller.set_pos(target_pos, extend_selection=False)
        self.scroll_to_caret()
        self.viewport().update()
        return True

    def _link_at(self, pos: DocPos) -> dict[str, Any] | None:
        """The hyperlink of the text at ``pos``."""
        from atboffice.modules.writer.models.document import locate

        p = self.controller._paragraph_by_id(pos.para_id)
        if p is None:
            return None
        item_idx, _, _ = locate(p, pos.offset, side="after")
        if not 0 <= item_idx < len(p.runs):
            return None
        link = getattr(getattr(p.runs[item_idx], "r_pr", None), "link", None)
        return link if isinstance(link, dict) else None

    def _follow_link_at(self, pos: DocPos) -> bool:
        """Open the web link, or go to the bookmark, of the text at ``pos``."""
        link = self._link_at(pos)
        if link is None:
            return False
        if self.open_external_link(link):
            return True
        return bool(link.get("anchor")) and self.jump_to_bookmark(link["anchor"])

    def _read_only_press(self, event: QMouseEvent, pos_pt: QPoint) -> None:
        """A click in a read-only view: select text or follow a link, nothing else."""
        page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(
            event.modifiers()
            & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        )
        self.setFocus()
        pos = self.controller.canvas_to_pos(page_idx, pt_doc)
        if self._is_triple_click(pos_pt):
            self._last_double_click = None
            self.controller.select_paragraph_at(pos)
        elif self._in_selection_bar(page_idx, pt_doc):
            self._select_line_at(page_idx, pt_doc, extend=shift)
            self._is_dragging = True
        elif not (ctrl and self._follow_link_at(pos)):
            self.controller.set_pos(pos, extend_selection=shift)
            self._is_dragging = True
        self.viewport().update()

    def _read_only_key(self, event: QKeyEvent) -> bool:
        """Keys of a read-only view. Without a caret, the plain movement keys scroll."""
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            return True
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.controller.select_all()
            return True
        key, mods = event.key(), event.modifiers()
        if key == Qt.Key.Key_Escape:
            return self.controller.handle_key_event(event)
        if key not in _CARET_MOVE_KEYS:
            return False
        if mods & Qt.KeyboardModifier.ShiftModifier:  # extends the selection
            self.controller.handle_key_event(event)
            self.scroll_to_caret()
            return True
        across = key in (Qt.Key.Key_Left, Qt.Key.Key_Right)
        bar = self.horizontalScrollBar() if across else self.verticalScrollBar()
        line, page = bar.singleStep(), bar.pageStep()
        bar.setValue(
            {
                Qt.Key.Key_Left: bar.value() - line,
                Qt.Key.Key_Right: bar.value() + line,
                Qt.Key.Key_Up: bar.value() - line,
                Qt.Key.Key_Down: bar.value() + line,
                Qt.Key.Key_PageUp: bar.value() - page,
                Qt.Key.Key_PageDown: bar.value() + page,
                Qt.Key.Key_Home: bar.minimum(),
                Qt.Key.Key_End: bar.maximum(),
            }[Qt.Key(key)]
        )
        return True

    @guard_qt_event("writer_canvas", "mouse_press")
    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle single-click, double-click, triple-click, and table divider resize."""
        if getattr(self, "_table_tool", None) is not None:
            from atboffice.modules.writer.views.canvas_table_tool import handle_table_tool_press

            if handle_table_tool_press(self, event):
                return
        pos_pt = self._event_pos(event)
        if event.button() == Qt.MouseButton.LeftButton and self.shape_tool is not None:
            self._shape_tool_press(*self.viewport_to_doc_coords(pos_pt))
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if self._read_only:
                self._read_only_press(event, pos_pt)
                return
            if wrap_points.press(
                self,
                *self.viewport_to_doc_coords(pos_pt),
                ctrl=bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier),
            ):
                return
            if layout_options.press_badge(self, pos_pt):
                return
            if table_handles.press(self, *self._page_and_viewport(pos_pt)):
                return
            hit = self._hit_test_table_divider(pos_pt)
            if hit is not None:
                self._resizing_table = True
                self._resize_info = hit
                self._resize_guide_pos = pos_pt
                self.viewport().update()
                return

            page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
            in_text = self._in_edited_shape(page_idx, pt_doc)
            if not in_text and self.controller.drawing_owner() is not None:
                self.controller.leave_drawing_story()
            ctrl_held = bool(
                event.modifiers()
                & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
            )
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if not in_text and self._float_press(
                page_idx, pt_doc, ctrl=ctrl_held, shift=shift_held
            ):
                return
            if not in_text and self._marquee_press(page_idx, pt_doc):
                return  # Select Objects mode: rubber band over empty space (#568)
            self._commit_ime_if_composing()
            self._ensure_caret_active()
            pos = self.controller.canvas_to_pos(page_idx, pt_doc)

            # Triple-click selects the paragraph (Q49).
            if self._is_triple_click(pos_pt):
                self._last_double_click = None
                self.controller.select_paragraph_at(pos)
                self.viewport().update()
                return
            # Clicking the left margin (selection bar) selects whole lines.
            if self._in_selection_bar(page_idx, pt_doc):
                self._select_line_at(page_idx, pt_doc, extend=shift_held)
                self._is_dragging = True
                self.viewport().update()
                return

            # Links follow on Ctrl+click only, so a plain click puts the caret in them (Q47).
            if ctrl_held and self._follow_link_at(pos):
                return

            modifiers = event.modifiers()
            shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)

            if not shift and self._pos_in_selection(pos):
                # Dragging selected text moves it (Ctrl copies), as in Word (#573).
                self._text_drag = {"origin": pos, "target": None}
                return

            self._is_dragging = True
            self._ensure_caret_active()
            self.controller.set_pos(pos, extend_selection=shift)
            self.viewport().update()

    @guard_qt_event("writer_canvas", "mouse_move")
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Handle mouse dragging for continuous selection and table resizing."""
        if getattr(self, "_table_tool", None) is not None:
            from atboffice.modules.writer.views.canvas_table_tool import handle_table_tool_move

            if handle_table_tool_move(self, event):
                return
        pos_pt = self._event_pos(event)
        if self._shape_tool_move(*self.viewport_to_doc_coords(pos_pt)):
            return
        if self._resizing_table:
            self._resize_guide_pos = pos_pt
            self.viewport().update()
            return
        if self._float_drag is not None:
            page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
            # Keep the preview under the pointer when it crosses a page boundary (#565).
            self._float_drag.current = self._to_drag_page(page_idx, pt_doc)
            self._float_drag.lock_aspect = bool(
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            )
            self._float_reflow.pointer_moved(page_idx)
            self.viewport().update()
            return

        page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
        if wrap_points.move(self, page_idx, pt_doc):
            return
        if table_handles.move(self, page_idx, pt_doc):
            return
        text_drag = getattr(self, "_text_drag", None)
        if text_drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            text_drag["target"] = self.controller.canvas_to_pos(page_idx, pt_doc)
            copying = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self.viewport().setCursor(
                Qt.CursorShape.DragCopyCursor if copying else Qt.CursorShape.DragMoveCursor
            )
            return
        if self._marquee_move(page_idx, pt_doc):
            return
        if (
            not event.buttons()
            and not self._read_only
            and (
                layout_options.hover_badge(self, pos_pt)
                or table_handles.hover(self, page_idx, pos_pt)
            )
        ):
            return
        if (
            not self._read_only
            and not self._in_edited_shape(page_idx, pt_doc)
            and self._float_hover_cursor(pos_pt, page_idx=page_idx, pt_doc=pt_doc)
        ):
            return
        if self.object_select_mode():
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            return

        if self._is_dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            pos = self.controller.canvas_to_pos(page_idx, pt_doc)
            self.controller.set_pos(pos, extend_selection=True)
            self._autoscroll_check(pos_pt)
            self.viewport().update()
            return

        # Divider cursor hover detection
        hit = None if self._read_only else self._hit_test_table_divider(pos_pt)
        if hit is not None:
            if hit["kind"] == "col":
                self.viewport().setCursor(Qt.CursorShape.SplitHCursor)
            else:
                self.viewport().setCursor(Qt.CursorShape.SplitVCursor)
        else:
            pos = self.controller.canvas_to_pos(page_idx, pt_doc)
            link = self._link_at(pos)
            is_link = link is not None and bool(link.get("anchor") or link.get("url"))
            if is_link:
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

    @guard_qt_event("writer_canvas", "mouse_release")
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """End mouse selection drag or commit table resize."""
        if getattr(self, "_table_tool", None) is not None:
            from atboffice.modules.writer.views.canvas_table_tool import handle_table_tool_release

            if handle_table_tool_release(self, event):
                return
        pos_pt = self._event_pos(event)
        if event.button() == Qt.MouseButton.LeftButton and self._shape_tool_release(
            *self.viewport_to_doc_coords(pos_pt)
        ):
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if wrap_points.release(self):
                return
            if self._resizing_table and self._resize_info:
                info_ = self._resize_info
                table = info_["table"]
                idx = info_["index"]
                kind = info_["kind"]
                init_sz = info_["initial_size"]

                def resize() -> bool:
                    if kind == "col":
                        delta_pt = self.px_to_pt(pos_pt.x() - info_["start_pt"].x())
                        if not 0 <= idx < len(table.grid) or abs(delta_pt) < 0.5:
                            return False
                        width = max(12.0, round(init_sz + delta_pt, 2))
                        if columns_follow_text(table):  # from now on they are as dragged
                            widths = info_["grid"][: len(table.grid)]
                            set_column_widths(table, [*widths[:idx], width, *widths[idx + 1 :]])
                            return True
                        table.grid[idx] = width
                        fit_skipped_widths(table)
                        return True
                    delta_pt = self.px_to_pt(pos_pt.y() - info_["start_pt"].y())
                    if not 0 <= idx < len(table.rows) or abs(delta_pt) < 0.5:
                        return False
                    table.rows[idx].tr_pr.h = max(12.0, round(init_sz + delta_pt, 2))
                    table.rows[idx].tr_pr.h_rule = "exact"
                    return True

                self._resizing_table = False
                self._resize_info = None
                self._resize_guide_pos = None
                # One undo step that marks the document modified (#516).
                if self.run_undoable(resize, safe_tr("调整表格大小")) is False:
                    self.refresh_layout()
                return

            if self._marquee is not None:
                page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
                self._marquee_release(page_idx, pt_doc)
                return

            if self._table_drag is not None:
                table_handles.release(self, *self.viewport_to_doc_coords(pos_pt))
                return

            if self._float_drag is not None:
                page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
                self._float_release(
                    pt_doc,
                    bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier),
                    page_idx=page_idx,
                )
                return

            text_drag = getattr(self, "_text_drag", None)
            if text_drag is not None:
                self._text_drag = None
                self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
                target = text_drag["target"]
                if target is None:  # a click inside the selection places the caret
                    self.controller.set_pos(text_drag["origin"])
                    self.viewport().update()
                    return
                copying = bool(
                    event.modifiers()
                    & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
                )
                self.drop_selection_at(target, copy_text=copying)
                return

            self._is_dragging = False
            self._stop_autoscroll()
            if self.format_painter_props is not None:
                self._apply_format_painter()

    @guard_qt_event("writer_canvas", "mouse_double_click")
    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Double-click: header/footer area enters header/footer editing, else select a word."""
        pos_pt = self._event_pos(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_double_click = (time.monotonic(), QPointF(pos_pt))
            page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
            if self._read_only or self._in_edited_shape(page_idx, pt_doc):
                self.controller.select_word_at(self.controller.canvas_to_pos(page_idx, pt_doc))
                self.viewport().update()
                return
            fb = self._text_float_at(page_idx, pt_doc)
            if fb is not None and self.edit_float_text(fb.item, pt_doc):
                return
            equation = self.equation_at(self.controller.canvas_to_pos(page_idx, pt_doc))
            if equation is not None:
                self.equation_edit_requested.emit(equation)
                return
            kind = self.header_footer_zone(page_idx, pt_doc)
            if kind is not None:
                self.enter_header_footer_mode(kind, page_idx, pt_doc)
                return
            if self.hf_edit_kind is not None:
                self.exit_header_footer_mode()
            if self.controller.type_below_table(page_idx, pt_doc):
                self.viewport().update()
                return
            pos = self.controller.canvas_to_pos(page_idx, pt_doc)
            self.controller.select_word_at(pos)
            self.viewport().update()

    # ------------------------------------------------- triple click, selection bar
    def _is_triple_click(self, pos_pt: QPointF) -> bool:
        """A press soon after a double-click at the same spot (Word selects the paragraph)."""
        last = getattr(self, "_last_double_click", None)
        if last is None:
            return False
        when, where = last
        interval = QGuiApplication.styleHints().mouseDoubleClickInterval() / 1000.0
        near = abs(where.x() - pos_pt.x()) <= 6 and abs(where.y() - pos_pt.y()) <= 6
        return time.monotonic() - when <= interval and near

    def _in_selection_bar(self, page_idx: int, pt: QPointF) -> bool:
        """``pt`` (page points) lies in the left margin beside the body text."""
        pages = self.pagination.pages if self.pagination else []
        if self.view_mode != ViewMode.PRINT or not pages:
            return False
        page = pages[max(0, min(page_idx, len(pages) - 1))]
        in_body = page.body_top <= pt.y() <= page.height - page.body_bottom_gap
        return in_body and 0.0 <= pt.x() < page.body_left - 2.0

    def _select_line_at(self, page_idx: int, pt: QPointF, extend: bool = False) -> None:
        page = self.pagination.pages[max(0, min(page_idx, len(self.pagination.pages) - 1))]
        start = self.controller.canvas_to_pos(page_idx, QPointF(page.body_left + 1.0, pt.y()))
        self.controller.set_pos(start, extend_selection=extend)
        self.controller.move_line_end(extend=True)

    # ------------------------------------------------------- drag auto-scroll
    def _autoscroll_check(self, pos_pt: QPointF) -> None:
        """Keep scrolling while a drag-selection is above or below the window (Q49)."""
        h = self.viewport().height()
        if 0 <= pos_pt.y() <= h:
            self._stop_autoscroll()
            return
        timer = getattr(self, "_autoscroll_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(50)
            timer.timeout.connect(self._autoscroll_tick)
            self._autoscroll_timer = timer
        if not timer.isActive():
            timer.start()
        self._autoscroll_tick(pos_pt)

    def _autoscroll_tick(self, pos_pt: QPointF | None = None) -> None:
        if not self._is_dragging:
            self._stop_autoscroll()
            return
        if pos_pt is None:
            pos_pt = QPointF(self.viewport().mapFromGlobal(QCursor.pos()))
        h = self.viewport().height()
        dy = pos_pt.y() if pos_pt.y() < 0 else max(0.0, pos_pt.y() - h)
        if not dy:
            self._stop_autoscroll()
            return
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + int(max(-60, min(60, dy))))
        inside = QPointF(pos_pt.x(), max(0.0, min(float(h), pos_pt.y())))
        page_idx, pt_doc = self.viewport_to_doc_coords(inside)
        self.controller.set_pos(self.controller.canvas_to_pos(page_idx, pt_doc), True)
        self.viewport().update()

    def _stop_autoscroll(self) -> None:
        timer = getattr(self, "_autoscroll_timer", None)
        if timer is not None:
            timer.stop()

    # ------------------------------------------------------------ header/footer mode
    def header_footer_zone(self, page_idx: int, pt: QPointF) -> str | None:
        """ "hdr"/"ftr" when ``pt`` (page points) lies in a page's top/bottom margin.

        Only paper views show the margins, so Normal/Web/Reading never match.
        """
        if self.view_mode != ViewMode.PRINT or not self.pagination.pages:
            return None
        page = self.pagination.pages[max(0, min(page_idx, len(self.pagination.pages) - 1))]
        if not 0.0 <= pt.x() <= page.width:
            return None
        if 0.0 <= pt.y() < page.body_top:
            return "hdr"
        if page.height - page.body_bottom_gap < pt.y() <= page.height:
            return "ftr"
        return None

    def enter_header_footer_mode(
        self, kind: str, page_idx: int | None = None, point_pt: QPointF | None = None
    ) -> None:
        """Edit the header (``hdr``) or footer (``ftr``) of a page: the caret moves there."""
        self.hf_edit_kind = kind
        self.header_footer_requested.emit(kind)
        self._place_caret_in_header_footer(kind, page_idx, point_pt)
        self.viewport().update()

    def _place_caret_in_header_footer(
        self, kind: str, page_idx: int | None, point_pt: QPointF | None
    ) -> bool:
        from atboffice.modules.writer.views import doc_actions

        ctl = self.controller
        pages = self.pagination.pages
        if not pages:
            return False
        if page_idx is None:
            page_idx = ctl.hf_page if ctl.hf_story() is not None else None
            if page_idx is None:
                page_idx = ctl.pos_to_canvas(ctl.pos)[0]
        page_idx = max(0, min(page_idx, len(pages) - 1))
        if ctl.hf_story() is None:
            self._hf_body_pos = ctl.pos
        page = pages[page_idx]
        hf = page.header if kind == "hdr" else page.footer
        if hf is None or hf.story is None:
            sect = getattr(page, "section", None) or self.doc.sect
            self.run_undoable(
                lambda: doc_actions.new_hf_story(self.doc, sect, kind) is not None,
                safe_tr("页眉和页脚"),
            )
            pages = self.pagination.pages
            page = pages[min(page_idx, len(pages) - 1)]
            hf = page.header if kind == "hdr" else page.footer
            if hf is None or hf.story is None:
                return False
        ctl.hf_page = page_idx
        pos = (
            ctl._lines_canvas_to_pos(ctl.hf_lines(page, hf), point_pt, ctl.hf_frames(page, hf))
            if point_pt
            else None
        )
        if pos is None:
            first = next((b for b in hf.story.blocks if isinstance(b, Paragraph)), None)
            if first is None:
                return False
            pos = DocPos(first.id, 0)
        self.setFocus()
        ctl.set_pos(pos)
        return True

    def exit_header_footer_mode(self) -> None:
        self.hf_edit_kind = None
        ctl = self.controller
        if ctl.hf_story() is not None:  # back to the body where editing left it
            body = getattr(self, "_hf_body_pos", None)
            if (
                body is None
                or ctl.hf_story(body) is not None
                or not ctl._paragraph_by_id(body.para_id)
            ):
                first = ctl._first_paragraph()
                body = DocPos(first.id, 0) if first is not None else None
            if body is not None:
                ctl.set_pos(body)
        ctl.hf_page = None
        self.viewport().update()

    # ------------------------------------------------------------ floating objects
    def selected_float(self) -> Any | None:
        if not self._float_sel:
            return None
        item = self._float_sel[1]
        if getattr(self, "pagination", None) and self.pagination.pages:
            found = self._selected_float_box()
            if found is None:
                self._float_sel = None
                return None
            return found[1].item
        return item

    def select_float(self, page_idx: int | None, item: Any | None) -> None:
        selected = item if item is not None and page_idx is not None else None
        if selected is None or (self._float_sel is not None and self._float_sel[1] is not item):
            self.crop_mode = False
        if self._float_sel is None or self._float_sel[1] is not item:
            wrap_points.stop(self)  # the mode belongs to the object it was started for
        self._float_sel = (page_idx, item) if selected is not None else None
        self._float_more = []  # a new primary selection replaces the whole selection
        self.viewport().update()
        sig = getattr(self, "float_selected", None)
        if sig is not None:
            sig.emit(selected)

    def _selected_float_box(self) -> tuple[int, Any] | None:
        if not self._float_sel or not self.pagination.pages:
            return None
        from atboffice.modules.writer.views import float_edit

        page_idx, item = self._float_sel
        if getattr(item, "hidden", False):  # hidden in the Selection pane meanwhile
            return None
        pages = self.pagination.pages
        order = [page_idx] + [i for i in range(len(pages)) if i != page_idx]
        for idx in order:  # relayout may move the object to another page
            if 0 <= idx < len(pages):
                fb = float_edit.box_for_item(
                    pages[idx], item, self._line_geometry, self.hf_edit_kind
                )
                if fb is not None:
                    return idx, fb
        # Undo/redo replaces Paragraph/item instances with deep copies; rebind by identity key.
        item_id = getattr(item, "id", 0)
        item_name = getattr(item, "name", "")
        if item_id or item_name:
            item_cls = type(item)
            for idx in order:
                if 0 <= idx < len(pages):
                    for fb in float_edit.object_boxes(
                        pages[idx], self._line_geometry, self.hf_edit_kind
                    ):
                        cand = fb.item
                        if (
                            type(cand) is item_cls
                            and getattr(cand, "id", 0) == item_id
                            and getattr(cand, "name", "") == item_name
                        ):
                            self._float_sel = (idx, cand)
                            return idx, fb
        return None

    def _to_drag_page(self, page_idx: int, pt: QPointF) -> QPointF:
        """``pt`` on page ``page_idx`` in the coordinates of the page the drag started on."""
        drag = self._float_drag
        if drag is None or page_idx == drag.page_index:
            return QPointF(pt)
        src = self.page_rect_canvas(drag.page_index)
        dst = self.page_rect_canvas(page_idx)
        return QPointF(
            pt.x() + self.px_to_pt(dst.left() - src.left()),
            pt.y() + self.px_to_pt(dst.top() - src.top()),
        )

    def cancel_float_drag(self) -> bool:
        """Drop the drag in progress without moving the object. False when there is none."""
        if self._float_drag is None:
            return False
        self._float_drag = None
        self._float_reflow.finish()
        self.viewport().update()
        return True

    def _page_and_viewport(self, vp_pt: QPoint) -> tuple[int, QPoint, QPointF]:
        page_idx, pt = self.viewport_to_doc_coords(vp_pt)
        return page_idx, vp_pt, pt

    def _float_press(
        self, page_idx: int, pt: QPointF, ctrl: bool = False, shift: bool = False
    ) -> bool:
        """Start selecting/moving/resizing a floating object. True when consumed.

        A click on text over a behind-text object places the caret; Ctrl+click or the
        handles of the selected object still reach it (#565). Shift+click adds an
        object to the selection or takes it out (#568).
        """
        from atboffice.modules.writer.views import float_edit

        if not self.pagination.pages:
            return False
        tol = self.px_to_pt(5.0)
        found = self._selected_float_box()
        if found is not None and found[0] == page_idx:
            handle = float_edit.handle_at(found[1], pt, tol)
            if handle is not None:
                fb = found[1]
                self._float_drag = float_edit.FloatDrag(
                    page_idx,
                    fb.item,
                    handle,
                    QPointF(pt),
                    (fb.x, fb.y, fb.w, fb.h),
                    crop=self.crop_mode and handle != "rot",
                )
                return True
        page = self.pagination.pages[max(0, min(page_idx, len(self.pagination.pages) - 1))]
        fb = float_edit.float_at(
            page, pt, self._line_geometry, self.hf_edit_kind, click_through_text=not ctrl
        )
        if fb is None:
            if self._float_sel is not None:
                self.select_float(None, None)
            return False
        self.setFocus()
        if shift:
            self._toggle_float_selection(page_idx, fb.item)
            return True
        if not any(it is fb.item for it in self.selected_floats()):
            self.select_float(page_idx, fb.item)
        self._float_drag = float_edit.FloatDrag(
            page_idx, fb.item, None, QPointF(pt), (fb.x, fb.y, fb.w, fb.h)
        )
        return True

    def _float_release(
        self, pt: QPointF, lock_aspect: bool = False, page_idx: int | None = None
    ) -> None:
        from atboffice.modules.writer.views import float_edit

        drag = self._float_drag
        if drag is None:
            return
        self._float_reflow.finish()
        drop_page = drag.page_index if page_idx is None else page_idx
        drop_pt = QPointF(pt)
        pt = self._to_drag_page(drop_page, pt)
        self._float_drag = None
        changed: Any = False
        if drag.handle is None and getattr(drag.item, "float_pr", None) is None:
            # Dragging an inline picture moves it to the drop point in the text (#565).
            changed = self._move_inline_object(drag, pt, drop_page, drop_pt)
        elif drag.handle is None and drop_page != drag.page_index:
            changed = self._move_float_to_page(drag, pt, drop_page, drop_pt)
        elif drag.handle is None and len(self.selected_floats()) > 1:
            changed = self._move_selection(drag, pt)
        else:
            changed = self.run_undoable(lambda: float_edit.apply_drag(drag, pt, lock_aspect))
        if changed is False:
            self.viewport().update()

    def _move_selection(self, drag: Any, pt: QPointF) -> Any:
        """Dragging one of several selected objects moves them all (#568)."""
        from atboffice.modules.writer.views import float_edit

        dx = pt.x() - drag.start.x()
        dy = pt.y() - drag.start.y()
        if abs(dx) < 0.5 and abs(dy) < 0.5:
            return False
        boxes = [fb for _idx, fb in self._selected_boxes() if getattr(fb.item, "float_pr", None)]

        def mutate() -> bool:
            for fb in boxes:
                float_edit.apply_move(fb.item, fb.x, fb.y, dx, dy)
            return bool(boxes)

        return self.run_undoable(mutate, safe_tr("移动对象"))

    def _owner_paragraph(self, item: Any) -> tuple[Paragraph, int] | None:
        from atboffice.modules.writer.models.document import all_stories

        for story in all_stories(self.doc):
            for para in story.paras:
                for i, run in enumerate(para.runs):
                    if run is item:
                        return para, i
        return None

    def _move_inline_object(self, drag: Any, pt: QPointF, drop_page: int, drop_pt: QPointF) -> Any:
        """Move an inline picture to the text position under ``drop_pt``.

        Nothing is recorded when it would land where it already is.
        """
        from atboffice.modules.writer.models.document import ilen, split_at

        if abs(pt.x() - drag.start.x()) < 0.5 and abs(pt.y() - drag.start.y()) < 0.5:
            return False
        item = drag.item
        src = self._owner_paragraph(item)
        if src is None:
            return False
        target = self.controller.canvas_to_pos(drop_page, drop_pt)
        dst_para = self.controller._paragraph_by_id(target.para_id)
        if dst_para is None:
            return False
        src_para, src_idx = src
        src_off = sum(ilen(r) for r in src_para.runs[:src_idx])
        offset = target.offset
        if dst_para is src_para and src_off <= offset <= src_off + ilen(item):
            return False  # dropped on itself

        def mutate() -> bool:
            found = self._owner_paragraph(item)
            if found is None:
                return False
            para, idx = found
            del para.runs[idx]
            off = offset
            if para is dst_para and off > src_off:
                off -= ilen(item)
            dst_para.runs.insert(split_at(dst_para, max(0, off)), item)
            return True

        result = self.run_undoable(mutate, safe_tr("移动对象"))
        if result:
            self._reselect(item, drop_page)
        return result

    def _move_float_to_page(self, drag: Any, pt: QPointF, drop_page: int, drop_pt: QPointF) -> Any:
        """Drop a float on another page: anchor it there, under the pointer (#565)."""
        from atboffice.modules.writer.models.drawing import PositionH, PositionV
        from atboffice.modules.writer.views import float_edit

        pages = self.pagination.pages
        if not 0 <= drop_page < len(pages):
            return False
        item = drag.item
        # Box top-left on the drop page: the same offset from the pointer as at press.
        new_x = drop_pt.x() - (drag.start.x() - drag.box[0])
        new_y = drop_pt.y() - (drag.start.y() - drag.box[1])
        anchor = float_edit.anchor_paragraph(pages[drop_page], new_y)
        if anchor is None:
            anchor = self.controller._paragraph_by_id(
                self.controller.canvas_to_pos(drop_page, drop_pt).para_id
            )
        if anchor is None:
            return False

        def mutate() -> bool:
            found = self._owner_paragraph(item)
            if found is None:
                return False
            para, idx = found
            del para.runs[idx]
            anchor.runs.insert(0, item)
            fp = item.float_pr
            fp.use_simple_pos = False
            fp.pos_h = PositionH(rel="page", offset=round(new_x, 2))
            fp.pos_v = PositionV(rel="page", offset=round(new_y, 2))
            return True

        result = self.run_undoable(mutate, safe_tr("移动对象"))
        if result:
            self._reselect(item, drop_page)
        return result

    def _reselect(self, item: Any, page_hint: int) -> None:
        from atboffice.modules.writer.views import float_edit

        pages = self.pagination.pages
        order = [page_hint] + [i for i in range(len(pages)) if i != page_hint]
        for idx in order:
            if 0 <= idx < len(pages) and float_edit.box_for_item(
                pages[idx], item, self._line_geometry, self.hf_edit_kind
            ):
                self.select_float(idx, item)
                return

    def delete_selected_float(self) -> bool:
        """Remove the selected objects from their paragraphs (one undo step)."""
        items = self.selected_floats()
        if not items:
            return False

        def mutate() -> bool:
            removed = False
            hand_over_text(self.doc, items)
            for item in items:
                found = self._owner_paragraph(item)
                if found is not None:
                    del found[0].runs[found[1]]
                    removed = True
            return removed

        self._float_sel = None
        self._float_more = []
        return bool(self.run_undoable(mutate))

    def _float_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            return self.delete_selected_float()
        if key == Qt.Key.Key_Escape and self.cancel_float_drag():
            return True  # the object stays where it was, and selected
        if key == Qt.Key.Key_Escape:
            self.select_float(None, None)
            self.set_object_select_mode(False)
            return True
        handled = self._object_selection_key(event)
        if handled is not None:
            return handled
        item = self.selected_float()
        if item is not None and can_edit_text(item):
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2):
                return self.edit_float_text(item)
            text = event.text()
            if (
                text
                and text.isprintable()
                and not event.modifiers()
                & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
            ):
                # Typing on a selected text box types into it, as in Word.
                self.edit_float_text(item)
                return False
        self.select_float(None, None)  # typing returns to the text
        return False

    # ------------------------------------------------------------ shape text (#513)
    def _in_edited_shape(self, page_idx: int, pt: QPointF) -> bool:
        """True when ``pt`` lies on the shape whose text the caret is editing."""
        owner = self.controller.drawing_owner()
        if owner is None:
            return False
        frame = self.controller.drawing_frame(owner)
        if frame is None or frame[0] != page_idx:
            return False
        fb = frame[1]
        return QRectF(fb.x, fb.y, fb.w, fb.h).contains(pt)

    def _text_float_at(self, page_idx: int, pt: QPointF) -> Any | None:
        from atboffice.modules.writer.views import float_edit

        pages = self.pagination.pages
        if not pages:
            return None
        fb = float_edit.float_at(
            pages[max(0, min(page_idx, len(pages) - 1))], pt, hf_kind=self.hf_edit_kind
        )
        if fb is None or getattr(fb.item, "float_pr", None) is None:
            return None  # inline shapes have no text frame on the page to edit in
        return fb if can_edit_text(fb.item) else None

    def edit_float_text(self, item: Any, point_pt: QPointF | None = None) -> bool:
        """Put the caret into the text of a shape or text box (double-click, Enter, F2)."""
        if not can_edit_text(item) or getattr(item, "float_pr", None) is None:
            return False
        owner = story_owner(self.doc, item)
        if owner is not item:  # a linked box shows text that the first box holds (#897)
            item, point_pt = owner, None
        story = getattr(item, "story", None)
        if story is None or not any(isinstance(b, Paragraph) for b in story.blocks):

            def add_story() -> bool:
                if item.story is None:
                    item.story = Story(kind="textbox")
                item.story.blocks.append(Paragraph())
                return True

            self.run_undoable(add_story, safe_tr("编辑文字"))
        self.select_float(None, None)
        self._commit_ime_if_composing()
        self.setFocus()
        entered = self.controller.enter_drawing_story(item, point_pt)
        self.viewport().update()
        return entered

    def leave_float_text(self) -> bool:
        """Esc while editing shape text: leave the text and select the shape."""
        owner = self.controller.leave_drawing_story()
        if owner is None:
            return False
        frame = self.controller.drawing_frame(owner)
        if frame is not None:
            self.select_float(frame[0], owner)
        self.viewport().update()
        return True

    def _float_hover_cursor(
        self,
        vp_pt: QPoint,
        page_idx: int | None = None,
        pt_doc: QPointF | None = None,
    ) -> bool:
        from atboffice.modules.writer.views import float_edit

        if not self.pagination.pages:
            return False
        if page_idx is None or pt_doc is None:
            page_idx, pt = self.viewport_to_doc_coords(vp_pt)
        else:
            pt = pt_doc
        found = self._selected_float_box()
        if found is not None and found[0] == page_idx:
            handle = float_edit.handle_at(found[1], pt, self.px_to_pt(5.0))
            if handle is not None:
                self.viewport().setCursor(float_edit.cursor_for(handle))
                return True
        page = self.pagination.pages[max(0, min(page_idx, len(self.pagination.pages) - 1))]
        from PySide6.QtWidgets import QApplication

        ctrl = bool(
            QApplication.keyboardModifiers()
            & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        )
        fb = float_edit.float_at(
            page, pt, self._line_geometry, self.hf_edit_kind, click_through_text=not ctrl
        )
        if fb is not None:
            inline = getattr(fb.item, "float_pr", None) is None
            self.viewport().setCursor(
                Qt.CursorShape.ArrowCursor if inline else float_edit.cursor_for(None)
            )
            return True
        return False

    # ------------------------------------------------------------ IME & focus
    def _active_ime_font(self, sample_text: str = "") -> QFont:
        """Build the zoomed QFont matching the active run / pending format at caret."""
        return self._active_ime_font_and_metrics(sample_text)[0]

    def _active_ime_font_and_metrics(self, sample_text: str = "") -> tuple[QFont, QFontMetricsF]:
        """Return the caret run's screen font and metrics, sized like painted text."""
        from atboffice.modules.writer.models.styles import resolve_r_props_readonly

        p = self.controller._paragraph_by_id(self.controller.pos.para_id)
        item = None
        if p is not None:
            cur = 0
            offset = self.controller.pos.offset
            for it in p.runs:
                n = len(getattr(it, "text", "")) if getattr(it, "t", "") == "text" else 1
                if cur <= offset <= cur + n and getattr(it, "t", "") == "text":
                    item = it
                    break
                cur += n
        r_pr = getattr(self.controller, "pending_r_pr", None)
        if r_pr is None and p is not None:
            r_pr = resolve_r_props_readonly(self.controller.doc, p, item)

        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in sample_text)
        family = (getattr(r_pr, "font_ea", None) if has_cjk else None) or getattr(
            r_pr, "font", None
        )
        if not family:
            family = "SimSun" if has_cjk else "Times New Roman"
        sz_pt = float(getattr(r_pr, "sz", None) or 12.0)
        return self._get_font_and_metrics(
            str(family),
            sz_pt,
            bool(getattr(r_pr, "b", False)),
            bool(getattr(r_pr, "i", False)),
        )

    def _caret_viewport_rect(self) -> QRect:
        """Return caret (or IME preedit cursor) rect in viewport coordinates."""
        page_idx, start, end = self.caret_line(self.controller.pos)
        page_rect = self.page_rect_canvas(page_idx)
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        x = page_rect.left() - scroll_x + self.pt_to_px(min(start.x(), end.x()))
        y = page_rect.top() - scroll_y + self.pt_to_px(min(start.y(), end.y()))
        if start.y() == end.y():  # the caret lies in a cell with turned text
            width = max(12, int(round(self.pt_to_px(abs(end.x() - start.x())))))
            return QRect(int(round(x)), int(round(y)), width, 2)
        h = max(12.0, self.pt_to_px(end.y() - start.y()))

        preedit = getattr(self, "_ime_preedit", "")
        if preedit:
            cursor_idx = max(0, min(len(preedit), getattr(self, "_ime_cursor", len(preedit))))
            if cursor_idx > 0:
                _font, fm = self._active_ime_font_and_metrics(preedit)
                x += fm.horizontalAdvance(preedit[:cursor_idx])

        return QRect(int(round(x)), int(round(y)), 2, max(12, int(round(h))))

    def _commit_ime_if_composing(self) -> None:
        """Commit or clear active IME composition before caret jumps elsewhere."""
        if not getattr(self, "_ime_preedit", ""):
            return
        im = QGuiApplication.inputMethod()
        if im is not None:
            im.commit()
        if getattr(self, "_ime_preedit", ""):
            self._ime_preedit = ""
            self._ime_cursor = 0
            self._ime_target_range = None
            self.viewport().update()

    @guard_qt_event("writer_canvas", "input_method")
    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        """Handle IME preedit composition and committed CJK / dead-key text."""
        if self._read_only:
            event.ignore()
            return
        if self._float_sel is not None:
            item = self.selected_float()
            typed = bool(event.commitString() or event.preeditString())
            # Like plain typing, IME text on a selected text box goes into the box (#568).
            if not (
                typed and item is not None and can_edit_text(item) and self.edit_float_text(item)
            ):
                self.select_float(None, None)

        commit_str = event.commitString()
        preedit_str = event.preeditString()
        rep_start = event.replacementStart()
        rep_len = event.replacementLength()

        if rep_len > 0:
            p = self.controller._paragraph_by_id(self.controller.pos.para_id)
            if p is not None:
                p_len = plen(p)
                start_off = max(0, min(p_len, self.controller.pos.offset + rep_start))
                end_off = max(start_off, min(p_len, start_off + rep_len))
                if end_off > start_off and not self.refuses_edit():
                    with self.controller.edit_scope("键入"):
                        delete_range_in_paragraph(p, start_off, end_off)
                        self.controller.pos = DocPos(p.id, start_off)
                        self.controller.selection = Selection(
                            self.controller.pos, self.controller.pos
                        )
                        self.controller.repaginate_and_refresh(
                            dirty_para_ids={p.id}, structural=False
                        )

        if commit_str:
            self._ime_preedit = ""
            self._ime_cursor = 0
            self._ime_target_range = None
            self.controller.type_text(commit_str)

        self._ime_preedit = preedit_str
        self._ime_cursor = len(preedit_str)
        self._ime_target_range = None

        for attr in event.attributes():
            if attr.type == QInputMethodEvent.AttributeType.Cursor:
                if attr.length > 0:
                    self._ime_cursor = max(0, min(len(preedit_str), int(attr.start)))
            elif attr.type == QInputMethodEvent.AttributeType.TextFormat:
                if attr.length > 0 and attr.start >= 0:
                    self._ime_target_range = (int(attr.start), int(attr.length))

        if commit_str or preedit_str:
            self._ensure_caret_active()
        event.accept()
        self.scroll_to_caret()
        self.viewport().update()
        im = QGuiApplication.inputMethod()
        if im is not None:
            im.update(
                Qt.InputMethodQuery.ImCursorRectangle
                | Qt.InputMethodQuery.ImSurroundingText
                | Qt.InputMethodQuery.ImCursorPosition
            )

    def inputMethodQuery(self, query: Qt.InputMethodQuery) -> Any:
        """Report caret geometry, active font, and surrounding text to OS IME."""
        if query == Qt.InputMethodQuery.ImEnabled:
            return not self._read_only
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            vp_rect = self._caret_viewport_rect()
            return vp_rect.translated(self.viewport().pos())
        if query == Qt.InputMethodQuery.ImFont:
            return self._active_ime_font(getattr(self, "_ime_preedit", ""))
        if query == Qt.InputMethodQuery.ImSurroundingText:
            p = self.controller._paragraph_by_id(self.controller.pos.para_id)
            return ptext(p) if p is not None else ""
        if query == Qt.InputMethodQuery.ImCursorPosition:
            return self.controller.pos.offset
        if query == Qt.InputMethodQuery.ImAnchorPosition:
            anchor = self.controller.selection.anchor
            if anchor.para_id == self.controller.pos.para_id:
                return anchor.offset
            return self.controller.pos.offset
        if query == Qt.InputMethodQuery.ImCurrentSelection:
            return self.controller.get_selected_text()
        if query == Qt.InputMethodQuery.ImHints:
            return Qt.InputMethodHint.ImhNone
        return super().inputMethodQuery(query)

    def _ensure_caret_active(self) -> None:
        """Ensure the canvas has focus, activation, and an active blink timer during edits."""
        self._input_active = True
        if not self.hasFocus():
            win = self.window()
            if win is not None and win.isVisible() and not win.isActiveWindow():
                win.activateWindow()
            if win is None or win.focusWidget() is not self:
                self.setFocus()
        self.controller.caret_visible = True
        if hasattr(self.controller, "_blink_timer") and not self.controller._blink_timer.isActive():
            self.controller.start_blink()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        if self.link is not None:
            self.link.active = self
        self._input_active = True
        self.controller.caret_visible = True
        if hasattr(self.controller, "_blink_timer") and not self.controller._blink_timer.isActive():
            self.controller.start_blink()
        self.viewport().update()
        im = QGuiApplication.inputMethod()
        if im is not None:
            im.update(
                Qt.InputMethodQuery.ImCursorRectangle
                | Qt.InputMethodQuery.ImSurroundingText
                | Qt.InputMethodQuery.ImCursorPosition
            )

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self._input_active = False
        if hasattr(self.controller, "_blink_timer"):
            self.controller._blink_timer.stop()
        if event.reason() != Qt.FocusReason.PopupFocusReason and getattr(self, "_ime_preedit", ""):
            self._ime_preedit = ""
            self._ime_cursor = 0
            self._ime_target_range = None
        self.viewport().update()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange:
            if self.isActiveWindow() and self.hasFocus():
                self._input_active = True
                self.controller.caret_visible = True
                if (
                    hasattr(self.controller, "_blink_timer")
                    and not self.controller._blink_timer.isActive()
                ):
                    self.controller.start_blink()
                self.viewport().update()
            elif not self.isActiveWindow():
                app = QApplication.instance()
                active_win = app.activeWindow() if isinstance(app, QApplication) else None
                app_inactive = (
                    isinstance(app, QApplication)
                    and app.applicationState() != Qt.ApplicationState.ApplicationActive
                )
                if app_inactive or (active_win is not None and active_win is not self.window()):
                    self._input_active = False
                    if hasattr(self.controller, "_blink_timer"):
                        self.controller._blink_timer.stop()
                    self.viewport().update()

    @guard_qt_event("writer_canvas", "key_press")
    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Dispatch keyboard events to CaretController or trigger F7 spelling dialog."""
        if self._read_only:
            # What a read-only view has no use for is left to the window around it.
            event.setAccepted(self._read_only_key(event))
            return
        if getattr(self, "_table_tool", None) is not None:
            from atboffice.modules.writer.views.canvas_table_tool import (
                handle_table_tool_key_press,
            )

            if handle_table_tool_key_press(self, event):
                return
        if event.key() == Qt.Key.Key_F7 and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.open_spelling_dialog()
            event.accept()
            return
        if event.key() == Qt.Key.Key_F9 and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.update_fields()  # Update Field (#519)
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape and wrap_points.cancel(self):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and table_handles.cancel(self):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.shape_tool is not None:
            self.start_shape_tool(None)
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape and self.format_painter_props is not None:
            self.stop_format_painter()
            event.accept()
            return

        if (
            event.key() == Qt.Key.Key_Escape
            and self.controller.selection.is_collapsed
            and self.leave_float_text()
        ):
            event.accept()
            return

        if self._float_sel is not None and self._float_key(event):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.object_select_mode():
            self.set_object_select_mode(False)
            event.accept()
            return

        if self.controller.handle_key_event(event):
            event.accept()
            self._ensure_caret_active()
            self.scroll_to_caret()
            self.viewport().update()
        else:
            super().keyPressEvent(event)

    def focusNextPrevChild(self, next: bool) -> bool:  # noqa: A002, N802 - Qt override
        """Tab belongs to the document (next cell, list level, tab); it never moves focus.

        A read-only view has no use for it and lets it move on.
        """
        return self._read_only and super().focusNextPrevChild(next)

    def open_spelling_dialog(self) -> None:
        """Open Spelling and Grammar check modal dialog (F7)."""
        if self.is_spellcheck_disabled():
            return
        try:
            from atboffice.modules.writer.dialogs.spelling_dialog import SpellingGrammarDialog
        except ImportError as exc:
            log_unavailable(exc)
            return

        dlg = SpellingGrammarDialog(
            self.doc, controller=self.controller, parent=self, edit_runner=self.run_undoable
        )
        dlg.exec()
        self.viewport().update()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Right-click: move the caret there (unless inside the selection), then show the menu."""
        pos_pt = self._event_pos(event)
        page_idx, pt_doc = self.viewport_to_doc_coords(pos_pt)
        menu = self.build_context_menu(page_idx, pt_doc)
        menu.exec(event.globalPos())

    def build_context_menu(self, page_idx: int, pt_doc: QPointF) -> QMenu:
        """The right-click menu for a point: spelling, clipboard and text, table or
        picture commands (#584, Q50)."""
        from atboffice.modules.writer.views import float_edit

        kind = "text"
        page = None
        if self.pagination.pages:
            page = self.pagination.pages[max(0, min(page_idx, len(self.pagination.pages) - 1))]
        fb = (
            float_edit.float_at(page, pt_doc, self._line_geometry, self.hf_edit_kind)
            if page is not None
            else None
        )
        if self._read_only:
            fb = None
        if fb is not None:
            self.select_float(page_idx, fb.item)
            kind = "picture"
        pos = self.controller.canvas_to_pos(page_idx, pt_doc)
        if fb is None and not self._pos_in_selection(pos):
            self.controller.set_pos(pos)
            self.viewport().update()
        if kind == "text" and self.get_current_table_context() is not None:
            kind = "table"

        menu = QMenu(self)
        if self._read_only:
            act_copy = menu.addAction(safe_tr("复制(&C)"))
            act_copy.setEnabled(not self.controller.selection.is_collapsed)
            act_copy.triggered.connect(self.copy_selection)
            menu.addSeparator()
            menu.addAction(safe_tr("全选(&A)")).triggered.connect(self.controller.select_all)
            return menu
        p = self.controller._paragraph_by_id(pos.para_id)
        misspelled_word = None
        word_start = 0
        word_end = 0

        if p and not self.is_spellcheck_disabled():
            pt = ptext(p)
            for w, s, e in self.spell_engine.tokenize_words(pt):
                if s <= pos.offset <= e:
                    if not self.spell_engine.is_valid_word(w):
                        misspelled_word = w
                        word_start = s
                        word_end = e
                    break

        if misspelled_word and p is not None:
            suggestions = self.spell_engine.suggest(misspelled_word, max_suggestions=5)
            if suggestions:
                for sugg in suggestions:
                    act = menu.addAction(sugg)
                    bold_font = act.font()
                    bold_font.setBold(True)
                    act.setFont(bold_font)

                    def _make_handler(target_sugg: str, para: Paragraph, s: int, e: int):
                        return lambda: self._replace_word_in_para(para, s, e, target_sugg)

                    act.triggered.connect(_make_handler(sugg, p, word_start, word_end))
            else:
                act_no_sugg = menu.addAction(safe_tr("(无拼写建议)"))
                act_no_sugg.setEnabled(False)

            menu.addSeparator()

            act_ignore = menu.addAction(safe_tr("全部忽略(&I)"))
            act_ignore.triggered.connect(
                lambda checked=False, w=misspelled_word: self._ignore_word_all(w)
            )

            act_add = menu.addAction(safe_tr("添加到词典(&A)"))
            act_add.triggered.connect(
                lambda checked=False, w=misspelled_word: self._add_word_to_dict(w)
            )

            menu.addSeparator()

        # Standard editing actions
        act_cut = menu.addAction(safe_tr("剪切(&T)"))
        act_cut.setEnabled(not self.controller.selection.is_collapsed)
        act_cut.triggered.connect(self.cut_selection)

        act_copy = menu.addAction(safe_tr("复制(&C)"))
        act_copy.setEnabled(not self.controller.selection.is_collapsed)
        act_copy.triggered.connect(self.copy_selection)

        act_paste = menu.addAction(safe_tr("粘贴(&P)"))
        act_paste.triggered.connect(self.paste_from_clipboard)

        menu.addSeparator()
        act_select_all = menu.addAction(safe_tr("全选(&A)"))
        act_select_all.triggered.connect(self.controller.select_all)

        # The window adds Font, Paragraph, Bullets, Hyperlink, table or picture items.
        extender = getattr(self, "context_menu_extender", None)
        if extender is not None:
            extender(menu, kind)
        return menu

    def _replace_word_in_para(self, p: Paragraph, start: int, end: int, replacement: str) -> None:
        """Replace a misspelled word from the context menu as one undo step (#521)."""

        def replace() -> bool:
            delete_range_in_paragraph(p, start, end)
            insert_text_in_paragraph(p, start, replacement)
            return True

        self.run_undoable(replace, safe_tr("更改"))
        self.controller.pos = DocPos(p.id, start + len(replacement))
        self.controller.selection = Selection(self.controller.pos, self.controller.pos)
        self.controller.repaginate_and_refresh()
        self.viewport().update()

    def _ignore_word_all(self, word: str) -> None:
        """Ignore word in session and repaint."""
        self.spell_engine.ignore_all(word)
        self.viewport().update()

    def _add_word_to_dict(self, word: str) -> None:
        """Add word to custom dictionary and repaint."""
        self.spell_engine.add_to_custom_dict(word)
        self.viewport().update()

    def _pos_key(self, pos: DocPos) -> tuple[Any, int, int] | None:
        from atboffice.modules.writer.models.document import info

        inf = info(self.doc, pos.para_id)
        if inf is None:
            return None
        return inf["story"], inf["p"]._o, pos.offset

    def _pos_in_selection(self, pos: DocPos) -> bool:
        ctl = self.controller
        if ctl.selection.is_collapsed:
            return False
        start, end = ctl.selection.ordered_range(self.doc)
        k, a, b = self._pos_key(pos), self._pos_key(start), self._pos_key(end)
        if k is None or a is None or b is None or not (k[0] is a[0] is b[0]):
            return False
        return a[1:] < k[1:] < b[1:]

    def drop_selection_at(self, target: DocPos, copy_text: bool = False) -> bool:
        """Move (or copy) the selected text to ``target`` as one undo step (#573)."""
        from atboffice.modules.writer.io import clipboard_fragment as frag

        ctl = self.controller
        if ctl.selection.is_collapsed:
            return False
        start, end = ctl.selection.ordered_range(self.doc)
        k, a, b = self._pos_key(target), self._pos_key(start), self._pos_key(end)
        if k is None or a is None or b is None or not (k[0] is a[0] is b[0]):
            return False  # text moves within one story only
        if a[1:] <= k[1:] <= b[1:]:
            ctl.set_pos(target)  # dropped onto itself
            self.viewport().update()
            return False
        blocks = frag.extract_fragment(self.doc, start, end)
        before = k[1:] < a[1:]
        caret: list[tuple[int, int]] = []

        def mutate() -> bool:
            para = ctl._paragraph_by_id(target.para_id)
            if para is None:
                return False
            if copy_text:
                caret.append(frag.insert_fragment(self.doc, para, target.offset, blocks))
                return True
            if before:  # the target is not shifted by removing text after it
                ctl.delete_selection()
                caret.append(frag.insert_fragment(self.doc, para, target.offset, blocks))
                return True
            pid, off = frag.insert_fragment(self.doc, para, target.offset, blocks)
            ctl.selection = Selection(start, end)
            ctl.delete_selection()
            if pid == end.para_id:  # that paragraph lost the moved text (and may be merged)
                if start.para_id == end.para_id:
                    off -= end.offset - start.offset
                else:
                    pid, off = start.para_id, start.offset + off - end.offset
            caret.append((pid, off))
            return True

        label = safe_tr("复制") if copy_text else safe_tr("移动")
        if not self.run_undoable(mutate, label) or not caret:
            return False
        ctl.pos = DocPos(*caret[0])
        ctl.selection = Selection(ctl.pos, ctl.pos)
        self.viewport().update()
        return True

    def place_caret_at_viewport(self, vp_pt: QPoint) -> None:
        """Move the caret to the text under viewport point ``vp_pt`` (where a file was dropped)."""
        page_idx, pt_doc = self.viewport_to_doc_coords(vp_pt)
        self.controller.set_pos(self.controller.canvas_to_pos(page_idx, pt_doc))

    def copy_selection(self) -> None:
        """Copy the selection: Quire fragment, HTML with pictures and tables, plain text."""
        from PySide6.QtCore import QMimeData

        from atboffice.modules.writer.io import clipboard_fragment as frag
        from atboffice.modules.writer.io.clipboard_html import blocks_html

        ctl = self.controller
        if ctl.selection.is_collapsed:
            return
        start, end = ctl.selection.ordered_range(self.doc)
        blocks = frag.extract_fragment(self.doc, start, end)
        if not blocks:
            return
        cb = QGuiApplication.clipboard()
        if not cb:
            return
        mime = QMimeData()
        mime.setText(frag.fragment_text(blocks))
        mime.setHtml(blocks_html(blocks, lambda item: frag.picture_data(self.doc, item)))
        token = f"{id(self)}-{next(_FRAGMENT_TOKENS)}"
        _FRAGMENTS.clear()  # only the latest copy can be pasted
        _FRAGMENTS[token] = {"blocks": blocks, "doc": id(self.doc)}
        mime.setData(FRAGMENT_MIME, token.encode("ascii"))
        cb.setMimeData(mime)

    def _clipboard_fragment(self) -> dict[str, Any] | None:
        """The Quire fragment on the clipboard, when this process put it there."""
        cb = QGuiApplication.clipboard()
        mime = cb.mimeData() if cb is not None else None
        if mime is None or not mime.hasFormat(FRAGMENT_MIME):
            return None
        token = bytes(mime.data(FRAGMENT_MIME).data()).decode("ascii", "ignore")
        return _FRAGMENTS.get(token)

    def paste_fragment(self, clip: dict[str, Any]) -> bool:
        """Insert a copied Quire fragment at the caret as one undo step."""
        from atboffice.modules.writer.io import clipboard_fragment as frag
        from atboffice.modules.writer.views import picture_insert

        blocks = clip["blocks"]
        if clip.get("doc") != id(self.doc):
            blocks = copy.deepcopy(blocks)
            frag.adopt_pictures(
                blocks, lambda name, ext: picture_insert.unique_media_part(self, name, ext)
            )
        ctrl = self.controller
        caret: list[tuple[int, int]] = []

        def mutate() -> bool:
            if not ctrl.selection.is_collapsed:
                ctrl.delete_selection()
            para = ctrl._paragraph_by_id(ctrl.pos.para_id)
            if para is None:
                return False
            copies = copy.deepcopy(blocks)
            relink_copies(self.doc, copies)
            caret.append(frag.insert_fragment(self.doc, para, ctrl.pos.offset, copies))
            return True

        if not self.run_undoable(mutate, safe_tr("粘贴")) or not caret:
            return False
        ctrl.pos = DocPos(*caret[0])
        ctrl.selection = Selection(ctrl.pos, ctrl.pos)
        self.scroll_to_caret()
        self.viewport().update()
        return True

    def cut(self) -> None:
        """Cut the selected objects, else the text (BaseOfficeWindow command hook)."""
        if self.selected_floats():
            self.cut_objects()
            return
        self.cut_selection()

    def copy(self) -> None:
        """Copy the selected objects, else the text (BaseOfficeWindow command hook)."""
        if self.selected_floats():
            self.copy_objects()
            return
        self.copy_selection()

    def paste(self) -> None:
        """Paste copied objects or clipboard content (BaseOfficeWindow command hook)."""
        if self.paste_objects():
            self.scroll_to_caret()
            return
        self.paste_from_clipboard()

    def _paste_html_blocks(self, blocks: list[Any]) -> bool:
        """Insert parsed HTML blocks at the caret: paragraphs, pictures and tables (#521)."""
        from atboffice.modules.writer.io.clipboard_html import HtmlImage, HtmlParagraph, HtmlTable

        ctrl = self.controller
        if not ctrl.selection.is_collapsed:
            ctrl.delete_selection()
        list_ids: dict[str, str] = {}  # one numbering definition per list kind and paste
        fresh = False  # the caret sits at the start of a paragraph made for the next block
        for idx, block in enumerate(blocks):
            if isinstance(block, HtmlTable):
                self._paste_html_table(block)
                fresh = True
                continue
            if idx > 0 and not fresh:
                ctrl.break_paragraph()
            fresh = False
            if isinstance(block, HtmlParagraph) and block.props:
                self._apply_html_paragraph_props(block.props, list_ids)
            for run_val, run_pr in block:
                if isinstance(run_val, HtmlImage):
                    self._paste_html_image(run_val)
                    continue
                for k, piece in enumerate(run_val.split("\t")):
                    if k:  # pasted tabs become real tab characters
                        ctrl.insert_tab()
                    if piece:
                        ctrl.insert_text(piece, r_pr_override=run_pr)
        return True

    def _apply_html_paragraph_props(self, props: dict[str, Any], list_ids: dict[str, str]) -> None:
        """Alignment, indents, heading style and list of a pasted HTML paragraph."""
        from atboffice.modules.writer.models.properties import NumberingRef
        from atboffice.modules.writer.views import doc_actions

        p = self.controller._paragraph_by_id(self.controller.pos.para_id)
        if p is None:
            return
        if "align" in props:
            p.p_pr.align(props["align"])
        for key, attr in (
            ("ind_left", "left"),
            ("ind_right", "right"),
            ("ind_first", "first_line"),
        ):
            if key in props:
                setattr(p.p_pr.ind, attr, float(props[key]))
                setattr(p.p_pr.ind, f"{attr}_explicit", True)
        heading = props.get("heading")
        if heading:
            style_id = f"Heading{heading}"
            styles = getattr(self.doc, "styles", None)
            if not styles or style_id in styles:
                p.p_pr.style = style_id
        listed = props.get("list")
        if listed:
            kind, level = listed
            if kind not in list_ids:
                levels = [("bullet", "•", "")] if kind == "bullet" else [("decimal", "%1.", "")]
                list_ids[kind] = doc_actions._add_numbering(self.doc, levels)
            p.p_pr.num = NumberingRef(id=list_ids[kind], lvl=int(level))

    def _paste_html_image(self, img: Any) -> None:
        from atboffice.modules.writer.views import doc_actions
        from atboffice.modules.writer.views.picture_insert import make_picture_item

        pic = make_picture_item(self, img.data, f"pasted.{img.ext}", img.ext)
        if pic is None:
            if img.alt:
                self.controller.insert_text(img.alt)
            return
        if img.width and img.height:
            pic.width, pic.height = img.width, img.height
        if img.alt:
            pic.alt_text = img.alt
        doc_actions.insert_items(self, [pic])

    def _paste_html_table(self, src: Any) -> None:
        """Insert ``src`` as a real table before the caret's paragraph, splitting it."""
        from atboffice.modules.writer.models.document import Paragraph, TextItem, info, reindex
        from atboffice.modules.writer.models.table import create_simple_table

        ctrl = self.controller
        n_rows, n_cols = len(src.rows), max(1, src.num_cols)
        sect = self.doc.sect
        text_w = max(72.0, sect.pg_w - sect.ml - sect.mr)
        tbl = create_simple_table(n_rows, n_cols, col_widths=[text_w / n_cols] * n_cols)
        # HTML tables have no borders of their own; Word pastes them without a grid.
        tbl.tbl_pr.style, tbl.tbl_pr.borders = "TableNormal", {}
        for r, (row, spans) in enumerate(zip(src.rows, src.spans, strict=True)):
            cells = tbl.rows[r].cells
            new_cells = []
            col = 0
            for cell_paras, span in zip(row, spans, strict=True):
                if col >= len(cells):
                    break
                cell = cells[col]
                span = min(span, n_cols - col)
                if span > 1:
                    cell.tc_pr.grid_span = span
                paras = []
                for runs in cell_paras:
                    p = Paragraph()
                    for text, r_pr in runs:
                        if isinstance(text, str) and text:
                            p.runs.append(TextItem(text, r_pr))
                    paras.append(p)
                cell.blocks = paras or [Paragraph()]
                new_cells.append(cell)
                col += span
            new_cells.extend(cells[col:])  # short rows keep empty trailing cells
            tbl.rows[r].cells = new_cells
        if ctrl.pos.offset > 0:
            ctrl.insert_paragraph_break()
        inf = info(self.doc, ctrl.pos.para_id)
        if inf is None:
            return
        cont = inf["cont"]
        blocks = cont if isinstance(cont, list) else cont.blocks
        blocks.insert(blocks.index(inf["p"]), tbl)
        reindex(self.doc)

    def cut_selection(self) -> None:
        """Cut selected text to system clipboard."""
        self.copy_selection()
        if self.refuses_edit():
            return
        with self.controller.edit_scope("剪切"):
            self.controller.delete_selection()

    def paste_from_clipboard(self) -> None:
        """Paste a Quire fragment, a picture, formatted HTML or plain text."""
        if self.refuses_edit():
            return
        clip = self._clipboard_fragment()
        if clip is not None and self.paste_fragment(clip):
            return
        cb = QGuiApplication.clipboard()
        if not cb:
            return
        mime = cb.mimeData()
        if mime is not None and mime.hasImage() and self.paste_clipboard_image():
            return
        if mime is not None and mime.hasHtml() and self.paste_html(mime.html()):
            return
        self.paste_plain_text(cb.text())

    def paste_clipboard_image(self) -> bool:
        cb = QGuiApplication.clipboard()
        if not cb:
            return False
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage

        img = cb.image()
        if img.isNull() or not isinstance(img, QImage):
            return False
        buf = QBuffer()
        if not buf.open(QIODevice.OpenModeFlag.WriteOnly):
            return False
        img.save(buf, "PNG")
        data = bytes(buf.data())
        if not data:
            return False
        from atboffice.modules.writer.views.picture_insert import insert_picture_bytes

        return bool(insert_picture_bytes(self, data, "clipboard.png", "png"))

    def paste_html(self, html_text: str) -> bool:
        """Paste formatted HTML: runs, paragraph formatting, lists, pictures and tables."""
        from atboffice.modules.writer.io.clipboard_html import (
            HtmlParagraph,
            HtmlTable,
            html_to_blocks,
        )

        blocks = html_to_blocks(html_text)
        if not blocks or self.refuses_edit():
            return False
        structured = any(
            isinstance(b, HtmlTable)
            or any(not isinstance(r[0], str) for r in b)
            or (isinstance(b, HtmlParagraph) and b.props)
            for b in blocks
        )
        if structured:
            # Tables, pictures and paragraph formatting: one doc-level step.
            self.run_undoable(lambda: self._paste_html_blocks(blocks), safe_tr("粘贴"))
        else:
            with self.controller.edit_scope("粘贴"):
                self._paste_html_blocks(blocks)
        self.scroll_to_caret()
        self.viewport().update()
        return True

    def paste_plain_text(self, text: str) -> bool:
        """Paste text only, in the formatting at the caret (Paste Special > Unformatted)."""
        text = (text or "").replace("\ufffc", "")
        if not text or self.refuses_edit():
            return False
        with self.controller.edit_scope("粘贴"):
            self.controller.insert_multiline_text(text)
        self.scroll_to_caret()
        self.viewport().update()
        return True

    def paste_special(self, parent: Any = None) -> bool:
        """Edit > Paste Special: choose the clipboard format to paste."""
        try:
            from atboffice.modules.writer.dialogs.paste_special_dialog import (
                PasteSpecialDialog,
                available_formats,
            )
        except ImportError as exc:
            log_unavailable(exc)
            return False

        cb = QGuiApplication.clipboard()
        mime = cb.mimeData() if cb is not None else None
        formats = available_formats(mime, self._clipboard_fragment() is not None)
        if not formats:
            win = editor_window(self)
            sb = win.statusBar() if hasattr(win, "statusBar") else None
            if sb is not None:
                sb.showMessage(safe_tr("剪贴板中没有可粘贴的内容"), 3000)
            return False
        dlg = PasteSpecialDialog(formats, parent=parent or self.window())
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        return self.paste_as(dlg.selected_format())

    def paste_as(self, fmt: str) -> bool:
        """Paste the clipboard in format ``fmt`` (see ``paste_special_dialog.FORMATS``)."""
        cb = QGuiApplication.clipboard()
        mime = cb.mimeData() if cb is not None else None
        if mime is None:
            return False
        if fmt == "quire":
            clip = self._clipboard_fragment()
            return clip is not None and self.paste_fragment(clip)
        if fmt == "html":
            return mime.hasHtml() and self.paste_html(mime.html())
        if fmt == "picture":
            return mime.hasImage() and self.paste_clipboard_image()
        if fmt == "text":
            return self.paste_plain_text(mime.text())
        return False
