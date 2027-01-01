# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Main view for the Quire word-processing module."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable
from atboffice.modules.writer.models.document import Document, Paragraph, info
from atboffice.modules.writer.models.mailmerge import MailMergeEngine
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.linked_canvases import SplitPane
from atboffice.modules.writer.views.outline_view import OutlineToolbar, OutlineViewWidget
from atboffice.modules.writer.views.reading_toolbar import ReadingLayoutToolbar
from atboffice.modules.writer.views.review_pane import ReviewPane, ReviewToolbar
from atboffice.modules.writer.views.ruler import (
    HorizontalRuler,
    RulerUnit,
    TabSelectorWidget,
    VerticalRuler,
)
from atboffice.modules.writer.views.view_modes import ViewMode

if TYPE_CHECKING:
    from atboffice.modules.writer.dialogs.word_count_dlg import WordCountDialog


class WriterView(QWidget):
    """Word 2003 styled document editing viewport widget with interactive dual rulers."""

    view_mode_changed = Signal(object)
    split_changed = Signal(bool)

    def __init__(self, doc: Document | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.view_mode: ViewMode = ViewMode.PRINT

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 0. Specialized Top Toolbars
        self.reading_toolbar = ReadingLayoutToolbar(parent=self)
        self.reading_toolbar.setVisible(False)
        root_layout.addWidget(self.reading_toolbar)

        self.outline_toolbar = OutlineToolbar(parent=self)
        self.outline_toolbar.setVisible(False)
        root_layout.addWidget(self.outline_toolbar)

        # Grid container for rulers, canvas, and panes
        grid_container = QWidget(self)
        layout = QGridLayout(grid_container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        root_layout.addWidget(grid_container, 1)

        # 1. Corner tab selector button
        self.tab_selector = TabSelectorWidget(parent=grid_container)
        layout.addWidget(self.tab_selector, 0, 0)

        # 2. Horizontal ruler
        self.h_ruler = HorizontalRuler(parent=grid_container)
        layout.addWidget(self.h_ruler, 0, 1)

        # 3. Vertical ruler
        self.v_ruler = VerticalRuler(parent=grid_container)
        layout.addWidget(self.v_ruler, 1, 0)

        # 4. Center Stack: Canvas View (0) and Outline View (1)
        self.center_stack = QStackedWidget(grid_container)
        self.canvas_view = WriterCanvasView(doc=doc, parent=self.center_stack)
        self.center_stack.addWidget(self.canvas_view)

        # Outline View scrolls: the widget grows to its content inside a scroll area (#521).
        self.outline_scroll = QScrollArea(self.center_stack)
        self.outline_scroll.setWidgetResizable(True)
        self.outline_widget = OutlineViewWidget(
            doc=self.canvas_view.doc,
            controller=self.canvas_view.controller,
            parent=self.outline_scroll,
        )
        self.outline_widget.edit_runner = self.canvas_view.run_undoable
        self.outline_scroll.setWidget(self.outline_widget)
        self.center_stack.addWidget(self.outline_scroll)
        layout.addWidget(self.center_stack, 1, 1)
        self._canvas_grid = layout

        # 5. Collapsible Reviewing Pane on the right
        self.review_pane = ReviewPane(doc=self.canvas_view.doc, parent=grid_container)
        self.review_pane.setVisible(False)
        layout.addWidget(self.review_pane, 0, 2, 2, 1)

        # 6. Reviewing Toolbar (floating / dockable toolbar)
        self.review_toolbar = ReviewToolbar(parent=self)
        self.review_toolbar.setVisible(False)

        # 7. Mail Merge engine instance
        self.mailmerge_engine = MailMergeEngine()
        self.canvas_view.doc.mailmerge_engine = self.mailmerge_engine

        # Wire ruler interactions and canvas attachments
        self._last_ruler_key: tuple[Any, ...] | None = None
        self._h_ruler_stale: bool = False
        self._v_ruler_stale: bool = False
        self.tab_selector.tab_kind_changed.connect(self.h_ruler.set_tab_selector_kind)
        self.h_ruler.attach_canvas(self.canvas_view)
        self.v_ruler.attach_canvas(self.canvas_view)
        self._last_ruler_key = self._ruler_sync_key()
        self.h_ruler.tabs_dialog_requested.connect(self._on_tabs_dialog_requested)
        self.h_ruler.page_setup_requested.connect(self._on_page_setup_requested)
        self.v_ruler.page_setup_requested.connect(self._on_page_setup_requested)

        # Wire canvas scroll, zoom, and cursor movements to rulers
        self.canvas_view.horizontalScrollBar().valueChanged.connect(self.h_ruler.update_scroll)
        self.canvas_view.verticalScrollBar().valueChanged.connect(self.v_ruler.update_scroll)
        self.canvas_view.zoom_changed.connect(self._on_zoom_changed)
        self.canvas_view.caret_moved.connect(self._on_caret_moved)
        self.canvas_view.controller.document_modified.connect(self._on_document_modified)

        # Wire outline toolbar & widget
        self.outline_toolbar.promote_requested.connect(self.outline_widget.promote_selected)
        self.outline_toolbar.demote_requested.connect(self.outline_widget.demote_selected)
        self.outline_toolbar.promote_h1_requested.connect(self.outline_widget.promote_selected_h1)
        self.outline_toolbar.demote_body_requested.connect(self.outline_widget.demote_selected_body)
        self.outline_toolbar.move_up_requested.connect(self.outline_widget.move_selected_up)
        self.outline_toolbar.move_down_requested.connect(self.outline_widget.move_selected_down)
        self.outline_toolbar.expand_requested.connect(self.outline_widget.expand_selected)
        self.outline_toolbar.collapse_requested.connect(self.outline_widget.collapse_selected)
        self.outline_toolbar.show_level_changed.connect(self.outline_widget.set_show_level)
        self.outline_toolbar.first_line_toggled.connect(self.outline_widget.set_first_line_only)
        self.outline_toolbar.show_formatting_toggled.connect(
            self.outline_widget.set_show_formatting
        )
        self.outline_toolbar.close_requested.connect(lambda: self.set_view_mode(ViewMode.PRINT))
        self.outline_widget.structure_changed.connect(self._on_outline_structure_changed)

        # Wire reading toolbar
        self.reading_toolbar.grow_font_requested.connect(self.canvas_view.zoom_in)
        self.reading_toolbar.shrink_font_requested.connect(self.canvas_view.zoom_out)
        self.reading_toolbar.close_requested.connect(lambda: self.set_view_mode(ViewMode.PRINT))

        # Wire review components
        self.review_toolbar.review_pane_toggled.connect(self.set_review_pane_visible)
        self.review_toolbar.markup_filter_changed.connect(self.review_pane.set_markup_filter)
        self.review_toolbar.accept_change_requested.connect(self._on_accept_change)
        self.review_toolbar.accept_all_requested.connect(self._on_accept_all_changes)
        self.review_toolbar.reject_change_requested.connect(self._on_reject_change)
        self.review_toolbar.reject_all_requested.connect(self._on_reject_all_changes)
        self.review_toolbar.delete_comment_requested.connect(self._on_delete_comment)
        self.review_toolbar.delete_all_comments_requested.connect(self._on_delete_all_comments)
        self.review_toolbar.new_comment_requested.connect(self._on_new_comment)
        self.review_toolbar.previous_requested.connect(self._on_prev_review_item)
        self.review_toolbar.next_requested.connect(self._on_next_review_item)
        self.review_pane.item_activated.connect(self._on_review_item_activated)
        self.review_pane.routes_edits = True
        self.review_pane.comment_edit_requested.connect(self.edit_comment)
        self.review_pane.comment_reply_requested.connect(self.reply_comment)
        self.review_pane.comment_delete_requested.connect(self.delete_comment)
        self.review_pane.revision_resolve_requested.connect(self._resolve_pane_revision)
        # View > Split (#790)
        self._splitter: QSplitter | None = None
        self._split_pane: SplitPane | None = None
        self.canvas_view.document_replaced.connect(lambda *_: self.set_split(False))

        # Panes follow the document across open / new / template load (#518).
        self.canvas_view.document_replaced.connect(self.review_pane.set_document)

        self.retranslate_ui()

    def set_read_only(self, enabled: bool) -> None:
        """Show the document without letting anything change it (#1348).

        Selecting, copying, scrolling, zooming and following links go on working.
        """
        enabled = bool(enabled)
        for canvas in (self.canvas_view, self.split_canvas):
            if canvas is not None:
                canvas.set_read_only(enabled)
        for part in (self.h_ruler, self.v_ruler, self.outline_widget):
            part.set_read_only(enabled)
        self.tab_selector.setEnabled(not enabled)
        self.review_toolbar.setEnabled(not enabled)

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self.canvas_view.is_read_only()

    # -- View > Split -------------------------------------------------------------

    @property
    def split_canvas(self) -> WriterCanvasView | None:
        """The second pane of a split window, or None."""
        return self._split_pane.pane if self._split_pane is not None else None

    def set_split(self, split: bool) -> None:
        """View > Window > Split: a second pane on the same document, scrolled on its own.

        The main canvas stays on top, beside its ruler. Dragging the divider to an edge
        removes the split; the part that was left in view stays in view.
        """
        if split == (self._split_pane is not None):
            return
        grid = self._canvas_grid
        if split:
            splitter = QSplitter(Qt.Orientation.Vertical, grid.parentWidget())
            splitter.setObjectName("windowSplitter")
            scroll = self.canvas_view.verticalScrollBar().value()
            grid.replaceWidget(self.center_stack, splitter)
            splitter.addWidget(self.center_stack)
            pane = WriterCanvasView(parent=splitter)
            pane.set_read_only(self.is_read_only())
            pane.setObjectName("splitPane")
            splitter.addWidget(pane)
            splitter.setSizes([1, 1])
            self._splitter = splitter
            self._split_pane = SplitPane(self.canvas_view, pane)
            self.center_stack.show()
            pane.verticalScrollBar().setValue(scroll)
            splitter.splitterMoved.connect(self._on_splitter_moved)
        else:
            splitter, pane_link = self._splitter, self._split_pane
            self._splitter = self._split_pane = None
            pane_link.close()
            if splitter.sizes()[0] == 0:
                bar = pane_link.pane.verticalScrollBar()
                QTimer.singleShot(
                    0,
                    self,
                    lambda v=bar.value(): self.canvas_view.verticalScrollBar().setValue(v),
                )
            grid.replaceWidget(splitter, self.center_stack)
            self.center_stack.show()
            splitter.hide()
            splitter.deleteLater()
            self.canvas_view.setFocus()
        self.split_changed.emit(split)

    def _on_splitter_moved(self, *_args: Any) -> None:
        if self._splitter is not None and 0 in self._splitter.sizes():
            # Not from inside the drag: the splitter handle is still in use.
            QTimer.singleShot(0, self, self._drop_collapsed_split)

    def _drop_collapsed_split(self) -> None:
        if self._splitter is not None and 0 in self._splitter.sizes():
            self.set_split(False)

    def _ruler_sync_key(self) -> tuple[Any, ...]:
        """Compute an O(1) key capturing all state that affects ruler geometry."""
        canvas = self.canvas_view
        ctl = canvas.controller
        doc = canvas.doc
        pag = canvas.pagination
        pages = pag.pages if pag else ()
        para_id = ctl.pos.para_id
        page_idx, _, _ = ctl.pos_to_canvas(ctl.pos)
        p = ctl._paragraph_by_id(para_id)
        page = pages[page_idx] if 0 <= page_idx < len(pages) else None
        sect = page.section if page is not None else (doc.sect if doc else None)
        sect_sig = (
            (sect.pg_w, sect.pg_h, sect.ml, sect.mr, sect.mt, sect.mb) if sect is not None else None
        )
        para_sig = (
            (
                p.indent_left,
                p.indent_first,
                p.indent_right,
                tuple((t.pos, t.align) for t in p.p_pr.tabs),
            )
            if p is not None
            else None
        )
        return (
            id(doc),
            para_id,
            page_idx,
            len(pages),
            round(canvas.zoom, 4),
            canvas.view_mode,
            canvas.viewport().width(),
            canvas.horizontalScrollBar().value(),
            canvas.verticalScrollBar().value(),
            sect_sig,
            para_sig,
        )

    def _sync_rulers(self, *, force: bool = False) -> None:
        """Refresh visible rulers only when ruler-relevant geometry changed."""
        h_hidden = self.h_ruler.isHidden()
        v_hidden = self.v_ruler.isHidden()
        if h_hidden and v_hidden:
            self._h_ruler_stale = True
            self._v_ruler_stale = True
            self._last_ruler_key = None
            return

        key = self._ruler_sync_key()
        if not force and key == self._last_ruler_key:
            return
        self._last_ruler_key = key

        if h_hidden:
            self._h_ruler_stale = True
        else:
            self._h_ruler_stale = False
            self.h_ruler.update_geometry_from_canvas()

        if v_hidden:
            self._v_ruler_stale = True
        else:
            self._v_ruler_stale = False
            self.v_ruler.update_geometry_from_canvas()

    def _on_outline_structure_changed(self) -> None:
        # Relayout in place: set_document() would clear the undo history (#521).
        self.canvas_view.refresh_layout()

    def _on_zoom_changed(self, zoom: float) -> None:
        self._last_ruler_key = None
        self.h_ruler.update_zoom(zoom)
        self.v_ruler.update_zoom(zoom)

    def _on_caret_moved(self, para_id: int, offset: int) -> None:
        self._sync_rulers(force=False)

    def _on_document_modified(self) -> None:
        structural = getattr(self.canvas_view.controller, "_last_edit_structural", True)
        self._sync_rulers(force=structural)
        # Rebuilding the review list on every keystroke is wasted work while the
        # pane is hidden; refresh lazily when it is shown again.
        if self.review_pane.isHidden():
            self._review_pane_stale = True
        else:
            self.review_pane.refresh_items()

    def _on_tabs_dialog_requested(self) -> None:
        """Open classic Tabs dialog on ruler double-click."""
        if self.is_read_only():
            return
        try:
            from atboffice.modules.writer.dialogs.tabs_dialog import TabsDialog
        except ImportError as exc:
            log_unavailable(exc)
            return

        p = self.h_ruler._active_para
        cur_tabs = p.p_pr.tabs if p else []
        from atboffice.modules.writer.layout.portions import default_tab_pitch

        def_tab = default_tab_pitch(self.canvas_view.doc)  # w:defaultTabStop (#521)

        dlg = TabsDialog(parent=self, tabs=cur_tabs, default_tab=def_tab)
        if dlg.exec():
            new_tabs = dlg.get_tabs()
            if p and self.canvas_view:
                import copy

                old_tabs = copy.deepcopy(p.p_pr.tabs)
                p.p_pr.tabs = copy.deepcopy(new_tabs)
                self.canvas_view.push_undo_command(
                    {
                        "type": "paragraph_tabs",
                        "para_id": p.id,
                        "before": old_tabs,
                        "after": copy.deepcopy(new_tabs),
                    }
                )
                self.h_ruler.tab_stops_changed.emit(p.p_pr.tabs)
                self._last_ruler_key = None
                self.canvas_view.controller.repaginate_and_refresh()
                self.h_ruler.update_geometry_from_canvas()

    def _on_page_setup_requested(self) -> None:
        """Open Page Setup dialog on ruler double-click or File > Page Setup."""
        if self.is_read_only():
            return
        from PySide6.QtWidgets import QDialog

        try:
            from atboffice.modules.writer.dialogs.page_setup import PageSetupDialog
        except ImportError as exc:
            log_unavailable(exc)
            return
        from atboffice.modules.writer.views import doc_actions

        canvas = self.canvas_view
        sect = doc_actions.caret_section(canvas)
        if not sect:
            return

        fields = (
            "ml",
            "mr",
            "mt",
            "mb",
            "gutter",
            "orient",
            "pg_w",
            "pg_h",
            "sect_type",
            "title_pg",
            "hdr",
            "ftr",
            "v_align",
        )
        dlg = PageSetupDialog(props=sect, parent=self, settings=canvas.doc.settings)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dlg.get_properties()
        new_state = {k: getattr(updated, k) for k in fields}
        # The dialog's values go to every target section; the start type only if changed,
        # so applying to the whole document keeps each section break's own type.
        payload = {k: v for k, v in new_state.items() if k != "sect_type" or v != sect.sect_type}
        doc_settings = dlg.get_document_settings()
        apply_to = dlg.get_apply_to()

        def apply() -> bool:
            settings = canvas.doc.settings
            if "mirror" in settings and doc_settings["mirrorMargins"] != bool(settings["mirror"]):
                settings.pop("mirror")
            for key, val in doc_settings.items():
                if bool(settings.get(key, False)) != val:
                    settings[key] = val
            new_start = payload.get("sect_type", "nextPage")
            for target in doc_actions.target_sections(canvas, apply_to, new_start):
                for k, v in payload.items():
                    setattr(target, k, copy.deepcopy(v))
            return True

        canvas.run_undoable(apply)
        self._last_ruler_key = None
        canvas.controller.repaginate_and_refresh()
        self.h_ruler.update_geometry_from_canvas()
        self.v_ruler.update_geometry_from_canvas()

    def undo(self) -> bool:
        """Undo last action in canvas view."""
        return self.canvas_view.undo()

    def redo(self) -> bool:
        """Redo last action in canvas view."""
        return self.canvas_view.redo()

    def can_undo(self) -> bool:
        """Return True if undo is available."""
        return self.canvas_view.can_undo()

    def can_redo(self) -> bool:
        """Return True if redo is available."""
        return self.canvas_view.can_redo()

    def _on_review_item_activated(self, para: Paragraph, start: int, end: int) -> None:
        """Focus and position caret on activated review item."""
        self.canvas_view.controller.set_caret(para.id, start)
        self.canvas_view.update()

    def _after_review_edit(self) -> None:
        self.review_pane.refresh_items()
        self.canvas_view.viewport().update()

    def _on_accept_change(self) -> None:
        """Accept the change at (else after) the caret, as one undo step (#518)."""
        self.canvas_view.accept_current_revision()
        self._after_review_edit()

    def _on_accept_all_changes(self) -> None:
        self.canvas_view.accept_current_revision(all_revisions=True)
        self._after_review_edit()

    def _on_reject_change(self) -> None:
        """Reject the change at (else after) the caret, as one undo step (#518)."""
        self.canvas_view.reject_current_revision()
        self._after_review_edit()

    def _on_reject_all_changes(self) -> None:
        self.canvas_view.reject_current_revision(all_revisions=True)
        self._after_review_edit()

    def _comment_id_at_caret(self) -> str | None:
        from atboffice.modules.writer.models.revision import comment_at

        ctl = self.canvas_view.controller
        p = ctl._paragraph_by_id(ctl.pos.para_id)
        return comment_at(self.canvas_view.doc, p, ctl.pos.offset) if p is not None else None

    def _on_delete_comment(self) -> None:
        """Delete the comment at the caret (else the first one), undoably."""
        doc = self.canvas_view.doc
        cid = self._comment_id_at_caret() or next(iter(doc.comments.keys()), None)
        if cid is not None:
            self.delete_comment(cid)

    def _on_delete_all_comments(self) -> None:
        from atboffice.modules.writer.models.revision import delete_comment

        doc = self.canvas_view.doc
        ids = list(doc.comments.keys())
        if ids:
            self.canvas_view.run_undoable(
                lambda: all([delete_comment(doc, cid) or True for cid in ids]),
                safe_tr("删除所有批注"),
            )
            self._after_review_edit()

    def delete_comment(self, comment_id: str) -> bool:
        from atboffice.modules.writer.models.revision import delete_comment

        doc = self.canvas_view.doc
        ok = bool(self.canvas_view.run_undoable(lambda: delete_comment(doc, comment_id)))
        self._after_review_edit()
        return ok

    def _ask_comment_text(self, title: str, initial: str = "") -> str | None:
        if self.is_read_only():
            return None
        from PySide6.QtWidgets import QDialog

        from atboffice.modules.writer.views.review_pane import CommentEditDialog

        dlg = CommentEditDialog(title, initial, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return dlg.get_text()

    def _on_new_comment(self) -> None:
        """Insert Comment: type the comment text, then it is anchored at the selection."""
        text = self._ask_comment_text(safe_tr("插入批注"))
        if text is None:
            return
        self.canvas_view.insert_comment(text=text)
        self._after_review_edit()

    def edit_comment(self, comment_id: str) -> bool:
        """Edit a comment's text (Reviewing Pane double-click / Edit Comment)."""
        from atboffice.modules.writer.models.revision import comment_text, edit_comment

        doc = self.canvas_view.doc
        cmt = doc.comments.get(str(comment_id))
        if cmt is None:
            return False
        text = self._ask_comment_text(safe_tr("编辑批注"), comment_text(cmt))
        if text is None:
            return False
        ok = bool(
            self.canvas_view.run_undoable(
                lambda: edit_comment(doc, comment_id, text), safe_tr("编辑批注")
            )
        )
        self._after_review_edit()
        return ok

    def reply_comment(self, comment_id: str) -> bool:
        """Reply to a comment (Reviewing Pane / balloon context menu)."""
        from atboffice.modules.writer.models.revision import reply_comment

        text = self._ask_comment_text(safe_tr("答复批注"))
        if text is None:
            return False
        doc = self.canvas_view.doc
        author = self.canvas_view.controller.revision_author
        ok = bool(
            self.canvas_view.run_undoable(
                lambda: reply_comment(doc, comment_id, text=text, author=author) is not None,
                safe_tr("答复批注"),
            )
        )
        self._after_review_edit()
        return ok

    def _resolve_pane_revision(self, rev: Any, accept: bool) -> None:
        self.canvas_view.run_undoable(
            lambda: self.canvas_view.resolve_revision(rev, accept),
            safe_tr("接受修订") if accept else safe_tr("拒绝修订"),
        )
        self._after_review_edit()

    def _on_prev_review_item(self) -> None:
        cur = self.review_pane.list_widget.currentRow()
        if cur > 0:
            self.review_pane.list_widget.setCurrentRow(cur - 1)

    def _on_next_review_item(self) -> None:
        cur = self.review_pane.list_widget.currentRow()
        if cur < self.review_pane.list_widget.count() - 1:
            self.review_pane.list_widget.setCurrentRow(cur + 1)

    def set_review_pane_visible(self, visible: bool) -> None:
        """Toggle Reviewing Pane visibility."""
        if visible and getattr(self, "_review_pane_stale", False):
            self.review_pane.refresh_items()
            self._review_pane_stale = False
        self.review_pane.setVisible(visible)
        self.review_toolbar.set_pane_state(visible)

    def set_review_toolbar_visible(self, visible: bool) -> None:
        """Toggle Reviewing Toolbar visibility."""
        self.review_toolbar.setVisible(visible)

    def set_view_mode(self, mode: ViewMode | str) -> None:
        """Switch active display mode (print, normal, web, reading, outline)."""
        if isinstance(mode, str):
            mode = ViewMode(mode)
        self.view_mode = mode
        self.canvas_view.set_view_mode(mode)
        if mode == ViewMode.OUTLINE:
            self.tab_selector.setVisible(False)
            self.h_ruler.setVisible(False)
            self.v_ruler.setVisible(False)
            self.outline_toolbar.setVisible(True)
            self.reading_toolbar.setVisible(False)
            self.outline_widget.set_document(self.canvas_view.doc)
            self.center_stack.setCurrentIndex(1)
        elif mode == ViewMode.READING:
            self.tab_selector.setVisible(False)
            self.h_ruler.setVisible(False)
            self.v_ruler.setVisible(False)
            self.outline_toolbar.setVisible(False)
            self.reading_toolbar.setVisible(True)
            self.center_stack.setCurrentIndex(0)
        elif mode == ViewMode.NORMAL:
            self.tab_selector.setVisible(False)
            self.h_ruler.setVisible(True)
            self.v_ruler.setVisible(False)
            self.outline_toolbar.setVisible(False)
            self.reading_toolbar.setVisible(False)
            self.center_stack.setCurrentIndex(0)
        elif mode == ViewMode.WEB:
            self.tab_selector.setVisible(False)
            self.h_ruler.setVisible(True)
            self.v_ruler.setVisible(False)
            self.outline_toolbar.setVisible(False)
            self.reading_toolbar.setVisible(False)
            self.center_stack.setCurrentIndex(0)
        else:  # PRINT or default
            self.tab_selector.setVisible(True)
            self.h_ruler.setVisible(True)
            self.v_ruler.setVisible(True)
            self.outline_toolbar.setVisible(False)
            self.reading_toolbar.setVisible(False)
            self.center_stack.setCurrentIndex(0)

        if (not self.h_ruler.isHidden() and self._h_ruler_stale) or (
            not self.v_ruler.isHidden() and self._v_ruler_stale
        ):
            self._sync_rulers(force=True)
        self.view_mode_changed.emit(self.view_mode)

    def scroll_to_page(self, page_idx: int) -> None:
        """Scroll document to page page_idx."""
        self.canvas_view.scroll_to_page(page_idx)

    def scroll_to_paragraph(self, para_id: int) -> bool:
        """Scroll document to paragraph with para_id."""
        if self.view_mode == ViewMode.OUTLINE:
            inf = info(self.canvas_view.doc, para_id)
            if inf and "p" in inf:
                self.outline_widget.selected_para = inf["p"]
                self.outline_widget.update()
        return self.canvas_view.scroll_to_paragraph(para_id)

    def set_ruler_visible(self, visible: bool) -> None:
        """Toggle visibility of rulers and corner tab selector."""
        self.tab_selector.setVisible(visible)
        self.h_ruler.setVisible(visible)
        self.v_ruler.setVisible(visible)
        if visible and (self._h_ruler_stale or self._v_ruler_stale):
            self._sync_rulers(force=True)

    def set_ruler_unit(self, unit: RulerUnit | str) -> None:
        """Set measurement unit for both horizontal and vertical rulers."""
        self.h_ruler.set_unit(unit)
        self.v_ruler.set_unit(unit)

    def cut(self) -> None:
        """Cut current canvas selection to clipboard."""
        self.canvas_view.cut()

    def copy(self) -> None:
        """Copy current canvas selection to clipboard."""
        self.canvas_view.copy()

    def paste(self) -> None:
        """Paste clipboard content into the canvas."""
        self.canvas_view.paste()

    def retranslate_ui(self) -> None:
        """Update localized UI strings."""
        self.tab_selector.retranslate_ui()
        self.h_ruler.retranslate_ui()
        self.v_ruler.retranslate_ui()
        self.canvas_view.retranslate_ui()
        if self.split_canvas is not None:
            self.split_canvas.retranslate_ui()
        self.review_pane.retranslate_ui()
        self.review_toolbar.retranslate_ui()
        self.outline_toolbar.retranslate_ui()
        self.reading_toolbar.retranslate_ui()

    def open_spelling_dialog(self) -> None:
        """Open Spelling and Grammar check modal dialog (F7)."""
        self.canvas_view.open_spelling_dialog()

    def create_word_count_dialog(self) -> WordCountDialog | None:
        """Create and return configured WordCountDialog instance."""
        try:
            from atboffice.modules.writer.dialogs.word_count_dlg import WordCountDialog
        except ImportError as exc:
            log_unavailable(exc)
            return None

        selection_text = self.canvas_view.controller.get_selected_text()
        return WordCountDialog(
            doc=self.canvas_view.doc,
            selection_text=selection_text,
            pagination=getattr(self.canvas_view, "pagination", None),
            parent=self,
        )

    def open_word_count_dialog(self) -> WordCountDialog | None:
        """Open classic Word 2003 Word Count dialog."""
        dlg = self.create_word_count_dialog()
        if dlg is not None:
            dlg.exec()
        return dlg

    def open_mail_merge_wizard(self, step: int = 1) -> None:
        """Open the Word 2003 classic Mail Merge Wizard at ``step`` (1-6)."""
        if self.is_read_only():
            return
        try:
            from atboffice.modules.writer.dialogs.mailmerge_wizard import MailMergeWizardDialog
        except ImportError as exc:
            log_unavailable(exc)
            return

        self.canvas_view.doc.mailmerge_engine = self.mailmerge_engine
        dlg = MailMergeWizardDialog(
            doc=self.canvas_view.doc,
            engine=self.mailmerge_engine,
            writer_view=self,
            parent=self,
        )
        dlg.current_step = max(1, min(6, int(step)))
        dlg._update_step_ui()
        dlg.exec()

    def insert_merge_field(self) -> None:
        """Open Insert Merge Field dialog."""
        if self.is_read_only():
            return
        try:
            from atboffice.modules.writer.dialogs.mailmerge_wizard import InsertMergeFieldDialog
        except ImportError as exc:
            log_unavailable(exc)
            return

        dlg = InsertMergeFieldDialog(engine=self.mailmerge_engine, parent=self)

        def _on_field(name: str) -> None:
            controller = self.canvas_view.controller
            para = controller._paragraph_by_id(controller.pos.para_id)
            offset = controller.pos.offset
            if para is None:
                return

            def mutate() -> None:
                self.mailmerge_engine.insert_field(para, offset, name)

            self.canvas_view.run_undoable(mutate, label=safe_tr("插入合并域"))

        dlg.field_selected.connect(_on_field)
        dlg.exec()

    def _insert_merge_block(self, kind: str) -> None:
        """Insert an ADDRESSBLOCK or GREETINGLINE field at the caret, undoably (#521)."""
        controller = self.canvas_view.controller
        para = controller._paragraph_by_id(controller.pos.para_id)
        if para is None:
            return
        offset = controller.pos.offset
        engine = self.mailmerge_engine

        def mutate() -> None:
            if kind == "address":
                engine.insert_address_block_field(para, offset)
            else:
                engine.insert_greeting_line(para, offset)

        label = safe_tr("插入地址块") if kind == "address" else safe_tr("插入问候语")
        self.canvas_view.run_undoable(mutate, label=label)

    def insert_address_block(self) -> None:
        """Mailings → Address Block: a Word ADDRESSBLOCK field at the caret."""
        self._insert_merge_block("address")

    def insert_greeting_line(self) -> None:
        """Mailings → Greeting Line: a Word GREETINGLINE field at the caret."""
        self._insert_merge_block("greeting")

    def toggle_mail_merge_preview(self) -> bool:
        """Toggle mail merge preview mode on current document."""
        res = self.mailmerge_engine.toggle_preview(self.canvas_view.doc)
        self.canvas_view.refresh_layout()  # merged text changes line breaks (#521)
        return res

    def step_mail_merge_record(self, delta: int) -> int:
        """Navigate mail merge record in preview mode."""
        rec = self.mailmerge_engine.step(self.canvas_view.doc, delta)
        self.canvas_view.refresh_layout()  # merged text changes line breaks (#521)
        return rec


# QuireView alias for WriterView
QuireView = WriterView
